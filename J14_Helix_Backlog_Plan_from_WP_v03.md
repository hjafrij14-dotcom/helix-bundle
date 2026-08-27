# Helix Platform — Backlog Plan (derived from the locked v03 trilogy)

**Project:** Helix Enterprise Build.
**Source of truth:** locked v03 trilogy (EA / ASF / IO).
**Current Helix modules:** `cae/` (fitness functions), `aie/`, `idp/` (batch validate, figure post-process),
`j14_openai_mcp.py`, `j14_helix_daemon.py`, installer + config.
**This plan:** the control mechanisms the v03 papers now assert as *mandatory* that Helix does not yet
enforce in code. Helix is the reference implementation of the five shared control planes; these items make
the code match the published operating model.

## Gap analysis (paper → platform)
Helix today covers build-time CAE fitness, an AIE bundle, and IDP validators. The v03 papers added run-lens
controls (AIOps governance, fail-forward, runtime evidence, incident-locus, autonomy boundary), agent
trust/authority, and the production-readiness gate — none of which exist as enforced modules yet.

## Backlog — new / extended Helix modules

**P0 — mandatory controls (paper asserts these; Helix must enforce)**

| ID | Module | Plane | Implements | Acceptance |
|---|---|---|---|---|
| HX-01 | `authority/` Operational Authority Broker | AOCC | Bounded Operational Authority — scoped grants, least privilege, tool-authority allow-list, **runtime revocation / kill-switch**, prompt-injection & context-isolation guards, source-provenance check | An agent exceeding scope is refused and revoked at runtime; event is logged to DLR. |
| HX-02 | `evidence/runtime_packet.py` Runtime Evidence Packet Emitter | CAE/SG+CI | IO Runtime Evidence Packet Standard (full field set) | Every governed runtime action emits a complete, schema-valid packet; action without packet is rejected. |
| HX-03 | `evidence/build_packet.py` Build Evidence Packet Emitter | CAE | ASF Build Evidence Packet | Build artefacts carry intent/spec/grounding/test/security/privacy/approvals/rollback/readiness/lineage. |
| HX-04 | `aiops/action_contract.py` AIOps→Agent Action Contract Gate | AOCC | "AIOps confidence is not authorisation" — enforce SG+CI→AIE→CAE→AOCC before ITSM/SRE act | A high-confidence AIOps recommendation cannot execute without the full chain + rollback readiness. |
| HX-05 | `aocc/autonomy_boundary.py` Autonomy-Boundary Enforcer | AOCC | Bounded Autonomy + Human-on-the-Loop | Actions outside blast-radius/role/cadence escalate to a human; decisions recorded. |
| HX-06 | `cae/production_readiness.py` Production Readiness Contract Gate | CAE | ASF Production Readiness Contract | A release lacking observability/SLO/runbook/rollback/ownership/blast-radius/flags/evidence is blocked from promotion. |

**P1 — run-lens operations & truth**

| ID | Module | Plane | Implements | Acceptance |
|---|---|---|---|---|
| HX-07 | `aie/operational_truth.py` Operational-Truth Validator | AIE | Drift classification (acceptable variation / ERA update / ASF re-delivery / exception) + detections (topology drift, deployment-policy divergence, resilience-objective violation, ungoverned agent, unsupported dependency) | Confirmed drift routes back as a governed proposal; nothing silently absorbed/corrected. |
| HX-08 | `ops/fail_forward.py` Governed Fail-Forward Controller | AOCC/SG+CI | Governed Fail-Forward | Rollback-vs-roll-forward choice is recorded, canaried, blast-radius-measured; irreversible/repeat-fix escalates. |
| HX-09 | `ops/incident_locus.py` Incident-Locus Classifier | all | Incident-Locus Classifier routing | Each incident is routed to the owning plane with rationale. |
| HX-10 | `sgci/` Service Graph + Customer Intelligence | SG+CI | Customer-impact / blast-radius / journey mapping | Blast radius reported in customers & journeys, not hosts. |
| HX-11 | `aiops/signal_intelligence.py` | (feeds IO) | AIOps signal layer (correlate/anomaly/predict/explain) | Outputs candidate + confidence + **uncertainty** + evidence bundle; holds no production authority. |

**P2 — adaptive & competence**

| ID | Module | Implements | Acceptance |
|---|---|---|---|
| HX-12 | `ops/adaptive_engine.py` | Adaptive Engine | Verified outcomes tune runbooks/thresholds/fitness functions + propose ERA updates. |
| HX-13 | `ops/autonomous_loop.py` | Autonomous Operating Loop | Observe→correlate→decide→act-in-bounds→verify→learn, each turn CAE-gated/AOCC-bounded/DLR-recorded. |
| HX-14 | `competence/gameday.py` | Human Competence Preservation | Schedules + evidences game-days, drills, verifier rotation, circuit-breaker exercises. |
| HX-15 | extend `cae/j14_cae_fitness.py` | new fitness functions | Add language/number/claim + bias/false-positive + caller-ID-attestation checks reflected in the v03 anchors. |

**Integration / stubs note (per project rule):** HX-04, HX-07, HX-10, HX-11 require external connections
(AIOps/observability, CMDB/ITSM, cloud control planes). Ship them with **proxies/stubs** so Helix is
demoable end-to-end; mark each stub boundary in code (`# J14-STUB: replace at install`) for completion
during deployment.

## Sequencing & dependencies
P0 (HX-01..06) are the enforcement spine and depend on the Playbook solution designs PB-31..37. Build
Playbook design → Helix code → demo. P1/P2 follow. Update `J14_Helix_Platform_Release_Plan_FOR_HELIX_
ENTERPRISE_BUILD_PROJECT.md` to fold these into the release train.
