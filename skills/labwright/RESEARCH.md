# Research: labwright

Findings behind [SKILL.md](SKILL.md). Changes: [CHANGELOG.md](CHANGELOG.md). Lessons: [LEARNINGS.md](LEARNINGS.md) and their [archive](LEARNINGS-ARCHIVE.md). Test runs: [TESTS.md](TESTS.md).

## Current understanding (2026-12-22)

- ComfyUI exposes `/system_stats`, `/queue`, `/models` and `/models/<folder>` as GET endpoints; `/system_stats` does not report disk. `devices` lists every card, the main one first.
- Ollama exposes `/api/tags` (installed) and `/api/ps` (loaded, with `size`, `size_vram`, `context_length` and `expires_at`) as GET endpoints. Neither says whether a loaded model is in use.
- `nvidia-smi --query-gpu` and `--query-compute-apps` give load and processes on the local host only; on Windows the process list includes desktop graphics apps.
- In-path balancers (Olla, LiteLLM, ComfyUI-Distributed) route requests; labwright only reads and advises, and could point at them later.

## Open questions

- Remote GPU load for hosts without a local probe (Apple silicon, other Linux boxes).
- A disk figure for hosts whose HTTP APIs report none.
- An engine server that is neither ComfyUI nor Ollama (basalt, a llama.cpp server, vLLM: OpenAI-style `/v1/models`, a health route with load progress) registers today only as `http`, up or down: `where` lists none of its models, `pick` gets no busy signal from it, and `pick --vram` cannot say that a job needs host RAM beside VRAM (experts kept in RAM). Decide the service type once such a server runs in the pool (R-20261207-1).

## Search plan

Subject (routes and fields that lw.py parses):
`server.py` in the ComfyUI repository and `server/routes.go` (`PsHandler`) in Ollama's, then the release notes of both since `last_checked`.

Tooling (does the script still read the live servers):
`lw.py --json status` against a live pool; compare each server's raw answer with what the script takes from it.

Practice (people who share one card between images and text):
one search for "Ollama ComfyUI same GPU" and one for pool or queue tools in the MCP registry.

Testing (fake servers):
a fault seen live becomes a case in `tests/test_lw.py` before it is fixed.

## Log

Newest first.

### R-20261225-1 · 2026-12-25 · What a quantized KV cache saves and costs on a 16 GB card
- Summary: Three Ollama 0.40.25 servers, alike but for `OLLAMA_KV_CACHE_TYPE`, flash attention on, one 16 GB NVIDIA card. From 4096 to 32768 tokens llama3.1:8b grew by 3.93 GB (f16), 2.17 (q8_0) and 1.23 (q4_0): 17/32 and 9/32 of the f16 cache, plus a compute buffer of about 0.18 GB that no type shrinks. granite4.2:8b at 65536 took 16.7 GB with f16, 88% on the GPU and 25 tokens/s; with q8_0 11.2 GB, all on the GPU, 47 tokens/s. Where both fit, decoding was 2 to 4% slower with q8_0. Recall of six numbers from a list of 5,000 or 18,000 tokens, two models, 144 answers per type: f16 88 right, q8_0 92, q4_0 69. So q8_0 cost nothing we could see and q4_0 did. Two models and one kind of question: no proof for code or long reasoning.
- Track: subject
- Sources: https://insiderllm.com/guides/, https://docs.ollama.com/faq
- Magnitude: 1
- Applied: C-20261225-2

