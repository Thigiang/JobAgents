#!/bin/sh
# Render docs/walkthrough/ai_walkthrough.html to AI_Walkthrough.pdf in the project folder (uses Google Chrome).
set -e
cd "$(dirname "$0")/../.."
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu --no-pdf-header-footer \
  --user-data-dir="$(mktemp -d)" --print-to-pdf="$PWD/AI_Walkthrough.pdf" "file://$PWD/docs/walkthrough/ai_walkthrough.html"
