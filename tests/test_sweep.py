# harvestwright: time-to-first-token https://github.com/patchy631/time-to-first-token tier - 2026-12-22
"""lw.py bench --parallel against a fake host with a fixed number of slots."""
import http.client
import io
import json
import os
import re
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "labwright", "scripts"))
import lw, lw_bench, lw_sweep  # noqa: E401, E402

REG = {"hosts": [{"name": "a", "services": [{"type": "ollama", "url": "http://fake"}]}]}


class Pool:
    """A fake Ollama host with `slots`; levels over `most` lose a job; `warm` and `unload`: errors those requests raise."""

    def __init__(self, slots, gpu=1.0, loaded=(), most=99, held_ctx=8192, warm=None, unload=None):
        self.slots, self.gpu, self.most, self.warm, self.unload, self.seen = slots, gpu, most, warm, unload, []
        self.loaded = [{"name": m, "size": 100, "size_vram": 100, "context_length": held_ctx} for m in loaded]

    def run_level(self, gen, base, jobs, n, solo):
        self.seen += [{**base, "prompt": p, "options": {**base["options"], "num_predict": k}} for p, k in jobs]
        return {"level": n, "jobs": len(jobs), "failed": int(n > self.most), "error": "server busy", "wall_s": 9.0,
                "out_tokens": sum(k for _, k in jobs), "out_tps": 50.0 * min(n, self.slots), "each_tps": 50.0,
                "alone_tps": 50.0, "first_median_s": 1.0, "first_worst_s": 1.0}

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

    def test_same_mixed_jobs_no_repeated_prompt_and_a_failed_level_is_never_best(self):
        _, r, seen = self.sweep(4)
        self.assertEqual(len({(x["jobs"], x["out_tokens"]) for x in r["levels"]}), 1)
        prompts = [b["prompt"] for b in seen if b.get("prompt")]
        self.assertEqual(len({p[:16] for p in prompts}), len(prompts))
        self.assertGreater(len({b["options"]["num_predict"] for b in seen if b.get("prompt")}), 3)
        self.assertEqual(seen[-1], {"model": "m", "keep_alive": 0})
        self.assertRegex(lw_sweep.fmt(self.sweep(4, most=2)[0]), r"(?s)send 2 at once \(2.00x.*1 of 8 jobs FAILED: server busy")

    def test_spill_under_any_spelling_of_the_name(self):
        for name in ("m", "M:latest", "library/m", "registry.ollama.ai/library/m:latest"):
            r = self.sweep(4, name, gpu=0.6)[1]
            self.assertEqual((r["verdict"], r["gpu_pct"], r["others_loaded"]), ("spill", 60, []))
        self.assertNotEqual(lw_sweep.full_name("me/m"), lw_sweep.full_name("m"))

    def test_any_loaded_model_is_refused_and_force_leaves_the_same_one_as_it_is(self):
        for name in ("other:12b", "m:latest"):
            _, r, seen = self.sweep(4, loaded=(name,))
            self.assertEqual((r["error"], seen), ("busy: %s loaded (wait, or --force)" % name, []))
        _, r, seen = self.sweep(1, "M", force=True, loaded=("m:latest",))
        self.assertEqual((r["verdict"], r["ctx"]), ("serial", 8192))
        self.assertEqual({(b.get("keep_alive"), b["options"]["num_ctx"]) for b in seen}, {(None, 8192)})
        for ctx in (512, None):  # too small for the jobs, or an Ollama that does not say
            _, r, seen = self.sweep(1, force=True, loaded=("m:latest",), held_ctx=ctx)
            self.assertEqual((r["error"], seen), ("loaded with context %s, too small or unknown: unload it first" % (ctx or 0), []))

    def test_a_broken_reply_is_one_line_and_a_finished_run_is_kept(self):
        for e in (http.client.IncompleteRead(b"x"), http.client.BadStatusLine("hi\r\n"), ValueError("x"), OSError("x")):
            res = self.sweep(1, warm=e)[0]
            self.assertEqual((res["ok"], len(lw_sweep.fmt(res).splitlines())), (False, 1))
            self.assertEqual(self.sweep(1, unload=e)[1]["verdict"], "serial")
        for bad in ({"return_value": ([1], None)}, {"side_effect": http.client.BadStatusLine("x")}, {"return_value": (None, "down")}):
            with mock.patch.object(lw, "http_get_json", **bad):
                self.assertRegex(lw_sweep.sweep(REG, ["m"], [1, 2])["rows"][0]["error"], "bad reply|down")

    def simulate(self, slots, levels, predict, para_s):
        """sweep_model on a virtual clock: `slots` jobs at a time in order, `para_s` s per prompt paragraph, 100 tok/s."""
        clock, cond, begun = threading.local(), threading.Condition(), {}

        def stream(url, body, timeout=None):
            tag, n, i = re.match(r"(\w+ (\d+)) job (\d+)|", body["prompt"]).groups()
            if not tag:
                return  # the warm-up
            n, i, free, plan = int(n), int(i), [0.0] * min(slots, int(n)), []
            for paras, share in lw_sweep.MIX * max(2, -(-2 * max(levels) // 4)):  # first come, first served
                begin = min(free)
                free[free.index(begin)] = end = begin + paras * para_s + round(predict * share) / 100
                plan.append((begin, begin + paras * para_s, end))
            rank = sum(job[2] < plan[i][2] for job in plan)
            with cond:  # end only when the callers that ended before have sent their next job: n in flight
                begun[tag] = begun.get(tag, 0) + 1
                cond.notify_all()
                self.assertTrue(cond.wait_for(lambda: begun[tag] >= min(rank + n, len(plan)), 10))
            begin, first, clock.now = plan[i]
            times = [first + x / 100 for x in range(1, body["options"]["num_predict"] + 1)]
            return {"first_s": first - begin, "times": times, "tokens": len(times), "tps": 100.0, "read_s": first - begin}
        with mock.patch.object(lw_sweep.time, "perf_counter", lambda: getattr(clock, "now", 0.0)), \
                mock.patch.object(lw_sweep, "stream", stream), mock.patch.object(lw_bench, "post"), \
                mock.patch.object(lw, "http_get_json", return_value=({}, None)):
            r = lw_sweep.sweep_model("u", "m", 4096, levels, predict)
        self.assertEqual([x["failed"] for x in r["levels"]], [0] * len(levels))
        return r["verdict"], r["best"], round(r["levels"][-1]["out_tps"] / r["one_tps"], 1)

    def test_one_slot_never_gains_whatever_the_prompts_cost_and_two_do(self):
        for para_s in (0.001, 0.05, 1.0):
            for levels in ([1, 2, 3], [1, 2, 4], [1, 7]):
                self.assertEqual(self.simulate(1, levels, 16, para_s), ("serial", 1, 1.0), (levels, para_s))
            self.assertEqual(self.simulate(2, [1, 2, 4], 128, para_s / 5), ("parallel", 2, 2.0))

    def test_lost_jobs_are_counted(self):
        def stream(url, body, timeout=None):
            if body["prompt"] in lost:
                raise ValueError("odd reply") if body["prompt"] == "p1" else OSError("reset")
            return {"first_s": 0.1, "tokens": 10, "tps": 50.0, "times": [0], "read_s": 0.0}
        for lost, left in ((("p1", "p2"), 60), (["p%d" % i for i in range(8)], None)):
            with mock.patch.object(lw_sweep, "stream", stream):
                r = lw_sweep.run_level("u", {"options": {}}, [("p%d" % i, 10) for i in range(8)], 2, {})
            self.assertEqual((r["failed"], r.get("out_tokens")), (len(lost), left))
            self.assertEqual(lw_sweep.judge([r], r, 100)["verdict"], "failed")

    def reply(self, *docs):
        raw = b"\n".join(x if isinstance(x, bytes) else json.dumps(x).encode() for x in docs)
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(raw)):
            return lw_sweep.stream("http://fake", {"model": "m"})

    def test_answer_or_thinking_starts_the_clock_and_bad_replies_are_errors(self):
        for field in ("response", "thinking"):
            r = self.reply({field: "x"}, {"done": True, "eval_count": 10, "eval_duration": int(1e9)})
            self.assertEqual((r["tokens"], r["tps"], len(r["times"]), r["first_s"] >= 0), (10, 10.0, 1, True))
        for line, want in (({"response": "x"}, "ended before"), ({"error": "no memory"}, "no memory"), ([1], "not a JSON"),
                           (b"<html>", "Expecting value"), ({"response": "", "done": True, "eval_count": 0}, "no tokens")):
            with self.assertRaisesRegex((OSError, ValueError), want):
                self.reply(line)
        for decode, read in ((None, 5), (0, 5), (-5, 5), (5, None), (5, 0), (5, -5)):
            with self.assertRaisesRegex(OSError, "no usable"):
                self.reply({"response": "x"}, {"done": True, "eval_count": 9, "eval_duration": decode, "prompt_eval_count": 9, "prompt_eval_duration": read})
        self.reply({"response": "x"}, {"done": True, "eval_count": 1, "eval_duration": 5, "prompt_eval_count": 9, "prompt_eval_cached_count": 9})

    def test_knee_small_gain_and_noise(self):
        for tps, again, gpu, want in (
                ((50, 90, 150, 160), 50, 100, ("parallel", 4)), ((50, 90, 150, 160), 50, None, ("parallel", 4)),
                ((50, 54, 56, 57), 50, 100, ("serial", 1)), ((50, 90, 95, 95), 80, 100, ("noisy", None)),
                ((50, 65, 68, 66), 40, 100, ("serial", 1)), ((0.0, 0.0, 0.0, 0.0), 0.0, 100, ("failed", None))):
            rows = [{"level": n, "out_tps": t, "alone_tps": 0.0, "failed": 0} for n, t in zip((1, 2, 4, 8, 1), (*tps, again))]
            r = lw_sweep.judge(rows[:4], rows[4], gpu)
            self.assertEqual((r["verdict"], r["best"]), want)

    def test_bad_input_is_refused(self):
        for args in ("--parallel=", "--parallel=a", "--parallel=0,2", "--parallel=1", "--parallel=-1,2", "--parallel=1,65",
                     "--parallel=1,2 --save", "--parallel=1,2 --predict 0", "--parallel=1,2 --ctx 512"):
            with mock.patch.object(lw, "load_registry", lambda p: REG), self.assertRaises(SystemExit, msg=args) as e:
                lw.main(["bench", "m", *args.split()])
            self.assertIn("bench: --", str(e.exception))
        self.assertEqual(lw_sweep.parse_levels("4,2,2"), [1, 2, 4])
