# Last updated: 2026-09-11 21:36:56 WIB
"""Impor source campaign sebagai referensi immutable dengan review eksplisit."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .storage import assert_writable, digest, file_hash, inventory, stamp, write_json

SECTIONS = ("00_design", "01_openmc", "02_lhs_analysis", "03_surrogate",
            "04_validation", "05_uq", "06_sa")
UPSTREAM = {"02_lhs_analysis": ["01_openmc"], "03_surrogate": ["01_openmc"],
            "04_validation": ["00_design", "01_openmc"], "05_uq": ["03_surrogate"],
            "06_sa": ["01_openmc", "03_surrogate", "05_uq"]}


def import_campaign(source, destination, sections=SECTIONS):
    source, destination = Path(source).resolve(), Path(destination).absolute()
    if not source.is_dir() or source == destination.resolve():
        raise ValueError("Source tidak ada atau sama dengan destination")
    assert_writable(destination, recursive=False)
    destination.mkdir(parents=True, exist_ok=True)
    for section in sections:
        if section not in SECTIONS:
            raise ValueError(f"Section tidak boleh di-reuse: {section}")
        src, dst = source / section, destination / section
        if dst.is_symlink() and dst.resolve() == src.resolve():
            continue
        if dst.is_dir() and not dst.is_symlink():
            # Skeleton kosong boleh diganti link; file/symlink apa pun tetap dilindungi.
            children = list(dst.rglob('*'))
            if all(p.is_dir() and not p.is_symlink() for p in children):
                if not src.is_dir():
                    continue
                for child in sorted(children, key=lambda p: len(p.parts), reverse=True):
                    child.rmdir()
                dst.rmdir()
        if dst.exists() or dst.is_symlink():
            raise ValueError(f"Destination sudah ada, tidak ditimpa: {dst}")
        if src.is_dir():
            dst.symlink_to(src, target_is_directory=True)
    # Manifest source diarsipkan; manifest container memakai lokasi baru.
    manifest = source / "campaign_manifest.json"
    if manifest.is_file() and not (destination / manifest.name).exists():
        archived = destination / "09_logs/source_campaign_manifest.json"
        assert_writable(archived)
        archived.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(manifest, archived)
        metadata = json.loads(manifest.read_text())
        metadata.update(campaign_root=str(destination.resolve()), source_campaign_root=str(source),
                        imported_at=stamp(), origin="imported_existing_not_new_openmc")
        write_json(destination / manifest.name, metadata)
    record = destination / "09_logs" / "reuse_origin.json"
    if not record.exists():
        write_json(record, {"source": str(source), "imported_at": stamp(),
                           "sections": list(sections), "mode": "read_only_symlink"})


def audit_campaign(root):
    root = Path(root)
    approvals_path = root / "09_logs" / "reuse_approvals.json"
    approvals = json.loads(approvals_path.read_text()) if approvals_path.exists() else {}
    rows = {}
    for name in SECTIONS:
        path = root / name
        files = inventory(path)
        signature = digest(files)
        approval = approvals.get(name, {})
        status = "not_available" if not files else "needs_review"
        if files and approval.get("content_signature") == signature:
            status = "generated_current" if approval.get("kind") == "generated_current" else "reused_reviewed"
        elif approval:
            status = "changed_since_review"
        rows[name] = {"status": status, "linked": path.is_symlink(),
                      "content_signature": signature, "file_count": len(files),
                      "review": approval or None}
    for name, row in rows.items():
        prior = (row["review"] or {}).get("upstream_signatures", {})
        for parent in UPSTREAM.get(name, []):
            if prior.get(parent) and prior[parent] != rows[parent]["content_signature"]:
                row["status"] = "changed_since_review"
                row.setdefault("changed_inputs", []).append(parent)
    # Ketidaklengkapan desain tidak dibenarkan oleh keberadaan summary validasi.
    bundles = list((root / "00_design").glob("*.csv"))
    design_complete = any(p.with_suffix(".manifest.json").is_file() and
                          p.with_suffix(".validation.json").is_file() for p in bundles)
    checks = []
    design_ids = set()
    for bundle in bundles:
        try:
            manifest = json.loads(bundle.with_suffix(".manifest.json").read_text())
            ok = manifest.get("validated") and file_hash(bundle) == manifest.get("design_csv_sha256")
            checks.append({"section": "00_design", "check": bundle.name + " checksum", "status": "pass" if ok else "fail"})
            if ok:
                design_ids.add(manifest.get("design_id"))
        except (OSError, ValueError) as exc:
            checks.append({"section": "00_design", "check": bundle.name, "status": "fail", "reason": str(exc)})
    training = root / "03_surrogate/models/training_manifest.json"
    sampling = root / "01_openmc/results/sampling_config.json"
    if training.is_file() and sampling.is_file():
        try:
            trained_config = json.loads(training.read_text()).get("sampling_config")
            ok = trained_config == json.loads(sampling.read_text())
            checks.append({"section": "03_surrogate", "check": "training_vs_openmc_sampling_config", "status": "pass" if ok else "fail"})
        except ValueError as exc:
            checks.append({"section": "03_surrogate", "check": "training_manifest", "status": "fail", "reason": str(exc)})
    summary_path = root / "04_validation/validation_summary.json"
    if summary_path.is_file() and design_ids:
        try:
            ok = json.loads(summary_path.read_text()).get("design_id") in design_ids
            checks.append({"section": "04_validation", "check": "validation_design_id", "status": "pass" if ok else "fail"})
        except ValueError as exc:
            checks.append({"section": "04_validation", "check": "validation_summary", "status": "fail", "reason": str(exc)})
    for check in checks:
        if check["status"] == "fail":
            rows[check["section"]]["status"] = "incompatible_metadata"
    return {"created_at": stamp(), "sections": rows, "design_bundle_present": design_complete,
            "structural_checks": checks,
            "hdf5_content_verified": False,
            "interpretation": "Reviewed reuse is a content freeze plus explicit human review, not a new scientific validation or executed-source proof."}


def approve(root, sections, reviewer, reason):
    if not reviewer.strip() or len(reason.strip()) < 20:
        raise ValueError("Reviewer dan alasan substantif (minimal 20 karakter) diperlukan")
    root = Path(root)
    report = audit_campaign(root)
    path = root / "09_logs" / "reuse_approvals.json"
    records = json.loads(path.read_text()) if path.exists() else {}
    for name in sections:
        row = report["sections"][name]
        if not row["file_count"]:
            raise ValueError(f"Section kosong tidak dapat disetujui: {name}")
        if row["status"] == "incompatible_metadata":
            raise ValueError(f"Mismatch metadata pada {name}; perbaiki sumber yang dipilih, jangan override")
        if name == "00_design" and not report["design_bundle_present"]:
            raise ValueError("Design bundle tidak lengkap")
        records[name] = {"content_signature": row["content_signature"], "reviewer": reviewer,
                         "reason": reason, "reviewed_at": stamp(),
                         "upstream_signatures": {key: report["sections"][key]["content_signature"] for key in UPSTREAM.get(name, [])},
                         "scientific_compatibility": "user_reviewed_not_automatically_proven"}
    write_json(path, records)


def require_review(root, sections):
    report = audit_campaign(root)
    bad = [name for name in sections if report["sections"][name]["status"] not in {"reused_reviewed", "generated_current"}]
    if bad:
        raise ValueError("Reuse belum direview atau berubah: " + ", ".join(bad))
    return report
