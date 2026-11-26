#!/usr/bin/env bash
# Run acuan nominal (3 kasus × 3 seed, statistik produksi) lalu kinetika gadolinia dan erbia (profil standard).
# Jalankan dari root proyek 20260911 dengan environment OpenMC aktif:
#   nohup bash experiments/nominal_reference/jalankan_nominal_dan_kinetika.sh \
#       > experiments/nominal_reference/logs/jalan_v1.log 2>&1 < /dev/null &
# Aman diulang: run yang sudah selesai dilewati; folder kinetika yang sudah ada tidak ditimpa.
set -euo pipefail
cd "$(dirname "$0")/../.."

XS=${OPENMC_CROSS_SECTIONS:?set OPENMC_CROSS_SECTIONS to the cross_sections.xml path}
OUT=experiments/nominal_reference/runs/nominal_acuan_v1
THREADS_KIN=32
mkdir -p experiments/nominal_reference/logs

echo "=== $(date -Iseconds) | $(hostname) | mulai"
python3 -c "import openmc; print('openmc python', openmc.__version__)"
openmc --version | head -2

# 1. Run nominal acuan
if [ ! -f "$OUT/rencana.json" ]; then
  python3 experiments/nominal_reference/run_nominal_acuan.py prepare --output "$OUT" --cross-sections "$XS"
fi
python3 experiments/nominal_reference/run_nominal_acuan.py run --output "$OUT"
python3 experiments/nominal_reference/run_nominal_acuan.py post --output "$OUT"

# 2. Kinetika gadolinia dan erbia (sama dengan kampanye none_standard yang sudah ada)
for R in gadolinia erbia; do
  echo "=== $(date -Iseconds) | kinetika $R"
  python3 kinetics_parameters/build_cases.py --profile standard --reactor-type "$R" --cross-sections "$XS"
  python3 -u kinetics_parameters/run_cases.py --profile standard --reactor-type "$R" --threads "$THREADS_KIN"
  python3 kinetics_parameters/analyze_kinetics.py --profile standard --reactor-type "$R"
done

echo "=== $(date -Iseconds) | selesai"
