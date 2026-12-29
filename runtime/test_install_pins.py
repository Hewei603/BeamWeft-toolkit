"""An installer must not approve a stale numerical environment on the strength of a ready file."""
import asyncio
from importlib import metadata

import pytest

import verify


@pytest.mark.parametrize("wrong", ("numpy", "scipy", "mpmath", "absent"))
def test_wrong_dependency_refused_before_server_start(tmp_path, monkeypatch, wrong):
    values = {"numpy": "2.1.4", "scipy": "1.15.2", "mpmath": "1.3.0"}
    text = "".join(f"{k}=={v}\n" for k, v in values.items())
    (tmp_path / "requirements.txt").write_text(text, encoding="utf-8")
    if wrong == "absent":
        values.pop("scipy")
    else:
        values[wrong] = "0.0.1"

    def version(name):
        if name not in values:
            raise metadata.PackageNotFoundError(name)
        return values[name]

    def unexpected_server(*args, **kwargs):
        pytest.fail("server started with incompatible dependencies")

    monkeypatch.setattr(metadata, "version", version)
    monkeypatch.setattr(verify, "stdio_client", unexpected_server)
    with pytest.raises(ValueError, match="Numerical dependency mismatch.*Run this installer again"):
        asyncio.run(verify.verify(str(tmp_path / "beamweft.py"), str(tmp_path)))


def test_valid_pins_and_source_ranges(tmp_path, monkeypatch):
    text = "# numpy==0\nnumpy==2.1.4\nscipy>=1.11,<2\nmpmath==1.3.0  # pinned\n"
    (tmp_path / "requirements.txt").write_text(text, encoding="utf-8")
    monkeypatch.setattr(metadata, "version", {"numpy": "2.1.4", "mpmath": "1.3.0"}.__getitem__)
    verify.check_numerical_pins(str(tmp_path / "beamweft.py"))
