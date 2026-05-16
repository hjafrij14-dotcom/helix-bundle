#!/usr/bin/env python3
"""J14 Helix Daemon — file-watcher + dispatcher + Decision Lineage Record logger.

This is the runtime heart of Helix Operations Mode. It watches a set of folders
for new artefacts (PNG figures, DOCX whitepapers, etc.), classifies each one,
dispatches to the appropriate paved-road tool, captures the CAE Build Gate
result, and writes a signed Decision Lineage Record to the local SQLite store.

USAGE
    # One-shot run (foreground, for testing):
    python3 j14_helix_daemon.py

    # As a launchd service on macOS:
    launchctl load ~/Library/LaunchAgents/com.j14.helix.daemon.plist

CONFIGURATION
    Reads ~/.helix/helix.config.toml. See helix.config.toml.example.

ARCHITECTURE
    Watcher (watchdog)
      └─ on_created(*.png in $RAW_FIGURE_FOLDER)
         └─ classify_artefact()  → figure-class / EA / ASF / IO
            └─ run paved-road tool with appropriate --no-shield flag
               └─ parse Evidence Pack JSON
                  └─ write Decision Lineage Record to SQLite
                     └─ (optionally) post macOS notification
                     └─ (optionally) Slack / email on refusal
"""
from __future__ import annotations
import datetime
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import time
import typing as T

logger = logging.getLogger("j14-helix-daemon")
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s: %(message)s")

try:
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler
except ImportError:
    print("ERROR: watchdog is not installed. Run: pip install watchdog", file=sys.stderr)
    sys.exit(1)

# Try TOML support for config (Python 3.11+ has tomllib; before that, fall back to JSON)
try:
    import tomllib as _toml_lib   # type: ignore
    def load_toml(p): return _toml_lib.loads(open(p, "rb").read().decode("utf-8"))
except ImportError:
    try:
        import tomli as _toml_lib   # type: ignore
        def load_toml(p): return _toml_lib.loads(open(p).read())
    except ImportError:
        load_toml = None


# =============================================================================
# CONFIG
# =============================================================================
HELIX_HOME = os.environ.get("HELIX_HOME", os.path.expanduser("~/.helix"))
CONFIG_PATH = os.path.join(HELIX_HOME, "helix.config.toml")
DLR_DB_PATH = os.path.join(HELIX_HOME, "decision_lineage.sqlite")
DEFAULT_RAW_FOLDER = os.path.expanduser("~/J14_Figures_Raw")
DEFAULT_FINAL_FOLDER = os.path.expanduser("~/J14_Figures_Final")


def _expand(p):
    """Expand ~ and environment variables in a path string."""
    if isinstance(p, str):
        return os.path.expanduser(os.path.expandvars(p))
    return p


def load_config() -> dict:
    """Load helix.config.toml or fall back to defaults.

    All path-bearing fields (watched_folders, final_folder, paved_road_tool)
    are run through os.path.expanduser/expandvars so TOML values written
    with literal `~` are resolved correctly.
    """
    defaults = {
        "watched_folders": [DEFAULT_RAW_FOLDER],
        "final_folder":    DEFAULT_FINAL_FOLDER,
        "paved_road_tool": os.path.expanduser("~/.helix/idp/j14_figure_postprocess.py"),
        "ea_figure_pattern": r"^(EA[-_]?\d{1,2})",
        "asf_figure_pattern": r"^(ASF[-_]?\d{1,2})",
        "io_figure_pattern":  r"^(IO[-_]?\d{1,2})",
        "macos_notifications": True,
        "slack_webhook_url": None,
    }
    cfg = dict(defaults)
    if load_toml and os.path.exists(CONFIG_PATH):
        try:
            user_cfg = load_toml(CONFIG_PATH)
            cfg.update(user_cfg)
        except Exception as e:
            logger.warning("could not parse %s: %s", CONFIG_PATH, e)

    # Expand ~ and $VARS in every path-bearing field, whether sourced
    # from defaults or from the TOML file.
    if isinstance(cfg.get("watched_folders"), list):
        cfg["watched_folders"] = [_expand(p) for p in cfg["watched_folders"]]
    cfg["final_folder"]    = _expand(cfg.get("final_folder"))
    cfg["paved_road_tool"] = _expand(cfg.get("paved_road_tool"))
    return cfg


