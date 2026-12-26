# harvestwright: al-kv-cache https://insiderllm.com/guides/kv-cache-optimization-guide/ tier - 2026-12-03
"""labwright kvfit: predicted largest num_ctx per Ollama model that stays 100% on the GPU.

Kept out of lw.py because Ollama's /api/show is a POST (a read, but lw.py bans the
verb). Nothing is loaded or changed: /api/show, /api/tags and /api/ps only.

Fit: f16 KV bytes per token = sum over layers of kv_heads x (key + value length) x 2
(sliding-window layers hold at most the window, so they are a fixed cost). A server started with
OLLAMA_KV_CACHE_TYPE q8_0 or q4_0 keeps 17/32 or 9/32 of that; the compute buffer beside it does not
shrink (llama3.1:8b, 4096 to 32768: 3.93, 2.17 and 1.23 GB). No read endpoint tells the type, so it
comes from --kv, from "kv_cache" of the service in the registry, or for the local host from the variable. The size
at num_ctx 4096 is measured from /api/ps when the model is fully on the GPU, else
estimated as weights + 4096 tokens of cache. The answer is the largest power of two
c in 8192..min(131072, model max) with base + (share + 0.1) x kv_per_token x (c - 4096) <= budget.
"""
from __future__ import annotations

import json
import os
import urllib.request

import lw

BUFFER = 0.1  # the compute buffer grows with num_ctx: measured 0.01-0.09 x the f16 KV bytes, whatever the cache type
LOW = 0.8  # a measured base under this part of the estimate was taken with another cache type than the one assumed
KV_SHARE = {"f16": 1.0, "q8_0": 17 / 32, "q4_0": 9 / 32}  # of the f16 bytes: blocks of 32 values in 34 or 18 bytes
DEFAULT_BUDGET_GB = 14.5


