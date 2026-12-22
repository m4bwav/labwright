# harvestwright: time-to-first-token https://github.com/patchy631/time-to-first-token tier - 2026-12-22
"""labwright bench --parallel: how many requests at once an Ollama host really serves.

A server set to one slot only queues the rest. This sends the same mixed batch at each level N,
with N callers that each send their next job when the last one ends. Per level: output tok/s of the
whole host while all N callers are busy (the tail, when some have run out of jobs, is left out),
the wait for the first streamed token, queue included, and the median decode tok/s of a single job.

Level 1 runs first and last; the gap is the noise. A level gains only when it beats the
faster level 1 by twice that noise and by MIN_GAIN. Verdicts: `serial` (send one at a time),
`parallel` (send `best`, the smallest level within KNEE of the top), `spill` (not 100% on
the GPU: Ollama multiplies num_ctx by its slots), `failed` (no usable comparison).

It loads the model, unloads it after, and refuses while any model is loaded, this one included:
Ollama does not say whether a job is using it. With --force a loaded copy keeps its context (sent
as num_ctx instead of --ctx, since a change reloads it) and its keep_alive (none is sent, so
Ollama keeps the old one and counts it from the last request), and is not unloaded.
"""
from __future__ import annotations

import http.client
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
# (paragraphs of prompt, share of --predict): uniform lengths would hide the waiting. An average
# job comes first, so that the part of a batch that counts is a fair sample.
MIX = ((6, 0.5), (2, 1.0), (12, 0.25), (12, 1.0))
BAD_REPLY = (OSError, ValueError, TypeError, http.client.HTTPException)
ASK = "\nWrite a long, detailed essay about the log policy above. Do not stop early."


def parse_levels(text: str, ctx: int = 4096, predict: int = 128) -> list[int]:
    """'1,2,4' -> [1, 2, 4]; sorted, no repeats, level 1 always in. Refuses sizes no job fits."""
    try:
        levels = sorted({int(x) for x in text.split(",")} | {1})
    except ValueError:
        raise SystemExit("bench: --parallel wants whole numbers such as 1,2,4, not %r" % text) from None
    if levels[0] < 1 or not 1 < levels[-1] <= MAX_LEVEL:
        raise SystemExit("bench: --parallel levels must be 1 to %d, with one above 1" % MAX_LEVEL)
    if predict < 8 or ctx < PROMPT_ROOM + predict:
        raise SystemExit("bench: --parallel needs --predict 8+ and --ctx %d+" % (PROMPT_ROOM + max(predict, 8)))
    return levels


def full_name(model: str) -> str:
    """The name as Ollama compares it: any case; default registry, namespace and tag may be left out."""
    name = model.lower().removeprefix("registry.ollama.ai/").removeprefix("library/")
    return name if ":" in name.rsplit("/", 1)[-1] else name + ":latest"


def loaded_models(url: str) -> tuple[dict, str | None]:
    """({full name: /api/ps row}, error)."""
    try:
        ps, err = lw.http_get_json(url + "/api/ps")
        return {full_name(m["name"]): m for m in (ps or {}).get("models") or []}, err
    except (*BAD_REPLY, AttributeError, KeyError) as e:
        return {}, "/api/ps: " + why(e)


def why(e: Exception) -> str:
    return str(e) or type(e).__name__ if isinstance(e, OSError) else "bad reply: %r" % e


def stream(url: str, body: dict, timeout: float = 600.0) -> dict:
    """One streamed /api/generate: {first_s, times (one per piece), tokens, tps}, or one of BAD_REPLY raised."""
    req = urllib.request.Request(url, json.dumps({**body, "stream": True}).encode(), {"Content-Type": "application/json"})
    t0, times = time.perf_counter(), []
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for line in filter(bytes.strip, r):
            d = json.loads(line)
            if not isinstance(d, dict):
                raise ValueError("not a JSON object")
            if d.get("error"):
                raise OSError(d["error"])
            if d.get("response") or d.get("thinking"):
                times.append(time.perf_counter())
            if d.get("done"):
                n = d.get("eval_count") or 0
                if not times or not n:
                    raise OSError("the model returned no tokens")
                return {"first_s": times[0] - t0, "times": times, "tokens": n, "tps": lw_bench.rates(d)[0]}
    raise OSError("the stream ended before the reply was done")


