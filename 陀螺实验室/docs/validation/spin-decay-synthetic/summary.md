# Spin-decay calibration

Data kind: **synthetic**. Source SHA-256: `1bc488b95a14019ae0fd9fe892b8ca2ef612ce762df0cce5c85f6cc9620aea89`.

Fit: dω/dt = −c − aω − bω², nonnegative losses; fitted initial speed.

| Model | c (rad/s²) | a (s⁻¹) | b (rad⁻¹) | RMSE (rpm) | AICc | Normalized Jacobian condition |
|---|---:|---:|---:|---:|---:|---:|
| constant | 4.37317 | 0 | 0 | 449.94 | 2950.7 | 3.7175 |
| linear | 0 | 0.0198567 | 0 | 74.891 | 2086.4 | 2.5143 |
| quadratic | 0 | 0 | 6.69794e-05 | 254.74 | 2676.5 | 1.9712 |
| combined | 0.627683 | 0.00971112 | 2.55801e-05 | 8.358 | 1033.6 | 52.498 |

Exploratory AICc candidate: **combined** (fewest parameters within ΔAICc ≤ 2).
AICc assumes independent, constant-variance RPM errors; correlated video estimates and model mismatch limit this comparison.

`c·Izz/(m·g)` is an **equivalent constant-torque length**, not proof of true torsional friction.
A single upright decay curve cannot separate torsional, aerodynamic, rolling, and posture-dependent losses.
Transverse coefficients are not identified; inspect residuals and repeat launches before using proposals.
No user or simulator configuration was changed.

## Segment quality

- No collision detector is inferred from RPM. The operator must exclude launch impulses, wall/body contact, and toppling.
- Small nonmonotonic RPM changes were retained as measurement noise, without smoothing or forced monotonicity.

## Recording and source note

SYNTHETIC analytic Riccati curve + 8 RPM fixed-seed Gaussian noise; tilt is assumed zero. No physical measurements.
