# Last updated: 2026-09-11 21:32:02 WIB
"""Validate augmented-campaign surrogate validity, reliability, and robustness.

The script deliberately keeps ordinary shuffled CV and two directional batch
holdouts separate.  It also builds learning curves and compares models trained
on each slice versus their union on the same independent Monte Carlo input set.
No OpenMC run is performed here.
"""

from __future__ import annotations

import argparse
import inspect
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr, truncnorm

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ModuleNotFoundError:
    plt = None

from sampling.config import get_sampling_config
from sampling.io import load_design_bundle

from .calibration_diagnostics import (
    combine_predictive_std,
    compute_calibration_diagnostics,
    flatten_calibration_summary,
)
from .config import NOISE_COLUMNS
from .data import get_xy_with_metadata, load_dataset
from .fit_gp import cross_validate_gp, fit_gp_surrogate


def regression_metrics(
    y_true,
    y_pred,
    predictive_std=None,
    *,
    uncertainty_definition="holdout predictive distribution",
):
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    residual = y_true - y_pred
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    result = {
        "n_test": int(len(y_true)),
        "rmse": float(np.sqrt(np.mean(residual**2))),
        "mae": float(np.mean(np.abs(residual))),
        "bias": float(np.mean(residual)),
        "r2": float(1.0 - np.sum(residual**2) / ss_tot) if ss_tot > 0 else float("nan"),
        "normalized_rmse": (
            float(np.sqrt(np.mean(residual**2)) / np.std(y_true, ddof=1))
            if len(y_true) > 1 and np.std(y_true, ddof=1) > 0 else float("nan")
        ),
    }
    if predictive_std is not None:
        predictive_std = np.clip(np.asarray(predictive_std, dtype=float), 1e-15, None)
        calibration, _ = compute_calibration_diagnostics(
            y_true,
            y_pred,
            predictive_std,
            uncertainty_definition=uncertainty_definition,
        )
        result.update(flatten_calibration_summary(calibration))
        result["coverage_68_percent"] = calibration["coverage"]["68"][
            "observed"
        ]
        result["coverage_95_percent"] = calibration["coverage"]["95"][
            "observed"
        ]
        result["mean_predictive_std"] = float(np.mean(predictive_std))
    return result


def _call_supported(function, **kwargs):
    parameters = inspect.signature(function).parameters
    return function(**{key: value for key, value in kwargs.items() if key in parameters})


def fit_model(kind, X, y, output, params, noise, sampling_config, args):
    if kind == "gp":
        return _call_supported(
            fit_gp_surrogate,
            X=X,
            y=y,
            output=output,
            param_names=params,
            noise=noise,
            input_config=sampling_config,
            n_restarts_optimizer=args.gp_restarts,
        )
    from .fit_pce import fit_pce_surrogate

    surrogate, _ = _call_supported(
        fit_pce_surrogate,
        X=X,
        y=y,
        param_names=params,
        order=args.pce_order,
        sampling_config=sampling_config,
    )
    return surrogate


def predict_model(kind, model, X, with_std=False):
    if kind == "gp":
        return model.predict(X, return_std=with_std)
    from .fit_pce import predict_pce

    prediction = np.asarray(predict_pce(model, X), dtype=float)
    return (prediction, None) if with_std else prediction


def sample_inputs(config, n, seed):
    rng = np.random.default_rng(seed)
    names = config["parameter_names"]
    uniform = rng.random((n, len(names)))
    values = np.empty_like(uniform)
    for column, name in enumerate(names):
        lo, hi = config["limits"][name]
        mean, std = config["nominal"][name], config["std"][name]
        a, b = (lo - mean) / std, (hi - mean) / std
        values[:, column] = truncnorm.ppf(
            uniform[:, column], a, b, loc=mean, scale=std
        )
    return values


def _spearman(x, y):
    result = spearmanr(x, y)
    value = getattr(result, "statistic", getattr(result, "correlation", np.nan))
    return float(value)


