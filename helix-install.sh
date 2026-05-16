#!/usr/bin/env bash
# helix-install.sh — Production-grade installer for J14 Helix Operations Mode (macOS).
#
# Runs idempotently. Safe to re-execute if anything fails midway.
#
# Installs:
#   Phase 1  System dependencies (Homebrew, cairo, tesseract, Python 3)
#   Phase 2  Python packages (Pillow, cairosvg, imagehash, pytesseract, watchdog, openai)
#   Phase 3  Directory structure (~/.helix/{aie,cae,idp,dlr,logs}, raw + final figure folders)
#   Phase 4  Operating-model artefacts (daemon, MCP server, paved-road, CAE library, batch validator)
#   Phase 5  Visual Identity Lock + canonical shield assets in ~/.helix/aie/
#   Phase 6  CAE-library symlink into ~/.helix/idp/ (Python import resolution)
#   Phase 7  helix.config.toml with absolute paths
#   Phase 8  launchd plist with full env block (PATH, LC_ALL, LANG, PYTHONIOENCODING, HELIX_HOME)
#   Phase 9  Optional MCP host registration block for Claude Desktop
#   Phase 10 Verification — Python imports, tesseract binary, cairo lib, asset presence
#   Phase 11 Live end-to-end smoke test (drops a fixture into the watched folder)
#
# Usage:
#   bash helix-install.sh                      # full install + smoke test
#   bash helix-install.sh --no-smoke-test      # install only, skip the final smoke test
#   bash helix-install.sh --no-launchd         # install only, do not load the daemon under launchd

set -euo pipefail

GREEN='\033[0;32m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
BLUE='\033[0;34m'
NC='\033[0m'

log()    { echo -e "${GREEN}[helix-install]${NC} $*"; }
phase()  { echo -e "${BLUE}[helix-install]${NC} ── $* ──"; }
warn()   { echo -e "${YELLOW}[helix-install]${NC} $*"; }
err()    { echo -e "${RED}[helix-install]${NC} $*" >&2; }

HELIX_HOME="${HELIX_HOME:-$HOME/.helix}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DO_SMOKE_TEST=1
DO_LAUNCHD=1

for arg in "$@"; do
    case "$arg" in
        --no-smoke-test) DO_SMOKE_TEST=0 ;;
        --no-launchd)    DO_LAUNCHD=0 ;;
        --help|-h)
            grep '^#' "$0" | sed 's/^# \?//'
            exit 0
            ;;
        *) warn "unknown flag: $arg (continuing)" ;;
    esac
done

# =============================================================================
# Phase 1: System dependencies
# =============================================================================
phase "Phase 1: System dependencies"

if ! command -v brew &>/dev/null; then
    err "Homebrew not found. Install it from https://brew.sh first, then re-run this script."
    exit 1
fi
log "Homebrew: $(brew --version | head -1)"

# cairo is required by cairosvg for SVG → PNG rasterisation of the canonical shield
if brew list cairo &>/dev/null; then
    log "cairo:     $(brew list --versions cairo)"
else
    log "Installing cairo via Homebrew..."
    brew install cairo
fi

# tesseract is required by pytesseract for OCR-based fitness checks
if brew list tesseract &>/dev/null; then
    log "tesseract: $(brew list --versions tesseract)"
else
    log "Installing tesseract via Homebrew..."
    brew install tesseract
fi

if ! command -v python3 &>/dev/null; then
    err "python3 not found. Install Python 3.10+ first (Homebrew or python.org)."
    exit 1
fi
PY_VER=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
log "python3:   $PY_VER ($(which python3))"


# =============================================================================
# Phase 2: Python packages
# =============================================================================
phase "Phase 2: Python packages"

python3 -m pip install --user --quiet --upgrade \
    Pillow \
    cairosvg \
    imagehash \
    pytesseract \
    watchdog \
    openai \
    || { err "pip install failed"; exit 1; }
log "Installed: Pillow cairosvg imagehash pytesseract watchdog openai"

