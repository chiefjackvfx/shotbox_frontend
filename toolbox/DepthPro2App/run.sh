#!/bin/sh
set -eu

app_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$app_dir/../../venv/bin/python" "$app_dir/depthpro2_app.py" "$@"
