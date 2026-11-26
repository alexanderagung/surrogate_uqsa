# Last updated: 2026-09-11 21:32:02 WIB
"""Operasi desain/OpenMC dari konfigurasi yang sama dengan analisis."""
from __future__ import annotations
import json
import shlex
import subprocess
import sys
from .paths import campaign_paths
from .storage import assert_writable, digest, inventory, stamp, write_json
from .reuse import require_review


def command_for(project, config, case, args):
    p = campaign_paths(project, config, case)
    base = [sys.executable, '-m']
    operation = args.command
    if operation == 'design':
        command = [*base, 'sampling.prepare_design', '--config', str(project / 'sampling/config.py'),
                   '--poison-type', case, '--mode', args.mode, '--total-samples', str(args.total_samples),
                   '--slices', str(args.slices), '--seed', str(args.seed), '--output', str(p['design'])]
        concentration = config['campaigns'][case].get('poison_concentration')
        if concentration is not None:
            command += ['--poison-concentration', str(concentration)]
        if args.mode == 'augment':
            if not args.base_results:
                raise ValueError('Augment memerlukan --base-results dan satu --cases; gunakan CSV campaign sumber.')
            command += ['--base-results', str(args.base_results), '--base-seed', str(args.base_seed),
                        '--augmentation-seed', str(args.seed)]
        return command
    if operation == 'run-openmc':
        command = [*base, 'reactor.run_lhs', '--design-file', str(p['design']), '--poison-type', case,
                   '--runs-dir', str(p['runs']), '--results-csv', str(p['raw_results'])]
        for key in ('start', 'stop', 'slice_id', 'cross_sections'):
            value = getattr(args, key, None)
            if value is not None:
                command += ['--slice' if key == 'slice_id' else '--' + key.replace('_', '-'), str(value)]
        if args.resume:
            command.append('--resume')
        return command
    if operation == 'check-openmc':
        command = [*base, 'reactor.validate_results', '--case', case, '--runs-dir', str(p['runs']),
                   '--output-dir', str(p['logs'] / ('openmc_audit_' + args.level)),
                   '--expected-samples', str(config['analysis']['expected_samples']),
                   '--check-level', args.level, '--jobs', str(args.jobs)]
        for key, value in config['analysis']['openmc_audit_settings'].items():
            command += ['--expected-' + key.replace('_', '-'), str(value)]
        return command
    if operation == 'postprocess':
        return [*base, 'reactor.postprocess_statepoints', '--poison-type', case, '--runs-dir', str(p['runs']),
                '--results-output', str(p['results']), '--plots-dir', str(p['campaign'] / '01_openmc/plots')]
    raise ValueError(operation)


def operate(project, config, cases, args):
    if args.command == 'design' and args.mode == 'augment' and len(cases) != 1:
        raise ValueError('Augment harus memilih tepat satu campaign dengan --cases.')
    records = []
    for case in cases:
        p = campaign_paths(project, config, case)
        record = {'case': case, 'stage': args.command}
        try:
            command = command_for(project, config, case, args)
            if args.command == 'design':
                assert_writable(p['campaign'] / '00_design')
                if any(p['design'].with_suffix(suffix).exists() for suffix in ('.csv', '.manifest.json', '.validation.json')):
                    raise ValueError('Bundle desain immutable sudah ada; gunakan campaign/tag baru.')
            elif args.command == 'run-openmc':
                require_review(p['campaign'], ['00_design'])
                assert_writable(p['campaign'] / '01_openmc')
            elif args.command == 'postprocess':
                # Input symlink tidak boleh ditulis, bahkan saat postprocess/resume.
                assert_writable(p['campaign'] / '01_openmc')
            print('+ ' + shlex.join(command), flush=True)
            if args.dry_run:
                record['status'] = 'planned_not_executed'
            else:
                from .layout import initialize_campaign
                initialize_campaign(p['campaign'], {'poison_type': case, 'tag': p['campaign'].name})
                log = assert_writable(p['logs'] / f'{args.command}.log')
                log.parent.mkdir(parents=True, exist_ok=True)
                with log.open('a') as stream:
                    stream.write(f'\n{stamp()} + {shlex.join(command)}\n')
                    stream.flush()
                    result = subprocess.run(command, cwd=project, stdout=stream, stderr=subprocess.STDOUT)
                if result.returncode:
                    raise RuntimeError(f'exit={result.returncode}; baca {log}')
                record.update(status='complete', log=str(log))
                if args.command == 'design':
                    from .reuse import approve
                    approve(p['campaign'], ['00_design'], 'workflow',
                            'New design generated and validated by sampling.prepare_design.')
                # OpenMC/postprocess memerlukan audit/review eksplisit sebelum analisis.
                write_json(p['logs'] / f'{args.command}.json', {**record, 'created_at': stamp()})
        except Exception as exc:
            record.update(status='failed', error=str(exc))
            print(f'[FAILED] {case}: {exc}', flush=True)
        records.append(record)
    return records
