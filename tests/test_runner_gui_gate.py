"""The console session gate: runner-gui-gate, and how setup, health and
upgrade handle runners that start through it.

Jobs that open windows need the runner user's gui/<uid> launchd session. The
gate keeps a runner offline while that session is missing. launchctl, ps and
the login preferences are fakes; nothing here touches launchd.
"""
import getpass
import json
import os
from pathlib import Path
import plistlib
import signal
import subprocess
import tempfile
import time
import unittest

import test_runner_toolcache as setup_fixture

BIN = Path(__file__).resolve().parents[1] / "bin"
GATE = BIN / "runner-gui-gate"
OWNER = getpass.getuser()   # a real account, so `id -u` resolves it


class GateScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="runner-gui-gate-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        fakes = self.root / "fakes"
        fakes.mkdir()
        launchctl = fakes / "launchctl"
        launchctl.write_text('#!/bin/bash\necho "$*" >> "$TEST_ROOT/launchctl-calls"\n'
                             '[[ "$1" == print && -f "$TEST_ROOT/gui-session" ]]\n')
        launchctl.chmod(0o755)
        service = self.root / "service"
        service.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$TEST_ROOT/service-args"\n'
                           'echo "$$" > "$TEST_ROOT/service-pid"\nexit "${SERVICE_RC:-0}"\n')
        service.chmod(0o755)
        self.service = service
        self.marker = self.root / ".gui-gate"

    def start(self, *args, **env):
        return subprocess.Popen(
            [str(GATE), *args], cwd=self.root, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, "TEST_ROOT": str(self.root),
                 "PATH": f'{self.root / "fakes"}:{os.environ["PATH"]}',
                 "RUNNER_GUI_GATE_INTERVAL": "1", "RUNNER_GUI_GATE_SETTLE": "0", **env})

    def wait_for(self, path, seconds=10):
        deadline = time.time() + seconds
        while time.time() < deadline:
            if path.exists() and path.read_text().strip():
                return
            time.sleep(0.05)
        self.fail(f"{path.name} never appeared")

    def test_present_session_starts_the_service_at_once_as_the_same_process(self):
        (self.root / "gui-session").touch()
        gate = self.start("--", str(self.service), "--dir", "a b", SERVICE_RC="7")
        _, stderr = gate.communicate(timeout=10)
        self.assertEqual(gate.returncode, 7, stderr)           # the service's own status
        self.assertEqual((self.root / "service-args").read_text().splitlines(), ["--dir", "a b"])
        # exec, not a child: launchd must signal the service itself.
        self.assertEqual(int((self.root / "service-pid").read_text()), gate.pid)
        self.assertFalse(self.marker.exists())
        self.assertEqual(stderr, "")
        self.assertIn(f"print gui/{os.getuid()}", (self.root / "launchctl-calls").read_text())

    def test_missing_session_holds_the_service_until_it_appears(self):
        gate = self.start("--", str(self.service))
        self.wait_for(self.marker)
        self.assertEqual(int(self.marker.read_text()), gate.pid)
        time.sleep(1.5)                                          # at least one more check
        self.assertIsNone(gate.poll())
        self.assertFalse((self.root / "service-args").exists())
        (self.root / "gui-session").touch()
        _, stderr = gate.communicate(timeout=10)
        self.assertEqual(gate.returncode, 0, stderr)
        self.assertTrue((self.root / "service-args").exists())
        self.assertFalse(self.marker.exists())
        self.assertIn("holding the runner offline", stderr)
        self.assertIn("console session found", stderr)

    def test_stop_while_waiting_never_starts_the_service(self):
        gate = self.start("--", str(self.service), RUNNER_GUI_GATE_INTERVAL="30")
        self.wait_for(self.marker)
        began = time.time()
        gate.send_signal(signal.SIGTERM)
        _, stderr = gate.communicate(timeout=10)
        self.assertLess(time.time() - began, 5)                  # not after the 30s sleep
        self.assertEqual(gate.returncode, 143, stderr)
        self.assertFalse((self.root / "service-args").exists())
        self.assertFalse(self.marker.exists())

    def test_usage_errors_start_nothing(self):
        (self.root / "gui-session").touch()
        for args in ([], ["--"], [str(self.service)]):
            gate = self.start(*args)
            _, stderr = gate.communicate(timeout=10)
            self.assertEqual(gate.returncode, 2, args)
            self.assertIn("USAGE", stderr)
        self.assertFalse((self.root / "service-args").exists())
        gate = self.start("--help")
        _, stderr = gate.communicate(timeout=10)
        self.assertEqual(gate.returncode, 0)
        self.assertIn("USAGE", stderr)


