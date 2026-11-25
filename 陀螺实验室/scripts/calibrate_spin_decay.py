#!/usr/bin/env python3
"""Fit a selected upright, positive-spin free-decay segment. No simulator writes.

Dependencies: scripts/requirements-calibration.txt. All angular velocities are
converted from RPM to rad/s before fitting dω/dt = -c - aω - bω², c,a,b >= 0.
The first angular velocity is fitted as a nuisance parameter, not fixed to a
possibly noisy first observation. See docs/空转实测与参数校准.md for assumptions.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

try:
    import numpy as np
    import scipy
    from scipy.integrate import solve_ivp
    from scipy.optimize import least_squares
except ImportError as exc:
    raise SystemExit(
        "Missing calibration dependencies. Install in a virtual environment:\n"
        "python -m pip install -r scripts/requirements-calibration.txt"
    ) from exc

RPM_PER_RAD_S = 60 / (2 * math.pi)
MODELS = {"constant": ("c",), "linear": ("a",), "quadratic": ("b",), "combined": ("c", "a", "b")}
PARAMETER_UNITS = {"c": "rad/s^2", "a": "s^-1", "b": "rad^-1"}
GENERATED_FILES = ("report.json", "summary.md", "observations-and-residuals.csv", "fit-curves.csv", "fit.png", "native-air-drag-suggestion.json")


@dataclass
class Observations:
    time_s: np.ndarray
    rpm: np.ndarray
    tilt_deg: np.ndarray | None
    source_rows: np.ndarray


def _number(value: str | None, name: str, row: int) -> float:
    try:
        result = float(value) if value is not None and value.strip() else float("nan")
    except (ValueError, TypeError):
        result = float("nan")
    if not math.isfinite(result):
        raise ValueError(f"CSV row {row}: {name} must be a finite number; missing values are not filled.")
    return result


def read_observations(path: Path) -> Observations:
    times, rpms, tilts, rows = [], [], [], []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not {"time_s", "rpm"}.issubset(reader.fieldnames):
            raise ValueError("CSV requires exact column names time_s,rpm; optional tilt_deg.")
        has_tilt = "tilt_deg" in reader.fieldnames
        for row_number, row in enumerate(reader, 2):
            if not any(value and value.strip() for value in row.values() if isinstance(value, str)):
                continue
            time = _number(row.get("time_s"), "time_s", row_number)
            if time < 0:
                raise ValueError(f"CSV row {row_number}: time_s cannot be negative.")
            times.append(time)
            rpms.append(_number(row.get("rpm"), "rpm", row_number))
            if has_tilt:
                tilt = _number(row.get("tilt_deg"), "tilt_deg", row_number)
                if not 0 <= tilt <= 180:
                    raise ValueError(f"CSV row {row_number}: tilt_deg must be between 0 and 180.")
                tilts.append(tilt)
            rows.append(row_number)
    if len(times) < 8:
        raise ValueError("At least 8 observations are required; 30 or more across a broad RPM range are preferable.")
    if np.any(np.diff(times) <= 0):
        raise ValueError("time_s must be strictly increasing; duplicate or reordered timestamps are not sorted silently.")
    return Observations(np.asarray(times), np.asarray(rpms), np.asarray(tilts) if has_tilt else None, np.asarray(rows))


def select_segment(data: Observations, *, start_s: float | None = None, end_s: float | None = None,
                   max_tilt_deg: float = 10, min_rpm: float = 30,
                   max_rise_rpm: float | None = None) -> tuple[Observations, dict]:
    if start_s is not None and end_s is not None and start_s >= end_s:
        raise ValueError("--start-s must be less than --end-s.")
    if not 0 <= max_tilt_deg <= 85 or min_rpm < 0 or (max_rise_rpm is not None and max_rise_rpm < 0):
        raise ValueError("Invalid tilt, low-speed, or rise threshold.")
    selected = np.flatnonzero((data.time_s >= (start_s if start_s is not None else -np.inf)) &
                              (data.time_s <= (end_s if end_s is not None else np.inf)))
    if len(selected) < 8:
        raise ValueError("The selected time window contains fewer than 8 observations.")
    # A signed reversal cannot be modelled by this positive-rotation equation.
    # Require explicit selection before it, rather than turning RPM into |RPM|.
    if np.any(data.rpm[selected] < 0):
        raise ValueError("Signed RPM reversal/negative rotation in selected window. Set --end-s before it; do not use absolute RPM.")
    cut_reasons = []
    for offset, index in enumerate(selected):
        reasons = []
        if data.rpm[index] <= min_rpm:
            reasons.append(f"rpm <= {min_rpm:g}")
        if data.tilt_deg is not None and data.tilt_deg[index] > max_tilt_deg:
            reasons.append(f"tilt_deg > {max_tilt_deg:g}")
        if reasons:
            cut_reasons.append({"sourceRow": int(data.source_rows[index]), "time_s": float(data.time_s[index]), "reasons": reasons})
            selected = selected[:offset]
            break  # Never join a post-impact or upright-after-topple segment.
    if len(selected) < 8:
        raise ValueError("Fewer than 8 stable positive-spin observations remain before tilt/low-speed truncation. Select a valid window.")
    rpm = data.rpm[selected]
    rises = np.diff(rpm)
    threshold = max_rise_rpm if max_rise_rpm is not None else max(100.0, .03 * float(rpm[0]))
    if np.any(rises > threshold):
        offset = int(np.argmax(rises))
        raise ValueError(f"RPM rises by {rises[offset]:.3f} between source rows {data.source_rows[selected[offset]]} and "
                         f"{data.source_rows[selected[offset + 1]]}, above {threshold:.3f} RPM. "
                         "Inspect for collision, aliasing or tracking error and select an uninterrupted decay segment.")
    segment = Observations(data.time_s[selected], rpm, data.tilt_deg[selected] if data.tilt_deg is not None else None, data.source_rows[selected])
    notes = ["No collision detector is inferred from RPM. The operator must exclude launch impulses, wall/body contact, and toppling."]
    if data.tilt_deg is None:
        notes.append("No tilt column: upright posture cannot be verified from this CSV.")
    if np.any(rises > 0):
        notes.append("Small nonmonotonic RPM changes were retained as measurement noise, without smoothing or forced monotonicity.")
    if len(selected) < 30:
        notes.append("Fewer than 30 retained observations: inspect fit stability and collect a longer recording before interpreting separated losses.")
    decline = float((rpm[0] - rpm[-1]) / rpm[0])
    if decline < .15:
        notes.append("Observed RPM decline is under 15%; separated constant/linear/quadratic coefficients may be weakly identifiable.")
    return segment, {
        "inputRows": int(len(data.time_s)), "retainedRows": int(len(selected)),
        "outsideTimeWindowRows": int(len(data.time_s) - np.count_nonzero((data.time_s >= (start_s if start_s is not None else -np.inf)) & (data.time_s <= (end_s if end_s is not None else np.inf)))),
        "truncatedTailRows": int(np.count_nonzero((data.time_s >= segment.time_s[0]) & (data.time_s <= (end_s if end_s is not None else np.inf))) - len(selected)),
        "timeWindow_s": [float(segment.time_s[0]), float(segment.time_s[-1])], "tailCut": cut_reasons,
        "maxTilt_deg": float(np.max(segment.tilt_deg)) if segment.tilt_deg is not None else None,
        "positiveIncrements": int(np.count_nonzero(rises > 0)), "maxIncrement_rpm": float(max(0, np.max(rises))),
        "jumpThreshold_rpm": threshold, "observedDeclineFraction": decline, "notes": notes,
    }


def predict_dimensionless(times: np.ndarray, omega0: float, coefficients: dict[str, float]) -> np.ndarray:
    """Integrate normalized positive spin, terminating at zero without reversal."""
    times = np.asarray(times, dtype=float)
    if times[0] != 0 or np.any(np.diff(times) <= 0):
        raise ValueError("Integration times must begin at 0 and strictly increase.")
    c, a, b = (coefficients.get(key, 0.0) for key in ("c", "a", "b"))

    def rhs(_time, state):
        omega = max(0.0, state[0])
        return [-c - a * omega - b * omega * omega]

    def stopped(_time, state):
        return state[0]

    stopped.terminal = True
    stopped.direction = -1
    solution = solve_ivp(rhs, (0, float(times[-1])), [omega0], method="DOP853", dense_output=True,
                         events=stopped, rtol=2e-9, atol=2e-11)
    if not solution.success:
        raise RuntimeError(f"Decay integration failed: {solution.message}")
    stop_time = solution.t_events[0][0] if len(solution.t_events[0]) else np.inf
    result = np.zeros_like(times)
    before = times < stop_time
    result[before] = np.maximum(0, solution.sol(times[before])[0])
    return result


def _condition(jacobian: np.ndarray) -> dict:
    singular = np.linalg.svd(jacobian, compute_uv=False)
    threshold = singular[0] * max(jacobian.shape) * np.finfo(float).eps if len(singular) else 0
    rank = int(np.count_nonzero(singular > threshold))
    finite = len(singular) > 0 and singular[-1] > threshold
    return {"conditionNumber": float(singular[0] / singular[-1]) if finite else None,
            "infiniteOrRankDeficient": not bool(finite), "rank": rank,
            "columns": int(jacobian.shape[1]), "singularValues": singular.tolist()}


def fit_model(data: Observations, model: str, izz_kg_m2: float, mass_kg: float, gravity: float = 9.81) -> dict:
    if model not in MODELS:
        raise ValueError(f"Unknown model {model}.")
    if not all(math.isfinite(value) and value > 0 for value in (izz_kg_m2, mass_kg, gravity)):
        raise ValueError("Izz, mass and gravity must be finite and positive.")
    terms = MODELS[model]
    time = data.time_s - data.time_s[0]
    span = float(time[-1])
    omega_reference = float(np.max(data.rpm) / RPM_PER_RAD_S)
    normalized_time = time / span
    normalized_observed = data.rpm / (omega_reference * RPM_PER_RAD_S)
    initial = float(normalized_observed[0])
    mean = max(.05, float(np.mean(normalized_observed)))
    decline = max(1e-4, float(normalized_observed[0] - normalized_observed[-1]))
    bases = {"c": decline, "a": decline / mean, "b": decline / mean**2}

    def prediction(parameters):
        return predict_dimensionless(normalized_time, parameters[0], dict(zip(terms, parameters[1:])))

    def residual(parameters):
        return prediction(parameters) - normalized_observed

    allocations = [np.ones(len(terms)) / len(terms)]
    if model == "combined":
        allocations.extend(np.eye(3) * .98 + .02 / 3)
    fits = []
    for allocation in allocations:
        guess = np.asarray([initial] + [bases[key] * float(allocation[index]) for index, key in enumerate(terms)])
        fitted = least_squares(residual, guess, bounds=(0, np.inf), jac="3-point", method="trf",
                               ftol=1e-11, xtol=1e-11, gtol=1e-11, max_nfev=600, x_scale="jac")
        fits.append(fitted)
    optimum = min(fits, key=lambda item: item.cost)
    if not optimum.success:
        raise RuntimeError(f"{model} fit did not converge: {optimum.message}")
    conversion = {"c": omega_reference / span, "a": 1 / span, "b": 1 / (omega_reference * span)}
    physical = {key: 0.0 for key in ("c", "a", "b")}
    for key, value in zip(terms, optimum.x[1:]):
        physical[key] = float(value * conversion[key])
    fitted_rpm = prediction(optimum.x) * omega_reference * RPM_PER_RAD_S
    residual_rpm = data.rpm - fitted_rpm  # Report observed minus fitted.
    sse = float(np.dot(residual_rpm, residual_rpm))
    n, k = len(data.rpm), len(optimum.x)  # Includes fitted initial angular velocity.
    information_parameters = k + 1  # The Gaussian residual variance is also estimated.
    aic = float(n * math.log(max(sse / n, 1e-24)) + 2 * information_parameters)
    aicc = aic + 2 * information_parameters * (information_parameters + 1) / (n - information_parameters - 1) if n > information_parameters + 1 else None
    # Actual physical-coordinate Jacobian, in RPM / parameter unit; its raw
    # condition is unit dependent. Also report unit-column-norm conditioning.
    physical_scales = [1 / omega_reference] + [1 / conversion[key] for key in terms]
    jacobian = optimum.jac * (omega_reference * RPM_PER_RAD_S) * np.asarray(physical_scales)
    column_norms = np.linalg.norm(jacobian, axis=0)
    normalized_jacobian = jacobian / np.where(column_norms > 0, column_norms, 1)
    raw_condition, scaled_condition = _condition(jacobian), _condition(normalized_jacobian)
    bounds = [key for key, value in zip(terms, optimum.x[1:]) if value < 1e-7]
    poor = scaled_condition["infiniteOrRankDeficient"] or (scaled_condition["conditionNumber"] or np.inf) > 1e4
    narrow = (float(np.max(data.rpm) - np.min(data.rpm)) / float(np.max(data.rpm))) < .15
    notes = ["Jacobian diagnostics describe local curve-parameter identifiability, not identification of physical loss mechanisms.",
             "Raw conditioning depends on parameter units; normalized conditioning divides each Jacobian column by its L2 norm."]
    if poor or narrow:
        notes.append("Weak local identifiability: a narrow speed range or correlated sensitivities lets different parameter combinations explain similar curves.")
    if bounds:
        notes.append("One or more fitted losses are at/near a nonnegative boundary; symmetric normal confidence intervals would be inappropriate.")
    centered = residual_rpm - np.mean(residual_rpm)
    autocorrelation = float(np.dot(centered[:-1], centered[1:]) / np.dot(centered, centered)) if np.dot(centered, centered) > 1e-18 else None
    length = physical["c"] * izz_kg_m2 / (mass_kg * gravity)
    return {
        "model": model, "activeTerms": list(terms), "parameters": physical, "parameterUnits": PARAMETER_UNITS,
        "initialOmega_rad_s": float(optimum.x[0] * omega_reference),
        "initialRPM": float(optimum.x[0] * omega_reference * RPM_PER_RAD_S),
        "parameterCountIncludingInitialSpeed": k, "n": n, "rmse_rpm": math.sqrt(sse / n),
        "aiccParameterCountIncludingResidualVariance": information_parameters,
        "meanResidual_rpm": float(np.mean(residual_rpm)), "maxAbsoluteResidual_rpm": float(np.max(np.abs(residual_rpm))),
        "residualLag1Autocorrelation": autocorrelation, "sse_rpm2": sse, "aic": aic, "aicc": aicc,
        "equivalentConstantTorque_Nm": physical["c"] * izz_kg_m2,
        "equivalentConstantTorqueLength_m": length,
        "identifiability": {"jacobianColumns": ["omega0_rad_s"] + [f"{key}_{PARAMETER_UNITS[key]}" for key in terms],
                            "rawPhysicalJacobian": raw_condition, "columnNormalizedJacobian": scaled_condition,
                            "nearZeroLossTerms": bounds, "weakLocalIdentifiability": bool(poor or narrow), "notes": notes},
        "optimizer": {"success": bool(optimum.success), "message": optimum.message, "nfev": int(optimum.nfev),
                      "starts": len(fits), "optimality": float(optimum.optimality)},
        "fittedRPM": fitted_rpm.tolist(), "residualRPM": residual_rpm.tolist(),
    }


def native_suggestion(result: dict, transverse_linear: float | None, transverse_quadratic: float | None) -> dict:
    a, b = result["parameters"]["a"], result["parameters"]["b"]
    axial = {"axialLinear": a, "axialQuadratic": b}
    in_range = 0 <= a <= 100 and 0 <= b <= .1
    full = None
    if transverse_linear is not None and transverse_quadratic is not None and in_range:
        full = {**axial, "transverseLinear": transverse_linear, "transverseQuadratic": transverse_quadratic}
    return {"status": "proposal-only; no user configuration has been changed", "model": result["model"],
            "weakLocalIdentifiability": result["identifiability"]["weakLocalIdentifiability"],
            "axialParameterProposal": axial, "withinNativeAirDragBounds": in_range,
            "completeAirDragObject": full,
            "transverseParameters": "Explicit operator-supplied assumptions; not fitted" if full else "Not identified. Preserve/review both existing transverse values before creating a complete airDrag object.",
            "equivalentConstantTorqueLength_m": result["equivalentConstantTorqueLength_m"],
            "applyNotes": [
                "Use a complete arena.airDrag four-field object: explicit airDrag replaces spinDrag; never add both.",
                "The axial a and b fit the total observed axial decay of this segment. Calling them calibrated aerodynamic coefficients requires isolating other losses.",
                "Do not automatically copy c*Izz/(m*g) into torsionalFriction. It is an equivalent length assuming normal force ~= m*g and all constant loss represented by torsional torque.",
                "This scalar upright curve does not identify transverse damping, rolling losses, tilt dynamics, or collision/restitution parameters.",
            ]}


def write_outputs(output: Path, data: Observations, report: dict, *, make_plot: bool = True) -> None:
    if make_plot:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
        except ImportError as exc:
            raise RuntimeError("PNG generation requires matplotlib. Install scripts/requirements-calibration.txt or pass --no-plot.") from exc
        report["runtime"]["matplotlib"] = matplotlib.__version__
    report["plotGenerated"] = make_plot
    output.mkdir(parents=True, exist_ok=True)
    results = report["models"]
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    with (output / "observations-and-residuals.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_row", "time_s", "rpm", "tilt_deg"] + [field for model in results for field in (f"{model['model']}_fitted_rpm", f"{model['model']}_residual_observed_minus_fitted_rpm")])
        for index, (time, rpm) in enumerate(zip(data.time_s, data.rpm)):
            writer.writerow([data.source_rows[index], time, rpm, data.tilt_deg[index] if data.tilt_deg is not None else ""] +
                            [value for model in results for value in (model["fittedRPM"][index], model["residualRPM"][index])])
    dense_time = np.linspace(0, float(data.time_s[-1] - data.time_s[0]), 500)
    dense_curves = {result["model"]: predict_dimensionless(dense_time, result["initialOmega_rad_s"], result["parameters"]) * RPM_PER_RAD_S for result in results}
    with (output / "fit-curves.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["time_s"] + [f"{name}_rpm" for name in dense_curves])
        writer.writerows(zip(dense_time + data.time_s[0], *dense_curves.values()))
    selected = next(item for item in results if item["model"] == report["comparison"]["candidateModel"])
    suggestion = native_suggestion(selected, report["operatorTransverseAssumptions"]["linear"], report["operatorTransverseAssumptions"]["quadratic"])
    (output / "native-air-drag-suggestion.json").write_text(json.dumps(suggestion, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    lines = ["# Spin-decay calibration", "", f"Data kind: **{report['dataKind']}**. Source SHA-256: `{report['source']['sha256']}`.",
             "", "Fit: dω/dt = −c − aω − bω², nonnegative losses; fitted initial speed.", "",
             "| Model | c (rad/s²) | a (s⁻¹) | b (rad⁻¹) | RMSE (rpm) | AICc | Normalized Jacobian condition |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for item in results:
        c, a, b = (item["parameters"][key] for key in ("c", "a", "b"))
        condition = item["identifiability"]["columnNormalizedJacobian"]["conditionNumber"]
        lines.append(f"| {item['model']} | {c:.6g} | {a:.6g} | {b:.6g} | {item['rmse_rpm']:.5g} | {item['aicc']:.5g} | {condition:.5g} |" if condition is not None else
                     f"| {item['model']} | {c:.6g} | {a:.6g} | {b:.6g} | {item['rmse_rpm']:.5g} | {item['aicc']:.5g} | rank deficient |")
    lines.extend(["", f"Exploratory AICc candidate: **{selected['model']}** (fewest parameters within ΔAICc ≤ 2).",
                  "AICc assumes independent, constant-variance RPM errors; correlated video estimates and model mismatch limit this comparison.", "",
                  "`c·Izz/(m·g)` is an **equivalent constant-torque length**, not proof of true torsional friction.",
                  "A single upright decay curve cannot separate torsional, aerodynamic, rolling, and posture-dependent losses.",
                  "Transverse coefficients are not identified; inspect residuals and repeat launches before using proposals.",
                  "No user or simulator configuration was changed.", "", "## Segment quality", ""])
    lines.extend(f"- {note}" for note in report["quality"]["notes"])
    lines.extend(["", "## Recording and source note", "", report["segmentNote"] or "No operator segment note supplied.", ""])
    (output / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    if make_plot:
        figure, axes = plt.subplots(3, 1, figsize=(10, 9), sharex=True, gridspec_kw={"height_ratios": [2, 1, 1]}, constrained_layout=True)
        axes[0].scatter(data.time_s, data.rpm, s=12, color="#243648", alpha=.65, label="observed RPM")
        for result in results:
            line, = axes[0].plot(dense_time + data.time_s[0], dense_curves[result["model"]], label=f"{result['model']} (RMSE {result['rmse_rpm']:.2f} rpm)")
            axes[1].plot(data.time_s, result["residualRPM"], ".-", markersize=3, linewidth=.7, color=line.get_color(), alpha=.8, label=result["model"])
        axes[0].set(ylabel="RPM", title=f"{report['dataKind'].upper()} | positive-spin free-decay fit")
        axes[1].axhline(0, color="gray", linewidth=.8)
        axes[1].set(ylabel="All residuals (RPM)")
        axes[2].plot(data.time_s, selected["residualRPM"], ".-", markersize=3, linewidth=.7, color="#7947a0", label=f"{selected['model']} candidate residual")
        axes[2].axhline(0, color="gray", linewidth=.8)
        axes[2].set(xlabel="Time (s), original recording clock", ylabel="Candidate residual (RPM)")
        for axis in axes:
            axis.grid(alpha=.2)
            axis.legend(fontsize=8)
        figure.savefig(output / "fit.png", dpi=180)
        plt.close(figure)
    elif (output / "fit.png").exists():
        (output / "fit.png").unlink()  # Do not leave a previous run's stale chart.


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--data-kind", choices=["user-labelled-measured", "synthetic"], required=True)
    parser.add_argument("--izz-kg-m2", type=float, required=True, help="Whole assembly axial inertia about its COM, in kg*m^2.")
    parser.add_argument("--mass-g", type=float, required=True, help="Whole assembly measured/assumed mass in grams; provenance recorded in your note.")
    parser.add_argument("--gravity", type=float, default=9.81)
    parser.add_argument("--start-s", type=float)
    parser.add_argument("--end-s", type=float)
    parser.add_argument("--max-tilt-deg", type=float, default=10)
    parser.add_argument("--min-rpm", type=float, default=30)
    parser.add_argument("--max-rise-rpm", type=float, help="Reject larger step increases; default max(100 RPM, 3%% of first RPM).")
    parser.add_argument("--segment-note", default="")
    parser.add_argument("--transverse-linear", type=float, help="Optional explicit operator assumption, NOT fitted from these data.")
    parser.add_argument("--transverse-quadratic", type=float, help="Must accompany --transverse-linear; not fitted.")
    parser.add_argument("--no-plot", action="store_true", help="Skip PNG generation, e.g. for automated tests.")
    args = parser.parse_args(argv)
    try:
        if any((args.output_dir / filename).resolve() == args.csv.resolve() for filename in GENERATED_FILES):
            raise ValueError("The source CSV would be overwritten by a generated output. Choose a separate --output-dir.")
        if not all(math.isfinite(value) and value > 0 for value in (args.izz_kg_m2, args.mass_g, args.gravity)):
            raise ValueError("Izz, mass and gravity must be finite and positive.")
        for name in ("start_s", "end_s", "max_tilt_deg", "min_rpm", "max_rise_rpm"):
            value = getattr(args, name)
            if value is not None and not math.isfinite(value):
                raise ValueError(f"{name} must be finite.")
        if (args.transverse_linear is None) != (args.transverse_quadratic is None):
            raise ValueError("Supply both --transverse-linear and --transverse-quadratic, or neither.")
        if args.transverse_linear is not None and not (0 <= args.transverse_linear <= 100 and 0 <= args.transverse_quadratic <= .1):
            raise ValueError("Transverse assumptions must be within native bounds: linear 0..100, quadratic 0..0.1.")
        data, quality = select_segment(read_observations(args.csv), start_s=args.start_s, end_s=args.end_s,
                                       max_tilt_deg=args.max_tilt_deg, min_rpm=args.min_rpm, max_rise_rpm=args.max_rise_rpm)
        results = [fit_model(data, model, args.izz_kg_m2, args.mass_g / 1000, args.gravity) for model in MODELS]
        minimum_aicc = min(result["aicc"] for result in results if result["aicc"] is not None)
        candidates = [result for result in results if result["aicc"] is not None and result["aicc"] <= minimum_aicc + 2]
        selected = min(candidates, key=lambda item: (item["parameterCountIncludingInitialSpeed"], item["aicc"]))
        for result in results:
            result["deltaAicc"] = result["aicc"] - minimum_aicc if result["aicc"] is not None else None
        report = {
            "schemaVersion": 1, "createdAt": datetime.now(timezone.utc).isoformat(), "dataKind": args.data_kind,
            "source": {"path": str(args.csv.resolve()), "sha256": hashlib.sha256(args.csv.read_bytes()).hexdigest()},
            "tool": {"path": str(Path(__file__).resolve()), "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                     "arguments": list(argv if argv is not None else sys.argv[1:])},
            "runtime": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
            "modelEquation": "domega/dt = -c - a*omega - b*omega^2, omega > 0; stopped at zero",
            "objective": "Unweighted least squares on observed RPM; initial angular velocity fitted jointly.",
            "physicalInputs": {"izz_kg_m2": args.izz_kg_m2, "mass_kg": args.mass_g / 1000, "gravity_m_s2": args.gravity},
            "quality": quality, "segmentNote": args.segment_note,
            "operatorTransverseAssumptions": {"linear": args.transverse_linear, "quadratic": args.transverse_quadratic},
            "models": results, "comparison": {"criterion": "AICc; iid constant-variance measurement errors assumed",
                "candidateModel": selected["model"], "selectionRule": "Fewest parameters within delta AICc <= 2; exploratory, not physical mechanism identification"},
            "limitations": ["Izz uncertainty scales inferred torque and equivalent length; a mass measurement alone does not measure inertia.",
                            "One spin-decay curve cannot isolate true torsional friction, aerodynamic loss, rolling loss or time-varying posture.",
                            "Do not treat fit coefficients or AICc as validated beyond this setup and speed range."]}
        write_outputs(args.output_dir, data, report, make_plot=not args.no_plot)
        print(f"Saved {args.data_kind} fit to {args.output_dir.resolve()}")
        for result in results:
            print(f"{result['model']:10s} RMSE={result['rmse_rpm']:.4f} rpm c={result['parameters']['c']:.6g} a={result['parameters']['a']:.6g} b={result['parameters']['b']:.6g}")
        print(f"Exploratory AICc candidate: {selected['model']}. No simulator configuration changed.")
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(2, f"Calibration error: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
