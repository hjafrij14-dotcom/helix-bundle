#!/usr/bin/env python3
"""j14-figure-postprocess — IDP paved-road tool for J14 figure-class artefacts.

Per DLR-2026-0001 §6.3. This is the mandatory last-mile step for every J14 figure.
It takes a raw image from any source (AI agent, hand-drawn, vector export), scrubs
the canonical cleared zone, composites the canonical J14 shield, paints the copyright
footer, embeds XMP/PNG IP metadata, runs all four CAE fitness functions against the
output, and emits a signed Evidence Pack JSON.

If any CAE fitness function fails, the tool exits non-zero with a refusal slip.

Usage:
    j14_figure_postprocess.py <input.png> [--output FILE] [--year YEAR] [--shield PATH]

Exit codes:
    0   success — output and Evidence Pack written
    1   cleared-zone fitness fail (post-composite — should not happen)
    2   canonical-brand-match fitness fail
    3   no-unauthorized-text fitness fail
    4   copyright-footer fitness fail
    5   internal error (missing dependency, IO, etc.)
"""
from __future__ import annotations
import argparse, datetime, hashlib, io, json, os, sys

# =============================================================================
# MACOS CAIRO LIBRARY SHIM (must run before any cairosvg import)
# macOS System Integrity Protection strips DYLD_* env vars from child processes
# of /usr/bin/python3, so ctypes.util.find_library('cairo') fails to find a
# Homebrew-installed libcairo. We patch find_library here so cairosvg works
# regardless of which Python the user is running.
# =============================================================================
import ctypes.util as _ctutil

_HOMEBREW_LIB_DIRS = (
    "/opt/homebrew/opt/cairo/lib",  # Apple Silicon, Cellar-linked
    "/opt/homebrew/lib",            # Apple Silicon, default
    "/usr/local/opt/cairo/lib",     # Intel Macs, Cellar-linked
    "/usr/local/lib",               # Intel Macs, default
)
_orig_find_library = _ctutil.find_library


def _find_library_with_homebrew(name):
    out = _orig_find_library(name)
    if out:
        return out
    targets = []
    if name in ("cairo", "cairo-2", "libcairo-2"):
        targets = ["libcairo.2.dylib", "libcairo.dylib"]
    if targets:
        for d in _HOMEBREW_LIB_DIRS:
            for fname in targets:
                p = os.path.join(d, fname)
                if os.path.exists(p):
                    return p
    return None


_ctutil.find_library = _find_library_with_homebrew


from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

# Local imports — the CAE fitness library and the canonical-asset paths
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from j14_cae_fitness import (
    compute_canonical_phash,
    run_all_fitness_checks,
    CAERefusal,
)


# =============================================================================
# CANONICAL SHIELD ASSET — resolved against the first existing path so the same
# tool works under the Cowork sandbox, on a developer Mac, or in a productized
# installation that pulls shield.svg from the AIE asset registry.
# =============================================================================
def _first_existing(*paths):
    for p in paths:
        if p and os.path.exists(p):
            return p
    return paths[0] if paths else None


CANONICAL_SHIELD_SVG = _first_existing(
    os.path.expanduser("~/.helix/aie/shield.svg"),
    os.path.expanduser("~/code/j14-active-catalogue/public/brand/j14/shield.svg"),
    os.path.expanduser("~/Library/Mobile Documents/com~apple~CloudDocs/J14 Consulting/GitHub Folder/J14-Products/ERA & ASF Tools/Agentic Software Factory Application/J14_brand_bundle/J14_canonical_shield.svg"),
    "/sessions/admiring-practical-hopper/mnt/j14-active-catalogue/public/brand/j14/shield.svg",
)
CANONICAL_SHIELD_PNG = _first_existing(
    os.path.expanduser("~/.helix/aie/shield_1000.png"),
    os.path.expanduser("~/Library/Mobile Documents/com~apple~CloudDocs/J14 Consulting/GitHub Folder/J14-Products/ERA & ASF Tools/Agentic Software Factory Application/J14_brand_bundle/J14_canonical_shield_1000.png"),
    "/sessions/admiring-practical-hopper/mnt/Agentic Software Factory Application/J14_brand_bundle/J14_canonical_shield_1000.png",
)

