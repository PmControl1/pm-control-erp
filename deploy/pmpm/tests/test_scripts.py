"""Exercise maintenance failure paths without Docker or any live data."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

# The scripts run under bash with flock, so these tests need a POSIX host.
# On Windows the module still has to import, so the other deployment tests
# beside it run there; the class below then skips (AUD-121).
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

SCRIPTS = Path(__file__).resolve().parents[1]
DOCKER = r'''#!/usr/bin/env python3
import importlib.util, json, os, pathlib, shutil, sys, types, uuid
args = sys.argv[1:]
HEALTHY = '{"status":"healthy","database":"ok"}'
with open(os.environ['MOCK_DOCKER_LOG'], 'a') as out:
    out.write(json.dumps(args) + '\n')
# `docker run -i` keeps stdin attached and reads it, as the real client does,
# so a script that does this before a prompt loses the piped answer.
if args[:1] == ['run'] and '-i' in args:
    sys.stdin.read()
state = pathlib.Path(os.environ['MOCK_DOCKER_LOG']).with_suffix('.rolled-back')
if args[:2] == ['compose', 'ps'] and '-q' in args:
    if os.environ.get('MOCK_APP_RUNNING', '1') == '1': print('app-container')
elif args[:2] == ['compose', 'ps']:
    print('postgres')
    if os.environ.get('MOCK_APP_RUNNING', '1') == '1': print('app')
    if os.environ.get('MOCK_CADDY_RUNNING', '1') == '1': print('caddy')
if args[:1] == ['inspect'] and 'app-container' in args:
    print(os.environ.get('MOCK_PREVIOUS_IMAGE', 'sha256:previous'))
if args[:2] == ['compose', 'pull'] and os.environ.get('MOCK_FAIL_PULL') == '1':
    sys.exit(18)
if args[:1] == ['tag']:
    state.write_text(' '.join(args))
if 'pg_dump' in args:
    print('synthetic-pgdump')
if args and args[0] == 'exec' and 'pg_restore' in args:
    sys.stdin.read()
    if os.environ.get('MOCK_FAIL_RESTORE') == '1': sys.exit(17)
if args[:4] == ['compose', 'exec', '-T', 'app'] and 'curl' in args:
    if state.exists():
        print(os.environ.get('MOCK_ROLLBACK_HEALTH', HEALTHY))
    else:
        print(os.environ.get('MOCK_APP_HEALTH', HEALTHY))
if args[:4] == ['compose', 'exec', '-T', 'app'] and 'python' in args:
    # Execute the real deployment preflight and UUID authorization helper with
    # a fake database. This verifies the Caddy gate rather than accepting every
    # Python command as a successful bootstrap check.
    script = sys.stdin.read()
    for name in ['app', 'app.database', 'app.core', 'app.core.permissions',
                 'app.modules', 'app.modules.ai', 'app.modules.users',
                 'app.modules.users.models', 'app.modules.users.repository']:
        sys.modules[name] = types.ModuleType(name)
    sys.modules['app.core.permissions'].Role = types.SimpleNamespace(ADMIN='admin')
    sys.modules['app.core.permissions']._resolve_role = lambda role: role
    sys.modules['app.modules.users.models'].User = object
    class Session:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def get(self, model, user_id):
            if os.environ.get('MOCK_NO_OWNER') == '1': return None
            if str(user_id) != '11111111-1111-4111-8111-111111111111': return None
            return types.SimpleNamespace(
                id=user_id, role=os.environ.get('MOCK_OWNER_ROLE', 'admin'),
                is_active=os.environ.get('MOCK_OWNER_INACTIVE') != '1',
                deleted_at=None,
            )
    class UserRepository:
        def __init__(self, session): self.session = session
        async def has_admin(self): return os.environ.get('MOCK_NO_ADMIN') != '1'
        async def get_by_id(self, user_id): return await self.session.get(object, user_id)
    sys.modules['app.database'].async_session_factory = Session
    sys.modules['app.modules.users.repository'].UserRepository = UserRepository
    spec = importlib.util.spec_from_file_location('deployment_workspace', os.environ['MOCK_WORKSPACE_PATH'])
    workspace = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = workspace
    spec.loader.exec_module(workspace)
    sys.modules['app.modules.ai'].workspace = workspace
    os.environ['PLATFORM_OWNER_USER_IDS'] = os.environ.get('PMPM_PLATFORM_OWNER_USER_IDS', '')
    exec(compile(script, '<deployment-preflight>', 'exec'), {'__name__': '__main__'})
if 'psql' in args:
    print('users: 1\nprojects: 1')
if args[:1] == ['pull'] and len(args) > 1 and args[-1] == os.environ.get('MOCK_FAIL_PULL_IMAGE'):
    sys.exit(19)
if args[:2] == ['compose', 'exec'] and 'pg_restore' in args and '-d' in args and os.environ.get('MOCK_FAIL_LIVE_RESTORE') == '1':
    sys.stdin.read()
    sys.exit(21)
if args and args[0] == 'run' and 'restic/restic:0.18.0' in args:
    cmd = args[args.index('restic/restic:0.18.0') + 1:]
    if cmd[0] == 'backup' and os.environ.get('MOCK_FAIL_BACKUP') == '1':
        sys.exit(13)
    if cmd[0] == 'restore':
        target = pathlib.Path(os.environ['RESTORE_TARGET']) / 'backup'
        (target / 'database').mkdir(parents=True)
        (target / 'database' / 'openestimate.dump').write_text('synthetic-pgdump')
        if '--include' not in cmd:
            (target / 'files').mkdir()
            (target / 'files' / 'document.txt').write_text('synthetic document')
    if cmd[0] == 'stats':
        print('{"total_size":%s,"total_file_count":2}' % os.environ.get('MOCK_RESTORE_SIZE', '1000'))
    if cmd[0] == 'ls':
        print('{"time":"2026-12-07T02:00:00Z","struct_type":"snapshot"}')
        print('{"name":"document.txt","type":"file","path":"/backup/files/document.txt","struct_type":"node"}')
        print('{"name":"plan.pdf","type":"file","path":"/backup/files/plan.pdf","struct_type":"node"}')
helper_image = next((a for a in args if a.startswith('alpine:')), None)
if args[:1] == ['run'] and helper_image:
    joined = ' '.join(args)
    if 'find /r -mindepth 1 -delete' in joined:
        # Model cleanup of only the script-created restore directory.
        for a in args:
            if a.endswith(':/r'):
                target = pathlib.Path(a[:-3])
                for child in target.iterdir():
                    if child.is_dir(): shutil.rmtree(child)
                    else: child.unlink()
    if 'du -sk /f' in joined:
        source = next(a[:-len(':/f:ro')] for a in args if a.endswith(':/f:ro'))
        if not pathlib.Path(source).is_dir(): sys.exit(3)
        print('10 1')
    if 'df -Pk /data' in joined:
        print(os.environ.get('MOCK_VOLUME_FREE_KB', '999999999'))
'''


HEALTHY = '{"status":"healthy","database":"ok"}'
DEGRADED = '{"status":"degraded","database":"error"}'


POSIX_TOOLS = fcntl is not None and shutil.which('bash') and shutil.which('flock')


@unittest.skipUnless(POSIX_TOOLS, 'needs bash, flock and fcntl (a Linux or macOS host)')
class MaintenanceScripts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name in ['backup.sh', 'restore.sh', 'deploy.sh']:
            shutil.copy2(SCRIPTS / name, self.root / name)
            (self.root / name).chmod(0o700)
        (self.root / '.env').write_text("PMPM_DOMAIN=erp.example.test\nPMPM_PLATFORM_OWNER_USER_IDS=11111111-1111-4111-8111-111111111111\nPMPM_IMAGE_TAG=main\nRESTIC_REPOSITORY=s3:https://example.test/bucket\nRESTIC_PASSWORD='synthetic password'\nPOSTGRES_PASSWORD=synthetic\nJWT_SECRET=synthetic\nSMTP_FROM=test@example.test\nBACKUP_STAGING='" + str(self.root / 'staging') + "'\n")
        (self.bin / 'docker').write_text(DOCKER)
        (self.bin / 'curl').write_text('#!/bin/sh\necho "$*" >> "$MOCK_CURL_LOG"\n[ "${MOCK_FAIL_TLS:-0}" != 1 ] || exit 7\nprintf \'%s\\n\' "${MOCK_PUBLIC_HEALTH:-$HEALTHY_JSON}"\n')
        (self.bin / 'sleep').write_text('#!/bin/sh\nexit 0\n')
        for p in self.bin.iterdir(): p.chmod(0o700)
        self.log = self.root / 'docker.jsonl'
        self.curl_log = self.root / 'curl.log'
        self.env = {**os.environ, 'PATH': str(self.bin) + ':' + os.environ['PATH'], 'MOCK_DOCKER_LOG': str(self.log), 'HEALTHY_JSON': HEALTHY,
                    'MOCK_CURL_LOG': str(self.curl_log),
                    'MOCK_WORKSPACE_PATH': str(SCRIPTS.parents[1] / 'backend/app/modules/ai/workspace.py')}
        self.env.pop('PMPM_MAINTENANCE_LOCKED', None)

    def run_script(self, name, *args, input='', **env):
        return subprocess.run(['bash', str(self.root / name), *args], env={**self.env, **env}, input=input, text=True, capture_output=True, timeout=20)

    def commands(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def index(self, words):
        return next(i for i, command in enumerate(self.commands()) if all(word in command for word in words))

    def before_rollback(self):
        """The commands run before the deploy retagged the previous image."""
        commands = self.commands()
        cut = next((i for i, command in enumerate(commands) if command[:1] == ['tag']), len(commands))
        return commands[:cut]

    def test_backup_quiesces_writers_and_resumes_before_retention(self):
        result = self.run_script('backup.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(self.index(['compose', 'stop', 'app']), self.index(['pg_dump']))
        self.assertLess(self.index(['pg_dump']), self.index(['restic/restic:0.18.0', 'backup']))
        self.assertLess(self.index(['restic/restic:0.18.0', 'backup']), self.index(['compose', 'start', 'app']))
        self.assertLess(self.index(['compose', 'start', 'app']), self.index(['forget']))
        self.assertEqual((self.root / 'staging' / 'openestimate.dump').stat().st_mode & 0o777, 0o600)

    def test_failed_backup_resumes_app_and_preserves_failure(self):
        result = self.run_script('backup.sh', MOCK_FAIL_BACKUP='1')
        self.assertEqual(result.returncode, 13, result.stderr)
        self.assertIn(['compose', 'start', 'app'], self.commands())
        self.assertNotIn('forget', [part for command in self.commands() for part in command])

    def test_backup_preserves_already_stopped_app(self):
        result = self.run_script('backup.sh', MOCK_APP_RUNNING='0')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(['compose', 'stop', 'app'], self.commands())
        self.assertNotIn(['compose', 'start', 'app'], self.commands())

    def test_second_maintenance_operation_is_rejected(self):
        with open(self.root / '.maintenance.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_script('backup.sh')
        self.assertEqual(result.returncode, 75)
        self.assertIn('Another backup', result.stderr)
        self.assertEqual(self.commands(), [])

    def test_deploy_can_call_backup_without_deadlock(self):
        result = self.run_script('deploy.sh', 'sha-new')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('PMPM_IMAGE_TAG=sha-new', (self.root / '.env').read_text())
        # The pull comes first, while the running release still serves; the
        # backup (which pauses the app) only once the new image is here.
        self.assertLess(self.index(['compose', 'pull', 'app']), self.index(['restic/restic:0.18.0', 'backup']))
        self.assertLess(self.index(['restic/restic:0.18.0', 'backup']), self.index(['compose', 'up', '-d', 'postgres', 'app']))

    def test_corrupt_restore_never_touches_live_database(self):
        result = self.run_script('restore.sh', input='erp.example.test\n', MOCK_FAIL_RESTORE='1')
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertNotIn(['compose', 'stop', 'app'], self.commands())
        self.assertFalse(any('dropdb' in command for command in self.commands()))
        self.assertTrue(any(command[:2] == ['rm', '-fv'] for command in self.commands()))

    def test_test_restore_uses_only_throwaway_database(self):
        result = self.run_script('restore.sh', '--test')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('RESTORE TEST PASSED', result.stdout)
        for command in self.commands():
            if command[0] == 'exec' and any(client in command for client in ['pg_isready', 'pg_restore', 'psql']):
                self.assertIn('-h', command)
                self.assertEqual(command[command.index('-h') + 1], '127.0.0.1')
        test_start = next(command for command in self.commands() if command[:2] == ['run', '-d'])
        self.assertIn('PGPASSWORD=restore-test', test_start)
        self.assertNotIn(['compose', 'stop', 'app'], self.commands())
        self.assertFalse(any('dropdb' in command for command in self.commands()))

    def test_live_restore_validates_before_replacing_database(self):
        result = self.run_script('restore.sh', input='erp.example.test\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        validation = next(i for i, command in enumerate(self.commands()) if command[0] == 'exec' and 'pg_restore' in command)
        self.assertLess(validation, self.index(['compose', 'stop', 'app']))
        self.assertLess(validation, self.sql_index('rename to "openestimate_before_restore_'))

    # AUD-019: a live restore must be undoable until it has proven itself.

    def sql_index(self, fragment):
        return next(i for i, c in enumerate(self.commands()) if any(fragment in part for part in c))

    def test_every_image_is_pulled_before_the_live_data_changes(self):
        result = self.run_script('restore.sh', input='erp.example.test\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        stop = self.index(['compose', 'stop', 'app'])
        for image in ('restic/restic:0.18.0', 'postgres:16-alpine', 'alpine:3.22'):
            self.assertLess(self.index(['pull', '-q', image]), stop)
        self.assertFalse(any('alpine:3' in c for c in self.commands()), 'the floating alpine:3 tag is gone')

    def test_a_failed_image_pull_changes_nothing(self):
        result = self.run_script('restore.sh', input='erp.example.test\n', MOCK_FAIL_PULL_IMAGE='alpine:3.22')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('nothing was changed', result.stderr)
        self.assertNotIn(['compose', 'stop', 'app'], self.commands())
        self.assertFalse(any(c[:1] == ['run'] for c in self.commands()))

    def test_the_old_database_is_kept_until_the_app_is_healthy(self):
        result = self.run_script('restore.sh', input='erp.example.test\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('the app reports healthy', result.stdout)
        rename = self.sql_index('rename to "openestimate_before_restore_')
        create = self.index(['createdb', 'openestimate'])
        start = self.index(['compose', 'start', 'app'])
        health = max(i for i, c in enumerate(self.commands()) if c[:4] == ['compose', 'exec', '-T', 'app'] and 'curl' in c)
        drop_old = next(i for i, c in enumerate(self.commands()) if 'dropdb' in c and any(p.startswith('openestimate_before_restore_') for p in c))
        self.assertLess(rename, create)
        self.assertLess(create, start)
        self.assertLess(start, health)
        self.assertLess(health, drop_old)
        # The live database is never dropped by name: it is renamed aside.
        self.assertFalse(any('dropdb' in c and c[-1] == 'openestimate' for c in self.commands()))

    def test_an_unhealthy_restore_puts_the_old_data_back(self):
        result = self.run_script('restore.sh', input='erp.example.test\n', MOCK_APP_HEALTH=DEGRADED)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('did not report healthy on the restored data', result.stderr)
        self.assertIn('back on its data from before the restore', result.stderr)
        renamed_back = self.sql_index('rename to "openestimate"')
        self.assertLess(self.sql_index('rename to "openestimate_before_restore_'), renamed_back)
        files_back = self.sql_index('find .restore-old -mindepth 1 -maxdepth 1 -exec mv {} .')
        self.assertLess(renamed_back, self.commands().index(['compose', 'start', 'app'], files_back))
        self.assertFalse(any('dropdb' in c and any(p.startswith('openestimate_before_restore_') for p in c) for c in self.commands()))

    def test_a_failed_live_restore_puts_the_old_database_back(self):
        result = self.run_script('restore.sh', input='erp.example.test\n', MOCK_FAIL_LIVE_RESTORE='1')
        self.assertEqual(result.returncode, 21, result.stderr)
        self.assertIn('back on its data from before the restore', result.stderr)
        self.assertLess(self.sql_index('rename to "openestimate_before_restore_'), self.sql_index('rename to "openestimate"'))
        self.assertIn(['compose', 'start', 'app'], self.commands())

    def test_a_restore_test_unpacks_only_the_database(self):
        result = self.run_script('restore.sh', '--test')
        self.assertEqual(result.returncode, 0, result.stderr)
        restore = next(c for c in self.commands() if 'restic/restic:0.18.0' in c and 'restore' in c)
        self.assertEqual(restore[-2:], ['--include', '/backup/database'])
        self.assertIn('Files in the snapshot: 2', result.stdout)

    def test_too_little_room_for_the_snapshot_stops_before_anything_changes(self):
        result = self.run_script('restore.sh', input='erp.example.test\n', MOCK_RESTORE_SIZE=str(10 ** 18),
                                 RESTORE_TMPDIR=str(self.root))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('nothing was changed', result.stderr)
        self.assertNotIn(['compose', 'stop', 'app'], self.commands())

    def test_too_little_room_in_the_volume_stops_before_anything_changes(self):
        result = self.run_script('restore.sh', input='erp.example.test\n', MOCK_VOLUME_FREE_KB='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Nothing was changed', result.stderr)
        self.assertNotIn(['compose', 'stop', 'app'], self.commands())

    def test_the_restored_dump_is_readable_without_root(self):
        result = self.run_script('restore.sh', '--test')
        self.assertEqual(result.returncode, 0, result.stderr)
        chown = self.index(['chown', '-R', f'{os.getuid()}:{os.getgid()}', '/r/backup/database'])
        self.assertLess(chown, next(i for i, c in enumerate(self.commands()) if c[0] == 'exec' and 'pg_restore' in c))

    def test_fresh_install_never_starts_public_proxy(self):
        result = self.run_script('deploy.sh', MOCK_NO_ADMIN='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(['compose', 'stop', 'caddy'], self.commands())
        self.assertLess(self.index(['compose', 'stop', 'caddy']), self.index(['compose', 'up', '-d', 'postgres', 'app']))
        self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.commands())
        self.assertNotIn(['compose', 'up', '-d'], self.commands())

    def test_deploy_requires_domain_before_docker_actions(self):
        env = self.root / '.env'
        env.write_text(env.read_text().replace('PMPM_DOMAIN=erp.example.test', 'PMPM_DOMAIN='))
        result = self.run_script('deploy.sh')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Set PMPM_DOMAIN', result.stderr)
        self.assertEqual(self.commands(), [])

    def test_deploy_requires_owner_ids_before_docker_actions(self):
        env = self.root / '.env'
        configured = env.read_text()
        for value in ['', "' , , '"]:
            with self.subTest(value=value):
                env.write_text(configured.replace(
                    'PMPM_PLATFORM_OWNER_USER_IDS=11111111-1111-4111-8111-111111111111',
                    'PMPM_PLATFORM_OWNER_USER_IDS=' + value,
                ))
                result = self.run_script('deploy.sh')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Set PMPM_PLATFORM_OWNER_USER_IDS', result.stderr)
                self.assertEqual(self.commands(), [])

    def test_ownerless_or_malformed_configuration_never_exposes_public_proxy(self):
        env = self.root / '.env'
        configured = env.read_text()
        for owner_ids, reason in [
            ('22222222-2222-4222-8222-222222222222', 'No configured active platform owner'),
            ('not-a-uuid', 'not an account UUID'),
            # AUD-107: the app honours the owner beside a typo now, so that it
            # cannot lock itself out; a deploy still stops to have it fixed.
            ('11111111-1111-4111-8111-111111111111,not-a-uuid', 'not an account UUID'),
        ]:
            with self.subTest(owner_ids=owner_ids):
                self.log.unlink(missing_ok=True)
                env.write_text(configured.replace(
                    '11111111-1111-4111-8111-111111111111', owner_ids,
                ))
                result = self.run_script('deploy.sh')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.commands())

    def test_a_trailing_comma_in_the_owner_ids_deploys(self):
        # AUD-107: an empty entry is not an entry, so `<id>,` is one owner.
        env = self.root / '.env'
        env.write_text(env.read_text().replace(
            '11111111-1111-4111-8111-111111111111', '11111111-1111-4111-8111-111111111111,'))
        result = self.run_script('deploy.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(['compose', 'up', '-d', 'caddy'], self.commands())

    def test_owner_must_remain_an_active_administrator_before_public_deploy(self):
        for state in [
            {'MOCK_NO_OWNER': '1'},
            {'MOCK_OWNER_INACTIVE': '1'},
            {'MOCK_OWNER_ROLE': 'editor'},
        ]:
            with self.subTest(state=state):
                result = self.run_script('deploy.sh', **state)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('No configured active platform owner', result.stderr)
                self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.commands())

    def test_invalid_tag_does_not_modify_env(self):
        before = (self.root / '.env').read_text()
        result = self.run_script('deploy.sh', 'bad/tag')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / '.env').read_text(), before)
        self.assertEqual(self.commands(), [])

    def test_failed_https_does_not_report_deploy_success_or_persist_tag(self):
        result = self.run_script('deploy.sh', 'sha-new', MOCK_FAIL_TLS='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('PMPM_IMAGE_TAG=main', (self.root / '.env').read_text())
        self.assertNotIn('Open https://', result.stdout)

    # /api/health answers HTTP 200 while it reports "degraded" (database down,
    # module missing, frontend gone), so a 200 alone must never count as up.

    def test_degraded_app_never_starts_public_proxy(self):
        result = self.run_script('deploy.sh', 'sha-new', MOCK_APP_HEALTH=DEGRADED)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('did not report healthy', result.stderr)
        self.assertIn('"database":"error"', result.stderr)
        # The proxy only comes back once the app is on the previous image.
        self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.before_rollback())
        self.assertIn('PMPM_IMAGE_TAG=main', (self.root / '.env').read_text())

    def test_degraded_public_endpoint_does_not_report_success_or_persist_tag(self):
        result = self.run_script('deploy.sh', 'sha-new', MOCK_PUBLIC_HEALTH=DEGRADED)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Last public /api/health: ' + DEGRADED, result.stderr)
        self.assertIn('PMPM_IMAGE_TAG=main', (self.root / '.env').read_text())
        self.assertNotIn('Open https://', result.stdout)

    def test_silent_app_is_not_healthy(self):
        result = self.run_script('deploy.sh', MOCK_APP_HEALTH='')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('<no answer>', result.stderr)
        self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.before_rollback())

    # AUD-018: a failed release must not leave the site down, and nothing may
    # stop before the new image is actually here.

    def test_a_failed_pull_leaves_the_running_release_alone(self):
        result = self.run_script('deploy.sh', 'sha-new', MOCK_FAIL_PULL='1')
        self.assertEqual(result.returncode, 18, result.stderr)
        stops = [c for c in self.commands() if c[:2] == ['compose', 'stop'] or c[:2] == ['compose', 'up']]
        self.assertEqual(stops, [])
        self.assertFalse(any('restic/restic:0.18.0' in c for c in self.commands()))
        self.assertIn('PMPM_IMAGE_TAG=main', (self.root / '.env').read_text())

    def test_the_running_image_is_recorded_before_the_pull(self):
        result = self.run_script('deploy.sh', 'sha-new')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / '.deploy-previous-image').read_text().startswith('sha256:previous '))
        self.assertLess(self.index(['inspect']), self.index(['compose', 'pull', 'app']))

    def test_a_failed_release_rolls_back_and_brings_the_proxy_back(self):
        for tag_args in ([], ['sha-new']):
            with self.subTest(tag=tag_args):
                self.log.unlink(missing_ok=True)
                self.log.with_suffix('.rolled-back').unlink(missing_ok=True)
                result = self.run_script('deploy.sh', *tag_args, MOCK_APP_HEALTH=DEGRADED)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Rolled back', result.stderr)
                # The tag .env names points at the old image again, so a plain
                # `docker compose up -d` later starts the release that works.
                self.assertIn(['tag', 'sha256:previous', 'ghcr.io/pmcontrol1/pm-control-erp:main'], self.commands())
                tag = self.index(['tag'])
                self.assertLess(tag, len(self.commands()) - 1)
                after = self.commands()[tag:]
                self.assertIn(['compose', 'up', '-d', 'postgres', 'app'], after)
                self.assertIn(['compose', 'up', '-d', 'caddy'], after)
                self.assertIn('PMPM_IMAGE_TAG=main', (self.root / '.env').read_text())

    def test_a_failed_public_check_rolls_back_too(self):
        result = self.run_script('deploy.sh', 'sha-new', MOCK_PUBLIC_HEALTH=DEGRADED)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(['tag', 'sha256:previous', 'ghcr.io/pmcontrol1/pm-control-erp:main'], self.commands())

    def test_when_the_previous_release_fails_too_the_proxy_stays_stopped(self):
        result = self.run_script('deploy.sh', 'sha-new', MOCK_APP_HEALTH=DEGRADED, MOCK_ROLLBACK_HEALTH=DEGRADED)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('./restore.sh', result.stderr)
        self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.commands())

    def test_a_first_install_has_nothing_to_roll_back_to(self):
        result = self.run_script('deploy.sh', MOCK_APP_RUNNING='0', MOCK_APP_HEALTH=DEGRADED)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('nothing to roll back to', result.stderr)
        self.assertFalse(any(c[:1] == ['tag'] for c in self.commands()))
        self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.commands())

    def test_a_proxy_that_was_off_stays_off_after_a_rollback(self):
        result = self.run_script('deploy.sh', MOCK_APP_HEALTH=DEGRADED, MOCK_CADDY_RUNNING='0')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Rolled back', result.stderr)
        self.assertNotIn(['compose', 'up', '-d', 'caddy'], self.commands())

    def test_localhost_is_checked_without_its_local_certificate(self):
        env = self.root / '.env'
        configured = env.read_text()
        for domain, insecure in (('localhost', True), ('erp.example.test', False)):
            with self.subTest(domain=domain):
                self.curl_log.unlink(missing_ok=True)
                env.write_text(configured.replace('PMPM_DOMAIN=erp.example.test', 'PMPM_DOMAIN=' + domain))
                result = self.run_script('deploy.sh')
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.curl_log.read_text().splitlines()
                self.assertTrue(calls)
                for call in calls:
                    self.assertEqual(' -k ' in f' {call} ', insecure, call)

    def test_healthy_deploy_reports_the_health_it_saw(self):
        result = self.run_script('deploy.sh', 'sha-new')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"status":"healthy"', result.stdout)
        self.assertIn('Open https://erp.example.test', result.stdout)

    def test_every_app_probe_is_bounded(self):
        self.run_script('deploy.sh')
        probes = [c for c in self.commands() if c[:4] == ['compose', 'exec', '-T', 'app'] and 'curl' in c]
        self.assertTrue(probes)
        for probe in probes:
            self.assertIn('--max-time', probe)

    # AUD-068: run from another directory by a relative path, the scripts cd
    # to their own folder and then re-ran that relative path under the lock,
    # which no longer named anything: bash exited 127 before doing any work.
    def test_a_script_run_by_a_relative_path_from_elsewhere_runs(self):
        relative = f'{self.root.name}/backup.sh'
        result = subprocess.run(['bash', relative], cwd=self.root.parent, env=self.env,
                                input='', text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(['compose', 'stop', 'app'], self.commands())

    # AUD-067: restic ran with `docker run -i`, which attaches stdin and reads
    # it, so the domain piped in for the confirmation was gone by the prompt.
    def test_a_confirmation_piped_into_a_live_restore_reaches_its_prompt(self):
        result = self.run_script('restore.sh', input='erp.example.test\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Cancelled', result.stdout)
        restic_runs = [c for c in self.commands() if c[:1] == ['run'] and 'restic/restic:0.18.0' in c]
        self.assertTrue(restic_runs)
        for command in restic_runs:
            self.assertNotIn('-i', command[:command.index('restic/restic:0.18.0')])

    # AUD-069: the files volume and the snapshot host were spelled pmpm_* and
    # pmpm, so a second instance on the server backed up and restored the
    # first one's data. They follow the Compose project name now.
    def test_a_second_instance_backs_up_its_own_volume_and_snapshots(self):
        env = self.root / '.env'
        env.write_text(env.read_text() + 'COMPOSE_PROJECT_NAME=pmpmstaging\n')
        result = self.run_script('backup.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        backup = self.commands()[self.index(['restic/restic:0.18.0', 'backup'])]
        self.assertIn('pmpmstaging_app_data:/backup/files:ro', backup)
        self.assertIn('pmpmstaging_restic_cache:/root/.cache/restic', backup)
        self.assertEqual(backup[backup.index('--host') + 1], 'pmpmstaging')
        flat = [part for command in self.commands() for part in command]
        self.assertFalse([p for p in flat if p.startswith('pmpm_')], 'the first instance\'s volumes were touched')

    def test_the_default_instance_keeps_its_volume_and_snapshot_names(self):
        result = self.run_script('backup.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        backup = self.commands()[self.index(['restic/restic:0.18.0', 'backup'])]
        self.assertIn('pmpm_app_data:/backup/files:ro', backup)
        self.assertEqual(backup[backup.index('--host') + 1], 'pmpm')

    def test_an_unusable_project_name_is_refused_before_any_docker_call(self):
        env = self.root / '.env'
        env.write_text(env.read_text() + "COMPOSE_PROJECT_NAME='Bad Name'\n")
        result = self.run_script('backup.sh')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('COMPOSE_PROJECT_NAME', result.stderr)
        self.assertEqual(self.commands(), [])


class TheseTestsImportOnWindows(unittest.TestCase):
    """AUD-121: ``import fcntl`` at the top made the whole module an import
    error on Windows, so not even the tests that need no POSIX tools ran."""

    def test_the_module_imports_without_fcntl(self):
        code = ('import sys; sys.modules["fcntl"] = None; '
                f'sys.path.insert(0, {str(Path(__file__).parent)!r}); import test_scripts')
        result = subprocess.run([sys.executable, '-c', code], text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
