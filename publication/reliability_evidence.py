# Last updated: 2026-09-11 21:32:02 WIB
"""Tabel/gambar reliability dan konteks dua paper tanpa menyembunyikan gate."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from workflow.storage import assert_writable, digest, file_hash, inventory, stamp, write_json

FRAMING = """# Reliability and absorber effectiveness — drafting rules

Paper 1 evaluates methodological credibility: none is the reference campaign,
and none–gadolinia is the two-variant demonstration. Report calibration and
accuracy gates, a preliminary iid Monte Carlo evaluation, finite-sample bounds,
and the behavior of optional solvers. A failed solver is not evidence of an
unsafe core; an execution PASS is not an engineering acceptance decision.

Paper 2 evaluates BOL absorber effectiveness and robustness relative to the
unpoisoned reference, using the same declared design requirements for both
absorber alternatives. Separate campaign-level threshold exceedance from
matched-input reactivity reduction. Do not choose limits from campaign means.
These calculations are screening evidence, not shutdown margin, criticality
safety certification, depletion performance, or full-cycle adequacy.

Failure direction greater means y > threshold; positive margin is threshold-y.
Zero events among N independent surrogate evaluations do not prove pf=0. The
reported binomial interval reflects iid Monte Carlo sampling error of a fixed
GP mean, not uncertainty in that GP or OpenMC nuclear data. Never apply these
binomial bounds directly to the sliced LHS training rows. No automatic
engineering acceptance is asserted when target_pf is unspecified.

Compare probabilities only for identical event definitions, input assumptions,
and eligible models. If none is a reference rather than a candidate satisfying
the absorber design requirement, label its exceedance as a baseline diagnostic.
Global calibration does not replace local validation near a threshold. Paired
input draws do not imply independent predictive errors across GP models.

