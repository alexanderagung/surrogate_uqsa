# Last updated: 2026-07-14 09:15:39 WIB

"""Load and prepare lhs_sensitivity_results.csv for surrogate training."""

from pathlib import Path

import numpy as np
import pandas as pd

from .config import (
    COMMON_PARAM_NAMES,
    MAX_HOT_CHANNEL_REL_ERR_PERCENT,
    MAX_KEFF_STD_FOR_SURROGATE,
    MIN_ACTIVE_HISTORIES_FOR_SURROGATE,
    NOISE_COLUMNS,
    OUTPUT_NAMES,
    PARAM_NAMES,
    legacy_sampling_config,
    load_sampling_config,
)


POWER_SHAPE_OUTPUTS = {
    "max_ppf",
    "pin_ppf",
    "axial_ppf",
    "total_ppf_fq",
    "kappa_fission_axial_ppf",
    "heating_local_axial_ppf",
    "direct_hot_channel_fq",
}


def preferred_results_csv(runs_dir):
    """Choose the result CSV with the broadest iteration coverage, then mtime."""
    runs_dir = Path(runs_dir)
    raw = runs_dir / "lhs_sensitivity_results.csv"
    post = runs_dir / "lhs_sensitivity_results_postprocessed.csv"
    if post.is_file() and raw.is_file():
        raw_iterations = set(pd.read_csv(raw, usecols=["iteration"])["iteration"])
        post_iterations = set(pd.read_csv(post, usecols=["iteration"])["iteration"])
        if raw_iterations != post_iterations:
            chosen = post if len(post_iterations) > len(raw_iterations) else raw
            print(
                "[PERINGATAN] Raw/postprocessed CSV memiliki cakupan iteration berbeda; "
                f"memilih {chosen} dengan cakupan lebih luas."
            )
            return chosen
        return post if post.stat().st_mtime >= raw.stat().st_mtime else raw
    if post.is_file():
        return post
    return raw


def assess_dataset_quality(df, outputs):
    """Return blocking statistical-quality issues for requested QoI.

    Thresholds are intentionally permissive and are guards against using a
    smoke-test OpenMC run as a scientific surrogate dataset. They are not a
    substitute for convergence studies.
    """
    outputs = set(outputs)
    issues = []

    if "active_histories" in df.columns:
        histories = pd.to_numeric(df["active_histories"], errors="coerce")
        median_histories = float(histories.median())
        if (
            np.isfinite(median_histories)
            and median_histories < MIN_ACTIVE_HISTORIES_FOR_SURROGATE
        ):
            issues.append(
                f"median active histories={median_histories:,.0f} "
                f"(<{MIN_ACTIVE_HISTORIES_FOR_SURROGATE:,})"
            )

    if "k_eff" in outputs and {"k_eff", "k_eff_std"}.issubset(df.columns):
        std = pd.to_numeric(df["k_eff_std"], errors="coerce")
        median_std = float(std.median())
        if np.isfinite(median_std) and median_std > MAX_KEFF_STD_FOR_SURROGATE:
            issues.append(
                f"median k_eff_std={median_std:.5f} "
                f"(>{MAX_KEFF_STD_FOR_SURROGATE:.5f})"
            )

    if outputs & POWER_SHAPE_OUTPUTS and "hot_channel_rel_err_percent" in df.columns:
        hot = pd.to_numeric(df["hot_channel_rel_err_percent"], errors="coerce")
        median_hot = float(hot.median())
        if (
            np.isfinite(median_hot)
            and median_hot > MAX_HOT_CHANNEL_REL_ERR_PERCENT
        ):
            issues.append(
                f"median relative error hot-channel={median_hot:.2f}% "
                f"(>{MAX_HOT_CHANNEL_REL_ERR_PERCENT:.1f}%); "
                "tally spasial terlalu jarang terisi untuk QoI power/PPF"
            )

    if "leakage_total_per_source" in outputs and "leakage_total_per_source" in df.columns:
        leakage = pd.to_numeric(df["leakage_total_per_source"], errors="coerce")
        zero_fraction = float((leakage.fillna(0.0) <= 0.0).mean())
        if zero_fraction > 0.05:
            issues.append(
                f"leakage nol/tidak valid pada {zero_fraction:.1%} sampel (>5%)"
            )

    if "radial_leakage_fraction" in outputs and "radial_leakage_fraction" in df.columns:
        radial = pd.to_numeric(df["radial_leakage_fraction"], errors="coerce")
        missing_fraction = float(radial.isna().mean())
        if missing_fraction > 0.05:
            issues.append(
                f"radial_leakage_fraction hilang pada {missing_fraction:.1%} sampel (>5%)"
            )

    return issues


