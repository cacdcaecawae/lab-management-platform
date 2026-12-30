"""Run real ops scripts with command doubles, never Docker or a real database."""
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
A = 'a' * 64
B = 'b' * 64

DOCKER = r'''
import json, os, pathlib, signal, sys
root = pathlib.Path(os.environ['TEST_ROOT'])
args = sys.argv[1:]
with (root / 'calls').open('a') as f:
    f.write(json.dumps(args) + '\n')
command = ' '.join(args)
mode = os.environ.get('MODE', '')
if 'pull' in args and 'ai-preview' in args and mode == 'missing-preview':
    sys.exit(1)
# server-env.sh looking up this checkout's backend. SITE_FILES: its Compose files, project lab; sites separated by ;,
# each may end in |<project>. SITE_NAS: its /data mount. OTHER_DIRS: other directories using the project name.
sites = [s if '|' in s else s + '|lab' for s in os.environ.get('SITE_FILES', '').split(';') if s]
if args[:2] == ['ps', '-aq']:
    wanted = {f'label=com.docker.compose.project.working_dir={root}/infra', 'label=com.docker.compose.service=backend',
              'label=com.docker.compose.oneoff=False'}
    if wanted <= set(args):
        print('\n'.join(f'b4c7e2d{i}' for i in range(len(sites))))
    sys.exit(1 if mode == 'ps-fails' else 0)
if args[:1] == ['inspect']:
    if mode == 'inspect-fails':
        sys.exit(1)
    print(os.environ.get('SITE_NAS', '') if '.Mounts' in args[2] else sites[int(args[-1][-1])])
    sys.exit(0)
if args[:2] == ['ps', '-a']:
    if 'OTHER_PROJECT' not in os.environ or 'label=com.docker.compose.project=' + os.environ['OTHER_PROJECT'] in args:
        print(os.environ.get('OTHER_DIRS', ''))
    sys.exit(0)
if args[-1] == 'config' and 'restic' not in args:
    name = dict(line.split('=', 1) for line in (root / '.env').read_text().splitlines() if '=' in line)
    print('name: ' + os.environ.get('COMPOSE_PROJECT_NAME', name.get('COMPOSE_PROJECT_NAME', 'infra')))
    sys.exit(0)
if args[:1] == ['images']:
    print(os.environ.get('IMAGES', ''))
    sys.exit(1 if mode == 'images-fail' else 0)
if args[:1] == ['rmi']:
    sys.exit(1 if mode == 'rmi-fails' else 0)
if 'record_ops_run' in args:
    sys.exit(1 if mode == 'record-fails' else 0)
if 'restic backup' in command:
    if mode != 'no-snapshot':
        print('snapshot abcdef12 saved')
    sys.exit(0)
if 'cat config' in command:
    assert 'BACKUP_REPO_ID' not in os.environ
    if mode == 'bad-repo':
        print('untrusted backend diagnostics', file=sys.stderr)
        sys.exit(1)
    config = {'version': 2, 'id': ('b' if mode == 'other-repo' else 'a') * 64}
    print(json.dumps(config, indent=2) if mode != 'malformed-config' else '{"id": "wrong"}')
    sys.exit(0)
if 'pg_dump' in command:
    if mode == 'dump-int':
        os.kill(os.getppid(), signal.SIGINT)  # Ctrl-C reaches backup.sh while it waits for the dump
    print('synthetic dump')
    sys.exit(1 if mode == 'dump-fails' else 0)
if args[-2:] == ['config', '--quiet'] and mode == 'bad-compose':
    sys.exit(1)
if 'psql' in command and 'SOURCE=' in command:
    assert 'member_id, identity, caller' in sys.stdin.read()
    print('1|1|shared|reference')
    if 'SOURCE=before_restore_' in command:
        if mode == 'codex-new-grant':
            print('1|2|new|reference2')
        if mode == 'codex-unreadable':
            sys.exit(1)
    sys.exit(0)
if 'psql' in command and '-d "$NEW"' in command:
    (root / 'codex_sql').write_text(sys.stdin.read())
    sys.exit(1 if mode == 'quota-reset-fails' else 0)
if '--single-transaction' in command and 'psql' in command:
    (root / 'rename_sql').write_text(sys.stdin.read())
    sys.exit(1 if mode in ('swap-fails', 'swap-ambiguous') else 0)
if 'psql' in command and '-qtA' in command:
    sys.stdin.read()
    print('unknown' if mode == 'swap-ambiguous' else 'original')
    sys.exit(0)
if 'snapshots --json' in command:
    print(os.environ['SNAPSHOT_JSON'])
    sys.exit(1 if mode == 'query-fails' else 0)
if 'restic ls' in command:
    assert args[-1].endswith(':/data/files')
    sys.exit(1 if mode == 'missing-file-tree' else 0)
if 'restic dump' in command:
    snap = args[args.index('dump') + 1]
    print('database:' + (('a' * 64) if snap == 'latest' else snap))
    (root / 'latest').write_text('b' * 64)  # another backup completed
elif 'restic restore' in command:
    snap = args[args.index('restore') + 1].split(':')[0]
    (root / 'files_snapshot').write_text((root / 'latest').read_text() if snap == 'latest' else snap)
    if mode == 'files-fail':
        print('no space left on device', file=sys.stderr)
        sys.exit(1)
elif 'pg_restore' in command:
    (root / 'database_dump').write_text(sys.stdin.read())
    if mode == 'pg-restore-fails':
        sys.exit(1)
elif 'ps' in args and '--format' in args:
    if args[-2:] == ['{{.State}}|{{.Health}}', 'backend']:
        assert '-a' not in args and '--all' not in args
        if (root / 'backend').read_text() == 'v0.1.0':
            print('running|')  # rolling back to a release without a healthcheck
        elif mode == 'background-fails':
            print('running|unhealthy')
        elif mode == 'background-starting' and not (root / 'starting').exists():
            (root / 'starting').touch()
            print('running|starting')
        else:
            print('running|healthy')
        sys.exit(0)
    for service in args[args.index('--format') + 2:]:
        image = 'backend:preview-' if service == 'ai-preview' else service + ':'
        print(f"ghcr.io/x/{image}{(root / service).read_text()}")
elif 'FROM django_migrations' in command:
    if mode == 'unknown-migrations' and (root / 'up_count').exists():
        sys.exit(1)
    print('["core","new"]' if mode == 'changed-migrations' and (root / 'up_count').exists() else '["core","old"]')
elif args[-2:] == ['up', '-d'] or args[-4:] == ['up', '-d', 'backend', 'web']:
    counter = root / 'up_count'
    n = int(counter.read_text()) + 1 if counter.exists() else 1
    counter.write_text(str(n))
    if mode in ('start-fails', 'unknown-migrations', 'changed-migrations') and n == 1:
        print('recreation failed; old containers still serving', file=sys.stderr)
        sys.exit(1)
    version = os.environ.get('APP_VERSION') or [
        line.split('=', 1)[1] for line in (root / '.env').read_text().splitlines() if line.startswith('APP_VERSION=')][-1]
    (root / 'backend').write_text(version)
    (root / 'web').write_text('v0.9.9' if mode == 'wrong-web' or (mode == 'stale-web' and n == 1) else version)
    (root / 'ai-preview').write_text('v0.9.9' if mode == 'wrong-preview' or (mode == 'stale-preview' and n == 1) else version)
elif 'nc' in args or 'curl' in args:
    tls = 'curl' in args
    request = args[-1] if tls else ''
    if not tls:
        for line in sys.stdin:
            if not line.strip():
                break
            request += line
    with (root / 'health_requests').open('a') as f:
        f.write(json.dumps(request) + '\n')
    count = int((root / 'up_count').read_text()) if (root / 'up_count').exists() else 0
    path = '/api/auth/csrf/' if ' /api/auth/csrf/ ' in request else '/healthz'
    code = '204'
    if mode == 'unhealthy' and count == 1:
        code = '502'
    elif mode == 'redirect':
        code = '301'
    elif mode == 'tls-cert-failure':
        assert tls
        print('204', end='')  # even if a transport failure yields output, it must not pass
        sys.exit(60)
    elif mode in ('legacy-http', 'spa-only'):
        code = '200' if path == '/healthz' or mode == 'spa-only' else '204'
    if tls:
        print(code, end='')
    else:
        print('HTTP/1.1 ' + code + ' Test\r\nConnection: close\r\n')
        if code == '301':
            print('HTTP/1.1 204 Not the first status')
        sys.stdout.flush()
        sys.stdin.read()  # Compose exec waits for the caller to close stdin.
'''


