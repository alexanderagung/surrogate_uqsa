# Last updated: 2026-09-11 21:32:02 WIB
"""Satu CLI untuk source-only fork, audit reuse, analisis, dan publikasi."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import PROJECT, TAGS, initialize, load
from .reuse import SECTIONS, approve, audit_campaign, import_campaign, require_review
from .storage import assert_writable, stamp, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(PROJECT / "config/campaigns.json"))
    parser.add_argument("--cases", action="append", choices=list(TAGS), help="Ulangi opsi untuk beberapa case; default semua case config")
    subs = parser.add_subparsers(dest="command", required=True)
    init = subs.add_parser("init")
    init.add_argument("--source-root", type=Path, help="Folder campaign_results existing, bukan root project")
    design = subs.add_parser('design')
    design.add_argument('--mode', choices=('direct-sliced', 'augment'), default='direct-sliced')
    design.add_argument('--total-samples', type=int, required=True)
    design.add_argument('--slices', type=int, default=2)
    design.add_argument('--seed', type=int, default=54321)
    design.add_argument('--base-seed', type=int, default=54321)
    design.add_argument('--base-results', type=Path)
    design.add_argument('--dry-run', action='store_true')
    run = subs.add_parser('run-openmc')
    run.add_argument('--start', type=int)
    run.add_argument('--stop', type=int)
    run.add_argument('--slice-id')
    run.add_argument('--cross-sections', type=Path)
    run.add_argument('--resume', action='store_true')
    run.add_argument('--dry-run', action='store_true')
    check = subs.add_parser('check-openmc')
    check.add_argument('--level', choices=('basic', 'deep'), default='basic')
    check.add_argument('--jobs', type=int, default=4)
    check.add_argument('--dry-run', action='store_true')
    post = subs.add_parser('postprocess')
    post.add_argument('--dry-run', action='store_true')
    phys = subs.add_parser('physics', help='Seleksi nominal-nearest dan plot OpenMC publikasi')
    phys.add_argument('--dry-run', action='store_true')
    imp = subs.add_parser('import')
    imp.add_argument('--sections', nargs='+', choices=SECTIONS, default=list(SECTIONS))
    subs.add_parser('prepare', help='Buat manifest/tree untuk data lokal atau campaign baru; bukan sebelum import symlink')
    subs.add_parser("audit")
    rev = subs.add_parser("approve-reuse")
    rev.add_argument("--sections", nargs="+", required=True, choices=SECTIONS)
    rev.add_argument("--reviewer", required=True)
    rev.add_argument("--reason", required=True)
    rel = subs.add_parser("reliability")
    rel.add_argument("--resume", action="store_true")
    rel.add_argument("--dry-run", action="store_true")
    comp = subs.add_parser("compare")
    comp.add_argument("--dry-run", action="store_true")
    analysis = subs.add_parser("analyze")
    analysis.add_argument("--phase", required=True, choices=("pretrain", "training", "uq_sa", "report"))
    analysis.add_argument("--resume", action="store_true")
    analysis.add_argument("--dry-run", action="store_true")
    pub = subs.add_parser("publish")
    pub.add_argument("--paper", choices=("1", "2", "both"), default="both")
    pub.add_argument("--dry-run", action="store_true")
    pub.add_argument("--allow-incomplete-context", action="store_true")
    subs.add_parser("index")
    subs.add_parser("status")
    args = parser.parse_args()
    if args.command == "init":
        try:
            paths = initialize(args.config, args.source_root)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print("Konfigurasi dibuat: " + ", ".join(map(str, paths)) + "; periksa sebelum import/run")
        return
    try:
        config = load(args.config)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(f"Konfigurasi belum ada/tidak valid: {exc}. Jalankan workflow init atau perbaiki JSON.")
    cases = args.cases or list(config["campaigns"])
    if not set(cases) <= set(config["campaigns"]):
        parser.error("Case yang diminta tidak ada pada config")
    cases = [case for case in TAGS if case in cases]
    roots = {case: PROJECT / config["campaigns"][case]["root"] for case in cases}
    dry = getattr(args, "dry_run", False)
    results = []
    if args.command == "status":
        print("Status tersimpan; gunakan audit untuk memeriksa ulang perubahan isi.")
        for case, root in roots.items():
            for marker in sorted((root / '09_logs/workflow').glob('*.json')):
                value = json.loads(marker.read_text())
                print(f"{case:10} {marker.stem:25} {value.get('status', 'unknown')}")
            path = root / "07_reliability/reliability_run_manifest.json"
            record = json.loads(path.read_text()) if path.exists() else {}
            for output, value in record.get("outputs", {}).items():
                print(f"{case:10} {output:25} {value['status']}")
            if not record.get("outputs"):
                print(f"{case:10} reliability: {record.get('status', 'not_executed')}")
        return
    if args.command in {'design', 'run-openmc', 'check-openmc', 'postprocess'}:
        from .operations import operate
        results = operate(PROJECT, config, cases, args)
    elif args.command == 'physics':
        from .physics import physics
        results = physics(PROJECT, config, cases, dry)
    elif args.command == "analyze":
        from .analysis import analyze
        results = analyze(config, cases, args.phase, args.resume, dry)
    elif args.command == "compare":
        for root in roots.values():
            require_review(root, ["01_openmc", "03_surrogate"])
        if dry:
            print("[PLAN] Matched-input: " + ", ".join(cases))
            return
        from reliability.comparison import run_comparison
        settings = {**config["reliability"], **config["comparison"]}
        groups = [cases] if len(cases) < 3 else [['none', 'gadolinia'], cases]
        for group in groups:
            try:
                results.append(run_comparison({c: roots[c] for c in group}, settings, PROJECT / config['quality_config'],
                               PROJECT / 'comparison_results' / '_'.join(group), config['comparison']['delta_rho_min']))
            except Exception as exc:
                results.append({'cases': group, 'status': 'failed', 'error': str(exc)})
    elif args.command == "publish":
        from .publication import publish
        results = publish(config, roots, args.paper, dry, args.allow_incomplete_context)
    elif args.command == "index":
        from .publication import build_index
        build_index(PROJECT)
        return
    else:
        for case, root in roots.items():
            try:
                if args.command == "import":
                    source = config["campaigns"][case]["source"]
                    if not source:
                        raise ValueError("Isi campaign.source atau gunakan alur campaign baru")
                    import_campaign(source, root, args.sections)
                    if not (root / "campaign_manifest.json").exists():
                        write_json(root / "campaign_manifest.json", {"schema_version": 1, "tag": root.name, "poison_type": case,
                                   "created_at": stamp(), "source_root": source, "origin": "imported_existing_not_new_openmc"})
                    results.append({"case": case, "status": "imported"})
                elif args.command == 'prepare':
                    from .layout import initialize_campaign
                    initialize_campaign(root, {'poison_type': case, 'tag': root.name})
                    results.append({'case': case, 'status': 'prepared'})
                elif args.command == "audit":
                    report = audit_campaign(root)
                    write_json(root / "09_logs/reuse_audit.json", report)
                    for name, row in report["sections"].items():
                        print(f"{case:10} {name:20} {row['status']} ({row['file_count']} files)")
                    print(f"  Design complete={report['design_bundle_present']}; HDF5 content audit remains separate")
                elif args.command == "approve-reuse":
                    approve(root, args.sections, args.reviewer, args.reason)
                    results.append({"case": case, "status": "review_recorded"})
                elif args.command == "reliability":
                    active = {"created_at": stamp(), "case": case, "criteria": config["reliability"]["limits"],
                              "status": "running", "outputs": {}}
                    manifest_path = root / "07_reliability/reliability_run_manifest.json"
                    if not dry:
                        write_json(manifest_path, active)
                    require_review(root, ["01_openmc", "03_surrogate"])
                    if not config["reliability"]["limits"]:
                        raise ValueError("Tidak ada limit reliability")
                    for criterion in config["reliability"]["limits"]:
                        if dry:
                            print(f"[PLAN] {case} {criterion}; MC n={config['reliability']['n_samples']}")
                            continue
                        from reliability.engine import run_criterion
                        try:
                            result = run_criterion(root, case, criterion, config["reliability"], PROJECT / config["quality_config"], args.resume)
                        except Exception as exc:
                            result = {"case": case, "output": criterion["output"], "execution_status": "failed", "error": str(exc)}
                        results.append(result)
                        active["outputs"][criterion["output"]] = {"fingerprint": result.get("fingerprint"), "status": result["execution_status"]}
                        write_json(manifest_path, active)
                        print(f"[{result['execution_status'].upper()}] {case} {criterion['output']}", flush=True)
                    if not dry:
                        active["status"] = "finished_review_output_statuses"
                        write_json(manifest_path, active)
            except Exception as exc:
                print(f"[BLOCKED/FAILED] {case}: {exc}", flush=True)
                results.append({"case": case, "status": "blocked_or_failed", "error": str(exc)})
    if not dry and results:
        write_json(PROJECT / "workflow_runs" / f"{args.command}_latest.json", {"created_at": stamp(), "results": results})
    # Semua campaign tetap diproses; exit nonzero berarti hasil perlu perhatian.
    bad = {"failed", "partial", "blocked_quality", "blocked_or_failed", "blocked_quality_no_eligible_outputs"}
    if any(r.get("execution_status", r.get("status")) in bad for r in results):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
