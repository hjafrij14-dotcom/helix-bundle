# J14 Helix Operations Mode

The runtime form of the [J14 Three-Pillar Operating Model](https://j14consulting.com).
A managed background service for macOS that enforces brand fidelity, IP compliance,
and decision lineage on every AI-generated artefact your team produces.

## One-line install

```bash
curl -fsSL https://j14consulting.com/install-helix.sh | bash
```

Until that URL is wired up, install directly from this repo:

```bash
curl -fsSL https://raw.githubusercontent.com/<YOUR_GITHUB_USERNAME>/helix-bundle/main/install-helix.sh | bash
```

The installer runs 12 phases and ends with a live end-to-end smoke test.
A fresh Mac becomes a working Helix node in ≈60 seconds.

## What it does

| Capability | Where it lives |
|---|---|
| Watches `~/J14_Figures_Raw` for new artefacts | `j14_helix_daemon.py` |
| Routes each artefact to the right paved-road tool | classifier inside the daemon |
| Composites the canonical J14 shield + IP footer | `idp/j14_figure_postprocess.py` |
| Runs four CAE fitness functions against every output | `cae/j14_cae_fitness.py` |
| Refuses anything that fails the gate, records *why* | SQLite store at `~/.helix/decision_lineage.sqlite` |
| Notifies on every pass and refusal | macOS notifications, optional Slack/Teams webhooks |
| Auto-starts on login, auto-restarts on crash | `launchd` plist installed by the script |

## Architecture (high level)

```
   ┌────────────────────────────┐
   │  Any source: ChatGPT,      │
   │  Claude, hand-drawn,       │
   │  Figma export, CI artefact │
   └──────────────┬─────────────┘
                  │
                  ▼
       ~/J14_Figures_Raw  (watched)
                  │
                  ▼
   ┌────────────────────────────┐
   │  Helix Daemon (launchd)    │
   │   classify  →  dispatch    │
   └──────────────┬─────────────┘
                  │
                  ▼
   ┌────────────────────────────┐
   │  IDP paved-road tool       │
   │   scrub  +  composite      │
   │   shield + copyright       │
   └──────────────┬─────────────┘
                  │
                  ▼
   ┌────────────────────────────┐
   │  CAE Build Gate            │
   │   4 fitness functions      │
   └──────────────┬─────────────┘
                  │   ┌──────────────────────┐
        PASS ─────┼──▶│ ~/J14_Figures_Final  │
                  │   └──────────────────────┘
                  │   ┌──────────────────────┐
        REFUSE ───┴──▶│ refusal slip + DLR   │
                      │ macOS notif / Slack  │
                      └──────────────────────┘
```

All four J14 Control Planes are represented in this runtime:

| Plane | Where it lives in the bundle |
|---|---|
| **AOCC** — Agentic Operations & Control Centre | `j14_helix_daemon.py` |
| **AIE** — Agentic Intelligence Engine | `aie/` — palette lock, canonical shield, AIE bundle |
| **CAE** — Continuous Assurance Engine | `cae/j14_cae_fitness.py` |
| **SG+CI** — Strategic Governance + Continuous Improvement | SQLite DLR store + refusal slips |

## Requirements

- macOS (Intel or Apple Silicon)
- Homebrew (the installer uses it for `cairo` and `tesseract`)
- Python 3.10+
- ~50 MB disk for `~/.helix/` + dependencies

## Verifying a working install

```bash
launchctl list | grep com.j14.helix.daemon       # daemon registered with launchd
sqlite3 ~/.helix/decision_lineage.sqlite \
  "SELECT COUNT(*) FROM dlr;"                     # how many artefacts gated so far
```

Drop a test image:

```bash
cp ~/.helix/aie/shield_1000.png ~/J14_Figures_Raw/EA-99_test.png
sleep 3
tail -5 ~/.helix/logs/daemon.err.log              # see the daemon catch + gate it
```

## Manual / offline install

If you don't want the `curl | bash` flow, clone this repo and run:

```bash
git clone <this-repo>.git
cd helix-bundle
bash helix-install.sh
```

## Optional integrations

Set `OPENAI_API_KEY` in your shell and register the `j14-openai` MCP server with
Claude Desktop or any MCP-compatible host (see Phase 9 of the installer's output)
to let an AI agent generate figures directly into the watched folder. The daemon
will catch each generation and run it through the same CAE Build Gate.

## License

Proprietary — © J14 Consulting, Inc. The brand assets, AIE Bundle, Visual
Identity Lock, and canonical shield are property of J14 Consulting, Inc.
The installer scripts and operational tooling are provided under a commercial
license to engaged clients. Contact j14consulting.com for terms.

## Support

- Documentation: see the J14 Three Target Operating Models white papers
- Live demo: see `J14_Helix_5min_Demo_Script.md`
- Issue tracker: see this repo's GitHub Issues tab once published
- Email: support@j14consulting.com
