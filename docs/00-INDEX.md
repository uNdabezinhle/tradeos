# TRADΞOS™ — SDLC Documentation Set

**Version 1.0 · August 2026 · Agile / Scrum**

Living documents. Each carries an owner and a review cadence; anything stale
past its cadence is a defect, not a document.

| # | Document | Purpose | Owner | Review |
|---|---|---|---|---|
| — | [`../DOCUMENT.md`](../DOCUMENT.md) | Product vision, commercial model, positioning | Product | Quarterly |
| — | [`../README.md`](../README.md) | Developer onboarding, what runs and what doesn't | Eng lead | Per release |
| 01 | [SRS](01-SRS.md) | Functional and non-functional requirements | Product | Per epic |
| 02 | [Product Backlog](02-PRODUCT-BACKLOG.md) | Epics, stories, acceptance criteria | Product Owner | Per sprint |
| 03 | [Architecture](03-ARCHITECTURE.md) | System design and architecture decision records | Eng lead | Per epic |
| 04 | [API Specification](04-API-SPEC.md) | REST and WebSocket contract | Backend | Per change |
| 05 | [Data Model](05-DATA-MODEL.md) | Schema, invariants, migration policy | Backend | Per migration |
| 06 | [Security & Threat Model](06-SECURITY-THREAT-MODEL.md) | STRIDE analysis, controls, key management | Security | Quarterly |
| 07 | [Test Strategy](07-TEST-STRATEGY.md) | Coverage targets, test pyramid, CI gates | QA / Eng lead | Quarterly |
| 08 | [Deployment Runbook](08-DEPLOYMENT-RUNBOOK.md) | Environments, release, rollback | DevOps | Per release |
| 09 | [Risk Register](09-RISK-REGISTER.md) | Technical, commercial, regulatory risk | Eng lead | Monthly |
| 10 | [Compliance Register](10-COMPLIANCE-REGISTER.md) | FAIS, POPIA, FICA obligations and status | Compliance | Monthly |
| 11 | [Ways of Working](11-WAYS-OF-WORKING.md) | Scrum cadence, DoR, DoD, branching | Scrum Master | Quarterly |
| 12 | [Incident Response](12-INCIDENT-RESPONSE.md) | Severity levels, on-call, post-mortem | Eng lead | Quarterly |
| 13 | [Design Partner Guide](13-DESIGN-PARTNER-GUIDE.md) | Shadow-only onboarding for partners | Product | Per release |
| 14 | [Phase 2](14-PHASE-2.md) | Live trading, billing, flags, go-live checklist | Eng lead | Per release |
| — | [`../legal/`](../legal/) | Privacy, Terms, live risk disclosure drafts | Compliance | Per counsel |
| 15 | [Partner demo & staging](15-PARTNER-DEMO-AND-STAGING.md) | Demo stack, smoke scripts, Paystack sandbox | Eng lead | Per release |
| 16 | [Keycloak](16-KEYCLOAK.md) | TRADΞOS ID sign-in, account management, migration | Eng lead | Per release |

## Reading order

**New engineer:** README → 03 Architecture → 05 Data Model → 11 Ways of Working
**New product person:** DOCUMENT.md → 01 SRS → 02 Backlog
**Auditor or lawyer:** DOCUMENT.md §2 and §6 → 10 Compliance → 06 Security
**Investor:** DOCUMENT.md → 09 Risk Register

## Document conventions

- **MUST / SHOULD / MAY** carry RFC 2119 meanings.
- Requirement IDs are stable and never reused. `FR-` functional,
  `NFR-` non-functional, `SEC-` security, `REG-` regulatory.
- Any statement about returns, profit, or performance is subject to the hard
  lines in DOCUMENT.md §2. No document in this set may contradict them.
