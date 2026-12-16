import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "bin" / "update-pilot"


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class UpdatePilotTest(unittest.TestCase):
    def _make_harness(self, release_payload: dict, *, pilot_bytes=b"dmg-payload",
                      drone_bytes=b"drone-payload", bad_checksum=False,
                      existing_cask: str | None = None):
        tmp = Path(tempfile.mkdtemp(prefix="test-update-pilot-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        tap = tmp / "tap"
        (tap / "bin").mkdir(parents=True)
        shutil.copy2(SCRIPT, tap / "bin" / "update-pilot")
        if existing_cask is not None:
            (tap / "Casks").mkdir(parents=True)
            (tap / "Casks" / "pilot.rb").write_text(existing_cask)

        assets = tmp / "assets"
        assets.mkdir()
        (assets / "Pilot.dmg").write_bytes(pilot_bytes)
        pilot_sha = hashlib.sha256(pilot_bytes).hexdigest()
        if bad_checksum:
            pilot_sha = "0" * 64
        (assets / "Pilot.dmg.sha256").write_text(f"{pilot_sha}  Pilot.dmg\n")

        (assets / "Drone.zip").write_bytes(drone_bytes)
        drone_sha = hashlib.sha256(drone_bytes).hexdigest()
        (assets / "Drone.zip.sha256").write_text(f"{drone_sha}  Drone.zip\n")

        (tmp / "release.json").write_text(json.dumps(release_payload))
        tools = tmp / "tools"
        tools.mkdir()
        log = tmp / "calls.log"
        log.write_text("")

        _write_executable(tools / "gh", f"""#!/bin/bash
set -euo pipefail
echo "gh $*" >> "{log}"
if [[ "$1" == api ]]; then
  cat "{tmp / 'release.json'}"
  exit 0
fi
if [[ "$1 $2" == "release download" ]]; then
  dir=""
  patterns=()
  shift 3
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --dir) dir="$2"; shift 2 ;;
      --pattern) patterns+=("$2"); shift 2 ;;
      --repo) shift 2 ;;
      *) shift ;;
    esac
  done
  for p in "${{patterns[@]}}"; do
    cp "{assets}/$p" "$dir/$p"
  done
  exit 0
fi
exit 2
""")
        _write_executable(tools / "codesign", f"""#!/bin/bash
echo "codesign $*" >> "{log}"
exit 0
""")
        _write_executable(tools / "xcrun", f"""#!/bin/bash
echo "xcrun $*" >> "{log}"
exit 0
""")
        _write_executable(tools / "spctl", f"""#!/bin/bash
echo "spctl $*" >> "{log}"
exit 0
""")
        _write_executable(tools / "lipo", f"""#!/bin/bash
echo "lipo $*" >> "{log}"
exit 0
""")
        _write_executable(tools / "hdiutil", f"""#!/bin/bash
set -euo pipefail
echo "hdiutil $*" >> "{log}"
if [[ "$1" == attach ]]; then
  mnt=""
  while [[ $# -gt 0 ]]; do
    [[ "$1" == -mountpoint ]] && mnt="$2"
    shift
  done
  mkdir -p "$mnt/Pilot.app/Contents/MacOS" "$mnt/Pilot.app/Contents/Frameworks/Sparkle.framework"
  touch "$mnt/Pilot.app/Contents/MacOS/Pilot" "$mnt/Pilot.app/Contents/Info.plist"
fi
exit 0
""")
        _write_executable(tools / "ditto", f"""#!/bin/bash
set -euo pipefail
echo "ditto $*" >> "{log}"
if [[ "$1" == "-x" && "$2" == "-k" ]]; then
  dest="$4"
  mkdir -p "$dest/Drone.app"
  touch "$dest/drone" "$dest/droned"
fi
exit 0
""")
        version = release_payload["tag_name"].lstrip("v")
        _write_executable(tools / "plutil", f"""#!/bin/bash
set -euo pipefail
key="$2"
case "$key" in
  CFBundleShortVersionString) printf '%s\\n' "{version}" ;;
  LSMinimumSystemVersion) printf '26.0\\n' ;;
  SUFeedURL) printf 'https://github.com/openblau/made/releases/latest/download/appcast.xml\\n' ;;
  SUPublicEDKey) printf 'BIQoEzT2ALEKrU/qHI6ZCBZXrHMmq+GQxRgy9dCpEBg=\\n' ;;
  SUEnableInstallerLauncherService) printf 'true\\n' ;;
  *) exit 1 ;;
esac
""")

        env = os.environ.copy()
        env["PATH"] = f"{tools}:{env['PATH']}"
        return tap, env, log, pilot_sha, drone_sha

    def test_skips_release_without_pilot_dmg(self):
        tap, env, log, _, _ = self._make_harness({
            "tag_name": "v0.0.4",
            "assets": [{"name": "Cockpit-0.0.4-macOS.zip"}, {"name": "appcast.xml"}],
        })
        result = subprocess.run(
            [str(tap / "bin" / "update-pilot")],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("does not include Pilot.dmg", result.stdout)
        self.assertFalse((tap / "Casks" / "pilot.rb").exists())
        self.assertNotIn("release download", log.read_text())

    def test_updates_pilot_cask_and_drone_formula(self):
        tap, env, log, pilot_sha, drone_sha = self._make_harness({
            "tag_name": "v1.2.3",
            "assets": [
                {"name": "Pilot.dmg"},
                {"name": "Pilot.dmg.sha256"},
                {"name": "Drone.zip"},
                {"name": "Drone.zip.sha256"},
            ],
        })
        result = subprocess.run(
            [str(tap / "bin" / "update-pilot")],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        cask = (tap / "Casks" / "pilot.rb").read_text()
        formula = (tap / "Formula" / "drone.rb").read_text()
        self.assertIn('version "1.2.3"', cask)
        self.assertIn(f'sha256 "{pilot_sha}"', cask)
        self.assertIn("auto_updates true", cask)
        self.assertIn('url "https://github.com/openblau/made/releases/download/v#{version}/Pilot.dmg"', cask)
        self.assertIn('version "1.2.3"', formula)
        self.assertIn(f'sha256 "{drone_sha}"', formula)
        calls = log.read_text()
        self.assertIn("xcrun stapler validate", calls)
        self.assertIn("spctl --assess --type execute", calls)
        self.assertIn("lipo", calls)

    def test_rejects_checksum_mismatch(self):
        tap, env, _, _, _ = self._make_harness(
            {
                "tag_name": "v1.2.3",
                "assets": [{"name": "Pilot.dmg"}, {"name": "Pilot.dmg.sha256"}],
            },
            bad_checksum=True,
        )
        result = subprocess.run(
            [str(tap / "bin" / "update-pilot")],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)
        self.assertFalse((tap / "Casks" / "pilot.rb").exists())

    def test_rejects_downgrade(self):
        tap, env, _, _, _ = self._make_harness(
            {
                "tag_name": "v1.1.0",
                "assets": [{"name": "Pilot.dmg"}, {"name": "Pilot.dmg.sha256"}],
            },
            existing_cask='cask "pilot" do\n  version "1.2.0"\nend\n',
        )
        result = subprocess.run(
            [str(tap / "bin" / "update-pilot")],
            env=env, capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refusing to downgrade Pilot", result.stderr)


if __name__ == "__main__":
    unittest.main()
