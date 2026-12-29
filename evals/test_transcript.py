"""A syntactically recognizable compute call is necessary for trace credit."""
import json

import pytest

import grade

CASES = [('unregistered', False, {'args': {}, 'name': 'beamweft_nonexistent'}),
 ('empty-toolname', False, {'args': {'ServerName': 'beamweft'}, 'name': 'call_mcp_tool'}),
 ('missing-args', False, {'name': 'beamweft_study'}),
 ('missing-inputs', False, {'args': {'method': 'fit_power_curve'}, 'name': 'beamweft_study'}),
 ('discovery-only', False, {'args': {}, 'name': 'beamweft_capabilities'}),
 ('generic-help',
  False,
  {'args': {'CommandLine': 'python runtime/beamweft.py --help'}, 'name': 'run_command'}),
 ('help-on-compute',
  False,
  {'args': {'CommandLine': 'python runtime/beamweft.py study --help'}, 'name': 'run_command'}),
 ('unregistered-cli',
  False,
  {'args': {'CommandLine': 'python runtime/beamweft.py nonexistent'}, 'name': 'run_command'}),
 ('string-not-command',
  False,
  {'args': {'CommandLine': 'echo python runtime/beamweft.py study fit_power_curve in.json'},
   'name': 'run_command'}),
 ('cli',
  True,
  {'args': {'CommandLine': 'python runtime/beamweft.py study fit_power_curve inputs.json'},
   'name': 'run_command'}),
 ('windows-cli',
  True,
  {'args': {'CommandLine': 'py -3 "C:\\BeamWeft Test\\runtime\\beamweft.py" study fit_power_curve '
                           'inputs.json'},
   'name': 'run_command'}),
 ('installed-cli',
  True,
  {'args': {'CommandLine': 'py -3 "C:\\BeamWeft Test\\launch.py" study fit_power_curve inputs.json'},
   'name': 'run_command'}),
 ('mcp',
  True,
  {'args': {'inputs': {'data_file': 'power.csv', 'pump_basis': 'incident'}, 'method': 'fit_power_curve'},
   'name': 'beamweft_study'}),
 ('wrapped',
  True,
  {'args': {'Arguments': '{"method": "fit_power_curve", "inputs": {"pump_basis": "incident", '
                         '"data_file": "power.csv"}}',
            'ServerName': 'beamweft',
            'ToolName': 'beamweft_study'},
   'name': 'call_mcp_tool'})]


@pytest.mark.parametrize("name, expected, call", CASES, ids=[r[0] for r in CASES])
def test_invocation_evidence(name, expected, call, tmp_path):
    trace = tmp_path / "trace.jsonl"
    trace.write_text(json.dumps({"tool_calls": [call]}), encoding="utf-8")
    stats = grade.transcript_stats(trace)
    assert bool(stats["beamweft_calls"] and not stats.get("note")) == expected