### R-20261222-3 · 2026-12-22 · What slows a card without an error
- Summary: What slows a card without an error. NVIDIA's driver counts, in microseconds, how long it held the clocks down per cause (`clocks_event_reasons_counters.*` in `nvidia-smi --help-query-gpu`), so two readings around a run give the share lost to heat, to the power supply's brake signal and to the power limit; a single reading of the active reasons misses whatever happened between two looks. Time at the power limit is normal under load, a limit below its default is not. thermalctl (https://github.com/ashishpatel26/thermalctl, MIT, commit f480099) caps clocks and power and writes a file to undo that after a crash, which shows the case to look for: a cap left behind by a tool that died. `nvidia-smi` lists no query field for a locked clock, so `bench` cannot name that one. <!-- harvestwright: thermalctl https://github.com/ashishpatel26/thermalctl tier - 2026-12-22 -->
- Track: tooling
- Sources: https://github.com/ashishpatel26/thermalctl
- Magnitude: 0.3

### R-20261222-2 · 2026-12-22 · The endpoints hold; a small loaded model made a quiet machine look busy
- Summary: ComfyUI 0.49.0 and Ollama 0.40.25 still answer every GET that lw.py uses, in the same shape. New since November: `/system_stats` lists all cards with the main one first; `/features` carries `server_boot_id`, new at every start (ComfyUI 0.47, 2026-12-02); `/api/jobs` lists jobs by status and can cancel one by id, beside `/queue`; Ollama on Apple silicon serves several requests at once (0.40.17) and keeps old conversations on disk, up to 10% of it (0.40.22, 2026-12-05). Elsewhere one request at a time stays the default. Run on a live pool, `status` called a quiet machine busy because of a 0.6 GB embedding model.
- Track: subject, tooling, practice
- Sources: https://github.com/comfyanonymous/ComfyUI/blob/master/server.py, https://github.com/comfyanonymous/ComfyUI/blob/master/comfy_api/feature_flags.py, https://github.com/comfyanonymous/ComfyUI/releases, https://github.com/ollama/ollama/blob/main/server/routes.go, https://github.com/ollama/ollama/releases, https://docs.ollama.com/faq
- Magnitude: 0.3
- Applied: C-20261222-1. The practice search found the two unload calls that `free` already uses, and no shared queue for the two servers.

### R-20261222-1 · 2026-12-22 · Load levels for a model server
- Summary: Load levels for a model server, from an LLM-serving course outline (https://github.com/patchy631/time-to-first-token, Apache-2.0, commit 9e95ada; a list of readings and a benchmark checklist, no code or numbers of its own). Its checklist: sweep the load, state token lengths, keep the first-token time apart from decode speed, report the knee and not the collapse, no uniform lengths. `bench` measured one request at a time, so it could not say whether a host gains from several. Ollama's FAQ (read 2026-12-22): `OLLAMA_NUM_PARALLEL` defaults to 1 except for MLX on Metal, which picks a number from free memory, and num_ctx memory is multiplied by the slots. Counting tokens only while all callers were busy gave a false `parallel` on one slot, because the jobs done by then had shorter prompts than the whole mix; each job is now weighed by the server time it took alone. The verdicts were checked against simulated servers with a known capacity (TESTS.md). Ollama's scheduler source (server/sched.go, read 2026-12-22): a request without keep_alive leaves the loaded model's own, and one with another num_ctx reloads it, so a forced run on a loaded model sends no keep_alive and the num_ctx that /api/ps reports. Left out: percentiles (8 to 16 jobs have no honest p95) and request-rate sweeps (the callers here are batch jobs, not visitors). <!-- harvestwright: time-to-first-token https://github.com/patchy631/time-to-first-token tier - 2026-12-22 -->
- Track: practice
- Sources: https://github.com/patchy631/time-to-first-token, https://docs.ollama.com/faq, https://github.com/ollama/ollama/blob/main/server/sched.go
- Magnitude: 1

### R-20261216-1 · 2026-12-16 · GPU waste by research agents
- Summary: Two agent papers on GPU use (dair-ai weekly list). ComputeWise (arXiv 2611.31027, Apache-2.0): research agents left alone put 52% of GPU time into needed runs, 22% into unneeded ones, and left the GPU idle 26% of the time. A "keep the GPU busy" hint or a job scheduler raised the unneeded share. A plan written before launch, with code dispatching the jobs, removed about 90% of the waste, so placement and queueing (`lw.py place`, the GPU queue) do not replace a run plan; trainwright now asks for one. Science of autoresearch (arXiv 2612.15488): one well-tuned agent used compute at least as efficiently as a team. Teams only finished sooner, so on one shared 16 GB card run one tuned job rather than several in parallel.
- Track: subject
- Magnitude: 0.1

### R-20261212-1 · 2026-12-12 · Qwen4-35B-A3B on a 12 GB card
- Summary: Qwen4-35B-A3B on a 12 GB RTX 3060 with 16 GB RAM and MoE offload (r/LocalLLaMA post 1yi5so0, https://www.reddit.com/comments/1yi5so0/, author's own fork): prefill about 2,300 tok/s at 16K, decode 63 tok/s at Unsloth UD-IQ4_XS and 69 at IQ3_XXS; IQ3 decodes only about 12% faster because unpacking costs more, and commenters report IQ3 looping near 600K context, so IQ4_XS is the safer quant. The 195 tok/s peak needs the fork's speculative decode and is disputed; others see 28 tok/s on mainline llama.cpp with an 8 GB card. Not run here: bench on the 16 GB card through the GPU queue (`lw.py bench`) before routing work to it. <!-- harvestwright: rd-qwen4-local https://www.reddit.com/comments/1yi5so0/ tier - 2026-12-12 -->
- Track: subject
- Magnitude: 0.1

### R-20261207-1 · 2026-12-07 · basalt, an engine that keeps experts in system RAM
- Summary: basalt (https://github.com/jesdga95/basalt, MIT, v0.7.1 at commit 6476106): an inference engine for Blackwell cards only, which keeps the mixture-of-experts weights a card cannot hold in system RAM. Its docs and its 317 community benchmark files were read; nothing was built, installed or run, so every figure below is the project's or its submitters' own and unmeasured by us. harvestwright: basalt-blackwell https://github.com/jesdga95/basalt tier A 2026-12-07
  - Which host qualifies: the main card must be compute capability 12.0 (RTX 50 series) or 12.1 (GB10). An older card is refused, except an Ada card as a helper in a special build. It needs the CUDA 13 runtime, an R580 or newer driver (on Linux, 615-branch drivers before 615.71.09 make replies loop) and Python 3.12+. Linux x64 is where it is tested and benchmarked. On Windows its quality is not measured, page-locked RAM and GPU allocations count against the commit charge (a larger page file may be needed), and the idle sleep that hands VRAM back does not exist (`idle-unload` ends the process instead).
  - Method: experts that do not fit VRAM sit in page-locked RAM and the hot ones are swapped onto the card; the SSD is the last tier and prints a warning. `ram-reserve-mib` (default 2048) stays free for the system. `--kv int8` stores the KV cache in about half of fp16's memory; for Qwen4-35B-A3B the paired cost is KLD +0.0016 ± 0.0012 on chat, inside its error bar. `max-context` defaults to 8,192.
  - One 16 GB RTX 50-series card, community rows (int8 KV, contexts near 65K, drafter on): Qwen4-35B-A3B NVFP4 (a 34.4 GB file) decodes at a median 287.7 tok/s (227.6 to 318.2, 9 rows; conversation 173.6, structured output 397.9, prose 148.4) and reads a 16K prompt at a median 7,276 tok/s, on hosts with 32 to 188 GiB of RAM; the slowest row is Windows with 32 GiB. Inkling 2 Mini NVFP4 175.5 (3 rows), Gemma 4 26B A4B 195.8 and Gemma 4 12B 121.6 (1 row each); the Gemma 4 31B does not fit 16 GB. Qwen3.8-Flash-Next (files of 70 to 192 GB, hosts with 62 GiB of RAM or more) 50.0 to 159.0 by quantization.
  - What bounds speed: when most experts sit in RAM (Flash-Next), decode within one card and quantization follows the host's RAM read speed (Spearman 0.86 over 27 Linux rows in 6 groups, each row taken relative to its group's median) and PCIe generation (0.59): IQ3_S on that 16 GB card reads 76.2 to 80.8 tok/s on PCIe 3.0 and 137.0 to 159.0 on 5.0. When most fit the card (Qwen4-35B-A3B) the host hardly shows (0.27 and 0.11 over 25 rows in 4 groups). A second such card made Qwen4-35B-A3B slower (206.8 split, 180.0 peer, one row each).
  - Docs against rows: the guide's RTX 5090 table for Qwen4-35B-A3B (445, 1,080 and 369 tok/s) sits within 9% of the median of 15 community rows on that card (480.9, 1,126.1 and 400.7).
  - Sharing the card: the server reports load progress and per-card memory (`/health`, `/metrics`), can refuse to load below a free-VRAM floor (`min-free-vram-mib`), unloads when idle (`idle-unload`), and on Linux gives the cards to another owner and takes them back (`POST /sleep`, `POST /wake`; only a 200 confirms the release) or lends N MiB (`POST /v1/vram`).
  - Open: running it on a pool host means an install and a 34 GB download, which is the owner's call. `lw.py place --size 35` first, then its `basalt-bench` beside `lw.py bench` on the same card.
- Track: subject
- Magnitude: 0.1

### R-20261203-1 · 2026-12-03 · Speed of 8B models on a 16 GB card, published and measured
- Summary: Published 16 GB consumer-card llama.cpp numbers (8B Q4_K: about 69 tok/s decode, about 2,965 tok/s prefill at 4K; 51 tok/s at 16K filled context) set against an Ollama run on our 16 GB card with `lw.py bench` (711-token prompt, 128 new tokens, median of 3 after a warm-up): llama3.1:8b Q4_K_M 79.7 decode / 3729 prefill at ctx 4096, qwen3-vl:8b Q4_K_M 78.8 / 3597, granite4.2:8b Q4_K_M 70.8 / 3094; num_ctx 16384 with the same short prompt costs 1-4% (the published 16K drop is a filled context, not the setting). llama3.1:8b at num_ctx 131072 split 63% to the GPU and fell to 24.4 tok/s (3.3x slower), which `bench` reports as `spill`. A one-shot ad-hoc request reads prefill about 12x low (29-token prompt). Baselines per host live in LABWRIGHT_HOME/bench.json.
- Track: subject
- Magnitude: 0.4

### R-20261115-1 · 2026-11-15 · ComfyUI and Ollama read endpoints
- Summary: ComfyUI and Ollama read endpoints confirmed against live servers on the first run
- Track: subject
- Magnitude: 0
