cask "shortreel" do
  version "1.0.1"
  sha256 "8536262e69913c7fa5ccdadb282d07acd290242e3a67d3a218cd06f26dabc88e"

  url "https://github.com/joeblau/shortreel/releases/download/v#{version}/ShortReel-#{version}.zip"
  name "ShortReel"
  desc "View and control iPhones and Android devices over USB and Bluetooth"
  homepage "https://github.com/joeblau/shortreel"

  depends_on arch: :arm64
  depends_on macos: :sequoia

  app "ShortReel.app"

  caveats <<~EOS
    For Android support, install Android Platform Tools and enable USB debugging.
      brew install --cask android-platform-tools
    For iPhone setup, click the info button in ShortReel.
  EOS
end
