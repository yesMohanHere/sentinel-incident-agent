#!/usr/bin/env bash
# Build docs/design.pdf from docs/design.md. Needs Chrome or Chromium. The brief allows at most 4 pages.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
uv run python - "$tmp/design.html" <<'PY'
import sys
from markdown_it import MarkdownIt
body = MarkdownIt("commonmark").enable("table").render(open("docs/design.md").read())
css = ("@page{size:A4;margin:14mm 15mm}body{font:10pt/1.3 Arial,sans-serif}pre{font-size:7.6pt;line-height:1.1}code{font-size:9pt}"
       "table{border-collapse:collapse;font-size:8.8pt;width:100%}td,th{border:1px solid #999;padding:1px 4px;vertical-align:top;text-align:left}"
       "h1{font-size:15pt;margin:0 0 3px}h2{font-size:12.5pt;margin:7px 0 2px}p,ul{margin:3px 0}")
open(sys.argv[1], "w").write(f"<!DOCTYPE html><meta charset=utf8><title>Sentinel design document</title><style>{css}</style>{body}")
PY
chrome="$(command -v google-chrome || command -v chromium || command -v chromium-browser)"
"$chrome" --headless --disable-gpu --user-data-dir="$tmp/profile" --no-pdf-header-footer --print-to-pdf="$PWD/docs/design.pdf" "file://$tmp/design.html" >/dev/null 2>&1
pdfinfo docs/design.pdf | grep Pages
