"""The production image's HEALTHCHECK, run against canned /api/health answers.

AUD-065: ``/api/health`` answers HTTP 200 when it reports ``degraded`` too, so
``curl -f`` alone marked a container healthy while its database was down or
its frontend build was missing. Docker's verdict is what ``docker compose up
--wait`` and Caddy's start (``condition: service_healthy``) go by, so it has to
be the same verdict deploy.sh and restore.sh reach.

The check is taken out of Dockerfile.unified as written and run with ``sh -c``,
as Docker runs a shell-form CMD, with a stand-in ``curl`` that prints the
payload under test.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

DOCKERFILE = Path(__file__).resolve().parents[2] / 'docker' / 'Dockerfile.unified'
HEALTHY = '{"status": "healthy", "database": "ok"}'
DEGRADED = '{"status":"degraded","database":"error"}'
NO_FRONTEND = '{"status":"degraded","database":"ok","frontend_dist_present":false}'


def unified_healthcheck() -> str:
    """The CMD of the last HEALTHCHECK, which belongs to the final stage."""
    text = DOCKERFILE.read_text(encoding='utf-8').replace('\\\n', ' ')
    checks = re.findall(r'^HEALTHCHECK\b.*?\bCMD\s+(.+)$', text, flags=re.M)
    assert checks, 'Dockerfile.unified has no HEALTHCHECK'
    return checks[-1].strip()


@unittest.skipUnless(shutil.which('sh') and shutil.which('grep'), 'needs a POSIX shell')
class TheImageHealthcheck(unittest.TestCase):
    def run_check(self, payload: str, curl_status: int = 0) -> int:
        with tempfile.TemporaryDirectory() as tmp:
            curl = Path(tmp) / 'curl'
            curl.write_text('#!/bin/sh\nprintf \'%s\\n\' "$MOCK_HEALTH"\nexit "$MOCK_CURL_STATUS"\n')
            curl.chmod(0o700)
            env = {**os.environ, 'PATH': f'{tmp}:{os.environ["PATH"]}',
                   'MOCK_HEALTH': payload, 'MOCK_CURL_STATUS': str(curl_status)}
            return subprocess.run(['sh', '-c', unified_healthcheck()], env=env, timeout=20,
                                  capture_output=True).returncode

    def test_a_healthy_app_passes(self):
        self.assertEqual(self.run_check(HEALTHY), 0)

    def test_an_app_reporting_degraded_fails(self):
        self.assertNotEqual(self.run_check(DEGRADED), 0)

    def test_an_app_with_no_frontend_build_fails(self):
        self.assertNotEqual(self.run_check(NO_FRONTEND), 0)

    def test_an_app_that_does_not_answer_fails(self):
        self.assertNotEqual(self.run_check('', curl_status=7), 0)


if __name__ == '__main__':
    unittest.main()
