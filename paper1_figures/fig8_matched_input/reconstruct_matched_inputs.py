# Last updated: 2026-10-27 08:08:31 WIB
"""Rekonstruksi pasangan prediksi historis; tidak melakukan training/OpenMC."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import sys
import warnings
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trust-models', action='store_true',
                        help='Izinkan pemuatan joblib milik project yang dipercaya.')
    parser.add_argument('--workspace', type=Path,
                        default=Path(__file__).resolve().parent.parents[3])
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    if not args.trust_models:
        parser.error('joblib dapat mengeksekusi kode. Gunakan --trust-models hanya untuk model terpercaya.')
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    raw = out / 'raw_data'
    raw.mkdir(exist_ok=True)
    target = raw / 'matched_input_predictions_k_eff.csv'
    if target.exists():
        parser.error('Data rekonstruksi sudah ada. Gunakan --output-dir baru untuk verifikasi ulang.')

    import numpy as np
    import pandas as pd
    import scipy
    import sklearn
    import joblib

    project = args.workspace / '20260911-surrogate_flexBP_reliability_pub'
    sys.path.insert(0, str(project))
    from surrogate.uq_propagation import sample_inputs
    from surrogate import fit_gp, uq_propagation, config, calibration_diagnostics

    pub = project / 'publication_results/paper_1_methodology/02_two_case_none_gadolinia'
    base = args.workspace / '20260831-surrogate_flexBP_hybridLHS_calibrated_pub/campaign_results'
    tags = {'none': 'none_direct_n2000', 'gadolinia': 'gadolinia_10wt_direct_n2000'}
    files = []

    def copy_source(source, name):
        dest = raw / name
        if dest.exists() and digest(dest) != digest(source):
            raise ValueError(f'Salinan sumber berbeda: {dest}')
        shutil.copyfile(source, dest)
        files.append({'file': name, 'source_path': str(source.resolve()), 'sha256': digest(dest)})
        return dest

    for name, relative in [
        ('two_case_comparison_manifest.json', 'two_case_comparison_manifest.json'),
        ('table_two_case_matched_difference.csv', 'tables/matched_input/table_two_case_matched_difference.csv'),
        ('table_two_case_matched_uq.csv', 'tables/matched_input/table_two_case_matched_uq.csv'),
        ('table_two_case_campaign_difference.csv', 'tables/campaign_level/table_two_case_campaign_difference.csv'),
    ]:
        copy_source(pub / relative, name)
    manifest = json.loads((raw / 'two_case_comparison_manifest.json').read_text())
    meta = manifest['matched_input_metadata']
    assert meta['n_samples'] == 20000 and meta['seed'] == 20260726
    assert meta['reference_distribution_case'] == 'none'
    assert meta['case_b_poison_concentration_wt_percent'] == 10
    assert not meta['shared_input_definition_mismatches']
    common = meta['common_parameters_in_reference_order']
    sampling = {}
    for case, tag in tags.items():
        path = copy_source(base / tag / '01_openmc/results/sampling_config.json', case + '_sampling_config.json')
        sampling[case] = json.loads(path.read_text())
        assert sampling[case]['poison_type'] == case
    assert len(common) == 9 and sampling['gadolinia']['nominal']['poison_concentration'] == 10
    for name in common:
        for field in ['nominal', 'std', 'limits']:
            assert np.allclose(sampling['none'][field][name], sampling['gadolinia'][field][name],
                               rtol=1e-12, atol=1e-14), (name, field)
    X = sample_inputs(common, meta['n_samples'], seed=meta['seed'], sampling_config=sampling['none'])
    frame = pd.DataFrame(X, columns=common)
    frame.insert(0, 'pair_id', np.arange(1, len(X) + 1))
    frame['gadolinia_poison_concentration_wt_percent'] = 10.0
    model_records, caught = [], []
    for case, tag in tags.items():
        path = base / tag / '03_surrogate/models/gp_k_eff.joblib'
        with warnings.catch_warnings(record=True) as records:
            warnings.simplefilter('always')
            model = joblib.load(path)
            assert model.output == 'k_eff'
            expected = set(common) | ({'poison_concentration'} if case == 'gadolinia' else set())
            assert set(model.param_names) == expected
            if model.input_config is not None:
                for name in model.param_names:
                    for field in ['nominal', 'std', 'limits']:
                        assert np.allclose(model.input_config[field][name], sampling[case][field][name],
                                           rtol=1e-12, atol=1e-14), (case, name, field)
            columns = [np.full(len(X), 10.0) if p == 'poison_concentration' else frame[p].to_numpy()
                       for p in model.param_names]
            design = np.column_stack(columns)
            # Batch kecil membatasi memori; fungsi mean GP tidak berubah.
            prediction = np.concatenate([model.predict(design[i:i+1000]) for i in range(0, len(X), 1000)])
            assert np.isfinite(prediction).all()
            frame[case + '_gp_mean_k_eff'] = prediction
            caught += [str(w.message) for w in records]
        model_records.append({'case': case, 'source_path': str(path.resolve()), 'sha256': digest(path),
                              'parameter_order': list(model.param_names), 'kernel': str(model.model.kernel_)})
        print(f'{case}: {len(prediction)} GP means evaluated.', flush=True)
    delta = frame['gadolinia_gp_mean_k_eff'] - frame['none_gp_mean_k_eff']
    frame['delta_k_eff_gadolinia_minus_none'] = delta

    def describe(y):
        return {'n': len(y), 'mean': float(np.mean(y)), 'std': float(np.std(y, ddof=1)),
                **{key: float(np.quantile(y, prob)) for key, prob in
                   [('q025', .025), ('q05', .05), ('median', .5), ('q95', .95), ('q975', .975)]}}

    historical = pd.read_csv(raw / 'table_two_case_matched_difference.csv')
    historical = historical[historical.output == 'k_eff'].iloc[0]
    assert historical.case_a == 'none' and historical.case_b == 'gadolinia'
    audit = []
    stats = describe(delta)
    for key, value in stats.items():
        old = historical['difference_' + key]
        assert np.isclose(value, old, atol=1e-7, rtol=0), (key, value, old)
        audit.append({'target': 'delta', 'metric': key, 'reconstructed': value, 'historical': old,
                      'absolute_difference': abs(value-old), 'tolerance': 1e-7, 'passed': True})
    cases_table = pd.read_csv(raw / 'table_two_case_matched_uq.csv')
    for case in tags:
        row = cases_table[(cases_table.case == case) & (cases_table.output == 'k_eff')].iloc[0]
        for key, value in describe(frame[case+'_gp_mean_k_eff']).items():
            assert np.isclose(value, row[key], atol=1e-7, rtol=0), (case, key, value, row[key])
            audit.append({'target': case, 'metric': key, 'reconstructed': value, 'historical': row[key],
                          'absolute_difference': abs(value-row[key]), 'tolerance': 1e-7, 'passed': True})
    counts = {'negative': int((delta < 0).sum()), 'zero': int((delta == 0).sum()),
              'positive': int((delta > 0).sum()), 'minimum': float(delta.min()), 'maximum': float(delta.max())}
    assert counts['positive']/len(delta) == historical.fraction_of_matched_inputs_with_positive_difference
    frame.to_csv(target, index=False, float_format='%.17g')
    pd.DataFrame(audit).to_csv(out / 'figure_8_reconstruction_audit.csv', index=False, float_format='%.17g')
    files.append({'file': target.name, 'source_path': 'Reconstructed from recorded models and sampling metadata',
                  'sha256': digest(target), 'kind': 'reconstructed_not_original_server_export'})
    (out / 'source_inventory.json').write_text(json.dumps({'files': files}, indent=2)+'\n')
    code_hashes = {str(Path(m.__file__).resolve()): digest(Path(m.__file__))
                   for m in [fit_gp, uq_propagation, config, calibration_diagnostics]}
    record = {'generated_at': datetime.now(ZoneInfo('Asia/Jakarta')).isoformat(),
              'method': 'Re-evaluation of fixed saved GP means; no retraining or OpenMC.',
              'metadata': meta, 'models': model_records, 'source_code_sha256': code_hashes,
              'python': platform.python_version(), 'numpy': np.__version__, 'scipy': scipy.__version__,
              'sklearn': sklearn.__version__, 'joblib': joblib.__version__, 'warnings': caught,
              'predict_batch_size': 1000, 'historical_atol': 1e-7, 'all_historical_checks_passed': True,
              'sign_check': counts, 'delta_statistics': stats,
              'note': 'Historical summaries match within tolerance; individual historical predictions were not exported, so bytewise identity to those predictions cannot be tested.'}
    (out / 'figure_8_reconstruction_manifest.json').write_text(json.dumps(record, indent=2)+'\n')
    print(json.dumps({'sign_check': counts, 'delta_statistics': stats}, indent=2))


if __name__ == '__main__':
    main()