def show(base: str, model: str, timeout: float = 10.0) -> dict | None:
    req = urllib.request.Request(base + "/api/show", data=json.dumps({"model": model}).encode(),
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")).get("model_info") or {}
    except (OSError, ValueError):
        return None


def kv_bytes(info: dict) -> tuple[int, int]:
    """(bytes per token that grow with num_ctx, fixed bytes) of an f16 KV cache."""
    arch = info.get("general.architecture", "")
    g = lambda k, d=None: info.get(f"{arch}.{k}", d)  # noqa: E731
    layers = int(g("block_count") or 0)
    heads, kvh = g("attention.head_count"), g("attention.head_count_kv")
    if not layers or not kvh:
        return 0, 0
    heads0 = heads[0] if isinstance(heads, list) else heads
    head_dim = (g("embedding_length") or 0) // heads0 if heads0 else 0
    kl, vl = g("attention.key_length", head_dim), g("attention.value_length", head_dim)
    kls, vls = g("attention.key_length_swa", kl), g("attention.value_length_swa", vl)
    window, pattern = g("attention.sliding_window"), g("attention.sliding_window_pattern")
    per_tok = fixed = 0
    for i in range(layers):
        n = kvh[i] if isinstance(kvh, list) else kvh
        if window and isinstance(pattern, list) and i < len(pattern) and pattern[i]:
            fixed += n * (kls + vls) * 2 * window
        else:
            per_tok += n * (kl + vl) * 2
    return per_tok, fixed


def kv_type(svc: dict, local: bool, asked: str | None = None) -> tuple[str, str]:
    """(cache type of this server, where that comes from). Ollama falls back to f16 for a type it does not know."""
    for kind, src in ((asked, "--kv"), (svc.get("kv_cache"), "registry"),
                      (os.environ.get("OLLAMA_KV_CACHE_TYPE") if local else None, "OLLAMA_KV_CACHE_TYPE")):
        kind = str(kind or "").strip().lower()
        if kind in KV_SHARE:
            return kind, src
    return "f16", "assumed"


def fit_ctx(base: float, growth: float, budget: float, top: int = 131072) -> int:
    best, c = 8192, 8192
    while c <= top:
        if base + growth * (c - 4096) <= budget:
            best = c
        c *= 2
    return best


def fit_model(base_url: str, model: str, budget: float, kind: str = "f16") -> dict:
    out = {"model": model}
    info = show(base_url, model)
    if info is None:
        return {**out, "error": "no /api/show answer"}
    per_tok, fixed = kv_bytes(info)
    if not per_tok:
        return {**out, "error": "model_info lacks layer or kv head counts"}
    share = KV_SHARE[kind]
    growth = (share + BUFFER) * per_tok
    arch = info.get("general.architecture", "")
    top = min(131072, int(info.get(f"{arch}.context_length") or 131072))
    tags, _ = lw.http_get_json(base_url + "/api/tags")
    weights = next((m.get("size") for m in (tags or {}).get("models") or [] if m.get("name") == model), None)
    ps, _ = lw.http_get_json(base_url + "/api/ps")
    base, src = None, None
    guess = weights + share * (per_tok * 4096 + fixed) if weights else None
    for m in (ps or {}).get("models") or []:
        # some models (gemma4) report a size below their weights: trust only sizes >= weights
        if m.get("name") == model and m.get("size") and m.get("size") == m.get("size_vram") \
                and weights and m["size"] >= weights:
            taken = m["size"] - growth * ((m.get("context_length") or 4096) - 4096)
            if taken >= LOW * guess:
                base, src = taken, "measured"
    if base is None:
        if not weights:
            return {**out, "error": "not installed"}
        base, src = guess, "estimate"
    ctx = fit_ctx(base, growth, budget, top)
    return {**out, "kv_kib_per_token": round(share * per_tok / 1024, 1), "fixed_gb": round(share * fixed / 1e9, 2),
            "base_gb": round(base / 1e9, 2), "base_src": src, "max_ctx": top, "fit_ctx": ctx,
            "predicted_gb": round((base + growth * (ctx - 4096)) / 1e9, 2)}


def kvfit(reg: dict, models: list[str], host: str | None = None, budget_gb: float = DEFAULT_BUDGET_GB,
          kv: str | None = None) -> dict:
    """Per Ollama service: the named models, or the loaded ones when none is named."""
    if not budget_gb > 0:
        raise SystemExit("kvfit: --budget must be above 0")
    rows = []
    for h in reg.get("hosts", []):
        if host and h.get("name") != host:
            continue
        for svc in h.get("services", []):
            if svc.get("type") != "ollama":
                continue
            base_url = svc["url"].rstrip("/")
            kind, src = kv_type(svc, bool(h.get("local")), kv)
            names = list(models)
            if not names:
                ps, err = lw.http_get_json(base_url + "/api/ps")
                if err:
                    rows.append({"host": h.get("name"), "error": err})
                    continue
                names = [m.get("name") for m in (ps or {}).get("models") or []]
            for n in names:
                rows.append({"host": h.get("name"), "kv_type": kind, "kv_type_src": src, **fit_model(base_url, n, budget_gb * 1e9, kind)})
    return {"budget_gb": budget_gb, "rows": rows}


def fmt(res: dict) -> str:
    if not res["rows"]:
        return "kvfit: no loaded Ollama model; name one (lw.py kvfit MODEL)"
    lines = []
    for r in res["rows"]:
        if "error" in r:
            lines.append("%s %s: %s" % (r["host"], r.get("model", ""), r["error"]))
        else:
            lines.append("%s %s: kv=%s KiB/token (%s, %s) base=%s GB (%s) fit ctx=%d -> %s GB of %s GB budget"
                         % (r["host"], r["model"], r["kv_kib_per_token"], r["kv_type"], r["kv_type_src"], r["base_gb"], r["base_src"],
                            r["fit_ctx"], r["predicted_gb"], res["budget_gb"]))
    return "\n".join(lines)
