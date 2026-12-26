# harvestwright: al-5060ti-bench https://insiderllm.com/guides/ (GPU benchmark guide; full URL in the harvest notes) tier - 2026-12-03
"""lw.py bench against faked /api/generate and /api/ps: rates, guard, baseline verdicts."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "labwright", "scripts"))
import lw  # noqa: E402
import lw_bench  # noqa: E402

URL = "http://fake-ollama"
REG = {"hosts": [{"name": "a", "services": [{"type": "ollama", "url": URL}]}]}


def fake(loaded=(), decode=50.0, gpu=1.0, prompt=600):
    calls = []

    def post(url, body, timeout=None):
        calls.append(body)
        if body.get("keep_alive") == 0:
            return {}
        # 100 tokens in 1e9/decode ns -> decode tok/s; 600 prompt tokens at 2000 tok/s
        return {"eval_count": 100, "eval_duration": int(100 / decode * 1e9),
                "prompt_eval_count": prompt, "prompt_eval_duration": int(prompt / 2000 * 1e9)}

    def get(url, timeout=None):
        models = [{"name": m, "size": 100, "size_vram": 100} for m in loaded]
        models.append({"name": "m:8b", "size": 100, "size_vram": int(100 * gpu)})
        return {"models": models}, None
    return post, get, calls


class BenchTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"LABWRIGHT_HOME": self.home})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def run_bench(self, loaded=(), decode=50.0, gpu=1.0, prompt=600, **kw):
        post, get, calls = fake(loaded, decode, gpu, prompt)
        with mock.patch.object(lw_bench, "post", post), mock.patch.object(lw, "http_get_json", get):
            return lw_bench.bench(REG, ["m:8b"], **kw), calls

    def test_rates_and_new(self):
        res, calls = self.run_bench()
        r = res["rows"][0]
        self.assertEqual((r["decode_tps"], r["prefill_tps"], r["gpu_pct"], r["verdict"]), (50.0, 2000.0, 100, "new"))
        self.assertEqual(len(calls), 5)  # warm-up + 3 runs + unload
        self.assertEqual(calls[-1]["keep_alive"], 0)
        self.assertNotEqual(calls[1]["prompt"], calls[2]["prompt"])  # nonce defeats the prefix cache

    def test_sizes_that_measure_nothing_are_refused(self):
        for kw in ({"ctx": 0}, {"ctx": -1}, {"runs": 0}, {"predict": 0}, {"predict": -1}):
            with self.assertRaisesRegex(SystemExit, "--%s must be 1 or more" % next(iter(kw))):
                self.run_bench(**kw)

    def test_cut_prompt_is_an_error_and_never_a_baseline(self):
        for tokens in (3, 258):
            res, calls = self.run_bench(ctx=512, save=True, prompt=tokens)
            self.assertIn("only %d tokens of the prompt" % tokens, res["rows"][0]["error"])
            self.assertFalse(res["ok"] or res["saved"])
            self.assertEqual(calls[-1]["keep_alive"], 0)  # unloaded all the same
        self.assertTrue(self.run_bench(ctx=1024)[0]["ok"])

    def test_save_then_slow_and_ok(self):
        self.run_bench(save=True)
        with open(os.path.join(self.home, "bench.json")) as f:
            self.assertEqual(json.load(f)["a|m:8b|4096"]["decode_tps"], 50.0)
        self.assertEqual(self.run_bench(decode=45.0)[0]["rows"][0]["verdict"], "ok")
        res, _ = self.run_bench(decode=30.0)
        self.assertEqual(res["rows"][0]["verdict"], "slow")
        self.assertFalse(res["ok"])

    def test_spill(self):
        res, _ = self.run_bench(gpu=0.6)
        self.assertEqual(res["rows"][0]["verdict"], "spill")

    def test_busy_guard(self):
        res, calls = self.run_bench(loaded=("other:12b",))
        self.assertIn("busy", res["rows"][0]["error"])
        self.assertEqual(calls, [])
        self.assertEqual(self.run_bench(loaded=("other:12b",), force=True)[0]["rows"][0]["verdict"], "new")

    def test_cli(self):
        post, get, _ = fake()
        with mock.patch.object(lw_bench, "post", post), mock.patch.object(lw, "http_get_json", get), \
                mock.patch.object(lw, "load_registry", lambda p: REG), mock.patch("builtins.print") as pr:
            self.assertEqual(lw.main(["bench", "m:8b"]), 0)
        self.assertIn("decode 50.0 tok/s", pr.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