def parse_thresholds(items):
    result = {}
    for item in items:
        operator = next((symbol for symbol in ("<", ">", "=") if symbol in item), None)
        if operator is None:
            raise ValueError(
                f"Threshold harus output<value atau output>value, ditemukan {item!r}"
            )
        output, value = item.split(operator, 1)
        output = output.strip()
        if not output:
            raise ValueError(f"Nama output kosong pada threshold {item!r}")
        result[output] = {
            "operator": ">" if operator == "=" else operator,
            "value": float(value),
        }
    return result


def wilson_interval(successes, trials, z=1.96):
    """Wilson score interval; more stable than p +/- 1.96 SE near 0 or 1."""
    if trials <= 0:
        return float("nan"), float("nan")
    probability = successes / trials
    denominator = 1.0 + z**2 / trials
    centre = (probability + z**2 / (2.0 * trials)) / denominator
    margin = (
        z
        * np.sqrt(probability * (1.0 - probability) / trials + z**2 / (4.0 * trials**2))
        / denominator
    )
    return max(0.0, centre - margin), min(1.0, centre + margin)


def _load_sampling_config(df, design_manifest):
    if design_manifest is not None:
        return design_manifest["config"]
    config = df.attrs.get("sampling_config")
    if config is not None:
        return config
    parameters = inspect.signature(get_sampling_config).parameters
    kwargs = {"poison_type": "gadolinia"} if "poison_type" in parameters else {}
    return get_sampling_config(**kwargs)


def _attach_design_metadata(df, design_path):
    if design_path is None:
        return df, None
    design, manifest = load_design_bundle(design_path)
    metadata = design[["iteration", "sampling_batch", "design_id"]]
    attrs = dict(df.attrs)
    for column in ("sampling_batch", "design_id"):
        if column in df.columns:
            df = df.drop(columns=column)
    df = df.merge(metadata, on="iteration", how="left", validate="one_to_one")
    df.attrs.update(attrs)
    return df, manifest


