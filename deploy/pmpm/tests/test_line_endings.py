"""A Windows checkout writes the deployment files with LF (AUD-016).

Git for Windows defaults to core.autocrlf=true, which turns LF into CRLF on
checkout for any text file .gitattributes does not pin. bash then stops at the
first line ("set: pipefail\\r: invalid option name"), so a deploy/pmpm folder
copied to the server from a Windows checkout, or an image built from one,
does not run. The test checks the files out the way Windows would and looks
for a carriage return.
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

# Everything that runs or is read by a shell, Docker, Compose or systemd.
MUST_BE_LF = [
    'deploy/pmpm/deploy.sh',
    'deploy/pmpm/backup.sh',
    'deploy/pmpm/restore.sh',
    'deploy/pmpm/smoke.sh',
    'deploy/pmpm/.env.example',
    'deploy/pmpm/docker-compose.yml',
    'deploy/pmpm/Caddyfile',
    'deploy/pmpm/systemd/pmpm-backup.service',
    'deploy/pmpm/systemd/pmpm-backup.timer',
    'deploy/docker/entrypoint.sh',
    'deploy/docker/Dockerfile.unified',
    'deploy/docker/.env.example',
    '.env.example',
]


def git(*args: str, cwd: Path = REPO) -> str:
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class LineEndings(unittest.TestCase):
    def test_every_deployment_file_is_pinned_to_lf(self):
        for path in MUST_BE_LF:
            with self.subTest(path=path):
                self.assertTrue((REPO / path).exists(), path)
                self.assertTrue(git('check-attr', 'eol', '--', path).strip().endswith(': eol: lf'))

    def test_a_windows_checkout_keeps_lf(self):
        with tempfile.TemporaryDirectory() as tmp:
            git('-c', 'core.autocrlf=true', 'checkout-index', f'--prefix={tmp}/', '--', *MUST_BE_LF)
            for path in MUST_BE_LF:
                with self.subTest(path=path):
                    self.assertNotIn(b'\r', (Path(tmp) / path).read_bytes())

    def test_every_shell_script_is_pinned_to_lf(self):
        scripts = [p for p in git('ls-files', '*.sh').splitlines() if p]
        self.assertTrue(scripts)
        for path in scripts:
            with self.subTest(path=path):
                self.assertTrue(git('check-attr', 'eol', '--', path).strip().endswith(': eol: lf'))


if __name__ == '__main__':
    unittest.main()
