#!/bin/sh
set -eux

sed -i "s/^version =.*/version = \"$2\"/" pyproject.toml
# Keep uv.lock in step, so CI's uv sync --locked passes on the release.
sed -i "/^name = \"sentry-devenv\"$/{n;s/^version = .*/version = \"$2\"/;}" uv.lock
