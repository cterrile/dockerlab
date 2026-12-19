#!/bin/sh
# One-shot model fetcher for the llama stack (HL-74).
#
# Idempotent: exits in ~1s when every file is already present, so the
# depends_on gate in docker-compose.yml adds no meaningful delay to
# routine redeploys. `hf download` resumes partial downloads and stages
# incomplete files under .cache/ inside the local dir, only moving them
# into place once complete — so "file exists" means "file is valid".
set -eu

MODEL_REPO="${MODEL_REPO:?MODEL_REPO is not set}"
MODEL_FILES="${MODEL_FILES:?MODEL_FILES is not set}"

for file in $MODEL_FILES; do
    if [ -f "/models/$file" ]; then
        echo "[fetch-model] /models/$file already present, skipping"
        continue
    fi
    echo "[fetch-model] downloading $file from $MODEL_REPO"
    hf download "$MODEL_REPO" "$file" --local-dir /models
done

echo "[fetch-model] all model files present"