def _stratified_subset_indices(metadata, size, rng):
    batches = metadata["sampling_batch"].astype(str)
    groups = list(batches.unique())
    allocations = [size // len(groups)] * len(groups)
    for index in range(size % len(groups)):
        allocations[index] += 1
    selected = []
    for group, allocation in zip(groups, allocations):
        candidates = np.flatnonzero((batches == group).to_numpy())
        selected.extend(rng.choice(candidates, size=min(allocation, len(candidates)), replace=False))
    return np.asarray(sorted(selected), dtype=int)


def validate_output(output, df, params, sampling_config, models, args, thresholds):
    noise_col = NOISE_COLUMNS.get(output)
    X, y, noise, metadata = get_xy_with_metadata(
        df, output, params, noise_col=noise_col
    )
    if "sampling_batch" not in metadata.columns:
        raise ValueError("sampling_batch tidak tersedia; berikan --design-file")
    batches = list(metadata["sampling_batch"].dropna().astype(str).unique())
    if len(batches) != 2:
        raise ValueError(f"Batch-holdout memerlukan tepat dua batch; ditemukan {batches}")

    holdout_records = []
    fitted = {kind: {} for kind in models}
    for kind in models:
        for train_batch in [*batches, "combined"]:
            train_mask = (
                np.ones(len(y), dtype=bool)
                if train_batch == "combined"
                else metadata["sampling_batch"].astype(str).to_numpy() == train_batch
            )
            train_noise = noise[train_mask] if noise is not None else None
            fitted[kind][train_batch] = fit_model(
                kind, X[train_mask], y[train_mask], output, params,
                train_noise, sampling_config, args,
            )
        for train_batch, test_batch in ((batches[0], batches[1]), (batches[1], batches[0])):
            test_mask = metadata["sampling_batch"].astype(str).to_numpy() == test_batch
            prediction, prediction_std = predict_model(
                kind, fitted[kind][train_batch], X[test_mask], with_std=True
            )
            uncertainty_definition = "not_available"
            if kind == "gp" and prediction_std is not None:
                if noise is not None:
                    _, prediction_std = combine_predictive_std(
                        prediction_std,
                        noise[test_mask],
                        gp_std_includes_observation_noise=False,
                    )
                    uncertainty_definition = (
                        "sqrt(gp_latent_std^2 + known_openmc_observation_std^2)"
                    )
                else:
                    _, prediction_std = combine_predictive_std(
                        prediction_std,
                        gp_std_includes_observation_noise=True,
                    )
                    uncertainty_definition = (
                        "gp_predictive_std including fitted WhiteKernel "
                        "observation noise"
                    )
            metrics = regression_metrics(
                y[test_mask],
                prediction,
                prediction_std,
                uncertainty_definition=uncertainty_definition,
            )
            holdout_records.append(
                {"output": output, "model": kind, "train_batch": train_batch,
                 "test_batch": test_batch, **metrics}
            )

    repeated_records = []
    learning_records = []
    rng = np.random.default_rng(args.seed)
    for repeat in range(args.repeats):
        if "gp" in models:
            result, prediction, details = _call_supported(
                cross_validate_gp,
                X=X, y=y, output=output, param_names=params, noise=noise,
                k=args.cv_folds, random_state=args.seed + repeat,
                n_restarts_optimizer=args.gp_restarts,
                input_config=sampling_config,
                return_oof_details=True,
            )
            calibration, _ = compute_calibration_diagnostics(
                y,
                prediction,
                details["total_predictive_std"],
                fold_id=details["fold_id"],
                uncertainty_definition=result["predictive_std_definition"],
            )
            repeated_records.append(
                {
                    "output": output,
                    "model": "gp",
                    "repeat": repeat + 1,
                    **result,
                    **flatten_calibration_summary(calibration),
                }
            )
        if "pce" in models:
            from .fit_pce import cross_validate_pce

            result, _ = _call_supported(
                cross_validate_pce,
                X=X, y=y, param_names=params, order=args.pce_order,
                k=args.cv_folds, random_state=args.seed + repeat,
                sampling_config=sampling_config,
            )
            repeated_records.append(
                {"output": output, "model": "pce", "repeat": repeat + 1, **result}
            )

    if not args.skip_learning_curves:
        for size in args.learning_sizes:
            if size < max(args.cv_folds, 4) or size > len(y):
                continue
            indices = _stratified_subset_indices(metadata, size, rng)
            subset_noise = noise[indices] if noise is not None else None
            for kind in models:
                if kind == "gp":
                    result, _ = _call_supported(
                        cross_validate_gp,
                        X=X[indices], y=y[indices], output=output, param_names=params,
                        noise=subset_noise, k=args.cv_folds, random_state=args.seed,
                        n_restarts_optimizer=args.gp_restarts,
                        input_config=sampling_config,
                    )
                else:
                    from .fit_pce import cross_validate_pce

                    result, _ = _call_supported(
                        cross_validate_pce,
                        X=X[indices], y=y[indices], param_names=params,
                        order=args.pce_order, k=args.cv_folds,
                        random_state=args.seed, sampling_config=sampling_config,
                    )
                learning_records.append(
                    {"output": output, "model": kind, "n_train_total": len(indices), **result}
                )

    common_X = sample_inputs(sampling_config, args.common_samples, args.seed + 1000)
    stability_records = []
    sensitivity_records = []
    reliability_records = []
    for kind in models:
        predictions = {
            label: np.asarray(predict_model(kind, model, common_X), dtype=float)
            for label, model in fitted[kind].items()
        }
        combined = predictions["combined"]
        combined_ranking = []
        for column, parameter in enumerate(params):
            rho = _spearman(common_X[:, column], combined)
            combined_ranking.append(abs(rho))
            sensitivity_records.append(
                {"output": output, "model": kind, "training_set": "combined",
                 "parameter": parameter, "spearman": rho, "abs_spearman": abs(rho)}
            )
        for label in batches:
            prediction = predictions[label]
            stability_records.append(
                {
                    "output": output,
                    "model": kind,
                    "training_set": label,
                    "vs_combined_rmse": float(np.sqrt(np.mean((prediction - combined) ** 2))),
                    "vs_combined_correlation": float(np.corrcoef(prediction, combined)[0, 1]),
                    "mean": float(np.mean(prediction)),
                    "std": float(np.std(prediction, ddof=1)),
                    "q05": float(np.quantile(prediction, 0.05)),
                    "q95": float(np.quantile(prediction, 0.95)),
                }
            )
            ranking = []
            for column, parameter in enumerate(params):
                rho = _spearman(common_X[:, column], prediction)
                ranking.append(abs(rho))
                sensitivity_records.append(
                    {"output": output, "model": kind, "training_set": label,
                     "parameter": parameter, "spearman": rho, "abs_spearman": abs(rho)}
                )
            stability_records[-1]["sensitivity_rank_spearman"] = _spearman(
                ranking, combined_ranking
            )
        if output in thresholds:
            threshold = thresholds[output]["value"]
            operator = thresholds[output]["operator"]
            for label, prediction in predictions.items():
                failures = prediction < threshold if operator == "<" else prediction > threshold
                probability = float(np.mean(failures))
                ci_low, ci_high = wilson_interval(int(np.sum(failures)), len(failures))
                reliability_records.append(
                    {"output": output, "model": kind, "training_set": label,
                     "threshold": threshold,
                     "direction": "less" if operator == "<" else "greater",
                     "failure_probability": probability,
                     "binomial_ci95_low": ci_low,
                     "binomial_ci95_high": ci_high}
                )
    return holdout_records, repeated_records, learning_records, stability_records, sensitivity_records, reliability_records


def _save_figure(fig, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def create_plots(output_dir, tables):
    """Create compact diagnostic plots; CSV tables remain authoritative."""
    if plt is None:
        return []
    plots_dir = output_dir / "plots"
    generated = []

    holdout = tables["batch_holdout_metrics"]
    if not holdout.empty:
        for output, subset in holdout.groupby("output", sort=False):
            labels = [f"{row.model}: {row.train_batch}\u2192{row.test_batch}" for row in subset.itertuples()]
            fig, axis = plt.subplots(figsize=(max(7, 0.8 * len(labels)), 4.5))
            axis.bar(np.arange(len(subset)), subset["normalized_rmse"], color="#4472C4")
            axis.set_xticks(np.arange(len(subset)))
            axis.set_xticklabels(labels, rotation=30, ha="right")
            axis.set_ylabel("Normalized RMSE")
            axis.set_title(f"Directional batch holdout \u2014 {output}")
            axis.grid(axis="y", alpha=0.25)
            path = plots_dir / "batch_holdout" / f"batch_holdout_{output}.png"
            _save_figure(fig, path)
            generated.append(path)

    learning = tables["learning_curve_metrics"]
    if not learning.empty:
        for output, subset in learning.groupby("output", sort=False):
            fig, axis = plt.subplots(figsize=(7, 4.5))
            for model, model_rows in subset.groupby("model", sort=False):
                rows = model_rows.sort_values("n_train_total")
                axis.plot(rows["n_train_total"], rows["rmse_mean"], marker="o", label=model.upper())
            axis.set_xlabel("Jumlah data yang dipakai")
            axis.set_ylabel("CV RMSE")
            axis.set_title(f"Learning curve \u2014 {output}")
            axis.grid(alpha=0.25)
            axis.legend()
            path = plots_dir / "learning_curve" / f"learning_curve_{output}.png"
            _save_figure(fig, path)
            generated.append(path)

    repeated = tables["repeated_cv_metrics"]
    calibration_columns = {
        "z_mean", "z_std", "ks_statistic", "coverage_95"
    }
    if not repeated.empty and calibration_columns.issubset(repeated.columns):
        gp_repeated = repeated.loc[repeated["model"] == "gp"]
        for output, subset in gp_repeated.groupby("output", sort=False):
            rows = subset.sort_values("repeat")
            fig, axes = plt.subplots(1, 3, figsize=(12, 4.2))
            axes[0].plot(rows["repeat"], rows["z_mean"], "o-", label="mean(z)")
            axes[0].axhline(0.0, color="black", linestyle="--", linewidth=1)
            axes[0].plot(rows["repeat"], rows["z_std"], "s-", label="std(z)")
            axes[0].axhline(1.0, color="0.4", linestyle=":", linewidth=1)
            axes[0].set_ylabel("Standardized-residual moment")
            axes[0].legend()

            axes[1].plot(
                rows["repeat"], rows["ks_statistic"], "o-", color="#ED7D31"
            )
            axes[1].set_ylabel("KS statistic D")

            axes[2].plot(
                rows["repeat"], rows["coverage_95"], "o-", color="#70AD47"
            )
            axes[2].axhline(0.95, color="black", linestyle="--", linewidth=1)
            axes[2].set_ylabel("Empirical 95% coverage")
            for axis in axes:
                axis.set_xlabel("Repeated-CV run")
                axis.grid(alpha=0.25)
            fig.suptitle(f"Repeated-CV calibration stability — {output}")
            path = (
                plots_dir / "calibration_stability"
                / f"calibration_stability_{output}.png"
            )
            _save_figure(fig, path)
            generated.append(path)

    stability = tables["model_stability_metrics"]
    if not stability.empty:
        for output, subset in stability.groupby("output", sort=False):
            labels = [f"{row.model}: {row.training_set}" for row in subset.itertuples()]
            fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
            axes[0].bar(np.arange(len(subset)), subset["vs_combined_rmse"], color="#ED7D31")
            axes[0].set_ylabel("RMSE vs combined")
            axes[1].bar(np.arange(len(subset)), subset["sensitivity_rank_spearman"], color="#70AD47")
            axes[1].axhline(0.8, color="black", linestyle="--", linewidth=1, label="diagnostic 0.8")
            axes[1].set_ylabel("Spearman ranking sensitivitas")
            for axis in axes:
                axis.set_xticks(np.arange(len(subset)))
                axis.set_xticklabels(labels, rotation=30, ha="right")
                axis.grid(axis="y", alpha=0.25)
            axes[1].legend()
            fig.suptitle(f"Stabilitas slice terhadap model gabungan \u2014 {output}")
            path = plots_dir / "model_stability" / f"model_stability_{output}.png"
            _save_figure(fig, path)
            generated.append(path)

    reliability = tables["reliability_stability"]
    if not reliability.empty:
        for output, subset in reliability.groupby("output", sort=False):
            labels = [f"{row.model}: {row.training_set}" for row in subset.itertuples()]
            probability = subset["failure_probability"].to_numpy(float)
            lower = probability - subset["binomial_ci95_low"].to_numpy(float)
            upper = subset["binomial_ci95_high"].to_numpy(float) - probability
            fig, axis = plt.subplots(figsize=(max(7, 0.8 * len(labels)), 4.5))
            axis.errorbar(np.arange(len(subset)), probability, yerr=[lower, upper], fmt="o", capsize=4)
            axis.set_xticks(np.arange(len(subset)))
            axis.set_xticklabels(labels, rotation=30, ha="right")
            axis.set_ylabel("Failure probability")
            axis.set_ylim(bottom=0)
            axis.grid(axis="y", alpha=0.25)
            axis.set_title(f"Stabilitas reliability \u2014 {output}")
            path = (
                plots_dir / "reliability_stability"
                / f"reliability_stability_{output}.png"
            )
            _save_figure(fig, path)
            generated.append(path)
    return generated


def write_report(output_dir, tables, args, generated_plots):
    lines = [
        "# Augmented LHS Validation Report",
        "",
        f"- Results CSV: `{args.results_csv}`",
        f"- Design file: `{args.design_file}`",
        f"- Models: {', '.join(args.models)}",
        f"- Repeated CV runs: {args.repeats}",
        "",
        "## Interpretation gates",
        "",
        "- Compare both directional batch holdouts with shuffled CV; a large degradation indicates batch-sensitive generalization.",
        "- GP 68%/95% coverage, z moments, KS D, NLPD, and CRPS should be stable across directional holdouts and repeated CV.",
        "- Learning-curve RMSE should fall or plateau as N grows, not rise systematically.",
        "- Slice-trained versus combined predictions and sensitivity rankings should be stable.",
        "- Reliability probabilities must be compared across both slices and the combined model; tail disagreement requires direct OpenMC confirmation.",
        "- Nilai diagnostik (misalnya rank Spearman 0.8 pada plot) bukan batas universal; keputusan akhir harus mempertimbangkan target QoI dan konsekuensi rekayasa.",
        "",
        "## Generated tables",
        "",
    ]
    for name, table in tables.items():
        lines.append(f"- `tables/{name}.csv`: {len(table)} rows")
    lines.extend(["", "## Generated plots", ""])
    if generated_plots:
        for path in generated_plots:
            lines.append(f"- `{path.relative_to(output_dir).as_posix()}`")
    else:
        lines.append("- Tidak ada plot (matplotlib tidak tersedia atau tabel kosong).")
    (output_dir / "validation_report.md").write_text("\n".join(lines), encoding="utf-8")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-csv", type=Path, required=True)
    parser.add_argument("--design-file", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("augmentation_validation"))
    parser.add_argument("--outputs", nargs="+", default=None)
    parser.add_argument("--models", nargs="+", choices=("gp", "pce"), default=["gp"])
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--gp-restarts", type=int, default=1)
    parser.add_argument("--pce-order", type=int, default=2)
    parser.add_argument("--common-samples", type=int, default=10000)
    parser.add_argument("--learning-sizes", default="250,500,1000,1500,2000")
    parser.add_argument("--skip-learning-curves", action="store_true")
    parser.add_argument(
        "--threshold", action="append", default=[],
        help="Failure threshold, e.g. k_eff<1.0 or max_ppf>1.5; repeat as needed.",
    )
    parser.add_argument("--seed", type=int, default=20260714)
    args = parser.parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["output_dir"])
    args.learning_sizes = [int(value) for value in args.learning_sizes.split(",") if value]
    return args


def main():
    args = parse_args()
    df, params = load_dataset(args.results_csv, outputs=args.outputs)
    df, design_manifest = _attach_design_metadata(df, args.design_file)
    sampling_config = _load_sampling_config(df, design_manifest)
    outputs = df.attrs["output_names"]
    thresholds = parse_thresholds(args.threshold)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    all_records = [[] for _ in range(6)]
    for output in outputs:
        records = validate_output(
            output, df, params, sampling_config, args.models, args, thresholds
        )
        for target, values in zip(all_records, records):
            target.extend(values)
    names = [
        "batch_holdout_metrics",
        "repeated_cv_metrics",
        "learning_curve_metrics",
        "model_stability_metrics",
        "sensitivity_stability",
        "reliability_stability",
    ]
    tables = {name: pd.DataFrame(records) for name, records in zip(names, all_records)}
    table_dir = args.output_dir / "tables"
    table_dir.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(table_dir / f"{name}.csv", index=False, float_format="%.8g")
    generated_plots = create_plots(args.output_dir, tables)
    summary = {
        "results_csv": str(args.results_csv.resolve()),
        "design_id": design_manifest["design_id"],
        "parameters": params,
        "outputs": outputs,
        "sampling_batch_counts": {
            str(key): int(value)
            for key, value in df["sampling_batch"].value_counts().items()
        },
        "generated_tables": {name: int(len(table)) for name, table in tables.items()},
        "generated_plots": [str(path.relative_to(args.output_dir)) for path in generated_plots],
    }
    (args.output_dir / "validation_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    write_report(args.output_dir, tables, args, generated_plots)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
