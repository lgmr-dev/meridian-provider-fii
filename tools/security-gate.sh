#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$repo_root"

case "${1:-}" in
  secrets|vulnerabilities|workflows) ;;
  *)
    printf 'usage: %s {secrets|vulnerabilities|workflows}\n' "$0" >&2
    exit 2
    ;;
esac

gate_tmp="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/fii-security.XXXXXX")"
trap 'rm -rf "$gate_tmp"' EXIT INT TERM

sha256_check() {
  local expected="$1" path="$2" actual
  if command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$path" | awk '{print $1}')"
  else
    actual="$(shasum -a 256 "$path" | awk '{print $1}')"
  fi
  [[ "$actual" == "$expected" ]] || {
    printf '[security-gate] checksum mismatch for %s\n' "$(basename "$path")" >&2
    exit 1
  }
}

case "$(uname -s):$(uname -m)" in
  Linux:x86_64)
    gitleaks_asset="gitleaks_8.30.1_linux_x64.tar.gz"
    gitleaks_sha="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
    osv_asset="osv-scanner_linux_amd64"
    osv_sha="bc98e15319ed0d515e3f9235287ba53cdc5535d576d24fd573978ecfe9ab92dc"
    zizmor_asset="zizmor-x86_64-unknown-linux-gnu.tar.gz"
    zizmor_sha="aa1facd105f0d83fe5c55b1adcd9d7417de5d83aa27471f91dc0b66cf3803577"
    ;;
  Darwin:arm64)
    gitleaks_asset="gitleaks_8.30.1_darwin_arm64.tar.gz"
    gitleaks_sha="b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5"
    osv_asset="osv-scanner_darwin_arm64"
    osv_sha="a8cd6507b06239f463a7642430cfd2d154882f150f6e30cdc0653e28dfc34216"
    zizmor_asset="zizmor-aarch64-apple-darwin.tar.gz"
    zizmor_sha="624ef0e09521aecd862126be0f6d7754669af2646750d68ac48a114be33c3146"
    ;;
  *)
    printf '[security-gate] unsupported host: %s %s\n' "$(uname -s)" "$(uname -m)" >&2
    exit 1
    ;;
esac

case "$1" in
  secrets)
    curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/$gitleaks_asset" -o "$gate_tmp/gitleaks.tar.gz"
    sha256_check "$gitleaks_sha" "$gate_tmp/gitleaks.tar.gz"
    tar -xzf "$gate_tmp/gitleaks.tar.gz" -C "$gate_tmp" gitleaks
    "$gate_tmp/gitleaks" detect --source . --redact --no-banner
    ;;
  vulnerabilities)
    curl -fsSL "https://github.com/google/osv-scanner/releases/download/v2.3.8/$osv_asset" -o "$gate_tmp/osv-scanner"
    sha256_check "$osv_sha" "$gate_tmp/osv-scanner"
    chmod +x "$gate_tmp/osv-scanner"
    "$gate_tmp/osv-scanner" scan \
      --lockfile="requirements.txt:requirements.lock" \
      --lockfile="requirements.txt:requirements-dev.lock" \
      --lockfile="requirements.txt:requirements-build.lock"
    ;;
  workflows)
    curl -fsSL "https://github.com/zizmorcore/zizmor/releases/download/v1.25.2/$zizmor_asset" -o "$gate_tmp/zizmor.tar.gz"
    sha256_check "$zizmor_sha" "$gate_tmp/zizmor.tar.gz"
    tar -xzf "$gate_tmp/zizmor.tar.gz" -C "$gate_tmp" zizmor
    "$gate_tmp/zizmor" --persona regular .github/workflows
    ;;
esac
