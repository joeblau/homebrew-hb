# Homebrew Tap

```sh
brew tap joeblau/hb
```

## Apps

Install [Pilot](https://blau.app/made) ([openblau/made](https://github.com/openblau/made)), a native macOS workspace for coding agents, terminals, editors, and previews (macOS 26 or later, Apple silicon and Intel; auto-updates via Sparkle):

```sh
brew install --cask joeblau/hb/pilot
```

Install [ShortReel](https://github.com/joeblau/shortreel) to view and control multiple iPhones and Android devices from an Apple silicon Mac running macOS 15 or later.

```sh
brew install --cask joeblau/hb/shortreel
```

For Android devices, also install `brew install --cask android-platform-tools` if you do not already have the Android SDK.

## Command-line tools

| Formula | What it does | Docs |
| --- | --- | --- |
| `sr` | Local AI image super-resolution with Real-ESRGAN | [super-resolution](docs/super-resolution.md) |
| `runner-setup` | Provision and operate GitHub Actions self-hosted runners on macOS | [boot-startup](docs/boot-startup.md) |
| `agent-mcp` | MCP server that wraps any agent CLI (codex, claude, gemini, grok, kimi) | [agent-mcp](agent-mcp/README.md) |
| `appicon` | App icon generator | [joeblau/appicon](https://github.com/joeblau/appicon) |
| `simrecord` | iPhone Simulator recorder | [joeblau/simrecord](https://github.com/joeblau/simrecord) |
| `aicleanup` | Disable Apple Intelligence agents, Spotlight indexing and Time Machine bloat on macOS | `aicleanup --help` |
| `drone` | Per-user Mac worker for Pilot (`openblau/made`) | [drone rollout](https://github.com/openblau/made/blob/6654474b6031b17e8c0f986330e75e0e7e37142f/docs/drone-rollout.md) |

## Drone

On each worker Mac running macOS 26 or later, install the CLI and daemon
with the Xcode Command Line Tools available. Homebrew builds both from pinned source.

```sh
brew install joeblau/hb/drone
drone setup
```

New workers use `~/Developer/Drone`. A paired Pilot can use terminals, jobs, files,
and Git; to allow less, use `drone setup --permissions jobs`. To add optional
agent tools, use `drone setup --install-agent-tools`.

### Upgrade an existing worker

Let active jobs finish first. The LaunchAgent runs its own copy of Drone,
so refresh it after the Homebrew upgrade. Setup preserves the configured
workspace and permissions, except that a worker still on the jobs-only default
from before 0.0.6 moves to the new default.

```sh
brew update
brew upgrade joeblau/hb/drone
drone setup --no-pair --yes
drone --version
```

If Pilot needs approval, run `drone pair` on the worker. In
**Pilot → Settings → Drones**, choose **Pair** or **Pair Again** if available.
Compare the codes and approve on both Macs only if they match. A healthy
connection does not require pairing again.

If Homebrew prompts for trust, review [the formula](Formula/drone.rb) and
use `brew trust --formula joeblau/hb/drone` to trust just this package.

## Runner tooling

`runner-setup` installs these commands; each has a guide in [`docs/`](docs).
Prepare a new Mac, then add its runners:

```sh
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/joeblau/homebrew-hb/main/bin/runner-bootstrap)"
runner-setup --org ORG --token TOKEN --runners 2 --colima
```

To update existing runner Macs through Mosyle, use the
[root Custom Command script](docs/mosyle.md). It updates Homebrew and the runner
package, reruns bootstrap, and checks local runner health.

- `runner-bootstrap` — host setup: Homebrew, Brewfile, power, FileVault, SSH, Tailscale, auto-login, GUI readiness, keyboard navigation, Dock ([docs](docs/boot-startup.md))
- `runner-setup` / `runner-cleanup` — provision and tear down the runners themselves; `runner-cleanup --org ORG --keep-files` unregisters from an org and keeps the install ([docs](docs/boot-startup.md))
- `runner-ephemeral` — one-job runners ([docs](docs/ephemeral-runners.md))
- `runner-prune` — checkout cleanup that keeps warm caches ([docs](docs/disk-cleanup.md))
- `runner-health` — liveness and console-session watchdog with alerts, installed by `runner-setup` ([docs](docs/health-checks.md))
- `runner-gui-gate` — keeps a runner offline until its user has a console session; `runner-setup` puts it in front of every runner ([docs](docs/boot-startup.md))
- `runner-tailscale-guard` — reboots before the tailscaled kernel panic ([docs](docs/boot-startup.md))
- `runner-cache` — local S3 cache and Actions cache gateway ([docs](docs/cache-backend.md))
- `runner-bazel-cache` — Bazel remote cache ([docs](docs/bazel-cache.md))
- `runner-build-cache` — Gradle + ccache HTTP build cache with LAN/Tailscale client mode ([docs](docs/build-cache.md))
- `runner-sccache` — compiler caches ([docs](docs/compiler-cache.md))
- `runner-ramscratch` — RAM-backed build scratch ([docs](docs/ram-scratch.md))
- `runner-bench` — CI benchmark harness ([docs](docs/runner-performance.md))
- `runner-git-mirror` — local Git mirrors ([docs](docs/git-mirror.md))
- `runner-logs` — logs, metrics and dashboard ([docs](docs/log-aggregation.md))
- `runner-upgrade` — canary upgrades and rollback ([docs](docs/auto-upgrades.md))
- `runner-autoscale` — queue-aware scaling ([docs](docs/autoscaling.md))
- `runner-token` — short-lived registration tokens ([docs](docs/token-management.md))
- `runner-netisolate` — egress policy and VPN kill-switch ([docs](docs/network-isolation.md))
- `runner-docker-builder` — fast Docker builds ([docs](docs/docker-builds.md))
- `runner-mcp` — read-only MCP server for runner diagnostics ([docs](docs/agent-tools.md))
- `runner-agent` — Claude Code as a CI-fixing agent ([docs](docs/runner-agent.md))

## Development

Scripts live in `bin/`. Run the tests with:

```sh
python3 -m unittest discover -s tests
```
