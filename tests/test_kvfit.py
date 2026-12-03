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
        self.assertIn("a llama3.1:8b: kv=128.0 KiB/token", out.getvalue())
        self.assertIn("fit ctx=65536", out.getvalue())


if __name__ == "__main__":
    unittest.main()
