#!/usr/bin/env bash
# One-step setup of the FinNova assistant on macOS (or Linux):
#   1. install Ollama (asks first) and start it
#   2. download the models qwen3:4b-instruct and nomic-embed-text
#   3. install the Python packages into API/.venv
#   4. build the vector store and run the chatbot demo
#
# Usage (from anywhere):
#   bash Assistant/setup.sh            # everything, asks before installing Ollama
#   bash Assistant/setup.sh --yes      # do not ask
#   bash Assistant/setup.sh --no-demo  # skip demo.py at the end
#
# Running it again is safe: every step checks what is already done.

set -euo pipefail

LLM_MODEL="${FINNOVA_LLM_MODEL:-qwen3:4b-instruct}"
EMBED_MODEL="${FINNOVA_EMBED_MODEL:-nomic-embed-text}"
OLLAMA_URL="${OLLAMA_HOST:-http://localhost:11434}"

ASSUME_YES=0
RUN_DEMO=1
for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    --no-demo) RUN_DEMO=0 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (see --help)"; exit 2 ;;
  esac
done

ASSISTANT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$ASSISTANT_DIR")"
API_DIR="$REPO_DIR/API"
VENV="$API_DIR/.venv"

bold() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31mError: %s\033[0m\n' "$*" >&2; exit 1; }

confirm() {
  [ "$ASSUME_YES" = 1 ] && return 0
  read -r -p "$1 [Y/n] " answer
  case "$answer" in [nN]*) return 1 ;; *) return 0 ;; esac
}

ollama_up() { curl -fsS --max-time 2 "$OLLAMA_URL/api/version" >/dev/null 2>&1; }

# ---------------------------------------------------------------------------
bold "1/4  Ollama"
# ---------------------------------------------------------------------------
if ! command -v ollama >/dev/null 2>&1; then
  if [ "$(uname)" = "Darwin" ] && command -v brew >/dev/null 2>&1; then
    confirm "Ollama is not installed. Install it with Homebrew (brew install --cask ollama-app)?" \
      || fail "Ollama is needed. Install it from https://ollama.com/download and run this script again."
    brew install --cask ollama-app
  else
    confirm "Ollama is not installed. Install it with the official script from https://ollama.com/install.sh?" \
      || fail "Ollama is needed. Install it from https://ollama.com/download and run this script again."
    curl -fsSL https://ollama.com/install.sh | sh
  fi
  command -v ollama >/dev/null 2>&1 || fail "ollama is still not on the PATH. Open a new terminal and run this script again."
fi
echo "Ollama: $(ollama --version 2>/dev/null | tail -1)"

if ! ollama_up; then
  echo "Starting Ollama..."
  if [ "$(uname)" = "Darwin" ] && [ -d "/Applications/Ollama.app" ]; then
    open -a Ollama                      # the menu bar app runs the server
  else
    nohup ollama serve >"${TMPDIR:-/tmp}/ollama-serve.log" 2>&1 &
  fi
  for _ in $(seq 1 30); do ollama_up && break; sleep 1; done
  ollama_up || fail "Ollama did not start. Open the Ollama app (or run: ollama serve) and try again."
fi
echo "Ollama is running at $OLLAMA_URL"

# ---------------------------------------------------------------------------
bold "2/4  Models: $LLM_MODEL and $EMBED_MODEL"
# ---------------------------------------------------------------------------
# ollama pull only downloads what is missing, so this is quick the second time
ollama pull "$LLM_MODEL"
ollama pull "$EMBED_MODEL"

# ---------------------------------------------------------------------------
bold "3/4  Python packages (in API/.venv)"
# ---------------------------------------------------------------------------
version_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; }

if [ -x "$VENV/bin/python" ] && ! version_ok "$VENV/bin/python"; then
  fail "API/.venv uses $("$VENV/bin/python" --version 2>&1), but LangChain needs Python 3.10 or newer.
Install a newer Python (for example: brew install python@3.12), delete API/.venv and run this script again."
fi

if [ ! -x "$VENV/bin/python" ]; then
  PYTHON=""
  for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && version_ok "$candidate"; then PYTHON="$candidate"; break; fi
  done
  [ -n "$PYTHON" ] || fail "Python 3.10 or newer is needed (the macOS system python3 can be 3.9).
Install it, for example with: brew install python@3.12"
  echo "Creating API/.venv with $($PYTHON --version)"
  "$PYTHON" -m venv "$VENV"
fi

"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -r "$API_DIR/requirements.txt" -r "$ASSISTANT_DIR/requirements.txt"
echo "Installed into API/.venv ($("$VENV/bin/python" --version))"

# ---------------------------------------------------------------------------
bold "4/4  Vector store and chatbot demo"
# ---------------------------------------------------------------------------
cd "$ASSISTANT_DIR"
"$VENV/bin/python" -m finnova_assistant.ingest

if [ "$RUN_DEMO" = 1 ]; then
  echo
  echo "Running the demo questions (the first answer is slower while the model loads)..."
  "$VENV/bin/python" demo.py
fi

cat <<EOF

Done. The FinNova assistant is ready.

  Chat in the terminal:   cd Assistant && ../API/.venv/bin/python chat.py
  Demo transcript:        Assistant/demo_transcript.md
  In the wallet app:      cd API && source .venv/bin/activate && python app.py
                          (second terminal) cd Wallet/frontend && npm install && npm run dev
                          then open http://localhost:5173/app/ and click "Ask FinNova"
EOF
