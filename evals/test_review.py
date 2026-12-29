"""Equivalence and independently reviewed overlay acceptance."""
import hashlib
import pytest

import grade


def test_review_bound_to_bytes(tmp_path):
    image = tmp_path / "reviewed.svg"
    image.write_text('<svg xmlns="http://www.w3.org/2000/svg"><title>Reviewer fixture</title></svg>', encoding="utf-8")
    approved = hashlib.sha256(image.read_bytes()).hexdigest()
    assert grade.compare(str(image), approved, {"kind": "file"}) == (True, False)
    image.write_text("<svg/>", encoding="utf-8")
    assert grade.compare(str(image), approved, {"kind": "file"}) == (False, False)


@pytest.mark.parametrize("answer", [5, "5", {"value": 5, "unit": "μm"}])
def test_equivalences(answer):
    assert grade.compare(answer, 5, {"unit": "µm"}) == (True, False)


def test_signed_matrix():
    assert grade.compare([[-5, 3], [2, 4]], [[-5, 3], [2, 4]], {"kind": "matrix"}) == (True, False)
    assert grade.compare([[5, 3], [2, 4]], [[-5, 3], [2, 4]], {"kind": "matrix"}) == (False, False)
