# Last updated: 2026-09-11 21:32:02 WIB
from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from workflow.exchange import assemble_bundles, pack_bundle, verify_bundle


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def make_campaign(root: Path, case: str) -> tuple[Path, Path, Path]:
    root.mkdir(parents=True)
    write_json(root / "campaign_manifest.json", {"schema_version": 1, "poison_type": case})
    write_json(
        root / "01_openmc/results/sampling_config.json",
        {
            "poison_type": case,
            "parameter_names": ["pitch"] + ([] if case == "none" else ["poison_concentration"]),
            "nominal": {"pitch": 1.23, "poison_concentration": 10.0 if case != "none" else 0.0},
        },
    )
    (root / "01_openmc/results/lhs_sensitivity_results.csv").write_text(
        "iteration,status,k_eff\n1,success,1.1\n", encoding="utf-8"
    )
    write_json(root / "03_surrogate/cv/cv_report.json", {"gp_k_eff": {"r2_mean": 0.99}})
    write_json(root / "03_surrogate/models/training_manifest.json", {"outputs": ["k_eff"]})
    (root / "03_surrogate/models/gp_k_eff.joblib").write_bytes(b"synthetic-model")
    write_json(root / "05_uq/mean_only/uq_manifest.json", {"mode": "mean_only"})
    (root / "05_uq/mean_only/uq_propagation_k_eff.csv").write_text(
        "k_eff\n1.10\n1.11\n", encoding="utf-8"
    )
    (root / "04_validation/tables").mkdir(parents=True)
    (root / "04_validation/tables/learning_curve_metrics.csv").write_text(
        "output,n_train,r2\nk_eff,10,0.9\n", encoding="utf-8"
    )
    (root / "06_sa/results").mkdir(parents=True)
    (root / "06_sa/results/sobol_k_eff.csv").write_text(
        "parameter,S1,ST\npitch,0.5,0.6\n", encoding="utf-8"
    )
    write_json(root / "07_reliability/reliability_k_eff.json", {"output": "k_eff"})
    (root / "08_report/plots/uq").mkdir(parents=True)
    (root / "08_report/plots/uq/example.png").write_bytes(b"png")

    # Harus dikeluarkan walaupun berada di bawah campaign.
    (root / "01_openmc/statepoints").mkdir(parents=True)
    (root / "01_openmc/statepoints/statepoint.160.h5").write_bytes(b"large-statepoint")

    publication = root.parent / f"publication_{case}"
    publication.mkdir()
    (publication / "publication_manifest.json").write_text("{}", encoding="utf-8")
    (publication / "figure.png").write_bytes(b"publication-figure")

    openmc_data = root.parent / f"openmc_data_{case}"
    openmc_data.mkdir()
    write_json(openmc_data / "openmc_publication_data_manifest.json", {"case": case})
    (openmc_data / "entropy.csv").write_text("generation,entropy\n1,2.0\n", encoding="utf-8")
    return root, publication, openmc_data


class CampaignExchangeTests(unittest.TestCase):
    def test_pack_uses_short_name_records_host_and_excludes_statepoint(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            campaign, publication, openmc_data = make_campaign(base / "campaign_none", "none")
            archive = pack_bundle(
                case="none",
                campaign_root=campaign,
                output_dir=base / "archives",
                publication_dirs=[publication],
                openmc_data_dir=openmc_data,
            )
            self.assertEqual(archive.name, "flexbp_none.tar.gz")
            manifest = verify_bundle(archive)
            self.assertEqual(manifest["case"], "none")
            self.assertTrue(manifest["source"]["host"]["hostname"])
            paths = {row["path"] for row in manifest["files"]}
            self.assertFalse(any("statepoint.160.h5" in path for path in paths))
            self.assertTrue(any("openmc_publication_data_manifest.json" in path for path in paths))
            self.assertTrue(any("publication_manifest.json" in path for path in paths))

    def test_poison_identity_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            campaign, publication, _ = make_campaign(base / "campaign_none", "none")
            with self.assertRaisesRegex(ValueError, "Identitas poison"):
                pack_bundle(
                    case="gadolinia",
                    campaign_root=campaign,
                    output_dir=base / "archives",
                    publication_dirs=[publication],
                )

    def test_publication_profile_rejects_missing_publication_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            campaign, _, _ = make_campaign(base / "campaign_none", "none")
            with self.assertRaisesRegex(FileNotFoundError, "bundle publikasi"):
                pack_bundle(
                    case="none",
                    campaign_root=campaign,
                    output_dir=base / "archives",
                    publication_dirs=[base / "missing-publication"],
                )

    def test_checksum_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            campaign, publication, _ = make_campaign(base / "campaign_none", "none")
            archive = pack_bundle(
                case="none",
                campaign_root=campaign,
                output_dir=base / "archives",
                archive_format="zip",
                publication_dirs=[publication],
            )
            tampered = base / "tampered.zip"
            with zipfile.ZipFile(archive, "r") as source, zipfile.ZipFile(
                tampered, "w"
            ) as target:
                for info in source.infolist():
                    data = source.read(info.filename)
                    if info.filename.endswith("gp_k_eff.joblib"):
                        data = b"tampered-model"
                    target.writestr(info, data)
            with self.assertRaisesRegex(ValueError, "Checksum gagal"):
                verify_bundle(tampered)

    def test_checksum_index_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            campaign, publication, _ = make_campaign(base / "campaign_none", "none")
            archive = pack_bundle(
                case="none",
                campaign_root=campaign,
                output_dir=base / "archives",
                archive_format="zip",
                publication_dirs=[publication],
            )
            tampered = base / "tampered-checksum-index.zip"
            with zipfile.ZipFile(archive, "r") as source, zipfile.ZipFile(tampered, "w") as target:
                for info in source.infolist():
                    data = source.read(info.filename)
                    if info.filename.endswith("checksums.sha256"):
                        replacement = b"1" if data[:1] == b"0" else b"0"
                        data = replacement + data[1:]
                    target.writestr(info, data)
            with self.assertRaisesRegex(ValueError, "tidak konsisten"):
                verify_bundle(tampered)

    def test_assemble_requires_and_combines_three_distinct_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            archives = []
            for case in ("none", "gadolinia", "erbia"):
                campaign, publication, openmc_data = make_campaign(
                    base / f"campaign_{case}", case
                )
                archives.append(
                    pack_bundle(
                        case=case,
                        campaign_root=campaign,
                        output_dir=base / "archives",
                        publication_dirs=[publication],
                        openmc_data_dir=openmc_data,
                    )
                )
            destination = assemble_bundles(archives, base / "combined")
            for case in ("none", "gadolinia", "erbia"):
                self.assertTrue(
                    (destination / f"cases/{case}/campaign/01_openmc/results/sampling_config.json").is_file()
                )
                self.assertTrue((destination / f"cases/{case}/bundle_manifest.json").is_file())
            combined = json.loads(
                (destination / "combined_manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(set(combined["cases"]), {"none", "gadolinia", "erbia"})
            self.assertTrue(combined["ready"])
            with self.assertRaises(FileExistsError):
                assemble_bundles(archives, destination)


if __name__ == "__main__":
    unittest.main()
