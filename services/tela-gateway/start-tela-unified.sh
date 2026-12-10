#!/usr/bin/env bash
# Compatibility entry point; all service management is implemented in Python.
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
exec "${TELA_PYTHON:-python3}" -B "$script_dir/start-tela-web.py" "$@"
