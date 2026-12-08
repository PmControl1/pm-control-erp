"""What docker-compose.yml resolves to, read through ``docker compose config``.

Compose itself does the interpolation and the YAML, so these assertions are
about the configuration Docker will actually run, not about the file's text.
Skipped where the Compose plugin is missing; the CI runner has it.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

COMPOSE_FILE = Path(__file__).resolve().parents[1] / 'docker-compose.yml'
ENV = {
    'PMPM_DOMAIN': 'erp.example.test',
    'PMPM_ACME_EMAIL': 'ops@example.test',
    'POSTGRES_PASSWORD': 'synthetic',
    'JWT_SECRET': 'synthetic',
    'SMTP_FROM': 'noreply@example.test',
}


def compose_available() -> bool:
    if not shutil.which('docker'):
        return False
    probe = subprocess.run(['docker', 'compose', 'version'], capture_output=True, timeout=30)
    return probe.returncode == 0


@unittest.skipUnless(compose_available(), 'needs the docker compose plugin')
class TheProductionStack(unittest.TestCase):
    def resolved(self, **extra: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / '.env'
            env_file.write_text(''.join(f'{k}={v}\n' for k, v in {**ENV, **extra}.items()))
            # A clean environment: the developer's or runner's own variables
            # must not leak into what is being asserted.
            env = {k: v for k, v in os.environ.items() if not k.startswith(('PMPM_', 'COMPOSE_'))}
            result = subprocess.run(
                ['docker', 'compose', '--env-file', str(env_file), '-f', str(COMPOSE_FILE),
                 'config', '--format', 'json'],
                env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_caddy_waits_for_the_app_to_report_healthy(self):
        # AUD-066: Caddy started beside the app and sent the first visitors
        # 502s while it migrated.
        caddy = self.resolved()['services']['caddy']
        self.assertEqual(caddy['depends_on']['app']['condition'], 'service_healthy')

    def test_every_service_caps_its_log(self):
        # AUD-070: the default json-file driver keeps every line forever.
        for name, service in self.resolved()['services'].items():
            with self.subTest(service=name):
                options = service.get('logging', {}).get('options', {})
                self.assertIn('max-size', options)
                self.assertIn('max-file', options)

    def test_postgres_has_room_for_parallel_queries(self):
        # AUD-070: Docker's 64 MB /dev/shm is too small for them.
        shm = int(self.resolved()['services']['postgres']['shm_size'])
        self.assertGreaterEqual(shm, 256 * 1024 * 1024)

    def test_the_site_address_is_the_default_origin(self):
        app = self.resolved()['services']['app']['environment']
        self.assertEqual(app['ALLOWED_ORIGINS'], 'https://erp.example.test')
        self.assertEqual(app['FRONTEND_URL'], 'https://erp.example.test')

    def test_more_origins_can_be_allowed_from_env(self):
        # AUD-066: the origins were fixed to https://$PMPM_DOMAIN.
        origins = 'https://erp.example.test,https://www.erp.example.test'
        app = self.resolved(PMPM_ALLOWED_ORIGINS=origins)['services']['app']['environment']
        self.assertEqual(app['ALLOWED_ORIGINS'], origins)

    def test_a_second_instance_gets_its_own_volumes(self):
        # AUD-069, the Compose half: backup.sh and restore.sh follow the same
        # COMPOSE_PROJECT_NAME (tests/test_scripts.py).
        config = self.resolved(COMPOSE_PROJECT_NAME='pmpmstaging')
        self.assertEqual(config['name'], 'pmpmstaging')
        self.assertEqual(config['volumes']['app_data']['name'], 'pmpmstaging_app_data')
        self.assertEqual(self.resolved()['volumes']['app_data']['name'], 'pmpm_app_data')


if __name__ == '__main__':
    unittest.main()
