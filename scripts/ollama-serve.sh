#!/usr/bin/env bash
# Start an Ollama server tuned for an 8 GB GPU: flash attention + 8-bit KV cache roughly halves KV memory,
# so qwen3:8b with a 16k context stays (almost) fully on the GPU (~2x faster generation on an RTX 5060 8 GB).
# Uses the models already pulled by the system Ollama install; does not modify it.
set -euo pipefail
PORT="${PORT:-11435}"
export OLLAMA_HOST="127.0.0.1:${PORT}"
export OLLAMA_FLASH_ATTENTION=1
export OLLAMA_KV_CACHE_TYPE=q8_0
if [ -z "${OLLAMA_MODELS:-}" ] && [ -d /usr/share/ollama/.ollama/models ]; then export OLLAMA_MODELS=/usr/share/ollama/.ollama/models; fi
echo "Ollama on http://${OLLAMA_HOST}  (export SENTINEL_OLLAMA_HOST=http://${OLLAMA_HOST})"
exec ollama serve
