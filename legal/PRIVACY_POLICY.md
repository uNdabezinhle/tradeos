# Privacy Policy — TRADΞOS

**Status:** Draft template for legal review. Not final counsel-approved text.  
**Jurisdiction:** South Africa (POPIA).

## Who we are

TRADΞOS provides subscription software for configuring and validating automated trading strategies. We do not hold client funds.

## What we collect

- Account: email, name, country
- Security: password hashes, TOTP secrets (encrypted/hashed), venue API key ciphertext
- Product data: bot configuration, trade logs, equity snapshots, ledger entries
- Technical: IP-derived logs, device/app diagnostics (if enabled)

We do **not** collect full card numbers; payments are processed by Paystack/Stripe when billing is enabled.

## Lawful basis

- Contract: provide the service you subscribe to
- Legitimate interests: security, fraud prevention, product improvement
- Consent: marketing (if any — separate opt-in)

## Security

- TLS in transit
- Venue credentials encrypted at rest (key outside the database)
- Access controls and audit logs for control actions

## Your rights (POPIA)

- Access your data (`GET /api/v1/auth/me/export/`)
- Request correction of inaccurate personal data
- Request deletion (`POST /api/v1/auth/me/delete/` with confirm)
- Lodge a complaint with the Information Regulator

## Retention

- Ledger and trade history: retained for legal/audit obligations
- Credentials: deleted on account deletion
- Access logs: limited retention with query-string scrubbing

## Cross-border transfers

If hosting is outside South Africa, we will implement appropriate transfer safeguards and update this policy.

## Contact

Information Officer: *[to be appointed]*  
Email: privacy@tradeos.co.za *[placeholder]*

---

*This draft does not replace advice from a South African privacy practitioner.*
