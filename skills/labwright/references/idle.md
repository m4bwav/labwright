# Idle, busy and down

`lw.py status` marks each host:

- **down**: no service answered within the timeout. A down host is never idle. Say so; do not fall back to another host silently.
- **busy**: any of: ComfyUI queue has running or pending items; Ollama has a loaded model (`/api/ps`; it holds memory a render needs when the card is shared). Loaded models under 2 GB together, such as an embedding model, do not count while the local card is quiet; local GPU load at or above `idle.gpu_busy_pct`. An empty queue is not a free GPU: training runs and scripts outside ComfyUI show only in GPU load.
- **idle**: none of the above.

VRAM held at low load (cached weights) does not count as busy: the host stays idle and status says "X of Y GB VRAM held"; `pick --vram N` adds a note when less than N GB is free now, so free the weights through the API or pick a lighter model before a big job. For unattended starts, read idle on two checks in a row.

A loaded model unloads by itself after its keep-alive (5 minutes unless set), and status says when. "No expiry" means keep-alive -1: waiting does not free it, so ask its owner or use `LW free`. For `pick --role llm` a host with only a loaded model is usable: Ollama serves the job from it or swaps the model.

On busy: queue behind it and wait with a background loop that parses the queue JSON, also matches failure and has a deadline (quirkwright `qw.py wait`). Never cancel, interrupt, free or restart another session's work. With several idle hosts and a batch, split it across all of them (`pick --batch`).

A restarted ComfyUI has lost its queue and history, so a wait for a job on it never ends. Since 0.47 `/features` carries `server_boot_id`, new at every start: read it when you submit, and fail the wait when it changes. Older servers: fail when the job is in neither `/queue` nor `/history`.
