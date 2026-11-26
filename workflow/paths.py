# Last updated: 2026-09-11 21:32:02 WIB
"""Pemetaan tunggal lokasi artefak campaign; tidak bergantung nama tag baku."""
from pathlib import Path


def campaign_paths(project, config, case):
    row = config['campaigns'][case]
    root = Path(project) / row['root']
    sections = {
        'runs': '01_openmc/results',
        'results': '01_openmc/results/lhs_sensitivity_results_postprocessed.csv',
        'raw_results': '01_openmc/results/lhs_sensitivity_results.csv',
        'lhs': '02_lhs_analysis', 'models': '03_surrogate/models',
        'cv': '03_surrogate/cv', 'validation': '04_validation',
        'uq_mean': '05_uq/mean_only', 'uq_gp': '05_uq/with_gp_uncertainty',
        'sa': '06_sa/results', 'reliability': '07_reliability',
        'report': '08_report', 'logs': '09_logs/workflow',
        'markers': '09_logs/workflow/status',
    }
    return {**{k: root / v for k, v in sections.items()},
            'campaign': root, 'tag': Path(root.name),
            'design': root / '00_design' / row['design_name'],
            'design_name': Path(row['design_name'])}
