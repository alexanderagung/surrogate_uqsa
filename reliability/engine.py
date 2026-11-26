# Last updated: 2026-09-11 21:32:02 WIB
"""Reliability campaign dengan gate, cache prediksi, dan resume per metode."""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import numpy as np

from workflow.storage import assert_writable, digest, environment, file_hash, stamp, write_json
from .monte_carlo import event_summary, predict_batched

VERSION = "mc-first-1"


def load_model(root, output, case):
    """Joblib hanya dari sumber tepercaya; metadata dan peringatan versi diperiksa."""
    import joblib
    root = Path(root)
    manifest = json.loads((root / "03_surrogate/models/training_manifest.json").read_text())
    sampling = json.loads((root / "01_openmc/results/sampling_config.json").read_text())
    from surrogate.config import _normalize_config
    if _normalize_config(manifest.get("sampling_config", {})) != _normalize_config(sampling):
        raise ValueError("Sampling config training berbeda dari data OpenMC; perlu review")
    if sampling.get("poison_type") != case or output not in manifest.get("outputs", []):
        raise ValueError("Identitas campaign/output training tidak sesuai")
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=".*Trying to unpickle estimator.*")
        model = joblib.load(root / "03_surrogate/models" / f"gp_{output}.joblib")
    if model.output != output or list(model.param_names) != manifest["parameters"]:
        raise ValueError("Identitas model/urutan parameter tidak sesuai manifest")
    if not getattr(model, "input_config", None) or _normalize_config(model.input_config) != _normalize_config(sampling):
        raise ValueError("Input config tersimpan pada model tidak cocok; fallback legacy tidak diterima")
    return model


def quality(root, output, config_path):
    from publication.quality_gates import gp_quality_for_output
    from reliability.quality import _quality_snapshot
    config = json.loads(Path(config_path).read_text())
    return _quality_snapshot(gp_quality_for_output(Path(root) / "03_surrogate/cv", config, output))


def cached_predictions(model, root, output, settings):
    from surrogate.uq_propagation import sample_inputs
    from surrogate.config import model_sampling_config
    root = Path(root)
    signature = digest({"version": VERSION, "model": file_hash(root / "03_surrogate/models" / f"gp_{output}.joblib"),
                        "input_config": model_sampling_config(model), "n": settings["n_samples"], "seed": settings["seed"]})
    directory = assert_writable(root / "07_reliability" / "cache")
    path = directory / f"{output}_{signature}.npy"
    meta = path.with_suffix(".json")
    if path.exists() and meta.exists() and json.loads(meta.read_text()).get("sha256") == file_hash(path):
        y = np.load(path, allow_pickle=False)
        if y.shape == (settings["n_samples"],) and np.isfinite(y).all():
            return y, signature
    x = sample_inputs(model.param_names, settings["n_samples"], seed=settings["seed"], sampling_config=model_sampling_config(model))
    y = predict_batched(model, x, settings["batch_size"])
    directory.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with temporary.open("wb") as stream:
        np.save(stream, y, allow_pickle=False)
    temporary.replace(path)
    write_json(meta, {"sha256": file_hash(path), "signature": signature, "created_at": stamp()})
    return y, signature


def run_criterion(root, case, criterion, settings, quality_config, resume=False):
    root = Path(root)
    output = criterion["output"]
    destination = assert_writable(root / "07_reliability")
    path = destination / f"reliability_{output}.json"
    # Bukti data/model/CV dipakai untuk membatalkan resume jika berubah.
    from workflow.storage import inventory
    model_signature = digest(inventory(root / "03_surrogate"))
    sampling_signature = file_hash(root / "01_openmc/results/sampling_config.json")
    fingerprint = digest({"version": VERSION, "settings": settings, "criterion": criterion,
                          "quality_config": json.loads(Path(quality_config).read_text()),
                          "models": inventory(root / "03_surrogate"),
                          "sampling": file_hash(root / "01_openmc/results/sampling_config.json")})
    previous = json.loads(path.read_text()) if resume and path.exists() else {}
    if previous.get("fingerprint") != fingerprint:
        previous = {}
    result = {"schema_version": 3, "engine": VERSION, "case": case, **criterion,
              "fingerprint": fingerprint, "created_at": stamp(), "environment": environment(),
              "execution_status": "running", "methods": previous.get("methods", {}),
              "analysis_settings": settings,
              "model_evidence_signature": model_signature, "sampling_signature": sampling_signature,
              "quality_config_path": str(Path(quality_config).resolve()),
              "quality_config_sha256": file_hash(quality_config),
              "scope": "BOL design screening, conditional on a fixed GP mean; not regulatory certification or SDM."}
    write_json(path, result)
    try:
        q = quality(root, output, quality_config)
        result["surrogate_quality_preflight"] = {"quality": q, "global_gate_passed": bool(q["global_reliability_eligible"]), "override_used": False}
        if not q["global_reliability_eligible"]:
            result.update(execution_status="blocked_quality", reason=q["gate_reason"])
            write_json(path, result)
            return result
        model = load_model(root, output, case)
        y, signature = cached_predictions(model, root, output, settings)
        result["prediction_signature"] = signature
        result["mc"] = event_summary(y, criterion["threshold"], criterion["direction"], settings["confidence"],
                                     settings.get("max_interval_width"), criterion.get("target_pf"))
        result["methods"]["mc"] = {"status": "complete"}
        write_json(path, result)
        from .solvers import safely_run
        for name in ("form", "sorm", "subset"):
            if name not in settings["methods"]:
                item = {"status": "not_requested"}
            elif settings.get("supplementary_policy", "mixed_only") == "mixed_only" and result["mc"]["event_status"] != "mixed_observed":
                item = {"status": "not_attempted", "reason": "Zero/all observed in preliminary MC; boundary existence remains unknown."}
            elif previous.get("methods", {}).get(name, {}).get("status") == "complete":
                item = previous["methods"][name]
            else:
                item = safely_run(name, model, criterion, settings, settings["seed"])
            result["methods"][name] = item
            write_json(path, result)
        result["execution_status"] = "partial" if any(v["status"] == "failed" for v in result["methods"].values()) else "complete"
        # Field kompatibilitas tidak menyatakan konvergensi bila metode tidak dijalankan.
        result["form_sorm_converged"] = all(result["methods"][n]["status"] == "complete" for n in ("form", "sorm"))
        result["pf_form"] = result["methods"]["form"].get("pf")
        result["pf_subset_sampling"] = result["methods"]["subset"].get("pf")
    except Exception as exc:
        result.update(execution_status="failed", error_type=type(exc).__name__, error=str(exc))
    write_json(path, result)
    return result
