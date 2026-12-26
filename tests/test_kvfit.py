# harvestwright: al-kv-cache https://insiderllm.com/guides/kv-cache-optimization-guide/ tier - 2026-12-03
"""lw.py kvfit against a faked /api/show, /api/tags and /api/ps (model_info values from a 16 GB card)."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "labwright", "scripts"))
import lw  # noqa: E402
import lw_kvfit  # noqa: E402

URL = "http://fake-ollama"
SHOW = {
    "llama3.1:8b": {"general.architecture": "llama", "llama.attention.head_count": 32,
                    "llama.attention.head_count_kv": 8, "llama.block_count": 32,
                    "llama.context_length": 131072, "llama.embedding_length": 4096},
    "granite4.2:8b": {"general.architecture": "granite", "granite.attention.head_count": 32,
                      "granite.attention.head_count_kv": 8, "granite.block_count": 40,
                      "granite.context_length": 131072, "granite.embedding_length": 4096},
}
WEIGHTS = {"llama3.1:8b": 4920753328, "granite4.2:8b": 5347929757}
BASE = {"llama3.1:8b": 5280104447, "granite4.2:8b": 5900630752}  # measured size at num_ctx 4096
REG = {"hosts": [{"name": "a", "services": [{"type": "ollama", "url": URL}]}]}


def fake_get(loaded):
    def get(url, timeout=None):
        if url.endswith("/api/tags"):
            return {"models": [{"name": m, "size": s} for m, s in WEIGHTS.items()]}, None
        if url.endswith("/api/ps"):
            return {"models": [{"name": m, "size": BASE[m], "size_vram": BASE[m], "context_length": 4096}
                               for m in loaded]}, None
        return None, "HTTP 404"
    return get


class KvFit(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"OLLAMA_KV_CACHE_TYPE": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_cache_type(self):
        svc = {"kv_cache": "q8_0"}
        self.assertEqual(lw_kvfit.kv_type(svc, False), ("q8_0", "registry"))
        self.assertEqual(lw_kvfit.kv_type(svc, False, "f16"), ("f16", "--kv"))
        with mock.patch.dict(os.environ, {"OLLAMA_KV_CACHE_TYPE": " Q4_0 "}):
            self.assertEqual(lw_kvfit.kv_type({}, True), ("q4_0", "OLLAMA_KV_CACHE_TYPE"))
            self.assertEqual(lw_kvfit.kv_type({}, False), ("f16", "assumed"))  # this machine's variable says nothing about another
        with mock.patch.dict(os.environ, {"OLLAMA_KV_CACHE_TYPE": "q6_K"}):
            self.assertEqual(lw_kvfit.kv_type({}, True), ("f16", "assumed"))

    def test_growth_matches_the_measured_sizes(self):
        # llama3.1:8b on a 16 GB card, 4096 to 32768 tokens, GB (2026-12-25)
        for kind, grew in (("f16", 3.934), ("q8_0", 2.172), ("q4_0", 1.234)):
            told = (lw_kvfit.KV_SHARE[kind] + lw_kvfit.BUFFER) * 131072 * 28672 / 1e9
            self.assertTrue(grew <= told <= 1.2 * grew, (kind, told))

    def test_a_size_taken_under_another_type_is_not_a_base(self):
        # granite4.2:8b loaded at 65536 on a q8_0 server is 11.2 GB; read as f16 its size at 4096 would be 0.13 GB
        def get(url, timeout=None):
            if url.endswith("/api/ps"):
                return {"models": [{"name": "granite4.2:8b", "size": 11198000000, "size_vram": 11198000000, "context_length": 65536}]}, None
            return fake_get(())(url)
        for kind, src, ctx in (("f16", "estimate", 32768), ("q8_0", "measured", 65536)):
            with mock.patch.object(lw_kvfit, "show", lambda base, m: SHOW.get(m)), mock.patch.object(lw, "http_get_json", get):
                r = lw_kvfit.kvfit(REG, [], kv=kind)["rows"][0]
            self.assertEqual((r["base_src"], r["fit_ctx"]), (src, ctx))

    def test_budget_must_be_a_size(self):
        for b in (0, -5, float("nan")):
            with self.assertRaises(SystemExit):
                lw_kvfit.kvfit(REG, ["llama3.1:8b"], budget_gb=b)

    def test_registry_type_is_checked(self):
        for kind, bad in (("q8_0", 0), ("F16", 0), ("", 0), (None, 0), ("q6_K", 1), (8, 1), (True, 1)):
            reg = {"hosts": [{"name": "a", "services": [{"type": "ollama", "url": URL, "kv_cache": kind}]}]}
            self.assertEqual(sum("kv_cache" in p for p in lw.validate(reg)), bad, kind)

    def test_quantized_cache_fits_more(self):
        with mock.patch.object(lw_kvfit, "show", lambda base, m: SHOW.get(m)), \
             mock.patch.object(lw, "http_get_json", fake_get(["granite4.2:8b"])):
            got = [lw_kvfit.kvfit(REG, [], kv=k)["rows"][0]["fit_ctx"] for k in ("f16", "q8_0", "q4_0")]
        self.assertEqual(got, [32768, 65536, 131072])

    def run_kvfit(self, models, loaded=()):
        with mock.patch.object(lw_kvfit, "show", lambda base, m: SHOW.get(m)), \
             mock.patch.object(lw, "http_get_json", fake_get(loaded)):
            return {r["model"]: r for r in lw_kvfit.kvfit(REG, models)["rows"]}

    def test_named_models_estimated(self):
        rows = self.run_kvfit(["llama3.1:8b", "granite4.2:8b"])
        self.assertEqual(rows["llama3.1:8b"]["fit_ctx"], 65536)
        self.assertEqual(rows["granite4.2:8b"]["fit_ctx"], 32768)
        self.assertEqual(rows["llama3.1:8b"]["kv_kib_per_token"], 128.0)
        self.assertEqual(rows["granite4.2:8b"]["base_src"], "estimate")

    def test_loaded_models_measured(self):
        rows = self.run_kvfit([], loaded=["llama3.1:8b", "granite4.2:8b"])
        self.assertEqual({m: r["fit_ctx"] for m, r in rows.items()}, {"llama3.1:8b": 65536, "granite4.2:8b": 32768})
        self.assertEqual(rows["llama3.1:8b"]["base_src"], "measured")

    def test_budget_and_unknown_model(self):
        with mock.patch.object(lw_kvfit, "show", lambda base, m: SHOW.get(m)), \
             mock.patch.object(lw, "http_get_json", fake_get(())):
            r = lw_kvfit.kvfit(REG, ["llama3.1:8b", "nope"], budget_gb=10)["rows"]
        self.assertEqual(r[0]["fit_ctx"], 32768)
        self.assertIn("error", r[1])

    def test_cli_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "hosts.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(REG, f)
            out = io.StringIO()
            with mock.patch.object(lw_kvfit, "show", lambda base, m: SHOW.get(m)), \
                 mock.patch.object(lw, "http_get_json", fake_get(["llama3.1:8b"])), redirect_stdout(out):
                self.assertEqual(lw.main(["--hosts", p, "kvfit"]), 0)
        self.assertIn("a llama3.1:8b: kv=128.0 KiB/token (f16, assumed)", out.getvalue())
        self.assertIn("fit ctx=65536", out.getvalue())


if __name__ == "__main__":
    unittest.main()