class ServerScripts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'scripts').mkdir()
        (self.root / 'bin').mkdir()
        for name in ('update.sh', 'restore.sh', 'server-env.sh'):
            shutil.copyfile(ROOT / 'scripts' / name, self.root / 'scripts' / name)
        (self.root / 'scripts/backup.sh').write_text(
            'echo \'["backup.sh"]\' >>"$TEST_ROOT/calls"\n'
            '[ "$MODE" != backup-fails ] || exit 1\n'
            'case "$MODE" in INT|TERM|HUP) kill -"$MODE" "$PPID";; esac\n'
            '[ "$MODE" != missing-snapshot ] || exit 0\n'
            "echo 'snapshot abcdef12 saved'\n"
            '[ "$MODE" != incomplete-backup ] || exit 3\n')
        (self.root / 'repo').mkdir()
        (self.root / '.env').write_text(f'APP_VERSION=v0.1.0\nBACKUP_REPO={self.root / "repo"}\nBACKUP_PASSWORD=dummy\n')
        self.executable('docker', '#!' + sys.executable + '\n' + DOCKER)
        self.executable('git', '#!/bin/bash\n[ "$1" != symbolic-ref ] || echo main\nexit 0\n')
        self.executable('sleep', '#!/bin/bash\nexit 0\n')
        self.env = dict(os.environ, PATH=str(self.root / 'bin') + os.pathsep + os.environ['PATH'],
                        TEST_ROOT=str(self.root), SNAPSHOT_JSON=json.dumps([{'id': A, 'time': '2026-11-22T10:00:00Z'}]))
        # Do not inherit an operator's target-stack overrides.
        for key in ('ENV_FILE', 'COMPOSE_FILE', 'COMPOSE_PROJECT_NAME', 'APP_VERSION', 'MODE', 'HTTPS_DOMAIN', 'DJANGO_ALLOWED_HOSTS',
                    'SITE_NAS', 'OTHER_DIRS', 'LAB_NAS_ROOT'):
            self.env.pop(key, None)
        self.env['SITE_FILES'] = f'{self.root}/infra/docker-compose.prod.yml'  # the site is installed and running

    def executable(self, name, text):
        path = self.root / 'bin' / name
        path.write_text(text)
        path.chmod(0o755)

    def run_script(self, name, *args, mode=''):
        return subprocess.run(['bash', str(self.root / 'scripts' / name), *args],
                              env=dict(self.env, MODE=mode), text=True, capture_output=True, timeout=20)

    def calls(self, lookups=False):
        # lookups: server-env.sh reading the running site's Compose labels, which changes nothing
        calls = [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()] if (self.root / 'calls').exists() else []
        return [c for c in calls if lookups or (c[:2] not in (['ps', '-aq'], ['ps', '-a']) and c[:1] != ['inspect'])]

    def test_failed_start_cannot_succeed_from_old_healthy_endpoint(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='start-fails')
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotIn('已更新到', r.stdout)
        self.assertIn('APP_VERSION=v0.1.0', (self.root / '.env').read_text())
        self.assertEqual((self.root / 'up_count').read_text(), '2')
        calls = self.calls()
        up = [i for i, c in enumerate(calls) if c[-2:] == ['up', '-d']]
        self.assertFalse(any('nc' in c for c in calls[up[0] + 1:up[1]]))

    def test_successful_start_and_health_still_succeed(self):
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('已更新到 v0.2.0', r.stdout)

    def health_requests(self):
        return [json.loads(line) for line in (self.root / 'health_requests').read_text().splitlines()]

    def enable_tls(self):
        self.env['COMPOSE_FILE'] = 'infra/docker-compose.prod.yml:infra/docker-compose.https.yml'
        self.env['SITE_FILES'] = f'{self.root}/infra/docker-compose.prod.yml,{self.root}/infra/docker-compose.https.yml'
        with (self.root / '.env').open('a') as f:
            f.write('HTTPS_DOMAIN=lab.synthetic.test\nDJANGO_ALLOWED_HOSTS=legacy.test\n')

    def test_tls_update_and_restore_probe_real_https_listener_using_certificate_name(self):
        self.enable_tls()
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_script('restore.sh', A, '--db-only', '--yes')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.health_requests(), ['https://lab.synthetic.test/healthz'] * 2)
        probes = [c for c in self.calls() if 'curl' in c]
        self.assertEqual(len(probes), 2)
        for probe in probes:
            self.assertIn('lab.synthetic.test:443:127.0.0.1', probe)
            self.assertNotIn('--insecure', probe)
            self.assertNotIn('-L', probe)

    def test_tls_missing_target_config_is_rejected_before_pull_backup_or_stop(self):
        self.enable_tls()
        # Simulate a tag that has the overlay but lacks a bind-mounted template.
        self.executable('git', '#!/bin/bash\n[ "$1" != symbolic-ref ] || echo main\n'
                        '[[ "$*" != cat-file*"infra/nginx.https.conf.template" ]]\n')
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn('未停止网站', r.stderr)
        self.assertEqual(self.calls(), [])
        self.assertIn('APP_VERSION=v0.1.0', (self.root / '.env').read_text())

    def test_redirect_is_never_a_healthy_response_or_legacy_fallback(self):
        r = self.run_script('restore.sh', A, '--db-only', '--yes', mode='redirect')
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertTrue(self.health_requests())
        self.assertTrue(all(x.startswith('GET /healthz HTTP/1.1') for x in self.health_requests()))

    def test_tls_never_falls_back_to_plain_http_or_ignores_transport_errors(self):
        self.enable_tls()
        for mode in ('redirect', 'tls-cert-failure', 'spa-only'):
            with self.subTest(mode=mode):
                (self.root / 'health_requests').unlink(missing_ok=True)
                r = self.run_script('restore.sh', A, '--db-only', '--yes', mode=mode)
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertTrue(self.health_requests())
                self.assertEqual(set(self.health_requests()), {'https://lab.synthetic.test/healthz'})

    def test_legacy_plain_http_rollback_needs_backend_204_not_spa_200(self):
        for mode, result in [('legacy-http', 0), ('spa-only', 1)]:
            with self.subTest(mode=mode):
                (self.root / 'health_requests').unlink(missing_ok=True)
                r = self.run_script('restore.sh', A, '--db-only', '--yes', mode=mode)
                self.assertEqual(r.returncode, result, r.stderr)
                self.assertEqual([line.split()[1] for line in self.health_requests()[:2]],
                                 ['/healthz', '/api/auth/csrf/'])

    def test_site_is_stopped_before_the_rollback_backup(self):
        # A change saved after the backup would be lost when the rollback restores that backup.
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = self.calls()
        self.assertLess(calls.index(['compose', '--env-file', '.env', 'stop', 'backend']), calls.index(['backup.sh']))
        # web stays up for the progress page; Nginx re-resolves backend once the release starts
        self.assertFalse(any(c[-2:] == ['stop', 'web'] or c[-3:] == ['stop', 'backend', 'web'] for c in calls))
        self.assertIn(['compose', '--env-file', '.env', 'restart', 'web'], calls)

    def test_scripts_use_the_running_sites_compose_files(self):
        # A cron line names no overlay; the site's backend was created with the NAS overlay.
        site = f'{self.root}/infra/docker-compose.prod.yml,{self.root}/infra/docker-compose.nas.yml'
        (self.root / 'scripts/probe.sh').write_text(
            'source "$(dirname "$0")/server-env.sh"\necho "$COMPOSE_FILE|$COMPOSE_PROJECT_NAME"\n')
        self.env['SITE_FILES'] = site
        r = self.run_script('probe.sh')
        self.assertEqual(r.stdout.strip(), site.replace(',', ':') + '|lab', r.stderr)
        # The same files given (relative, as README writes them) are fine; fewer stop before anything else.
        self.env['COMPOSE_FILE'] = 'infra/docker-compose.prod.yml:infra/docker-compose.nas.yml'
        self.assertEqual(self.run_script('probe.sh').returncode, 0)
        self.env['COMPOSE_FILE'] = 'infra/docker-compose.prod.yml'
        r = self.run_script('probe.sh')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('不一致', r.stderr)
        self.assertEqual({c[0] for c in self.calls(lookups=True)}, {'ps', 'inspect'})

    def test_scripts_stop_when_the_site_is_unclear(self):
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        prod = f'{self.root}/infra/docker-compose.prod.yml'
        cases = [
            ('Docker not answering', {}, 'ps-fails', '查不到'),
            ('labels unreadable', {}, 'inspect-fails', '读不出'),
            ('two sites here', {'SITE_FILES': f'{prod}|lab;{prod}|trial'}, '', '两套网站'),
            ('another project named', {'COMPOSE_PROJECT_NAME': 'trial'}, '', '不是 trial'),
            # nothing here, and the project name is another checkout's site: its volumes would be used
            ('name taken elsewhere', {'SITE_FILES': '', 'COMPOSE_PROJECT_NAME': 'infra', 'OTHER_DIRS': '/srv/lab/infra'},
             '', '另一个目录（/srv/lab/infra）'),
            ('default name taken elsewhere', {'SITE_FILES': '', 'OTHER_DIRS': f'{self.root}/infra\n/srv/lab/infra'},
             '', '另一个目录（/srv/lab/infra）'),
        ]
        for name, env, mode, message in cases:
            for script, args in [('backup.sh', []), ('restore.sh', [A, '--yes']), ('update.sh', ['v0.2.0'])]:
                with self.subTest(name, script=script):
                    r = subprocess.run(['bash', str(self.root / 'scripts' / script), *args], env=dict(self.env, MODE=mode, **env),
                                       text=True, capture_output=True, timeout=20)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(message, r.stderr)
        self.assertTrue(all(c[-1] == 'config' for c in self.calls()))
        # Two sites here, one named: that one.
        self.env.update(SITE_FILES=f'{prod}|lab;{prod},{self.root}/infra/docker-compose.https.yml|trial',
                        COMPOSE_PROJECT_NAME='lab')
        self.assertEqual(self.run_script('backup.sh').returncode, 0)

    def test_no_backend_checks_the_project_selected_by_the_env_file(self):
        with (self.root / '.env').open('a') as config:
            config.write('COMPOSE_PROJECT_NAME=another-site\n')
        self.env.update(SITE_FILES='', COMPOSE_FILE='infra/docker-compose.prod.yml',
                        OTHER_PROJECT='another-site', OTHER_DIRS='/srv/elsewhere/infra')
        r = self.run_script('restore.sh', A, '--yes')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('another-site 是另一个目录', r.stderr)
        self.assertFalse(any('run' in c or 'stop' in c for c in self.calls()))

    def test_without_a_site_here_nothing_runs_on_the_defaults(self):
        # Never started or removed with down: on the defaults a NAS site would be backed up, restored or restarted on
        # the local volume. A new server is restored onto a site started first (README).
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        self.env['SITE_FILES'] = ''
        for script, args in [('backup.sh', []), ('restore.sh', [A, '--yes']), ('update.sh', ['v0.2.0'])]:
            r = self.run_script(script, *args)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('没有找到这个目录正在运行的网站', r.stderr)
        self.assertFalse(any(set(c) & {'run', 'stop', 'up', 'pull', 'exec', 'dump', 'backup', 'restore'} for c in self.calls()))
        self.assertEqual(self.run_script('restore.sh').returncode, 0)  # listing the snapshots changes nothing
        self.env['COMPOSE_FILE'] = 'infra/docker-compose.prod.yml'  # named by hand
        self.assertEqual(self.run_script('backup.sh').returncode, 0)
        r = self.run_script('restore.sh', A, '--db-only', '--yes')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_progress_for_the_web_page_only_when_the_agent_runs_the_update(self):
        status = self.root / 'status.json'
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(status.exists())
        self.env.update(LAB_UPDATE_STATUS=str(status), LAB_UPDATE_TARGET='v0.3.0', LAB_UPDATE_STARTED='1000')
        r = self.run_script('update.sh', 'v0.3.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(status.read_text()), {'state': 'running', 'step': 3, 'target': 'v0.3.0', 'started': 1000})

    def test_finished_update_keeps_the_images_of_two_releases(self):
        names = ['ghcr.io/x/web:', 'ghcr.io/x/backend:', 'ghcr.io/x/backend:preview-']
        old = [name + 'v0.0.9' for name in names]
        self.env['IMAGES'] = '\n'.join([*old, *(name + v for name in names for v in ('v0.1.0', 'v0.2.0')),
                                        'ghcr.io/x/backend:local', 'ghcr.io/x/web:<none>', 'ghcr.io/x/magpie:v0.0.9',
                                        'ghcr.io/y/web:v0.0.9', 'web:v0.0.9', 'postgres:17-alpine'])
        r = self.run_script('update.sh', 'v0.2.0', mode='unhealthy')
        self.assertIn('已退回 v0.1.0', r.stderr)
        self.assertFalse(any(c[0] == 'rmi' for c in self.calls()))
        r = self.run_script('update.sh', 'v0.2.0', mode='rmi-fails')  # a container still uses one of them
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c for c in self.calls() if c[0] == 'rmi'], [['rmi', *old]])

    def test_failed_image_listing_skips_cleanup_even_after_partial_output(self):
        self.env['IMAGES'] = 'ghcr.io/x/web:v0.0.9'
        r = self.run_script('update.sh', 'v0.2.0', mode='images-fail')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(any(c[0] == 'rmi' for c in self.calls()))
        self.assertIn('旧版本的镜像没有全部删掉', r.stderr)

    def test_failed_backup_restarts_the_old_version_without_updating(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='backup-fails')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('网站已重新启动', r.stderr)
        self.assertIn('APP_VERSION=v0.1.0', (self.root / '.env').read_text())
        self.assertEqual((self.root / 'web').read_text(), 'v0.1.0')

    def test_snapshot_printed_before_backup_error_cannot_authorize_update(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='incomplete-backup')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('snapshot abcdef12 saved', r.stdout)
        self.assertIn('网站已重新启动', r.stderr)
        self.assertEqual((self.root / 'up_count').read_text(), '1')
        self.assertEqual((self.root / 'backend').read_text(), 'v0.1.0')

    def test_interruption_during_backup_resumes_old_site(self):
        # HUP: the SSH session running the update dropped.
        for signal, code in [('INT', 130), ('TERM', 143), ('HUP', 129)]:
            with self.subTest(signal=signal):
                r = self.run_script('update.sh', 'v0.2.0', mode=signal)
                self.assertEqual(r.returncode, code, r.stderr)
                self.assertIn('网站已重新启动', r.stderr)
                self.assertEqual((self.root / 'web').read_text(), 'v0.1.0')

    def test_successful_backup_without_snapshot_resumes_old_site(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='missing-snapshot')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('快照编号', r.stderr)
        self.assertIn('网站已重新启动', r.stderr)

    def test_checkout_failure_after_stop_resumes_old_site(self):
        self.executable('git', '#!/bin/bash\n[ "$1" != symbolic-ref ] || echo main\n'
                        '[ "$*" != "checkout --quiet refs/tags/v0.2.0" ]\n')
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('网站已重新启动', r.stderr)
        self.assertEqual((self.root / 'web').read_text(), 'v0.1.0')

    def test_shell_version_does_not_override_release(self):
        self.env['APP_VERSION'] = 'v0.3.0'
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / 'web').read_text(), 'v0.2.0')
        self.assertEqual((self.root / 'ai-preview').read_text(), 'v0.2.0')

    def test_missing_preview_release_cannot_stop_the_site(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='missing-preview')
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(any(set(c) & {'stop', 'up', 'backup.sh'} for c in self.calls()))

    def test_stale_preview_fails_update_and_is_checked_on_rollback(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='stale-preview')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('已退回 v0.1.0', r.stderr)
        self.assertEqual((self.root / 'ai-preview').read_text(), 'v0.1.0')

    def test_wrong_preview_cannot_confirm_rollback(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='wrong-preview')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('ai-preview 镜像版本不匹配', r.stderr)
        self.assertNotIn('已退回', r.stderr)
        self.assertEqual((self.root / 'up_count').read_text(), '2')

    def test_env_write_failure_restores_checkout_and_old_version(self):
        (self.root / 'bin/git').unlink()

        def git(*args):
            return subprocess.check_output(['git', '-c', 'user.name=test', '-c', 'user.email=test@localhost',
                                            *args], cwd=self.root, text=True).strip()

        git('init', '-q', '-b', 'main')
        git('remote', 'add', 'origin', '.')
        git('add', 'scripts/update.sh')
        git('commit', '-qm', 'old release')
        git('tag', 'v0.1.0')
        git('checkout', '-q', '--detach')
        (self.root / 'scripts/update.sh').write_text('exit 42\n')
        git('commit', '-qam', 'new release replaces the running script')
        git('tag', 'v0.2.0')
        git('checkout', '-q', 'main')
        self.executable('sed', '#!/bin/bash\n/bin/sed "$@" || exit 1\n'
                        '[[ $1 != -i || $2 != *v0.2.0* ]]\n')
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('网站已重新启动', r.stderr)
        self.assertEqual(git('symbolic-ref', '--short', 'HEAD'), 'main')
        self.assertIn('APP_VERSION=v0.1.0', (self.root / '.env').read_text())
        self.assertEqual((self.root / 'web').read_text(), 'v0.1.0')

    def test_old_images_answering_is_not_an_update(self):
        self.env['APP_VERSION'] = 'v0.3.0'
        r = self.run_script('update.sh', 'v0.2.0', mode='stale-web')
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn('已更新到', r.stdout)
        self.assertIn('已退回 v0.1.0', r.stderr)
        self.assertEqual((self.root / 'backend').read_text(), 'v0.1.0')

    def test_healthy_wrong_web_image_cannot_confirm_rollback(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='wrong-web')
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn('已退回', r.stderr)
        self.assertEqual((self.root / 'up_count').read_text(), '2')

    def test_health_failure_still_rolls_back(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='unhealthy')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('已退回 v0.1.0', r.stderr)
        self.assertIn('APP_VERSION=v0.1.0', (self.root / '.env').read_text())

    def test_web_ready_before_background_workers(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='background-starting')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.health_requests()), 2)

    def test_unhealthy_background_workers_roll_back_to_legacy_backend(self):
        self.enable_tls()
        r = self.run_script('update.sh', 'v0.2.0', mode='background-fails')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('已退回 v0.1.0', r.stderr)
        self.assertEqual((self.root / 'backend').read_text(), 'v0.1.0')

    def test_unknown_migration_state_stops_rollback(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='unknown-migrations')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('无法核对数据库迁移', r.stderr)
        self.assertFalse(any('dump' in c or 'restore' in c for c in self.calls()))
        self.assertEqual((self.root / 'up_count').read_text(), '1')

    def test_latest_stays_pinned_when_new_backup_completes(self):
        # Both compact and pretty restic JSON; fake id text within an escaped path must not match.
        for indent in (None, 2):
            with self.subTest(indent=indent):
                self.env['SNAPSHOT_JSON'] = json.dumps([{'id': A, 'time': '2026-11-22T10:00:00Z',
                                                         'paths': ['a "id":"' + B + '"']}], indent=indent)
                r = self.run_script('restore.sh', 'latest', '--yes')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual((self.root / 'database_dump').read_text().strip(), 'database:' + A)
                self.assertEqual((self.root / 'files_snapshot').read_text(), A)
                self.assertNotIn('latest:/data', str(self.calls()))

    def test_restore_identifies_target_before_confirmation_and_with_yes(self):
        with (self.root / '.env').open('a') as config:
            config.write('SITE_URL=https://example.test\n')
        for flags in ([], ['--yes']):
            r = subprocess.run(['bash', str(self.root / 'scripts/restore.sh'), A[:8], *flags],
                               input='no\n', env=self.env, capture_output=True, text=True)
            self.assertEqual(r.returncode == 0, bool(flags), r.stderr)
            for item in (str(self.root), 'Compose 项目：lab', 'https://example.test', A, '2026-11-22T10:00:00Z'):
                self.assertIn(item, r.stdout)
            if not flags:
                self.assertFalse(any('stop' in call for call in self.calls()))

    def test_invalid_selection_never_stops_site(self):
        for value in ('[]', '[{"id":"bad"}]', json.dumps([{'id': A}, {'id': B}])):
            with self.subTest(value=value):
                self.env['SNAPSHOT_JSON'] = value
                r = self.run_script('restore.sh', 'latest', '--yes')
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(any('stop' in c for c in self.calls()))

    def test_snapshot_query_failure_never_stops_site_even_with_valid_output(self):
        r = self.run_script('restore.sh', 'latest', '--yes', mode='query-fails')
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(any('stop' in c for c in self.calls()))

    def test_database_from_before_is_kept_until_files_and_site_are_back(self):
        for mode in ('files-fail', 'unhealthy'):
            with self.subTest(mode=mode):
                (self.root / 'calls').unlink(missing_ok=True)
                (self.root / 'up_count').unlink(missing_ok=True)
                r = self.run_script('restore.sh', A, '--yes', mode=mode)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn('恢复前的数据库保留为 before_restore_', r.stderr)
                self.assertFalse(any('dropdb' in c and '"$OLD"' in c for c in map(' '.join, self.calls())))

    def test_successful_restore_drops_the_database_from_before_last(self):
        r = self.run_script('restore.sh', A, '--yes')
        self.assertEqual(r.returncode, 0, r.stderr)
        calls = [' '.join(c) for c in self.calls()]
        self.assertIn('dropdb', calls[-1])
        self.assertIn('"$OLD"', calls[-1])
        self.assertTrue(any('nc' in c for c in calls[:-1]))
        self.assertFalse(any('IF EXISTS' in c or '--if-exists' in c for c in calls))  # never drop a kept database
        sql = (self.root / 'codex_sql').read_text()
        self.assertLess(sql.index("DELETE FROM public.codex_access_deviceticket;"),
                        sql.index("DELETE FROM public.codex_access_handoff;"))
        self.assertIn("DELETE FROM public.agent_access_agentkey;", sql)
        self.assertIn("SET digest = NULL, suffix = '';", sql)
        self.assertIn('sync_pending = (monthly_tokens > 0)', sql)
        self.assertIn('SET unconfirmed_tokens = 0', sql)
        self.assertIn("jsonb_set(ai, '{interval}', '0'), next_probe_at = NULL", sql)

        self.assertFalse((self.root / 'run/codex/reconcile').exists())

    def test_restore_preserves_newer_or_unreadable_codex_mappings(self):
        for mode in ('codex-new-grant', 'codex-unreadable'):
            with self.subTest(mode=mode):
                r = self.run_script('restore.sh', A, '--yes', mode=mode)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn('用量归属待核对', r.stderr)
                self.assertTrue(any(p.name in r.stderr for p in (self.root / 'run/codex/reconcile').glob('before_restore_*')))
                self.assertFalse(any('dropdb' in ' '.join(c) for c in self.calls()))

    def test_failed_quota_reset_only_drops_the_staging_database(self):
        r = self.run_script('restore.sh', A, '--db-only', '--yes', mode='quota-reset-fails')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('本地 Codex', r.stderr)
        self.assertFalse(any('stop' in c for c in self.calls()))
        self.assertIn('dropdb -U "$POSTGRES_USER" "$NEW"', ' '.join(self.calls()[-1]))

    def test_failed_database_restore_never_stops_site(self):
        r = self.run_script('restore.sh', A, '--yes', mode='pg-restore-fails')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('当前的数据没有变化', r.stderr)
        calls = self.calls()
        self.assertFalse(any('stop' in c for c in calls))
        self.assertTrue('dropdb' in ' '.join(calls[-1]) and '"$NEW"' in ' '.join(calls[-1]))

    def test_explicit_id_db_only_reads_its_timestamp_and_skips_files(self):
        r = self.run_script('restore.sh', A, '--yes', '--db-only')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / 'database_dump').read_text().strip(), 'database:' + A)
        self.assertEqual([c[-1] for c in self.calls() if 'snapshots' in c], [A])
        self.assertFalse(any('restore' in c for c in self.calls()))
        self.assertFalse((self.root / 'files_snapshot').exists())


    def enable_nas(self, data):
        self.env['COMPOSE_FILE'] = 'infra/docker-compose.prod.yml:infra/docker-compose.nas.yml'
        self.env['SITE_FILES'] = f'{self.root}/infra/docker-compose.prod.yml,{self.root}/infra/docker-compose.nas.yml'
        self.env['SITE_NAS'] = str(data)
        data.mkdir(exist_ok=True)
        with (self.root / '.env').open('a') as f:
            f.write(f'LAB_NAS_ROOT={data}\n')

    def test_backup_restore_and_update_use_the_nas_directory_the_site_serves(self):
        # An old copy of the NAS disk keeps the storage id; a LAB_NAS_ROOT pointing at it must not be backed up or
        # restored into.
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        self.enable_nas(self.root / 'live-data')
        (self.root / 'old-copy').mkdir()
        for given in ('shell', 'env'):
            if given == 'shell':
                self.env['LAB_NAS_ROOT'] = str(self.root / 'old-copy')
            else:
                self.env.pop('LAB_NAS_ROOT')
                with (self.root / '.env').open('a') as f:
                    f.write(f'LAB_NAS_ROOT={self.root}/old-copy\n')
            for script, args in [('backup.sh', []), ('restore.sh', [A, '--yes']), ('update.sh', ['v0.2.0'])]:
                with self.subTest(given=given, script=script):
                    r = self.run_script(script, *args)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn('不是网站正在用的 NAS 目录', r.stderr)
        self.assertEqual([c for c in self.calls() if 'record_ops_run' not in c], [])  # the failed backup is shown
        self.env['SITE_NAS'] = str(self.root / 'old-copy')  # the site itself was moved there: then it is the one
        self.assertEqual(self.run_script('backup.sh').returncode, 0)

    def test_nas_attach_and_repo_must_not_overlap(self):
        self.enable_nas(self.root / 'repo')
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('不能相互嵌套', r.stderr)
        self.assertEqual(self.calls(), [])

    def test_nas_release_without_overlay_support_fails_before_any_docker(self):
        self.enable_nas(self.root / 'live-data')
        self.executable('git', '#!/bin/bash\n[[ "$*" != cat-file*refs/tags*v0.2.0*nas-restic.sh ]]\n')
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('不支持 NAS 主存储', r.stderr)
        self.assertEqual(self.calls(), [])

    def test_missing_upload_tree_does_not_stop_or_change_live_database(self):
        r = self.run_script('restore.sh', A, '--yes', mode='missing-file-tree')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('未停止网站', r.stderr)
        self.assertFalse(any('stop' in c or 'dump' in c or 'restore' in c for c in self.calls()))

    def test_restore_deletion_targets_only_attachment_tree(self):
        r = self.run_script('restore.sh', A, '--yes')
        self.assertEqual(r.returncode, 0, r.stderr)
        restore, = [c for c in self.calls() if 'restore' in c]
        self.assertEqual(restore[-4:], [A + ':/data/files', '--target', '/data/files', '--delete'])

    def test_preflight_failures_never_stop_or_start_anything(self):
        for mode in ('bad-repo', 'bad-compose'):
            with self.subTest(mode=mode):
                r = self.run_script('update.sh', 'v0.2.0', mode=mode)
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(any('stop' in c or 'up' in c for c in self.calls()))

    def test_no_implicit_init_when_repository_is_unreadable(self):
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        r = self.run_script('backup.sh', mode='bad-repo')
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(any('cat' in c for c in self.calls()))
        self.assertFalse(any('init' in c or 'exec' in c for c in self.calls()))

    def test_init_requires_an_existing_empty_directory(self):
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        (self.root / 'repo/existing').touch()
        r = self.run_script('backup.sh', '--init')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.calls(), [])
        (self.root / 'repo/existing').unlink()
        r = self.run_script('backup.sh', '--init')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.calls()), 1)
        self.assertIn('init', self.calls()[0])

    def test_missing_nas_mount_refuses_even_existing_directory(self):
        with (self.root / '.env').open('a') as f:
            f.write(f'BACKUP_MOUNTPOINT={self.root}\n')
        self.executable('mountpoint', '#!/bin/bash\nexit 1\n')
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        for script, args in [('backup.sh', []), ('backup.sh', ['--init']), ('restore.sh', []), ('update.sh', ['v0.2.0'])]:
            r = self.run_script(script, *args)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('未挂载', r.stderr)
        self.assertFalse(any('restic' in c or 'stop' in c for c in self.calls()))

    def configure_repository_pin(self, expected=None, mounted=True):
        if mounted:
            with (self.root / '.env').open('a') as f:
                f.write(f'BACKUP_MOUNTPOINT={self.root}\n')
            self.executable('mountpoint', '#!/bin/bash\nexit 0\n')
        if expected is not None:
            with (self.root / '.env').open('a') as f:
                f.write(f'BACKUP_REPO_ID={expected}\n')
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')

    def test_mounted_repository_requires_pin_except_explicit_bootstrap(self):
        self.configure_repository_pin()
        self.env['BACKUP_REPO_ID'] = A  # inherited value is not the deployment .env
        for script, args in [('backup.sh', []), ('restore.sh', [A]), ('update.sh', ['v0.2.0'])]:
            with self.subTest(script=script):
                r = self.run_script(script, *args)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn('BACKUP_REPO_ID', r.stderr)
        self.assertFalse(any('restic' in c or 'stop' in c or 'exec' in c for c in self.calls()))
        self.assertEqual(self.run_script('backup.sh', '--init').returncode, 0)
        r = self.run_script('backup.sh', '--repo-id')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), A)

    def test_wrong_repository_identity_rejected_before_effects(self):
        self.configure_repository_pin(A)
        self.env['BACKUP_REPO_ID'] = B
        r = self.run_script('backup.sh', '--init')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.calls(), [])
        for mode in ('other-repo', 'malformed-config', 'bad-repo'):
            for script, args in [('backup.sh', []), ('restore.sh', [A]), ('update.sh', ['v0.2.0'])]:
                with self.subTest(script=script, mode=mode):
                    r = self.run_script(script, *args, mode=mode)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertNotIn(A, r.stdout + r.stderr)
                    self.assertNotIn(B, r.stdout + r.stderr)
                    self.assertNotIn('untrusted backend diagnostics', r.stdout + r.stderr)
        self.assertTrue(any('cat' in c for c in self.calls()))
        self.assertFalse(any(set(c) & {'exec', 'stop', 'up', 'pull', 'init', 'dump', 'backup', 'restore', 'forget'}
                             for c in self.calls() if 'record_ops_run' not in c))

    def test_matching_pin_can_backup_and_is_not_logged(self):
        self.configure_repository_pin(A)
        r = self.run_script('backup.sh')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(A, r.stdout + r.stderr)
        calls = self.calls()
        digest_step = next(i for i, c in enumerate(calls) if 'cat' in c)
        db_step = next(i for i, c in enumerate(calls) if any('pg_dump' in arg for arg in c))
        self.assertLess(digest_step, db_step)
        self.assertTrue(any('backup' in c for c in calls))

    def records(self):
        return [c[c.index('record_ops_run') + 1:] for c in self.calls() if 'record_ops_run' in c]

    def test_backup_records_its_result_on_the_site(self):
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        r = self.run_script('backup.sh', 'before-v0.2.0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.count('snapshot abcdef12 saved'), 1)  # update.sh needs exactly one
        self.assertEqual(self.records(), [['backup', 'ok', '--snapshot', 'abcdef12', '--detail', '标签 before-v0.2.0']])
        # update.sh backs up with backend stopped, so this must be a one-off container, not exec.
        record = next(c for c in self.calls() if 'record_ops_run' in c)
        self.assertEqual(record[:8], ['compose', '--env-file', '.env', 'run', '--rm', '--no-deps', '-T', 'backend'])
        # The update's before-<version> snapshot survives that evening's daily run: everything from 14 days is kept.
        forget = next(c for c in self.calls() if 'forget' in c)
        self.assertEqual(forget[forget.index('forget'):], [
            'forget', '--host', 'lab', '--keep-within', '14d', '--keep-daily', '30', '--keep-monthly', '12', '--prune'])

    def test_backup_failure_and_interruption_are_recorded_with_the_step(self):
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        for mode, rc, step in [('bad-repo', 1, '检查备份仓库'), ('dump-fails', 1, '导出数据库'),
                               ('dump-int', 130, '导出数据库'), ('no-snapshot', 1, '写入备份仓库')]:
            with self.subTest(mode=mode):
                (self.root / 'calls').unlink(missing_ok=True)
                r = self.run_script('backup.sh', mode=mode)
                self.assertEqual(r.returncode, rc, r.stderr)
                [[kind, result, _, snap, _, detail]] = self.records()
                self.assertEqual((kind, result, snap), ('backup', 'failed', ''))
                self.assertIn(f'{step}失败', detail)
                self.assertIn(f'退出码 {rc}', detail)

    def test_failing_to_record_never_changes_the_backup_result(self):
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        r = self.run_script('backup.sh', mode='record-fails')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('没能记到网站上', r.stderr)

    def test_backup_records_temporary_storage_failure_before_dump(self):
        shutil.copyfile(ROOT / 'scripts/backup.sh', self.root / 'scripts/backup.sh')
        tmp = self.root / 'tmp'
        tmp.mkdir()
        self.env['TMPDIR'] = str(tmp)
        self.executable('mktemp', '#!/bin/bash\n[[ $1 == -d && $MODE == log ]] || exit 9\nexec /usr/bin/mktemp -d\n')
        for mode in ('directory', 'log'):
            with self.subTest(mode=mode):
                (self.root / 'calls').unlink(missing_ok=True)
                r = self.run_script('backup.sh', mode=mode)
                self.assertEqual(r.returncode, 9, r.stderr)
                [[kind, result, _, snap, _, detail]] = self.records()
                self.assertEqual((kind, result, snap), ('backup', 'failed', ''))
                self.assertIn('准备临时文件失败', detail)
                self.assertFalse(any('pg_dump' in ' '.join(c) for c in self.calls()))
                self.assertEqual(list(tmp.iterdir()), [])

    def test_optional_pin_also_verifies_non_mount_repo(self):
        self.configure_repository_pin(A, mounted=False)
        r = self.run_script('backup.sh', mode='other-repo')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('身份不符', r.stderr)
        self.assertFalse(any('exec' in c for c in self.calls()))

    def test_explicit_older_or_unproven_release_never_stops(self):
        r = self.run_script('update.sh', 'v0.0.9')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('降级', r.stderr)
        self.executable('git', '#!/bin/bash\n[ "$1" != merge-base ]\n')
        r = self.run_script('update.sh', 'v0.2.0')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('降级', r.stderr)
        self.assertEqual(self.calls(), [])

    def test_restore_swap_in_one_transaction_and_resume_only_known_original(self):
        for mode in ('swap-fails', 'swap-ambiguous'):
            with self.subTest(mode=mode):
                (self.root / 'calls').unlink(missing_ok=True)
                r = self.run_script('restore.sh', A, '--yes', mode=mode)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual((self.root / 'rename_sql').read_text().count('ALTER DATABASE'), 2)
                calls = self.calls()
                self.assertEqual(sum(any('--single-transaction' in a and 'psql' in a for a in c) for c in calls), 1)
                self.assertFalse(any('restore' in c for c in calls))
                self.assertEqual(any('up' in c for c in calls), mode == 'swap-fails')

    def test_changed_migrations_leave_live_data_and_target_checkout_for_recovery(self):
        r = self.run_script('update.sh', 'v0.2.0', mode='changed-migrations')
        self.assertNotEqual(r.returncode, 0)
        for detail in ('保持停止', 'v0.1.0', 'v0.2.0', 'abcdef12'):
            self.assertIn(detail, r.stderr)
        self.assertIn('APP_VERSION=v0.2.0', (self.root / '.env').read_text())
        self.assertEqual((self.root / 'up_count').read_text(), '1')
        self.assertTrue(any('stop' in c for c in self.calls()[self.calls().index(
            ['compose', '--env-file', '.env', 'up', '-d']) + 1:]))
        self.assertFalse(any('dump' in c or 'restore' in c for c in self.calls()))


@unittest.skipUnless(shutil.which('flock'), 'update-agent.sh needs flock (util-linux)')
class UpdateAgent(unittest.TestCase):
    """scripts/update-agent.sh with doubles for docker, update.sh, sleep and crontab."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for d in ('scripts', 'bin', 'run/update/request', 'run/update/status'):
            (self.root / d).mkdir(parents=True)
        for name in ('update-agent.sh', 'server-env.sh'):
            shutil.copyfile(ROOT / 'scripts' / name, self.root / 'scripts' / name)
        (self.root / '.env').write_text('APP_VERSION=v0.1.0\n')
        (self.root / 'scripts/update.sh').write_text(
            '[ -z "${COMPOSE_FILE:-}${COMPOSE_PROJECT_NAME:-}" ] || exit 9  # the agent\'s own lookup may be stale\n'
            'source "$(dirname "$0")/server-env.sh"; need_site; progress running 3\n'
            'printf "%s\\n" "$1" "$COMPOSE_FILE" "$COMPOSE_PROJECT_NAME" >>"$TEST_ROOT/updates"\n'
            '[ "$MODE" != update-fails ]\n')
        # HTTPS was switched on after the install: Compose recreated backend with the overlay, web kept its labels.
        files = f'{self.root}/infra/docker-compose.prod.yml,{self.root}/infra/docker-compose.https.yml'
        self.executable('docker', '#!/bin/bash\n'
                        f'[ "$1 $MODE" != "ps no-site" ] || exit 0\n'
                        f'if [ "$1" = ps ] && [[ "$*" == *"working_dir={self.root}/infra"* && "$*" == *oneoff=False* ]]; then\n'
                        '  [[ "$*" == *service=backend* ]] && echo b4c7e2d1; [[ "$*" == *service=web* ]] && echo 3f2a9c1d; exit 0\n'
                        'fi\n'
                        f'[ "$1 ${{@: -1}}" != "inspect b4c7e2d1" ] || echo "{files}|infra"\n'
                        f'[ "$1 ${{@: -1}}" != "inspect 3f2a9c1d" ] || echo "{self.root}/infra/docker-compose.prod.yml|infra"\n')
        # The first wait: the ops account clicks 立即更新 while junk is already lying in the request directory.
        self.executable('sleep', '#!/bin/bash\n: >"$TEST_ROOT/run/update/request/v0.2.0"\n')
        self.executable('crontab', '#!/bin/bash\n'
                        '[ "$1" = -l ] || { cat >"$TEST_ROOT/crontab"; exit; }\n'
                        'cat "$TEST_ROOT/crontab" 2>/dev/null || { echo "no crontab for tester" >&2; exit 1; }\n')
        self.env = dict(os.environ, PATH=str(self.root / 'bin') + os.pathsep + os.environ['PATH'], TEST_ROOT=str(self.root))
        for key in ('ENV_FILE', 'COMPOSE_FILE', 'COMPOSE_PROJECT_NAME', 'MODE', 'LAB_UPDATE_STATUS'):
            self.env.pop(key, None)

    def executable(self, name, text):
        path = self.root / 'bin' / name
        path.write_text(text)
        path.chmod(0o755)

    def run_agent(self, *args, mode=''):
        return subprocess.run(['bash', str(self.root / 'scripts/update-agent.sh'), *args],
                              env=dict(self.env, MODE=mode), text=True, capture_output=True, timeout=20)

    def status(self):
        return json.loads((self.root / 'run/update/status/status.json').read_text())

    def test_runs_only_a_release_name_with_the_running_sites_compose_files(self):
        request = self.root / 'run/update/request'
        secret = self.root / 'secret'
        secret.write_text('not for the backend')
        for junk in ('v0.2', 'v01.2.3', 'v0.3.0;reboot', 'v9.9.9.tmp'):
            (request / junk).touch()
        (request / 'v9.9.9').symlink_to(secret)  # a compromised backend points the agent elsewhere
        (request / 'v8.8.8').mkdir()
        r = self.run_agent()
        self.assertEqual(r.returncode, 0, r.stderr)
        target, files, project = (self.root / 'updates').read_text().splitlines()
        self.assertEqual(target, 'v0.2.0')
        self.assertEqual(files, f'{self.root}/infra/docker-compose.prod.yml:{self.root}/infra/docker-compose.https.yml')
        self.assertEqual(project, 'infra')
        self.assertEqual(list(request.iterdir()), [])
        self.assertEqual(secret.read_text(), 'not for the backend')
        self.assertEqual({k: v for k, v in self.status().items() if k != 'started'},
                         {'state': 'done', 'step': 3, 'target': 'v0.2.0'})
        self.assertTrue((self.root / 'run/update/status/agent').read_text().strip().isdigit())
        self.assertEqual(stat.S_IMODE((self.root / 'run/update').stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(request.stat().st_mode), 0o1777)  # the backend's uid may differ from ours

    def test_failure_is_shown_on_the_page(self):
        for mode, updates in [('update-fails', 1), ('no-site', 0)]:
            with self.subTest(mode=mode):
                (self.root / 'updates').unlink(missing_ok=True)
                r = self.run_agent(mode=mode)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertEqual(self.status()['state'], 'failed')
                lines = (self.root / 'updates').read_text().splitlines() if updates else []
                self.assertEqual(len(lines), 3 * updates)

    def test_install_adds_backup_and_agent_to_crontab_once(self):
        old = f"30 2 * * * cd '{self.root}' && PATH='/usr/bin:/bin' /bin/bash scripts/backup.sh >> '{self.root}-backup.log' 2>&1"
        (self.root / 'crontab').write_text('# mine\n' + old + '\n')  # pasted by hand from the old install message
        for _ in range(2):
            r = self.run_agent('--install')
            self.assertEqual(r.returncode, 0, r.stderr)
        lines = (self.root / 'crontab').read_text().splitlines()
        self.assertEqual(lines[:2], ['# mine', old])
        self.assertEqual(len(lines), 3)
        words = shlex.split(lines[2])
        self.assertEqual(words[:7], ['*'] * 5 + ['cd', str(self.root)])
        self.assertEqual(words[10:], ['scripts/update-agent.sh', '>>', 'run/update/update.log', '2>&1'])
        self.assertIn('已经有了', r.stdout)

    def test_install_leaves_a_crontab_it_cannot_read(self):
        mine = '0 3 * * * /opt/mine.sh\n'
        (self.root / 'crontab').write_text(mine)
        self.executable('crontab', '#!/bin/bash\n[ "$1" = -l ] || { cat >"$TEST_ROOT/crontab"; exit; }\n'
                        'echo "crontabs/me: Input/output error" >&2; exit 1\n')
        r = self.run_agent('--install')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.root / 'crontab').read_text(), mine)
        for text in ('Input/output error', 'scripts/backup.sh', 'scripts/update-agent.sh'):
            self.assertIn(text, r.stdout)

    def test_install_tells_similar_directories_apart(self):
        others = [f"30 2 * * * cd '{self.root}-old' && bash scripts/backup.sh >> '{self.root}-backup.log' 2>&1",
                  f'* * * * * cd {self.root}/old && bash scripts/update-agent.sh']
        (self.root / 'crontab').write_text('\n'.join(others) + '\n')
        for _ in range(2):
            r = self.run_agent('--install')
        lines = (self.root / 'crontab').read_text().splitlines()
        self.assertEqual(lines[:2], others)
        self.assertEqual(len(lines), 4)
        self.assertIn('已经有了', r.stdout)

    def test_install_recognises_its_own_lines_whatever_the_directory_is_called(self):
        odd = self.root / 'lab&co; "x"'
        shutil.copytree(self.root / 'scripts', odd / 'scripts')
        shutil.copy(self.root / '.env', odd)
        for _ in range(2):
            r = subprocess.run(['bash', str(odd / 'scripts/update-agent.sh'), '--install'],
                               env=self.env, text=True, capture_output=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len((self.root / 'crontab').read_text().splitlines()), 2)

    def test_install_recognises_lines_written_by_hand(self):
        for job in (f'cd {self.root} && bash scripts/backup.sh', f'cd "{self.root}/"; bash scripts/backup.sh',
                    f'/bin/bash {self.root}/scripts/backup.sh >> /var/log/lab.log', f'\t{self.root}/scripts/backup.sh'):
            with self.subTest(job=job):
                (self.root / 'crontab').write_text(f'30 2 * * * {job}\n')
                self.run_agent('--install')
                self.assertEqual((self.root / 'crontab').read_text().count('scripts/backup.sh'), 1)


if __name__ == '__main__':
    unittest.main()
