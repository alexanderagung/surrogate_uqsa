# Last updated: 2026-09-11 21:32:02 WIB
"""Perbandingan absorber pada input fabrikasi bersama, dengan status draft."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.stats import truncnorm

from workflow.storage import assert_writable, digest, file_hash, inventory, stamp, write_json
from .engine import load_model, quality
from .monte_carlo import event_summary, predict_batched

PRIORITY = ("k_eff", "max_ppf", "pin_ppf", "axial_ppf", "total_ppf_fq")


def matched_inputs(configs, n, seed, concentration_policy):
    from surrogate.config import COMMON_PARAM_NAMES
    if concentration_policy not in {"nominal", "sampled_shared_quantile"}:
        raise ValueError("Kebijakan konsentrasi tidak dikenal")
    reference = configs["none"]
    for case, config in configs.items():
        if set(config["parameter_names"]) != set(COMMON_PARAM_NAMES) | ({"poison_concentration"} if case != "none" else set()):
            raise ValueError(f"Parameter campaign {case} tidak sesuai desain non-CR")
        for name in COMMON_PARAM_NAMES:
            if any(config[key][name] != reference[key][name] for key in ("limits", "nominal", "std")):
                raise ValueError(f"Distribusi input bersama berbeda: {case}/{name}")
    rng = np.random.default_rng(seed)
    u = rng.uniform(size=(n, len(COMMON_PARAM_NAMES) + 1))
    values = {}
    for case, config in configs.items():
        columns = []
        for name in config["parameter_names"]:
            if name == "poison_concentration" and concentration_policy == "nominal":
                columns.append(np.full(n, config["nominal"][name]))
                continue
            index = COMMON_PARAM_NAMES.index(name) if name in COMMON_PARAM_NAMES else len(COMMON_PARAM_NAMES)
            lo, hi = config["limits"][name]
            mu, sigma = config["nominal"][name], config["std"][name]
            if not sigma > 0 or not lo < hi:
                raise ValueError("Distribusi truncnorm tidak valid")
            columns.append(truncnorm.ppf(u[:, index], (lo-mu)/sigma, (hi-mu)/sigma, loc=mu, scale=sigma))
        values[case] = np.column_stack(columns)
    return values


def run_comparison(roots, settings, quality_config, destination, delta_rho_min=None):
    destination = assert_writable(destination)
    if "none" not in roots or len(roots) < 2:
        raise ValueError("Perbandingan memerlukan none dan minimal satu absorber")
    configs = {case: json.loads((Path(root) / "01_openmc/results/sampling_config.json").read_text()) for case, root in roots.items()}
    source_signatures = {case: digest(inventory(Path(root) / "03_surrogate")) for case, root in roots.items()}
    xs = matched_inputs(configs, settings["n_samples"], settings["seed"], settings["concentration_policy"])
    rows = []
    joint_rows = []
    signature = digest({"settings": settings, "delta_rho_min": delta_rho_min,
                        "quality": json.loads(Path(quality_config).read_text()),
                        "inputs": {case: inventory(Path(root) / "03_surrogate") for case, root in roots.items()}})
    destination.mkdir(parents=True, exist_ok=True)
    for case in roots:
        if case == "none":
            continue
        paired = {}
        eligible_outputs = {}
        for output in PRIORITY:
            row = {"baseline": "none", "case": case, "output": output, "status": "not_executed"}
            try:
                models = {key: load_model(roots[key], output, key) for key in ("none", case)}
                gates = {key: quality(roots[key], output, quality_config) for key in models}
                eligible = all(g["global_reliability_eligible"] for g in gates.values())
                y0, y1 = [predict_batched(models[key], xs[key], settings["batch_size"]) for key in ("none", case)]
                difference = y1 - y0
                row.update(status="complete", interpretation="screening_only" if eligible else "provisional_not_for_reliability",
                           quality=gates, difference_definition="absorber minus none",
                           difference_mean=float(difference.mean()),
                           difference_quantiles=list(map(float, np.quantile(difference, [.01, .05, .5, .95, .99]))))
                arrays = {"baseline": y0, "absorber": y1, "difference": difference}
                if output == "k_eff":
                    if np.any(y0 <= 0) or np.any(y1 <= 0):
                        raise ValueError("k_eff tidak positif pada prediksi matched-input")
                    reduction = (1 - 1 / y0) - (1 - 1 / y1)
                    arrays["delta_rho_pcm"] = reduction * 1e5
                    row["delta_rho_definition"] = "rho_none - rho_absorber; rho=(k-1)/k"
                    row["delta_rho_pcm_mean"] = float(np.mean(reduction) * 1e5)
                    row["delta_rho_pcm_quantiles"] = list(map(float, np.quantile(reduction * 1e5, [.01, .05, .5, .95, .99])))
                    if delta_rho_min is not None and eligible:
                        row["minimum_reduction_screening"] = event_summary(reduction, delta_rho_min, "less", settings["confidence"])
                    elif delta_rho_min is not None:
                        row["minimum_reduction_screening"] = {"status": "blocked_quality"}
                data_path = destination / f"matched_{case}_{output}.npz"
                np.savez_compressed(data_path, **arrays)
                row["data_file"] = data_path.name
                row["data_sha256"] = file_hash(data_path)
                paired[output] = arrays
                eligible_outputs[output] = eligible
            except Exception as exc:
                row.update(status="failed", error_type=type(exc).__name__, error=str(exc))
            rows.append(row)
        joint = settings.get("joint_criteria", [])
        if joint:
            needed = {item["output"] for item in joint} | ({"k_eff"} if delta_rho_min is not None else set())
            if not all(eligible_outputs.get(output, False) for output in needed):
                joint_rows.append({"case": case, "status": "blocked_quality_or_missing_output"})
            else:
                violation = np.zeros(settings["n_samples"], dtype=bool)
                for item in joint:
                    values = paired[item["output"]]["absorber"]
                    violation |= values > item["threshold"] if item["direction"] == "greater" else values < item["threshold"]
                if delta_rho_min is not None:
                    violation |= paired["k_eff"]["delta_rho_pcm"] < delta_rho_min * 1e5
                summary = event_summary(violation.astype(float), .5, "greater", settings["confidence"])
                # Margin scalar buatan tidak bermakna untuk gabungan QoI beda satuan.
                for key in ("margin_quantiles", "output_mean", "output_min", "output_max", "equal_to_threshold"):
                    summary.pop(key, None)
                joint_rows.append({"case": case, "status": "complete", "criteria": joint,
                                   "delta_rho_min": delta_rho_min, "failure_event": "union_of_violations", "mc": summary})
    result = {"schema_version": 1, "created_at": stamp(), "fingerprint": signature,
              "settings": settings, "rows": rows, "joint_screening": joint_rows,
              "source_signatures": source_signatures, "sampling_configurations": configs,
              "quality_config_sha256": file_hash(quality_config), "quality_config_path": str(Path(quality_config).resolve()),
              "scope": "Paired fixed predictive means; no assumption of independent GP errors. Marginal calibration does not validate the difference model. Provisional QoI remain in the draft.",
              "execution_status": "partial" if any(r["status"] != "complete" for r in rows) else "complete"}
    write_json(destination / "comparison.json", result)
    return result
