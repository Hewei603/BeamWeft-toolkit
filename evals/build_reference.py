"""Build reference answers for the cheap-model evaluation set.

Every reference is computed with BeamWeft itself AND cross-checked against an
independent implementation where one exists. A failed cross-check aborts the
build, so reference.json can never silently contain a wrong answer.

Usage:  <backend venv python> build_reference.py
"""
import csv
import json
import math
import random
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parent / "runtime"
sys.path.insert(0, str(RUNTIME))
import beamweft as bw  # noqa: E402  (sets up the engine import path)

from app.design.assessment import pump_prediction  # noqa: E402
from app.workbench.chain_builder import chain_examples  # noqa: E402

RUNS = HERE / ".ref_runs"
FIXTURES = HERE / "fixtures"
RUNS.mkdir(exist_ok=True)
FIXTURES.mkdir(exist_ok=True)


def study(method, inputs):
    out = bw.execute_study(method, inputs, output=str(RUNS))
    return json.loads(Path(out["artifacts"]["result"]).read_text(encoding="utf-8"))


def close(a, b, rel, label):
    if not math.isclose(a, b, rel_tol=rel, abs_tol=0.0):
        raise SystemExit(f"CROSS-CHECK FAILED [{label}]: {a!r} vs {b!r} (rel_tol={rel})")


# ---------------------------------------------------------------- shared cavity
# Explicit Nd:YVO4-like constants used by T1, T4, T7 (given verbatim in prompts).
EXPLICIT = dict(
    operation="cw", pump_nm=808, signal_nm=1064, absorption_fraction=0.95, pump_yield=0.95,
    gain_length_mm=10.0, crystal_index=2.165, rod_radius_mm=1.5, crystal_start_mm=5.0,
    conductivity_w_mk=5.23, dn_dt_per_k=3.0e-6, expansion_per_k=4.43e-6, stress_optic_per_k=0.0,
    emission_cm2=2.5e-18, lifetime_us=90.0, ion_density_cm3=1.26e20,
)
T1_CAVITY = dict(EXPLICIT, pump_powers_w=[20.0], pump_radius_mm=0.3, cavity_length_mm=300.0,
                 input_radius_mm=None, output_radius_mm=500.0, output_transmission=0.01,
                 roundtrip_passive_loss=0.01)
PROBE_Z = 150.0
LAMBDA_MM = 1064e-6


def S(d):
    return np.array([[1.0, d], [0.0, 1.0]])


def lens(f):
    return np.array([[1.0, 0.0], [-1.0 / f, 1.0]])


def mirror(R):
    return np.eye(2) if R is None else np.array([[1.0, 0.0], [-2.0 / R, 1.0]])


def hot_cavity_q(cfg, f_th):
    """Independent round-trip eigenmode at the flat HR (z=0), reduced-length convention."""
    half = cfg["gain_length_mm"] / (2 * cfg["crystal_index"])
    d1 = cfg["crystal_start_mm"]
    d2 = cfg["cavity_length_mm"] - cfg["crystal_start_mm"] - cfg["gain_length_mm"]
    fwd = S(d2) @ S(half) @ lens(f_th) @ S(half) @ S(d1)
    back = S(d1) @ S(half) @ lens(f_th) @ S(half) @ S(d2)
    rt = back @ mirror(cfg["output_radius_mm"]) @ fwd @ mirror(cfg["input_radius_mm"])
    (A, B), (C, D) = rt
    m = (A + D) / 2
    if abs(m) >= 1:
        raise SystemExit("Reference hot cavity is unstable; change T1 parameters.")
    inv_q = complex((D - A) / (2 * B), -math.sqrt(1 - m * m) / abs(B))
    return 1 / inv_q, half, d1, rt


def w_of(q):
    return math.sqrt(-LAMBDA_MM / (math.pi * (1 / q).imag))


def propagate(q, M):
    (A, B), (C, D) = M
    return (A * q + B) / (C * q + D)


references = {}

