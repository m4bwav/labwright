# harvestwright: al-5060ti-bench https://insiderllm.com/guides/ (GPU benchmark guide; full URL in the harvest notes, kept out for the leak test) tier - 2026-12-03
# harvestwright: thermalctl https://github.com/ashishpatel26/thermalctl tier - 2026-12-22 (why a run was slow; idea only)
"""labwright bench: decode and prefill tok/s per Ollama model on a fixed prompt, against a stored baseline.

Kept out of lw.py because it loads a model (POST /api/generate) and unloads it after
(keep_alive 0). Guard: refuses when another model is loaded on that host, unless --force,
so a bench never fights a running job for the GPU.

Each run sends the same ~600-token prompt with a fresh nonce up front (Ollama would
otherwise reuse the cached prefix and report almost no prefill), temperature 0, a fixed
num_predict and num_ctx. One warm-up run loads the model and is not counted. Decode
tok/s = eval_count / eval_duration, prefill tok/s = prompt_eval_count /
prompt_eval_duration; the median of the counted runs is reported with the GPU share from
/api/ps. Baselines live in $LABWRIGHT_HOME/bench.json keyed "host|model|ctx"; a run
is `spill` when the GPU share is under 100%, `slow` when decode is under (1 - tol) x
baseline, else `ok` (or `new` with no baseline). --save writes the medians as the baseline.

On a local NVIDIA host each row also says what held the card back during the counted runs: the driver
counts the time it kept the clocks down for heat, for the power supply's brake signal and for the power
limit. A `slow` row names heat, the brake or a power limit lower than at the baseline, or says that none
of them explains it. Time at the normal power limit is no fault, a busy card spends much of its life there,
so it is only in the JSON. A baseline from a hot card would hide the next slowdown: it is not saved without --force.
"""
from __future__ import annotations

import json
import os
import statistics
import time
import urllib.request

import lw

PARA = ("The lab keeps a log of every run: which model, which card, how long the prompt was, how many "
        "tokens came back and how fast. A slow day usually means a model spilled layers to the CPU, a "
        "second job held memory, or a driver update changed the clocks. ")
PROMPT = PARA * 12 + "\nSummarize the log policy above in five numbered points."


def post(url: str, body: dict, timeout: float = 600.0) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def rates(resp: dict) -> tuple[float, float]:
    d = (resp.get("eval_count") or 0) / max(resp.get("eval_duration") or 1, 1) * 1e9
    p = (resp.get("prompt_eval_count") or 0) / max(resp.get("prompt_eval_duration") or 1, 1) * 1e9
    return d, p


def baseline_path() -> str | None:
    home = os.environ.get("LABWRIGHT_HOME")
    return os.path.join(home, "bench.json") if home else None


def load_baseline() -> dict:
    p = baseline_path()
    if p and os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_baseline(data: dict) -> str | None:
    p = baseline_path()
    if not p:
        return None
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    return p


def verdict(row: dict, base: dict | None, tol: float) -> str:
    if row.get("gpu_pct") is not None and row["gpu_pct"] < 100:
        return "spill"
    if not base:
        return "new"
    return "slow" if row["decode_tps"] < (1 - tol) * base["decode_tps"] else "ok"


HELD_PCT = 5  # heat or brake below this share of the run is not worth a word


def held_pct(before: dict | None, after: dict | None, seconds: float) -> dict:
    """Share of the run, in percent, that the driver held the clocks down, per cause. Heat has two counters that can overlap."""
    diff = {c: after[c] - before[c] for c in lw.CLOCK_COUNTERS if c in (before or {}) and c in (after or {})}
    if any(d < 0 for d in diff.values()):
        return {}  # the driver was reset meanwhile, and a counter that stands at 0 does not show it: no claim
    share = {c: min(100, round(d / 1e4 / max(seconds, 1e-9))) for c, d in diff.items()}
    heat = [share[c] for c in ("sw_thermal_slowdown", "hw_thermal_slowdown") if c in share]
    out = {"heat": max(heat)} if heat else {}
    return out | {k: share[c] for k, c in (("brake", "hw_power_brake_slowdown"), ("power_limit", "sw_power_cap")) if c in share}


def why_slow(row: dict, base: dict) -> str | None:
    """What held the card back in a slow run; None when nothing was read."""
    held, now = row.get("held_pct") or {}, row.get("power_limit_w")
    causes = []
    if held.get("heat", 0) >= HELD_PCT:
        causes.append("heat held the clocks down %d%% of the run: let it cool, check fans and dust" % held["heat"])
    if held.get("brake", 0) >= HELD_PCT:
        causes.append("the power supply's brake signal held the clocks down %d%% of the run" % held["brake"])
    normal, label = (base["power_limit_w"], "at the baseline") if base.get("power_limit_w") else (row.get("power_default_w"), "by default")
    if now and normal and now < normal - 1:
        causes.append("power limit %.0f W, %.0f W %s" % (now, normal, label))
    if causes:
        return "; ".join(causes)
    return "not heat, not the power limit: check for another job, a driver or an Ollama change" if "heat" in held and now else None


def check_sizes(ctx: int, runs: int, predict: int) -> None:
    """Refuse sizes that measure nothing: Ollama takes num_ctx 0 for a few tokens and num_predict 0 or less for no limit."""
    bad = [name for name, v in (("--ctx", ctx), ("--runs", runs), ("--predict", predict)) if v < 1]
    if bad:
        raise SystemExit("bench: %s must be 1 or more" % ", ".join(bad))


