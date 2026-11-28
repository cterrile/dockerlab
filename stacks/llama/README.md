# llama

Local LLM inference on `turing` (single AMD Radeon AI PRO R9700, 32 GB, gfx1201/RDNA4), serving [Inkling 2 Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) via llama.cpp `llama-server` with the Vulkan backend. OpenAI-compatible API for 1–2 concurrent users on agentic workloads.

- **Endpoint:** `http://<turing>:8080` — web UI at `/`, API at `/v1/chat/completions`, health at `/health`
- **No auth** — deliberately LAN-only. Do **not** expose this stack through Pangolin without adding an auth proxy in front (see [Security](#security)).

## Image pinning

The image is pinned by digest, not by the floating `server-vulkan` tag:

```
ghcr.io/ggml-org/llama.cpp:server-vulkan@sha256:1ba441f2843f86e99ec64a218c427bd2d391393a73b39b9ec2c2e69a0ae9be4e
```

This is the build verified on `turing` on 2026-11-27 ([HL-38](https://linear.app/consume-technologies/issue/HL-38/add-llamacpp-llm-serving-stack-for-the-r9700-gpu-host)). The `server-vulkan` image has a history of GPU-detection regressions on AMD (llama.cpp issues [#24474](https://github.com/ggml-org/llama.cpp/issues/24474), [#24651]), so **re-verify before every bump**:

```bash
docker run --rm --device /dev/dri \
  --entrypoint /app/llama-server \
  ghcr.io/ggml-org/llama.cpp:server-vulkan --list-devices
# Expect: Vulkan0: AMD Radeon AI PRO R9700 (RADV GFX1201) (32768 MiB, ...)
```

Then run a short generation with the actual GGUF (Inkling 2 Mini's looped layers need a recent build — the looped-layer layout plus the NVFP4 per-expert scale fix) before updating the digest.

## Model weights

Weights are **not** in git. They live at `/home/deploy/models` on `turing` — outside the stack deploy path, because the deploy pipeline syncs this directory with `rsync --delete` and would otherwise delete them on every deploy.

Download on `turing`:

```bash
mkdir -p /home/deploy/models
huggingface-cli download ggml-org/Inkling-2-Mini-GGUF \
  Inkling-2-Mini-IQ4_NL.gguf \
  --local-dir /home/deploy/models
```

Quant choice on a 32 GB card (weights + KV cache must fit):

- `Inkling-2-Mini-IQ4_NL.gguf` (17.6 GB) — current pick; keeps non-expert weights near-lossless (ggml-org measured ~95.5% top-token agreement vs BF16).
- `Inkling-2-Mini-Q8_0.gguf` (27.8 GB) — leaves no VRAM for KV cache on 32 GB; don't use.
- BF16 (52.2 GB) — doesn't fit.

Vision input (optional): download `mmproj-Inkling-2-Mini-Q8_0.gguf` from the same repo into `/home/deploy/models` and add `--mmproj /models/mmproj-Inkling-2-Mini-Q8_0.gguf` to the `command` in `docker-compose.yml`.

## Serving config

| Setting | Why |
|---|---|
| `--ctx-size 131072 --parallel 2` | 64K-token context per slot for 2 concurrent agent sessions. If startup OOMs (weights ~17.6 GB + KV on a 32 GB card), drop to `--ctx-size 65536` first. |
| `--jinja` | Uses the model's embedded chat template so tool calls serialize correctly — required for agentic clients. |
| `-ngl 999` | Offload all layers to the GPU. |
| `-fa on` | Flash attention. |
| `GGML_VK_ALLOW_GRAPHICS_QUEUE=1` | RADV throughput fix; significant on RDNA4. |

## Backend choice: Vulkan over ROCm

Verified working on this exact image digest, and the community consensus for RDNA4 at 1–2 concurrent users is Vulkan for slightly faster decode, ROCm for faster prefill/TTFT (Phoronix Oct 2026, Level1Techs). Vulkan also needs **no ROCm install on the host** — only Mesa — and no `/dev/kfd` passthrough. If prefill on long agent contexts feels slow later, benchmark the ROCm image (`server-rocm`, needs `--device /dev/kfd` and `group_add: [video, render]`) with `llama-bench` before switching.

Host prerequisites: Resize BAR enabled in BIOS; `amdgpu` kernel driver present (`/dev/dri` exists).

## Security

`llama-server` has no authentication. This stack publishes port 8080 on the LAN and is intentionally **not** fronted by Pangolin. Anything that can reach `turing:8080` can use the model (and read the web UI). Keep it LAN-only, or put an auth proxy (e.g. Pangolin + a basic-auth/OIDC forward-auth) in front before any wider exposure.

## Ops

### Measured on turing (2026-11-28, IQ4_NL, Vulkan, 64K ctx)

- Decode: **~27 tok/s** single-stream; prefill ~190 tok/s on ~100-token prompts (improves with longer prompts/batching). This is the no-drafter GGUF path — if more speed is needed later, options are Unsloth's DSpark-drafter llama.cpp build or a vLLM port of the official checkpoint.
- **Tool calling verified** through `/v1/chat/completions` (proper `tool_calls` objects with `--jinja`).
- Inkling 2 Mini is a reasoning model: responses carry `reasoning_content` before the final answer — give agent clients a generous `max_tokens`.

```bash
# on turing, in the deploy path
docker compose ps
curl -s http://localhost:8080/health

# GPU actually in use during generation:
amd-smi watch -n 1   # or: watch -n 1 rocm-smi
```

Pipeline deploys require `turing` in the Ansible inventory with a `deploy` user ([HL-39](https://linear.app/consume-technologies/issue/HL-39/set-up-deploy-user-for-ssh-pipeline-access-on-the-r9700-host)); until then, deploy manually over SSH. Model-file changes only need `docker compose up -d` (no image pull).