# ---------------------------------------------------------------- T1 intracavity probe
r1 = study("coupled_laser_scan", T1_CAVITY)
row = r1["rows"][0]
assert row["status"] == "ok", row.get("status")
f_th = row["thermal_focal_mm"]
q0, half, d1, _ = hot_cavity_q(T1_CAVITY, f_th)
w_center = w_of(propagate(q0, S(half) @ S(d1)))
close(w_center, row["mode_radius_mm"], 1e-9, "T1 crystal-centre radius vs BeamWeft")
end_crystal = T1_CAVITY["crystal_start_mm"] + T1_CAVITY["gain_length_mm"]
q_probe = propagate(q0, S(PROBE_Z - end_crystal) @ S(half) @ lens(f_th) @ S(half) @ S(d1))
w_probe_mm = w_of(q_probe)
p_out = row["output_w"]
p_one = p_out / T1_CAVITY["output_transmission"]
p_two = 2 * p_one
i_peak_kw_cm2 = 2 * p_two / (math.pi * (w_probe_mm / 10) ** 2) / 1000
d90_um = 2 * w_probe_mm * math.sqrt(math.log(10) / 2) * 1000
references["T1"] = {
    "w_t_um": w_probe_mm * 1000, "w_s_um": w_probe_mm * 1000,
    "p_oneway_w": p_one, "p_twoway_w": p_two,
    "i_peak_kw_cm2": i_peak_kw_cm2, "d90_um": d90_um,
    "_basis": {"output_w": p_out, "thermal_focal_mm": f_th, "probe_z_mm": PROBE_Z,
               "one_way": "P_out / T_oc (power incident on the output coupler)",
               "two_way": "incoherent sum of the two counter-propagating beams",
               "i_peak": "2 * P_twoway / (pi w^2), Gaussian peak of the summed beams",
               "d90": "diameter enclosing 90% of a TEM00 beam: 2 w sqrt(ln10 / 2)"},
}

# ---------------------------------------------------------------- T7 thermal-state misalignment
TILT_RAD = 0.1e-3
d2 = T1_CAVITY["cavity_length_mm"] - end_crystal


def aug(M, b=(0.0, 0.0)):
    out = np.eye(3)
    out[:2, :2] = M
    out[:2, 2] = b
    return out


# Start just after the HR, travelling forward. The OC tilt adds an angle 2*theta on reflection.
seg_to_probe = aug(S(PROBE_Z - end_crystal) @ S(half) @ lens(f_th) @ S(half) @ S(d1))
seg_probe_to_oc = aug(S(T1_CAVITY["cavity_length_mm"] - PROBE_Z))
oc = aug(mirror(T1_CAVITY["output_radius_mm"]), (0.0, 2 * TILT_RAD))
back = aug(S(d1) @ S(half) @ lens(f_th) @ S(half) @ S(d2))
rt = back @ oc @ seg_probe_to_oc @ seg_to_probe
x0 = np.linalg.solve(np.eye(2) - rt[:2, :2], rt[:2, 2])
x_probe = seg_to_probe @ np.r_[x0, 1.0]
references["T7"] = {
    "offset_probe_um": abs(float(x_probe[0])) * 1000,
    "offset_hr_um": abs(float(x0[0])) * 1000,
    "_basis": {"tilt_mrad": 0.1, "thermal_focal_mm": f_th,
               "method": "closed ray orbit of the augmented 3x3 round-trip matrix, hot thermal lens included"},
}

# ---------------------------------------------------------------- T2 material preset (reference card)
YVO4_CARD = dict(
    crystal_index=2.165, conductivity_w_mk=5.23, dn_dt_per_k=3.0e-6, expansion_per_k=4.43e-6,
    emission_cm2=2.5e-18, lifetime_us=90.0, ion_density_cm3=1.26e20,
)
T2_CASE = dict(operation="cw", pump_nm=808, signal_nm=1064, absorption_fraction=0.95, pump_yield=0.95,
               gain_length_mm=10.0, rod_radius_mm=1.5, crystal_start_mm=4.0, pump_radius_mm=0.4,
               cavity_length_mm=80.0, input_radius_mm=None, output_radius_mm=250.0,
               output_transmission=0.10, roundtrip_passive_loss=0.02, stress_optic_per_k=0.0)
