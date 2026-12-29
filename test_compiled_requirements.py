"""Compiled solver packages carry the build's numerical dependency pair."""
from importlib import metadata
from types import SimpleNamespace

import pytest

import build


@pytest.fixture
def dependencies(monkeypatch, tmp_path):
    reqs = tmp_path / "requirements.txt"
    reqs.write_bytes(b"# preserve\r\nnumpy>=1.26,<3\r\nscipy>=1.11,<2\r\nhttpx>=0.27 # keep\n")
    dists = {name: SimpleNamespace(version=version, metadata={"Requires-Python": ">=3.11"})
             for name, version in (("numpy", "2.1.3"), ("scipy", "1.15.2"))}
    monkeypatch.setattr(metadata, "distribution", dists.__getitem__)
    monkeypatch.setattr(metadata, "requires", lambda name: ["numpy>=1.26,<2.7"])
    return reqs, dists


def test_compiled_pair_tracks_build_without_mutating_source(dependencies):
    reqs, dists = dependencies
    before = reqs.read_bytes()
    assert build.compiled_requirements(reqs) == b"# preserve\r\nnumpy==2.1.3\r\nscipy==1.15.2\r\nhttpx>=0.27 # keep\n"
    dists["scipy"].version = "1.16.0"
    assert b"scipy==1.16.0" in build.compiled_requirements(reqs)
    assert reqs.read_bytes() == before


def test_stable_abi_preserves_python_311(dependencies):
    reqs, dists = dependencies
    dists["scipy"].metadata["Requires-Python"] = ">=3.12"
    with pytest.raises(ValueError, match="Python 3.11"):
        build.compiled_requirements(reqs)


@pytest.mark.parametrize("version, why", [("3.0.0", "does not satisfy numpy"), ("2.7.1", "does not satisfy SciPy")])
def test_reject_incompatible_numerical_pair(dependencies, version, why):
    reqs, dists = dependencies
    dists["numpy"].version = version
    with pytest.raises(ValueError, match=why):
        build.compiled_requirements(reqs)


def test_missing_pair_fails_closed(dependencies):
    reqs, _ = dependencies
    reqs.write_bytes(b"numpy>=1.26,<3\n")
    with pytest.raises(ValueError, match="both numpy and scipy"):
        build.compiled_requirements(reqs)