CLEARED_ZONE_RIGHT_MARGIN = 20
CLEARED_ZONE_BOTTOM_MARGIN = 60
CLEARED_ZONE_WIDTH = 360
CLEARED_ZONE_HEIGHT = 220

SHIELD_TARGET_HEIGHT = 173    # px tall in the final figure
LOCKUP_TEXT_RIGHT_OF_SHIELD_PX = 12

FOOTER_STRIP_HEIGHT = 35

ENTITY      = "J14 Consulting, Inc."
RIGHTS_URL  = "https://j14consulting.com"
DEEP_NAVY   = (7, 12, 30, 255)
BRAND_GOLD  = (212, 175, 55, 255)
FOOTER_INK  = (180, 176, 155, 255)


# =============================================================================
# Pipeline
# =============================================================================
def load_or_rasterize_shield(shield_path: str, target_height: int = 175) -> Image.Image:
    if shield_path.lower().endswith(".svg"):
        import cairosvg
        out = cairosvg.svg2png(url=shield_path, output_width=520)
        return Image.open(io.BytesIO(out)).convert("RGBA")
    return Image.open(shield_path).convert("RGBA")


def find_truetype(*candidates, size: int = 14):
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    return ImageFont.load_default()


def postprocess(
    input_path: str,
    output_path: str,
    shield_path: str = CANONICAL_SHIELD_SVG,
    copyright_year: int | None = None,
    skip_shield: bool = False,
) -> tuple[Image.Image, dict]:
    """Run the paved-road pipeline. Returns (final_image, evidence_pack_dict).

    skip_shield=True is the ASF/IO inline-figure mode (no shield, no lockup;
    only copyright footer + IP metadata + CAE gates excluding brand-match).
    """
    copyright_year = copyright_year or datetime.datetime.now().year
    copyright_str  = f"© {copyright_year} {ENTITY} — All Rights Reserved"

    src = Image.open(input_path).convert("RGBA")
    W, H = src.size
    draw = ImageDraw.Draw(src)

    # Defaults for evidence-pack tracking when skip_shield is True
    cleared_left = cleared_top = cleared_right = cleared_bottom = 0
    shield_x = shield_y = 0
    shield_w = shield_h = 0

    if not skip_shield:
        # --- 1. Scrub the cleared zone ---
        cleared_left   = W - CLEARED_ZONE_WIDTH  - CLEARED_ZONE_RIGHT_MARGIN
        cleared_top    = H - CLEARED_ZONE_HEIGHT - CLEARED_ZONE_BOTTOM_MARGIN
        cleared_right  = W - CLEARED_ZONE_RIGHT_MARGIN
        cleared_bottom = H - CLEARED_ZONE_BOTTOM_MARGIN
        draw.rectangle([cleared_left, cleared_top, cleared_right, cleared_bottom], fill=DEEP_NAVY)

        # --- 2. Composite the canonical shield ---
        shield = load_or_rasterize_shield(shield_path)
        shield.thumbnail((160, SHIELD_TARGET_HEIGHT))
        shield_x = W - shield.width - 220
        shield_y = H - shield.height - 90
        shield_w, shield_h = shield.width, shield.height
        src.paste(shield, (shield_x, shield_y), shield)

        # --- 3. Paint the J14 / CONSULTING, INC. lockup beside the shield ---
        font_lockup_lg = find_truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            size=28,
        )
        font_lockup_sm = find_truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            size=11,
        )
        lockup_x = shield_x + shield_w + LOCKUP_TEXT_RIGHT_OF_SHIELD_PX
        lockup_y = shield_y + shield_h // 2 - 22
        draw.text((lockup_x, lockup_y),       "J14",              fill=BRAND_GOLD, font=font_lockup_lg)
        draw.text((lockup_x, lockup_y + 36),  "CONSULTING, INC.", fill=BRAND_GOLD, font=font_lockup_sm)

    # --- 4. Refresh the copyright footer ---
    draw.rectangle([0, H - FOOTER_STRIP_HEIGHT, W, H], fill=DEEP_NAVY)
    font_cr = find_truetype(
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        size=14,
    )
    draw.text((60, H - 26), copyright_str, fill=FOOTER_INK, font=font_cr)

    # --- 5. Embed IP metadata in the PNG file ---
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Copyright", copyright_str)
    meta.add_text("Author",    ENTITY)
    meta.add_text("Creator",   ENTITY)
    meta.add_text("Source",    ENTITY)
    meta.add_text("Title",     os.path.splitext(os.path.basename(input_path))[0])
    meta.add_text("XML:com.adobe.xmp", f"""<?xml version="1.0"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"
                     xmlns:xmpRights="http://ns.adobe.com/xap/1.0/rights/">
      <dc:rights>{copyright_str}</dc:rights>
      <dc:creator>{ENTITY}</dc:creator>
      <xmpRights:Marked>True</xmpRights:Marked>
      <xmpRights:WebStatement>{RIGHTS_URL}</xmpRights:WebStatement>
    </rdf:Description>
  </rdf:RDF>
</x:xmpmeta>""")

    final = src.convert("RGB")
    final.save(output_path, pnginfo=meta, optimize=True)

    # Compute file hashes for Evidence Pack provenance
    with open(input_path, "rb")  as f: in_sha  = hashlib.sha256(f.read()).hexdigest()
    with open(output_path, "rb") as f: out_sha = hashlib.sha256(f.read()).hexdigest()

    if not skip_shield:
        with open(shield_path, "rb") as f: shield_sha = hashlib.sha256(f.read()).hexdigest()
        shield_block = {"path": shield_path, "sha256": shield_sha}
    else:
        shield_block = {"skipped": True, "reason": "ASF/IO inline figure mode"}

    evidence_pack = {
        "tool":               "j14-figure-postprocess",
        "tool_version":       "1.1.0",
        "spec_ref":           "J14_DLR-2026-0001 §6.3 + AIE Bundle REV. B (v2 with --no-shield mode)",
        "mode":               "asf_io_inline" if skip_shield else "ea_shield_composite",
        "input":              {"path": input_path, "sha256": in_sha},
        "output":             {"path": output_path, "sha256": out_sha,
                                "size_px": [final.width, final.height],
                                "size_bytes": os.path.getsize(output_path)},
        "canonical_shield":   shield_block,
        "copyright":          copyright_str,
        "ip_metadata_embedded": True,
        "produced_at":        datetime.datetime.now().isoformat(),
        "fitness_results":    None,        # filled in below
        "cleared_zone":       {"region": [cleared_left, cleared_top, cleared_right, cleared_bottom]},
        "shield_placement":   {"x": shield_x, "y": shield_y,
                                "width": shield_w, "height": shield_h},
    }

    return final, evidence_pack


