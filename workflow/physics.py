# Last updated: 2026-09-11 21:32:02 WIB
"""Seleksi, ekstraksi, dan plot statepoint tanpa menulis input symlink."""
import json
import shlex
import subprocess
import sys
from pathlib import Path
from .paths import campaign_paths
from .reuse import require_review
from .storage import assert_writable, stamp, write_json


def physics(project, config, cases, dry_run=False):
    from reactor.select_samples import nominal_nearest
    base = assert_writable(project / 'publication_results/openmc_data')
    selections, results, available = [], [], {}
    for case in cases:
        p = campaign_paths(project, config, case)
        try:
            require_review(p['campaign'], ['01_openmc'])
            selection = nominal_nearest(case, p['raw_results'])
            name = selection['sample_name']
            if not name or Path(name).name != name:
                raise ValueError('Nama sample kosong/tidak valid dalam CSV.')
            sample = p['runs'] / name
            if not sample.is_dir():
                raise FileNotFoundError(f'Statepoint terpilih belum tersedia: {sample}')
            selections.append(selection)
            target = base / case
            command = [sys.executable, '-m', 'reactor.extract_publication', '--case', case,
                       '--sample-dir', str(sample), '--output-dir', str(target)]
            print('+ ' + shlex.join(command), flush=True)
            if not dry_run:
                subprocess.run(command, cwd=project, check=True)
            available[case] = target
            results.append({'case': case, 'status': 'planned_not_executed' if dry_run else 'complete'})
        except Exception as exc:
            results.append({'case': case, 'status': 'failed', 'error': str(exc)})
            print(f'[FAILED] physics {case}: {exc}', flush=True)
    if not dry_run:
        write_json(base / 'sample_selection.json', {'created_at': stamp(), 'mode': 'nominal-nearest', 'selections': selections})
    groups = [('paper_1_methodology', [c for c in ('none', 'gadolinia') if c in cases]),
              ('paper_2_application', list(cases))]
    for paper, selected in groups:
        if not selected or not set(selected) <= set(available):
            continue
        command = [sys.executable, '-m', 'publication.build_openmc_physics',
                   '--output-dir', str(project / 'publication_results' / paper / '04_reactor_physics'),
                   '--comparison-basis', 'nominal-nearest']
        for case in selected:
            command += ['--case-data', f'{case}={available[case]}']
        print('+ ' + shlex.join(command), flush=True)
        if not dry_run:
            result = subprocess.run(command, cwd=project)
            results.append({'paper': paper, 'status': 'complete' if result.returncode == 0 else 'failed'})
    return results
