class Drone < Formula
  desc "Per-user Mac worker for Pilot"
  homepage "https://blau.app/made"
  # Worker-only snapshot from the v0.0.5 base. The Pilot cask ships separately.
  url "https://github.com/openblau/made/archive/bfd4e3d46fb7e7818d11b7fd92ddf44d892e2876.tar.gz"
  version "0.0.6"
  sha256 "6c8ab030484a44b3215fbd90985431210dea885d1029299aa7be46e62f508942"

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
      Easiest setup: in Pilot, open Settings > Drones, copy the setup or enroll command,
      and run it on this Mac. It pairs without comparing codes.

      Or run `drone setup` and approve the matching code on both Macs.
      A paired Pilot can use terminals, jobs, files, and Git in ~/Developer/Drone.
      To allow less, use `drone setup --permissions jobs`.
      To install optional agent tools, use `drone setup --install-agent-tools`.

      After an upgrade, let jobs finish before running the service refresh command.
        drone setup --no-pair --yes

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