def jobs_for(count: int, predict: int, tag: str) -> list[tuple[str, int]]:
    """(prompt, num_predict) per job; the tag up front defeats the prefix cache."""
    return [("%s job %d.\n%s%s" % (tag, i, lw_bench.PARA * paras, ASK), max(1, round(predict * share)))
            for i, (paras, share) in enumerate(MIX * (count // len(MIX)))]


def run_level(gen: str, base: dict, opts: dict, jobs: list[tuple[str, int]], n: int) -> dict:
    todo, done, errors, idle = iter(jobs), [], [], []  # one shared iterator: each job goes to one caller

    def caller():
        for prompt, predict in todo:
            try:
                done.append(stream(gen, {**base, "prompt": prompt, "options": {**opts, "num_predict": predict}}))
            except Exception as e:  # a lost job must be counted, not vanish with its thread
                errors.append(why(e))
        idle.append(time.perf_counter())

    t0 = time.perf_counter()
    threads = [threading.Thread(target=caller, daemon=True) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    row = {"level": n, "jobs": len(jobs), "failed": len(errors), "error": (errors or [None])[0],
           "wall_s": round(time.perf_counter() - t0, 2)}
    if done:
        firsts = [r["first_s"] for r in done]
        busy = min(idle)  # a job still running then counts for the share of its answer that was out
        tokens = sum(r["tokens"] * sum(t <= busy for t in r["times"]) / len(r["times"]) for r in done)
        row.update(out_tokens=sum(r["tokens"] for r in done), out_tps=round(tokens / max(busy - t0, 1e-9), 1),
                   first_median_s=round(statistics.median(firsts), 2), first_worst_s=round(max(firsts), 2),
                   each_tps=round(statistics.median(r["tps"] for r in done), 1))
    return row


def judge(levels: list[dict], again: dict, gpu: int | None) -> dict:
    """Verdict from the level rows (level 1 first) and the second level-1 run."""
    if levels[0]["failed"] or again["failed"]:
        return {"verdict": "failed", "best": None}
    low, one = sorted((levels[0]["out_tps"], again["out_tps"]))
    noise = (one - low) / one if one else 0.0
    out = {"noise_pct": round(100 * noise), "one_tps": one}
    if gpu is not None and gpu < 100:
        return {**out, "verdict": "spill", "best": None}
    clean = [r for r in levels[1:] if not r["failed"]]
    gains = [r for r in clean if r["out_tps"] >= one * (1 + max(MIN_GAIN, 2 * noise))]
    if not gains:
        return {**out, "verdict": "serial" if clean else "failed", "best": 1 if clean else None}
    best = next(r for r in gains if r["out_tps"] >= KNEE * max(g["out_tps"] for g in gains))
    return {**out, "verdict": "parallel", "best": best["level"], "gain": round(best["out_tps"] / one, 2),
            "rising": best["level"] == levels[-1]["level"]}


def sweep_model(url: str, model: str, ctx: int, levels: list[int], predict: int, held: dict | None = None) -> dict:
    """`held` is the /api/ps row of a copy loaded before the run: use it as it is and leave it."""
    gen = url + "/api/generate"
    base = {"model": model} if held else {"model": model, "keep_alive": "5m"}
    ctx = held.get("context_length") or 0 if held else ctx
    if ctx < PROMPT_ROOM + predict:
        return {"model": model, "error": "loaded with context %s, too small or unknown: unload it first" % ctx}
    opts = {"num_ctx": ctx, "temperature": 0, "seed": 1}
    count = -(-2 * max(levels) // len(MIX)) * len(MIX)  # whole mixes, the same at every level
    try:
        stream(gen, {**base, "prompt": "Warm up.", "options": {**opts, "num_predict": 8}})
        rows = [run_level(gen, base, opts, jobs_for(count, predict, "Level %d" % n), n) for n in levels]
        again = run_level(gen, base, opts, jobs_for(count, predict, "Again 1"), 1)
        now, _ = loaded_models(url)
        m = now.pop(full_name(model), {})
        gpu = round(100 * (m.get("size_vram") or 0) / m["size"]) if m.get("size") else None
    except BAD_REPLY as e:
        return {"model": model, "error": why(e)}
    finally:
        if not held:
            try:
                lw_bench.post(gen, {"model": model, "keep_alive": 0}, timeout=60)
            except BAD_REPLY:
                pass
    return {"model": model, "ctx": ctx, "predict": predict, "gpu_pct": gpu, "levels": rows, "again": again,
            "others_loaded": list(now), **judge(rows, again, gpu)}


def sweep(reg: dict, models: list[str], levels: list[int], host: str | None = None, ctx: int = 4096,
          predict: int = 128, force: bool = False) -> dict:
    rows = []
    for name, url in [(h.get("name"), s["url"].rstrip("/")) for h in reg.get("hosts", []) if host in (None, h.get("name"))
                      for s in h.get("services", []) if s.get("type") == "ollama"]:
        loaded, err = loaded_models(url)
        if err or (loaded and not force):
            rows.append({"host": name, "error": err or "busy: %s loaded (wait, or --force)" % ", ".join(sorted(loaded))})
            continue
        rows += [{"host": name, **sweep_model(url, m, ctx, levels, predict, loaded.get(full_name(m)))} for m in models]
    return {"ok": bool(rows) and all(r.get("verdict") in ("serial", "parallel") for r in rows), "ctx": ctx, "rows": rows}


def fmt(res: dict) -> str:
    if not res["rows"]:
        return "bench: no Ollama service matched"
    say = {"serial": "send one job at a time, no clear gain from more at once", "failed": "see the failed jobs",
           "spill": "part of the model is off the GPU, lower --ctx and run again"}
    lines = []
    for r in res["rows"]:
        if "error" in r:
            lines.append("%s %s: %s" % (r["host"], r.get("model", ""), r["error"]))
            continue
        advice = say.get(r["verdict"]) or "send %d at once (%.2fx one at a time)%s" % (
            r["best"], r["gain"], "; still rising, try a higher level" if r["rising"] else "")
        noise = "" if "noise_pct" not in r else ", noise %d%%" % r["noise_pct"]
        lines.append("%s %s ctx=%d gpu=%s%s -> %s: %s" % (
            r["host"], r["model"], r["ctx"], "?" if r["gpu_pct"] is None else "%d%%" % r["gpu_pct"], noise,
            r["verdict"], advice))
        for name, x in [(str(x["level"]), x) for x in r["levels"]] + [("1 again", r["again"])]:
            text = "  at once %-7s" % name
            if "out_tps" in x:
                text += (" %(out_tps)7.1f out tok/s, first token %(first_median_s).2f s median, %(first_worst_s).2f s worst, "
                         "each %(each_tps).1f tok/s (%(out_tokens)d tokens, %(jobs)d jobs, %(wall_s).1f s)" % x)
            if x["failed"]:
                text += " %d of %d jobs FAILED: %s" % (x["failed"], x["jobs"], x["error"])
            lines.append(text)
        if r["others_loaded"]:
            lines.append("  another model was loaded meanwhile (%s): run again when quiet" % ", ".join(r["others_loaded"]))
    return "\n".join(lines)
