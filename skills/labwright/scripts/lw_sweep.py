# harvestwright: time-to-first-token https://github.com/patchy631/time-to-first-token tier - 2026-12-22
"""labwright bench --parallel: how many requests at once an Ollama host really serves.

One load level is an anecdote: a server set to one slot takes eight requests and answers
them one after the other, so the caller gains nothing and most of them only wait. This
sends the same mixed batch of jobs (short and long prompts, short and long answers) at each
level N, with N callers that each send their next job when the last one ends, and reports:

- out tok/s: all output tokens of the batch / wall time of the batch (the whole host)
- first token: seconds from sending a job to its first streamed token, queue wait
  included, as median and worst (a batch this small has no honest p95)
- each: median decode tok/s of a single job while the others run

Level 1 runs twice, first and last. The gap between the two is the noise, and a level counts
as a gain only above the faster level 1 by twice that noise and at least MIN_GAIN.
Verdicts: `serial` (no level gains: send one at a time), `parallel` (send `best` at once:
the smallest level within KNEE of the top one), `spill` (the model is not 100% on the GPU;
Ollama multiplies num_ctx by its slots) and `failed` (a level-1 job failed).

Like bench it loads the model, unloads it after, and refuses while another model is loaded.
A model that was loaded before the run stays loaded: another job may be using it.
"""
from __future__ import annotations

import json
import statistics
import threading
import time
import urllib.request

import lw
import lw_bench

MIN_GAIN = 0.15  # a level must beat one-at-a-time by this share before it counts
KNEE = 0.9       # the smallest level that reaches this share of the best throughput wins
MAX_LEVEL = 64
PROMPT_ROOM = 1000  # tokens to leave for the longest prompt (about 750)
# (paragraphs of prompt, share of --predict): uniform lengths would hide the waiting
MIX = ((2, 1.0), (12, 0.25), (6, 0.5), (12, 1.0))
ASK = "\nWrite a long, detailed essay about the log policy above. Do not stop early."


def parse_levels(text: str) -> list[int]:
    """'1,2,4' -> [1, 2, 4]; sorted, no repeats, level 1 always in."""
    try:
        levels = {int(x) for x in text.split(",")}
    except ValueError:
        raise SystemExit("bench: --parallel wants whole numbers such as 1,2,4, not %r" % text) from None
    if min(levels) < 1 or max(levels) > MAX_LEVEL:
        raise SystemExit("bench: --parallel levels must be 1 to %d" % MAX_LEVEL)
    if levels == {1}:
        raise SystemExit("bench: --parallel needs a level above 1 to compare with, such as 1,2,4")
    return sorted(levels | {1})


def check_sizes(ctx: int, predict: int) -> None:
    if predict < 8:
        raise SystemExit("bench: --parallel needs --predict 8 or more")
    if ctx < PROMPT_ROOM + predict:
        raise SystemExit("bench: --ctx %d is too small for the longest job; use %d or more" % (ctx, PROMPT_ROOM + predict))


def full_name(model: str) -> str:
    """Ollama lists an untagged model as NAME:latest."""
    return model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"


