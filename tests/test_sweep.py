# harvestwright: time-to-first-token https://github.com/patchy631/time-to-first-token tier - 2026-12-22
"""lw.py bench --parallel against a fake host with a fixed number of slots."""
import http.client
import io
import json
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "labwright", "scripts"))
import lw  # noqa: E402
import lw_bench  # noqa: E402
import lw_sweep  # noqa: E402

REG = {"hosts": [{"name": "a", "services": [{"type": "ollama", "url": "http://fake"}]}]}


class Pool:
    """A fake Ollama host with `slots`; levels over `most` lose a job; `warm` and `unload`: errors those requests raise."""

    def __init__(self, slots, gpu=1.0, loaded=(), most=99, held_ctx=8192, warm=None, unload=None):
        self.slots, self.gpu, self.most, self.warm, self.unload, self.seen = slots, gpu, most, warm, unload, []
        self.loaded = [{"name": m, "size": 100, "size_vram": 100, "context_length": held_ctx} for m in loaded]

    def run_level(self, gen, base, opts, jobs, n):
        self.seen += [{**base, "prompt": p, "options": {**opts, "num_predict": k}} for p, k in jobs]
        return {"level": n, "jobs": len(jobs), "failed": int(n > self.most), "error": "server busy", "wall_s": 9.0,
                "out_tokens": sum(k for _, k in jobs), "out_tps": 50.0 * min(n, self.slots), "each_tps": 50.0,
                "first_median_s": 1.0, "first_worst_s": 1.0}

    def post(self, url, body, timeout=None):
        self.seen.append(body)
        error = self.warm if body.get("prompt") else self.unload
        if error:
            raise error

    def get(self, url, timeout=None):
        ours = {"name": "m:latest", "size": 100, "size_vram": int(100 * self.gpu)}
        return {"models": self.loaded + [ours] * bool(self.seen)}, None


class SweepTest(unittest.TestCase):
    def sweep(self, slots, model="m", force=False, **kw):
        pool = Pool(slots, **kw)
        with mock.patch.object(lw_sweep, "run_level", pool.run_level), mock.patch.object(lw_sweep, "stream", pool.post), \
                mock.patch.object(lw_bench, "post", pool.post), mock.patch.object(lw, "http_get_json", pool.get):
            res = lw_sweep.sweep(REG, [model], [1, 2, 4], force=force)
        return res, res["rows"][0], pool.seen

    def test_one_slot_is_serial_and_four_are_parallel(self):
        res, r, seen = self.sweep(1)
        self.assertEqual((r["verdict"], r["best"], r["gpu_pct"]), ("serial", 1, 100))
        self.assertEqual(seen[-1]["keep_alive"], 0)
        self.assertIn("send one job at a time", lw_sweep.fmt(res))
        r = self.sweep(4)[1]
        self.assertEqual((r["verdict"], r["best"], r["rising"], r["gain"]), ("parallel", 4, True, 4.0))

    def test_same_mixed_jobs_at_every_level_and_no_repeated_prompt(self):
        _, r, seen = self.sweep(4)
        self.assertEqual(len({(x["jobs"], x["out_tokens"]) for x in r["levels"]}), 1)
        prompts = [b["prompt"] for b in seen if b.get("prompt")]
        self.assertEqual(len({p[:16] for p in prompts}), len(prompts))
        self.assertGreater(len({b["options"]["num_predict"] for b in seen if b.get("prompt")}), 3)

    def test_failed_level_is_shown_and_never_best(self):
        res, r, _ = self.sweep(4, most=2)
        self.assertEqual(r["best"], 2)
        self.assertIn("1 of 8 jobs FAILED: server busy", lw_sweep.fmt(res))

    def test_spill_under_any_spelling_of_the_name(self):
        for name in ("m", "M:latest", "library/m", "registry.ollama.ai/library/m:latest"):
            r = self.sweep(4, name, gpu=0.6)[1]
            self.assertEqual((r["verdict"], r["gpu_pct"], r["others_loaded"]), ("spill", 60, []))
        self.assertNotEqual(lw_sweep.full_name("me/m"), lw_sweep.full_name("m"))

    def test_any_loaded_model_is_refused_the_same_one_too(self):
        for name in ("other:12b", "m:latest"):
            _, r, seen = self.sweep(4, loaded=(name,))
            self.assertIn("busy: %s loaded" % name, r["error"])
            self.assertEqual(seen, [])

    def test_force_leaves_a_loaded_copy_as_it_is(self):
        _, r, seen = self.sweep(1, "M", force=True, loaded=("m:latest",))
        self.assertEqual((r["verdict"], r["ctx"]), ("serial", 8192))
        self.assertEqual({(b.get("keep_alive"), b["options"]["num_ctx"]) for b in seen}, {(None, 8192)})
        for ctx in (512, None):  # too small for the jobs, or an Ollama that does not say
            _, r, seen = self.sweep(1, force=True, loaded=("m:latest",), held_ctx=ctx)
            self.assertIn("unload it first", r["error"])
            self.assertEqual(seen, [])

    def test_a_broken_reply_is_one_line_and_a_finished_run_is_kept(self):
        for e in (http.client.IncompleteRead(b"x"), http.client.BadStatusLine("hi\r\n"), ValueError("x"), OSError("x")):
            res = self.sweep(1, warm=e)[0]
            self.assertEqual((res["ok"], len(lw_sweep.fmt(res).splitlines())), (False, 1))
            self.assertEqual(self.sweep(1, unload=e)[1]["verdict"], "serial")
        for bad in ({"return_value": ([1], None)}, {"side_effect": http.client.BadStatusLine("x")}, {"return_value": (None, "down")}):
            with mock.patch.object(lw, "http_get_json", **bad):
                self.assertRegex(lw_sweep.sweep(REG, ["m"], [1, 2])["rows"][0]["error"], "bad reply|down")