The priority QoI are k_eff, max_ppf, pin_ppf, axial_ppf, total_ppf_fq.
Conditional/rejected QoI remain provisional in a draft; do not use them for
confirmatory reliability. State not_executed, blocked_quality, and failed
explicitly. Missing optional Git commit metadata is not a critical numerical
finding; a present-day snapshot is not proof of the historically executed source.
"""


def collect(roots):
    rows = []
    for case, root in roots.items():
        model_signature = None
        paths = sorted((Path(root) / "07_reliability").glob("reliability_*.json"))
        paths = [p for p in paths if p.name != "reliability_run_manifest.json"]
        manifest_path = Path(root) / "07_reliability/reliability_run_manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
        if manifest is not None:
            paths = [p for p in paths if p.stem.removeprefix("reliability_") in manifest.get("outputs", {})]
        if not paths:
            rows.append({"case": case, "execution_status": "not_executed"})
        for path in paths:
            data = json.loads(path.read_text())
            if data.get("schema_version") == 3 and data.get("mc"):
                if model_signature is None:
                    model_signature = digest(inventory(Path(root) / "03_surrogate"))
                sampling_file = Path(root) / "01_openmc/results/sampling_config.json"
                gate_path = Path(data.get("quality_config_path", "missing"))
                if not gate_path.is_file():
                    gate_path = Path(__file__).resolve().parents[1] / "config/publication.example.json"
                if (data.get("model_evidence_signature") != model_signature or
                    not sampling_file.is_file() or data.get("sampling_signature") != file_hash(sampling_file) or
                    not gate_path.is_file() or data.get("quality_config_sha256") != file_hash(gate_path)):
                    rows.append({"case": case, "output": data.get("output"), "execution_status": "stale_or_unverified"})
                    continue
            if manifest is not None and (data.get("fingerprint") != manifest["outputs"][data["output"]].get("fingerprint") or not data.get("fingerprint")):
                rows.append({"case": case, "output": data.get("output"), "execution_status": "stale_or_unverified"})
                continue
            mc = data.get("mc", {})
            row = {"case": case, "output": data.get("output"), "threshold": data.get("threshold"),
                   "direction": data.get("direction"), "basis": data.get("basis"),
                   "execution_status": data.get("execution_status", "legacy_no_mc_first_status"),
                   "gate_passed": data.get("surrogate_quality_preflight", {}).get("global_gate_passed"),
                   "n": mc.get("n"), "failures": mc.get("failures"), "pf_estimate": mc.get("pf_estimate"),
                   "lower_one_sided": mc.get("lower_one_sided"), "upper_one_sided": mc.get("upper_one_sided"),
                   "ci_lower": mc.get("ci_two_sided", [None, None])[0], "ci_upper": mc.get("ci_two_sided", [None, None])[1],
                   "confidence": mc.get("confidence"), "event_status": mc.get("event_status"),
                   "precision_status": mc.get("precision_status"), "engineering_decision": mc.get("engineering_decision"),
                   "median_margin": mc.get("margin_quantiles", {}).get("q50"),
                   "source_file": str(path), "error": data.get("error", data.get("reason", ""))}
            for name in ("form", "sorm", "subset"):
                row[name + "_status"] = data.get("methods", {}).get(name, {}).get("status", "not_recorded")
            rows.append(row)
    return rows


def write_table(path, rows):
    path = assert_writable(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(dict.fromkeys(key for row in rows for key in row)) or ["status"]
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def write_context(roots, output_dir):
    output_dir = Path(output_dir)
    rows = collect(roots)
    write_table(output_dir / "common/RELIABILITY_SCREENING.csv", rows)
    comparisons = []
    base = Path(__file__).resolve().parents[1] / "comparison_results"
    for path in sorted(base.glob("*/comparison.json")):
        payload = json.loads(path.read_text())
        gate = Path(payload.get("quality_config_path", "missing"))
        if not gate.is_file():
            gate = Path(__file__).resolve().parents[1] / "config/publication.example.json"
        for item in payload.get("rows", []):
            keys = (item["baseline"], item["case"])
            if not all(key in roots for key in keys):
                continue
            fresh = all(payload.get("source_signatures", {}).get(key) == digest(inventory(Path(roots[key]) / "03_surrogate")) for key in keys)
            fresh = fresh and gate.is_file() and file_hash(gate) == payload.get("quality_config_sha256")
            comparisons.append({"baseline": keys[0], "case": keys[1], "output": item["output"],
                                "status": item["status"] if fresh else "stale_or_unverified",
                                "interpretation": item.get("interpretation"),
                                "difference_mean": item.get("difference_mean") if fresh else None,
                                "delta_rho_pcm_mean": item.get("delta_rho_pcm_mean") if fresh else None,
                                "concentration_policy": payload["settings"]["concentration_policy"],
                                "source_file": str(path)})
    write_table(output_dir / "common/ABSORBER_EFFECTIVENESS.csv", comparisons)
    for folder in ("common", "paper_1_methodology", "paper_2_application"):
        path = assert_writable(output_dir / folder / "RELIABILITY_FRAMING.md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(FRAMING)


def build(roots, destination, comparison_dirs=()):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    destination = assert_writable(destination)
    rows = collect(roots)
    write_table(destination / "tables/reliability_screening.csv", rows)
    (destination / "METHOD_AND_INTERPRETATION.md").write_text(FRAMING)
    plots = destination / "figures"
    plots.mkdir(parents=True, exist_ok=True)
    for output in dict.fromkeys(row.get("output") for row in rows):
        chosen = [row for row in rows if row.get("output") == output and row.get("pf_estimate") is not None]
        if not chosen:
            continue
        fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), constrained_layout=True)
        for index, row in enumerate(chosen):
            axes[0].plot(index, row["pf_estimate"], "o", color="C0")
            axes[0].vlines(index, row["ci_lower"], row["ci_upper"], color="C0")
            axes[1].bar(index, row["median_margin"], color=f"C{index}")
        for axis in axes:
            axis.set_xticks(range(len(chosen)))
            axis.set_xticklabels([row["case"] for row in chosen])
            axis.grid(axis="y", alpha=.25)
        axes[0].set_ylabel("Exceedance probability (GP mean)")
        axes[0].set_ylim(-.03, 1.03)
        levels = {row["confidence"] for row in chosen}
        title = f"Exact {100 * chosen[0]['confidence']:g}% binomial intervals" if len(levels) == 1 else "Exact two-sided binomial intervals"
        axes[0].set_title(title)
        axes[1].set_ylabel("Median signed margin")
        axes[1].axhline(0, color="black", linewidth=.7)
        fig.suptitle(f"{output}: BOL screening (not certification)")
        for extension in ("png", "pdf"):
            fig.savefig(plots / f"reliability_{output}.{extension}", dpi=400)
        plt.close(fig)
    # Kurva threshold memakai cache MC yang sama; tidak dihitung ulang dengan GP.
    curve_rows = []
    for case, root in roots.items():
        for path in (Path(root) / "07_reliability").glob("reliability_*.json"):
            payload = json.loads(path.read_text())
            signature = payload.get("prediction_signature")
            if not signature or "mc" not in payload:
                continue
            output = payload["output"]
            if not any(r.get("case") == case and r.get("output") == output and r.get("pf_estimate") is not None for r in rows):
                continue
            cache = Path(root) / "07_reliability/cache" / f"{output}_{signature}.npy"
            meta = cache.with_suffix(".json")
            if not meta.exists() or json.loads(meta.read_text()).get("sha256") != file_hash(cache):
                raise ValueError(f"Cache MC hilang/berubah: {cache}")
            y = np.load(cache, allow_pickle=False)
            for threshold in np.linspace(float(y.min()), float(y.max()), 101):
                event = y > threshold if payload["direction"] == "greater" else y < threshold
                curve_rows.append({"case": case, "output": output, "threshold": threshold,
                                   "direction": payload["direction"], "pf_estimate": float(np.mean(event))})
    write_table(destination / "tables/threshold_sensitivity.csv", curve_rows)
    for output in dict.fromkeys(row["output"] for row in curve_rows):
        fig, axis = plt.subplots(figsize=(6, 4), constrained_layout=True)
        for case in roots:
            chosen = [r for r in curve_rows if r["case"] == case and r["output"] == output]
            if chosen:
                axis.plot([r["threshold"] for r in chosen], [r["pf_estimate"] for r in chosen], label=case)
        axis.set(xlabel=f"{output} screening threshold", ylabel="Empirical exceedance probability (GP mean)")
        axis.legend(); axis.grid(alpha=.25)
        for extension in ("png", "pdf"):
            fig.savefig(plots / f"threshold_sensitivity_{output}.{extension}", dpi=400)
        plt.close(fig)
    comparison_rows = []
    joint_rows = []
    for directory in comparison_dirs:
        path = Path(directory) / "comparison.json"
        if not path.exists():
            continue
        payload = json.loads(path.read_text())
        gate = Path(payload.get("quality_config_path", "missing"))
        if not gate.is_file():
            gate = Path(__file__).resolve().parents[1] / "config/publication.example.json"
        gate_fresh = gate.is_file() and file_hash(gate) == payload.get("quality_config_sha256")
        fresh_cases = set()
        for case, root in roots.items():
            sampling_file = Path(root) / "01_openmc/results/sampling_config.json"
            if gate_fresh and payload.get("source_signatures", {}).get(case) == digest(inventory(Path(root) / "03_surrogate")) and sampling_file.is_file() and payload.get("sampling_configurations", {}).get(case) == json.loads(sampling_file.read_text()):
                fresh_cases.add(case)
        joint_rows.extend(row for row in payload.get("joint_screening", []) if row["case"] in fresh_cases and "none" in fresh_cases)
        for row in payload["rows"]:
            if row["case"] not in roots or row["baseline"] not in roots:
                continue
            if row["case"] not in fresh_cases or row["baseline"] not in fresh_cases:
                comparison_rows.append({"case": row["case"], "output": row["output"], "status": "stale_or_unverified"})
                continue
            comparison_rows.append({key: value for key, value in row.items() if key != "quality"})
            if row.get("status") != "complete" or row["output"] != "k_eff":
                continue
            data_path = Path(directory) / row["data_file"]
            if file_hash(data_path) != row.get("data_sha256"):
                raise ValueError(f"Matched-input cache berubah: {data_path}")
            data = np.load(data_path, allow_pickle=False)
            fig, axis = plt.subplots(figsize=(6, 4), constrained_layout=True)
            axis.hist(data["delta_rho_pcm"], bins=40, density=True, alpha=.8)
            axis.set(xlabel="Reactivity reduction relative to none (pcm)", ylabel="Probability density",
                     title=f"{row['case']} — {row['interpretation']}")
            for extension in ("png", "pdf"):
                fig.savefig(plots / f"delta_rho_{row['case']}.{extension}", dpi=400)
            plt.close(fig)
    write_table(destination / "tables/absorber_comparison.csv", comparison_rows)
    write_table(destination / "tables/joint_screening.csv", joint_rows)
    write_json(destination / "reliability_publication_manifest.json", {"created_at": stamp(), "cases": list(roots),
               "reliability_rows": len(rows), "comparison_rows": len(comparison_rows),
               "scope": "Draft; absent, blocked and failed calculations are not filled with zero."})
