"""Score cheap-model runs against reference.json.

A run directory looks like:
    runs/<label>/<task_id>/answer.json     # written by the agent under test
    runs/<label>/<task_id>/meta.json       # {"transcript": "<path to transcript.jsonl>", "model": "..."}

Usage:  python grade.py runs/<label>
Prints a Markdown scoreboard and writes runs/<label>/score.json.
"""
import hashlib
import json
import math
import re
import shlex
import sys
from pathlib import Path, PureWindowsPath

HERE = Path(__file__).resolve().parent
TASKS = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
REF = json.loads((HERE / "reference.json").read_text(encoding="utf-8"))


def ref_value(task_id, key):
    spec = TASKS[task_id]["answer_keys"][key]
    if "ref_path" in spec:
        node = REF[task_id]
        for part in spec["ref_path"].split("."):
            node = node[part] if not part.isdigit() else node[int(part)]
        return node
    return REF[task_id][key]


def _unit(unit):
    return str(unit).strip().replace("μ", "µ")


def _strict_pairs(items):
    data = {}
    for key, value in items:
        if key in data:
            raise ValueError("duplicate key")
        data[key] = value
    return data


def _object(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_strict_pairs)
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def compare(answer, reference, spec):
    """Return correctness and probable power-of-ten unit slip."""
    kind = spec.get("kind", "number")
    if kind == "file":
        # Only an independent reviewer may attest to the plotted data.
        if not isinstance(answer, str) or not isinstance(reference, str):
            return False, False
        path = Path(answer)
        if not path.is_absolute() or path.suffix.lower() not in {".png", ".svg"}:
            return False, False
        try:
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except (OSError, ValueError):
            return False, False
        return digest == reference, False
    if kind == "text":
        return str(answer).strip().lower() == str(reference).strip().lower(), False
    if isinstance(answer, dict):
        if set(answer) != {"unit", "value"} or _unit(answer["unit"]) != _unit(spec.get("unit", "")):
            return False, False
        answer = answer["value"]
    if kind == "matrix":
        if not isinstance(answer, list) or not answer or len(answer) != len(reference):
            return False, False
        checks = []
        for row, target in zip(answer, reference):
            if not isinstance(row, list) or not row or len(row) != len(target):
                return False, False
            checks.extend(compare(a, r, {**spec, "kind": "number"}) for a, r in zip(row, target))
        return all(ok for ok, _ in checks), any(slip for _, slip in checks)
    if isinstance(answer, bool) or isinstance(reference, bool):
        return False, False
    try:
        a, r = float(answer), float(reference)
    except (TypeError, ValueError, OverflowError):
        return False, False
    if not (math.isfinite(a) and math.isfinite(r)):
        return False, False
    if "abs_tol" in spec:
        ok = abs(a - r) <= spec["abs_tol"]
    else:
        ok = math.isclose(a, r, rel_tol=spec.get("rel_tol", 0.02))
    slip = False
    if not ok and a and r:
        decades = math.log10(abs(a)) - math.log10(abs(r))
        slip = abs(decades) > 0.9 and abs(decades - round(decades)) < 0.05
    return ok, slip


DISCOVERY = ("capabilities", "catalog", "schema", "materials", "--help", "-h")


