# Last updated: 2026-11-15 10:00:00 WIB
"""Jalankan OpenMC untuk setiap case yang sudah dibangun build_cases.py.

Case yang sudah memiliki statepoint final dilewati (resume aman).

Contoh (server, 32 thread):
  nohup python3 -u kinetics_parameters/run_cases.py --profile standard --threads 32 \
      > kinetics_parameters/runs/run_standard.log 2>&1 < /dev/null &
MPI:
  python3 kinetics_parameters/run_cases.py --mpi "mpiexec -n 4" --threads 8
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import openmc  # noqa: E402

from kinetics_common import (  # noqa: E402
    DEFAULT_RUNS_ROOT, build_case_list, campaign_dir, latest_statepoint,
    load_config, run_settings,
)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--reactor-type", choices=["none", "gadolinia", "erbia"], default=None)
    ap.add_argument("--runs-root", type=Path, default=DEFAULT_RUNS_ROOT)
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--mpi", default=None, help='mis. "mpiexec -n 4"')
    ap.add_argument("--openmc-exec", default="openmc")
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    if args.reactor_type:
        cfg["reactor_type"] = args.reactor_type
    prof = run_settings(cfg, args.profile)
    root = campaign_dir(args.runs_root, cfg, prof["profile"])
    cases = build_case_list(cfg)
    if args.only:
        cases = [c for c in cases if c.name in set(args.only)]

    failed = []
    for case in cases:
        cdir = root / case.name
        if not (cdir / "settings.xml").exists():
            print(f"[BELUM DIBANGUN] {case.name}: jalankan build_cases.py dahulu")
            failed.append(case.name)
            continue
        sp = latest_statepoint(cdir)
        if sp and int(sp.stem.split(".")[1]) == prof["batches"]:
            print(f"[LEWATI] {case.name}: {sp.name} sudah ada")
            continue
        print(f"[{datetime.now():%H:%M:%S}] menjalankan {case.name} ...", flush=True)
        t0 = time.time()
        try:
            openmc.run(
                cwd=str(cdir), threads=args.threads, output=False,
                openmc_exec=args.openmc_exec,
                mpi_args=shlex.split(args.mpi) if args.mpi else None,
            )
        except Exception as exc:  # lanjut ke case berikutnya
            print(f"[GAGAL] {case.name}: {exc}")
            failed.append(case.name)
            continue
        dt = time.time() - t0
        (cdir / "run_info.json").write_text(json.dumps(
            {"wall_time_s": dt, "threads": args.threads, "mpi": args.mpi,
             "finished_at": datetime.now().isoformat(timespec="seconds")}, indent=2))
        print(f"[SELESAI] {case.name}: {dt / 60:.1f} menit", flush=True)

    if failed:
        print(f"Case gagal/belum dibangun: {failed}")
        sys.exit(1)


if __name__ == "__main__":
    main()
