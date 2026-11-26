# Last updated: 2026-09-11 21:32:02 WIB

"""Compute the moderator temperature coefficient (MTC) and Doppler/fuel
temperature coefficient (FTC) from the trained k_eff GP surrogate.

This is a Paper 2 script, not Paper 1. Paper 1's 9/10 parameters cover
fuel/cladding fabrication uncertainty only -- mod_temp and fuel_temp are
intentionally fixed at nominal there (see config.py's module docstring) and
never enter that surrogate. This script only makes sense once reactor/run_lhs.py
has been extended (or a separate depletion-coupled data-generation script
used) to vary mod_temp/fuel_temp and train_surrogates.py has been re-run on
that data -- it fails with a clear message otherwise, which is the expected
outcome if pointed at Paper 1's models_dir.

Usage (from the project root, after train_surrogates.py on Paper-2-scope
data that varies mod_temp/fuel_temp):
    python -m surrogate.run_reactivity_coefficients
"""

import argparse
import json
from pathlib import Path

import joblib

from .config import POISON_TYPES
from .reactivity_coefficients import compute_reactivity_coefficients

BASE_DIR = Path(__file__).resolve().parent.parent


def main():
    parser = argparse.ArgumentParser(description="MTC/Doppler coefficient from the trained k_eff surrogate.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--models-dir", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--n-sweep-points", type=int, default=21)
    args = parser.parse_args()
    args.models_dir = args.models_dir or str(BASE_DIR / f"surrogate_models_{args.poison_type}")
    args.output_dir = args.output_dir or str(BASE_DIR / f"reactivity_results_{args.poison_type}")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    surrogate = joblib.load(Path(args.models_dir) / "gp_k_eff.joblib")
    for required in ("mod_temp", "fuel_temp"):
        if required not in surrogate.param_names:
            raise ValueError(
                f"Surrogate k_eff tidak dilatih dengan '{required}' sebagai parameter. "
                "Ini normal kalau --models-dir menunjuk ke model Paper 1 "
                "(9/10 parameter fabrikasi -- mod_temp/fuel_temp sengaja difix nominal). "
                "Reactivity coefficients adalah bagian pipeline Paper 2 (deplesi): jalankan "
                "reactor/run_lhs.py versi Paper 2 yang memvariasikan mod_temp/fuel_temp, lalu "
                "train_surrogates.py di atas data itu, sebelum memanggil skrip ini."
            )

    result = compute_reactivity_coefficients(surrogate, n_sweep_points=args.n_sweep_points)

    path = output_dir / "reactivity_coefficients.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"[SUKSES] Koefisien reaktivitas -> {path}")
    print(f"MTC @ nominal: {result['mtc_per_K_at_nominal']:.3e} per K")
    print(f"FTC (Doppler) @ nominal: {result['ftc_per_K_at_nominal']:.3e} per K")
    print(f"MTC negatif di seluruh rentang mod_temp: {result['mtc_negative_across_range']}")
    print(f"FTC negatif di seluruh rentang fuel_temp: {result['ftc_negative_across_range']}")

    if not result["mtc_negative_across_range"]:
        print(
            "[PERINGATAN] MTC tidak konsisten negatif di seluruh rentang mod_temp yang "
            "disimulasikan -- ini sinyal keselamatan inheren yang layak diperiksa lebih "
            "lanjut (jangan cuma andalkan surrogate; verifikasi dengan run OpenMC langsung "
            "di titik yang mencurigakan)."
        )
    if not result["ftc_negative_across_range"]:
        print(
            "[PERINGATAN] FTC (Doppler) tidak konsisten negatif di seluruh rentang fuel_temp "
            "yang disimulasikan -- periksa lebih lanjut seperti catatan MTC di atas."
        )


if __name__ == "__main__":
    main()