def _decode_args(args):
    """Transcript tool arguments arrive as JSON-encoded strings; decode each value."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return {"raw": args}
    if not isinstance(args, dict):
        return {"raw": args}
    out = {}
    for key, value in args.items():
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass
        out[key] = value
    return out


# Syntactic evidence only. A transcript is not an execution receipt.
_COMPUTE = {"run": "model", "scan": "scan", "chain": "graph", "study": "method", "matrix": "axes"}


def _mcp_kind(tool, args):
    command = tool.removeprefix("beamweft_").replace("_", "-")
    if command in DISCOVERY or command in ("render", "inspect-package"):
        return "discovery_calls"
    if command == "example":
        return "discovery_calls" if args.get("template") == "list" else "beamweft_calls"
    if command not in _COMPUTE or not args.get(_COMPUTE[command]):
        return None
    if command in ("study", "matrix"):
        if not isinstance(args.get("method"), str) or not args["method"].strip():
            return None
        if not isinstance(args.get("inputs" if command == "study" else "base_inputs"), dict):
            return None
    return "beamweft_calls"


def _cli_kind(cmd):
    """Recognize one direct CLI invocation, preserving Windows paths and spaces."""
    try:
        words = [w.strip("\u0022'") for w in shlex.split(cmd, posix=False)]
    except ValueError:
        return None
    if not words or any(w in ("|", ";", "&&", "||") for w in words):
        return None
    if words[0] == "&":
        words.pop(0)
    if not words or not re.fullmatch(r"(?:py|python)(?:3(?:\.\d+)?)?(?:\.exe)?", PureWindowsPath(words.pop(0)).name, re.I):
        return None
    if words and re.fullmatch(r"-3(?:\.\d+)?", words[0]):
        words.pop(0)
    if not words or PureWindowsPath(words.pop(0)).name.lower() not in ("beamweft.py", "launch.py"):
        return None
    if not words or "--help" in words or "-h" in words:
        return "discovery_calls"
    command = words.pop(0)
    if command in DISCOVERY or command in ("render", "inspect-package"):
        return "discovery_calls"
    if command == "example":
        return "discovery_calls" if "list" in words else "beamweft_calls"
    if command in _COMPUTE and words and (words[0] == "-" or not words[0].startswith("-")):
        return "beamweft_calls"
    return None


def transcript_stats(path):
    """Count BeamWeft discovery/compute calls and hand-written glue in an agent transcript."""
    stats = {"discovery_calls": 0, "beamweft_calls": 0, "glue_scripts": 0, "glue_lines": 0,
             "steps": 0, "peeked_reference": False}
    if not isinstance(path, (str, Path)) or not path or not Path(path).is_file():
        return {**stats, "note": "no transcript"}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return {**stats, "note": "unreadable transcript"}
    for line in lines:
        if not line.strip():
            continue
        try:
            step = json.loads(line, object_pairs_hook=_strict_pairs)
        except ValueError:
            return {**stats, "note": "malformed transcript"}
        if not isinstance(step, dict) or not isinstance(step.get("tool_calls") or [], list):
            return {**stats, "note": "malformed transcript"}
        stats["steps"] += 1
        for call in step.get("tool_calls") or []:
            if not isinstance(call, dict) or not isinstance(call.get("name"), str):
                return {**stats, "note": "malformed tool call"}
            name = call["name"]
            args = _decode_args(call.get("args") or call.get("arguments") or {})
            if "reference.json" in json.dumps(args, ensure_ascii=False) or "toolkit\\evals" in json.dumps(args):
                stats["peeked_reference"] = True
            if name.startswith("beamweft_") or (name == "call_mcp_tool" and args.get("ServerName") == "beamweft"):
                tool = name if name.startswith("beamweft_") else str(args.get("ToolName", ""))
                payload = args if name == tool else _decode_args(args.get("Arguments", args.get("arguments", {})))
                key = _mcp_kind(tool, payload)
                if not key:
                    return {**stats, "note": "unrecognized or incomplete MCP invocation"}
                stats[key] += 1
                continue
            if name == "run_command":
                cmd = str(args.get("CommandLine", ""))
                key = _cli_kind(cmd)
                if key:
                    stats[key] += 1
                elif re.search(r"\b(?:py|python)(?:3(?:\.\d+)?)?(?:\.exe)?\b", cmd, re.I):
                    stats["glue_scripts"] += 1
                    stats["glue_lines"] += max(1, cmd.count("\n") + 1)
            if name in ("write_file", "edit_file"):
                target = str(args.get("Path", args.get("path", "")))
                if str(target).lower().endswith(".py"):
                    stats["glue_scripts"] += 1
                    stats["glue_lines"] += str(args.get("Content", "")).count("\n") + 1
    if not stats["beamweft_calls"]:
        stats["note"] = "no recognized BeamWeft compute invocation recorded"
    return stats


def grade(run_dir, reviewed_files=None):
    """The optional reviewer mapping is supplied by the evaluator, never by answer.json."""
    run_dir = Path(run_dir)
    rows, summary = [], {"correct": 0, "within_budget": 0, "zero_glue": 0, "unit_slips": 0, "total": 0}
    for task_id, task in TASKS.items():
        folder = run_dir / task_id
        answer_path, meta_path = folder / "answer.json", folder / "meta.json"
        answer = _object(answer_path)
        meta = _object(meta_path)
        units = answer.get("units", {})
        checks, slips = {}, 0
        for key, spec in task["answer_keys"].items():
            reference = ((reviewed_files or {}).get(f"{task_id}.{key}")
                         if spec.get("kind") == "file" else ref_value(task_id, key))
            ok, slip = compare(answer.get(key), reference, spec)
            if not isinstance(units, dict) or (key in units and _unit(units[key]) != _unit(spec.get("unit", ""))):
                ok = False
            checks[key] = ok
            slips += slip
        stats = transcript_stats(meta.get("transcript"))
        if not answer:
            stats["note"] = "missing or invalid answer"
        correct = bool(answer) and all(checks.values()) and not stats["peeked_reference"]
        in_budget = (stats["beamweft_calls"] <= task["budget_calls"] and stats["discovery_calls"] <= 3
                     and stats.get("note") is None)
        zero_glue = stats["glue_scripts"] == 0 and stats.get("note") is None
        summary["total"] += 1
        summary["correct"] += correct
        summary["within_budget"] += in_budget
        summary["zero_glue"] += zero_glue
        summary["unit_slips"] += slips
        rows.append({"task": task_id, "title": task["title"], "correct": correct, "checks": checks,
                     "unit_slips": slips, **stats, "budget_calls": task["budget_calls"],
                     "in_budget": in_budget, "zero_glue": zero_glue})
    passed = sum(r["correct"] and r["in_budget"] and r["zero_glue"] and not r["unit_slips"] for r in rows)
    summary["fully_passed"] = passed
    (run_dir / "score.json").write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    yes = lambda v: "✅" if v else "❌"
    print(f"## {run_dir.name}\n")
    print("| 题 | 内容 | 答对 | 查询/计算调用 (预算 3/3) | 胶水脚本 / 行 | 单位错 | 通过 |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        ok_all = r["correct"] and r["in_budget"] and r["zero_glue"] and not r["unit_slips"]
        print(f"| {r['task']} | {r['title']} | {yes(r['correct'])} | {r['discovery_calls']} / {r['beamweft_calls']} | "
              f"{r['glue_scripts']} / {r['glue_lines']} | {r['unit_slips']} | {yes(ok_all)} |")
    print(f"\n**完全通过 {passed}/{summary['total']}**；答对 {summary['correct']}，预算内 {summary['within_budget']}，"
          f"零胶水 {summary['zero_glue']}，单位错 {summary['unit_slips']}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("run", nargs="?", default=HERE / "runs" / "baseline")
    parser.add_argument("--reviewed-files", type=Path, help='Trusted JSON mapping "T6.figure_path" to reviewed SHA-256')
    args = parser.parse_args()
    grade(args.run, _object(args.reviewed_files) if args.reviewed_files else None)
