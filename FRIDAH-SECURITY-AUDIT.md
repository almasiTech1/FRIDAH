# FRIDAH security audit (against the OWASP Top 10 and the "AI-written code" risk list)

Method: Bandit static analysis, pip-audit / npm audit, a secrets scan, a route-by-route permission review, and three
automatic attack sweeps that now live in the test suite (they fail if a hole is re-introduced):
`test_access_control_sweep.py` (other people's records by id: read, change, delete, lists), `test_body_id_ownership.py`
(ids sent in a request body), `test_sql_injection.py` (>1,000 injection requests against every list endpoint).

## Found and fixed
| # | Problem | Why it mattered | Fix |
|---|---|---|---|
| 1 | Backend port 8000 published to the internet (Docker bypasses the firewall) | No HTTPS, no nginx rules, and a forged `X-Forwarded-For` defeats the rate limits and the M-Pesa sender check | Bound to 127.0.0.1 |
| 2 | Any landlord could create a lease on any unit, flag any tenant on the blacklist | Fake leases, defamation | Ownership checks |
| 3 | Any landlord could activate/terminate any lease | Business damage | Ownership check |
| 4 | Any signed-in user could mark any maintenance request resolved | Fake completions | Only managers / assigned provider / admin |
| 5 | Tenants could file requests on units they do not rent and set status / provider when filing or editing | Spam, fake outcomes | Active-lease check, privileged fields locked |
| 6 | Anyone could review any job or stay; quotes accepted on finished jobs (and reset their status) | Rating manipulation | Reviewer/poster/guest + completed checks; quotes only on open jobs, once |
| 7 | A cheap room could be used to book a different listing; inactive listings and past dates bookable | Price fraud | Room must belong to listing, listing active, dates valid |
| 8 | Any landlord could read any tenant's risk score by id (and force a recalculation) | Personal data leak | Only tenants with a lease/application on their properties |
| 9 | USSD webhook open to everyone when its secret was not set | Anyone could read a tenant's balance by phone number | Fails closed outside DEBUG; constant-time compare |
| 10 | `seed_demo_users` created an admin with a published password and reset real accounts | Full takeover if run once | Refuses when DEBUG is off |
| 11 | One-time codes from Python's `random` | Predictable codes | `secrets`, constant-time compare |
| 12 | Audit log and lease-signature "IP evidence" used the caller's own header (and could crash signing behind a CDN) | Forgeable evidence | Trusted client address |
| 13 | Malformed ids in URL filters crashed requests (500); `DELETE saved-properties` and signing also crashed | Mishandled exceptions (A10) | Clean 400/404, central handler |
| 14 | Request logs included the full query string (USSD secret, signed file links) | Secrets in log files | Redacted |
| 15 | AI search shared the general anonymous limit | Paid AI calls could be abused | Own 30/hour limit |
| 16 | Container ran as root; production CORS default allowed localhost | Larger blast radius | Non-root user; localhost only in DEBUG |
| 17 | CI used a weak SECRET_KEY that the new start-up guard would reject | CI would fail | Long throw-away key |
(Earlier rounds: private uploads behind signed links, unsafe SECRET_KEY refused, library upgrades, proxy-count
setting, Redis-outage fallback limiter, admin URL/IP restriction, CSP headers.)

## Checked and sound
SQL injection (no raw SQL with user input; 1,000+ attack requests: no crash, no error text, no extra rows); CSRF (token
auth, not cookies); mass assignment of role / staff / KYC on the profile; registration cannot create admins; wallet
withdrawals and payment completion run in transactions with row locks, are idempotent, and the M-Pesa amount is
verified; refresh tokens ROTATE and are blacklisted on logout (an earlier note of mine saying otherwise was wrong);
disabled accounts are refused by the token check; no secrets in the repository (only test passwords and field names).

## Not fixed (be aware)
- Web login tokens are in browser storage (mitigated by the content-security policy; cookies would be a redesign).
- Mobile tokens are in AsyncStorage, which is not encrypted. Use the Android Keystore / iOS Keychain (for example
  `react-native-keychain`); needs a native build, so not done here.
- Uploads are checked by extension and size, not by file signature. Mitigated: private files are served with
  `nosniff` and a sandboxing policy, and images go through Pillow.
- Not tested here: Docker build and run, real M-Pesa, real Google, a real phone, load.
- No automated scanner replaces a human penetration test before you hold real customers' money.
