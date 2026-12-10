import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from scripts.release import activate, stage


class ReleaseTests(TestCase):
    def test_failed_report_readiness_restores_previous_version(self):
        with tempfile.TemporaryDirectory() as folder:
            site = Path(folder)
            releases = site / "releases"
            releases.mkdir()
            for version in ("first", "second"):
                stage("reports", version, releases / version)
            current = site / "current"
            current.symlink_to("releases/first")
            observed = []

            def restart(version):
                observed.append(current.resolve().name)
                if version == "second":
                    raise RuntimeError("readiness check failed")

            with patch("scripts.release.restart_reports", side_effect=restart):
                with self.assertRaisesRegex(RuntimeError, "readiness"):
                    activate("reports", current, releases / "second")
            self.assertEqual(observed, ["second", "first"])
            self.assertEqual(current.resolve(), (releases / "first").resolve())
            with self.assertRaises(SystemExit):
                stage("reports", "first", releases / "first")