# =============================================================================
# DECISION LINEAGE RECORD STORE
# =============================================================================
DLR_SCHEMA = """
CREATE TABLE IF NOT EXISTS dlr (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    artefact_id     TEXT NOT NULL,
    artefact_path   TEXT NOT NULL,
    artefact_class  TEXT,
    paved_road_mode TEXT,
    ran_at          TEXT,
    exit_code       INTEGER,
    verdict         TEXT,
    duration_ms     INTEGER,
    fitness_passed  INTEGER,
    fitness_total   INTEGER,
    fitness_summary TEXT,
    evidence_pack   TEXT,
    refusal_slip    TEXT,
    verifier_signed_at TEXT,
    verifier_name      TEXT
);
CREATE INDEX IF NOT EXISTS idx_dlr_artefact ON dlr(artefact_id);
CREATE INDEX IF NOT EXISTS idx_dlr_ran_at ON dlr(ran_at);
"""

import threading

_DLR_WRITE_LOCK = threading.Lock()


def open_dlr_db() -> sqlite3.Connection:
    """Open the DLR SQLite store.

    check_same_thread=False allows the watchdog observer thread to write to
    the connection that the main thread opened. We serialise writes through
    _DLR_WRITE_LOCK to keep SQLite happy.
    """
    os.makedirs(os.path.dirname(DLR_DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DLR_DB_PATH, check_same_thread=False)
    conn.executescript(DLR_SCHEMA)
    conn.commit()
    return conn


def record_dlr(conn, **kwargs):
    cols = ", ".join(kwargs.keys())
    placeholders = ", ".join(["?"] * len(kwargs))
    with _DLR_WRITE_LOCK:
        conn.execute(
            f"INSERT INTO dlr ({cols}) VALUES ({placeholders})",
            tuple(kwargs.values()),
        )
        conn.commit()


# =============================================================================
# CLASSIFIER
# =============================================================================
def classify_artefact(path: str, cfg: dict) -> dict:
    """Decide which paved-road mode and TOM family this file belongs to."""
    name = os.path.basename(path)
    if re.match(cfg["ea_figure_pattern"], name, re.IGNORECASE):
        return {"class": "figure", "tom": "EA",  "paved_road_mode": "ea_shield_composite"}
    if re.match(cfg["asf_figure_pattern"], name, re.IGNORECASE):
        return {"class": "figure", "tom": "ASF", "paved_road_mode": "asf_io_inline"}
    if re.match(cfg["io_figure_pattern"], name, re.IGNORECASE):
        return {"class": "figure", "tom": "IO",  "paved_road_mode": "asf_io_inline"}
    return {"class": "unknown", "tom": None, "paved_road_mode": None}


# =============================================================================
# DISPATCHER
# =============================================================================
def dispatch(path: str, cfg: dict, conn: sqlite3.Connection) -> dict:
    """Run the paved-road tool on a file and capture the Evidence Pack."""
    classification = classify_artefact(path, cfg)
    if classification["class"] == "unknown":
        logger.info("unclassified artefact, skipping: %s", path)
        return {"skipped": True}

    tool = cfg["paved_road_tool"]
    final_dir = cfg["final_folder"]
    os.makedirs(final_dir, exist_ok=True)
    output_path = os.path.join(
        final_dir,
        os.path.splitext(os.path.basename(path))[0] + "_FINAL.png",
    )

    cmd = ["python3", tool, path, "--output", output_path]
    if classification["paved_road_mode"] == "asf_io_inline":
        cmd.append("--no-shield")

    logger.info("dispatching: %s → %s (mode=%s)",
                os.path.basename(path), os.path.basename(output_path),
                classification["paved_road_mode"])

    start = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    duration_ms = int((time.time() - start) * 1000)

    # Log subprocess stderr on non-zero exit so we can diagnose internal errors
    # without having to manually re-run the paved-road tool.
    if proc.returncode != 0:
        if proc.stderr:
            logger.warning("paved-road STDERR:\n%s", proc.stderr.strip())
        if proc.stdout:
            logger.warning("paved-road STDOUT:\n%s", proc.stdout.strip())

    evidence_path = output_path.replace(".png", ".evidence.json")
    evidence = None
    if os.path.exists(evidence_path):
        try:
            with open(evidence_path) as f:
                evidence = json.load(f)
        except Exception:
            pass

    fitness_passed = fitness_total = 0
    fitness_summary = None
    refusal_slip = None
    if evidence:
        fr = evidence.get("fitness_results") or {}
        results = fr.get("results") or []
        fitness_total = len(results)
        fitness_passed = sum(1 for r in results if r.get("passed"))
        fitness_summary = json.dumps([
            {"name": r["name"], "passed": r["passed"], "metric": str(r["metric"])[:60]}
            for r in results
        ])
        if not fr.get("all_passed", True):
            refusal_slip = "\n".join(
                f"✗ {r['name']}: {r['reason']}"
                for r in results if not r["passed"]
            )
    elif proc.returncode != 0:
        # No evidence pack produced means the paved-road tool crashed before
        # writing one. Use stderr as the refusal slip so the DLR captures it.
        refusal_slip = (proc.stderr or "").strip() or f"paved-road exited {proc.returncode} with no stderr"

    artefact_id = classification.get("tom", "?") + "/" + os.path.basename(path)
    record_dlr(
        conn,
        artefact_id=artefact_id,
        artefact_path=path,
        artefact_class=classification["class"],
        paved_road_mode=classification["paved_road_mode"],
        ran_at=datetime.datetime.now().isoformat(),
        exit_code=proc.returncode,
        verdict=("PASS" if proc.returncode == 0 else f"REFUSED (exit {proc.returncode})"),
        duration_ms=duration_ms,
        fitness_passed=fitness_passed,
        fitness_total=fitness_total,
        fitness_summary=fitness_summary,
        evidence_pack=evidence_path if evidence else None,
        refusal_slip=refusal_slip,
        verifier_signed_at=None,
        verifier_name=None,
    )

    verdict = "PASS" if proc.returncode == 0 else f"REFUSED (exit {proc.returncode})"
    logger.info("  → %s (%d ms)", verdict, duration_ms)

    # macOS desktop notification
    if cfg.get("macos_notifications") and sys.platform == "darwin":
        emoji = "✅" if proc.returncode == 0 else "❌"
        title = f"{emoji} {classification['tom']} {os.path.basename(path)}"
        subprocess.run([
            "osascript", "-e",
            f'display notification "{verdict}" with title "{title}"'
        ], check=False)

    # Slack notification on refusal
    if proc.returncode != 0 and cfg.get("slack_webhook_url"):
        try:
            import urllib.request
            payload = {
                "text": f"🚨 J14 Helix Daemon — CAE refusal on {classification['tom']} `{os.path.basename(path)}`\n```{refusal_slip or 'see logs'}```"
            }
            req = urllib.request.Request(
                cfg["slack_webhook_url"],
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            urllib.request.urlopen(req, timeout=5)
        except Exception as e:
            logger.warning("slack notification failed: %s", e)

    return {
        "classification": classification,
        "verdict": verdict,
        "duration_ms": duration_ms,
        "evidence_pack": evidence_path if evidence else None,
        "refusal_slip": refusal_slip,
    }


# =============================================================================
# WATCHER
# =============================================================================
class HelixHandler(FileSystemEventHandler):
    def __init__(self, cfg: dict, conn: sqlite3.Connection):
        self.cfg = cfg
        self.conn = conn

    def on_created(self, event):
        if event.is_directory:
            return
        if not event.src_path.lower().endswith(".png"):
            return
        # Skip files in the FINAL folder (already-processed outputs)
        if os.path.basename(event.src_path).endswith("_FINAL.png"):
            return
        # Wait briefly for the writer to finish
        time.sleep(0.5)
        try:
            dispatch(event.src_path, self.cfg, self.conn)
        except Exception as e:
            logger.exception("dispatch failed for %s: %s", event.src_path, e)


# =============================================================================
# MAIN
# =============================================================================
def main():
    cfg = load_config()
    logger.info("=== J14 Helix Daemon ===")
    logger.info("  HELIX_HOME      : %s", HELIX_HOME)
    logger.info("  DLR DB          : %s", DLR_DB_PATH)
    logger.info("  paved-road tool : %s", cfg["paved_road_tool"])
    logger.info("  watched folders : %s", cfg["watched_folders"])
    logger.info("  final folder    : %s", cfg["final_folder"])

    if not os.path.exists(cfg["paved_road_tool"]):
        logger.error("paved-road tool not found at %s — install Helix first.",
                     cfg["paved_road_tool"])
        sys.exit(1)

    conn = open_dlr_db()
    handler = HelixHandler(cfg, conn)
    observer = Observer()
    for folder in cfg["watched_folders"]:
        os.makedirs(folder, exist_ok=True)
        observer.schedule(handler, folder, recursive=True)
        logger.info("  watching: %s (recursive)", folder)
    observer.start()
    logger.info("Helix Daemon running. Drop a J14-named PNG into a watched folder.")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("shutting down…")
        observer.stop()
    observer.join()
    conn.close()


if __name__ == "__main__":
    main()
