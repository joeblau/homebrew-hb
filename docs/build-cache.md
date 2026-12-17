# Shared Gradle + ccache HTTP build cache (`runner-build-cache`)

`runner-build-cache` runs a per-scope, authenticated HTTP/1.1 LRU build cache
for **Gradle (`HttpBuildCache`)** and **`ccache` (HTTP remote storage)** across
one Mac mini or an entire fleet of Mac minis over LAN or Tailscale.

Each scope (`--org` or `--repo`) gets its own non-root system LaunchDaemon
(`com.github.runner-build-cache-<slug>`), its own bounded cache directory under
`/opt/github-runner-build-cache/data/<slug>`, its own HTTP port, and its own
mode-0600 HTTP Basic Auth credentials. It requires **no Docker/Colima VM** and
uses Python 3 from the `runner-setup` formula.

## Why a separate cache from `runner-bazel-cache` and `runner-cache`

- `bazel-remote` enforces 64-character SHA-256 Bazel CAS/Action Cache routes
  and rejects Gradle's 32-character `HttpBuildCache` keys.
- `runner-cache` speaks S3, whereas both Gradle `HttpBuildCache` and `ccache`
  HTTP remote storage natively speak plain HTTP `GET`/`HEAD`/`PUT`/`DELETE`
  without third-party build plugins.

`runner-build-cache` serves two validated keyspaces on one daemon:

- `/gradle/<key>` — Gradle `HttpBuildCache` (2-character directory fanout)
- `/ccache/<segments>` — `ccache` HTTP remote storage (`layout=flat` or `layout=subdirs`)
- `/healthz` — unauthenticated liveness check (`200 {"ok": true}`)
- `/metrics` — authenticated JSON hit/miss/put/eviction counters

## Server installation (1 Mac mini)

`runner-build-cache` is included in `joeblau/hb/runner-setup`:

```sh
brew install joeblau/hb/runner-setup

# Loopback-only (single Mac):
runner-build-cache install --repo acme/monorepo --max-size 40

# Multi-Mac over Tailscale (recommended — encrypted WireGuard over LAN):
runner-build-cache install --repo acme/monorepo --bind tailscale --max-size 60

# Inspect non-secret settings and client join command:
runner-build-cache env --repo acme/monorepo
runner-build-cache status
```

`--bind` defaults to `127.0.0.1`. Passing `--bind tailscale` resolves the Mac's
Tailscale IPv4 address (`tailscale ip -4`) so sibling Mac minis reach the cache
over encrypted peer-to-peer LAN without exposing it to the public internet or
managing self-signed TLS certificates.

## Client installation (all other Mac minis)

Client mode is configuration-only (no daemon, no local data directory). Read
`USERNAME` and `PASSWORD` from the server's 0600 scope file under
`/opt/github-runner-build-cache/config/scopes/` and pipe them on stdin so
credentials never appear in `ps` or shell history:

```sh
printf 'USERNAME=%s\nPASSWORD=%s\n' "$USERNAME" "$PASSWORD" \
  | runner-build-cache client install --repo acme/monorepo \
      --endpoint 100.64.0.10 --port 9095 --no-tls
```

`--tls` (port 443) is the default; pass `--no-tls` only over a private LAN or
Tailscale tailnet. Credentials are stored literally (never shell-sourced) in a
0600 file under `/opt/github-runner-build-cache/config/clients/`.

## GitHub Actions workflow integration

`write-ci-config` reads the host's local 0600 server or client credentials
directly (never echoing secrets to logs, `GITHUB_ENV`, or `ps`) and writes
0600 Gradle init and/or `ccache` config files:

```yaml
- name: Configure shared build cache (Gradle + ccache)
  run: |
    if command -v runner-build-cache >/dev/null 2>&1; then
      runner-build-cache write-ci-config --repo "${GITHUB_REPOSITORY}" --if-configured \
        --gradle-init "$HOME/.gradle/init.d/ci-cache.gradle" \
        --ccache-conf "$RUNNER_TEMP/ccache.conf"
    fi
```

Then export `CCACHE_CONFIGPATH="$RUNNER_TEMP/ccache.conf"` and `USE_CCACHE=1`
(for CocoaPods / iOS) or pass `-DCMAKE_C_COMPILER_LAUNCHER=ccache` /
`-DCMAKE_CXX_COMPILER_LAUNCHER=ccache` (for Android NDK/CMake) alongside
`-Dorg.gradle.caching=true`.

With `--if-configured`, hosts that have not joined the cache skip cleanly and
keep building locally. Both `ccache` (`connect-timeout=2000`, `remote_only = false`)
and Gradle fall back cleanly to local disk cache if the cache server ever reboots.

## Disk cap & eviction

Each scope enforces its `--max-size GIB` cap automatically. Whenever a `PUT`
pushes total stored bytes past the cap, the daemon evicts least-recently-used
objects (by mtime, refreshed at most once every 60 seconds on reads) down to
90% of the cap. Writes stream to a temp file and atomically rename into place
so concurrent jobs never observe torn objects.

## Command reference

| Command | Behavior |
| --- | --- |
| `install (--org ORG \| --repo OWNER/REPO) [--bind ADDR\|tailscale] [--port N] [--max-size GIB]` | Install `ccache` if absent, generate 0600 Basic Auth credentials, write server + LaunchDaemon, wait for `/healthz`. |
| `start\|stop [--org ORG \| --repo OWNER/REPO]` | Start or stop one scope daemon (or all installed scopes). |
| `status [--json]` | Show server daemons, health, disk usage, live `/metrics` counters, and remote client health (no secrets). |
| `env [--org ORG \| --repo OWNER/REPO]` | Emit non-secret `RUNNER_BUILD_CACHE_*` vars on stdout and join/workflow snippets on stderr. |
| `client install (--org ORG \| --repo OWNER/REPO) --endpoint HOST [--port N] [--tls\|--no-tls] [--credentials-file PATH]` | Configure a remote client scope (no daemon). |
| `client env [--org ORG \| --repo OWNER/REPO]` | Print non-secret client vars on stdout and workflow snippet on stderr. |
| `client uninstall [--org ORG \| --repo OWNER/REPO] [--yes]` | Remove client config and managed credentials (remote server untouched). |
| `write-ci-config [--org ORG \| --repo OWNER/REPO] [--mode auto\|local\|client] [--if-configured] [--gradle-init PATH] [--ccache-conf PATH] [--connect-timeout-ms MS] [--push\|--no-push]` | Write mode-0600 Gradle init and/or `ccache` config files locally without printing credentials. |
| `uninstall [--org ORG \| --repo OWNER/REPO] [--yes] [--keep-data]` | Boot out and remove a scope daemon (and its cache/creds unless `--keep-data`). |