class SetupGateTests(unittest.TestCase):
    setUp = setup_fixture.SetupToolCacheTests.setUp
    make_runner = setup_fixture.SetupToolCacheTests.make_runner
    HARNESS = setup_fixture.SetupToolCacheTests.HARNESS + r'''
GUI_GATE=1; GUI_GATE_BIN=/fixture/runner-gui-gate
LOGINWINDOW_PLIST="$TEST_ROOT/loginwindow"; KCPASSWORD="$TEST_ROOT/kcpassword"
defaults() { cat "$TEST_ROOT/autologin" 2>/dev/null; }
launchctl() { [[ "$1 $2" == "print gui/501" && -f "$TEST_ROOT/gui-session" ]]; }
'''

    def shell(self, body, **env):
        # The real gate is on PATH so setup can resolve it; nothing runs it.
        env.setdefault('PATH', f'{BIN}:{os.environ["PATH"]}')
        return setup_fixture.SetupToolCacheTests.shell(self, body, **env)

    GATE_ARGS = ['/fixture/runner-gui-gate', '--']
    DOCKER_ARGS = ['/fixture/runner-docker-builder', 'wait-colima', '--timeout', '120', '--']
    COLIMA = '''
COLIMA=1; DOCKER_HELPER=/fixture/runner-docker-builder
COLIMA_DOCKER_CONFIG="$TEST_ROOT/docker-config"; DOCKER_TIMEOUT=120
COLIMA_CONFIG_HOME="$TEST_ROOT/colima-home"
'''

    def read_plist(self, name='com.github.runner-1'):
        return plistlib.loads((self.plists / (name + '.plist')).read_bytes())

    def lines(self, name):
        path = self.root / name
        return path.read_text().splitlines() if path.exists() else []

    def existing_runner(self, arguments=None):
        self.make_runner(1)
        directory = self.runner_root / 'runner-1'
        (directory / '.runner').write_text(json.dumps(
            {'agentName': 'ci-runner-1', 'gitHubUrl': 'https://github.com/acme'}))
        config = {'Label': 'com.github.runner-1', 'UserName': 'fixture',
                  'WorkingDirectory': str(directory),
                  'ProgramArguments': arguments or [str(directory / 'bin/runsvc.sh')],
                  'EnvironmentVariables': {'HOME': str(self.root / 'home'), 'OPERATOR': 'keep me'}}
        (self.plists / 'com.github.runner-1.plist').write_bytes(plistlib.dumps(config))
        helper = self.root / 'upgrade'
        helper.write_text('#!/bin/bash\nprintf \'%s\\n\' "$*" >> "$TEST_ROOT/upgrade-calls"\n'
                          '[[ $1 != start ]] || touch "$TEST_ROOT/loaded-com.github.runner-1"\n')
        helper.chmod(0o755)
        return directory

    def test_new_runners_start_through_the_gate_outside_the_docker_gate(self):
        for index in (1, 2):
            self.make_runner(index)
        result = self.shell('configure_runner 1 || exit 91\n' + self.COLIMA + 'configure_runner 2 || exit 92')
        self.assertEqual(result.returncode, 0, result.stderr)
        runsvc = [str(self.runner_root / 'runner-1/bin/runsvc.sh')]
        self.assertEqual(self.read_plist()['ProgramArguments'], self.GATE_ARGS + runsvc)
        second = self.read_plist('com.github.runner-2')
        self.assertEqual(second['ProgramArguments'][:7], self.GATE_ARGS + self.DOCKER_ARGS)
        self.assertEqual(second['ProgramArguments'][7:], [str(self.runner_root / 'runner-2/bin/runsvc.sh')])
        for config in (self.read_plist(), second):
            self.assertTrue(config['RunAtLoad'])
            self.assertIs(config['KeepAlive'], True)
            self.assertEqual(config['UserName'], 'fixture')

    def test_skip_gui_writes_the_plain_service_command(self):
        self.make_runner(1)
        result = self.shell('parse_args --org acme --token x --skip-gui; configure_runner 1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_plist()['ProgramArguments'],
                         [str(self.runner_root / 'runner-1/bin/runsvc.sh')])

    def test_existing_runner_gains_the_gate_once_and_keeps_its_registration(self):
        directory = self.existing_runner()
        before = (directory / '.runner').read_bytes()
        result = self.shell('UPGRADE_BIN="$TEST_ROOT/upgrade"\nconfigure_runner 1 || exit 91\n'
                            'configure_runner 1 || exit 92')
        self.assertEqual(result.returncode, 0, result.stderr)
        config = self.read_plist()
        self.assertEqual(config['ProgramArguments'], self.GATE_ARGS + [str(directory / 'bin/runsvc.sh')])
        self.assertEqual(config['EnvironmentVariables']['OPERATOR'], 'keep me')
        self.assertEqual((directory / '.runner').read_bytes(), before)
        calls = self.lines('upgrade-calls')
        self.assertEqual(len(calls), 2, calls)                   # second run changes nothing
        self.assertTrue(calls[0].startswith('shutdown --runner 1'))
        self.assertTrue(calls[1].startswith('start --runner 1'))

    def test_existing_docker_gate_and_supervisor_arguments_survive(self):
        supervisor = ['/opt/homebrew/bin/runner-ephemeral', '--dir', 'x', '--org', 'acme', '--name', 'a b']
        self.existing_runner(self.DOCKER_ARGS + supervisor)
        result = self.shell('UPGRADE_BIN="$TEST_ROOT/upgrade"; DOCKER_HELPER=/fixture/runner-docker-builder\n'
                            'configure_runner 1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_plist()['ProgramArguments'],
                         self.GATE_ARGS + self.DOCKER_ARGS + supervisor)

    def test_skip_gui_removes_the_gate_from_an_existing_runner(self):
        directory = self.existing_runner()
        runsvc = [str(directory / 'bin/runsvc.sh')]
        plist = self.plists / 'com.github.runner-1.plist'
        config = plistlib.loads(plist.read_bytes())
        config['ProgramArguments'] = ['/old/bin/runner-gui-gate', '--'] + runsvc
        plist.write_bytes(plistlib.dumps(config))
        result = self.shell('UPGRADE_BIN="$TEST_ROOT/upgrade"; GUI_GATE=0; GUI_GATE_BIN=""; configure_runner 1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.read_plist()['ProgramArguments'], runsvc)

    def test_unresolved_gate_never_reaches_a_service(self):
        self.make_runner(1)
        result = self.shell('GUI_GATE_BIN=""; if configure_runner 1; then rc=0; else rc=1; fi; echo "rc=$rc"')
        self.assertIn('rc=1', result.stdout)
        self.assertIn('not absolute', result.stderr)
        self.assertFalse((self.plists / 'com.github.runner-1.plist').exists())
        self.assertFalse(any('bootstrap' in call for call in self.lines('sudo-calls')))

    PREPARE = ('GUI_GATE_BIN=""; if prepare_gui_gate; then rc=0; else rc=$?; fi; '
               'echo "rc=$rc gate=${GUI_GATE_BIN##*/}"')

    def test_setup_stops_without_automatic_login(self):
        (self.root / 'gui-session').touch()                      # logged in now is not enough
        for autologin, kcpassword in ((None, True), ('someone-else', True), ('fixture', False)):
            with self.subTest(autologin=autologin, kcpassword=kcpassword):
                for name in ('autologin', 'kcpassword'):
                    (self.root / name).unlink(missing_ok=True)
                if autologin:
                    (self.root / 'autologin').write_text(autologin + '\n')
                if kcpassword:
                    (self.root / 'kcpassword').touch()
                result = self.shell(self.PREPARE)
                self.assertIn('rc=1', result.stdout)
                self.assertIn('Automatic login is not on for fixture', result.stderr)
                self.assertIn('runner-bootstrap', result.stderr)
                self.assertIn('--skip-gui', result.stderr)
        self.assertEqual(self.lines('sudo-calls'), [])           # nothing was changed

    def test_setup_stops_without_a_console_session(self):
        (self.root / 'autologin').write_text('fixture\n')
        (self.root / 'kcpassword').touch()
        result = self.shell(self.PREPARE)
        self.assertIn('rc=1', result.stdout)
        self.assertIn('no console session (gui/501)', result.stderr)
        self.assertIn('restart this Mac', result.stderr)
        self.assertEqual(self.lines('sudo-calls'), [])

    def test_ready_host_resolves_the_gate_next_to_setup(self):
        (self.root / 'autologin').write_text('fixture\n')
        (self.root / 'kcpassword').touch()
        (self.root / 'gui-session').touch()
        result = self.shell(self.PREPARE)
        self.assertIn('rc=0 gate=runner-gui-gate', result.stdout, result.stderr)

    def test_skip_gui_needs_neither_login_nor_session(self):
        result = self.shell('parse_args --org acme --token x --skip-gui; ' + self.PREPARE)
        self.assertIn('rc=0 gate=', result.stdout, result.stderr)
        self.assertIn('--skip-gui', result.stderr)

    def test_environment_opt_out_matches_the_flag(self):
        # runner-autoscale runs setup with its own arguments.
        result = self.shell('parse_args --org acme --token x; ' + self.PREPARE,
                            RUNNER_SETUP_SKIP_GUI='1')
        self.assertIn('rc=0 gate=', result.stdout, result.stderr)
        result = self.shell('parse_args --org acme --token x; ' + self.PREPARE,
                            RUNNER_SETUP_SKIP_GUI='0')
        self.assertIn('rc=1', result.stdout)

    def test_main_stops_before_sudo_on_a_host_without_automatic_login(self):
        result = self.shell('''
detect_platform() { :; }; require_cmds() { :; }; detect_user() { :; }; detect_arch() { :; }
detect_host() { :; }; self_upgrade() { :; }
ensure_sudo() { echo reached-sudo; }
if main --org acme --token dummy; then rc=0; else rc=$?; fi; echo "rc=$rc"
''')
        self.assertIn('rc=1', result.stdout)
        self.assertNotIn('reached-sudo', result.stdout)
        self.assertFalse(list(self.plists.iterdir()))

    def watchdog(self, arguments, **extra):
        plist = self.plists / 'com.github.runner-health.plist'
        plist.write_bytes(plistlib.dumps(dict(
            {'Label': 'com.github.runner-health', 'ProgramArguments': arguments,
             'RunAtLoad': True, 'StartInterval': 300}, **extra)))
        (self.root / 'loaded-com.github.runner-health').touch()
        return plist

    def test_watchdog_setup_wrote_gains_the_restart_flag_and_is_reloaded(self):
        plist = self.watchdog(['/opt/homebrew/bin/runner-health', '--once'])
        result = self.shell('install_health_watchdog')
        self.assertEqual(result.returncode, 0, result.stderr)
        config = plistlib.loads(plist.read_bytes())
        self.assertEqual(config['ProgramArguments'],
                         ['/opt/homebrew/bin/runner-health', '--once', '--reboot-for-gui'])
        self.assertEqual(config['StartInterval'], 300)
        calls = self.lines('sudo-calls')
        bootout = calls.index('launchctl bootout system/com.github.runner-health')
        self.assertLess(bootout, calls.index(f'launchctl bootstrap system {plist}'))
        self.assertIn(f'chown root:wheel {plist}', calls)
        # A second run finds it current and reloads nothing.
        (self.root / 'sudo-calls').unlink()
        self.assertEqual(self.shell('install_health_watchdog').returncode, 0)
        self.assertFalse(any('bootout' in call or 'bootstrap' in call or call.startswith('cp ')
                             for call in self.lines('sudo-calls')))

    def test_skip_gui_watchdog_does_not_restart_the_host(self):
        plist = self.watchdog(['/opt/homebrew/bin/runner-health', '--once', '--reboot-for-gui'])
        result = self.shell('GUI_GATE=0; install_health_watchdog')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(plistlib.loads(plist.read_bytes())['ProgramArguments'],
                         ['/opt/homebrew/bin/runner-health', '--once'])
        plist.unlink()
        health = self.root / 'runner-health'
        health.write_text('#!/bin/bash\n')
        health.chmod(0o755)
        result = self.shell(f'GUI_GATE=0; RUNNER_HEALTH_LOGS="$TEST_ROOT/logs"; '
                            f'command() {{ echo "{health}"; }}; install_health_watchdog')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(plistlib.loads(plist.read_bytes())['ProgramArguments'], [str(health), '--once'])

    def test_operator_watchdog_is_never_rewritten(self):
        for arguments, extra in (
                (['/opt/homebrew/bin/runner-health', '--once', '--org', 'acme'], {}),
                (['/opt/homebrew/bin/runner-health', '--once', '--require-gui'], {}),
                (['/usr/local/bin/my-wrapper', '--once'], {}),
                (['/opt/homebrew/bin/runner-health', '--once'], {'Program': '/usr/local/bin/other'})):
            with self.subTest(arguments=arguments, extra=extra):
                plist = self.watchdog(arguments, **extra)
                before = plist.read_bytes()
                (self.root / 'sudo-calls').unlink(missing_ok=True)
                result = self.shell('install_health_watchdog')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(plist.read_bytes(), before)
                self.assertIn('written by an operator', result.stderr)
                self.assertFalse(any('bootout' in call for call in self.lines('sudo-calls')))


class HealthGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="runner-health-gate-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "plists").mkdir()
        (self.root / ".health").mkdir()
        diag = self.root / "runner-1/_diag"
        diag.mkdir(parents=True)
        (diag / "Runner_1.log").write_text("Listening for Jobs\n")
        self.plist(["/opt/homebrew/bin/runner-gui-gate", "--", "/x/bin/runsvc.sh"])

    def plist(self, arguments):
        with (self.root / "plists/com.github.runner-1.plist").open("wb") as f:
            plistlib.dump({"Label": "com.github.runner-1", "UserName": OWNER,
                           "ProgramArguments": arguments}, f)

    def waiting(self, pid):
        (self.root / "runner-1/.gui-gate").write_text(f"{pid}\n")

    def shell(self, body="parse_args --once; run_pass", **env):
        definitions = (BIN / "runner-health").read_text().rsplit('main "$@"', 1)[0]
        harness = r'''
trap - EXIT
PROG_NAME=runner-health
RUNNER_ROOT="$TEST_ROOT"
LAUNCH_DAEMON_DIR="$TEST_ROOT/plists"
STATE_DIR="$TEST_ROOT/.health"
LOGINWINDOW_PLIST="$TEST_ROOT/loginwindow"
SUDO=""
HOST_LABEL=fixture
WORK_TMPDIR="$TEST_ROOT"
REMEDIATION_TIMEOUT=2
sleep() { :; }
trace() { printf '%s\n' "$*" >> "$TEST_ROOT/trace"; }
launchctl() {
  trace "launchctl $*"
  case "$1 $2" in
    "print gui/$(id -u)") [[ -f "$TEST_ROOT/gui-session" ]] ;;
    "print system/com.github.runner-1") echo 'state = running' ;;
    *) return 0 ;;
  esac
}
ps() {
  if [[ "$1" == -p ]]; then command ps "$@"; return; fi
  cat "$TEST_ROOT/ps" 2>/dev/null || echo /sbin/launchd
}
defaults() { cat "$TEST_ROOT/autologin" 2>/dev/null; }
console_owner() { echo root; }
pgrep() { return 1; }
shutdown() { trace "shutdown $*"; }
curl() { trace "UNEXPECTED curl"; return 91; }
api_fetch() { API_ENABLED=0; }
alert() { trace "alert $1"; }
'''
        return subprocess.run(
            ["/bin/bash", "-c", definitions + "\n" + harness + "\n" + body],
            env=dict(os.environ, TEST_ROOT=str(self.root), **env),
            text=True, capture_output=True, timeout=20)

    def events(self):
        path = self.root / "trace"
        return path.read_text().splitlines() if path.exists() else []

    KICKSTART = "launchctl kickstart -k system/com.github.runner-1"

    def test_runner_waiting_behind_its_gate_is_reported_and_left_alone(self):
        self.waiting(os.getpid())
        # Its logs are old by design: the listener is not running.
        old = time.time() - 3600
        os.utime(self.root / "runner-1/_diag/Runner_1.log", (old, old))
        result = self.shell()
        self.assertEqual(result.returncode, 1, result.stderr)   # the runner is offline
        self.assertIn('event="gui_gate_waiting"', result.stdout)
        self.assertIn('action="none" result="waiting"', result.stdout)
        self.assertIn("WAITING (no console session", result.stdout)
        self.assertNotIn(self.KICKSTART, self.events())
        self.assertIn("alert runner-1", self.events())          # no host check to alert instead

    def test_host_check_carries_the_alert_for_waiting_runners(self):
        self.waiting(os.getpid())
        result = self.shell("parse_args --once --require-gui; run_pass")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual([e for e in self.events() if e.startswith("alert")], ["alert host"])

    def test_idle_listener_without_a_session_is_restarted_into_its_gate(self):
        result = self.shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.KICKSTART, self.events())
        self.assertIn('event="gui_session_missing"', result.stdout)
        self.assertIn('action="kickstart" result="remediated"', result.stdout)
        self.assertIn("listener held offline", result.stdout)

    def test_leftover_marker_from_a_dead_gate_does_not_count_as_waiting(self):
        dead = subprocess.Popen(["/usr/bin/true"])
        dead.wait()
        self.waiting(dead.pid)
        result = self.shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.KICKSTART, self.events())

    def test_running_job_is_never_interrupted(self):
        for process in (f"{self.root}/runner-1/bin/Runner.Worker", "bin/Runner.Worker"):
            with self.subTest(process=process):
                (self.root / "trace").unlink(missing_ok=True)
                (self.root / "ps").write_text(f"/sbin/launchd\n  {process}\n")
                result = self.shell()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn(self.KICKSTART, self.events())
                self.assertIn("a job is running", result.stderr)
                self.assertIn('event="check"', result.stdout)

    def test_stale_logs_do_not_restart_a_busy_runner_after_logout(self):
        (self.root / "ps").write_text(f"{self.root}/runner-1/bin/Runner.Worker\n")
        old = time.time() - 3600
        os.utime(self.root / "runner-1/_diag/Runner_1.log", (old, old))
        result = self.shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('busy=true action="none"', result.stdout)
        self.assertNotIn(self.KICKSTART, self.events())

        (self.root / "ps").unlink()
        result = self.shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.KICKSTART, self.events())

    def test_job_on_another_runner_does_not_keep_this_listener_up(self):
        (self.root / "ps").write_text(f"{self.root}/runner-10/bin/Runner.Worker\n")
        result = self.shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.KICKSTART, self.events())

    def test_present_session_and_ungated_runners_are_checked_as_before(self):
        (self.root / "gui-session").touch()
        result = self.shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('event="check"', result.stdout)
        (self.root / "gui-session").unlink()
        self.plist(["/x/bin/runsvc.sh"])
        result = self.shell()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('event="check"', result.stdout)
        self.assertNotIn(self.KICKSTART, self.events())

    def test_dry_run_reports_without_restarting_or_alerting(self):
        result = self.shell("parse_args --once --dry-run; run_pass")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('event="gui_session_missing"', result.stdout)
        self.assertIn('result="detected"', result.stdout)
        self.assertNotIn(self.KICKSTART, self.events())
        self.assertFalse([e for e in self.events() if e.startswith("alert")])


if __name__ == "__main__":
    unittest.main()
