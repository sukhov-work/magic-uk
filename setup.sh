#!/usr/bin/env bash
# One-time setup: venv, pip dependencies, optional layout detector, selftest, and ./mb doctor to show what is ready.
# Everything installs into ./.venv. No Homebrew, no Java, no Docker.
#   WITH_YOLO=0 bash setup.sh   skips the optional DocLayout-YOLO detector (saves ~2 GB and a few minutes)
#   DEV=1 bash setup.sh         also installs the test tools (requirements-dev.txt)
set -uo pipefail
cd "$(dirname "$0")"

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then echo "ERROR: need Python 3.9 or newer on PATH"; exit 1; fi
echo "Using $($PY -V)"

[ -d .venv ] || "$PY" -m venv .venv || { echo "ERROR: could not create .venv"; exit 1; }
.venv/bin/python -m pip install -q -U pip wheel
.venv/bin/python -m pip install -q -r requirements.txt || { echo "ERROR: pip install -r requirements.txt failed"; exit 1; }
if [ "${DEV:-0}" = "1" ]; then
  .venv/bin/python -m pip install -q -r requirements-dev.txt || { echo "ERROR: pip install -r requirements-dev.txt failed"; exit 1; }
fi

if [ "${WITH_YOLO:-1}" = "1" ]; then
  echo "Installing the optional figure detector (DocLayout-YOLO; pulls PyTorch)..."
  if .venv/bin/python -m pip install -q doclayout-yolo huggingface_hub; then
    TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1 .venv/bin/python - <<'PY' || echo "WARN: the detector did not load; the built-in CV detector will be used instead"
from huggingface_hub import hf_hub_download
p = hf_hub_download(repo_id="juliozhao/DocLayout-YOLO-DocStructBench",
                    filename="doclayout_yolo_docstructbench_imgsz1024.pt")
from doclayout_yolo import YOLOv10
YOLOv10(p)
print("figure detector ready:", p)
PY
  else
    echo "WARN: doclayout-yolo did not install; the built-in CV detector will be used instead"
  fi
fi

chmod +x mb
mkdir -p input
./mb selftest
./mb doctor