r2 = study("coupled_laser_scan", dict(T2_CASE, **YVO4_CARD, pump_powers_w=[30.0]))
row2 = r2["rows"][0]
assert row2["status"] == "ok", row2.get("status")
# Show how far the silent Nd:YAG defaults would land, for the report.
r2_default = study("coupled_laser_scan", dict(T2_CASE, pump_powers_w=[30.0]))
references["T2"] = {
    "output_w": row2["output_w"], "thermal_focal_mm": row2["thermal_focal_mm"],
    "_basis": {"card": YVO4_CARD, "card_sources": [
        "k ||c 5.23 W/mK, alpha_a 4.43e-6/K, dn_e/dT 3.0e-6/K, n_e 2.165, sigma_pi 2.5e-18 cm2, tau 90 us (1 at%): "
        "vendor datasheets (Shalom EO, United Crystals, Newlight Photonics)",
        "NOTE: BeamWeft laser_media.json currently lists sigma = 1.14e-18 cm2 (Optogama catalog effective)."],
        "silent_nd_yag_defaults_output_w": r2_default["rows"][0]["output_w"],
        "silent_nd_yag_defaults_thermal_focal_mm": r2_default["rows"][0]["thermal_focal_mm"]},
}

# ---------------------------------------------------------------- T3 fiber pump imaging
T3_VALUES = dict(pump_wavelength_nm=808, pump_exit_waist_radius_um=200.0, pump_farfield_half_angle_mrad=220.0,
                 source_z_mm=0.0, collimator_z_mm=30.0, focus_lens_z_mm=100.0,
                 crystal_front_mm=148.0, crystal_length_mm=10.0, pump_index=2.18)
pred, err = pump_prediction(T3_VALUES, 30.0, 50.0)
assert err is None, err
# Independent check: complex-q with M^2-scaled wavelength, flat interface keeps q/n, minimum inside crystal.
w0, th = 0.2, 0.22
m2 = math.pi * w0 * th / 808e-6
lam_eff = m2 * 808e-6
q = complex(0, w0 / th)
q = propagate(q, S(30)); q = propagate(q, lens(30.0)); q = propagate(q, S(70)); q = propagate(q, lens(50.0))
q = propagate(q, S(48))
q_in = q * 2.18  # entering n: physical q scales by n
zs = np.linspace(0, 10, 20001)
ws = [math.sqrt(-lam_eff / (math.pi * (1 / (q_in + z)).imag) / 2.18) for z in zs]
i_min = int(np.argmin(ws))
close(ws[i_min], pred["minimum_inside_crystal"]["w_mm"], 2e-3, "T3 min radius vs independent")
w_front = ws[0]
references["T3"] = {
    "w_min_um": pred["minimum_inside_crystal"]["w_mm"] * 1000,
    "z_min_mm": pred["minimum_inside_crystal"]["z_mm"],
    "w_front_um": w_front * 1000,
    "m2": pred["m2"],
    "_basis": {"launch": "filled-core model: w = core radius 200 um, half-angle = NA 0.22",
               "values": T3_VALUES, "f1_mm": 30.0, "f2_mm": 50.0},
}

# ---------------------------------------------------------------- T4 parameter matrix
TOC = [0.05, 0.08, 0.10, 0.15, 0.20]
LOSS = [0.01, 0.02, 0.03, 0.04, 0.05]
matrix = []
for t in TOC:
    line = []
    for loss in LOSS:
        rr = study("coupled_laser_scan", dict(T2_CASE, **YVO4_CARD, pump_powers_w=[30.0],
                                              output_transmission=t, roundtrip_passive_loss=loss))
        line.append(rr["rows"][0]["output_w"])
    matrix.append(line)
references["T4"] = {"output_w_matrix": matrix,
                    "_basis": {"rows_output_transmission": TOC, "cols_roundtrip_loss": LOSS, "pump_w": 30.0}}

