#!/usr/bin/env bash
# Mirrors an official Node.js release into gs://sentry-dev-infra-assets/node/.
#
# Trust comes from the release's GPG-signed SHASUMS256.txt, checked against
# the releaser keys vendored next to this script, not from nodejs.org's TLS
# alone. The uploader can only create objects, never replace them, so a
# version that is already mirrored is checked against the signed hashes
# instead of being uploaded again.
#
# Usage: node.sh <version> [--dry-run]    e.g. node.sh v26.15.0
set -euo pipefail

VERSION="${1:?usage: $0 <version> [--dry-run]}"
DRY_RUN="${2:-}"
PLATFORMS=(darwin-x64 darwin-arm64 linux-x64 linux-arm64)
BUCKET=gs://sentry-dev-infra-assets/node
PUBLIC=https://storage.googleapis.com/sentry-dev-infra-assets/node
UPSTREAM="https://nodejs.org/dist/${VERSION}"
KEYS="$(cd "$(dirname "$0")" && pwd)/node-release-keys.asc"

if [[ ! "$VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "version must look like v26.15.0, got: $VERSION" >&2
    exit 2
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"

curl -fsSLO --retry 3 "${UPSTREAM}/SHASUMS256.txt"
curl -fsSLO --retry 3 "${UPSTREAM}/SHASUMS256.txt.sig"

export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"
gpg --batch --quiet --no-default-keyring --keyring "$GNUPGHOME/release-keys.kbx" --import "$KEYS"
gpgv --keyring "$GNUPGHOME/release-keys.kbx" SHASUMS256.txt.sig SHASUMS256.txt

expected_sha() {
    local file="$1" sha
    sha="$(awk -v f="$file" '$2 == f { print $1 }' SHASUMS256.txt)"
    if [[ ! "$sha" =~ ^[0-9a-f]{64}$ ]]; then
        echo "$file is not listed in the signed SHASUMS256.txt" >&2
        return 1
    fi
    echo "$sha"
}

upload() {
    local src="$1" dest="$2"
    if [[ "$DRY_RUN" == "--dry-run" ]]; then
        echo "would upload $src to $dest"
        return
    fi
    # --if-generation-match=0 makes the write fail rather than replace an
    # existing object; parallel composite uploads need delete permission,
    # which the uploader deliberately lacks.
    CLOUDSDK_STORAGE_PARALLEL_COMPOSITE_UPLOAD_ENABLED=False \
        gcloud storage cp --if-generation-match=0 \
        --cache-control="public, max-age=3600" "$src" "$dest"
}

summary="${GITHUB_STEP_SUMMARY:-/dev/stdout}"
{
    echo "### Node ${VERSION}"
    echo
    echo '```ini'
    echo '[node]'
} >> "$summary"

for platform in "${PLATFORMS[@]}"; do
    file="node-${VERSION}-${platform}.tar.xz"
    sha="$(expected_sha "$file")"

    if curl -fsLo "mirrored-$file" --retry 3 "${PUBLIC}/${file}"; then
        echo "$file is already mirrored, checking it"
        echo "$sha  mirrored-$file" | sha256sum -c -
    else
        curl -fsSLO --retry 3 "${UPSTREAM}/${file}"
        echo "$sha  $file" | sha256sum -c -
        upload "$file" "${BUCKET}/${file}"
    fi

    key="${platform//-/_}"
    key="${key/x64/x86_64}"
    {
        echo "${key} = ${PUBLIC}/${file}"
        echo "${key}_sha256 = ${sha}"
    } >> "$summary"
done

echo '```' >> "$summary"

# Kept so anyone can re-verify the mirror against the releasers' signatures
# later; skipped when present because the uploader cannot overwrite them.
for f in SHASUMS256.txt SHASUMS256.txt.sig; do
    if ! curl -fsI -o /dev/null "${PUBLIC}/${VERSION}/${f}"; then
        upload "$f" "${BUCKET}/${VERSION}/${f}"
    fi
done
