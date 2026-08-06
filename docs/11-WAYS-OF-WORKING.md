# 11 — Ways of Working

**Owner:** Scrum Master · **Review:** quarterly

## Cadence

Two-week sprints. Assumed velocity 20 points for a two-person team — recalibrate
after three sprints using actuals, not optimism.

| Ceremony | When | Duration | Purpose |
|---|---|---|---|
| Sprint Planning | Mon, week 1 | 90 min | Commit to sprint backlog |
| Daily Standup | Daily | 10 min | Blockers only, not status theatre |
| Backlog Refinement | Wed, week 1 | 60 min | Estimate and clarify upcoming stories |
| Sprint Review | Fri, week 2 | 45 min | Demo working software |
| Retrospective | Fri, week 2 | 45 min | Improve the process |

## Definition of Ready

A story may not enter a sprint until:

- [ ] Written as a user story with a clear beneficiary
- [ ] Acceptance criteria are testable, not aspirational
- [ ] Dependencies identified and unblocked
- [ ] Estimated by the people who will build it
- [ ] Security implications considered; doc 06 updated if the threat surface changes
- [ ] Regulatory implications considered; doc 10 updated if obligations change
- [ ] UI stories have a design or an explicit "engineer's discretion"

## Definition of Done

A story is not Done until:

- [ ] Acceptance criteria met and demonstrated
- [ ] Unit tests cover happy path and every error branch
- [ ] Coverage targets (doc 07) still hold for touched components
- [ ] Any bug found during development has a regression test
- [ ] Code reviewed by someone who did not write it
- [ ] Migrations committed; `makemigrations --check` clean
- [ ] Documentation updated — SRS, API spec, or ADR as applicable
- [ ] No new critical dependency vulnerabilities
- [ ] Deployed to staging and verified
- [ ] Accessibility checked if UI was touched (contrast, colour-independence, reduced motion)

**"Done" never means "works on my machine."**

## Branching

```
main            always deployable, protected
  └─ feat/E5-04-risk-manager
  └─ fix/dust-on-full-exit
  └─ chore/dependency-bump
```

Branch names carry the story ID. Squash merge; the commit message references
the story. No direct pushes to `main`.

## Code review

Reviewers check, in this order:

1. **Correctness on money paths** — is anything a float that should be Decimal?
2. **Can risk control be bypassed?**
3. **Is anything secret being logged?**
4. **Is idempotency preserved?**
5. Tests present and meaningful
6. Readability

A review that only comments on style has not been done.

## Escalation

| Situation | Action |
|---|---|
| Sev-1 (doc 12) | Sprint stops. Everyone on the incident. |
| Regulatory question arises mid-sprint | Story pauses; doc 10 updated; counsel consulted before resuming |
| A story would require a return claim to be useful | Reject the story. Not negotiable. |

## Sprint zero commitments

Before feature work resumes, three things ship regardless of pressure:

1. Risk engine test suite (doc 07 §7)
2. Committed migrations with CI drift check
3. Control-action audit log (SEC-006)

These are debts against code that already handles money. They compound.
