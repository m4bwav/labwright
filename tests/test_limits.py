# harvestwright: thermalctl https://github.com/ashishpatel26/thermalctl tier - 2026-12-22
"""Why a bench was slow: driver counters and power limits, with a simulated card."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "labwright", "scripts"))
import lw  # noqa: E402
import lw_bench  # noqa: E402

REG = {"hosts": [{"name": "a", "local": True, "services": [{"type": "ollama", "url": "http://fake"}]}]}


class Card:
    """Each request takes one second and adds the given microseconds to the counters."""

    def __init__(self, tps=50.0, heat=0, hw_heat=0, brake=0, cap=900000, limit="200.00", smi=True):
        self.tps, self.add, self.limit, self.smi = tps, (heat, hw_heat, brake, cap), limit, smi
        self.now, self.count = 0.0, [7e9] * 4  # a card that has been up for a while

    def post(self, url, body, timeout=None):
        if body.get("keep_alive") == 0:
            return {}
        self.now += 1
        self.count = [c + a for c, a in zip(self.count, self.add)]
        return {"eval_count": 100, "eval_duration": int(100 / self.tps * 1e9), "prompt_eval_count": 600,
                "prompt_eval_duration": int(3e8)}

    def smi_read(self, argv, timeout=5.0):
        return "%s, 200.00, %s\n" % (self.limit, ", ".join("%d" % c for c in self.count)) if self.smi else None

    def get(self, url, timeout=None):
        return {"models": [{"name": "m", "size": 100, "size_vram": 100}]}, None


class LimitsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        env = mock.patch.dict(os.environ, {"LABWRIGHT_HOME": self.home})
        env.start()
        self.addCleanup(env.stop)

    def bench(self, reg=REG, save=False, force=False, **card):
        c = Card(**card)
        with mock.patch.object(lw_bench, "post", c.post), mock.patch.object(lw, "http_get_json", c.get), \
                mock.patch.object(lw, "run_read_cmd", c.smi_read), \
                mock.patch.object(lw_bench.time, "perf_counter", lambda: c.now):
            res = lw_bench.bench(reg, ["m"], save=save, force=force)
        return res["rows"][0], lw_bench.fmt(res)

    def saved(self):
        try:
            with open(os.path.join(self.home, "bench.json")) as f:
                return json.load(f)["a|m|4096"]
        except FileNotFoundError:
            return None

    def test_heat_is_named_with_its_share_of_the_run(self):
        self.bench(save=True)
        row, text = self.bench(tps=30, heat=250000, hw_heat=400000)
        self.assertEqual((row["verdict"], row["held_pct"]), ("slow", {"heat": 40, "brake": 0, "power_limit": 90}))
        self.assertIn("heat held the clocks down 40% of the run", text)

    def test_brake_and_a_lowered_power_limit(self):
        self.bench(save=True)
        self.assertIn("brake signal held the clocks down 30%", self.bench(tps=30, brake=300000)[1])
        self.assertIn("power limit 120 W, 200 W at the baseline", self.bench(tps=30, limit="120.00")[1])

    def test_an_old_baseline_without_a_limit_uses_the_default(self):
        with open(os.path.join(self.home, "bench.json"), "w") as f:
            json.dump({"a|m|4096": {"decode_tps": 50.0, "prefill_tps": 2000.0}}, f)
        self.assertIn("power limit 120 W, 200 W by default", self.bench(tps=30, limit="120.00")[1])

    def test_a_limit_lowered_on_purpose_is_not_blamed_later(self):
        self.bench(save=True, limit="120.00")
        self.assertEqual(self.saved()["power_limit_w"], 120.0)
        self.assertIn("not heat, not the power limit", self.bench(tps=30, limit="120.00")[1])

    def test_time_at_the_normal_power_limit_is_no_fault(self):
        self.bench(save=True)
        row, text = self.bench(cap=1000000)
        self.assertEqual((row["verdict"], row["held_pct"]["power_limit"], len(text.splitlines())), ("ok", 100, 1))

    def test_a_hot_baseline_is_saved_only_with_force(self):
        text = self.bench(save=True, heat=300000)[1]
        self.assertIn("baseline not saved: heat", text)
        self.assertNotIn("baseline saved", text)
        self.assertIsNone(self.saved())
        self.bench(save=True, force=True, heat=300000)
        self.assertEqual(self.saved()["decode_tps"], 50.0)

    def test_no_reading_no_claim(self):
        self.bench(save=True)
        remote = {"hosts": [{**REG["hosts"][0], "local": False}]}
        for row, text in (self.bench(tps=30, smi=False), self.bench(tps=30, limit="[N/A]"), self.bench(remote, tps=30, heat=400000)):
            self.assertEqual((row["verdict"], row["why"]), ("slow", None))
            self.assertEqual(len(text.splitlines()), 1)

    def test_counters_that_went_back_or_are_missing(self):
        full = dict.fromkeys(lw.CLOCK_COUNTERS, 5e6)
        self.assertEqual(lw_bench.held_pct(full, dict.fromkeys(lw.CLOCK_COUNTERS, 0.0), 1), {})
        one = {**dict.fromkeys(lw.CLOCK_COUNTERS, 0.0), "sw_power_cap": 5e6}
        self.assertEqual(lw_bench.held_pct(one, {**one, "sw_power_cap": 1e6, "sw_thermal_slowdown": 2e6}, 3), {})
        self.assertEqual(lw_bench.held_pct(None, full, 1), {})
        self.assertEqual(lw_bench.held_pct({"sw_power_cap": 0.0}, full, 10), {"power_limit": 50})
        with mock.patch.object(lw, "run_read_cmd", return_value="[N/A], [N/A], 1, [N/A], 3, 4\n"):
            self.assertEqual(lw.gpu_limits(), {"sw_thermal_slowdown": 1.0, "hw_power_brake_slowdown": 3.0, "sw_power_cap": 4.0})

    def test_doctor_names_a_lowered_power_limit(self):
        reg = {"hosts": [{"name": "a", "gpu": {"name": "Card"}}]}
        for limits, notes in (("120.00, 200.00", 1), ("200.00, 200.00", 0), ("[N/A], [N/A]", 0)):
            gpu = lw.parse_gpu("Card, 16384, 100, 0, 40, 20.0, %s\n" % limits, None)
            got = [n for n in lw.doctor(reg, [{"services": [], "gpu": gpu}]) if "power limit is 120 W, default 200 W" in n]
            self.assertEqual(len(got), notes)


if __name__ == "__main__":
    unittest.main()
