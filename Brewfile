# Everything a GitHub Actions runner Mac needs. runner-bootstrap installs it;
# on a fresh Mac (no Homebrew yet):
#
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/joeblau/homebrew-hb/main/bin/runner-bootstrap)"
#   runner-setup --org ORG_NAME --token REGISTRATION_TOKEN --runners 2 --colima
#
tap "joeblau/hb"
brew "joeblau/hb/runner-setup" # runner tools and host setup; brings docker, jq, python
brew "gnu-tar"                 # GNU tar, available as gtar
brew "gh"                      # GitHub CLI
brew "gnupg"                   # OpenPGP tools, including gpg
brew "colima"                  # Linux VM for Docker jobs (runner-setup --colima)
brew "docker-buildx"           # buildx plugin wired up by setup-colima
brew "ccache"                  # C/C++/Obj-C compiler cache for native builds
brew "tailscale"               # boot-time remote access; bootstrap starts its system service
