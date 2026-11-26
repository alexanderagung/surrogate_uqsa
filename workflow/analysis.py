# Last updated: 2026-09-11 21:32:02 WIB
"""Engine analisis LHS/GP/PCE/UQ/SA dengan guard reuse."""
from __future__ import annotations

import json
import ast
import shlex
import subprocess
import sys
from pathlib import Path

from .stages import StageBuilder, PHASES, stage_config
from .config import PROJECT
from .reuse import require_review
from .storage import assert_writable, digest, inventory, stamp, write_json

SECTION = {"lhs": "02_lhs_analysis", "validation": "04_validation", "training": "03_surrogate",
           "uq_mean": "05_uq", "uq_gp": "05_uq", "morris": "06_sa", "sobol_gp": "06_sa",
           "sobol_pce": "06_sa", "extra_sa": "06_sa", "hsic": "06_sa", "report": "08_report"}


def stage_outputs(pipeline, case, stage):
    """Fingerprint hanya output stage, bukan seluruh folder bersama UQ/SA."""
    p = pipeline.paths(case)
    if stage in {'uq_mean', 'uq_gp'}:
        return inventory(p[stage])
    if stage in {'morris', 'sobol_gp', 'sobol_pce', 'extra_sa', 'hsic'}:
        prefixes = {'morris': ('morris_',), 'sobol_gp': ('sobol_',),
                    'sobol_pce': ('sobol_pce_',), 'extra_sa': ('rbd_fast_', 'delta_', 'pawn_', 'rsa_'),
                    'hsic': ('hsic_',)}[stage]
        return {k: v for k, v in inventory(p['sa']).items()
                if Path(k).name.startswith(prefixes)
                and not (stage == 'sobol_gp' and Path(k).name.startswith('sobol_pce_'))}
    return inventory(p['campaign'] / SECTION[stage])


