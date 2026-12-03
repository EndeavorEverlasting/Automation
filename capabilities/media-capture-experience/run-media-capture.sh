#!/bin/sh
set -eu
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "$#" -eq 0 ]; then
  set -- gui
fi
exec python3 "$SCRIPT_DIR/capture.py" "$@"
