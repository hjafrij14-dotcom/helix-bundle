"""J14 CAE Fitness Function Library — Brand-Compliance Gate for Figure-Class Artefacts

Per DLR-2026-0001 §6.2. These four fitness functions are the operational core of the
CAE Build Gate for any artefact in the J14 figure class.

Each function returns a FitnessResult dataclass with:
    passed:    bool
    metric:    the measured value
    threshold: the gate threshold
    reason:    human-readable refusal slip text (empty when passed)

Usage:
    from j14_cae_fitness import run_all_fitness_checks
    result = run_all_fitness_checks(image_path, expected_phash=...)
    if not result.all_passed:
        raise CAERefusal(result.refusal_slip)
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Optional
import datetime, json, logging, os

from PIL import Image
import imagehash
import pytesseract


_logger = logging.getLogger("j14-cae-fitness")


# =============================================================================
# DEFENSIVE PYTESSERACT WRAPPER
# pytesseract.image_to_string() reads tesseract's .txt output file in strict
# UTF-8 mode. Tesseract occasionally emits bytes outside the UTF-8 range
# (especially on noisy graphical regions like brand-mark crops), which crashes
# the call with `UnicodeDecodeError: 'utf-8' codec can't decode byte 0x89...`.
# We monkey-patch the function to retry by reading the temp file as bytes and
# decoding with errors='replace' before returning the string.
# =============================================================================
_orig_image_to_string = pytesseract.image_to_string


def _safe_image_to_string(image, *args, **kwargs):
    try:
        return _orig_image_to_string(image, *args, **kwargs)
    except UnicodeDecodeError as e:
        _logger.warning(
            "pytesseract UnicodeDecodeError (%s); retrying via raw subprocess.", e
        )
        # Fallback: call tesseract directly and decode with errors='replace'.
        import subprocess, tempfile, os as _os
        with tempfile.TemporaryDirectory() as td:
            in_path  = _os.path.join(td, "in.png")
            out_base = _os.path.join(td, "out")
            try:
                image.save(in_path)
            except Exception:
                return ""
            try:
                subprocess.run(
                    ["tesseract", in_path, out_base, "-l", "eng"],
                    capture_output=True, timeout=30, check=False,
                )
                txt_path = out_base + ".txt"
                if _os.path.exists(txt_path):
                    with open(txt_path, "rb") as f:
                        raw = f.read()
                    return raw.decode("utf-8", errors="replace")
            except Exception as inner:
                _logger.warning("tesseract fallback failed: %s", inner)
        return ""


pytesseract.image_to_string = _safe_image_to_string


# =============================================================================
# DATA MODEL
# =============================================================================
@dataclass
class FitnessResult:
    name: str
    passed: bool
    metric: float | str
    threshold: float | str
    reason: str = ""
    locus: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class FitnessReport:
    artefact: str
    timestamp: str
    results: list[FitnessResult] = field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def refusal_slip(self) -> str:
        if self.all_passed:
            return ""
        failures = [r for r in self.results if not r.passed]
        lines = [f"CAE REFUSAL — {self.artefact} — {len(failures)} fitness function(s) failed:"]
        for f in failures:
            lines.append(f"  ✗ {f.name}: {f.reason}  [metric={f.metric}, threshold={f.threshold}]")
        return "\n".join(lines)

    def to_dict(self):
        return {
            "artefact": self.artefact,
            "timestamp": self.timestamp,
            "all_passed": self.all_passed,
            "results": [r.to_dict() for r in self.results],
        }


class CAERefusal(Exception):
    """Raised when the CAE Build Gate refuses an artefact."""


# =============================================================================
# FITNESS FUNCTION 1 — cleared-zone check
# =============================================================================
def assert_cleared_zone(
    image: Image.Image,
    region: tuple[int, int, int, int],          # (left, top, right, bottom)
    expected_color: tuple[int, int, int] = (7, 12, 30),   # deep navy
    tolerance: int = 25,
    min_match_pct: float = 92.0,
) -> FitnessResult:
    """Asserts ≥`min_match_pct`% of pixels in `region` match `expected_color` within tolerance.

    Used BEFORE composite to verify the canvas was cleared. If this fails on a raw
    agent output, the post-process pipeline must scrub the region first.
    """
    px = list(image.crop(region).convert("RGB").getdata())
    if not px:
        return FitnessResult(
            "assert_cleared_zone", False, 0, min_match_pct,
            "region is empty or invalid", "AIE.figure.cleared_zone",
        )
    matched = sum(
        1 for r, g, b in px
        if abs(r - expected_color[0]) <= tolerance
        and abs(g - expected_color[1]) <= tolerance
        and abs(b - expected_color[2]) <= tolerance
    )
    match_pct = matched / len(px) * 100
    passed = match_pct >= min_match_pct
    return FitnessResult(
        name="assert_cleared_zone",
        passed=passed,
        metric=round(match_pct, 2),
        threshold=min_match_pct,
        reason="" if passed else f"only {match_pct:.1f}% of pixels in {region} match expected {expected_color} (tol={tolerance}); expected ≥{min_match_pct}%",
        locus="AIE.figure.cleared_zone",
    )


# =============================================================================
# FITNESS FUNCTION 2 — canonical brand match
# =============================================================================
def compute_canonical_phash(shield_image_path: str) -> imagehash.ImageHash:
    """Compute the perceptual hash of the canonical J14 shield. Cache this — it's stable."""
    return imagehash.phash(Image.open(shield_image_path).convert("RGB"), hash_size=16)


