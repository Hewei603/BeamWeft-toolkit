"""Score cheap-model runs against reference.json.

A run directory looks like:
    runs/<label>/<task_id>/answer.json     # written by the agent under test
    runs/<label>/<task_id>/meta.json       # {"transcript": "<path to transcript.jsonl>", "model": "..."}

Usage:  python grade.py runs/<label>
Prints a Markdown scoreboard and writes runs/<label>/score.json.
"""
import json
import math
import re
import sys
from pathlib import Path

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


def compare(answer, reference, spec):
    """Return (ok, unit_slip). unit_slip flags answers off by a power of ten."""
    kind = spec.get("kind", "number")
    if kind == "file":
        return bool(answer) and Path(str(answer)).is_file(), False
    if kind == "text":
        return str(answer).strip().lower() == str(reference).strip().lower(), False
    if kind == "matrix":
        try:
            flat_a = [float(v) for line in answer for v in line]
            flat_r = [float(v) for line in reference for v in line]
        except (TypeError, ValueError):
            return False, False
        if len(flat_a) != len(flat_r):
            return False, False
        oks = [compare(a, r, {**spec, "kind": "number"}) for a, r in zip(flat_a, flat_r)]
        return all(o for o, _ in oks), any(s for _, s in oks)
    try:
        a = float(answer)
    except (TypeError, ValueError):
        return False, False
    r = float(reference)
    if "abs_tol" in spec:
        ok = abs(a - r) <= spec["abs_tol"]
    else:
        ok = math.isclose(abs(a), abs(r), rel_tol=spec.get("rel_tol", 0.02))
    slip = False
    if not ok and a and r:
        decades = math.log10(abs(a / r))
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
    out = {}
    for key, value in (args or {}).items():
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                pass
        out[key] = value
    return out


def transcript_stats(path):
    """Count BeamWeft discovery/compute calls and hand-written glue in an agent transcript."""
    stats = {"discovery_calls": 0, "beamweft_calls": 0, "glue_scripts": 0, "glue_lines": 0,
             "steps": 0, "peeked_reference": False}
    if not path or not Path(path).is_file():
        return {**stats, "note": "no transcript"}
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            step = json.loads(line)
        except json.JSONDecodeError:
            continue
        stats["steps"] += 1
        for call in step.get("tool_calls") or []:
            name = call.get("name", "")
            args = _decode_args(call.get("args") or call.get("arguments") or {})
            if "reference.json" in json.dumps(args, ensure_ascii=False) or "toolkit\\evals" in json.dumps(args):
                stats["peeked_reference"] = True
            if name.startswith("beamweft_") or (name == "call_mcp_tool" and args.get("ServerName") == "beamweft"):
                tool = name if name.startswith("beamweft_") else str(args.get("ToolName", ""))
                key = "discovery_calls" if any(d in tool for d in DISCOVERY) else "beamweft_calls"
                stats[key] += 1
                continue
            if name == "run_command":
                cmd = str(args.get("CommandLine", ""))
                if "beamweft.py" in cmd:
                    for tail in re.findall(r"beamweft\.py\"?\s+(\S+)", cmd) or ["?"]:
                        key = "discovery_calls" if tail.strip('"') in DISCOVERY else "beamweft_calls"
                        stats[key] += 1
                elif re.search(r"python(\.exe)?\b", cmd, re.I):
                    stats["glue_scripts"] += 1
                    stats["glue_lines"] += max(1, cmd.count("\n") + 1)
            if name in ("write_file", "edit_file"):
                target = str(args.get("Path", args.get("path", "")))
                if str(target).lower().endswith(".py"):
                    stats["glue_scripts"] += 1
                    stats["glue_lines"] += str(args.get("Content", "")).count("\n") + 1
    return stats


def grade(run_dir):
    run_dir = Path(run_dir)
    rows, summary = [], {"correct": 0, "within_budget": 0, "zero_glue": 0, "unit_slips": 0, "total": 0}
    for task_id, task in TASKS.items():
        folder = run_dir / task_id
        answer_path, meta_path = folder / "answer.json", folder / "meta.json"
        answer = json.loads(answer_path.read_text(encoding="utf-8")) if answer_path.is_file() else {}
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        checks, slips = {}, 0
        for key, spec in task["answer_keys"].items():
            ok, slip = compare(answer.get(key), ref_value(task_id, key) if spec.get("kind") != "file" else None, spec)
            checks[key] = ok
            slips += slip
        stats = transcript_stats(meta.get("transcript"))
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
    grade(sys.argv[1] if len(sys.argv) > 1 else HERE / "runs" / "baseline")
