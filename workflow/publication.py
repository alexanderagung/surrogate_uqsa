# Last updated: 2026-09-11 21:32:02 WIB
"""Orkestrasi publikasi satu/tiga campaign dan indeks keluaran."""
from __future__ import annotations

import csv
import shlex
import subprocess
import sys
from pathlib import Path

from .config import PROJECT
from .reuse import require_review
from .storage import assert_writable, file_hash, stamp, write_json


def publish(config, roots, paper="both", dry_run=False, allow_incomplete=False):
    output = assert_writable(PROJECT / "publication_results")
    context = assert_writable(PROJECT / "publication_results/paper_context")
    commands = []
    for case, root in roots.items():
        require_review(root, ["01_openmc", "03_surrogate", "04_validation", "05_uq", "06_sa"])
        targets = []
        if paper in {"1", "both"} and case == "none":
            targets.append(output / "paper_1_methodology/01_reference_none")
        if paper in {"2", "both"}:
            targets.append(output / "paper_2_application/01_individual_cases" / case)
        for target in targets:
            commands.append([sys.executable, "-m", "publication.build_publication", "--models-dir", str(root / "03_surrogate/models"),
                             "--cv-dir", str(root / "03_surrogate/cv"), "--validation-dir", str(root / "04_validation"),
                             "--uq-dir", str(root / "05_uq/mean_only"), "--sa-dir", str(root / "06_sa/results"),
                             "--output-dir", str(target)])
    if paper in {"1", "both"} and {"none", "gadolinia"} <= set(roots):
        commands.append([sys.executable, "-m", "publication.build_two_case_methodology", "--case-a-root", str(roots["none"]),
                         "--case-b-root", str(roots["gadolinia"]), "--output-dir", str(output / "paper_1_methodology/02_two_case_none_gadolinia")])
    if paper in {"2", "both"} and len(roots) == 3:
        commands.append([sys.executable, "-m", "publication.build_three_case_comparison", "--none-root", str(roots["none"]),
                         "--gadolinia-root", str(roots["gadolinia"]), "--erbia-root", str(roots["erbia"]),
                         "--output-dir", str(output / "paper_2_application/02_three_case_comparison")])
    if len(roots) == 3:
        command = [sys.executable, "-m", "publication.build_paper_context", "--none-root", str(roots["none"]),
                   "--gadolinia-root", str(roots["gadolinia"]), "--erbia-root", str(roots["erbia"]), "--output-dir", str(context)]
        if allow_incomplete:
            command.append("--allow-incomplete")
        commands.append(command)
    results = []
    for index, command in enumerate(commands):
        option = "--config" if command[2] == "publication.build_publication" else "--publication-config"
        command += [option, str(PROJECT / config["quality_config"])]
        print("+ " + shlex.join(command), flush=True)
        if dry_run:
            results.append({"command": command, "status": "planned_not_executed"})
            continue
        log = assert_writable(PROJECT / "workflow_runs/logs" / f"publication_{index}.log")
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as stream:
            stream.write(f"\n{stamp()} + {shlex.join(command)}\n")
            stream.flush()
            completed = subprocess.run(command, cwd=PROJECT, stdout=stream, stderr=subprocess.STDOUT)
        results.append({"command": command, "status": "complete" if completed.returncode == 0 else "failed", "log": str(log)})
    if not dry_run:
        from publication.reliability_evidence import build, write_context
        comparison_dirs = sorted((PROJECT / "comparison_results").glob("*"))
        for number, name in (("1", "paper_1_methodology"), ("2", "paper_2_application")):
            if paper not in {number, "both"}:
                continue
            selection = {case: root for case, root in roots.items() if number == "2" or case in {"none", "gadolinia"}}
            build(selection, output / name / "03_reliability_screening", comparison_dirs)
        if len(roots) == 3:
            write_context(roots, context)
        build_index(PROJECT)
    return results


def build_index(project):
    project = Path(project)
    path = assert_writable(project / "RESULTS_INDEX.csv")
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["area", "relative_path", "category", "bytes", "sha256"])
        for area in ("campaign_results", "comparison_results", "publication_results", "workflow_runs"):
            # os.walk mengikuti section symlink yang memang merupakan input reuse.
            import os
            visited = set()
            for root, dirs, files in os.walk(project / area, followlinks=True):
                identity = str(Path(root).resolve())
                if identity in visited:
                    dirs[:] = []
                    continue
                visited.add(identity)
                dirs[:] = sorted(d for d in dirs if d not in {"cache", "__pycache__"} and not d.startswith("sample_"))
                for name in sorted(files):
                    item = Path(root) / name
                    if item.suffix not in {".json", ".csv", ".md", ".png", ".pdf"}:
                        continue
                    relative = str(item.relative_to(project))
                    category = "learning_curve" if "learning_curve" in relative else "reliability" if "reliability" in relative else "other"
                    writer.writerow([area, relative, category, item.stat().st_size, file_hash(item)])
    print(f"Indeks hasil: {path}")