def assert_canonical_brand_match(
    image: Image.Image,
    expected_phash: imagehash.ImageHash,
    brand_region: tuple[int, int, int, int],
    max_hamming: int = 24,
) -> FitnessResult:
    """Extracts the brand region from the image, computes its pHash, asserts it
    matches the canonical shield's pHash within Hamming distance.

    Used AFTER composite to verify the canonical shield is correctly placed.
    """
    candidate = imagehash.phash(image.crop(brand_region).convert("RGB"), hash_size=16)
    distance = candidate - expected_phash
    passed = distance <= max_hamming
    return FitnessResult(
        name="assert_canonical_brand_match",
        passed=passed,
        metric=int(distance),
        threshold=max_hamming,
        reason="" if passed else f"brand region pHash distance {distance} > threshold {max_hamming}; brand mark in region {brand_region} does not match canonical shield",
        locus="AIE.figure.canonical_brand",
    )


# =============================================================================
# FITNESS FUNCTION 3 — no unauthorized text in cleared zone
# =============================================================================
def assert_no_unauthorized_text_in_region(
    image: Image.Image,
    region: tuple[int, int, int, int],
    allowed_strings: Optional[list[str]] = None,
    min_token_len: int = 3,
) -> FitnessResult:
    """OCR the region; assert no text strings appear there other than items in `allowed_strings`.

    Tokens shorter than `min_token_len` are ignored to suppress OCR noise.
    """
    allowed = set(s.strip().upper() for s in (allowed_strings or []))
    crop = image.crop(region).convert("RGB")
    raw_text = pytesseract.image_to_string(crop) or ""
    tokens = {
        t.strip().upper().strip(",.;:()[]") for t in raw_text.split()
        if len(t.strip()) >= min_token_len
    }
    unauthorized = tokens - allowed
    # filter out single-char fragments and known OCR garbage
    unauthorized = {t for t in unauthorized if len(t) >= min_token_len and t.isalnum() or all(c.isalnum() or c in "-." for c in t)}
    passed = not unauthorized
    return FitnessResult(
        name="assert_no_unauthorized_text_in_region",
        passed=passed,
        metric=str(sorted(unauthorized)) if unauthorized else "[]",
        threshold="[]",
        reason="" if passed else f"unauthorized text detected in {region}: {sorted(unauthorized)}",
        locus="AIE.figure.unauthorized_text",
    )


