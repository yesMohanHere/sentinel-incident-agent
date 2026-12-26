#!/usr/bin/env bash
# One-command setup and demo for Sentinel.
#
#   ./setup.sh                         install, test, build the scenarios, check the example bundle and investigate it
#   ./setup.sh --no-run                everything except the model run
#   ./setup.sh --provider ollama       force a provider: sarvam | deepseek | ollama
#   ./setup.sh --incident <bundle>     investigate another bundle (default: examples/kestrel-fx-revenue)
#
# A model is needed only for the last step. The script picks the first one available:
#   SARVAM_API_KEY set   -> DeepSeek V4.1 Flash via Sarvam AI (default, ~30 s and ~Rs 1 per incident)
#   DEEPSEEK_API_KEY set -> DeepSeek API
#   Ollama running       -> qwen3:8b locally, fully offline (~5-9 min per incident on an 8 GB GPU)
# Keys can be exported in your shell or put in a .env file here (git-ignored). Never commit keys.
set -euo pipefail
cd "$(dirname "$0")"

RUN=1; PROVIDER=""; INCIDENT="examples/kestrel-fx-revenue"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-run) RUN=0; shift ;;
    --provider) PROVIDER="$2"; shift 2 ;;
    --incident) INCIDENT="$2"; shift 2 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see ./setup.sh --help)"; exit 2 ;;
  esac
done

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

step "Checking prerequisites"
command -v git >/dev/null || { echo "git is required"; exit 1; }
if ! command -v uv >/dev/null; then
  echo "uv is required (it also installs Python 3.12 if needed). Install it with:"
  echo "  curl -LsSf https://astral.sh/uv/install.sh | sh      # or: pipx install uv"
  exit 1
fi
uv --version

step "Installing dependencies (uv sync)"
uv sync

step "Running tests (read-only enforcement, masking, grounding, fix checks, approval gate, review page)"
uv run pytest -q

step "Building the 17 simulated incident worlds"
if [[ -f worlds/ho-10-iam-log-injection/manifest.json ]]; then
  echo "worlds/ already built (delete it to rebuild)"
else
  uv run sentinel generate
fi

step "Checking the incident bundle $INCIDENT"
uv run sentinel validate "$INCIDENT"

if [[ $RUN -eq 0 ]]; then
  echo; echo "Setup complete. Investigate with: uv run sentinel investigate $INCIDENT"; exit 0
fi

if [[ -f .env ]]; then set -a; source .env; set +a; fi
OLLAMA_HOST_URL="${SENTINEL_OLLAMA_HOST:-http://localhost:11434}"
if [[ -z "$PROVIDER" ]]; then
  if [[ -n "${SARVAM_API_KEY:-}" ]]; then PROVIDER=sarvam
  elif [[ -n "${DEEPSEEK_API_KEY:-}" ]]; then PROVIDER=deepseek
  elif curl -fsS --max-time 3 "$OLLAMA_HOST_URL/api/tags" 2>/dev/null | grep -q '"qwen3:8b"'; then PROVIDER=ollama
  fi
fi

if [[ -z "$PROVIDER" ]]; then
  step "No model available: skipping the investigation"
  cat <<EOF
To run an investigation, do one of:
  export SARVAM_API_KEY=...     (https://dashboard.sarvam.ai)   then ./setup.sh
  export DEEPSEEK_API_KEY=...   (https://platform.deepseek.com) then ./setup.sh
  ollama pull qwen3:8b && ollama serve                           then ./setup.sh   (offline, no key)

Meanwhile, the tools run without a model, for example:
EOF
  echo '  uv run sentinel tool examples/kestrel-fx-revenue query_warehouse '"'"'{"sql": "DROP TABLE raw.orders"}'"'"
  uv run sentinel tool examples/kestrel-fx-revenue query_warehouse '{"sql": "DROP TABLE raw.orders"}'
  echo; echo "Finished packages from earlier runs are in results/. Read them with: uv run sentinel review results"
  exit 0
fi

step "Investigating $INCIDENT with provider: $PROVIDER"
OUT="runs/setup-$(basename "$INCIDENT")-$(date +%Y%m%d-%H%M%S)"
uv run sentinel investigate "$INCIDENT" --provider "$PROVIDER" --out "$OUT"

step "Stopped at the approval gate"
echo "Read the package and approve, reject or send it back:  uv run sentinel review $OUT"
