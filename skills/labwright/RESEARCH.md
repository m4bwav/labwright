# Research: labwright

## Current understanding (2026-11-15)

- ComfyUI exposes `/system_stats`, `/queue`, `/models` and `/models/<folder>` as GET endpoints; `/system_stats` does not report disk.
- Ollama exposes `/api/tags` (installed) and `/api/ps` (loaded) as GET endpoints.
- `nvidia-smi --query-gpu` and `--query-compute-apps` give load and processes on the local host only; on Windows the process list includes desktop graphics apps.
- In-path balancers (Olla, LiteLLM, ComfyUI-Distributed) route requests; labwright only reads and advises, and could point at them later.

## Open questions

- Remote GPU load for hosts without a local probe (Apple silicon, other Linux boxes).
- A disk figure for hosts whose HTTP APIs report none.

## Search plan

- subject: ComfyUI server routes changelog; Ollama API docs changes.
- tooling: `path:SKILL.md comfyui ollama status` on GitHub; MCP registry search "gpu pool".
- practice: how people share one GPU between ComfyUI and Ollama.
- testing: fake-server unit tests for HTTP probes.

## Log

- R-20261115-1 · subject · ComfyUI and Ollama read endpoints confirmed against live servers on the first run · magnitude 0
- R-20261203-1 · subject · Published 16 GB consumer-card llama.cpp numbers (8B Q4_K: about 69 tok/s decode, about 2,965 tok/s prefill at 4K; 51 tok/s at 16K filled context) set against an Ollama run on our 16 GB card with `lw.py bench` (711-token prompt, 128 new tokens, median of 3 after a warm-up): llama3.1:8b Q4_K_M 79.7 decode / 3729 prefill at ctx 4096, qwen3-vl:8b Q4_K_M 78.8 / 3597, granite4.2:8b Q4_K_M 70.8 / 3094; num_ctx 16384 with the same short prompt costs 1-4% (the published 16K drop is a filled context, not the setting). llama3.1:8b at num_ctx 131072 split 63% to the GPU and fell to 24.4 tok/s (3.3x slower), which `bench` reports as `spill`. A one-shot ad-hoc request reads prefill about 12x low (29-token prompt). Baselines per host live in LABWRIGHT_HOME/bench.json. · magnitude 2
