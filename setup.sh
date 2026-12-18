#!/bin/sh
# Bootstrap a new Sentry engineering laptop (work in progress, see README.md):
#
#   curl -fsSL https://raw.githubusercontent.com/getsentry/devenv/main/setup.sh | sh
#
# Installs mise, then gh through mise, logs gh in to github.com, downloads
# getsentry/setup at SENTRY_SETUP_REF (default: SETUP_REF), and runs its install.sh
# with this script's arguments. getsentry/setup is internal, so this needs a
# GitHub account in the getsentry organization with SSO.
set -eu

MISE_VERSION=2026.12.8
# SHASUMS256.txt of the release; matches the GitHub release asset digest.
MISE_SHA256=1941b8ff0f17bbe138f724200fedfa9e58e4d91557f168c8e2f32060ff2fc66d
# getsentry/setup commit to run. A devenv PR bumps it; see AGENTS.md.
SETUP_REF=cca82c2e8ea9e82bea0dc44915f58758f147546f

die() {
	printf 'setup.sh: %s\n' "$*" >&2
	exit 1
}

# The download or extraction in progress, removed on exit and on INT or TERM.
tmp=""

cleanup() {
	[ -z "$tmp" ] || rm -rf "$tmp"
}

check_platform() {
	os=$(uname -s)
	[ "$os" = Darwin ] || die "macOS only, not $os"
	arch=$(uname -m)
	[ "$arch" = arm64 ] || die "Apple silicon only, not $arch"
	version=$(sw_vers -productVersion)
	major=${version%%.*}
	[ "$major" -ge 26 ] || die "macOS 26 or newer is required, not $version"
}

# Same rule as ensure_mise in getsentry/setup's install.sh: keep $1 only when
# its sha256 is MISE_SHA256. Otherwise, such as after `mise self-update`,
# replace it with the pinned release once the download's sha256 matches.
ensure_mise() {
	mise=$1
	sum=""
	if [ -f "$mise" ]; then
		sum=$(sha256sum "$mise")
		sum=${sum%% *}
	fi
	if [ "$sum" != "$MISE_SHA256" ]; then
		printf 'Installing mise %s...\n' "$MISE_VERSION" >&2
		mkdir -p "${mise%/*}"
		tmp="${mise%/*}/.mise-download.$$"
		curl -fsSL --proto '=https' --retry 3 --connect-timeout 20 --max-time 600 -o "$tmp" \
			"https://github.com/jdx/mise/releases/download/v$MISE_VERSION/mise-v$MISE_VERSION-macos-arm64"
		sum=$(sha256sum "$tmp")
		sum=${sum%% *}
		[ "$sum" = "$MISE_SHA256" ] || die "mise checksum mismatch: got $sum, want $MISE_SHA256"
		chmod 755 "$tmp"
		mv -f "$tmp" "$mise"
		tmp=""
	fi
	# With this file under its install prefix, two levels above the binary, mise
	# refuses `mise self-update` and self_update.auto (https://mise.jdx.dev/packaging.html).
	lib="${mise%/*/*}/lib/mise"
	mkdir -p "$lib"
	printf 'message = "setup pins mise %s by sha256. To change it, update MISE_VERSION and MISE_SHA256 in getsentry/setup and rerun setup."\n' \
		"$MISE_VERSION" >"$lib/mise-self-update-instructions.toml"
}

# Install gh from a lockfile so mise verifies its checksum. The entry matches
# getsentry/setup's global_tools/mise.lock, so setup reuses this install.
# Naming the tool keeps mise from also installing tools from global or parent
# configs, which this lockfile does not cover.
ensure_gh() {
	mise=$1
	owned=$2
	mkdir -p "$owned"
	cat >"$owned/mise.toml" <<'EOF'
[tools]
"aqua:cli/cli" = "2.106.1"
EOF
	cat >"$owned/mise.lock" <<'EOF'
lockfile_version = 5

[[tools."aqua:cli/cli"]]
version = "2.106.1"
backend = "aqua:cli/cli"
specifiers = ["2.106.1"]

[tools."aqua:cli/cli"."platforms.macos-arm64"]
checksum = "sha256:629e8b6ea3d0e915091e65ef6477515c839885eba7c188383dc8773702c746d1"
url = "https://github.com/cli/cli/releases/download/v2.106.1/gh_2.106.1_macOS_arm64.zip"
url_api = "https://api.github.com/repos/cli/cli/releases/assets/829690947"
provenance = "github-attestations"
EOF
	MISE_YES=1 "$mise" -C "$owned" install --locked --quiet aqua:cli/cli
}

# A piped run reads this script from stdin; give gh and setup the terminal.
attach_tty() {
	if [ ! -t 0 ] && (: </dev/tty) 2>/dev/null; then
		exec </dev/tty
	fi
}

# write:public_key lets getsentry/setup upload the SSH key without a second login.
ensure_gh_login() {
	gh=$1
	if "$gh" auth status --hostname github.com >/dev/null 2>&1; then
		return 0
	fi
	[ -t 0 ] || die "gh is not logged in to github.com and there is no terminal to log in from; set GH_TOKEN or run this in a terminal"
	"$gh" auth login --hostname github.com --git-protocol ssh --web --skip-ssh-key --scopes write:public_key
}

is_commit_sha() {
	case $1 in
	*[!0-9a-f]*) return 1 ;;
	esac
	[ "${#1}" -eq 40 ]
}

# Download getsentry/setup at $SENTRY_SETUP_REF into $2, replacing an earlier copy.
fetch_setup() {
	gh=$1
	dest=$2
	ref=${SENTRY_SETUP_REF:-$SETUP_REF}
	is_commit_sha "$ref" ||
		printf 'setup.sh: warning: SENTRY_SETUP_REF=%s is not a commit SHA; running what it points to now\n' "$ref" >&2
	mkdir -p "${dest%/*}"
	tmp=$(mktemp -d "${dest%/*}/.src.XXXXXX")
	"$gh" api --hostname github.com "repos/getsentry/setup/tarball/$ref" >"$tmp/src.tar.gz" ||
		die "could not download getsentry/setup at $ref; your GitHub account needs getsentry membership, and gh's login needs SSO authorization for getsentry (https://github.com/settings/applications)"
	mkdir "$tmp/src"
	tar -xzf "$tmp/src.tar.gz" -C "$tmp/src" --strip-components 1
	[ -f "$tmp/src/install.sh" ] || die "getsentry/setup at $ref has no install.sh"
	rm -rf "$dest"
	mv "$tmp/src" "$dest"
	cleanup
	tmp=""
}

main() {
	trap cleanup EXIT
	trap 'cleanup; trap - INT; kill -s INT $$' INT
	trap 'cleanup; trap - TERM; kill -s TERM $$' TERM
	PATH=/usr/bin:/bin:/usr/sbin:/sbin
	export PATH
	check_platform
	printf 'Setting up a Sentry engineering laptop. You need a GitHub account in the getsentry organization with SSO.\n' >&2
	mise=$HOME/.local/bin/mise
	share=$HOME/.local/share/sentry-setup
	ensure_mise "$mise"
	ensure_gh "$mise" "$share/bootstrap"
	gh=$("$mise" -C "$share/bootstrap" which gh)
	attach_tty
	ensure_gh_login "$gh"
	fetch_setup "$gh" "$share/src"
	exec sh "$share/src/install.sh" "$@"
}

# main runs on the last line, so a truncated download runs nothing.
main "$@"
