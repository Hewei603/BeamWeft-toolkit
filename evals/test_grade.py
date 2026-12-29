"""Counterexamples for assessment integrity. Use synthetic traces, never real user data."""
import contextlib
import io
import json
from pathlib import Path

import pytest
import grade


@pytest.mark.parametrize("case, a, b, spec, expected", [
    ("sign", -4, 4, {}, (False, False)),
    ("negative", -4.001, -4, {}, (True, False)),
    ("abs", -0.022, -0.021, {"abs_tol": .002}, (True, False)),
    ("slip", 1000, 1, {}, (False, True)),
    ("overflow", float("inf"), 1, {}, (False, False)),
    ("tiny", 1.e-300, 1.e300, {}, (False, True)),
    ("equalinf", float("inf"), float("inf"), {}, (False, False)),
    ("bool", True, 1, {}, (False, False)),
    ("shape", [[1, 2, 3, 4]], [[1, 2], [3, 4]], {"kind": "matrix"}, (False, False)),
    ("ragged", [[1], [2, 3, 4]], [[1, 2], [3, 4]], {"kind": "matrix"}, (False, False)),
    ("wrongunit", {"value": 5, "unit": "mW"}, 5, {"unit": "W"}, (False, False)),
    ("sameunit", 5.0, 5, {"unit": "W"}, (True, False)),
], ids=lambda x: x if isinstance(x, str) else None)
def test_measurement(case, a, b, spec, expected):
    result = grade.compare(a, b, spec)
    print(json.dumps([case, result]))
    assert result == expected


@pytest.mark.parametrize("case", ["file", "figure"])
def test_file(case, tmp_path):
    path = tmp_path / ("other.txt" if case == "file" else "other.png")
    if case == "file":
        path.write_text("unrelated", encoding="utf-8")
    else:
        from PIL import Image
        Image.new("RGB", (48, 30), "white").save(path)
    result = grade.compare(str(path), None, {"kind": "file"})
    print(json.dumps([case, result]))
    assert result == (False, False)


@pytest.mark.parametrize("case", [
    "empty", "notrial", "malformed", "legit", "missingmeta", "wrongmeta",
    "duplicate", "overbudget", "unrelated",
])
def test_trace(case, tmp_path):
    folder = tmp_path / "T5"
    folder.mkdir()
    path = folder / "trace.jsonl"
    call = {"name": "beamweft_study", "args": {"method": "fit_power_curve", "inputs": {"data_file": "power.csv"}}}
    line = json.dumps({"tool_calls": [call]}) + "\n"
    trace = {"empty": "", "malformed": line + "bad", "overbudget": line * 4,
             "unrelated": '{"tool_calls":[{"name":"other"}]}\n'}.get(case, line)
    path.write_text(trace, encoding="utf-8")
    answer = {k: grade.ref_value("T5", k) for k in grade.TASKS["T5"]["answer_keys"]}
    if case == "wrongmeta":
        answer["units"] = {"threshold_w": "mW"}
    if case != "notrial":
        text = json.dumps(answer)
        if case == "duplicate":
            text = '{"threshold_w":420,' + text[1:]
        (folder / "answer.json").write_text(text, encoding="utf-8")
    if case != "missingmeta":
        (folder / "meta.json").write_text(json.dumps({"transcript": str(path), "model": "fixture"}), encoding="utf-8")
    with contextlib.redirect_stdout(io.StringIO()):
        grade.grade(tmp_path)
    score = json.loads((tmp_path / "score.json").read_text(encoding="utf-8"))
    row = next(r for r in score["rows"] if r["task"] == "T5")
    print(json.dumps([case, row]))
    assert score["summary"]["total"] == len(grade.TASKS)
    if case == "missingmeta":
        assert row["correct"]
    if case == "notrial":
        assert not any(row[k] for k in ("correct", "zero_glue", "in_budget"))
    assert score["summary"]["fully_passed"] == int(case == "legit")
