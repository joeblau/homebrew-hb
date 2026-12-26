class Drone < Formula
  desc "Per-user Mac worker for Pilot"
  homepage "https://blau.app/made"
  # Worker-only snapshot from the v0.0.5 base. The Pilot cask ships separately.
  url "https://github.com/openblau/made/archive/6654474b6031b17e8c0f986330e75e0e7e37142f.tar.gz"
  version "0.0.9"
  sha256 "57413366edcceffdb769a93eaf7ca0583a136273e5346d747ebeb22ef5f6a503"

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