# tomli for older Pythons (3.10 and below don't ship tomllib)
python3 -c "import tomllib" 2>/dev/null || python3 -m pip install --user --quiet tomli || true


# =============================================================================
# Phase 3: Directory structure
# =============================================================================
phase "Phase 3: Directory structure"
mkdir -p "$HELIX_HOME"/{aie,cae,idp,dlr,logs}
mkdir -p "$HOME/J14_Figures_Raw" "$HOME/J14_Figures_Final"
log "Created: $HELIX_HOME/{aie,cae,idp,dlr,logs}"
log "Created: ~/J14_Figures_Raw, ~/J14_Figures_Final"


# =============================================================================
# Phase 4: Operating-model artefacts (daemon, MCP, paved-road, CAE library)
# =============================================================================
phase "Phase 4: Operating-model artefacts"

# Helper that copies a file or warns if absent.
install_file() {
    local src="$1" dst="$2" label="$3"
    if [ -f "$src" ]; then
        cp "$src" "$dst"
        log "  $label → $dst"
    else
        warn "  $label missing: $src (skipped)"
    fi
}

install_file "$SCRIPT_DIR/j14_helix_daemon.py"        "$HELIX_HOME/j14_helix_daemon.py"        "daemon"
install_file "$SCRIPT_DIR/j14_openai_mcp.py"          "$HELIX_HOME/j14_openai_mcp.py"          "MCP server"
install_file "$SCRIPT_DIR/../cae/j14_cae_fitness.py"  "$HELIX_HOME/cae/j14_cae_fitness.py"     "CAE library"
install_file "$SCRIPT_DIR/../idp/j14_figure_postprocess.py" "$HELIX_HOME/idp/j14_figure_postprocess.py" "paved-road"
install_file "$SCRIPT_DIR/../idp/j14_batch_validate.py"     "$HELIX_HOME/idp/j14_batch_validate.py"     "batch validator"
install_file "$SCRIPT_DIR/../aie/J14_AIE_Bundle_REV_B.md"   "$HELIX_HOME/aie/J14_AIE_Bundle_REV_B.md"   "AIE bundle"

chmod +x "$HELIX_HOME/j14_helix_daemon.py" "$HELIX_HOME/j14_openai_mcp.py" 2>/dev/null || true


# =============================================================================
# Phase 5: Visual Identity Lock + canonical shield assets
# =============================================================================
phase "Phase 5: Visual Identity Lock + canonical shield"

LOCK_DEST="$HELIX_HOME/aie/Visual_Identity_Lock_v3.md"
if [ ! -f "$LOCK_DEST" ]; then
    cat > "$LOCK_DEST" <<'LOCK_EOF'
[J14 VISUAL IDENTITY LOCK v3 — auto-prepended to every DALL-E prompt by the j14-openai-mcp server.]

This Lock is the system prompt that goes in front of every figure-generation prompt. See ~/.helix/aie/J14_AIE_Bundle_REV_B.md for the full canonical bundle.

PALETTE — locked: gold #D4AF37 / bright #F5D26A; teal #3FE0C5 / bright #7CFFE5; purple #A78BFA; navy gradient #02050D → #0E1838; warm off-white #F2F0E6.

TYPOGRAPHY — Playfair Display 800 for titles; Inter 400-800 for body and labels; Georgia italic for captions.

GEOMETRY — rectilinear default. Straight lines, squares, right angles. No ovals/circles except where the figure prompt explicitly authorises a curved element.

VISUAL PHYSICS — neon outline + soft inner glow + outer halo on every container. Numbered/lettered chips as eye-anchors. Custom line-art glyph icons at 1.5pt stroke. Dotted orthogonal connectors with tick marks. Engineering grid background. Subtle starfield. Decorative corner stars.

CLEARED ZONES — lower-right 250×150 px cleared for shield composite (EA figures only); bottom 35 px cleared for copyright footer composite. Render no text or graphic in these zones.

DO NOT INCLUDE — third-party brand names, calendar years (other than current year in copyright footer), 3D effects, clip-art icons, neon glow on text, or any colour outside the locked palette.

