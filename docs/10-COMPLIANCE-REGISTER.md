# 10 — Compliance Register

**Owner:** Compliance · **Review:** monthly
**Jurisdiction:** South Africa (primary)

> **This is not legal advice.** It is a structured list of questions and
> obligations to take *to* a financial services lawyer. Nothing here should be
> relied on as a legal conclusion.

## 1. Current posture: software vendor

Three design decisions keep TRADΞOS on the software side of the line:

| Decision | Effect | Where enforced |
|---|---|---|
| No custody of client funds | We never receive, hold, or transmit client money | ADR-006, FR-016 |
| No discretion | The user configures every parameter; we execute their rules | FR-020, FR-022 |
| No performance-linked revenue | Subscription only | ADR-009, FR-082 |

## 2. Obligations

### FAIS (Financial Advisory and Intermediary Services Act)

| ID | Question | Status | Action |
|---|---|---|---|
| REG-001 | Does offering configurable strategies constitute **advice**? Where is the line between a tool and a recommendation? | **Unresolved** | Counsel — blocking for Phase 2 |
| REG-002 | Does automated execution on a user's behalf constitute an **intermediary service** requiring FSP registration? | **Unresolved** | Counsel — blocking for Phase 2 |
| REG-003 | If a licence is required, which category, and what are the key-individual requirements? | Unresolved | Follows REG-002 |
| REG-004 | What disclosure is required at the point of live-mode activation? | Unresolved | Counsel |

### FSCA — crypto assets

| ID | Obligation | Status |
|---|---|---|
| REG-010 | Crypto assets were declared financial products in 2023; CASP authorisation applies to service providers | We do not provide crypto services — user trades on their own venue account. **Confirm with counsel.** |
| REG-011 | No guaranteed-return representations | ✅ Enforced by DOCUMENT.md §2 |

### POPIA (Protection of Personal Information Act)

| ID | Obligation | Status | Evidence |
|---|---|---|---|
| REG-020 | Lawful basis for processing | ⚠️ | Privacy policy **pending** |
| REG-021 | Data minimisation | ✅ | We collect email, name, country only |
| REG-022 | Security safeguards | ✅ | Doc 06; encryption at rest and in transit |
| REG-023 | Breach notification to the Regulator and data subjects | ⚠️ | Procedure in doc 12; **not rehearsed** |
| REG-024 | Right of access and deletion | ❌ | **Not implemented** — required before launch |
| REG-025 | Information Officer registered | ❌ | **Not done** |
| REG-026 | Cross-border transfer (if hosting outside SA) | ⚠️ | Depends on hosting decision |

### FICA (Financial Intelligence Centre Act)

| ID | Question | Status |
|---|---|---|
| REG-030 | Does a non-custodial software vendor have KYC obligations? | Likely not, since we never touch funds — **confirm** |
| REG-031 | If custody is ever added, full KYC/AML applies | Deferred with ADR-006 |

### Consumer Protection Act / ECTA

| ID | Obligation | Status |
|---|---|---|
| REG-040 | Clear terms of service | ❌ Pending |
| REG-041 | Cooling-off period on subscriptions | ⚠️ Confirm applicability to digital services |
| REG-042 | Transparent pricing, no hidden charges | ✅ By design — subscription only |

## 3. Hard lines

Independent of how the open questions resolve, these apply permanently:

| ID | Rule |
|---|---|
| REG-100 | No guaranteed, projected, or implied return figures — product, marketing, sales, or documentation |
| REG-101 | No testimonials featuring profit amounts |
| REG-102 | No leaderboards ranking users by returns (a performance claim by proxy) |
| REG-103 | No referral scheme paying on deposits or trading volume |
| REG-104 | Risk disclosure at live-mode activation, not buried in terms |
| REG-105 | Every performance figure labelled with its mode: SIMULATED / SHADOW / LIVE |
| REG-106 | No claim of proprietary edge, AI or otherwise |

Any marketing asset, in any channel, is reviewed against this table before
publication. A single non-compliant screenshot on social media is enough.

## 4. Compliance gates

| Gate | Blocks | Status |
|---|---|---|
| **G-1** Legal review of REG-001 to REG-004 complete | Any live trading (epic E8) | ❌ Not started |
| **G-2** Privacy policy and terms published | Public launch | ❌ Not started |
| **G-3** Information Officer registered | Public launch | ❌ Not started |
| **G-4** Access and deletion endpoints implemented | Public launch | ❌ Not started |
| **G-5** Marketing reviewed against §3 | Any paid acquisition | ❌ Not started |

**No gate may be waived to hit a launch date.** G-1 in particular is the
difference between a software company and an enforcement action.

## 5. Immediate action

1. **Engage a financial services lawyer now**, before Phase 2 work begins. An
   hour of advice costs less than a restructure and enormously less than an
   enforcement action.
2. Draft privacy policy and terms.
3. Register an Information Officer.
4. Implement POPIA access and deletion (REG-024).
5. Write the marketing review checklist from §3.
