"""An open-source payload must carry the project attribution."""
from unittest.mock import patch

import build


def test_toolkit_notice_in_payload(tmp_path):
    backend = tmp_path / "backend" / "app"
    backend.mkdir(parents=True)
    (backend / "version.py").touch()
    (tmp_path / "LICENSE").touch()
    with patch.object(build, "RUNTIME_MODULES", {}):
        files = build.package_files(engine_source=tmp_path)
    assert files["NOTICE"].read_bytes() == (build.HERE / "NOTICE").read_bytes()
    assert files["LICENSE"] == tmp_path / "LICENSE"
