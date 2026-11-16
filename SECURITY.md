# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | ✅ (pre-release, security fixes only) |

## Reporting a vulnerability

**Do not open a public issue.** Report privately via GitHub Security Advisories
(*Security → Advisories → Report a vulnerability*) on this repository.

Include: affected component, reproduction steps, impact, and any suggested fix.
You can expect an acknowledgement within 3 business days and a remediation plan
within 10 business days.

## Scope

In scope: authentication and authorization bypass, audit-log tampering, injection,
secret exposure, dependency vulnerabilities in shipped code, and any path that lets a
simulated order fill at a price that was never observed on the exchange.

Out of scope: the simulation being "wrong" about future prices, Binance geo-restriction,
and issues that require a compromised host.

## Security controls in this repository

- **Secret scanning** with push protection — enabled.
- **Dependabot security updates** — enabled.
- **Code security (CodeQL)** — enabled.
- **No secrets in source.** All configuration is environment-driven; `.env` is ignored.
- **Hash-chained audit log** for every state-changing action.
- **RBAC** — `viewer` / `trader` / `admin`.
- **JWT** access + refresh tokens; secret must be supplied at runtime, never defaulted
  in production (`OPEN_TRADE_ENVIRONMENT=production` refuses to boot without it).

## Known open security findings

`next@14.2.15` carries **GHSA-f82v-jwr5-mffw** (authorization bypass in middleware) plus
high-severity DoS/SSRF advisories. The only remediation is a semver-major upgrade to
`next@16.4.6`. This is tracked as **DEF-5 (Critical)** in
[`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md) and is a release blocker.

## Handling of credentials

This project requires **no exchange API keys** — market data is read from Binance's
public endpoints. If you add a key for any reason, it must be read from the environment
and never logged. The audit log redacts `authorization`, `cookie`, `password`, `token`
and `secret` fields.