def stream(url: str, body: dict, timeout: float = 600.0) -> dict:
    """One streamed /api/generate: {first_s, tokens, tps}. Raises OSError on any failure."""
    req = urllib.request.Request(url, data=json.dumps({**body, "stream": True}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    t0, first = time.perf_counter(), None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for line in r:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except ValueError:
                raise OSError("reply is not JSON lines") from None
            if d.get("error"):
                raise OSError(d["error"])
            if first is None and (d.get("response") or d.get("thinking")):
                first = time.perf_counter() - t0
            if d.get("done"):
                n = d.get("eval_count") or 0
                if first is None or not n:
                    raise OSError("the model returned no tokens")
                return {"first_s": first, "tokens": n, "tps": lw_bench.rates(d)[0]}
    raise OSError("the stream ended before the reply was done")


def jobs_for(count: int, predict: int, tag: str) -> list[tuple[str, int]]:
    """(prompt, num_predict) per job; the tag up front defeats the prefix cache."""
    out = []
    for i in range(count):
        paras, share = MIX[i % len(MIX)]
        out.append(("%s job %d.\n%s%s" % (tag, i, lw_bench.PARA * paras, ASK), max(1, round(predict * share))))
    return out


def run_level(gen: str, base: dict, opts: dict, jobs: list[tuple[str, int]], n: int) -> dict:
    todo, done, errors, lock = list(jobs), [], [], threading.Lock()

    def caller():
        while True:
            with lock:
                if not todo:
                    return
                prompt, predict = todo.pop(0)
            try:
                r = stream(gen, {**base, "prompt": prompt, "options": {**opts, "num_predict": predict}})
                with lock:
                    done.append(r)
            except Exception as e:  # a lost job must be counted, not vanish with its thread
                with lock:
                    errors.append(str(e) or type(e).__name__)

    t0 = time.perf_counter()
    threads = [threading.Thread(target=caller, daemon=True) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = max(time.perf_counter() - t0, 1e-9)
    row = {"level": n, "jobs": len(jobs), "failed": len(errors), "wall_s": round(wall, 2)}
    if errors:
        row["error"] = errors[0]
    if done:
        firsts = [r["first_s"] for r in done]
        tokens = sum(r["tokens"] for r in done)
        row.update(out_tokens=tokens, out_tps=round(tokens / wall, 1),
                   first_median_s=round(statistics.median(firsts), 2), first_worst_s=round(max(firsts), 2),
                   each_tps=round(statistics.median(r["tps"] for r in done), 1))
    return row


def judge(levels: list[dict], again: dict, gpu: int | None) -> dict:
    """Verdict from the level rows (level 1 first) and the second level-1 run."""
    if levels[0]["failed"] or again["failed"]:
        return {"verdict": "failed", "best": None}
    a, b = levels[0]["out_tps"], again["out_tps"]
    one = max(a, b)
    noise = abs(a - b) / one if one else 0.0
    out = {"noise_pct": round(100 * noise), "one_tps": one}
    if gpu is not None and gpu < 100:
        return {**out, "verdict": "spill", "best": None}
    clean = [r for r in levels[1:] if not r["failed"]]
    bar = one * (1 + max(MIN_GAIN, 2 * noise))
    gains = [r for r in clean if r["out_tps"] >= bar]
    if not gains:
        return {**out, "verdict": "serial" if clean else "failed", "best": 1 if clean else None}
    top = max(r["out_tps"] for r in gains)
    best = next(r for r in gains if r["out_tps"] >= KNEE * top)
    return {**out, "verdict": "parallel", "best": best["level"], "gain": round(best["out_tps"] / one, 2),
            "rising": best["level"] == levels[-1]["level"]}


def sweep_model(url: str, model: str, ctx: int, levels: list[int], predict: int, keep: bool = False) -> dict:
    gen = url + "/api/generate"
    base = {"model": model, "keep_alive": "5m"}
    opts = {"num_ctx": ctx, "temperature": 0, "seed": 1}
    count = 2 * max(levels)
    count += -count % len(MIX)  # whole mixes, the same jobs at every level
    try:
        stream(gen, {**base, "prompt": "Warm up.", "options": {**opts, "num_predict": 8}})
        rows = [run_level(gen, base, opts, jobs_for(count, predict, "Level %d" % n), n) for n in levels]
        again = run_level(gen, base, opts, jobs_for(count, predict, "Again 1"), 1)
        ps, _ = lw.http_get_json(url + "/api/ps")
        gpu, others = None, []
        for m in (ps or {}).get("models") or []:
            if m.get("name") == full_name(model):
                gpu = round(100 * (m.get("size_vram") or 0) / m["size"]) if m.get("size") else None
            else:
                others.append(m.get("name"))
    except OSError as e:
        return {"model": model, "error": str(e)}
    finally:
        if not keep:
            try:
                lw_bench.post(gen, {"model": model, "keep_alive": 0}, timeout=60)
            except OSError:
                pass
    return {"model": model, "ctx": ctx, "predict": predict, "gpu_pct": gpu, "levels": rows, "again": again,
            "others_loaded": others, **judge(rows, again, gpu)}


def sweep(reg: dict, models: list[str], levels: list[int], host: str | None = None, ctx: int = 4096,
          predict: int = 128, force: bool = False) -> dict:
    check_sizes(ctx, predict)
    rows = []
    mine = {full_name(m) for m in models}
    for h in reg.get("hosts", []):
        if host and h.get("name") != host:
            continue
        for svc in h.get("services", []):
            if svc.get("type") != "ollama":
                continue
            url = svc["url"].rstrip("/")
            ps, err = lw.http_get_json(url + "/api/ps")
            busy = [m.get("name") for m in (ps or {}).get("models") or [] if m.get("name") not in mine]
            if err or (busy and not force):
                rows.append({"host": h.get("name"),
                             "error": err or "busy: %s loaded (wait, or --force)" % ", ".join(map(str, busy))})
                continue
            loaded = {m.get("name") for m in (ps or {}).get("models") or []}
            rows += [{"host": h.get("name"), **sweep_model(url, m, ctx, levels, predict, full_name(m) in loaded)}
                     for m in models]
    ok = bool(rows) and all(r.get("verdict") in ("serial", "parallel") for r in rows)
    return {"ok": ok, "ctx": ctx, "rows": rows}


def advice(r: dict) -> str:
    v = r["verdict"]
    if v == "serial":
        return "serial: send one job at a time, more at once gains nothing"
    if v == "parallel":
        return "parallel: send %d at once (%.2fx one at a time)%s" % (
            r["best"], r["gain"], "; still rising, try a higher level" if r["rising"] else "")
    if v == "spill":
        return "spill: the model is %s%% on the GPU, lower --ctx and run again" % r["gpu_pct"]
    return "failed: no usable comparison, see the failed jobs"


def fmt(res: dict) -> str:
    if not res["rows"]:
        return "bench: no Ollama service matched"
    lines = []
    for r in res["rows"]:
        if "error" in r:
            lines.append("%s %s: %s" % (r["host"], r.get("model", ""), r["error"]))
            continue
        noise = "" if "noise_pct" not in r else ", noise %d%%" % r["noise_pct"]
        lines.append("%s %s ctx=%d gpu=%s%s -> %s" % (
            r["host"], r["model"], r["ctx"], "?" if r["gpu_pct"] is None else "%d%%" % r["gpu_pct"], noise, advice(r)))
        for name, x in [(str(x["level"]), x) for x in r["levels"]] + [("1 again", r["again"])]:
            text = "  at once %-7s" % name
            if "out_tps" in x:
                text += " %7.1f out tok/s, first token %.2f s median, %.2f s worst, each %.1f tok/s (%d tokens, %d jobs, %.1f s)" % (
                    x["out_tps"], x["first_median_s"], x["first_worst_s"], x["each_tps"], x["out_tokens"], x["jobs"], x["wall_s"])
            if x["failed"]:
                text += " %d of %d jobs FAILED: %s" % (x["failed"], x["jobs"], x["error"])
            lines.append(text)
        if r["others_loaded"]:
            lines.append("  another model was loaded meanwhile (%s): run again when the host is quiet"
                         % ", ".join(map(str, r["others_loaded"])))
    return "\n".join(lines)
