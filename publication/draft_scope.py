# Last updated: 2026-09-11 17:48:00 WIB

"""Kebijakan inclusion draft yang terpisah dari quality gate inferensial."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd


DEFAULT_PRIORITY_QOI = (
    "k_eff",
    "max_ppf",
    "pin_ppf",
    "axial_ppf",
    "total_ppf_fq",
)


def publication_stage(config: dict) -> str:
    return str(config.get("publication_scope", {}).get("stage", "final")).lower()


def priority_qoi(config: dict) -> list[str]:
    values = config.get("publication_scope", {}).get(
        "priority_qoi", DEFAULT_PRIORITY_QOI
    )
    return list(dict.fromkeys(str(value) for value in values))


def annotate_quality_scope(
    quality: pd.DataFrame,
    config: dict,
    *,
    include_conditional: bool = False,
) -> pd.DataFrame:
    """Tambahkan status draft tanpa mengubah publication_status asli."""
    result = quality.copy()
    priorities = set(priority_qoi(config))
    is_draft = publication_stage(config) == "draft"
    include_priority = bool(
        config.get("publication_scope", {}).get(
            "include_priority_qoi_even_if_not_accepted", True
        )
    )
    accepted = result["publication_status"].eq("accepted")
    conditional = result["publication_status"].eq("conditional")
    result["priority_qoi"] = result["output"].isin(priorities)
    result["inference_eligible"] = accepted
    result["draft_included"] = accepted | (include_conditional & conditional)
    if is_draft and include_priority:
        result["draft_included"] |= result["priority_qoi"]
    result["provisional"] = result["draft_included"] & ~result["inference_eligible"]
    result["improvement_required"] = result["priority_qoi"] & ~accepted
    result["publication_scope"] = result.apply(
        lambda row: (
            "inference_eligible"
            if row["inference_eligible"]
            else "provisional_priority_qoi"
            if row["draft_included"] and row["priority_qoi"]
            else "provisional_conditional_qoi"
            if row["draft_included"]
            else "excluded_by_quality_gate"
        ),
        axis=1,
    )
    return result


def common_draft_outputs(
    qualities: Iterable[pd.DataFrame],
    config: dict,
    requested: Iterable[str] | None = None,
) -> list[str]:
    """Ambil irisan output draft yang tersedia pada seluruh campaign."""
    qualities = list(qualities)
    if not qualities:
        return []
    available = [set(frame.loc[frame["draft_included"], "output"]) for frame in qualities]
    outputs = set.intersection(*available)
    if requested is not None:
        requested = list(requested)
        missing = [name for name in requested if name not in outputs]
        if missing:
            raise ValueError(
                "QoI tidak tersedia dalam scope draft seluruh campaign: "
                + ", ".join(missing)
            )
        return requested
    priority_order = priority_qoi(config)
    ordered = [name for name in priority_order if name in outputs]
    ordered.extend(sorted(outputs - set(ordered)))
    return ordered


def common_inference_outputs(qualities: Iterable[pd.DataFrame]) -> list[str]:
    qualities = list(qualities)
    if not qualities:
        return []
    accepted = [
        set(frame.loc[frame["inference_eligible"], "output"])
        for frame in qualities
    ]
    return sorted(set.intersection(*accepted))


def provisional_priority_outputs(
    qualities: Iterable[pd.DataFrame],
    outputs: Iterable[str],
) -> list[str]:
    """QoI prioritas yang belum accepted pada sedikitnya satu campaign."""
    qualities = list(qualities)
    result = []
    for output in outputs:
        rows = [frame.loc[frame["output"] == output] for frame in qualities]
        if any(
            not row.empty
            and bool(row.iloc[0]["priority_qoi"])
            and not bool(row.iloc[0]["inference_eligible"])
            for row in rows
        ):
            result.append(output)
    return result


def provisional_outputs(
    qualities: Iterable[pd.DataFrame],
    outputs: Iterable[str],
) -> list[str]:
    """Output terpilih yang provisional pada sedikitnya satu campaign."""
    qualities = list(qualities)
    result = []
    for output in outputs:
        rows = [frame.loc[frame["output"] == output] for frame in qualities]
        if any(not row.empty and bool(row.iloc[0]["provisional"]) for row in rows):
            result.append(output)
    return result


def label_provisional_outputs(
    config: dict,
    outputs: Iterable[str],
) -> dict:
    """Salin konfigurasi dan beri penanda pada judul plot provisional."""
    copied = {
        **config,
        "labels": dict(config.get("labels", {})),
    }
    for output in outputs:
        base = copied["labels"].get(output, output.replace("_", " ").title())
        copied["labels"][output] = f"{base}\n[PROVISIONAL DRAFT]"
    return copied


def attach_output_scope(
    data: pd.DataFrame,
    *,
    inference_outputs: Iterable[str],
    provisional_outputs: Iterable[str],
) -> pd.DataFrame:
    """Tambahkan status scope pada tabel komparatif berbasis kolom output."""
    if data.empty or "output" not in data:
        return data
    result = data.copy()
    inference = set(inference_outputs)
    provisional = set(provisional_outputs)
    result["inference_eligible"] = result["output"].isin(inference)
    result["provisional"] = result["output"].isin(provisional)
    result["publication_scope"] = np.where(
        result["inference_eligible"],
        "inference_eligible",
        np.where(
            result["provisional"],
            "provisional_priority_qoi",
            "draft_supporting_qoi",
        ),
    )
    return result