class PartsTest(unittest.TestCase):
    JOBS = [("p%d" % i, 10) for i in range(8)]

    def run_level(self, stream, n, jobs=JOBS):
        def reply(url, body, timeout=None):
            times = stream(body["prompt"]) or [0]
            return {"first_s": 0.1, "tokens": body["options"]["num_predict"], "tps": 50.0, "times": times}
        with mock.patch.object(lw_sweep, "stream", reply):
            return lw_sweep.run_level("u", {"model": "m"}, {"num_ctx": 4096}, jobs, n)

    def test_n_jobs_really_overlap_and_each_runs_once(self):
        gate, sent = threading.Barrier(4, timeout=10), []
        r = self.run_level(lambda prompt: (sent.append(prompt), gate.wait()) and None, 4)  # breaks unless four overlap
        self.assertEqual((r["failed"], r["out_tokens"], sorted(sent)), (0, 80, [p for p, _ in self.JOBS]))

    def test_only_the_time_with_every_caller_busy_counts(self):
        gate, clock = threading.Barrier(2, timeout=10), threading.local()

        def stream(prompt):  # one job per caller; the long one speeds up once it runs alone, at 1 s
            gate.wait()
            clock.now, times = {"a": (1.0, [0.5, 1.0]), "b": (2.0, [0.5, 1.0, 1.2, 1.4])}[prompt]
            return times
        with mock.patch.object(lw_sweep.time, "perf_counter", lambda: getattr(clock, "now", 0.0)):
            r = self.run_level(stream, 2, [("a", 10), ("b", 40)])
        self.assertEqual((r["out_tps"], r["out_tokens"]), (30.0, 50))  # 10 + half of 40 in 1 s, not 50 in 2 s

    def test_lost_jobs_are_counted(self):
        def stream(prompt):
            if prompt in lost:
                raise ValueError("odd reply") if prompt == "p1" else OSError("reset")
        for lost, left in ((("p1", "p2"), 60), ([p for p, _ in self.JOBS], None)):
            r = self.run_level(stream, 2)
            self.assertEqual((r["failed"], r.get("out_tokens")), (len(lost), left))
            self.assertEqual(lw_sweep.judge([r], r, 100)["verdict"], "failed")

    def reply(self, *docs):
        raw = b"\n".join(x if isinstance(x, bytes) else json.dumps(x).encode() for x in docs)
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(raw)):
            return lw_sweep.stream("http://fake", {"model": "m"})

    def test_answer_or_thinking_starts_the_clock(self):
        for field in ("response", "thinking"):
            r = self.reply({field: "x"}, {"done": True, "eval_count": 10, "eval_duration": int(1e9)})
            self.assertEqual((r["tokens"], r["tps"], len(r["times"]), r["first_s"] >= 0), (10, 10.0, 1, True))

    def test_bad_replies_are_errors(self):
        for line, want in (({"response": "x"}, "ended before"), ({"error": "no memory"}, "no memory"), ([1], "not a JSON"),
                           (b"<html>", "Expecting value"), ({"response": "", "done": True, "eval_count": 0}, "no tokens")):
            with self.assertRaisesRegex((OSError, ValueError), want):
                self.reply(line)

    def test_knee_small_gain_and_noise(self):
        for tps, again, gpu, want in (
                ((50, 90, 150, 160), 50, 100, ("parallel", 4)),  # the smallest level near the top
                ((50, 90, 150, 160), 50, None, ("parallel", 4)),  # an unknown GPU share is not a spill
                ((50, 54, 56, 57), 50, 100, ("serial", 1)), ((50, 90, 95, 95), 80, 100, ("serial", 1)),
                ((50, 65, 68, 66), 40, 100, ("serial", 1))):
            rows = [{"level": n, "out_tps": t, "failed": 0} for n, t in zip((1, 2, 4, 8, 1), (*tps, again))]
            r = lw_sweep.judge(rows[:4], rows[4], gpu)
            self.assertEqual((r["verdict"], r["best"]), want)

    def test_bad_input_is_refused(self):
        for args in ("--parallel=", "--parallel=a", "--parallel=0,2", "--parallel=1", "--parallel=-1,2", "--parallel=1,65",
                     "--parallel=1,2 --save", "--parallel=1,2 --predict 0", "--parallel=1,2 --ctx 512"):
            with mock.patch.object(lw, "load_registry", lambda p: REG), self.assertRaises(SystemExit, msg=args) as e:
                lw.main(["bench", "m", *args.split()])
            self.assertIn("bench: --", str(e.exception))
        self.assertEqual(lw_sweep.parse_levels("4,2,2"), [1, 2, 4])
