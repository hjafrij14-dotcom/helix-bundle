#!/usr/bin/env python3
"""j14-batch-validate — Run the paved-road tool across every figure in a folder.

Recursively finds all PNG figures in <input_folder>, runs j14-figure-postprocess on each,
aggregates results into one consolidated Evidence Pack JSON + a summary Markdown report.

Usage:
    j14_batch_validate.py <input_folder> [--output-dir DIR]

Skips files already in the output folder, and files containing '_paved_road' in their name.
"""
from __future__ import annotations
import argparse, datetime, json, os, subprocess, sys, glob, re

# Resolve the paved-road tool path
THIS_DIR = os.path.dirname(os.path.abspath(__file__))
PAVED_ROAD_TOOL = os.path.join(THIS_DIR, "j14_figure_postprocess.py")


EXIT_CODE_MEANING = {
    0: "✓ pass — Build Gate accepted",
    1: "✗ cleared_zone failed",
    2: "✗ canonical_brand_match failed",
    3: "✗ unauthorized_text_in_region failed",
    4: "✗ copyright_footer_current_year failed",
    5: "✗ internal error",
}


def discover_figures(input_folder: str) -> list[str]:
    """Find all PNGs to process. Skip outputs from prior runs."""
    figures = []
    skip_patterns = ["_paved_road", "_FINAL.png"]
    for root, _, files in os.walk(input_folder):
        # skip our own output directory
        if "00_paved_road_outputs" in root: continue
        if "j14-operating-model" in root: continue
        for f in files:
            if not f.lower().endswith(".png"): continue
            if any(p in f for p in skip_patterns): continue
            figures.append(os.path.join(root, f))
    return sorted(figures)


def process_one(input_path: str, output_dir: str) -> dict:
    """Run the paved-road tool on one figure. Return a result record."""
    name = os.path.basename(input_path)
    stem = os.path.splitext(name)[0]
    output_path = os.path.join(output_dir, f"{stem}_FINAL.png")

    start = datetime.datetime.now()
    proc = subprocess.run(
        ["python3", PAVED_ROAD_TOOL, input_path, "--output", output_path],
        capture_output=True, text=True,
    )
    duration_ms = int((datetime.datetime.now() - start).total_seconds() * 1000)

    # Read the per-figure Evidence Pack if it was produced
    evidence_path = output_path.replace(".png", ".evidence.json")
    evidence = None
    if os.path.exists(evidence_path):
        try:
            with open(evidence_path) as f:
                evidence = json.load(f)
        except Exception:
            pass

    return {
        "input": input_path,
        "output": output_path if os.path.exists(output_path) else None,
        "evidence_pack": evidence_path if evidence else None,
        "exit_code": proc.returncode,
        "verdict": EXIT_CODE_MEANING.get(proc.returncode, f"exit {proc.returncode}"),
        "duration_ms": duration_ms,
        "stdout_tail": proc.stdout.splitlines()[-6:] if proc.stdout else [],
        "stderr_tail": proc.stderr.splitlines()[-3:] if proc.stderr else [],
        "evidence_summary": _summarize_evidence(evidence),
    }


def _summarize_evidence(evidence: dict | None) -> dict | None:
    if not evidence: return None
    fr = evidence.get("fitness_results") or {}
    results = fr.get("results") or []
    return {
        "all_passed": fr.get("all_passed"),
        "checks": [
            {
                "name":      r.get("name"),
                "passed":    r.get("passed"),
                "metric":    r.get("metric"),
                "threshold": r.get("threshold"),
            }
            for r in results
        ],
        "shield_placement": evidence.get("shield_placement"),
    }