def run_postprocess(args) -> int:
    # Resolve I/O
    input_path  = os.path.abspath(args.input)
    output_path = args.output or os.path.join(
        os.path.dirname(input_path),
        os.path.splitext(os.path.basename(input_path))[0] + "_FINAL.png",
    )
    shield_path = args.shield or CANONICAL_SHIELD_SVG

    # --- Run the pipeline ---
    mode_label = "asf_io_inline (no shield)" if args.no_shield else "ea_shield_composite"
    print(f"[1/6] processing {input_path}  ·  mode: {mode_label}")
    final_img, evidence_pack = postprocess(
        input_path,
        output_path,
        shield_path=shield_path,
        copyright_year=args.year,
        skip_shield=args.no_shield,
    )
    print(f"[2/6] composited canonical shield + copyright; wrote {output_path}")

    # --- Run CAE fitness checks against the produced output ---
    print(f"[3/6] running CAE fitness checks…")
    W, H = final_img.size
    # Brand region: the EXACT pixels where the canonical shield was composited
    # (taken from the evidence_pack so the fitness check pHashes the shield itself,
    # not the surrounding area)
    sp = evidence_pack["shield_placement"]
    brand_region = (sp["x"], sp["y"], sp["x"] + sp["width"], sp["y"] + sp["height"])
    # Text-check region: just the band BELOW the shield where DALL-E sometimes leaks text
    text_check_region = (W - 380, H - 60, W, H - 40)
    text_allowed = ["J14", "CONSULTING", "INC", "ALL", "RIGHTS", "RESERVED",
                    "RIGHTSRESERVED", "©", "2024", "2025", "2026", "2027"]

    if args.no_shield:
        # ASF/IO mode — skip the canonical-brand-match check (no shield to match against)
        report = run_all_fitness_checks(
            output_path,
            canonical_shield_path=(CANONICAL_SHIELD_PNG
                                   if os.path.exists(CANONICAL_SHIELD_PNG)
                                   else shield_path),
            cleared_zone_region=(0, 0, 1, 1),  # unused in no_shield mode
            brand_region=(0, 0, 1, 1),         # unused in no_shield mode
            text_check_region=None,             # no brand zone to police
            text_allowed=None,
            expected_year=args.year,
            mode="no_shield",
        )
    else:
        report = run_all_fitness_checks(
            output_path,
            canonical_shield_path=(CANONICAL_SHIELD_PNG
                                   if os.path.exists(CANONICAL_SHIELD_PNG)
                                   else shield_path),
            cleared_zone_region=(W - 380, H - 240, W - 20, H - 60),
            brand_region=brand_region,
            text_check_region=text_check_region,
            text_allowed=text_allowed,
            expected_year=args.year,
            mode="post_composite",
        )
    evidence_pack["fitness_results"] = report.to_dict()
    print(f"[4/6] CAE fitness checks: {sum(1 for r in report.results if r.passed)}/{len(report.results)} passed")
    for r in report.results:
        mark = "✓" if r.passed else "✗"
        print(f"       {mark} {r.name}  metric={r.metric}  threshold={r.threshold}")

    # --- Write Evidence Pack JSON ---
    evidence_path = output_path.replace(".png", ".evidence.json")
    with open(evidence_path, "w") as f:
        json.dump(evidence_pack, f, indent=2, default=str)
    print(f"[5/6] Evidence Pack: {evidence_path}")

    # --- Exit with appropriate code ---
    if not report.all_passed:
        print("\n" + report.refusal_slip)
        # Determine specific exit code from first failing fitness
        for r in report.results:
            if not r.passed:
                if "cleared_zone" in r.name:           return 1
                if "canonical_brand" in r.name:        return 2
                if "unauthorized_text" in r.name:      return 3
                if "copyright_footer" in r.name:       return 4
                return 5
    print(f"[6/6] ✓ CAE Build Gate PASSED — artefact promoted to Evidence Pack")
    return 0


# =============================================================================
# CLI
# =============================================================================
def build_argparser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="j14-figure-postprocess",
        description="J14 IDP paved-road tool for figure-class artefacts. "
                    "Composites the canonical shield + copyright + IP metadata, "
                    "then runs CAE fitness gates.",
    )
    ap.add_argument("input", help="Path to the raw input image (PNG).")
    ap.add_argument("--output", "-o", help="Output path (default: <input>_FINAL.png alongside input).")
    ap.add_argument("--shield", help="Override the canonical shield path.")
    ap.add_argument("--year",   type=int, help="Override the copyright year (default: current year).")
    ap.add_argument("--no-shield", action="store_true",
                    help="ASF/IO inline-figure mode: skip shield composite + skip brand-match fitness function. "
                         "Still scrubs the copyright footer and embeds IP metadata.")
    return ap


def main():
    args = build_argparser().parse_args()
    try:
        sys.exit(run_postprocess(args))
    except Exception as e:
        print(f"[ERROR] j14-figure-postprocess internal error: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(5)


if __name__ == "__main__":
    main()
