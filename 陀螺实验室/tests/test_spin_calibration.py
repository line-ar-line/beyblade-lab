"""SYNTHETIC validation only. No file here represents a physical measurement."""
import contextlib
import csv
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "calibrate_spin_decay.py"
SPEC = importlib.util.spec_from_file_location("spin_calibration", SCRIPT)
calibration = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = calibration
SPEC.loader.exec_module(calibration)


def analytic_curve(times, initial, c=0, a=0, b=0):
    """Independent analytic solutions, not the tool's solve_ivp integrator."""
    times = np.asarray(times)
    if b == 0 and a == 0:
        return np.maximum(0, initial - c * times)
    if b == 0:
        return np.maximum(0, (initial + c / a) * np.exp(-a * times) - c / a)
    if c == 0 and a == 0:
        return initial / (1 + b * initial * times)
    if c == 0:
        decay = np.exp(-a * times)
        return initial * decay / (1 + b * initial / a * (1 - decay))
    discriminant = a * a - 4 * b * c
    if discriminant <= 0:
        raise ValueError("This synthetic analytic fixture uses real, distinct Riccati roots.")
    q = np.sqrt(discriminant)
    r1, r2 = (-a + q) / (2 * b), (-a - q) / (2 * b)
    factor = (initial - r1) / (initial - r2) * np.exp(-q * times)
    return np.maximum(0, (r1 - factor * r2) / (1 - factor))


def observations(times, omega, tilt=None):
    return calibration.Observations(np.asarray(times), np.asarray(omega) * calibration.RPM_PER_RAD_S,
                                    np.asarray(tilt) if tilt is not None else None, np.arange(len(times)) + 2)


