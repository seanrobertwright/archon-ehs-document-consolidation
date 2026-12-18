#!/usr/bin/env sh
# Starts the local server and opens the home page (main window) and the presenter view in your default browser.
cd "$(dirname "$0")" && python3 serve.py "$@"
