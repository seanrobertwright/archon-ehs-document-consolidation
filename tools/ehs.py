"""Convenience entry point: python tools/ehs.py --config <site.toml> <command> ..."""

import runpy
import sys
from pathlib import Path

sys.dont_write_bytecode = True
CLI = Path(__file__).resolve().parents[1] / ".archon" / "workflows" / "ehs" / ".shared" / "ehs_cli.py"
sys.argv[0] = str(CLI)
runpy.run_path(str(CLI), run_name="__main__")
