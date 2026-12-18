class Drone < Formula
  desc "Per-user Mac worker for Pilot"
  homepage "https://blau.app/made"
  # Source snapshot 130 commits after v0.0.4, until the first Drone.zip release.
  url "https://github.com/openblau/made/archive/b32be9cdda9b50551382f0ea6e3599512b917a4a.tar.gz"
  version "0.0.4.130"
  sha256 "33ce02a0e2803c0e691b7954b353f042814b894e5d741765defe01ce3552e23e"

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
      Run `drone setup` to choose a workspace, start the worker and pair with Pilot.
      After upgrading, run `drone setup --no-pair` to refresh the service.
      Before removing Drone, run `drone uninstall` to stop and remove the service.
    EOS
  end

  test do
    assert_match "drone setup", shell_output("#{bin}/drone --help")
    assert_equal shell_output("#{bin}/drone --version"), shell_output("#{bin}/droned --version")
  end
end
