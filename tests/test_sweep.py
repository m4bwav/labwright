# harvestwright: time-to-first-token https://github.com/patchy631/time-to-first-token tier - 2026-12-22
"""lw.py bench --parallel against a fake host with a fixed number of slots."""
import io
import json
import os
import sys
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "labwright", "scripts"))
import lw  # noqa: E402
import lw_bench  # noqa: E402
import lw_sweep  # noqa: E402


class Pool:
    """A fake Ollama host: up to `slots` jobs run at once, the rest wait; levels over `most` lose a job."""

    def __init__(self, slots, gpu=1.0, loaded=(), most=99):
        self.slots, self.gpu, self.loaded, self.most, self.seen = slots, gpu, loaded, most, []

    def run_level(self, gen, base, opts, jobs, n):
        self.seen += [{"prompt": p, "options": {"num_predict": k}} for p, k in jobs]
        first = 1.0 * max(1, n / self.slots)
        return {"level": n, "jobs": len(jobs), "failed": int(n > self.most), "error": "server busy", "wall_s": 9.0,
                "out_tokens": sum(k for _, k in jobs), "out_tps": 50.0 * min(n, self.slots), "each_tps": 50.0,
                "first_median_s": first, "first_worst_s": first}

    def post(self, url, body, timeout=None):
        self.seen.append(body)
        return {"first_s": 0.1, "tokens": 8, "tps": 50.0}

    def get(self, url, timeout=None):
        models = [{"name": m, "size": 100, "size_vram": 100} for m in self.loaded]
        if self.seen:
            models.append({"name": "m:latest", "size": 100, "size_vram": int(100 * self.gpu)})
        return {"models": models}, None


class SweepTest(unittest.TestCase):
    def sweep(self, slots, levels=(1, 2, 4), **kw):
        pool = Pool(slots, **kw)
        reg = {"hosts": [{"name": "a", "services": [{"type": "ollama", "url": "http://fake"}]}]}
        with mock.patch.object(lw_sweep, "run_level", pool.run_level), mock.patch.object(lw_sweep, "stream", pool.post), \
                mock.patch.object(lw_bench, "post", pool.post), mock.patch.object(lw, "http_get_json", pool.get):
            return lw_sweep.sweep(reg, ["m"], list(levels)), pool.seen

    def test_one_slot_is_serial(self):
        res, seen = self.sweep(1)
        r = res["rows"][0]
        self.assertEqual((r["verdict"], r["best"], r["gpu_pct"]), ("serial", 1, 100))
        self.assertEqual(seen[-1]["keep_alive"], 0)
        self.assertIn("send one job at a time", lw_sweep.fmt(res))

    def test_slots_give_parallel(self):
        r = self.sweep(4)[0]["rows"][0]
        self.assertEqual((r["verdict"], r["best"], r["rising"], r["gain"]), ("parallel", 4, True, 4.0))

    def test_same_mixed_jobs_at_every_level_and_no_repeated_prompt(self):
        res, seen = self.sweep(4)
        self.assertEqual(len({(x["jobs"], x["out_tokens"]) for x in res["rows"][0]["levels"]}), 1)
        prompts = [b["prompt"] for b in seen if b.get("prompt")]
        self.assertEqual(len({p[:16] for p in prompts}), len(prompts))
        self.assertGreater(len({b["options"]["num_predict"] for b in seen if b.get("prompt")}), 3)

    def test_failed_level_is_shown_and_never_best(self):
        res, _ = self.sweep(4, most=2)
        self.assertEqual(res["rows"][0]["best"], 2)
        self.assertIn("1 of 8 jobs FAILED: server busy", lw_sweep.fmt(res))

    def test_spill_and_busy(self):
        self.assertEqual(self.sweep(4, gpu=0.6)[0]["rows"][0]["verdict"], "spill")
        res, seen = self.sweep(4, loaded=("other:12b",))
        self.assertIn("busy: other:12b", res["rows"][0]["error"])
        self.assertEqual(seen, [])

    def test_a_model_loaded_before_the_run_stays_loaded(self):
        res, seen = self.sweep(1, loaded=("m:latest",))
        self.assertEqual(res["rows"][0]["verdict"], "serial")
        self.assertFalse([b for b in seen if b.get("keep_alive") == 0])

    def test_dead_host(self):
        reg = {"hosts": [{"name": "a", "services": [{"type": "ollama", "url": "http://fake"}]}]}
        with mock.patch.object(lw, "http_get_json", return_value=(None, "down")):
            self.assertFalse(lw_sweep.sweep(reg, ["m"], [1, 2])["ok"])


