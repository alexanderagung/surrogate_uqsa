# Last updated: 2026-09-05 08:25:20 WIB

"""Utilitas evidence Morris dan kesesuaiannya dengan Sobol untuk publikasi."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
from scipy import stats


MORRIS_COLUMNS = ("parameter", "mu", "mu_star", "mu_star_conf", "sigma")
SOBOL_COLUMNS = ("parameter", "S1", "ST")


def _validate_columns(data: pd.DataFrame, required: Iterable[str], path: Path) -> None:
    missing = [name for name in required if name not in data.columns]
    if missing:
        raise ValueError(
            f"Kolom wajib tidak tersedia pada {path}: {', '.join(missing)}"
        )


def load_morris_collection(
    sa_dir: str | Path,
    outputs: Iterable[str],
    *,
    case: str | None = None,
    common_parameters: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Gabungkan file Morris dan tambahkan ranking/normalisasi yang aman."""
    sa_dir = Path(sa_dir)
    common = set(common_parameters) if common_parameters is not None else None
    frames: list[pd.DataFrame] = []
    for output in outputs:
        path = sa_dir / f"morris_{output}.csv"
        if not path.is_file():
            continue
        data = pd.read_csv(path)
        _validate_columns(data, MORRIS_COLUMNS, path)
        data = data.loc[:, list(MORRIS_COLUMNS)].copy()
        for name in MORRIS_COLUMNS[1:]:
            data[name] = pd.to_numeric(data[name], errors="coerce")
        if data["parameter"].duplicated().any():
            raise ValueError(f"Parameter Morris duplikat pada {path}")
        if data[list(MORRIS_COLUMNS[1:])].isna().any().any():
            raise ValueError(f"Nilai Morris nonnumerik/tidak finite pada {path}")
        if not np.isfinite(data[list(MORRIS_COLUMNS[1:])].to_numpy()).all():
            raise ValueError(f"Nilai Morris nonfinite pada {path}")
        data = data.sort_values("mu_star", ascending=False).reset_index(drop=True)
        data.insert(0, "rank_mu_star", np.arange(1, len(data) + 1))
        data.insert(0, "output", str(output))
        if case is not None:
            data.insert(0, "case", case)
        total = float(data["mu_star"].sum())
        data["mu_star_normalized"] = (
            data["mu_star"] / total if total > 0.0 else np.nan
        )
        data["sigma_over_mu_star"] = np.divide(
            data["sigma"],
            data["mu_star"],
            out=np.full(len(data), np.nan, dtype=float),
            where=data["mu_star"].to_numpy(float) > 0.0,
        )
        if common is not None:
            data["is_common_parameter"] = data["parameter"].isin(common)
            common_total = float(
                data.loc[data["is_common_parameter"], "mu_star"].sum()
            )
            data["mu_star_normalized_common"] = np.where(
                data["is_common_parameter"] & (common_total > 0.0),
                data["mu_star"] / common_total,
                np.nan,
            )
        frames.append(data)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def load_sobol_collection(
    sa_dir: str | Path,
    outputs: Iterable[str],
    *,
    case: str | None = None,
    common_parameters: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Gabungkan indeks Sobol GP untuk cross-check ranking Morris."""
    sa_dir = Path(sa_dir)
    common = set(common_parameters) if common_parameters is not None else None
    frames: list[pd.DataFrame] = []
    for output in outputs:
        path = sa_dir / f"sobol_{output}.csv"
        if not path.is_file():
            continue
        data = pd.read_csv(path)
        _validate_columns(data, SOBOL_COLUMNS, path)
        data = data.copy()
        data.insert(0, "output", str(output))
        if case is not None:
            data.insert(0, "case", case)
        if common is not None:
            data["is_common_parameter"] = data["parameter"].isin(common)
        frames.append(data)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def morris_sobol_agreement(
    morris: pd.DataFrame,
    sobol: pd.DataFrame,
    *,
    group_columns: Iterable[str] = (),
    common_only: bool = False,
    top_k: int = 3,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Hitung korelasi ranking dan top-k overlap antara mu-star dan ST."""
    if morris.empty or sobol.empty:
        return pd.DataFrame(), pd.DataFrame()
    group_columns = list(group_columns)
    keys = [*group_columns, "output", "parameter"]
    left_columns = [*keys, "mu_star", "mu_star_normalized"]
    if "mu_star_normalized_common" in morris:
        left_columns.append("mu_star_normalized_common")
    merged = morris[left_columns].merge(
        sobol[[*keys, "S1", "ST"]], on=keys, how="inner", validate="one_to_one"
    )
    if common_only and "is_common_parameter" in morris:
        common_keys = morris.loc[morris["is_common_parameter"], keys]
        merged = merged.merge(common_keys, on=keys, how="inner")
    if merged.empty:
        return pd.DataFrame(), merged

    records = []
    grouping = [*group_columns, "output"]
    grouper = grouping[0] if len(grouping) == 1 else grouping
    for values, data in merged.groupby(grouper, sort=False, dropna=False):
        if not isinstance(values, tuple):
            values = (values,)
        identity = dict(zip(grouping, values))
        n_parameters = len(data)
        effective_k = min(int(top_k), n_parameters)
        morris_top = data.nlargest(effective_k, "mu_star")["parameter"].tolist()
        sobol_top = data.nlargest(effective_k, "ST")["parameter"].tolist()
        intersection = set(morris_top) & set(sobol_top)
        union = set(morris_top) | set(sobol_top)
        if n_parameters >= 2:
            rho, p_value = stats.spearmanr(data["mu_star"], data["ST"])
        else:
            rho, p_value = np.nan, np.nan
        records.append(
            {
                **identity,
                "n_parameters": n_parameters,
                "spearman_rho_mu_star_vs_ST": rho,
                "spearman_p_value": p_value,
                "top_k": effective_k,
                "top_k_overlap_count": len(intersection),
                "top_k_jaccard": len(intersection) / len(union) if union else np.nan,
                "top_morris": "; ".join(morris_top),
                "top_sobol": "; ".join(sobol_top),
                "top_1_agrees": bool(morris_top and sobol_top and morris_top[0] == sobol_top[0]),
            }
        )
    return pd.DataFrame(records), merged
