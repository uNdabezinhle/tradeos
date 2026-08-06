# 06 — Security & Threat Model

**Owner:** Security · **Review:** quarterly and on any architecture change
**Method:** STRIDE per element, plus abuse-case analysis

## 1. What we are protecting

| Asset | Impact if compromised | Priority |
|---|---|---|
| Venue API credentials | Attacker trades or withdraws from the user's venue account | **Critical** |
| Ledger integrity | Financial records unreliable; no recovery path | **Critical** |
| Authentication tokens | Account takeover, bot manipulation | **Critical** |
| Trade history | Privacy breach; POPIA notification obligation | High |
| Strategy configurations | Competitive loss to the user | Medium |

**We do not hold client funds.** That single design decision removes the
highest-value target from the system entirely and is the most effective
security control in this document.

## 2. Trust boundaries

```
[Client]  ──①──  [API]  ──②──  [Worker]  ──③──  [Venue]
                   │                │
                   └──④── [Database / Redis] ──┘
```

① Untrusted → validated. All input re-validated server-side; client checks are UX only.
② Authenticated internal, same VPC.
③ Outbound only; venue is semi-trusted (may return malformed or hostile data).
④ Internal; encrypted at rest and in transit.

## 3. STRIDE analysis

### 3.1 API boundary (①)

| Threat | Vector | Control | Status |
|---|---|---|---|
| **S**poofing | Credential stuffing | Rate limit 20/min anon; TOTP; generic failure message | ✅ Built |
| **S**poofing | Stolen access token | 30-min lifetime, rotating refresh | ✅ Built |
| **T**ampering | Client bypasses live-mode gate | Server independently requires `acknowledge_live_risk` | ✅ Built |
| **T**ampering | Allocating more than balance | Server-side check inside a DB transaction | ✅ Built |
| **R**epudiation | "I never started that bot" | Immutable trade log with signal reason; audit log of control actions | ⚠️ Trade log built, control audit log **pending** |
| **I**nfo disclosure | Enumerating accounts via login | Identical response for unknown email and wrong password | ✅ Built |
| **I**nfo disclosure | Credentials in an API response | `api_key`/`api_secret` write-only; only `key_hint` returned | ✅ Built |
| **D**oS | Bot-creation flood | Tier limits; per-user throttle 240/min | ⚠️ Throttle built, tier limits **Phase 2** |
| **E**levation | Accessing another user's bot | Every queryset filtered by `request.user` | ✅ Built |

### 3.2 Credential storage (④) — the critical path

| Threat | Vector | Control | Status |
|---|---|---|---|
| Info disclosure | Database dump | Fernet ciphertext; key in environment/KMS, never in DB | ✅ Built |
| Info disclosure | Credentials in logs | `httpx` logger set to WARNING; no response bodies logged | ✅ Built |
| Info disclosure | Credentials in an error message | Adapters wrap vendor exceptions; raw responses truncated to 200 chars | ⚠️ Truncation built; **needs a test asserting no key material leaks** |
| Tampering | Attacker swaps ciphertext for their own | HMAC in Fernet detects tampering; decryption fails closed | ✅ Built |
| Elevation | Read-only key used for trading | Explicitly rejected with an actionable error | ✅ Built |

**Key management requirements:**
- `CREDENTIAL_KEY` MUST NOT appear in the repository, container image, or database.
- Production MUST source it from a secrets manager, not a `.env` file.
- Key rotation requires re-encrypting all credentials — a documented management command. **Pending.**
- Loss of the key is unrecoverable: all users must re-enter venue keys. Backup accordingly.

### 3.3 Venue boundary (③)

| Threat | Vector | Control | Status |
|---|---|---|---|
| Tampering | Venue returns malformed data that corrupts a position | Parse defensively; `BrokerError` on anything unexpected | ⚠️ Partial — **needs fuzz tests** |
| Spoofing | DNS hijack / MITM to a fake venue | TLS verification enforced; certificate pinning under consideration | ⚠️ TLS ✅, pinning **not implemented** |
| Repudiation | Venue denies an order was placed | `client_order_id` stored before submission; full raw response retained | ✅ Built |
| DoS | Venue rate-limits us | `RateLimited` with `retry_after`; Celery backoff | ✅ Built |

### 3.4 Execution engine (②)

| Threat | Vector | Control | Status |
|---|---|---|---|
| Tampering | Malicious strategy parameters cause oversized orders | Risk control outside the strategy; hard caps | ✅ Built |
| Tampering | Retry causes a double-fill | Deterministic `client_order_id`; venue de-duplicates | ✅ Built |
| DoS | Overlapping ticks pile up | Redis lock with TTL; overlap skipped, not queued | ✅ Built |
| Elevation | Strategy code escapes its sandbox | **Not applicable in v1** — strategies are built-in only. Becomes critical if user-supplied strategies ship (E-future). | 🔒 Deferred |

## 4. Abuse cases

| Case | Scenario | Response |
|---|---|---|
| AC-01 | User claims a bug caused losses | Immutable trade log + signal reason + risk-rejection log reconstructs every decision |
| AC-02 | Attacker gains account access and starts a live bot to move a thin market | TOTP required for live activation; kill switch (E8-05); anomaly alerting on sudden live-mode enablement |
| AC-03 | User uploads a stolen venue API key | Out of our control, but: credentials are per-user and we log `last_used_at` for investigation |
| AC-04 | Insider queries the credential table | Ciphertext only; key not in the DB; DB access audited |
| AC-05 | Platform is used to layer or wash-trade | Terms prohibit; monitoring for self-crossing patterns is a **Phase 2 requirement** |

## 5. Security requirements

| ID | Requirement | Priority |
|---|---|---|
| SEC-001 | TLS 1.2+ everywhere; HSTS with 1-year max-age, includeSubDomains | Must |
| SEC-002 | `CREDENTIAL_KEY` sourced from a secrets manager in production | Must |
| SEC-003 | No secrets, tokens, or key material in any log at any level | Must |
| SEC-004 | Production refuses to boot with `DEBUG=True` | Must |
| SEC-005 | Dependency scanning in CI; build fails on known criticals | Must |
| SEC-006 | Audit log of all bot control actions (start/stop/liquidate/mode change) | Must |
| SEC-007 | TOTP mandatory before live trading can be enabled | Should |
| SEC-008 | Access-log query strings scrubbed (WebSocket tokens ride there) | Must |
| SEC-009 | Key rotation procedure documented and rehearsed | Should |
| SEC-010 | Annual third-party penetration test before any custody feature | Should |

## 6. Open items

1. **Control-action audit log** (SEC-006) — not built. Required before live trading.
2. **Credential-leak test** — assert no key material appears in exception text or logs.
3. **Venue response fuzzing** — malformed payloads must not corrupt positions.
4. **Key rotation runbook** (SEC-009) — undocumented; loss is currently unrecoverable.
5. **Certificate pinning** — decide before Phase 2.
6. **Strategy sandboxing** — a hard prerequisite if user-supplied strategies are ever shipped.