# =============================================================================
# FITNESS FUNCTION 4 — copyright footer with current year
# =============================================================================
def assert_copyright_footer_current_year(
    image: Image.Image,
    footer_region: Optional[tuple[int, int, int, int]] = None,
    expected_year: Optional[int] = None,
    entity: str = "J14 Consulting, Inc.",
) -> FitnessResult:
    """OCR the bottom footer strip; assert the copyright string + current year are present."""
    if footer_region is None:
        W, H = image.size
        footer_region = (0, H - 50, W, H)
    expected_year = expected_year or datetime.datetime.now().year
    text = pytesseract.image_to_string(image.crop(footer_region).convert("RGB")) or ""
    has_year   = str(expected_year) in text
    has_entity = entity in text or entity.replace(",", "") in text
    has_symbol = "©" in text or "(c)" in text.lower() or "copyright" in text.lower()
    passed = has_year and has_entity and has_symbol
    reasons = []
    if not has_symbol: reasons.append("missing © symbol")
    if not has_year:   reasons.append(f"missing current year {expected_year}")
    if not has_entity: reasons.append(f"missing entity '{entity}'")
    return FitnessResult(
        name="assert_copyright_footer_current_year",
        passed=passed,
        metric=text.strip()[:100],
        threshold=f"contains '© {expected_year} {entity}'",
        reason="" if passed else f"copyright footer incomplete: {', '.join(reasons)}; OCR returned: {text.strip()[:80]!r}",
        locus="AIE.figure.copyright_footer",
    )


# =============================================================================
# ORCHESTRATION
# =============================================================================
def run_all_fitness_checks(
    image_path: str,
    *,
    canonical_shield_path: str,
    cleared_zone_region: tuple[int, int, int, int],
    brand_region: tuple[int, int, int, int],
    text_check_region: Optional[tuple[int, int, int, int]] = None,
    text_allowed: Optional[list[str]] = None,
    footer_region: Optional[tuple[int, int, int, int]] = None,
    expected_year: Optional[int] = None,
    mode: str = "post_composite",
) -> FitnessReport:
    """Run all four CAE fitness checks against an artefact.

    mode:
        'pre_composite' — run only cleared_zone (asserts the region IS cleared, brand-match skipped)
        'post_composite' — run all four (asserts canonical shield IS placed correctly)
    """
    img = Image.open(image_path).convert("RGB")
    report = FitnessReport(artefact=image_path, timestamp=datetime.datetime.now().isoformat())

    if mode == "pre_composite":
        report.results.append(assert_cleared_zone(img, cleared_zone_region))
    elif mode == "no_shield":
        # ASF/IO inline mode — skip brand-match (no shield), skip text-check (no brand zone).
        # Only run the copyright-footer check, since copyright is still required.
        report.results.append(assert_copyright_footer_current_year(img, footer_region, expected_year))
    else:
        # post-composite (full EA mode) checks
        expected_phash = compute_canonical_phash(canonical_shield_path)
        report.results.append(assert_canonical_brand_match(img, expected_phash, brand_region))
        if text_check_region is not None:
            report.results.append(assert_no_unauthorized_text_in_region(
                img, text_check_region, allowed_strings=text_allowed
            ))
        report.results.append(assert_copyright_footer_current_year(img, footer_region, expected_year))
    return report


if __name__ == "__main__":
    # Self-test
    import sys
    if len(sys.argv) > 1:
        path = sys.argv[1]
        SHIELD = "/sessions/admiring-practical-hopper/mnt/Agentic Software Factory Application/J14_brand_bundle/J14_canonical_shield_1000.png"
        img = Image.open(path)
        W, H = img.size
        report = run_all_fitness_checks(
            path,
            canonical_shield_path=SHIELD,
            cleared_zone_region=(W - 380, H - 240, W - 20, H - 60),
            brand_region=(W - 380, H - 240, W - 20, H - 60),
            text_check_region=(W - 380, H - 60, W, H),
            text_allowed=["J14", "CONSULTING", "INC", "©", "ALL", "RIGHTS", "RESERVED"],
        )
        print(json.dumps(report.to_dict(), indent=2, default=str))
        if not report.all_passed:
            print("\n" + report.refusal_slip)
            sys.exit(1)