OUTPUT — 16:9 landscape by default. Highest available resolution. Top-tier editorial infographic quality.
LOCK_EOF
    log "Installed: $LOCK_DEST"
else
    log "Already exists: $LOCK_DEST"
fi

# Canonical shield assets — must live OUTSIDE iCloud so launchd-spawned processes can read them.
SHIELD_PNG_SRC=""
SHIELD_SVG_SRC=""
for candidate in \
    "$SCRIPT_DIR/../assets/J14_canonical_shield_1000.png" \
    "$SCRIPT_DIR/../../J14_brand_bundle/J14_canonical_shield_1000.png" \
    "$HOME/Library/Mobile Documents/com~apple~CloudDocs/J14 Consulting/GitHub Folder/J14-Products/ERA & ASF Tools/Agentic Software Factory Application/J14_brand_bundle/J14_canonical_shield_1000.png"; do
    if [ -f "$candidate" ]; then SHIELD_PNG_SRC="$candidate"; break; fi
done
for candidate in \
    "$SCRIPT_DIR/../assets/J14_canonical_shield.svg" \
    "$SCRIPT_DIR/../../J14_brand_bundle/J14_canonical_shield.svg" \
    "$HOME/Library/Mobile Documents/com~apple~CloudDocs/J14 Consulting/GitHub Folder/J14-Products/ERA & ASF Tools/Agentic Software Factory Application/J14_brand_bundle/J14_canonical_shield.svg"; do
    if [ -f "$candidate" ]; then SHIELD_SVG_SRC="$candidate"; break; fi
done

if [ -n "$SHIELD_PNG_SRC" ]; then
    cp "$SHIELD_PNG_SRC" "$HELIX_HOME/aie/shield_1000.png"
    log "Installed: $HELIX_HOME/aie/shield_1000.png"
else
    warn "Canonical shield PNG not found — paved-road tool will fall back to alternate paths."
fi
if [ -n "$SHIELD_SVG_SRC" ]; then
    cp "$SHIELD_SVG_SRC" "$HELIX_HOME/aie/shield.svg"
    log "Installed: $HELIX_HOME/aie/shield.svg"
else
    warn "Canonical shield SVG not found — paved-road tool will use PNG fallback."
fi


# =============================================================================
# Phase 6: CAE library symlink so paved-road's import resolves
# =============================================================================
phase "Phase 6: CAE library symlink"
if [ -f "$HELIX_HOME/cae/j14_cae_fitness.py" ]; then
    ln -sf "$HELIX_HOME/cae/j14_cae_fitness.py" "$HELIX_HOME/idp/j14_cae_fitness.py"
    log "Symlinked: $HELIX_HOME/idp/j14_cae_fitness.py → ../cae/j14_cae_fitness.py"
else
    warn "CAE library not in place; skipping symlink."
fi


# =============================================================================
# Phase 7: helix.config.toml — absolute paths so daemon doesn't need expansion
# =============================================================================
phase "Phase 7: helix.config.toml"
CONFIG_PATH="$HELIX_HOME/helix.config.toml"
if [ ! -f "$CONFIG_PATH" ]; then
    cat > "$CONFIG_PATH" <<CONFIG_EOF
# J14 Helix Daemon — generated by helix-install.sh
# Absolute paths are used so the daemon does not depend on shell variable expansion.

watched_folders = ["$HOME/J14_Figures_Raw"]
final_folder    = "$HOME/J14_Figures_Final"
paved_road_tool = "$HELIX_HOME/idp/j14_figure_postprocess.py"

ea_figure_pattern  = "^(EA[-_]?\\\\d{1,2})"
asf_figure_pattern = "^(ASF[-_]?\\\\d{1,2})"
io_figure_pattern  = "^(IO[-_]?\\\\d{1,2})"

macos_notifications = true
# slack_webhook_url = "https://hooks.slack.com/services/..."
# teams_webhook_url = "https://outlook.office.com/webhook/..."
CONFIG_EOF
    log "Created: $CONFIG_PATH"
else
    log "Already exists: $CONFIG_PATH (preserved)"
