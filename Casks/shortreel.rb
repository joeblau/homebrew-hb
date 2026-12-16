cask "shortreel" do
  version "1.0.0"
  sha256 "14fb842f3674ea21ba78ebd37d87c01c8a70ce56d1238d4d3494f463a36bd94d"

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
