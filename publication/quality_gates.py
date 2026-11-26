# Last updated: 2026-07-28 05:54:13 WIB

"""Transparent surrogate-quality gates used by publication generators."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from surrogate.calibration_diagnostics import (
    evaluate_calibration_gate,
    flatten_calibration_summary,
)


def _flatten_calibration(values: dict) -> dict:
    calibration = values.get("calibration")
    if not isinstance(calibration, dict):
        return {"calibration": None}
    coverage_95 = calibration.get("coverage", {}).get("95", {})
    return {
        "calibration": calibration,
        **flatten_calibration_summary(calibration),
        "coverage_95_nominal_in_wilson": coverage_95.get(
            "nominal_in_wilson_interval"
        ),
    }


def load_cv_metrics(models_dir: str | Path) -> pd.DataFrame:
    path = Path(models_dir) / "cv_report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    records = []
    for key, values in report.items():
        if "_" not in key:
            continue
        model, output = key.split("_", 1)
        records.append(
            {
                "model": model,
                "output": output,
                **values,
                **_flatten_calibration(values),
            }
        )
    return pd.DataFrame(records)


def classify_cv_metrics(metrics: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Klasifikasikan akurasi mean dan kalibrasi tanpa menyembunyikan QoI lemah."""
    accepted = float(config["quality_gates"]["accepted_r2_min"])
    conditional = float(config["quality_gates"]["conditional_r2_min"])
    calibration_thresholds = config["quality_gates"].get("calibration", {})
    result = metrics.copy()

    def classify_r2(value):
        if pd.isna(value):
            return "not_available"
        if value >= accepted:
            return "accepted"
        if value >= conditional:
            return "conditional"
        return "rejected"

    result["r2_gate"] = result["r2_mean"].map(classify_r2)

    calibration_evaluations = [
        evaluate_calibration_gate(
            row.get("calibration"), calibration_thresholds
        )
        for _, row in result.iterrows()
    ]
    result["calibration_gate"] = [
        evaluation["status"] for evaluation in calibration_evaluations
    ]
    result["calibration_gate_reason"] = [
        evaluation["reason"] for evaluation in calibration_evaluations
    ]

    publication_status = []
    gate_reason = []
    global_reliability_eligible = []
    for (_, row), evaluation in zip(
        result.iterrows(), calibration_evaluations
    ):
        r2_gate = row["r2_gate"]
        calibration_passed = bool(evaluation["passed"])
        if r2_gate == "rejected":
            status = "rejected"
        elif r2_gate == "accepted" and calibration_passed:
            status = "accepted"
        elif r2_gate in {"accepted", "conditional"}:
            status = "conditional"
        else:
            status = "not_available"
        eligible = r2_gate == "accepted" and calibration_passed
        publication_status.append(status)
        global_reliability_eligible.append(eligible)
        r2_text = (
            f"R2={row['r2_mean']:.4f} ({r2_gate})"
            if pd.notna(row.get("r2_mean"))
            else "R2 unavailable"
        )
        gate_reason.append(
            f"{r2_text}; calibration={evaluation['status']}: "
            f"{evaluation['reason']}"
        )

    result["publication_status"] = publication_status
    result["global_reliability_eligible"] = global_reliability_eligible
    result["probabilistic_uq_eligible"] = global_reliability_eligible
    result["gate_reason"] = gate_reason
    return result


def preferred_gp_quality(models_dir: str | Path, config: dict) -> pd.DataFrame:
    metrics = load_cv_metrics(models_dir)
    gp = metrics.loc[metrics["model"] == "gp"].copy()
    return classify_cv_metrics(gp, config).sort_values(
        ["publication_status", "output"], ignore_index=True
    )


def gp_quality_for_output(
    cv_dir: str | Path, config: dict, output: str
) -> dict:
    """Kembalikan satu gate GP sebagai dict untuk preflight downstream."""
    quality = preferred_gp_quality(cv_dir, config)
    rows = quality.loc[quality["output"] == output]
    if rows.empty:
        raise KeyError(f"QoI {output!r} tidak ditemukan dalam cv_report.json.")
    return rows.iloc[0].to_dict()
