# 12 — Incident Response

**Owner:** Eng lead · **Review:** quarterly

## Severity

| Level | Definition | Response | Comms |
|---|---|---|---|
| **Sev-1** | Financial loss, ledger imbalance, duplicate fills, live order from a non-live bot, credential exposure | Immediate, all hands, sprint stops | Users within 4 h |
| **Sev-2** | Trading halted, > 5% bot error rate, auth broken, data loss risk | Within 1 h, business hours+ | Status page |
| **Sev-3** | Degraded performance, non-critical feature broken | Next business day | Status page if visible |
| **Sev-4** | Cosmetic, minor | Backlog | None |

## Sev-1 procedure

**1. Stop the bleeding — before diagnosing.**
```
Pause Celery beat          # halts new ticks
Pause all live bots        # kill switch
Snapshot the database      # preserve evidence
```
In any incident involving live orders, the kill switch is the first move.
Diagnosis comes after the bleeding stops.

**2. Assess** — scope, users affected, financial exposure, is it ongoing?

**3. Contain** — roll back, disable the feature, or rotate the key. If
credentials may be exposed: rotate `CREDENTIAL_KEY`, force re-entry of venue
keys, and instruct users to revoke keys at the venue.

**4. Communicate.** Within 4 hours, users receive: what happened, whether they
are affected, what we are doing, what they should do. **Plain language, no
minimising.** If money was lost, say so in the first sentence.

**5. Recover** — restore, verify invariants (doc 05), resume bots individually
with monitoring, not all at once.

**6. Post-mortem within 5 business days.** Blameless. Published internally.

## Specific playbooks

### Ledger imbalance
Do **not** "correct" a balance. Freeze all writes to affected accounts, export
the full entry history, identify the unbalanced transaction, fix the code path
that allowed it, then post a documented correcting transaction with a memo
explaining it. A silently patched balance destroys the audit trail — which is
the only thing that makes the ledger trustworthy.

### Duplicate fill
Identify the duplicated `client_order_id`. Determine whether the venue actually
double-filled or only our record duplicated. If a real double-fill: notify the
user immediately, help them unwind, and **bear the cost.** Then fix idempotency
and add the regression test.

### Live order from a shadow bot
Immediate Sev-1. Halt everything. This means mode resolution failed, which
means no user can trust the shadow guarantee. Full audit of every bot's mode
before resuming. Notify all users, not only those affected.

### Credential exposure
Assume the worst. Rotate the key, force re-entry, instruct users to revoke at
the venue immediately. **POPIA breach notification to the Information Regulator
and affected data subjects** — assess within 24 hours, notify without undue
delay.

## Contacts

| Role | Responsibility |
|---|---|
| Incident Commander | Decisions, kill switch authority |
| Comms Lead | User and status-page communication |
| Compliance | Regulatory notification assessment |
| Legal | Retained financial services counsel |

*(Populate names before launch. An escalation path with no names is not a path.)*

## Post-mortem template

```
Incident: [ID] — [one line]
Severity: [1–4]
Duration: [detection → resolution]
Users affected: [count]
Financial impact: [amount, or "none"]

Timeline: [UTC, factual]
Root cause: [technical, no blame]
Detection: how did we find out? Should monitoring have caught it sooner?
Response: what worked, what did not
Actions: [owner, deadline] — each with a test that would have caught it
```

**Every post-mortem produces at least one test.** An incident without a
regression test will recur.