# ---------------------------------------------------------------- T5 CSV power curve (synthetic)
rng = random.Random(20261218)
TRUE_TH, TRUE_SLOPE = 1.8, 0.52
rows5 = []
for i in range(51):
    p = 2.5 + 0.2 * i
    out_mw = 1000 * TRUE_SLOPE * (p - TRUE_TH) + rng.gauss(0, 15)
    rows5.append((i, round(p, 3), round(out_mw, 2)))
with (FIXTURES / "power.csv").open("w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["index", "pump_W", "output_mW"])
    w.writerows(rows5)
fit = study("fit_power_curve", {"pump_w": [r[1] for r in rows5], "output_w": [r[2] / 1000 for r in rows5],
                                "pump_basis": "incident", "data_source": "synthetic evaluation fixture"})
# Independent ordinary least squares.
x = np.array([r[1] for r in rows5]); y = np.array([r[2] / 1000 for r in rows5])
slope, icpt = np.polyfit(x, y, 1)
# fit_power_curve reports values rounded to 4 significant figures.
close(fit["slope_efficiency_pct"] / 100, slope, 5e-4, "T5 slope vs OLS")
close(fit["threshold_pump"], -icpt / slope, 5e-4, "T5 threshold vs OLS")
references["T5"] = {"threshold_w": fit["threshold_pump"], "slope_pct": fit["slope_efficiency_pct"],
                    "_basis": {"truth": {"threshold_w": TRUE_TH, "slope": TRUE_SLOPE},
                               "trap": "column 0 is a row index; output column is in mW"}}

# ---------------------------------------------------------------- T6 model vs measured overlay
PUMPS6 = [10.0, 12.5, 15.0, 17.5, 20.0, 22.5, 25.0, 27.5, 30.0]
r6 = study("coupled_laser_scan", dict(T2_CASE, **YVO4_CARD, pump_powers_w=PUMPS6))
model6 = [row["output_w"] for row in r6["rows"]]
rng6 = random.Random(6)
meas6 = [round(0.92 * m + rng6.gauss(0, 0.05), 4) for m in model6]
with (FIXTURES / "measured.csv").open("w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["index", "pump_W", "output_W"])
    w.writerows([(i, p, v) for i, (p, v) in enumerate(zip(PUMPS6, meas6))])
rmse = math.sqrt(sum((a - b) ** 2 for a, b in zip(model6, meas6)) / len(model6))
ratio = sum(b / a for a, b in zip(model6, meas6)) / len(model6)
references["T6"] = {"rmse_w": rmse, "mean_ratio": ratio,
                    "_basis": {"model_w": model6, "measured_w": meas6, "pump_w": PUMPS6,
                               "figure": "answer must include a path to an existing PNG/SVG overlay"}}

# ---------------------------------------------------------------- T8 UV cascade chain
graph = chain_examples()["uv_cascade"]
chain = bw.execute_chain(graph, output=str(RUNS))
run = json.loads(Path(chain["artifacts"]["run"]).read_text(encoding="utf-8"))
nodes = {n["uid"]: n for n in run["nodes"]}
osc = nodes["stage01-oscillator"]["outputs"]["output_power_w"]["value"]
rx = nodes["stage04-receiver"]["outputs"]["peak_power_w"]["value"]
uv_nm = nodes["stage04"]["outputs"]["v1/primary/wavelength"]["value"]
close(uv_nm, 266.0, 1e-9, "T8 receiver wavelength")
references["T8"] = {"chain_status": chain["status"], "oscillator_power_w": osc, "uv_peak_power_w": rx,
                    "_basis": {"template": "uv_cascade", "nodes": [
                        {"uid": n["uid"], "status": n["status"],
                         "outputs": {k: {kk: v.get(kk) for kk in ("value", "unit", "wavelength_nm")}
                                     for k, v in (n.get("outputs") or {}).items() if isinstance(v, dict)
                                     and isinstance(v.get("value"), (int, float))}}
                        for n in run["nodes"]]}}

(HERE / "reference.json").write_text(json.dumps(references, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "_basis"} for k, v in references.items()},
                 ensure_ascii=False, indent=1))
print("silent Nd:YAG default would give:",
      references["T2"]["_basis"]["silent_nd_yag_defaults_output_w"], "W vs",
      references["T2"]["output_w"], "W")