def detect_param_columns(df, sampling_config=None):
    """Select only parameters declared by this dataset's sampling design."""
    names = list(
        sampling_config["parameter_names"]
        if sampling_config is not None
        else PARAM_NAMES
    )
    missing = [name for name in names if name not in df.columns]
    if missing:
        raise KeyError(
            f"Kolom parameter dari sampling_config tidak ditemukan di CSV: {missing}"
        )

    invalid = []
    constant = []
    for name in names:
        values = pd.to_numeric(df[name], errors="coerce")
        if values.notna().sum() == 0:
            invalid.append(name)
        elif values.dropna().nunique() < 2:
            constant.append(name)
    if invalid:
        raise ValueError(f"Parameter sampling seluruhnya NaN/tidak numerik: {invalid}")
    if constant:
        raise ValueError(
            f"Parameter yang dinyatakan bervariasi ternyata konstan: {constant}"
        )
    return names


def detect_output_columns(df, requested=None):
    """Return configured physical QoI that are present in ``df``.

    Extended tallies are absent from statepoints/CSV files produced before
    the reactor-physics update.  Missing extended outputs are therefore
    skipped by default, while an explicitly requested missing output is an
    error rather than a silent fallback.
    """
    candidates = list(requested) if requested is not None else OUTPUT_NAMES
    unknown = [name for name in candidates if name not in OUTPUT_NAMES]
    if unknown:
        raise KeyError(f"Output tidak dikenal: {unknown}. Pilihan: {OUTPUT_NAMES}")

    valid_counts = {
        name: int(
            np.isfinite(pd.to_numeric(df[name], errors="coerce").to_numpy(dtype=float)).sum()
        )
        for name in candidates
        if name in df.columns
    }
    present = [name for name in candidates if valid_counts.get(name, 0) >= 2]
    missing = [name for name in candidates if name not in present]
    if requested is not None and missing:
        details = {name: valid_counts.get(name, 0) for name in missing}
        raise KeyError(
            f"Output yang diminta tidak ada atau memiliki <2 sampel valid: {details}"
        )
    if requested is None and missing:
        print(
            f"[INFO] QoI belum tersedia di CSV dan dilewati: {missing}. "
            "Ini normal untuk statepoint/CSV lama."
        )
    if not present:
        raise KeyError(
            f"Tidak ada QoI surrogate yang ditemukan. Pilihan konfigurasi: {OUTPUT_NAMES}; "
            f"kolom CSV: {list(df.columns)}"
        )
    return present


