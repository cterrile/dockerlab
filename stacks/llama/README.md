# llama

Local LLM inference on `turing` (single AMD Radeon AI PRO R9700, 32 GB, gfx1201/RDNA4), serving [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) via llama.cpp `llama-server` with the Vulkan backend, fronted by a [LiteLLM](https://docs.litellm.ai/docs/proxy/quick_start) gateway that keys, authenticates, and tracks every request ([HL-74](https://linear.app/consume-technologies/issue/HL-74/swap-llama-stack-to-qwen4-35b-a3b-with-automatic-model-download)). The single-session serving setup came from [HL-70](https://linear.app/consume-technologies/issue/HL-70/interim-fix-tune-llamacpp-parallelism-hermes-context-length-for).

- **Endpoint (LAN lane):** `http://192.168.5.212:4000/v1` — OpenAI-compatible API; admin UI at `/ui` (login with the master key from Infisical). Model id: `local` — a stable alias that always routes to whatever model is currently served (today `qwen4-35b-a3b`), so clients and key allow-lists never need updating on a model swap. Auth: LiteLLM virtual keys, one per agent/client.
- **Endpoint (gateway lane):** `https://ai.${DOMAIN}/v1` — same LiteLLM instance through a plain Pangolin resource. Same virtual keys as the LAN lane; budgets and session logs are LiteLLM's.
- **No direct llama-server access** — port 8080 is no longer published; llama-server is reachable only inside the compose network. Every request, internal or external, flows through LiteLLM so usage is tracked in one place.

## Architecture (HL-74)

```
agents (hermes, HA, dagu, local dev)  ──┐
                                        ├──  litellm :4000  ──  llama-server :8080 (compose network only)
internet clients via ai.${DOMAIN}   ──┘        │
                                             litellm-db (postgres: keys, budgets, spend logs)
```

Why LiteLLM instead of the previous split (direct untracked LAN lane + Pangolin AI Gateway):

- **Usage tracking across the board** — per-agent virtual keys mean token/request accounting per client in one UI. The Pangolin AI Gateway never saw LAN traffic, which is the majority of what we want tracked.
- **One key system** — internal and external clients share LiteLLM's revocable virtual keys with per-key budgets and model allow-lists; no more two key/budget systems to reconcile.
- **Better resilience for the tracked lane** — LiteLLM runs on `turing`, so the LAN lane is fully WAN-independent (the old AI Gateway lane depended on the VPS).
- **Trade-off:** LiteLLM is now the single front door — if it is down, all LLM traffic stops with it (healthchecks + `restart: unless-stopped` mitigate). And "spend" for a self-hosted model is $0 by design (explicit zero pricing in `litellm.yaml`); the value is the token/request accounting, which works regardless.

Secrets (Infisical, rendered to `.env` by the deploy role): `LITELLM_MASTER_KEY` (root credential, `sk-`-prefixed), `LITELLM_SALT_KEY` (**never rotate** — regenerating it makes every stored key unreadable), `LITELLM_DB_PASSWORD`, `HF_TOKEN` (read token for `hf download` — authenticated pulls avoid anonymous rate limits on the ~34 GB shard downloads).

### Managing keys

Create per-agent keys in the admin UI (`http://192.168.5.212:4000/ui`) or via the API:

```bash
curl -X POST http://192.168.5.212:4000/key/generate \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"key_alias": "hermes", "models": ["local"]}'
```

Use the `local` alias in key allow-lists (not the specific model id) so keys keep working across model swaps.

Revoke, budget, and inspect usage from the UI. Keys are stored in Postgres (volume `llama-litellm-db`, external + backed up).

## Image pinning (llama.cpp)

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

LiteLLM is pinned to an LTS release tag (`v1.108.26-lts`) rather than a digest — it's a stateless proxy in front of the pinned llama.cpp build, and upgrades are routine.

## Model weights

Weights are **not** in git. They live at `/home/deploy/models` on `turing` — outside the stack deploy path, because the deploy pipeline syncs this directory with `rsync --delete` and would otherwise delete them on every deploy.

### Automatic download (HL-74)

The `model-fetch` init container makes the deployment self-sufficient: on every `docker compose up -d` it checks `/home/deploy/models` and downloads anything missing via `hf download` (resumable; incomplete files are staged under a `.cache/` subdir and only moved into place once complete, so *file exists ⇒ file is valid*). The `llama` service is gated on `model-fetch` completing successfully (`depends_on` → `service_completed_successfully`), so the server never starts against a missing GGUF. Two useful properties:

- **Idempotent:** when all files are present the fetch exits in ~1 s and redeploys proceed normally.
- **Zero-downtime first download:** during the initial ~34 GB download, the previously-running `llama` container keeps serving — compose only recreates it after the fetch succeeds.

Repo and file list are configured via `MODEL_REPO` / `MODEL_FILES` in `docker-compose.yml`. To add optional files (e.g. the vision `mmproj`), append them to `MODEL_FILES`.

### Quant choice

| File | Size | Notes |
|---|---|---|
| `Qwen4-35B-A3B-Q4_K_M-0000{1..3}-of-00003.gguf` | 32.9 GB total (21.9 GB resident) | **current pick** — the only quant that fits 32 GB with KV headroom. HF publishes it as 3 split shards; there is no single-file Q4_K_M |
| `mtp-Qwen4-35B-A3B-Q4_0.gguf` | 1.09 GB | optional 1-layer MTP speculative-decode head (downloaded by default; no Q4_K_M build exists — Q4_0 is the closest quant) |
| `mmproj-Qwen4-35B-A3B-Q8_0.gguf` | 0.61 GB | optional vision encoder — add to `MODEL_FILES` to fetch |
| `Qwen4-35B-A3B-Q4_K-0000{1..3}-of-00003.gguf` | 32.9 GB total | non-imatrix Q4; Q4_K_M is the calibrated pick |
| `Qwen4-35B-A3B-Q2_K-0000{1..3}-of-00003.gguf` | 27.9 GB total | smaller, but a quality step down from Q4_K_M |
| `Qwen4-35B-A3B-Q8_0-0000{1..3}-of-00003.gguf` | 49.0 GB total (37.6 GB resident) | doesn't fit; don't use |

Resident size is far below file size because under llama.cpp's default `--lazy-mode auto`, the 14.1 GB per-layer n-gram embedding table stays on disk and is read on demand rather than loaded into RAM/VRAM. Q4_K_M is imatrix-calibrated; measured KL divergence vs BF16 is 0.1252 (87.9% top-token agreement).

Manual download on `turing` (equivalent to what the init container does):

```bash
mkdir -p /home/deploy/models
hf download ggml-org/Qwen4-35B-A3B-GGUF \
  Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf \
  Qwen4-35B-A3B-Q4_K_M-00002-of-00003.gguf \
  Qwen4-35B-A3B-Q4_K_M-00003-of-00003.gguf \
  mtp-Qwen4-35B-A3B-Q4_0.gguf \
  --local-dir /home/deploy/models
```

### Optional: MTP speculative decoding

The `mtp-Qwen4-35B-A3B-Q4_0.gguf` sidecar is downloaded by default so enabling it later is a one-flag change. Once the new image digest is verified on `turing`, add to the `llama` service `command`:

```
--spec-type draft-mtp --spec-draft-n-max 3 -md /models/mtp-Qwen4-35B-A3B-Q4_0.gguf
```

The [model card](https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF) reports ~22% faster generation with 3 draft tokens; confirm exact flag names with `llama-server --help` on the deployed build before enabling.

### Optional: vision input

Add `mmproj-Qwen4-35B-A3B-Q8_0.gguf` to `MODEL_FILES` in `docker-compose.yml`, then add `--mmproj /models/mmproj-Qwen4-35B-A3B-Q8_0.gguf` to the `command`. Note: requests with image content must then be allowed through LiteLLM as well (they pass through unchanged as OpenAI `image_url` content parts).

## Serving config

| Setting | Why |
|---|---|
| `--ctx-size 262144 --parallel 1` | One slot gets the full 262K context. `--ctx-size` is the total KV budget, so dropping `--parallel` from 2 does not grow VRAM; it stops splitting that budget in half. Qwen4's hybrid attention (3 of 4 layers are linear-attention, constant-size state) makes the KV cache tiny, so 262K is cheap here — native context is 1M if we ever need more. Hermes (sous-chef) pins `model.context_length` in `~/.hermes` on the host; update it there when changing models or limits. |
| `--jinja` | Uses the model's embedded chat template so tool calls serialize correctly — required for agentic clients. |
| `-ngl 999` | Offload all layers to the GPU. |
| `-fa on` | Flash attention. |
| `--alias qwen4-35b-a3b` | Upstream model id — must match `model:` under the specific `model_name` entry in `litellm.yaml`, since that is what LiteLLM forwards to llama-server. Clients request the stable `local` alias (or the specific id when testing a new model); LiteLLM rewrites the name before forwarding. Note: this is llama-server's flag — `--served-model-name` is vLLM's and is rejected with `invalid argument`. |
| `GGML_VK_ALLOW_GRAPHICS_QUEUE=1` | RADV throughput fix; significant on RDNA4. |
| no published ports | llama-server is reachable only inside the compose network; LiteLLM is the sole front door (see [Architecture](#architecture-hl-74)). |

## Backend choice: Vulkan over ROCm

Verified working on this exact image digest, and the community consensus for RDNA4 at 1–2 concurrent users is Vulkan for slightly faster decode, ROCm for faster prefill/TTFT (Phoronix Oct 2026, Level1Techs). Vulkan also needs **no ROCm install on the host** — only Mesa — and no `/dev/kfd` passthrough. If prefill on long agent contexts feels slow later, benchmark the ROCm image (`server-rocm`, needs `--device /dev/kfd` and `group_add: [video, render]`) with `llama-bench` before switching.

Host prerequisites: Resize BAR enabled in BIOS; `amdgpu` kernel driver present (`/dev/dri` exists).

## Security

`llama-server` has no authentication and is deliberately **not published** — it is reachable only from within the compose network, and only LiteLLM talks to it. All client-facing access is LiteLLM:

- **LAN lane** (`http://192.168.5.212:4000/v1`): trusted services (Home Assistant, Hermes, Dagu, local dev) connect directly with per-agent LiteLLM virtual keys. This lane is WAN-independent — LiteLLM runs on `turing`, so it keeps working if the WAN drops.
- **Gateway lane** (`https://ai.${DOMAIN}/v1`): a plain Pangolin HTTP resource (blueprint labels on the `litellm` service, routing to `litellm:4000` over the shared `pangolin` network — same pattern as hermes/monica). `sso` stays **off**: browser-SSO 403s API-key clients before their key is ever checked (the HL-40 lesson). Auth is LiteLLM's virtual keys — per-client, revocable, budgeted.

This **replaces** the [HL-40](https://linear.app/consume-technologies/issue/HL-40/expose-the-llama-stack-through-the-pangolin-ai-gateway) Pangolin AI Gateway resource: budgets and session logs moved from Pangolin into LiteLLM. Two manual cleanup items in the Pangolin console (not doable from this repo): delete the now-unused org-level Custom provider `turing-llama`, and if the `ai.${DOMAIN}` resource doesn't re-apply cleanly from AI-gateway mode to a plain resource, delete it and let the blueprint recreate it.

The LiteLLM admin UI is reachable on both lanes (LAN at `/ui`, and via the gateway resource). It is protected by the master-key login — the master key lives only in Infisical and should never be handed out to agents; agents get virtual keys.

## Ops

### Measured on turing (2026-11-28, Inkling-2-Mini IQ4_NL, Vulkan, 64K ctx)

- Decode: **~27 tok/s** single-stream; prefill ~190 tok/s on ~100-token prompts (improves with longer prompts/batching).
- **Tool calling verified** through `/v1/chat/completions` (proper `tool_calls` objects with `--jinja`).

> [!NOTE]
> These numbers are for the **previous model** (dense Inkling-2-Mini). Qwen4-35B-A3B is a MoE with only 3B active parameters, so decode should be substantially faster — re-benchmark after the swap is verified and deployed, and record fresh numbers here. LiteLLM adds a small per-request overhead; `drop_params` is on so heterogeneous agent clients don't 400.

### Qwen4-35B-A3B behavior

- Reasoning model: responses carry `reasoning_content` before the final answer — give agent clients a generous `max_tokens`. Reasoning depth is controllable per-request via `reasoning_effort`: `off`, `low`, `high` (default), or `xhigh`.
- Recommended sampling: thinking mode `temp=1.0`, `top_p=0.95`, `top_k=20`; non-thinking mode `temp=0.7`, `top_p=0.80`, `top_k=20`, `presence_penalty=1.5`.

```bash
# on turing, in the deploy path
docker compose ps
curl -s http://localhost:4000/health/liveliness   # LiteLLM liveness
curl -s http://localhost:4000/health               # full check: LiteLLM + upstream llama-server

# a real end-to-end test through the front door (replace $KEY with a virtual
# key) — "local" is what clients use; the specific id also works:
curl -s http://localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"model": "local", "messages": [{"role": "user", "content": "ping"}], "max_tokens": 64}'

# per-key usage / spend:
curl -s http://localhost:4000/key/info?key=$KEY -H "Authorization: Bearer $LITELLM_MASTER_KEY"

# GPU actually in use during generation:
amd-smi watch -n 1   # or: watch -n 1 rocm-smi
```

Pipeline deploys require `turing` in the Ansible inventory with a `deploy` user ([HL-39](https://linear.app/consume-technologies/issue/HL-39/set-up-deploy-user-for-ssh-pipeline-access-on-the-r9700-gpu-host)); until then, deploy manually over SSH. Model-file changes only need `docker compose up -d` (no image pull). New Infisical secrets (`LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `LITELLM_DB_PASSWORD`, `HF_TOKEN`) must exist in prod before the next deploy — the role asserts on missing ones.

### Client migration checklist (post-deploy)

- [ ] Create virtual keys in the LiteLLM UI for each agent (hermes, HA, dagu, personal dev) and hand them out.
- [ ] Point Hermes/sous-chef at `http://192.168.5.212:4000/v1` with its key; pin its model to `local` (stable across future swaps) and update `context_length` in `~/.hermes` to the new model's limit.
- [ ] Point Home Assistant's conversation agent at the same base URL/key.
- [ ] Delete the `turing-llama` provider in the Pangolin console; recreate the `ai.${DOMAIN}` resource if the blueprint didn't convert it.
- [ ] Revoke and delete any old Pangolin AI Gateway keys.
