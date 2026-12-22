# harvestwright: time-to-first-token https://github.com/patchy631/time-to-first-token tier - 2026-12-22
"""labwright bench --parallel: how many requests at once an Ollama host really serves.

This sends the same mixed batch at each level N, with N callers that each send their next job when
the last one ends. Only the time while all N are busy counts. The jobs done by then are not the whole
mix, so each is weighed by the time the server says it worked on it at level 1 (`alone_s`): if those
times are true, one slot at a steady speed reads 1.0x at most. A reply with no decode time, or no
prompt time for uncached prompt tokens, is an error; a cached or uncounted prompt takes 0 s.

A level gains only when it beats 1.0x by MIN_GAIN and by twice the gap (the noise) between a first and
a last run of level 1. Pauses between jobs, and prompts still being read when the time ends, make it
read low: a gain near 1.2x can be missed, more so with short answers, but a false one would be worse.
Verdicts: `serial`, `parallel` (send `best`, the smallest level within KNEE of the top), `spill` (not
100% on the GPU: Ollama multiplies num_ctx by its slots), `noisy` (over MAX_NOISE), `failed`.

It loads the model, unloads it after, and refuses while any model is loaded, this one included: a job
may be using it. With --force a loaded copy keeps its context (sent as num_ctx instead of --ctx) and
its keep_alive (none is sent; Ollama counts the old one from the last request), and is not unloaded.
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
MAX_NOISE = 0.3  # above this, "no gain" cannot be told
PROMPT_ROOM = 1000  # tokens to leave for the longest prompt (about 750)
# (paragraphs of prompt, share of --predict): uniform lengths would hide the waiting
MIX = ((6, 0.5), (2, 1.0), (12, 0.25), (12, 1.0))
BAD_REPLY = (OSError, ValueError, TypeError, RecursionError, http.client.HTTPException)
ASK = "\nWrite a long, detailed essay about the log policy above. Do not stop early."


def parse_levels(text: str, ctx: int = 4096, predict: int = 128) -> list[int]:
    """'1,2,4' -> [1, 2, 4]; sorted, no repeats, level 1 always in. Refuses sizes no job fits."""
    try:
        levels = sorted({int(x) for x in text.split(",")} | {1})
    except ValueError:
        levels = [0]
    if levels[0] < 1 or not 1 < levels[-1] <= 64:
        raise SystemExit("bench: --parallel wants levels 1 to 64 with one above 1, as 1,2,4, not %r" % text)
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
    """One streamed /api/generate: times (one per piece), first token wait, server figures; or raises one of BAD_REPLY."""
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
                if not times or not d.get("eval_count"):
                    raise OSError("the model returned no tokens")
                read, decode = d.get("prompt_eval_duration") or 0, d.get("eval_duration") or 0
                fresh = (d.get("prompt_eval_count") or 0) - (d.get("prompt_eval_cached_count") or 0)
                if decode <= 0 or read < 0 or (fresh > 0 and not read):
                    raise OSError("the server reported no usable prompt_eval_duration or eval_duration")
                return {"first_s": times[0] - t0, "times": times, "tokens": d["eval_count"], "tps": lw_bench.rates(d)[0], "read_s": read / 1e9}
    raise OSError("the stream ended before the reply was done")


def jobs_for(count: int, predict: int, tag: str) -> list[tuple[str, int]]:
    """(prompt, num_predict) per job; the tag up front defeats the prefix cache."""
    return [("%s job %d.\n%s%s" % (tag, i, lw_bench.PARA * paras, ASK), max(1, round(predict * share)))
            for i, (paras, share) in enumerate(MIX * (count // len(MIX)))]


def alone_s(done: dict, solo: dict, until: float = float("inf")) -> float:
    """Server time at level 1 (`solo`, {job number: reply}) for the prompts and tokens `done` had out by `until`."""
    out = {i: r["tokens"] * sum(t <= until for t in r["times"]) / len(r["times"]) for i, r in done.items() if i in solo}
    return sum(solo[i]["read_s"] + n / solo[i]["tps"] for i, n in out.items() if n)


def run_level(gen: str, base: dict, jobs: list[tuple[str, int]], n: int, solo: dict) -> dict:
    """One level's row. An empty `solo` is filled with this level's replies: run level 1 first."""
    todo, done, errors, idle = enumerate(jobs), {}, [], []  # one shared iterator: each job goes to one caller

    def caller():
        for i, (prompt, predict) in todo:
            try:
                done[i] = stream(gen, {**base, "prompt": prompt, "options": {**base["options"], "num_predict": predict}})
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
        solo.update({} if solo else done)
        firsts = [r["first_s"] for r in done.values()]
        alone_tps = sum(r["tokens"] for r in solo.values()) / alone_s(solo, solo)
        row.update(out_tokens=sum(r["tokens"] for r in done.values()), alone_tps=round(alone_tps, 3),
                   out_tps=round(alone_tps * alone_s(done, solo, min(idle)) / (min(idle) - t0), 3),
                   first_median_s=round(statistics.median(firsts), 2), first_worst_s=round(max(firsts), 2),
                   each_tps=round(statistics.median(r["tps"] for r in done.values()), 1))
    return row


def judge(levels: list[dict], again: dict, gpu: int | None) -> dict:
    """Verdict from the level rows (level 1 first) and the second level-1 run."""
    low, one = sorted((levels[0].get("out_tps", 0), again.get("out_tps", 0)))
    if levels[0]["failed"] or again["failed"] or not one:
        return {"verdict": "failed", "best": None}
    noise, one = (one - low) / one, max(one, levels[0]["alone_tps"])
    out = {"noise_pct": round(100 * noise), "one_tps": one}
    if gpu is not None and gpu < 100:
        return {**out, "verdict": "spill", "best": None}
    clean = [r for r in levels[1:] if not r["failed"]]
    gains = [r for r in clean if r["out_tps"] >= one * (1 + max(MIN_GAIN, 2 * noise))]
    if not gains:
        verdict = "failed" if not clean else "noisy" if noise > MAX_NOISE else "serial"
        return {**out, "verdict": verdict, "best": 1 if verdict == "serial" else None}
    best = next(r for r in gains if r["out_tps"] >= KNEE * max(g["out_tps"] for g in gains))
    return {**out, "verdict": "parallel", "best": best["level"], "gain": round(best["out_tps"] / one, 2),
            "rising": best["level"] == levels[-1]["level"]}


def sweep_model(url: str, model: str, ctx: int, levels: list[int], predict: int, held: dict | None = None) -> dict:
    gen, solo = url + "/api/generate", {}
    ctx = held.get("context_length") or 0 if held else ctx  # held: the /api/ps row of a copy loaded before the run
    if ctx < PROMPT_ROOM + predict:
        return {"model": model, "error": "loaded with context %s, too small or unknown: unload it first" % ctx}
    base = {"model": model, "options": {"num_ctx": ctx, "temperature": 0, "seed": 1}, **({} if held else {"keep_alive": "5m"})}
    count = max(2, -(-2 * max(levels) // len(MIX))) * len(MIX)  # whole mixes, the same at every level
    try:
        stream(gen, {**base, "prompt": "Warm up.", "options": {**base["options"], "num_predict": 8}})
        rows = [run_level(gen, base, jobs_for(count, predict, "Level %d" % n), n, solo) for n in levels]
        again = run_level(gen, base, jobs_for(count, predict, "Again 1"), 1, solo)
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
           "noisy": "the two runs of level 1 differ too much, run again when quiet",
           "spill": "part of the model is off the GPU, lower --ctx and run again"}
    lines = []
    for r in res["rows"]:
        if "error" in r:
            lines.append("%s %s: %s" % (r["host"], r.get("model", ""), r["error"]))
            continue
        advice = say.get(r["verdict"]) or "send %d at once (%.2fx one at a time)%s" % (
            r["best"], r["gain"], "; still rising, try a higher level" if r["rising"] else "")
        gpu = "?" if r["gpu_pct"] is None else "%d%%" % r["gpu_pct"]
        noise = ", noise %d%%" % r["noise_pct"] if "noise_pct" in r else ""
        lines.append("%(host)s %(model)s ctx=%(ctx)d gpu=" % r + "%s%s -> %s: %s" % (gpu, noise, r["verdict"], advice))
        for name, x in [(str(x["level"]), x) for x in r["levels"]] + [("1 again", r["again"])]:
            text = "  at once %-7s" % name + ("" if "out_tps" not in x else
                         " %(out_tps)7.1f out tok/s, first token %(first_median_s).2f s median, %(first_worst_s).2f s worst, "
                         "each %(each_tps).1f tok/s (%(out_tokens)d tokens, %(jobs)d jobs, %(wall_s).1f s)" % x)
            lines.append(text + (" %(failed)d of %(jobs)d jobs FAILED: %(error)s" % x if x["failed"] else ""))
        if r["others_loaded"]:
            lines.append("  another model was loaded meanwhile (%s): run again when quiet" % ", ".join(r["others_loaded"]))
    return "\n".join(lines)
