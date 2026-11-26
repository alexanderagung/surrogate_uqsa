# Last updated: 2026-09-05 10:15:00 WIB

"""Utilitas SA tambahan untuk tabel dan diagnostik publikasi.

Nilai asli tidak disamakan antar-metode. Perbandingan lintas-metode memakai
ranking persentil, sedangkan perbandingan raw--surrogate memakai ranking
parameter dalam metode dan QoI yang sama.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
from scipy import stats


EXTRA_METHODS = ("delta", "pawn", "rbd_fast", "rsa", "hsic")
METHOD_LABELS = {
    "delta": "Borgonovo delta",
    "pawn": "PAWN",
    "rbd_fast": "RBD-FAST",
    "rsa": "RSA",
    "hsic": "HSIC",
}
METHOD_ROLES = {
    "delta": "moment-independent distributional sensitivity",
    "pawn": "moment-independent CDF sensitivity",
    "rbd_fast": "first-order variance-based cross-check",
    "rsa": "regional/tail sensitivity",
    "hsic": "dependence-based sensitivity",
}


def _require(data: pd.DataFrame, columns: Iterable[str], path: Path) -> None:
    missing = [column for column in columns if column not in data.columns]
    if missing:
        raise ValueError(
            f"Kolom wajib tidak tersedia pada {path}: {', '.join(missing)}"
        )


def _method_summary(path: Path, method: str) -> pd.DataFrame:
    """Ubah satu file metode menjadi satu baris per parameter."""
    data = pd.read_csv(path)
    _require(data, ("parameter",), path)
    if method == "delta":
        _require(data, ("delta", "delta_conf", "S1", "S1_conf"), path)
        result = data.copy()
        result["score"] = pd.to_numeric(result["delta"], errors="coerce")
        result["score_uncertainty"] = pd.to_numeric(
            result["delta_conf"], errors="coerce"
        )
        result["score_lower"] = result["score"] - result["score_uncertainty"]
        result["score_upper"] = result["score"] + result["score_uncertainty"]
        result["auxiliary_metric"] = "S1"
        result["auxiliary_value"] = pd.to_numeric(result["S1"], errors="coerce")
        result["p_value"] = np.nan
        definition = "Borgonovo delta"
    elif method == "pawn":
        required = (
            "PAWN_median", "PAWN_mean", "PAWN_min", "PAWN_max", "PAWN_CV"
        )
        _require(data, required, path)
        result = data.copy()
        result["score"] = pd.to_numeric(result["PAWN_median"], errors="coerce")
        result["score_uncertainty"] = np.nan
        result["score_lower"] = pd.to_numeric(result["PAWN_min"], errors="coerce")
        result["score_upper"] = pd.to_numeric(result["PAWN_max"], errors="coerce")
        result["auxiliary_metric"] = "PAWN_CV"
        result["auxiliary_value"] = pd.to_numeric(result["PAWN_CV"], errors="coerce")
        result["p_value"] = np.nan
        definition = "median conditional-unconditional CDF distance"
    elif method == "rbd_fast":
        _require(data, ("S1", "S1_conf"), path)
        result = data.copy()
        result["score"] = pd.to_numeric(result["S1"], errors="coerce")
        result["score_uncertainty"] = pd.to_numeric(
            result["S1_conf"], errors="coerce"
        )
        result["score_lower"] = result["score"] - result["score_uncertainty"]
        result["score_upper"] = result["score"] + result["score_uncertainty"]
        result["auxiliary_metric"] = None
        result["auxiliary_value"] = np.nan
        result["p_value"] = np.nan
        definition = "RBD-FAST first-order index"
    elif method == "rsa":
        _require(data, ("y_percentile_bin_start", "CvM"), path)
        data = data.copy()
        data["CvM"] = pd.to_numeric(data["CvM"], errors="coerce")
        result = (
            data.groupby("parameter", as_index=False)
            .agg(
                score=("CvM", "max"),
                auxiliary_value=("CvM", "mean"),
                rsa_peak_percentile=(
                    "CvM",
                    lambda values: data.loc[values.idxmax(), "y_percentile_bin_start"],
                ),
            )
        )
        result["score_uncertainty"] = np.nan
        result["score_lower"] = np.nan
        result["score_upper"] = np.nan
        result["auxiliary_metric"] = "mean_CvM"
        result["p_value"] = np.nan
        definition = "maximum regional Cramer-von Mises statistic"
    elif method == "hsic":
        _require(data, ("R2_HSIC", "HSIC", "p_value_asymptotic"), path)
        result = data.copy()
        result["score"] = pd.to_numeric(result["R2_HSIC"], errors="coerce")
        result["score_uncertainty"] = np.nan
        result["score_lower"] = np.nan
        result["score_upper"] = np.nan
        result["auxiliary_metric"] = "HSIC"
        result["auxiliary_value"] = pd.to_numeric(result["HSIC"], errors="coerce")
        result["p_value"] = pd.to_numeric(
            result["p_value_asymptotic"], errors="coerce"
        )
        definition = "normalized R2-HSIC"
    else:
        raise ValueError(f"Metode SA tambahan tidak dikenal: {method}")

    if result["parameter"].duplicated().any():
        raise ValueError(f"Parameter duplikat pada ringkasan {path}")
    if result["score"].isna().any() or not np.isfinite(result["score"]).all():
        raise ValueError(f"Score SA nonnumerik/tidak finite pada {path}")
    result["score_definition"] = definition
    return result


def load_extra_sa_collection(
    sa_dir: str | Path,
    outputs: Iterable[str],
    *,
    case: str | None = None,
    common_parameters: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Gabungkan lima metode dan dua sumber menjadi tabel terstandardisasi."""
    sa_dir = Path(sa_dir)
    common = set(common_parameters) if common_parameters is not None else None
    frames: list[pd.DataFrame] = []
    for output in outputs:
        for method in EXTRA_METHODS:
            for source in ("raw", "surrogate"):
                path = sa_dir / f"{method}_{source}_{output}.csv"
                if not path.is_file():
                    continue
                data = _method_summary(path, method)
                data.insert(0, "source_file", path.name)
                data.insert(0, "method_role", METHOD_ROLES[method])
                data.insert(0, "method_label", METHOD_LABELS[method])
                data.insert(0, "method", method)
                data.insert(0, "source", source)
                data.insert(0, "output", str(output))
                if case is not None:
                    data.insert(0, "case", case)
                data = data.sort_values("score", ascending=False).reset_index(drop=True)
                data["rank"] = np.arange(1, len(data) + 1)
                data["rank_score"] = (
                    1.0
                    if len(data) == 1
                    else 1.0 - (data["rank"] - 1) / (len(data) - 1)
                )
                if common is not None:
                    data["is_common_parameter"] = data["parameter"].isin(common)
                    selected = data["is_common_parameter"]
                    common_count = int(selected.sum())
                    common_rank = data.loc[selected, "score"].rank(
                        method="min", ascending=False
                    )
                    data["rank_score_common"] = np.nan
                    data.loc[selected, "rank_score_common"] = (
                        1.0
                        if common_count == 1
                        else 1.0 - (common_rank - 1) / (common_count - 1)
                    )
                frames.append(data)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def raw_surrogate_agreement(
    data: pd.DataFrame,
    *,
    group_columns: Iterable[str] = (),
    common_only: bool = False,
    top_k: int = 3,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Bandingkan ranking raw OpenMC dan surrogate untuk metode yang sama."""
    if data.empty:
        return pd.DataFrame(), pd.DataFrame()
    selected = data.copy()
    if common_only and "is_common_parameter" in selected:
        selected = selected.loc[selected["is_common_parameter"]].copy()
    groups = [*group_columns, "output", "method"]
    keys = [*groups, "parameter"]
    raw = selected.loc[selected["source"] == "raw", [*keys, "score"]].rename(
        columns={"score": "raw_score"}
    )
    surrogate = selected.loc[
        selected["source"] == "surrogate", [*keys, "score"]
    ].rename(columns={"score": "surrogate_score"})
    merged = raw.merge(surrogate, on=keys, how="inner", validate="one_to_one")
    records: list[dict] = []
    grouper = groups[0] if len(groups) == 1 else groups
    for identity, rows in merged.groupby(grouper, sort=False, dropna=False):
        if not isinstance(identity, tuple):
            identity = (identity,)
        record = dict(zip(groups, identity))
        count = len(rows)
        k = min(int(top_k), count)
        raw_top = rows.nlargest(k, "raw_score")["parameter"].tolist()
        surrogate_top = rows.nlargest(k, "surrogate_score")["parameter"].tolist()
        intersection = set(raw_top) & set(surrogate_top)
        union = set(raw_top) | set(surrogate_top)
        rho, p_value = (
            stats.spearmanr(rows["raw_score"], rows["surrogate_score"])
            if count >= 2
            else (np.nan, np.nan)
        )
        records.append(
            {
                **record,
                "method_label": METHOD_LABELS[record["method"]],
                "n_parameters": count,
                "spearman_rho_raw_vs_surrogate": rho,
                "spearman_p_value": p_value,
                "top_k": k,
                "top_k_overlap_count": len(intersection),
                "top_k_jaccard": len(intersection) / len(union) if union else np.nan,
                "top_raw": "; ".join(raw_top),
                "top_surrogate": "; ".join(surrogate_top),
                "top_1_agrees": bool(
                    raw_top and surrogate_top and raw_top[0] == surrogate_top[0]
                ),
            }
        )
    return pd.DataFrame(records), merged


def method_consensus(
    data: pd.DataFrame,
    *,
    source: str = "surrogate",
    group_columns: Iterable[str] = (),
    common_only: bool = False,
) -> pd.DataFrame:
    """Hitung konsensus ranking, bukan rata-rata indeks yang berlainan skala."""
    if data.empty:
        return pd.DataFrame()
    selected = data.loc[data["source"] == source].copy()
    score_column = "rank_score"
    if common_only and "is_common_parameter" in selected:
        selected = selected.loc[selected["is_common_parameter"]].copy()
        score_column = "rank_score_common"
    groups = [*group_columns, "output", "parameter"]
    consensus = (
        selected.groupby(groups, as_index=False)
        .agg(
            consensus_rank_score=(score_column, "mean"),
            method_count=("method", "nunique"),
            methods=("method", lambda values: "; ".join(sorted(set(values)))),
        )
    )
    rank_groups = [*group_columns, "output"]
    consensus["consensus_rank"] = consensus.groupby(rank_groups)[
        "consensus_rank_score"
    ].rank(method="min", ascending=False)
    return consensus.sort_values([*rank_groups, "consensus_rank"]).reset_index(drop=True)
