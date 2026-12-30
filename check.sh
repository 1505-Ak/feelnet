#!/bin/sh
set -eu
cd "$(dirname "$0")"
python -m unittest discover -s tests -v
python test_installation.py
if command -v node >/dev/null; then node --check static/app.js; fi
