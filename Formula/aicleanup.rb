# typed: false
# frozen_string_literal: true

class Aicleanup < Formula
  desc "Disable Apple Intelligence agents, Spotlight indexing and Time Machine bloat"
  homepage "https://github.com/joeblau/homebrew-hb"
  url "https://github.com/joeblau/homebrew-hb/archive/refs/tags/aicleanup-v1.0.0.tar.gz"
  version "1.0.0"
  sha256 "e4042bb5c4421665a3d391c06268a74b9e611da4542956f11035030267aeee78"
  license "MIT"
  head "https://github.com/joeblau/homebrew-hb.git", branch: "main"

  depends_on :macos

  def install
    bin.install "bin/aicleanup"
  end

  def caveats
    <<~EOS
      Check what needs fixing (read-only):
        aicleanup

      Apply all fixes (prompts for sudo for Spotlight/Time Machine):
        aicleanup --fix

      Skip the background agents (Siri, suggestions, Screen Time, ...):
        aicleanup --fix --light
    EOS
  end

  test do
    assert_match "aicleanup #{version}", shell_output("#{bin}/aicleanup --version")
    assert_match "Usage:", shell_output("#{bin}/aicleanup --help")
    assert_match "Unknown option", shell_output("#{bin}/aicleanup --bogus 2>&1", 2)
  end
end
