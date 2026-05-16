#!/usr/bin/env bash
# install-helix.sh — bootstrap wrapper for J14 Helix Operations Mode.
#
# Usage (one-liner the client pastes):
#   curl -fsSL https://j14consulting.com/install-helix.sh | bash
#
# Or pin to a specific release:
#   curl -fsSL https://j14consulting.com/install-helix.sh | bash -s -- --ref v1.0
#
# What it does:
#   1. Clones the helix bundle from GitHub into a temp directory
#   2. Runs the full helix-install.sh installer from that bundle
#   3. Cleans up the temp directory
#
# Environment overrides:
#   HELIX_REPO     — git URL of the bundle (default: https://github.com/j14consulting/helix-bundle.git)
#   HELIX_REF      — git ref to check out (default: main)
#   HELIX_HOME     — where to install (default: ~/.helix)
#   HELIX_TMP      — temp working directory (default: $TMPDIR/helix-install)

set -euo pipefail

HELIX_REPO="${HELIX_REPO:-https://github.com/j14consulting/helix-bundle.git}"
HELIX_REF="${HELIX_REF:-main}"
HELIX_HOME="${HELIX_HOME:-$HOME/.helix}"
HELIX_TMP="${HELIX_TMP:-${TMPDIR:-/tmp}/helix-install.$$}"

GREEN='\033[0;32m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
NC='\033[0m'

log()  { echo -e "${GREEN}[install-helix]${NC} $*"; }
warn() { echo -e "${YELLOW}[install-helix]${NC} $*"; }
err()  { echo -e "${RED}[install-helix]${NC} $*" >&2; }

# Parse flags passed via `bash -s -- --ref X` style
INSTALLER_ARGS=()
while [ "${1:-}" != "" ]; do
    case "$1" in
        --ref)            HELIX_REF="$2"; shift 2 ;;
        --repo)           HELIX_REPO="$2"; shift 2 ;;
        --home)           HELIX_HOME="$2"; shift 2 ;;
        --no-smoke-test)  INSTALLER_ARGS+=("--no-smoke-test"); shift ;;
        --no-launchd)     INSTALLER_ARGS+=("--no-launchd"); shift ;;
        *) warn "unknown flag: $1 (ignored)"; shift ;;
    esac
done

log "J14 Helix Operations Mode — bootstrap"
log "  repo: $HELIX_REPO"
log "  ref:  $HELIX_REF"
log "  home: $HELIX_HOME"

# Pre-flight checks
if [ "$(uname -s)" != "Darwin" ]; then
    err "Helix Operations Mode currently supports macOS only. Detected: $(uname -s)"
    exit 1
fi
if ! command -v git &>/dev/null; then
    err "git is required. Install Xcode Command Line Tools first: xcode-select --install"
    exit 1
fi
if ! command -v brew &>/dev/null; then
    err "Homebrew is required. Install it from https://brew.sh then re-run this command."
    exit 1
fi

# Clone bundle
log "Cloning $HELIX_REPO@$HELIX_REF into $HELIX_TMP..."
rm -rf "$HELIX_TMP"
git clone --quiet --depth 1 --branch "$HELIX_REF" "$HELIX_REPO" "$HELIX_TMP" || {
    err "git clone failed. Check your network and that the ref ($HELIX_REF) exists in $HELIX_REPO"
    exit 1
}

# Locate helix-install.sh inside the bundle (supports a few common layouts)
INSTALLER=""
for candidate in \
    "$HELIX_TMP/helix-install.sh" \
    "$HELIX_TMP/helix/helix-install.sh" \
    "$HELIX_TMP/j14-operating-model/helix/helix-install.sh"; do
    if [ -f "$candidate" ]; then INSTALLER="$candidate"; break; fi
done
if [ -z "$INSTALLER" ]; then
    err "Could not find helix-install.sh inside $HELIX_TMP. Bundle layout may have changed."
    err "Contents of $HELIX_TMP:"
    ls -la "$HELIX_TMP" >&2
    exit 1
fi
log "Found installer: $INSTALLER"

# Run installer
log "Running installer..."
HELIX_HOME="$HELIX_HOME" bash "$INSTALLER" "${INSTALLER_ARGS[@]}"

# Clean up
log "Cleaning up temp directory: $HELIX_TMP"
rm -rf "$HELIX_TMP"

log "Bootstrap complete. See output above for next steps."
