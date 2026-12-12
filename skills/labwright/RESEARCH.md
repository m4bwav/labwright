# Research: labwright

## Current understanding (2026-11-15)

- ComfyUI exposes `/system_stats`, `/queue`, `/models` and `/models/<folder>` as GET endpoints; `/system_stats` does not report disk.
- Ollama exposes `/api/tags` (installed) and `/api/ps` (loaded) as GET endpoints.
- `nvidia-smi --query-gpu` and `--query-compute-apps` give load and processes on the local host only; on Windows the process list includes desktop graphics apps.
- In-path balancers (Olla, LiteLLM, ComfyUI-Distributed) route requests; labwright only reads and advises, and could point at them later.

## Open questions

- Remote GPU load for hosts without a local probe (Apple silicon, other Linux boxes).
- A disk figure for hosts whose HTTP APIs report none.
- An engine server that is neither ComfyUI nor Ollama (basalt, a llama.cpp server, vLLM: OpenAI-style `/v1/models`, a health route with load progress) registers today only as `http`, up or down: `where` lists none of its models, `pick` gets no busy signal from it, and `pick --vram` cannot say that a job needs host RAM beside VRAM (experts kept in RAM). Decide the service type once such a server runs in the pool (R-20261207-1).
- Quantized KV on Ollama (`OLLAMA_KV_CACHE_TYPE=q8_0`, about half of f16 by its FAQ, one setting for the whole server): `kvfit` assumes f16 and no read endpoint reports the server's setting. Measure a model's size at two contexts under q8_0 on the 16 GB card before giving `kvfit` a cache-type option (R-20261207-1).

## Search plan

- subject: ComfyUI server routes changelog; Ollama API docs changes.
- tooling: `path:SKILL.md comfyui ollama status` on GitHub; MCP registry search "gpu pool".
- practice: how people share one GPU between ComfyUI and Ollama.
- testing: fake-server unit tests for HTTP probes.

## Log

- R-20261115-1 · subject · ComfyUI and Ollama read endpoints confirmed against live servers on the first run · magnitude 0
- R-20261203-1 · subject · Published 16 GB consumer-card llama.cpp numbers (8B Q4_K: about 69 tok/s decode, about 2,965 tok/s prefill at 4K; 51 tok/s at 16K filled context) set against an Ollama run on our 16 GB card with `lw.py bench` (711-token prompt, 128 new tokens, median of 3 after a warm-up): llama3.1:8b Q4_K_M 79.7 decode / 3729 prefill at ctx 4096, qwen3-vl:8b Q4_K_M 78.8 / 3597, granite4.2:8b Q4_K_M 70.8 / 3094; num_ctx 16384 with the same short prompt costs 1-4% (the published 16K drop is a filled context, not the setting). llama3.1:8b at num_ctx 131072 split 63% to the GPU and fell to 24.4 tok/s (3.3x slower), which `bench` reports as `spill`. A one-shot ad-hoc request reads prefill about 12x low (29-token prompt). Baselines per host live in LABWRIGHT_HOME/bench.json. · magnitude 2
- R-20261207-1 · subject · basalt (https://github.com/jesdga95/basalt, MIT, v0.7.1 at commit 6476106): an inference engine for Blackwell cards only, which keeps the mixture-of-experts weights a card cannot hold in system RAM. Its docs and its 317 community benchmark files were read; nothing was built, installed or run, so every figure below is the project's or its submitters' own and unmeasured by us. harvestwright: basalt-blackwell https://github.com/jesdga95/basalt tier A 2026-12-07 · magnitude 0.1
  - Which host qualifies: the main card must be compute capability 12.0 (RTX 50 series) or 12.1 (GB10). An older card is refused, except an Ada card as a helper in a special build. It needs the CUDA 13 runtime, an R580 or newer driver (on Linux, 615-branch drivers before 615.71.09 make replies loop) and Python 3.12+. Linux x64 is where it is tested and benchmarked. On Windows its quality is not measured, page-locked RAM and GPU allocations count against the commit charge (a larger page file may be needed), and the idle sleep that hands VRAM back does not exist (`idle-unload` ends the process instead).
  - Method: experts that do not fit VRAM sit in page-locked RAM and the hot ones are swapped onto the card; the SSD is the last tier and prints a warning. `ram-reserve-mib` (default 2048) stays free for the system. `--kv int8` stores the KV cache in about half of fp16's memory; for Qwen4-35B-A3B the paired cost is KLD +0.0016 ± 0.0012 on chat, inside its error bar. `max-context` defaults to 8,192.
  - One 16 GB RTX 50-series card, community rows (int8 KV, contexts near 65K, drafter on): Qwen4-35B-A3B NVFP4 (a 34.4 GB file) decodes at a median 287.7 tok/s (227.6 to 318.2, 9 rows; conversation 173.6, structured output 397.9, prose 148.4) and reads a 16K prompt at a median 7,276 tok/s, on hosts with 32 to 188 GiB of RAM; the slowest row is Windows with 32 GiB. Inkling 2 Mini NVFP4 175.5 (3 rows), Gemma 4 26B A4B 195.8 and Gemma 4 12B 121.6 (1 row each); the Gemma 4 31B does not fit 16 GB. Qwen3.8-Flash-Next (files of 70 to 192 GB, hosts with 62 GiB of RAM or more) 50.0 to 159.0 by quantization.
  - What bounds speed: when most experts sit in RAM (Flash-Next), decode within one card and quantization follows the host's RAM read speed (Spearman 0.86 over 27 Linux rows in 6 groups, each row taken relative to its group's median) and PCIe generation (0.59): IQ3_S on that 16 GB card reads 76.2 to 80.8 tok/s on PCIe 3.0 and 137.0 to 159.0 on 5.0. When most fit the card (Qwen4-35B-A3B) the host hardly shows (0.27 and 0.11 over 25 rows in 4 groups). A second such card made Qwen4-35B-A3B slower (206.8 split, 180.0 peer, one row each).
  - Docs against rows: the guide's RTX 5090 table for Qwen4-35B-A3B (445, 1,080 and 369 tok/s) sits within 9% of the median of 15 community rows on that card (480.9, 1,126.1 and 400.7).
  - Sharing the card: the server reports load progress and per-card memory (`/health`, `/metrics`), can refuse to load below a free-VRAM floor (`min-free-vram-mib`), unloads when idle (`idle-unload`), and on Linux gives the cards to another owner and takes them back (`POST /sleep`, `POST /wake`; only a 200 confirms the release) or lends N MiB (`POST /v1/vram`).
  - Open: running it on a pool host means an install and a 34 GB download, which is the owner's call. `lw.py place --size 35` first, then its `basalt-bench` beside `lw.py bench` on the same card.
- R-20261212-1 · subject · Qwen4-35B-A3B on a 12 GB RTX 3060 with 16 GB RAM and MoE offload (r/LocalLLaMA post 1yi5so0, https://www.reddit.com/comments/1yi5so0/, author's own fork): prefill about 2,300 tok/s at 16K, decode 63 tok/s at Unsloth UD-IQ4_XS and 69 at IQ3_XXS; IQ3 decodes only about 12% faster because unpacking costs more, and commenters report IQ3 looping near 600K context, so IQ4_XS is the safer quant. The 195 tok/s peak needs the fork's speculative decode and is disputed; others see 28 tok/s on mainline llama.cpp with an 8 GB card. Not run here: bench on the 16 GB card through the GPU queue (`lw.py bench`) before routing work to it. <!-- harvestwright: rd-qwen4-local https://www.reddit.com/comments/1yi5so0/ tier - 2026-12-12 --> · magnitude 0.1
