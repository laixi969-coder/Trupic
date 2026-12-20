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

    def test_release_rejects_failed_checks_or_changed_artifacts(self):
        import subprocess
        from scripts.release import checked_activate, checked_stage
        with tempfile.TemporaryDirectory() as folder, patch("scripts.release.clean_revision", return_value="tested"):
            site = Path(folder)
            target = site / "releases" / "candidate"
            target.parent.mkdir()
            with patch("scripts.release.subprocess.run", side_effect=subprocess.CalledProcessError(1,"suite")):
                with self.assertRaises(subprocess.CalledProcessError):
                    checked_stage("reports",target)
            self.assertFalse(target.exists())
            with patch("scripts.release.subprocess.run"):
                checked_stage("reports",target)
            (target / "VERSION").write_text("changed")
            with self.assertRaises(SystemExit):
                checked_activate("reports",site,target)
            self.assertFalse((site / "current").exists())

    def test_core_readiness_failure_restores_previous_process(self):
        with tempfile.TemporaryDirectory() as folder:
            site = Path(folder)
            for name in ("previous","bad"):
                (site / "releases" / name).mkdir(parents=True)
            current = site / "current"
            current.symlink_to("releases/previous")
            running = []
            def start(version):
                running.append(current.resolve().name)
                if version == "bad":
                    raise RuntimeError("core unavailable")
            with patch("scripts.release.restart_core", side_effect=start):
                with self.assertRaisesRegex(RuntimeError, "unavailable"):
                    activate("core",current,site / "releases" / "bad")
            self.assertEqual(running, ["bad","previous"])
            self.assertEqual(current.resolve().name,"previous")
