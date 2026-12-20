# Security Policy

## Reporting a vulnerability

Please report security issues **privately** via GitHub's
[private vulnerability reporting](https://github.com/msc-network/mscbox/security/advisories/new)
for this repository — that's the reliable channel (there is no dedicated security mailbox).
Please avoid opening a public issue for unpatched vulnerabilities.

We'll aim to acknowledge reports within a week and agree disclosure timings with you. This is a
best-effort, community-maintained project — no guaranteed SLA, but reports are read.

## Scope notes

- mscbox runs **locally**: your audio, captions, adapters and generated files never leave your
  machine unless you expose the service beyond localhost (`--host` / Docker port publishing).
- The HTTP API has **no authentication layer**. On a trusted home network or via an SSH tunnel
  that's fine; on shared/untrusted networks, bind to `127.0.0.1` (the default) or put it behind
  a reverse proxy with auth. See [docs/docker.md](docs/docker.md).
- Model weights and Python dependencies are downloaded at install/run time from Hugging Face and
  PyPI over HTTPS; their licences are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | best effort |