class SyntheticSpinCalibrationTests(unittest.TestCase):
    def test_independent_analytic_single_loss_parameter_recovery(self):
        times = np.linspace(0, 90, 91)
        for model, truth in [("constant", {"c": 3.5}), ("linear", {"a": .018}), ("quadratic", {"b": .00004})]:
            with self.subTest(model=model):
                result = calibration.fit_model(observations(times, analytic_curve(times, 620, **truth)), model, 1.4e-5, .038)
                parameter, value = next(iter(truth.items()))
                self.assertAlmostEqual(result["parameters"][parameter] / value, 1, delta=2e-6)
                self.assertLess(result["rmse_rpm"], .0001)
                self.assertAlmostEqual(result["initialOmega_rad_s"], 620, delta=.0001)

    def test_broad_range_combined_recovers_all_three_parameters(self):
        truth = {"c": .6, "a": .01, "b": .000025}
        times = np.linspace(0, 120, 121)
        result = calibration.fit_model(observations(times, analytic_curve(times, 628, **truth)), "combined", 1.4e-5, .038)
        for name, value in truth.items():
            self.assertAlmostEqual(result["parameters"][name] / value, 1, delta=2e-5)
        expected_length = truth["c"] * 1.4e-5 / (.038 * 9.81)
        self.assertAlmostEqual(result["equivalentConstantTorqueLength_m"], expected_length, delta=1e-9)
        self.assertLess(result["rmse_rpm"], .0001)

    def test_noisy_combined_retains_nonmonotonic_observations(self):
        times = np.linspace(0, 120, 241)
        truth = {"c": .6, "a": .01, "b": .000025}
        rng = np.random.default_rng(20261123)
        clean = analytic_curve(times, 628, **truth)
        data = observations(times, clean)
        data.rpm += rng.normal(0, 8, len(times))
        selected, quality = calibration.select_segment(data)
        result = calibration.fit_model(selected, "combined", 1.4e-5, .038)
        self.assertGreater(quality["positiveIncrements"], 0)
        self.assertEqual(quality["retainedRows"], len(times))
        for name, value in truth.items():
            self.assertAlmostEqual(result["parameters"][name] / value, 1, delta=.06)
        self.assertGreater(result["rmse_rpm"], 5)
        self.assertLess(result["rmse_rpm"], 11)
        self.assertGreater(result["parameterCountIncludingInitialSpeed"], len(result["activeTerms"]))

    def test_narrow_speed_range_reports_weak_identifiability(self):
        times = np.linspace(0, .2, 20)
        result = calibration.fit_model(observations(times, analytic_curve(times, 628, c=.6, a=.01, b=.000025)), "combined", 1.4e-5, .038)
        self.assertTrue(result["identifiability"]["weakLocalIdentifiability"])
        self.assertGreater(result["identifiability"]["columnNormalizedJacobian"]["conditionNumber"], 1e4)

    def test_positive_model_stops_at_zero_instead_of_reversing(self):
        predicted = calibration.predict_dimensionless(np.linspace(0, 10, 21), 5, {"c": 2})
        self.assertTrue(np.all(predicted >= 0))
        np.testing.assert_allclose(predicted[:5], [5, 4, 3, 2, 1], atol=1e-7)
        np.testing.assert_allclose(predicted[5:], 0, atol=1e-7)

    def test_low_speed_and_tilt_stop_the_segment_without_rejoining(self):
        times = np.arange(20, dtype=float)
        data = observations(times, np.linspace(100, 50, 20), tilt=np.r_[np.zeros(12), [35], np.zeros(7)])
        segment, quality = calibration.select_segment(data)
        self.assertEqual(len(segment.rpm), 12)
        self.assertEqual(quality["truncatedTailRows"], 8)
        self.assertIn("tilt_deg", quality["tailCut"][0]["reasons"][0])
        data.tilt_deg = None
        data.rpm[-4:] = [20, 10, 5, 0]
        segment, quality = calibration.select_segment(data)
        self.assertEqual(len(segment.rpm), 16)
        self.assertTrue(any("No tilt" in note for note in quality["notes"]))

    def test_signed_reversal_rejected_until_explicitly_excluded(self):
        data = observations(np.arange(20), np.r_[np.linspace(100, 50, 18), [-3, -5]])
        with self.assertRaisesRegex(ValueError, "reversal"):
            calibration.select_segment(data)
        segment, quality = calibration.select_segment(data, end_s=17)
        self.assertEqual(len(segment.rpm), 18)
        self.assertEqual(quality["outsideTimeWindowRows"], 2)

    def test_large_step_increase_rejected_but_normal_measurement_noise_retained(self):
        data = observations(np.arange(20), np.linspace(100, 50, 20))
        data.rpm[10] += 1000
        with self.assertRaisesRegex(ValueError, "RPM rises"):
            calibration.select_segment(data)

    def test_csv_missing_columns_values_nonfinite_and_timestamps_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic-invalid.csv"
            for text, message in [
                ("time,rpm\n0,100", "column names"),
                ("time_s,rpm\n0,100\n1,", "finite number"),
                ("time_s,rpm\n0,NaN", "finite number"),
                ("time_s,rpm,tilt_deg\n0,100,", "finite number"),
                ("time_s,rpm\n" + "\n".join(f"{i // 2},100" for i in range(10)), "strictly increasing"),
                ("time_s,rpm\n" + "\n".join(f"{10-i},100" for i in range(10)), "strictly increasing"),
            ]:
                with self.subTest(message=message):
                    path.write_text(text)
                    with self.assertRaisesRegex(ValueError, message):
                        calibration.read_observations(path)

    def test_nonnumeric_and_insufficient_stable_windows_rejected(self):
        data = observations(np.arange(20), np.linspace(100, 50, 20), tilt=np.ones(20) * 45)
        with self.assertRaisesRegex(ValueError, "Fewer than 8"):
            calibration.select_segment(data)
        for izz, mass in [(0, .038), (-1, .038), (1e-5, float("nan"))]:
            with self.assertRaisesRegex(ValueError, "positive"):
                calibration.fit_model(data, "linear", izz, mass)

    def test_suggestion_keeps_unmeasured_transverse_separate_and_does_not_treat_c_as_torsion(self):
        data = observations(np.linspace(0, 100, 50), analytic_curve(np.linspace(0, 100, 50), 628, c=.6, a=.01, b=.000025))
        result = calibration.fit_model(data, "combined", 1.4e-5, .038)
        suggestion = calibration.native_suggestion(result, None, None)
        self.assertIsNone(suggestion["completeAirDragObject"])
        self.assertNotIn("transverseLinear", suggestion["axialParameterProposal"])
        self.assertTrue(any("Do not automatically" in note for note in suggestion["applyNotes"]))
        complete = calibration.native_suggestion(result, .035, 0)
        self.assertEqual(complete["completeAirDragObject"]["transverseLinear"], .035)
        self.assertEqual(complete["completeAirDragObject"]["transverseQuadratic"], 0)

    def test_synthetic_cli_outputs_auditable_artifacts_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "synthetic-linear.csv"
            times = np.linspace(0, 90, 61)
            with source.open("w", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["time_s", "rpm", "tilt_deg"])
                writer.writerows(zip(times + 3, analytic_curve(times, 628, a=.018) * calibration.RPM_PER_RAD_S, np.ones(len(times))))
            original = source.read_bytes()
            output = Path(directory) / "output"
            with contextlib.redirect_stdout(io.StringIO()):
                exit_code = calibration.main([str(source), "--output-dir", str(output), "--data-kind", "synthetic",
                                              "--izz-kg-m2", "1.4e-5", "--mass-g", "38", "--segment-note", "SYNTHETIC analytic validation; not physical measurement."])
            self.assertEqual(exit_code, 0)
            self.assertEqual(source.read_bytes(), original)
            report = json.loads((output / "report.json").read_text())
            self.assertEqual(report["dataKind"], "synthetic")
            self.assertEqual(report["comparison"]["candidateModel"], "linear")
            self.assertEqual(len(report["source"]["sha256"]), 64)
            for name in ["observations-and-residuals.csv", "fit-curves.csv", "fit.png", "native-air-drag-suggestion.json", "summary.md"]:
                self.assertTrue((output / name).stat().st_size > 100)
            self.assertTrue((output / "fit.png").read_bytes().startswith(b"\x89PNG"))
            with (output / "fit-curves.csv").open() as handle:
                curves = list(csv.DictReader(handle))
            self.assertEqual(len(curves), 500)
            self.assertEqual(float(curves[0]["time_s"]), 3)

    def test_output_directory_cannot_overwrite_an_input_with_a_generated_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "observations-and-residuals.csv"
            source.write_text("time_s,rpm\n" + "\n".join(f"{i},{1000-i*10}" for i in range(20)))
            original = source.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    calibration.main([str(source), "--output-dir", directory, "--data-kind", "synthetic", "--izz-kg-m2", "1.4e-5", "--mass-g", "38"])
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(source.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
