#!/usr/bin/env bash
set -euo pipefail
version=0.13.7
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)
    target=x86_64-unknown-linux-gnu
    digest=c5221ff41b7892bfc223543883600125f6a47fe845093e0f5bdff4f359196d83
    ;;
  Darwin-arm64)
    target=aarch64-apple-darwin
    digest=81b811b57e4624df7ed3aac148e0359100d9962f3d9dce00aec533dc2e086731
    ;;
  *)
    echo "install-uv: no pinned uv for this system" >&2
    exit 1
    ;;
esac
work="$(mktemp -d "${RUNNER_TEMP:-/tmp}/uv.XXXXXX")"
curl --fail --silent --show-error --location --output "$work/uv.tar.gz" \
  "https://github.com/astral-sh/uv/releases/download/$version/uv-$target.tar.gz"
if command -v sha256sum >/dev/null; then
  echo "$digest  $work/uv.tar.gz" | sha256sum -c -
else
  echo "$digest  $work/uv.tar.gz" | shasum -a 256 -c -
fi
tar -xzf "$work/uv.tar.gz" -C "$work"
echo "$work/uv-$target" >> "$GITHUB_PATH"
