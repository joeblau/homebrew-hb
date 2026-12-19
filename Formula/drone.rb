class Drone < Formula
  desc "Per-user Mac worker for Pilot"
  homepage "https://blau.app/made"
  # Worker-only snapshot from the v0.0.5 base. The Pilot cask ships separately.
  url "https://github.com/openblau/made/archive/e4c4b5291bc76e3af8e4a271491f3570b0a22be0.tar.gz"
  version "0.0.5.1"
  sha256 "bf1af9a3134f9d5c9e0123b1266e4dc5e06c013e55175a73e5f1ef0eb758ae4f"

  depends_on macos: :tahoe
  depends_on "tmux"

  def install
    # Build the two tool targets from apple/project.yml without Pilot's app dependencies.
    bin.mkpath
    cd "apple/Sources" do
      flags = %w[-parse-as-library -swift-version 6 -O -whole-module-optimization]
      support = Dir["DroneSupport/*.swift"]
      system "xcrun", "swiftc", *flags, "-o", bin/"drone", *support, *Dir["DroneCLI/*.swift"]

      daemon = Dir["Droned/*.swift", "Drone/JobEngine/*.swift", "Shared/Drone*.swift"]
      daemon -= %w[Shared/DroneAgentDriver.swift Shared/DroneToolClient.swift]
      daemon += support - ["DroneSupport/DroneLaunchd.swift"]
      daemon << "Shared/PeerSyncAuthentication.swift"
      channel = %w[CryptoCore DeviceIdentity NoiseIKHandshake PacketCodec ReplayWindow SecurePairingStore]
      daemon += channel.map { |name| "Shared/SecureChannel/#{name}.swift" }
      system "xcrun", "swiftc", *flags, "-o", bin/"droned", *daemon

      # Drone's health check requires valid signatures on both architectures.
      %w[drone droned].each do |tool|
        system "codesign", "--force", "--sign", "-", "--options", "runtime", bin/tool
      end
    end
  end

  def caveats
    <<~EOS
      For a new worker, run `drone setup`. The defaults are ~/Developer/Drone and jobs only.
      To install optional agent tools, use `drone setup --install-agent-tools`.

      After an upgrade, let jobs finish before running the service refresh command.
        drone setup --no-pair --yes

      To pair or restore jobs access, run `drone pair --grant jobs` on the worker.
      Approve on both Macs only if their codes match.
      Before removing Drone, run `drone uninstall` to stop and remove the service.
    EOS
  end

  test do
    help = shell_output("#{bin}/drone --help")
    assert_match "drone setup", help
    assert_match "--install-agent-tools", help
    report = shell_output("#{bin}/drone --version")
    assert_match "drone #{version} ", report
    assert_equal report, shell_output("#{bin}/droned --version")
  end
end
