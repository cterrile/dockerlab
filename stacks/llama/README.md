# llama

Local LLM inference on `turing` (single AMD Radeon AI PRO R9700, 32 GB, gfx1201/RDNA4), serving [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) via llama.cpp `llama-server` with the Vulkan backend. OpenAI-compatible API for a single agent session ([HL-70](https://linear.app/consume-technologies/issue/HL-70/interim-fix-tune-llamacpp-parallelism-hermes-context-length-for)); the swap from Inkling-2-Mini plus automatic model download landed in [HL-74](https://linear.app/consume-technologies/issue/HL-74/swap-llama-stack-to-qwen4-35b-a3b-with-automatic-model-download).

- **Endpoint (LAN lane):** `http://192.168.5.212:8080` — web UI at `/`, API at `/v1/chat/completions`, health at `/health`. Model id: `qwen4-35b-a3b`.
- **Endpoint (gateway lane):** `https://ai.${DOMAIN}/v1` via the Pangolin AI Gateway — personal API keys, budgets, session logs. See [Security](#security).
- **No auth on the LAN lane** — deliberately. Trusted services (Home Assistant, Dagu, local dev) connect directly; internet-reachable access goes through the AI Gateway instead.

## Image pinning

The image is pinned by digest, not by the floating `server-vulkan` tag:

```
ghcr.io/ggml-org/llama.cpp:server-vulkan@sha256:985b6e9a41dcf9cfd26f5f685ce44e7f53d6cdf94de975f7f800d64c898a8a31
```

Build `b12973` (2026-12-04) — the Qwen4-35B-A3B release-day build. Qwen4 support (Gated DeltaNet linear attention, Qwen Sparse Attention, the lazy per-layer n-gram table, and the `draft-mtp` speculative-decode head) postdates the previously pinned 2026-11-27 digest, so the bump is mandatory for this model.

> **NOT YET VERIFIED ON `turing`.** The `server-vulkan` image has a history of GPU-detection regressions on AMD (llama.cpp issues [#24474](https://github.com/ggml-org/llama.cpp/issues/24474), [#24651](https://github.com/ggml-org/llama.cpp/issues/24651)), so **re-verify before every bump** — and this one in particular:

```bash
docker run --rm --device /dev/dri \
  --entrypoint /app/llama-server \
  ghcr.io/ggml-org/llama.cpp:server-vulkan --list-devices
# Expect: Vulkan0: AMD Radeon AI PRO R9700 (RADV GFX1201) (32768 MiB, ...)
```

Then run a short generation with the actual GGUF before updating the digest — Qwen4's hybrid attention and lazy n-gram table are brand-new code paths, so a real inference test matters more than usual here.

## Model weights

Weights are **not** in git. They live at `/home/deploy/models` on `turing` — outside the stack deploy path, because the deploy pipeline syncs this directory with `rsync --delete` and would otherwise delete them on every deploy.

### Automatic download (HL-74)

The `model-fetch` init container makes the deployment self-sufficient: on every `docker compose up -d` it checks `/home/deploy/models` and downloads anything missing via `hf download` (resumable; incomplete files are staged under a `.cache/` subdir and only moved into place once complete, so *file exists ⇒ file is valid*). The `llama` service is gated on `model-fetch` completing successfully (`depends_on` → `service_completed_successfully`), so the server never starts against a missing GGUF. Two useful properties:

- **Idempotent:** when all files are present the fetch exits in ~1 s and redeploys proceed normally.
- **Zero-downtime first download:** during the initial ~36 GB download, the previously-running `llama` container keeps serving — compose only recreates it after the fetch succeeds.

Repo and file list are configured via `MODEL_REPO` / `MODEL_FILES` in `docker-compose.yml`. To add optional files (e.g. the vision `mmproj`), append them to `MODEL_FILES`.

### Quant choice

| File | Size | Notes |
|---|---|---|
| `Qwen4-35B-A3B-Q4_K_M.gguf` | 36.0 GB (21.9 GB resident) | **current pick** — the only quant that fits 32 GB with KV headroom |
| `mtp-Qwen4-35B-A3B-Q4_K_M.gguf` | 1.29 GB | optional 1-layer MTP speculative-decode head (downloaded by default) |
| `mmproj-Qwen4-35B-A3B.gguf` | 903 MB | optional vision encoder — add to `MODEL_FILES` to fetch |
| `Qwen4-35B-A3B-Q6_K.gguf` | 51.0 GB (29.2 GB resident) | no VRAM headroom on 32 GB; don't use |
| `Qwen4-35B-A3B-Q8_0.gguf` | 59.4 GB (37.6 GB resident) | doesn't fit; don't use |

Resident size is far below file size because under llama.cpp's default `--lazy-mode auto`, the 14.1 GB per-layer n-gram embedding table stays on disk and is read on demand rather than loaded into RAM/VRAM. Q4_K_M is imatrix-calibrated; measured KL divergence vs BF16 is 0.1252 (87.9% top-token agreement).

Manual download on `turing` (equivalent to what the init container does):

```bash
mkdir -p /home/deploy/models
hf download ggml-org/Qwen4-35B-A3B-GGUF \
  Qwen4-35B-A3B-Q4_K_M.gguf \
  --local-dir /home/deploy/models
```

### Optional: MTP speculative decoding

The `mtp-Qwen4-35B-A3B-Q4_K_M.gguf` sidecar is downloaded by default so enabling it later is a one-flag change. Once the new image digest is verified on `turing`, add to the `llama` service `command`:

```
--spec-type draft-mtp --spec-draft-n-max 3 -md /models/mtp-Qwen4-35B-A3B-Q4_K_M.gguf
```

The [model card](https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF) reports ~22% faster generation with 3 draft tokens; confirm exact flag names with `llama-server --help` on the deployed build before enabling.

### Optional: vision input

Add `mmproj-Qwen4-35B-A3B.gguf` to `MODEL_FILES` in `docker-compose.yml`, then add `--mmproj /models/mmproj-Qwen4-35B-A3B.gguf` to the `command`.

## Serving config

| Setting | Why |
|---|---|
| `--ctx-size 262144 --parallel 1` | One slot gets the full 262K context. `--ctx-size` is the total KV budget, so dropping `--parallel` from 2 does not grow VRAM; it stops splitting that budget in half. Qwen4's hybrid attention (3 of 4 layers are linear-attention, constant-size state) makes the KV cache tiny, so 262K is cheap here — native context is 1M if we ever need more. Hermes (sous-chef) pins `model.context_length` in `~/.hermes` on the host; update it there when changing models or limits. |
| `--jinja` | Uses the model's embedded chat template so tool calls serialize correctly — required for agentic clients. |
| `-ngl 999` | Offload all layers to the GPU. |
| `-fa on` | Flash attention. |
| `--alias qwen4-35b-a3b` | Clean model id for clients and the AI Gateway provider allow-list (instead of the GGUF path). Note: this is llama-server's flag — `--served-model-name` is vLLM's and is rejected with `invalid argument`. |
| `GGML_VK_ALLOW_GRAPHICS_QUEUE=1` | RADV throughput fix; significant on RDNA4. |

## Backend choice: Vulkan over ROCm

Verified working on this exact image digest, and the community consensus for RDNA4 at 1–2 concurrent users is Vulkan for slightly faster decode, ROCm for faster prefill/TTFT (Phoronix Oct 2026, Level1Techs). Vulkan also needs **no ROCm install on the host** — only Mesa — and no `/dev/kfd` passthrough. If prefill on long agent contexts feels slow later, benchmark the ROCm image (`server-rocm`, needs `--device /dev/kfd` and `group_add: [video, render]`) with `llama-bench` before switching.

Host prerequisites: Resize BAR enabled in BIOS; `amdgpu` kernel driver present (`/dev/dri` exists).

## Security

`llama-server` has no authentication, so the published port 8080 is for the **LAN lane only**: trusted services (Home Assistant, Dagu, local agents) connect directly to `http://192.168.5.212:8080/v1`. This lane is intentionally independent of the internet — it keeps working if the WAN drops, which is why resilience-critical automation never goes through the gateway.

Internet-reachable access is the **gateway lane**: a public Pangolin **AI Gateway** resource at `ai.${DOMAIN}` (declared via the blueprint labels on the `llama` service, backed by the org-level Custom provider `turing-llama` with site target `192.168.5.212:8080`). Auth there is Pangolin's virtual API keys — per-user, revocable — with budgets, session logs, and usage analytics. The gateway runs on the VPS, so this lane requires the WAN; that's the deliberate two-lane split (governance vs resilience), tracked in [HL-40](https://linear.app/consume-technologies/issue/HL-40/expose-the-llama-stack-through-the-pangolin-ai-gateway).

If the gateway lane is ever removed, the labels block in `docker-compose.yml` can simply be deleted — the LAN lane works standalone.

## Ops

### Measured on turing (2026-11-28, Inkling-2-Mini IQ4_NL, Vulkan, 64K ctx)

- Decode: **~27 tok/s** single-stream; prefill ~190 tok/s on ~100-token prompts (improves with longer prompts/batching).
- **Tool calling verified** through `/v1/chat/completions` (proper `tool_calls` objects with `--jinja`).

> [!NOTE]
> These numbers are for the **previous model** (dense Inkling-2-Mini). Qwen4-35B-A3B is a MoE with only 3B active parameters, so decode should be substantially faster — re-benchmark after the swap is verified and deployed, and record fresh numbers here.

### Qwen4-35B-A3B behavior

- Reasoning model: responses carry `reasoning_content` before the final answer — give agent clients a generous `max_tokens`. Reasoning depth is controllable per-request via `reasoning_effort`: `off`, `low`, `high` (default), or `xhigh`.
- Recommended sampling: thinking mode `temp=1.0`, `top_p=0.95`, `top_k=20`; non-thinking mode `temp=0.7`, `top_p=0.80`, `top_k=20`, `presence_penalty=1.5`.
- Clients that still send `model: "inkling-2-mini"` keep working on the LAN lane (llama-server ignores the requested model id); the id only matters for the AI Gateway allow-list, which now expects `qwen4-35b-a3b`.

```bash
# on turing, in the deploy path
docker compose ps
curl -s http://localhost:8080/health

# GPU actually in use during generation:
amd-smi watch -n 1   # or: watch -n 1 rocm-smi
```

Pipeline deploys require `turing` in the Ansible inventory with a `deploy` user ([HL-39](https://linear.app/consume-technologies/issue/HL-39/set-up-deploy-user-for-ssh-pipeline-access-on-the-r9700-gpu-host)); until then, deploy manually over SSH. Model-file changes only need `docker compose up -d` (no image pull).
