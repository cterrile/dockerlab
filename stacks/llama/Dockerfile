# llama-model-fetch: one-shot init container that guarantees the GGUF weights
# exist in /models before llama-server starts. Built in-stack by the deploy
# role (same pattern as hermes-agent) — see fetch-model.sh and the llama
# stack README. Repo/file selection happens via env vars in docker-compose.yml.
FROM python:3.12-slim

RUN pip install --no-cache-dir "huggingface_hub[hf_transfer]"

COPY fetch-model.sh /usr/local/bin/fetch-model

ENTRYPOINT ["fetch-model"]