fi


# =============================================================================
# Phase 8: launchd plist with full environment block
# =============================================================================
phase "Phase 8: launchd plist"
PLIST_PATH="$HOME/Library/LaunchAgents/com.j14.helix.daemon.plist"
mkdir -p "$(dirname "$PLIST_PATH")"
cat > "$PLIST_PATH" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>            <string>com.j14.helix.daemon</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/python3</string>
        <string>$HELIX_HOME/j14_helix_daemon.py</string>
    </array>
    <key>RunAtLoad</key>        <true/>
    <key>KeepAlive</key>        <true/>
    <key>EnvironmentVariables</key>
    <dict>
        <key>HELIX_HOME</key>         <string>$HELIX_HOME</string>
        <key>PATH</key>               <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
        <key>LC_ALL</key>             <string>en_US.UTF-8</string>
        <key>LANG</key>               <string>en_US.UTF-8</string>
        <key>PYTHONIOENCODING</key>   <string>utf-8</string>
    </dict>
    <key>StandardOutPath</key>  <string>$HELIX_HOME/logs/daemon.out.log</string>
    <key>StandardErrorPath</key><string>$HELIX_HOME/logs/daemon.err.log</string>
</dict>
</plist>
PLIST_EOF
log "Wrote: $PLIST_PATH (PATH, LC_ALL, LANG, PYTHONIOENCODING all set)"


# =============================================================================
# Phase 9: Claude Desktop MCP host registration (informational block)
# =============================================================================
phase "Phase 9: Claude Desktop MCP registration (manual step required)"
log "To enable AI-driven figure generation through the MCP server, add this block"
log "to ~/Library/Application Support/Claude/claude_desktop_config.json:"
cat <<MCP_EOF
{
  "mcpServers": {
    "j14-openai": {
      "command": "python3",
      "args": ["$HELIX_HOME/j14_openai_mcp.py"],
      "env": {
        "OPENAI_API_KEY": "sk-...",
        "HELIX_HOME": "$HELIX_HOME"
      }
    }
  }
}
MCP_EOF


# =============================================================================
# Phase 10: Verification
# =============================================================================
phase "Phase 10: Verification"
PASS=1
verify() {
    if eval "$2"; then log "  ✓ $1"; else err "  ✗ $1"; PASS=0; fi
}

verify "Python imports (Pillow, cairosvg, imagehash, pytesseract, watchdog, openai)" "python3 - <<'PYEOF'
import ctypes.util as _u, os, sys
_orig = _u.find_library
def _find(name):
    out = _orig(name)
    if out: return out
    if name in ('cairo', 'cairo-2', 'libcairo-2'):
        for d in ('/opt/homebrew/opt/cairo/lib', '/opt/homebrew/lib',
                  '/usr/local/opt/cairo/lib', '/usr/local/lib'):
            for f in ('libcairo.2.dylib', 'libcairo.dylib'):
                p = os.path.join(d, f)
                if os.path.exists(p): return p
    return None
_u.find_library = _find
import PIL, cairosvg, imagehash, pytesseract, watchdog, openai
PYEOF"
verify "tesseract binary"        "command -v tesseract >/dev/null"
verify "cairo library"           "[ -f /opt/homebrew/opt/cairo/lib/libcairo.2.dylib ] || [ -f /usr/local/opt/cairo/lib/libcairo.2.dylib ]"
verify "daemon installed"        "[ -f $HELIX_HOME/j14_helix_daemon.py ]"
verify "MCP server installed"    "[ -f $HELIX_HOME/j14_openai_mcp.py ]"
verify "CAE library installed"   "[ -f $HELIX_HOME/cae/j14_cae_fitness.py ]"
verify "paved-road installed"    "[ -f $HELIX_HOME/idp/j14_figure_postprocess.py ]"
verify "CAE symlink in IDP"      "[ -L $HELIX_HOME/idp/j14_cae_fitness.py ]"
verify "config file present"    "[ -f $HELIX_HOME/helix.config.toml ]"
verify "Visual Identity Lock"    "[ -f $HELIX_HOME/aie/Visual_Identity_Lock_v3.md ]"
verify "canonical shield PNG"    "[ -f $HELIX_HOME/aie/shield_1000.png ]"
verify "launchd plist"           "[ -f $PLIST_PATH ]"