def load_dataset(csv_path, outputs=None):
    csv_path = Path(csv_path)
    df = pd.read_csv(csv_path)

    if "iteration" in df.columns and df["iteration"].duplicated().any():
        raise ValueError("Dataset memiliki iteration duplikat")

    sampling_config = load_sampling_config(csv_path)
    if sampling_config is None:
        # Backward compatibility: old gadolinia CSV files used the specific
        # name gd_concentration and did not carry sampling_config.json.
        if "poison_concentration" not in df.columns:
            for legacy_column in ("gd_concentration", "erbia_concentration"):
                if legacy_column in df.columns:
                    candidate = pd.to_numeric(df[legacy_column], errors="coerce")
                    if candidate.notna().any():
                        df["poison_concentration"] = candidate
                        break
        poison_type = None
        for type_column in ("poison_type", "reactor_type", "burnable_poison"):
            if type_column in df.columns:
                values = df[type_column].dropna().astype(str).str.lower().unique()
                if len(values) == 1 and values[0] in ("none", "gadolinia", "erbia"):
                    poison_type = values[0]
                    break
        legacy_names = [name for name in COMMON_PARAM_NAMES if name in df.columns]
        poison = (
            pd.to_numeric(df["poison_concentration"], errors="coerce")
            if "poison_concentration" in df.columns else None
        )
        if poison is not None and poison.notna().sum() > 0 and poison.nunique() > 1:
            legacy_names.append("poison_concentration")
        if poison_type is None:
            poison_type = "gadolinia" if "poison_concentration" in legacy_names else "none"
        poison_nominal = float(poison.median()) if poison is not None and poison.notna().any() else None
        sampling_config = legacy_sampling_config(
            legacy_names or None,
            poison_type=poison_type,
            poison_nominal=poison_nominal,
        )
        print(
            "[PERINGATAN] sampling_config.json tidak ditemukan; memakai "
            f"fallback distribusi lama untuk poison_type={poison_type}."
        )

    if "status" in df.columns:
        df = df[df["status"].astype(str).str.lower() == "success"].copy()

    if "active_histories" in df.columns:
        histories = pd.to_numeric(df["active_histories"], errors="coerce")
        counts = histories.dropna().astype(int).value_counts()
        if len(counts) > 1:
            summary = {int(value): int(count) for value, count in counts.items()}
            print(
                "[PERINGATAN] Dataset mencampur run statistics yang berbeda "
                f"(active_histories: {summary}). Periksa apakah ini disengaja."
            )

    params = detect_param_columns(df, sampling_config=sampling_config)
    available_outputs = detect_output_columns(df, requested=outputs)

    # Coerce every available output, but only require finite input parameters
    # here. Missing QoI rows are filtered independently by get_xy(), allowing
    # a mixed CSV of old and new statepoints without discarding valid legacy
    # samples from the legacy-output surrogates.
    noise_columns = [
        column
        for column in NOISE_COLUMNS.values()
        if column is not None and column in df.columns
    ]
    needed = params + available_outputs + noise_columns
    df[needed] = df[needed].apply(pd.to_numeric, errors="coerce")
    df = df.dropna(subset=params).reset_index(drop=True)
    if df.duplicated(subset=params).any():
        raise ValueError("Dataset memiliki tuple parameter fisik duplikat")
    df.attrs["output_names"] = available_outputs
    df.attrs["sampling_config"] = sampling_config
    df.attrs["sampling_batch_counts"] = (
        {str(key): int(value) for key, value in df["sampling_batch"].value_counts().items()}
        if "sampling_batch" in df.columns else {}
    )
    return df, params


def get_xy(df, output, param_names, noise_col=None):
    if output not in df.columns:
        raise KeyError(f"Kolom output {output!r} tidak ditemukan dalam dataset.")

    X_all = df[param_names].to_numpy(dtype=float)
    y_all = df[output].to_numpy(dtype=float)
    valid = np.isfinite(X_all).all(axis=1) & np.isfinite(y_all)

    noise = None
    if noise_col is not None and noise_col in df.columns:
        noise_all = df[noise_col].to_numpy(dtype=float)
        valid &= np.isfinite(noise_all) & (noise_all >= 0.0)
        noise = noise_all[valid]

    X = X_all[valid]
    y = y_all[valid]
    if len(y) < 2:
        raise ValueError(
            f"QoI {output!r} hanya memiliki {len(y)} sampel valid; "
            "minimal dua diperlukan untuk surrogate."
        )
    return X, y, noise


def get_xy_with_metadata(
    df,
    output,
    param_names,
    noise_col=None,
    metadata_columns=("iteration", "sampling_batch", "design_id"),
):
    """Return X/y/noise plus row-aligned campaign metadata."""
    if output not in df.columns:
        raise KeyError(f"Kolom output {output!r} tidak ditemukan dalam dataset.")
    X_all = df[param_names].to_numpy(dtype=float)
    y_all = df[output].to_numpy(dtype=float)
    valid = np.isfinite(X_all).all(axis=1) & np.isfinite(y_all)
    noise = None
    if noise_col is not None and noise_col in df.columns:
        noise_all = df[noise_col].to_numpy(dtype=float)
        valid &= np.isfinite(noise_all) & (noise_all >= 0.0)
        noise = noise_all[valid]
    columns = [name for name in metadata_columns if name in df.columns]
    metadata = df.loc[valid, columns].reset_index(drop=True)
    return X_all[valid], y_all[valid], noise, metadata
