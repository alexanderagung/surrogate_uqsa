# Last updated: 2026-09-11 21:32:02 WIB

"""Tests untuk konfigurasi dan dry-run orkestrator tiga campaign."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from workflow.transfer import (
    Orchestrator,
    expand_components,
    interactive_password_ssh_options,
    load_and_validate_config,
)


class ThreeCampaignCentralizationTests(unittest.TestCase):
    def _config(self) -> dict:
        template = json.loads(
            Path("config/transfer.example.json").read_text(encoding="utf-8")
        )
        return template

    def test_example_config_and_component_expansion(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config.json"
            path.write_text(json.dumps(self._config()), encoding="utf-8")
            config = load_and_validate_config(path, expand_components(["all"]))
            self.assertEqual(set(config["campaigns"]), {"none", "gadolinia", "erbia"})
            self.assertEqual(expand_components(None), {"design", "logs"})
            self.assertEqual(
                expand_components(["all"]), {"results", "design", "logs"}
            )

    def test_wrong_case_tag_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = self._config()
            config["campaigns"]["none"]["tag"] = "gadolinia_10wt_direct_n2000"
            path = Path(temporary) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "tag harus"):
                load_and_validate_config(path, {"design"})

    def test_password_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = self._config()
            config["campaigns"]["none"]["password"] = "secret"
            path = Path(temporary) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "password"):
                load_and_validate_config(path, {"design"})

    def test_interactive_password_does_not_require_batch_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = self._config()
            config["ssh_options"] = ["-o", "ServerAliveInterval=60"]
            path = Path(temporary) / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            loaded = load_and_validate_config(
                path, {"design"}, interactive_password=True
            )
            self.assertEqual(loaded["campaigns"]["none"]["tag"], "none_direct_n2000")
            with self.assertRaisesRegex(ValueError, "BatchMode=yes"):
                load_and_validate_config(path, {"design"})

    def test_interactive_password_options_remove_identity_and_batch_mode(self):
        options = interactive_password_ssh_options(
            [
                "-i",
                "/missing/private_key",
                "-o",
                "BatchMode=yes",
                "-o",
                "ServerAliveInterval=60",
            ]
        )
        rendered = " ".join(options)
        self.assertNotIn("/missing/private_key", rendered)
        self.assertNotIn("BatchMode=yes", rendered)
        self.assertIn("BatchMode=no", rendered)
        self.assertIn("PreferredAuthentications=keyboard-interactive,password", rendered)
        self.assertIn("ControlMaster=auto", rendered)

    def test_dry_run_design_has_no_remote_dependency(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = self._config()
            orchestrator = Orchestrator(config, Path(temporary), dry_run=True)
            result = orchestrator.transfer_design("none", config["campaigns"]["none"])
            self.assertEqual(
                set(result["remote_sha256"].values()), {"DRY_RUN"}
            )



if __name__ == "__main__":
    unittest.main()