if [ $PASS -ne 1 ]; then
    err "Verification failed. Address the items marked ✗ above and re-run."
    exit 1
fi


# =============================================================================
# Phase 11: Load under launchd (unless --no-launchd)
# =============================================================================
if [ $DO_LAUNCHD -eq 1 ]; then
    phase "Phase 11: Load daemon under launchd"
    launchctl unload "$PLIST_PATH" 2>/dev/null || true
    launchctl load   "$PLIST_PATH"
    sleep 2
    if launchctl list | grep -q com.j14.helix.daemon; then
        log "Daemon is running under launchd: $(launchctl list | grep com.j14.helix.daemon)"
    else
        err "Daemon did not start under launchd. Check $HELIX_HOME/logs/daemon.err.log"
        exit 1
    fi
fi


# =============================================================================
# Phase 12: Live end-to-end smoke test (unless --no-smoke-test)
# =============================================================================
if [ $DO_SMOKE_TEST -eq 1 ]; then
    phase "Phase 12: Live end-to-end smoke test"

    # Pick any PNG that already lives somewhere on disk we can borrow as a test artefact.
    SMOKE_SRC=""
    for candidate in \
        "$HELIX_HOME/aie/shield_1000.png" \
        "$SHIELD_PNG_SRC"; do
        if [ -n "$candidate" ] && [ -f "$candidate" ]; then SMOKE_SRC="$candidate"; break; fi
    done

    if [ -z "$SMOKE_SRC" ]; then
        warn "No source PNG available for smoke test; skipping."
    else
        SMOKE_DEST="$HOME/J14_Figures_Raw/EA-99_install_smoke_$(date +%H%M%S).png"
        cp "$SMOKE_SRC" "$SMOKE_DEST"
        log "Dropped: $SMOKE_DEST"
        sleep 4

        RECENT=$(tail -20 "$HELIX_HOME/logs/daemon.err.log" 2>/dev/null | grep "EA-99_install_smoke" || true)
        if [ -n "$RECENT" ]; then
            log "Daemon caught the file:"
            echo "$RECENT" | sed 's/^/    /'
        else
            warn "Daemon did not log a dispatch for the smoke artefact. Check logs manually:"
            warn "  tail -50 $HELIX_HOME/logs/daemon.err.log"
        fi

        DLR_ROW=$(sqlite3 "$HELIX_HOME/decision_lineage.sqlite" \
            "SELECT id||' | '||artefact_id||' | '||verdict||' | '||fitness_passed||'/'||fitness_total||' | '||duration_ms||'ms' FROM dlr ORDER BY id DESC LIMIT 1;" 2>/dev/null || true)
        if [ -n "$DLR_ROW" ]; then
            log "Latest DLR row written:"
            echo "    $DLR_ROW"
        fi
    fi
fi


# =============================================================================
# Done
# =============================================================================
echo ""
log "════════════════════════════════════════════════════════════════════"
log "  J14 Helix Operations Mode is now installed and managed by launchd."
log "════════════════════════════════════════════════════════════════════"
log ""
log "  • Drop any J14-named PNG into ~/J14_Figures_Raw"
log "  • Finalised outputs land in ~/J14_Figures_Final"
log "  • Audit trail in $HELIX_HOME/decision_lineage.sqlite"
log "  • Logs in $HELIX_HOME/logs/"
log ""
log "  Daemon status:    launchctl list | grep com.j14.helix.daemon"
log "  Unload (stop):    launchctl unload $PLIST_PATH"
log "  Reload (after edits):"
log "                    launchctl unload $PLIST_PATH && launchctl load $PLIST_PATH"
log ""
log "  Optional next step: register the j14-openai MCP server with Claude Desktop"
log "  (see Phase 9 block above) so AI-generated figures can flow straight through."
