"""Locate the workbench used by the toolkit source and build commands."""

import os
from pathlib import Path


def engine_checkout(toolkit_root, override=None):
    explicit = override or os.environ.get("BEAMWEFT_ENGINE_SOURCE")
    if explicit:
        return Path(explicit).resolve()
    parent = toolkit_root.parent
    for candidate in (parent, parent / "workbench", parent / "01 源码开发测试" / "工作台源码", parent / "LaserClaw"):
        if (candidate / "backend" / "app" / "version.py").is_file():
            return candidate.resolve()
    return (parent / "workbench").resolve()
