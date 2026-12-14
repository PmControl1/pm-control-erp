"""The staging stack cannot affect the office deployment (T01, STAGING.md).

Two halves, like the production tests beside this file:

* what docker-compose.yml plus docker-compose.staging.yml resolve to, read
  through ``docker compose config`` (skipped where the Compose plugin is
  missing; the CI runner has it);
* how backup.sh, restore.sh and scripts/pm/staging_baseline.sh behave for a
  staging copy, against the mock docker from test_scripts.py (skipped where
  bash, flock and fcntl are missing, as there).

Every check has its control: the production file alone publishes 80 and 443,
the office's own project is backed up as before, an s3 repository mounts
nothing extra, and so on.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from test_compose import ENV, compose_available
from test_scripts import DOCKER, POSIX_TOOLS

DEPLOY = Path(__file__).resolve().parents[1]
REPO = DEPLOY.parents[1]
BASE = DEPLOY / 'docker-compose.yml'
STAGING = DEPLOY / 'docker-compose.staging.yml'
BASELINE = REPO / 'scripts' / 'pm' / 'staging_baseline.sh'
DIGEST = 'sha256:' + '0123456789abcdef' * 4
STAGING_ENV = {**ENV, 'COMPOSE_PROJECT_NAME': 'pmpmlab', 'PMPM_IMAGE_DIGEST': DIGEST}


def published(service: dict) -> list:
    return service.get('ports') or []


@unittest.skipUnless(compose_available(), 'needs the docker compose plugin')
class TheStagingStack(unittest.TestCase):
    def resolved(self, files=(BASE, STAGING), args=(), **env_values: str) -> dict:
        values = {**STAGING_ENV, **env_values}
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / '.env'
            env_file.write_text(''.join(f'{k}={v}\n' for k, v in values.items() if v is not None))
            env = {k: v for k, v in os.environ.items() if not k.startswith(('PMPM_', 'COMPOSE_'))}
            command = ['docker', 'compose', '--env-file', str(env_file)]
            for f in files:
                command += ['-f', str(f)]
            result = subprocess.run([*command, *args, 'config', '--format', 'json'],
                                    env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def config_fails(self, **env_values: str) -> str:
        values = {**STAGING_ENV, **env_values}
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / '.env'
            env_file.write_text(''.join(f'{k}={v}\n' for k, v in values.items() if v is not None))
            env = {k: v for k, v in os.environ.items() if not k.startswith(('PMPM_', 'COMPOSE_'))}
            result = subprocess.run(['docker', 'compose', '--env-file', str(env_file), '-f', str(BASE), '-f', str(STAGING),
                                     'config'], env=env, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result.stderr

    # Acceptance: the merged config publishes no port 80 or 443 and binds only
    # to loopback.

    def test_nothing_is_published_on_80_or_443_and_only_on_loopback(self):
        ports = [p for s in self.resolved()['services'].values() for p in published(s)]
        self.assertTrue(ports, 'the app must still answer somewhere')
        for port in ports:
            self.assertNotIn(str(port.get('published')), {'80', '443'}, port)
            self.assertEqual(port.get('host_ip'), '127.0.0.1', port)

    def test_control_the_office_file_alone_does_publish_80_and_443(self):
        # Shows the check above can fail: the same reading of the production
        # file finds Caddy's public ports, bound to every address.
        ports = [p for s in self.resolved(files=(BASE,), PMPM_IMAGE_DIGEST=None)['services'].values() for p in published(s)]
        self.assertIn('80', {str(p.get('published')) for p in ports})
        self.assertIn('443', {str(p.get('published')) for p in ports})
        self.assertTrue(any(p.get('host_ip') in (None, '', '0.0.0.0') for p in ports))

    def test_the_proxy_is_not_part_of_staging(self):
        self.assertNotIn('caddy', self.resolved()['services'])
        # Left out by its profile alone: only a command that names the profile
        # on purpose brings it back.
        self.assertIn('caddy', self.resolved(args=('--profile', 'office-only'))['services'])

    def test_the_override_is_plain_yaml(self):
        # The repository's config check (scripts/check_config_file_syntax.py)
        # reads every tracked YAML file with yaml.safe_load, which refuses
        # Compose-only tags such as !reset.
        try:
            import yaml
        except ImportError:
            self.skipTest('PyYAML is not installed')
        self.assertEqual(yaml.safe_load(STAGING.read_text(encoding='utf-8'))['name'], 'pmpmlab')

    def test_the_app_is_on_8081_unless_another_free_port_is_named(self):
        app = self.resolved()['services']['app']
        self.assertEqual([(p['host_ip'], str(p['published']), p['target']) for p in published(app)],
                         [('127.0.0.1', '8081', 8080)])
        app = self.resolved(PMPM_STAGING_PORT='18081')['services']['app']
        self.assertEqual([str(p['published']) for p in published(app)], ['18081'])
        self.assertEqual(app['environment']['ALLOWED_ORIGINS'], 'http://localhost:18081,http://127.0.0.1:18081')

    def test_the_project_and_its_volumes_are_its_own(self):
        config = self.resolved()
        self.assertEqual(config['name'], 'pmpmlab')
        names = {v['name'] for v in config['volumes'].values()}
        self.assertEqual(names, {'pmpmlab_app_data', 'pmpmlab_pgvector_data'})
        # The override names the project, so a .env that forgets to does not
        # fall back to the office's (pmpm).
        self.assertEqual(self.resolved(COMPOSE_PROJECT_NAME=None)['name'], 'pmpmlab')

    def test_postgres_is_pgvector_on_a_volume_alpine_never_initialized(self):
        postgres = self.resolved()['services']['postgres']
        self.assertEqual(postgres['image'], 'pgvector/pgvector:pg16')
        self.assertEqual([(m['source'], m['target']) for m in postgres['volumes']],
                         [('pgvector_data', '/var/lib/postgresql/data')])
        office = self.resolved(files=(BASE,), PMPM_IMAGE_DIGEST=None)['services']['postgres']
        self.assertEqual([m['source'] for m in office['volumes']], ['pg_data'])

    def test_the_app_image_is_pinned_by_digest(self):
        image = self.resolved()['services']['app']['image']
        self.assertRegex(image, r'@sha256:[0-9a-f]{64}$')
        self.assertEqual(image, f'ghcr.io/pmcontrol1/pm-control-erp@{DIGEST}')
        # A tag in .env does not move it.
        self.assertEqual(self.resolved(PMPM_IMAGE_TAG='lab')['services']['app']['image'], image)
        self.assertIn('PMPM_IMAGE_DIGEST', self.config_fails(PMPM_IMAGE_DIGEST=None))

    def test_mail_models_and_connectors_are_switched_off_whatever_env_says(self):
        app = self.resolved(PMPM_EMAIL_BACKEND='smtp', SMTP_HOST='smtp.example.test', SMTP_USER='u',
                            SMTP_PASSWORD='p')['services']['app']['environment']
        self.assertEqual(app['EMAIL_BACKEND'], 'console')
        self.assertEqual((app['SMTP_HOST'], app['SMTP_USER'], app['SMTP_PASSWORD']), ('', '', ''))
        self.assertEqual(app['MODEL_CALLS_ENABLED'], 'false')
        self.assertEqual(app['CONNECTOR_SYNC_ENABLED'], 'false')
        # Control: the office stack sends mail when its .env says so.
        office = self.resolved(files=(BASE,), PMPM_IMAGE_DIGEST=None, PMPM_EMAIL_BACKEND='smtp',
                               SMTP_HOST='smtp.example.test')['services']['app']['environment']
        self.assertEqual((office['EMAIL_BACKEND'], office['SMTP_HOST']), ('smtp', 'smtp.example.test'))
        self.assertNotIn('MODEL_CALLS_ENABLED', office)

    def test_staging_still_runs_as_production(self):
        # APP_ENV=staging would switch on the API docs and loosen checks that
        # only apply to production; staging is meant to behave like the office.
        self.assertEqual(self.resolved()['services']['app']['environment']['APP_ENV'], 'production')


# The mock docker of test_scripts.py, taught the two Compose questions the
# scripts now ask (the project and the postgres image) and, on request, a
# repository that already holds the office's snapshots.
LOG_LINE = "    out.write(json.dumps(args) + '\\n')\n"
assert DOCKER.count(LOG_LINE) == 1
STAGING_DOCKER = DOCKER.replace(LOG_LINE, LOG_LINE + r'''
if args[:2] == ['compose', 'config']:
    if os.environ.get('MOCK_COMPOSE_CONFIG_FAIL') == '1':
        sys.exit(15)
    if '--images' in args:
        # As Compose does: a service's images come after those of the
        # services it depends on, so `--images app` starts with postgres's.
        images = [os.environ.get('MOCK_POSTGRES_IMAGE')]
        if 'postgres' not in args:
            images.append(os.environ.get('MOCK_APP_IMAGE'))
        for image in images:
            if image: print(image)
    elif os.environ.get('MOCK_COMPOSE_PROJECT'):
        print('name: ' + os.environ['MOCK_COMPOSE_PROJECT'])
    sys.exit(0)
if args[:1] == ['run'] and 'snapshots' in args and '--host' in args and args[args.index('--host') + 1] == 'pmpm':
    if os.environ.get('MOCK_OFFICE_SNAPSHOTS') == '1':
        print('[{"id":"1a2b3c","hostname":"pmpm"}]')
    else:
        print('[]')
    sys.exit(0)
''', 1)


@unittest.skipUnless(POSIX_TOOLS, 'needs bash, flock and fcntl (a Linux or macOS host)')
class StagingMaintenance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name in ['backup.sh', 'restore.sh']:
            shutil.copy2(DEPLOY / name, self.root / name)
            (self.root / name).chmod(0o700)
        self.env_file = self.root / '.env'
        self.env_file.write_text(
            "PMPM_DOMAIN=pmpmlab.localhost\nRESTIC_REPOSITORY=s3:https://example.test/bucket/pmpmlab\n"
            "RESTIC_PASSWORD='synthetic password'\nPOSTGRES_PASSWORD=synthetic\nJWT_SECRET=synthetic\n"
            "SMTP_FROM=test@example.test\nBACKUP_STAGING='" + str(self.root / 'staging') + "'\n"
            "COMPOSE_PROJECT_NAME=pmpmlab\nCOMPOSE_FILE=docker-compose.yml:docker-compose.staging.yml\n"
            "COMPOSE_PATH_SEPARATOR=:\n")
        (self.bin / 'docker').write_text(STAGING_DOCKER)
        (self.bin / 'sleep').write_text('#!/bin/sh\nexit 0\n')
        (self.bin / 'curl').write_text('#!/bin/sh\nexit 0\n')
        for p in self.bin.iterdir():
            p.chmod(0o700)
        self.log = self.root / 'docker.jsonl'
        self.env = {**os.environ, 'PATH': str(self.bin) + ':' + os.environ['PATH'], 'MOCK_DOCKER_LOG': str(self.log),
                    'MOCK_COMPOSE_PROJECT': 'pmpmlab', 'MOCK_CADDY_RUNNING': '0'}
        for name in ('PMPM_MAINTENANCE_LOCKED', 'COMPOSE_FILE', 'COMPOSE_PROJECT_NAME', 'RESTIC_REPOSITORY'):
            self.env.pop(name, None)

    def env_without(self, name: str) -> None:
        self.env_file.write_text(re.sub(rf'^{name}=.*\n', '', self.env_file.read_text(), flags=re.M))

    def env_set(self, name: str, value: str) -> None:
        self.env_without(name)
        self.env_file.write_text(self.env_file.read_text() + f'{name}={value}\n')

    def run_script(self, name, *args, input='', **env):
        return subprocess.run(['bash', str(self.root / name), *args], env={**self.env, **env}, input=input, text=True,
                              capture_output=True, timeout=20)

    def commands(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def changed_anything(self) -> bool:
        changes = (['compose', 'stop'], ['compose', 'start'], ['compose', 'up'])
        return any(c[:2] in changes or c[:1] == ['run'] for c in self.commands())

    # Backup and restore work for the staging project, and only on its data.

    def test_a_staging_backup_takes_its_own_volume_and_snapshots(self):
        result = self.run_script('backup.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        backup = next(c for c in self.commands() if 'restic/restic:0.18.0' in c and 'backup' in c)
        self.assertIn('pmpmlab_app_data:/backup/files:ro', backup)
        self.assertEqual(backup[backup.index('--host') + 1], 'pmpmlab')
        flat = [part for command in self.commands() for part in command]
        self.assertFalse([p for p in flat if p.startswith('pmpm_')], 'the office volumes were touched')

    def test_a_project_compose_does_not_act_on_is_refused_before_anything_changes(self):
        # .env forgot COMPOSE_PROJECT_NAME: the scripts would say pmpm while
        # Compose, reading the override's name, acts on pmpmlab.
        self.env_without('COMPOSE_PROJECT_NAME')
        for script, stdin in (('backup.sh', ''), ('restore.sh', 'pmpmlab.localhost\n')):
            with self.subTest(script=script):
                self.log.unlink(missing_ok=True)
                result = self.run_script(script, input=stdin)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Compose acts on project pmpmlab but COMPOSE_PROJECT_NAME says pmpm', result.stderr)
                self.assertFalse(self.changed_anything(), self.commands())
                self.assertFalse(any('pmpm_app_data' in part for c in self.commands() for part in c))

    def test_the_staging_override_on_the_office_project_is_refused(self):
        self.env_set('COMPOSE_PROJECT_NAME', 'pmpm')
        for script, stdin in (('backup.sh', ''), ('restore.sh', 'pmpmlab.localhost\n')):
            with self.subTest(script=script):
                self.log.unlink(missing_ok=True)
                result = self.run_script(script, input=stdin, MOCK_COMPOSE_PROJECT='pmpm')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('the project is pmpm, the office', result.stderr)
                self.assertFalse(self.changed_anything(), self.commands())

    def test_control_the_office_project_without_the_override_backs_up_as_before(self):
        self.env_without('COMPOSE_FILE')
        self.env_set('COMPOSE_PROJECT_NAME', 'pmpm')
        result = self.run_script('backup.sh', MOCK_COMPOSE_PROJECT='pmpm', MOCK_OFFICE_SNAPSHOTS='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        backup = next(c for c in self.commands() if 'restic/restic:0.18.0' in c and 'backup' in c)
        self.assertEqual(backup[backup.index('--host') + 1], 'pmpm')

    def test_a_failing_compose_config_stops_before_anything_changes(self):
        for script in ('backup.sh', 'restore.sh'):
            with self.subTest(script=script):
                self.log.unlink(missing_ok=True)
                result = self.run_script(script, MOCK_COMPOSE_CONFIG_FAIL='1')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('docker compose config failed', result.stderr)
                self.assertFalse(self.changed_anything(), self.commands())

    def test_staging_will_not_share_the_office_repository(self):
        result = self.run_script('backup.sh', MOCK_OFFICE_SNAPSHOTS='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('holds the office deployment', result.stderr)
        self.assertNotIn(['compose', 'stop', 'app'], self.commands())
        self.assertFalse(any('pg_dump' in c or 'forget' in c for c in self.commands()))

    def test_a_local_repository_is_mounted_at_its_own_path(self):
        repo = self.root / 'restic-pmpmlab'
        self.env_set('RESTIC_REPOSITORY', str(repo))
        result = self.run_script('backup.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(repo.is_dir())
        self.assertEqual(repo.stat().st_mode & 0o777, 0o700)
        restic_runs = self.restic_runs()
        self.assertTrue(restic_runs)
        for command in restic_runs:
            self.assertIn(f'{repo}:{repo}', command)
        self.log.unlink()
        result = self.run_script('restore.sh', '--test')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.restic_runs())
        for command in self.restic_runs():
            self.assertIn(f'{repo}:{repo}', command)

    def restic_runs(self):
        return [c for c in self.commands() if c[:1] == ['run'] and 'restic/restic:0.18.0' in c]

    def test_control_a_remote_repository_mounts_nothing_more(self):
        result = self.run_script('backup.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.restic_runs())
        for command in self.restic_runs():
            mounts = [command[i + 1] for i, part in enumerate(command) if part == '-v']
            self.assertFalse([m for m in mounts if m.startswith('s3:')], mounts)
            self.assertEqual(len(mounts), 3, mounts)

    def test_the_restore_test_runs_the_stacks_own_postgres(self):
        # A pgvector dump creates the vector extension; postgres:16-alpine has none.
        result = self.run_script('restore.sh', '--test', MOCK_POSTGRES_IMAGE='pgvector/pgvector:pg16')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('RESTORE TEST PASSED', result.stdout)
        self.assertIn(['pull', '-q', 'pgvector/pgvector:pg16'], self.commands())
        start = next(c for c in self.commands() if c[:2] == ['run', '-d'])
        self.assertEqual(start[-1], 'pgvector/pgvector:pg16')
        self.assertFalse(any('postgres:16-alpine' in c for c in self.commands()))

    def test_control_without_an_answer_the_restore_test_keeps_its_old_image(self):
        result = self.run_script('restore.sh', '--test')
        self.assertEqual(result.returncode, 0, result.stderr)
        start = next(c for c in self.commands() if c[:2] == ['run', '-d'])
        self.assertEqual(start[-1], 'postgres:16-alpine')

    def test_a_live_restore_names_the_stack_it_replaces(self):
        result = self.run_script('restore.sh', input='pmpmlab.localhost\n', MOCK_POSTGRES_IMAGE='pgvector/pgvector:pg16')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('all uploaded files of the pmpmlab stack', result.stdout)
        self.assertIn(['compose', 'stop', 'app'], self.commands())

    # The baseline only reads.

    def test_the_baseline_prints_every_section_and_changes_nothing(self):
        env_dir = self.root
        result = subprocess.run(['bash', str(BASELINE), '--fingerprint', str(env_dir)],
                                env={**self.env, 'MOCK_POSTGRES_IMAGE': 'pgvector/pgvector:pg16',
                                     'MOCK_APP_IMAGE': f'ghcr.io/pmcontrol1/pm-control-erp@{DIGEST}'},
                                text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        for heading in ('Image', 'Data volumes', 'CAD/BIM converters', 'Tesseract', 'PostgreSQL extensions',
                        'GPU visible to Docker', 'Startup', 'Memory', 'Active jobs', 'Fingerprint'):
            self.assertIn(f'== {heading}', result.stdout)
        self.assertIn('Project: pmpmlab', result.stdout)
        self.assertIn(f'configured: ghcr.io/pmcontrol1/pm-control-erp@{DIGEST}', result.stdout)
        read_only = {'config', 'ps', 'exec', 'logs'}
        for command in self.commands():
            with self.subTest(command=command):
                if command[0] == 'compose':
                    self.assertIn(command[1], read_only)
                elif command[0] == 'run':
                    # Only the throwaway GPU probe.
                    self.assertEqual(command[1:4], ['--rm', '--gpus', 'all'])
                else:
                    self.assertIn(command[0], {'inspect', 'image', 'volume', 'logs', 'stats', 'info'})
                    if command[0] in ('image', 'volume'):
                        self.assertIn(command[1], {'inspect', 'ls'})
        for command in self.commands():
            if command[:2] == ['compose', 'exec']:
                text = ' '.join(command).lower()
                for word in ('insert ', 'update ', 'delete ', 'drop ', 'alter ', 'create ', 'truncate '):
                    self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
