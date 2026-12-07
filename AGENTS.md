# AuditReel development guide

Read the README, [architecture](docs/architecture.md), [runbook](docs/runbook.md) and
[capture schema](docs/capture-format.md) before changing shared contracts.

The browser half is interactive; the pipeline after `capture.json` is deterministic.
Keep that boundary. Use fictional fixtures in tests. Keep run briefs, recordings, lead
data, credentials and browser state outside Git. Do not weaken evidence, consent, QA or
human-approval gates to get a render. Never use the tests to initiate live capture or
outreach.