def bench_model(url: str, model: str, ctx: int, runs: int, predict: int, local: bool = False) -> dict:
    gen = url + "/api/generate"
    opts = {"num_ctx": ctx, "num_predict": predict, "temperature": 0, "seed": 1}
    dec, pre, tokens, before, t0 = [], [], 0, None, 0.0
    try:
        for i in range(runs + 1):
            r = post(gen, {"model": model, "prompt": "Run %d.\n%s" % (i, PROMPT), "stream": False,
                           "options": opts, "keep_alive": "5m"})
            if i == 0:  # warm-up: includes the load
                before, t0 = lw.gpu_limits() if local else None, time.perf_counter()
                continue
            d, p = rates(r)
            dec.append(d)
            pre.append(p)
            tokens = r.get("prompt_eval_count") or tokens
            if 0 < tokens < len(PROMPT.split()):  # every word takes a token or more: Ollama cut the prompt to fit
                return {"model": model, "error": "only %d tokens of the prompt were read at ctx %d, so the speeds would mean "
                                                 "nothing: use --ctx 1024 or more" % (tokens, ctx)}
        seconds, after = time.perf_counter() - t0, lw.gpu_limits() if local else None
        ps, _ = lw.http_get_json(url + "/api/ps")
        gpu = None
        for m in (ps or {}).get("models") or []:
            if m.get("name") == model and m.get("size"):
                gpu = round(100 * (m.get("size_vram") or 0) / m["size"])
    except OSError as e:
        return {"model": model, "error": str(e)}
    finally:
        try:
            post(gen, {"model": model, "keep_alive": 0}, timeout=60)
        except OSError:
            pass
    limits = {k: after[k] for k in ("power_limit_w", "power_default_w") if k in after} if after else {}
    return {"model": model, "ctx": ctx, "runs": runs, "prompt_tokens": tokens, "held_pct": held_pct(before, after, seconds), **limits,
            "decode_tps": round(statistics.median(dec), 1), "prefill_tps": round(statistics.median(pre), 1),
            "decode_all": [round(x, 1) for x in dec], "gpu_pct": gpu}


def bench(reg: dict, models: list[str], host: str | None = None, ctx: int = 4096, runs: int = 3,
          predict: int = 128, tol: float = 0.2, save: bool = False, force: bool = False) -> dict:
    check_sizes(ctx, runs, predict)
    base = load_baseline()
    rows, ok, wrote = [], True, False
    for h in reg.get("hosts", []):
        if host and h.get("name") != host:
            continue
        for svc in h.get("services", []):
            if svc.get("type") != "ollama":
                continue
            url = svc["url"].rstrip("/")
            ps, err = lw.http_get_json(url + "/api/ps")
            if err:
                rows.append({"host": h.get("name"), "error": err})
                ok = False
                continue
            busy = [m.get("name") for m in (ps or {}).get("models") or [] if m.get("name") not in models]
            if busy and not force:
                rows.append({"host": h.get("name"), "error": "busy: %s loaded (wait, or --force)" % ", ".join(busy)})
                ok = False
                continue
            for m in models:
                r = {"host": h.get("name"), **bench_model(url, m, ctx, runs, predict, bool(h.get("local")))}
                if "error" not in r:
                    key = "%s|%s|%d" % (r["host"], m, ctx)
                    b = base.get(key)
                    r["baseline_decode_tps"] = b["decode_tps"] if b else None
                    r["verdict"] = verdict(r, b, tol)
                    if r["verdict"] == "slow":
                        r["why"] = why_slow(r, b)
                    hot = r["held_pct"].get("heat", 0) >= HELD_PCT and not force
                    if save and hot:
                        r["not_saved"] = "heat held the clocks down %d%% of the run; run again when cool, or --force" % r["held_pct"]["heat"]
                    elif save and r["verdict"] != "spill":
                        base[key] = {"decode_tps": r["decode_tps"], "prefill_tps": r["prefill_tps"]}
                        if "power_limit_w" in r:
                            base[key]["power_limit_w"] = r["power_limit_w"]
                        wrote = True
                ok = ok and r.get("verdict") in ("ok", "new")
                rows.append(r)
    saved = save_baseline(base) if wrote else None
    return {"ok": ok, "ctx": ctx, "tol": tol, "rows": rows, "saved": saved}


def fmt(res: dict) -> str:
    if not res["rows"]:
        return "bench: no Ollama service matched"
    lines = []
    for r in res["rows"]:
        if "error" in r:
            lines.append("%s %s: %s" % (r["host"], r.get("model", ""), r["error"]))
            continue
        b = r["baseline_decode_tps"]
        lines.append("%s %s ctx=%d: decode %.1f tok/s, prefill %.0f tok/s (%d prompt tokens), gpu=%s%% -> %s%s"
                     % (r["host"], r["model"], r["ctx"], r["decode_tps"], r["prefill_tps"], r["prompt_tokens"],
                        r["gpu_pct"], r["verdict"], "" if b is None else " (baseline %.1f)" % b))
        if r.get("why"):
            lines.append("  " + r["why"])
        if r.get("not_saved"):
            lines.append("  baseline not saved: " + r["not_saved"])
    if res.get("saved"):
        lines.append("baseline saved: " + res["saved"])
    return "\n".join(lines)