class RunLevelTest(unittest.TestCase):
    JOBS = [("p%d" % i, 10) for i in range(8)]

    def run_level(self, stream, n):
        with mock.patch.object(lw_sweep, "stream", stream):
            return lw_sweep.run_level("u", {"model": "m"}, {"num_ctx": 4096}, self.JOBS, n)

    def test_n_jobs_really_overlap_and_each_runs_once(self):
        gate, sent = threading.Barrier(4, timeout=10), []

        def stream(url, body, timeout=None):
            sent.append(body["prompt"])
            gate.wait()  # breaks unless four jobs are in flight together
            return {"first_s": 0.1, "tokens": body["options"]["num_predict"], "tps": 50.0}
        r = self.run_level(stream, 4)
        self.assertEqual((r["failed"], r["out_tokens"], sorted(sent)), (0, 80, [p for p, _ in self.JOBS]))

    def test_lost_jobs_are_counted(self):
        def stream(url, body, timeout=None):
            if body["prompt"] in lost:
                raise ValueError("odd reply") if body["prompt"] == "p1" else OSError("reset")
            return {"first_s": 0.1, "tokens": 10, "tps": 50.0}
        for lost, left in ((("p1", "p2"), 60), ([p for p, _ in self.JOBS], None)):
            r = self.run_level(stream, 2)
            self.assertEqual((r["failed"], r.get("out_tokens")), (len(lost), left))
            self.assertEqual(lw_sweep.judge([r], r, 100)["verdict"], "failed")


class StreamTest(unittest.TestCase):
    def reply(self, *docs):
        raw = b"\n".join(x if isinstance(x, bytes) else json.dumps(x).encode() for x in docs)
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(raw)):
            return lw_sweep.stream("http://fake", {"model": "m"})

    def test_answer_or_thinking_starts_the_clock(self):
        end = {"done": True, "eval_count": 10, "eval_duration": int(1e9)}
        for field in ("response", "thinking"):
            r = self.reply({field: "x"}, end)
            self.assertEqual((r["tokens"], r["tps"]), (10, 10.0))
            self.assertGreaterEqual(r["first_s"], 0)

    def test_bad_replies_are_errors(self):
        for lines, want in ((({"response": "x"},), "ended before"), (({"error": "no memory"},), "no memory"),
                            ((b"<html>",), "Expecting value"), (({"response": "", "done": True, "eval_count": 0},), "no tokens")):
            with self.assertRaisesRegex((OSError, ValueError), want):
                self.reply(*lines)


class JudgeTest(unittest.TestCase):
    def verdict(self, tps, again, gpu=100):
        rows = [{"level": n, "out_tps": t, "failed": 0} for n, t in zip((1, 2, 4, 8, 1), (*tps, again))]
        r = lw_sweep.judge(rows[:4], rows[4], gpu)
        return r["verdict"], r["best"]

    def test_knee_is_the_smallest_level_near_the_top(self):
        for gpu in (100, None):  # an unknown GPU share is not a spill
            self.assertEqual(self.verdict((50, 90, 150, 160), 50, gpu), ("parallel", 4))

    def test_small_gain_or_gain_inside_the_noise_is_serial(self):
        self.assertEqual(self.verdict((50, 54, 56, 57), 50), ("serial", 1))
        self.assertEqual(self.verdict((50, 90, 95, 95), 80), ("serial", 1))
        self.assertEqual(self.verdict((50, 65, 68, 66), 40), ("serial", 1))


class CliTest(unittest.TestCase):
    def main(self, *args):
        with mock.patch.object(lw, "load_registry", lambda p: {"hosts": []}), mock.patch("builtins.print"):
            return lw.main(["bench", "m", *args])

    def test_bad_input_is_refused(self):
        for args in (["--parallel", ""], ["--parallel", "a"], ["--parallel", "0,2"], ["--parallel", "1"],
                     ["--parallel=-1,2"], ["--parallel", "1,65"], ["--parallel", "1,2", "--save"],
                     ["--parallel", "1,2", "--predict", "0"], ["--parallel", "1,2", "--ctx", "512"]):
            with self.assertRaises(SystemExit, msg=args) as e:
                self.main(*args)
            self.assertIn("bench: --", str(e.exception))
        self.assertEqual(lw_sweep.parse_levels("4,2,2"), [1, 2, 4])


if __name__ == "__main__":
    unittest.main()
