# Security

## Reporting

Report suspected vulnerabilities privately through GitHub Security Advisories on this
repository. Do not open a public issue containing credentials, capture data, lead data or
personal data.

## What this repository contains

The public snapshot contains source code, synthetic fixtures, documentation and the demo
assets. It does not contain credentials, browser profiles, recordings, lead stores or run
artifacts. Keep it that way: do not commit `.env`, `state/`, `out/` or anything under
`docs/assets` that is a recording rather than a finished still or demo loop.

## Live capture

Live capture uses an isolated, signed-out Chrome profile on verified US egress. It is an
operator-run workflow, not a hosted service. A CAPTCHA is a hard stop; do not work around
a platform challenge to obtain evidence.

## Dependencies

The Remotion renderer is pinned. `npm audit` is not currently a CI gate because several
advisories are transitive to the Remotion toolchain; review the report before deploying
and upgrade the renderer as a tested change, not an automatic one.

## Demo media

The demo video uses public Google listings and was not sent to the business. The names,
marks, video and screenshots are not licensed for reuse. See `LICENSE`.
