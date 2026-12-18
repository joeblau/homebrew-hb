cask "pilot" do
  version "0.0.5"
  sha256 "6ac32afe2aaf160cd6781dc36be3f5e733b26bb9002f3668e8d1faadb1a9a052"

  url "https://github.com/openblau/made/releases/download/v#{version}/Pilot.dmg"
  name "Pilot"
  desc "Native workspace for coding agents, terminals, and previews"
  homepage "https://blau.app/made"

  livecheck do
    url :url
    strategy :github_latest
  end

  auto_updates true
  depends_on macos: :tahoe

  app "Pilot.app"

  zap trash: [
    "~/Library/Application Support/Pilot",
    "~/Library/Caches/app.blau.pilot",
    "~/Library/Group Containers/K78G42H4U2.app.blau.pilot",
    "~/Library/HTTPStorages/app.blau.pilot",
    "~/Library/Preferences/app.blau.pilot.plist",
    "~/Library/Saved Application State/app.blau.pilot.savedState",
  ]
end
