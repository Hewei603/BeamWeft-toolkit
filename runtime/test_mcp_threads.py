"""Check the real entry point before either numerical library initializes."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize(("module", "command", "host", "default"), [
    ("__main__", "mcp", {}, "1"),
    ("__main__", "mcp", {"OPENBLAS_NUM_THREADS": "3"}, None),
    ("__main__", "mcp", {"OPENBLAS_DEFAULT_NUM_THREADS": "2"}, None),
    ("__main__", "mcp", {"OMP_NUM_THREADS": "2"}, None),
    ("__main__", "mcp", {"GOTO_NUM_THREADS": "2"}, None),
    ("__main__", "capabilities", {}, None),
    ("embedded", "mcp", {}, None),
])
def test_threads_at_first_numerical_import(module, command, host, default):
    entry = Path(__file__).with_name("beamweft.py")
    names = ("OPENBLAS_NUM_THREADS", "OPENBLAS_DEFAULT_NUM_THREADS", "OMP_NUM_THREADS", "GOTO_NUM_THREADS")
    env = {name: value for name, value in os.environ.items() if name not in names}
    # Use a fresh process. The pytest parent can already have initialized NumPy.
    probe = """
import json, os, runpy, sys
from pathlib import Path
entry, module, command, *names = sys.argv[1:]
sys.path.insert(0, str(Path(entry).parent))
sys.argv = [entry, command]

def at_import(event, args):
    if event == "import" and args[0] in ("numpy", "scipy"):
        print(json.dumps({name: os.environ[name] for name in names if name in os.environ}))
        raise SystemExit(0)

sys.addaudithook(at_import)
runpy.run_path(entry, run_name=module)
raise AssertionError("No numerical library import")
"""
    result = subprocess.run([sys.executable, "-I", "-B", "-c", probe, str(entry), module, command, *names],
                            env={**env, **host}, capture_output=True, text=True, check=True, timeout=20)
    assert json.loads(result.stdout) == ({"OPENBLAS_NUM_THREADS": default} if default else host)

