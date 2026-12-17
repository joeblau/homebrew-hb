"""Regression and live HTTP integration tests for runner-build-cache."""

import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import tempfile
import time
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "runner-build-cache"


def scope_slug(kind, scope):
    digest = hashlib.sha256(f"{kind}:{scope}".lower().encode()).hexdigest()[:16]
    raw = scope.replace("/", "-") if kind == "repo" else scope
    slug = "".join(c if c.isalnum() else "-" for c in raw.lower())
    while "--" in slug:
        slug = slug.replace("--", "-")
    slug = slug.strip("-")
    return f"{kind}-{slug[:27]}-{digest}"


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class RunnerBuildCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="runner-build-cache-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for directory in ("config/scopes", "config/clients", "bin", "data", "logs"):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        self.slug = scope_slug("repo", "acme/monorepo")

    def shell(self, body, stdin_text=None):
        prelude = r'''
source "$1"
CACHE_ROOT="$2"
SCOPES_DIR="${CACHE_ROOT}/config/scopes"
CLIENTS_DIR="${CACHE_ROOT}/config/clients"
LAUNCH_DAEMON_DIR="${CACHE_ROOT}"
LOG_DIR="${CACHE_ROOT}/logs"
SERVER_PATH="${CACHE_ROOT}/bin/build-cache-server.py"
detect_platform() { :; }
detect_user() { REAL_USER="$(whoami)"; REAL_GROUP="$(id -gn)"; REAL_HOME="${HOME}"; }
require_cmds() { :; }
ensure_sudo() { :; }
ensure_ccache() { :; }
as_user() { "$@"; }
sudo() { printf 'Unexpected sudo invocation\n' >&2; return 90; }
brew() { printf 'Unexpected brew invocation\n' >&2; return 91; }
'''
        return subprocess.run(
            ["/bin/bash", "-c", prelude + "\n" + body, "test", str(SCRIPT), str(self.root)],
            input=stdin_text,
            text=True,
            capture_output=True,
            check=False,
        )

    def scope_fixture(
        self,
        slug=None,
        scope="acme/monorepo",
        bind="127.0.0.1",
        port="19095",
        size="40",
        username="bcache-fixture",
        password="fixture-secret-value",
    ):
        slug = slug or scope_slug("repo", scope)
        path = self.root / f"config/scopes/{slug}.env"
        path.write_text(
            "SCOPE_KIND=repo\n"
            f"SCOPE={scope}\n"
            f"SCOPE_SLUG={slug}\n"
            f"BIND_ADDR={bind}\n"
            f"PORT={port}\n"
            f"MAX_SIZE_GIB={size}\n"
            "PYTHON_BIN=python3\n"
            f"USERNAME={username}\n"
            f"PASSWORD={password}\n"
            "CREATED_AT=2026-01-01T00:00:00Z\n"
        )
        os.chmod(path, 0o600)
        return path

    def test_help_and_unknown_command_exit_codes(self):
        result = subprocess.run(
            ["/bin/bash", str(SCRIPT), "--help"], text=True, capture_output=True, check=False
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("USAGE:", result.stderr)

        bad = subprocess.run(
            ["/bin/bash", str(SCRIPT), "bogus"], text=True, capture_output=True, check=False
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn("Unknown command", bad.stderr)

    def test_env_emits_urls_and_never_leaks_credentials(self):
        self.scope_fixture(bind="100.64.0.10", port="19095", size="60")
        res = self.shell("parse_args env --repo acme/monorepo; cmd_env")
        self.assertEqual(res.returncode, 0, res.stderr)
        kv = dict(line.split("=", 1) for line in res.stdout.splitlines())
        self.assertEqual(kv["RUNNER_BUILD_CACHE_ENDPOINT"], "100.64.0.10")
        self.assertEqual(kv["RUNNER_BUILD_CACHE_PORT"], "19095")
        self.assertEqual(kv["RUNNER_BUILD_CACHE_SCHEME"], "http")
        self.assertEqual(kv["RUNNER_BUILD_CACHE_MAX_SIZE_GIB"], "60")
        self.assertEqual(kv["RUNNER_BUILD_CACHE_GRADLE_URL"], "http://100.64.0.10:19095/gradle/")
        self.assertEqual(kv["RUNNER_BUILD_CACHE_CCACHE_URL"], "http://100.64.0.10:19095/ccache/")
        for secret in ("bcache-fixture", "fixture-secret-value"):
            self.assertNotIn(secret, res.stdout + res.stderr)

    def test_client_install_handles_literal_metacharacters_without_shell_exec(self):
        marker = self.root / "pwned"
        tricky_pass = f"p$'a\"b`touch {marker}`$(touch {marker})|%=@ space"
        stdin_payload = f"USERNAME=bcache-client\nPASSWORD={tricky_pass}\n"
        res = self.shell(
            "parse_args client install --repo acme/monorepo --endpoint 100.64.0.10 --port 9095 --no-tls; cmd_client",
            stdin_text=stdin_payload,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(marker.exists(), "Credential parsing executed shell metacharacters!")
        self.assertNotIn(tricky_pass, res.stdout + res.stderr)

        creds = self.root / f"config/clients/{self.slug}.creds"
        self.assertEqual(os.stat(creds).st_mode & 0o777, 0o600)

        # client env must not leak credentials and must report exact endpoints
        env_res = self.shell("parse_args client env --repo acme/monorepo; cmd_client")
        self.assertEqual(env_res.returncode, 0, env_res.stderr)
        self.assertNotIn(tricky_pass, env_res.stdout + env_res.stderr)
        kv = dict(line.split("=", 1) for line in env_res.stdout.splitlines())
        self.assertEqual(kv["RUNNER_BUILD_CACHE_GRADLE_URL"], "http://100.64.0.10:9095/gradle/")
        self.assertEqual(kv["RUNNER_BUILD_CACHE_CCACHE_URL"], "http://100.64.0.10:9095/ccache/")

        # write-ci-config escapes Groovy + URL-encodes ccache credentials and writes mode 0600
        gradle_out = self.root / "out/ci-cache.gradle"
        ccache_out = self.root / "out/ccache.conf"
        ci_res = self.shell(
            f"parse_args write-ci-config --repo acme/monorepo "
            f"--gradle-init {shlex.quote(str(gradle_out))} "
            f"--ccache-conf {shlex.quote(str(ccache_out))} --no-push; cmd_write_ci_config"
        )
        self.assertEqual(ci_res.returncode, 0, ci_res.stderr)
        self.assertFalse(marker.exists())
        self.assertNotIn(tricky_pass, ci_res.stdout + ci_res.stderr)
        self.assertEqual(os.stat(gradle_out).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(ccache_out).st_mode & 0o777, 0o600)

        gradle_text = gradle_out.read_text()
        self.assertIn("remote(HttpBuildCache)", gradle_text)
        self.assertIn("allowInsecureProtocol = true", gradle_text)
        self.assertIn("push = false", gradle_text)
        self.assertIn("username = 'bcache-client'", gradle_text)
        self.assertIn("p$\\'a\"b", gradle_text)

        ccache_text = ccache_out.read_text()
        self.assertIn("layout=subdirs|connect-timeout=2000|read-only", ccache_text)
        # Raw pipe in password must be percent-encoded so it cannot split ccache options
        remote_line = [l for l in ccache_text.splitlines() if l.startswith("remote_storage = ")][0]
        self.assertEqual(remote_line.count("|"), 3)
        self.assertIn("%7C", remote_line)

    def test_write_ci_config_if_configured_exits_zero_when_absent(self):
        gradle_out = self.root / "out/absent.gradle"
        res = self.shell(
            f"parse_args write-ci-config --repo acme/monorepo --if-configured "
            f"--gradle-init {shlex.quote(str(gradle_out))}; cmd_write_ci_config"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(gradle_out.exists())

    def test_bind_validation_and_port_allocation(self):
        bad_bind = self.shell('resolve_and_validate_bind "not-an-ip;id"')
        self.assertEqual(bad_bind.returncode, 2)

        ok_bind = self.shell('resolve_and_validate_bind "100.64.1.2"')
        self.assertEqual(ok_bind.returncode, 0)
        self.assertEqual(ok_bind.stdout, "100.64.1.2")

        self.scope_fixture(scope="acme/a", port="9095")
        next_port = self.shell('allocate_port ""')
        self.assertEqual(next_port.returncode, 0)
        self.assertEqual(next_port.stdout.strip(), "9096")

        dup_port = self.shell('allocate_port "9095"')
        self.assertEqual(dup_port.returncode, 2)

    def test_distinct_scopes_never_collide(self):
        scopes = ["a-b/c", "a/b-c", "a/b_c", "a/b.c", "a/" + "x" * 90, "a/" + "x" * 89 + "y"]
        slugs = set()
        for scope in scopes:
            res = self.shell(f"parse_args env --repo {shlex.quote(scope)}; resolve_scope; printf '%s' \"$SCOPE_SLUG\"")
            self.assertEqual(res.returncode, 0, res.stderr)
            slugs.add(res.stdout)
        self.assertEqual(len(slugs), len(scopes))

    def test_live_http_server_gradle_ccache_auth_and_lru_eviction(self):
        # Generate the embedded server script and run it live on an ephemeral loopback port.
        gen = self.shell("write_server_script")
        self.assertEqual(gen.returncode, 0, gen.stderr)
        server_py = self.root / "bin/build-cache-server.py"
        self.assertTrue(server_py.exists())

        port = free_port()
        cfg = self.scope_fixture(port=str(port), username="u1", password="s3cret!password")
        data_dir = self.root / "data" / self.slug
        data_dir.mkdir(parents=True, exist_ok=True)

        # Tiny 10 KB cap to deterministically test LRU eviction.
        proc = subprocess.Popen(
            ["python3", str(server_py), "--config", str(cfg), "--data-dir", str(data_dir), "--max-bytes", "10240"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        def _stop_proc():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            finally:
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

        self.addCleanup(_stop_proc)

        # Wait for /healthz
        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
                conn.request("GET", "/healthz")
                resp = conn.getresponse()
                body = resp.read()
                conn.close()
                if resp.status == 200 and json.loads(body)["ok"] is True:
                    break
            except OSError:
                time.sleep(0.05)
        else:
            self.fail(f"Server did not become healthy: {proc.stderr.read()}")

        auth = {"Authorization": "Basic " + base64.b64encode(b"u1:s3cret!password").decode("ascii")}
        bad_auth = {"Authorization": "Basic " + base64.b64encode(b"u1:wrong").decode("ascii")}

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        self.addCleanup(conn.close)

        # 1. Auth enforcement
        conn.request("GET", "/gradle/0123456789abcdef0123456789abcdef")
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 401)

        conn.request("GET", "/metrics", headers=bad_auth)
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 401)

        # 2. Path traversal & bad namespace rejection
        for bad_path in ("/gradle/../etc/passwd", "/ccache/a/../b", "/unknown/key", "/gradle/a/b"):
            conn.request("GET", bad_path, headers=auth)
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 400, f"Expected 400 for {bad_path}")

        # 3. Gradle 32-char MD5 key miss -> PUT -> HEAD -> GET -> DELETE
        gkey = "/gradle/0123456789abcdef0123456789abcdef"
        conn.request("GET", gkey, headers=auth)
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 404)

        payload = b"gradle-cached-archive-bytes" * 40
        conn.request("PUT", gkey, body=payload, headers={**auth, "Content-Length": str(len(payload))})
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 204)

        conn.request("HEAD", gkey, headers=auth)
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 200)
        self.assertEqual(int(r.getheader("Content-Length")), len(payload))

        conn.request("GET", gkey, headers=auth)
        r = conn.getresponse()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.read(), payload)

        # 4. ccache layout=subdirs PUT (chunked) + GET
        ckey = "/ccache/a/b/cdef0123456789-1234R"
        chunk_body = b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n"
        conn.request("PUT", ckey, body=chunk_body, headers={**auth, "Transfer-Encoding": "chunked"})
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 204)

        conn.request("GET", ckey, headers=auth)
        r = conn.getresponse()
        self.assertEqual(r.status, 200)
        self.assertEqual(r.read(), b"hello world")

        # 5. LRU eviction past 10 KB cap: seed 3 older entries (4 KB each) -> oldest gets evicted
        for i in range(3):
            k = f"/gradle/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa0{i}"
            blob = bytes([65 + i]) * 4096
            conn.request("PUT", k, body=blob, headers={**auth, "Content-Length": str(len(blob))})
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 204)
            # Stagger mtimes cleanly so ordering is deterministic
            p = data_dir / "gradle" / "aa" / f"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa0{i}"
            if p.exists():
                t = 1_700_000_000 + i * 100
                os.utime(p, (t, t))

        # Push one more 4 KB entry to exceed 10 KB cap and trigger LRU eviction
        conn.request("PUT", "/gradle/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbb01", body=b"Z" * 4096, headers={**auth, "Content-Length": "4096"})
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 204)

        conn.request("GET", "/metrics", headers=auth)
        r = conn.getresponse()
        metrics = json.loads(r.read())
        self.assertEqual(r.status, 200)
        self.assertLessEqual(metrics["total_bytes"], 10240)
        self.assertGreaterEqual(metrics["evictions"], 1)
        self.assertGreaterEqual(metrics["gradle"]["hits"], 1)
        self.assertGreaterEqual(metrics["ccache"]["hits"], 1)

        # 6. DELETE removes existing entry and returns 404 on repeat
        conn.request("DELETE", ckey, headers=auth)
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 204)

        conn.request("DELETE", ckey, headers=auth)
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 404)

        # 7. Expect: 100-continue rejects unauthorized immediately and accepts authorized
        with socket.create_connection(("127.0.0.1", port), timeout=3) as raw_sock:
            raw_sock.sendall(
                b"PUT /gradle/cccccccccccccccccccccccccccccccc HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Expect: 100-continue\r\n"
                b"Content-Length: 4\r\n\r\n"
            )
            head = raw_sock.recv(1024)
            self.assertIn(b"401", head)

        with socket.create_connection(("127.0.0.1", port), timeout=3) as raw_sock:
            auth_val = auth["Authorization"].encode("ascii")
            raw_sock.sendall(
                b"PUT /gradle/cccccccccccccccccccccccccccccccc HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Authorization: " + auth_val + b"\r\n"
                b"Expect: 100-continue\r\n"
                b"Content-Length: 4\r\n\r\n"
            )
            cont = raw_sock.recv(1024)
            self.assertIn(b"100 Continue", cont)
            raw_sock.sendall(b"test")
            final = raw_sock.recv(1024)
            self.assertIn(b"204", final)

        # 8. status --json reports live server metrics + client health without leaking secrets
        client_res = self.shell(
            f"parse_args client install --repo acme/other --endpoint 127.0.0.1 --port {port} --no-tls; cmd_client",
            stdin_text="USERNAME=u1\nPASSWORD=s3cret!password\n",
        )
        self.assertEqual(client_res.returncode, 0, client_res.stderr)

        status_res = self.shell(
            "daemon_loaded_n() { return 0; }; parse_args status --json; cmd_status"
        )
        self.assertEqual(status_res.returncode, 0, status_res.stderr)
        self.assertNotIn("s3cret!password", status_res.stdout + status_res.stderr)
        status_json = json.loads(status_res.stdout)
        self.assertEqual(status_json["tool"], "runner-build-cache")
        self.assertTrue(status_json["installed"])
        self.assertEqual(len(status_json["scopes"]), 1)
        self.assertTrue(status_json["scopes"][0]["healthy"])
        self.assertIsNotNone(status_json["scopes"][0]["metrics"])
        self.assertEqual(len(status_json["clients"]), 1)
        self.assertTrue(status_json["clients"][0]["healthy"])
        self.assertTrue(status_json["clients"][0]["credentials_present"])


if __name__ == "__main__":
    unittest.main()