def source_signature(stage):
    """Dokumentasi/komentar tidak membatalkan hasil fitting yang mahal."""
    entry = {"lhs": "surrogate/analyze_lhs.py", "validation": "surrogate/validate_augmentation.py",
             "training": "surrogate/train_surrogates.py", "uq_mean": "surrogate/run_uq_propagation.py",
             "uq_gp": "surrogate/run_uq_propagation.py", "morris": "surrogate/run_morris.py",
             "sobol_gp": "surrogate/run_sobol.py", "sobol_pce": "surrogate/run_sobol_pce.py",
             "extra_sa": "surrogate/run_extra_sa.py", "hsic": "surrogate/run_hsic.py",
             "report": "surrogate/visualize_results.py"}[stage]
    common = ["surrogate/config.py", "surrogate/data.py", "surrogate/fit_gp.py", "surrogate/fit_pce.py",
              "surrogate/calibration_diagnostics.py", "surrogate/uq_propagation.py"]
    if stage == "validation":
        common += ["sampling/design.py", "sampling/io.py"]
    if stage in {"uq_mean", "uq_gp", "report"}:
        common += ["surrogate/uq_manifest.py", "publication/quality_gates.py"]
    if stage in {"extra_sa", "hsic"}:
        common += ["surrogate/reuse_sample_sa.py", "surrogate/hsic_analysis.py"]
    trees = {}
    for name in [entry, *common]:
        tree = ast.parse((PROJECT / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    node.body = node.body[1:]
        trees[name] = ast.dump(tree, include_attributes=False)
    return digest(trees)


def analyze(config, cases, phase, resume=False, dry_run=False):
    pipeline = StageBuilder(PROJECT, config)
    results = []
    # Stage-major dipertahankan untuk analisis; reliability memakai engine case-major tersendiri.
    for stage in PHASES[phase]:
        for case in cases:
            root = PROJECT / config["campaigns"][case]["root"]
            section = SECTION[stage]
            record = {"case": case, "stage": stage}
            try:
                if stage == 'sobol_pce' and not config['analysis']['training']['with_pce']:
                    results.append({**record, 'status': 'not_requested'})
                    continue
                target = root / section
                if target.is_symlink():
                    require_review(root, [section])
                    record["status"] = "reused_reviewed"
                    print(f"[REUSE] {stage:12} {case}", flush=True)
                    results.append(record)
                    continue
                inputs = ["01_openmc"]
                if stage == "validation":
                    inputs.append("00_design")
                if stage in {"uq_mean", "uq_gp", "morris", "sobol_gp", "sobol_pce", "extra_sa", "hsic", "report"}:
                    inputs.append("03_surrogate")
                if stage in {"extra_sa", "hsic", "report"}:
                    inputs.append("05_uq")
                if stage == "report":
                    inputs += ["04_validation", "06_sa"]
                require_review(root, inputs)
                assert_writable(target)
                if stage == "uq_gp" and not pipeline.selected_mode_b_outputs(case):
                    record["status"] = "blocked_quality_no_eligible_outputs"
                    results.append(record)
                    continue
                commands = pipeline.commands(case, stage)
                evidence_inputs = inputs + (["07_reliability"] if stage == "report" else [])
                fingerprint = digest({"stage": stage, "config": stage_config(stage, pipeline.config),
                                      "inputs": {name: inventory(root / name) for name in evidence_inputs},
                                      "gate": json.loads((PROJECT / config["quality_config"]).read_text()) if stage in {"uq_gp", "report"} else None,
                                      "source": source_signature(stage)})
                marker = root / "09_logs/workflow" / f"{stage}.json"
                previous = json.loads(marker.read_text()) if marker.exists() else {}
                if resume and previous.get("fingerprint") == fingerprint and previous.get("status") == "complete" and previous.get("output_signature") == digest(stage_outputs(pipeline, case, stage)) and pipeline.evidence_passes(case, stage):
                    record["status"] = "skip_complete"
                elif dry_run:
                    for command in commands:
                        print("+ " + shlex.join(command), flush=True)
                    record["status"] = "planned_not_executed"
                else:
                    log = assert_writable(root / "09_logs/workflow" / f"{stage}.log")
                    log.parent.mkdir(parents=True, exist_ok=True)
                    with log.open("a") as stream:
                        for command in commands:
                            stream.write(f"\n{stamp()} + {shlex.join(command)}\n")
                            stream.flush()
                            print(f"[RUN] {case} {stage} -> {log}", flush=True)
                            completed = subprocess.run(command, cwd=PROJECT, stdout=stream, stderr=subprocess.STDOUT)
                            if completed.returncode:
                                raise RuntimeError(f"exit={completed.returncode}; baca {log}")
                    if not pipeline.evidence_passes(case, stage):
                        raise ValueError("Proses selesai tetapi bukti output tidak lengkap")
                    record.update(status="complete", fingerprint=fingerprint, output_signature=digest(stage_outputs(pipeline, case, stage)), completed_at=stamp())
                    write_json(marker, record)
                    # Receipt ini membuktikan eksekusi + isi, bukan persetujuan engineering.
                    approval_path = root / "09_logs/reuse_approvals.json"
                    approvals = json.loads(approval_path.read_text()) if approval_path.exists() else {}
                    approvals[section] = {"content_signature": digest(inventory(target)), "reviewer": "workflow",
                                          "reason": f"Generated by current {stage}; process exit and output evidence checked",
                                          "upstream_signatures": {key: digest(inventory(root / key)) for key in inputs},
                                          "kind": "generated_current", "reviewed_at": stamp()}
                    write_json(approval_path, approvals)
            except Exception as exc:
                record.update(status="blocked_or_failed", error=str(exc))
                print(f"[BLOCKED/FAILED] {case} {stage}: {exc}", flush=True)
                if not dry_run:
                    write_json(root / '09_logs/workflow' / f'{stage}.json', {**record, 'updated_at': stamp()})
            results.append(record)
    return results
