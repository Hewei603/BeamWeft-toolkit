"""Stable local entry point shared by MCP hosts and command-line users."""
import json
import os
import sys
from pathlib import Path


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    try:
        state = json.loads((root / "active.json").read_text(encoding="utf-8"))
        python = root / state["python"]
        entry = root / state["entry"]
        if not (python.is_file() and entry.is_file()):
            raise FileNotFoundError
    except (OSError, ValueError, KeyError):
        sys.exit("BeamWeft runtime unavailable. Run the Agent Toolkit installer again to repair this installation.")
    if os.name == "nt":
        # Windows execv starts a new process. Keep the host attached until its MCP server exits.
        import subprocess
        raise SystemExit(subprocess.call([str(python), str(entry), *sys.argv[1:]]))
    os.execv(str(python), [str(python), str(entry), *sys.argv[1:]])
