"""The same isolated product suite is run in CI and before packaging."""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def verify():
    # Do not inherit the deployer's database, provider, payment or administrator credentials.
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR", "TRUPIC_TEST_VOICE_LIVE") if k in os.environ}
    env.update(NO_PROXY="localhost,127.0.0.1", PYTHONPATH="tests")
    commands = [
        [".venv/bin/python", "-c",
         "import test_workflows,unittest,sys; suite=unittest.defaultTestLoader.discover('tests'); "
         "sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())"],
        ["node", "--test", *sorted(str(path) for path in (ROOT / "tests").glob("miniprogram*.cjs"))],
        ["npm", "run", "build:merchant"], ["npm", "run", "build:admin"],
    ]
    for command in commands:
        subprocess.run(command, cwd=ROOT, env=env, check=True, timeout=1800)


if __name__ == "__main__":
    verify()