def render_report_md(input_folder: str, results: list[dict], out_path: str) -> None:
    """Render the human-readable batch report."""
    now = datetime.datetime.now().isoformat()
    passed = [r for r in results if r["exit_code"] == 0]
    failed = [r for r in results if r["exit_code"] != 0]
    lines = [
        "# J14 Figure-Class Batch Validation Report",
        "",
        f"- **Input folder:** `{input_folder}`",
        f"- **Run at:** {now}",
        f"- **Total figures:** {len(results)}",
        f"- **Passed CAE Build Gate:** {len(passed)}",
        f"- **Refused:** {len(failed)}",
        "",
        "Per AIE Bundle REV. B — every figure that passes this validation is promoted to Evidence Pack and is eligible for inclusion in any J14 deliverable. Refused figures must be remediated before they ship.",
        "",
        "## Summary",
        "",
        "| Figure | Verdict | Duration | Brand match | Unauth text | Copyright |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        name = os.path.basename(r["input"])
        evs = r.get("evidence_summary")
        verdict = "✓ PASS" if r["exit_code"] == 0 else f"✗ exit {r['exit_code']}"
        dur = f"{r['duration_ms']} ms"

        def cell(check_name):
            if not evs: return "—"
            for c in evs["checks"]:
                if check_name in c["name"]:
                    return ("✓ " if c["passed"] else "✗ ") + str(c["metric"])
            return "—"

        lines.append(
            f"| `{name}` | {verdict} | {dur} | {cell('canonical_brand')} | {cell('unauthorized_text')} | {cell('copyright_footer')} |"
        )

    # Refusal details, if any
    if failed:
        lines.append("")
        lines.append("## Refusals — remediation required")
        lines.append("")
        for r in failed:
            name = os.path.basename(r["input"])
            lines.append(f"### {name}")
            lines.append(f"- **Exit code:** {r['exit_code']} — {r['verdict']}")
            if r.get("stdout_tail"):
                lines.append(f"- **Tool tail:**")
                lines.append("  ```")
                for ln in r["stdout_tail"]:
                    lines.append(f"  {ln}")
                lines.append("  ```")
            if r.get("evidence_summary"):
                lines.append(f"- **Failing checks:**")
                for c in r["evidence_summary"]["checks"]:
                    if not c["passed"]:
                        lines.append(f"  - `{c['name']}`: metric={c['metric']} threshold={c['threshold']}")
            lines.append("")

    # Passing details, condensed
    if passed:
        lines.append("")
        lines.append("## Passed figures — promoted to Evidence Pack")
        lines.append("")
        for r in passed:
            name = os.path.basename(r["input"])
            evs = r.get("evidence_summary") or {}
            sp = evs.get("shield_placement") or {}
            lines.append(f"- `{name}` → `{os.path.basename(r['output'])}` · shield at ({sp.get('x', '?')}, {sp.get('y', '?')}) size {sp.get('width', '?')}×{sp.get('height', '?')}px · Evidence Pack: `{os.path.basename(r['evidence_pack'])}`")
        lines.append("")

    lines.extend([
        "",
        "## References",
        "",
        "- AIE Bundle REV. B — `aie/J14_AIE_Bundle_REV_B.md`",
        "- CAE Fitness Library — `cae/j14_cae_fitness.py`",
        "- IDP Paved-Road Tool — `idp/j14_figure_postprocess.py`",
        "- Triggering DLR — `J14_DLR-2026-0001_EA-01_Hallucination_Incident_Report.docx`",
    ])
    with open(out_path, "w") as f:
        f.write("\n".join(lines))


def render_consolidated_evidence_pack(input_folder: str, results: list[dict], out_path: str) -> None:
    pack = {
        "tool":            "j14-batch-validate",
        "tool_version":    "1.0.0",
        "spec_ref":        "AIE Bundle REV. B + DLR-2026-0001",
        "input_folder":    input_folder,
        "produced_at":     datetime.datetime.now().isoformat(),
        "summary": {
            "total":       len(results),
            "passed":      sum(1 for r in results if r["exit_code"] == 0),
            "refused":     sum(1 for r in results if r["exit_code"] != 0),
        },
        "results": results,
    }
    with open(out_path, "w") as f:
        json.dump(pack, f, indent=2, default=str)


def main():
    ap = argparse.ArgumentParser(prog="j14-batch-validate",
                                  description="Run the paved-road tool across every figure in a folder.")
    ap.add_argument("input_folder", help="Folder to scan recursively for PNG figures.")
    ap.add_argument("--output-dir", help="Where the *_FINAL.png + Evidence Packs go. "
                                          "Defaults to <input_folder>/00_paved_road_outputs/.")
    args = ap.parse_args()

    input_folder = os.path.abspath(args.input_folder)
    output_dir   = args.output_dir or os.path.join(input_folder, "00_paved_road_outputs")
    os.makedirs(output_dir, exist_ok=True)

    figures = discover_figures(input_folder)
    if not figures:
        print(f"[!] no figures found in {input_folder}", file=sys.stderr)
        return 1

    print(f"=== J14 Batch Validation ===")
    print(f"Input  : {input_folder}")
    print(f"Output : {output_dir}")
    print(f"Found  : {len(figures)} figure(s)")
    print()

    results = []
    for i, fig in enumerate(figures, 1):
        name = os.path.basename(fig)
        print(f"[{i:>2}/{len(figures)}] {name}", end="  ", flush=True)
        r = process_one(fig, output_dir)
        results.append(r)
        print(r["verdict"], f"({r['duration_ms']} ms)")

    # Consolidated outputs
    md_path   = os.path.join(input_folder, "00_BATCH_VALIDATION_REPORT.md")
    json_path = os.path.join(input_folder, "00_BATCH_VALIDATION_REPORT.json")
    render_report_md(input_folder, results, md_path)
    render_consolidated_evidence_pack(input_folder, results, json_path)

    passed = sum(1 for r in results if r["exit_code"] == 0)
    failed = len(results) - passed
    print()
    print(f"=== Summary ===")
    print(f"Passed CAE Build Gate : {passed}/{len(results)}")
    print(f"Refused               : {failed}/{len(results)}")
    print()
    print(f"Report (Markdown) : {md_path}")
    print(f"Evidence Pack     : {json_path}")
    print(f"Outputs           : {output_dir}/")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
