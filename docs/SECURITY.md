# Security Documentation

This page describes the security features of Ultimate Certificate Manager. To report a vulnerability, see the [security policy](../SECURITY.md).

## Security Features

### 1. Private Key Encryption

With private-key encryption enabled, private keys (CA and certificate) are encrypted at rest using **Fernet** encryption (AES-128-CBC with HMAC-SHA256).

In a container, a new installation creates its master key only when `/etc/ucm` is a persistent volume of its own (a named volume or a host directory). On an anonymous volume, memory or an emptyDir, UCM creates no key, logs the reason and leaves private keys unencrypted until you mount the directory or supply the key through `KEY_ENCRYPTION_KEY`. Encryption disabled from the UI also stays disabled at the next start.

#### Configuration

Private key encryption is managed from **Settings** > **Security** in the web UI. The master key is stored at `/etc/ucm/master.key`.

Alternatively, via API (using session cookies):

```bash
# Encrypt existing keys (dry run first)
curl -k -b cookies.txt -X POST https://localhost:8443/api/v2/system/security/encrypt-all-keys \
  -H "Content-Type: application/json" \
  -d '{"dry_run": true}'

# Then actually encrypt
curl -k -b cookies.txt -X POST https://localhost:8443/api/v2/system/security/encrypt-all-keys \
  -H "Content-Type: application/json" \
  -d '{"dry_run": false}'
```

#### Key Storage
- Keys stored encrypted in database with `ENC:` prefix
- Decrypted only when needed (export, signing)
- Original keys never logged

When private-key encryption is enabled, UCM does not keep plaintext key files in the `data/private/` directory. Existing mirrors are removed when encryption is enabled and on every start; public certificate files remain untouched. If a local service needs certificate and key files, use a deploy hook, including a same-host SFTP target for services running on the UCM host. Private-key export through the API remains permission-gated by `read:private_keys`.

When `KEY_ENCRYPTION_KEY` enables encryption through the environment, the same startup purge applies. Move any consumer that reads `data/private/` directly to a deploy hook or the API before restarting with this setting.

---

### 2. CSRF Protection

Cross-Site Request Forgery protection for all state-changing requests.

#### Token Flow
1. Login/verify response includes `csrf_token`
2. Client stores token in `sessionStorage`
3. Client sends `X-CSRF-Token` header on POST/PUT/DELETE/PATCH
4. Server checks the token against the session that received it, and its expiry

#### Token Format
```
timestamp:nonce:hmac_signature
```
- Valid for 24 hours
- Signed with SECRET_KEY, and recorded in the server-side record of the session it was issued to: that session accepts only the tokens it holds, still after a restart that changed SECRET_KEY, and a token of another session is refused
- A refused token is answered `403` with the problem type `urn:ucm:problem:csrf-invalid`; the web interface then fetches a new token and sends the request once more

#### Exempt Paths
- Pre-session authentication: `/api/v2/auth/login`, `/api/v2/auth/forgot`, `/api/v2/auth/reset`, `/api/v2/auth/methods`
- SSO flows: `/api/v2/sso/callback`, `/api/v2/sso/login`, `/api/v2/sso/ldap/login`, `/api/v2/sso/saml/metadata`, `/api/v2/sso/available`
- Protocol endpoints: `/acme/`, `/scep/`, `/.well-known/` (EST), `/ocsp`, `/cdp/`, `/ca/`, `/tsa`, `/ssh/setup/`, and the XCEP/WSTEP paths
- Health checks: `/api/health`, `/api/v2/health`
- Requests that present an API key: `X-API-Key`, or `Authorization: Bearer` with a UCM API key (prefix `ucm_ak_`; any other bearer token is ignored)

---

### 3. Password Policy

Strong password enforcement for all user accounts.

#### Requirements
| Rule | Value |
|------|-------|
| Minimum length | 8 characters (configurable) |
| Maximum length | 128 characters |
| Uppercase required | Yes |
| Lowercase required | Yes |
| Digit required | Yes |
| Special character required | Yes |
| Special chars allowed | `!@#$%^&*()_+-=[]{}|;:,.<>?` |

#### Blocked Patterns
- Common passwords (password123, admin, etc.)
- 4+ sequential characters (abcd, 1234)
- 4+ repeated characters (aaaa, 1111)

#### API Endpoints
```bash
# Get policy
GET /api/v2/users/password-policy

# Check strength (returns score 0-100)
POST /api/v2/users/password-strength
{"password": "MyP@ssw0rd!"}
```

---

#### Initial Administrator Password

There is no default password. The first administrator's password is provided (`INITIAL_ADMIN_PASSWORD_FILE`, or `INITIAL_ADMIN_PASSWORD`) or generated into `DATA_DIR/initial-admin-password` (0600, never logged, changed at first login, file removed by that change); see the [Administration Guide](ADMIN_GUIDE.md#initial-administrator-password).

- Prefer `INITIAL_ADMIN_PASSWORD_FILE` with a Docker, Compose or Kubernetes secret. The plain variable is visible to anyone who can run `docker inspect` on the container or read the process environment.
- Remove the value from the environment or secret after the first start: it is never read again once the administrator exists.
- A provided password is not forced to change, unless `INITIAL_ADMIN_PASSWORD_FORCE_CHANGE` is set (the Helm chart sets it for the one it generates); change it after the first login if others handled it.

### 4. Rate Limiting

Protection against brute force and DoS attacks.

#### Default Limits

| Endpoint Pattern | Requests/min | Burst |
|-----------------|--------------|-------|
| `/api/v2/auth/login`, SSO callback and LDAP login | 30 | 10 |
| `/api/v2/auth/forgot-password`, `/api/v2/auth/reset-password` | 15 | 9 |
| `/api/v2/certificates/issue`, `/api/v2/cas` | 60 | 15 |
| `/api/v2/csrs/sign` | 30 | 15 |
| `/api/v2/import`, `/api/v2/export` | 20 | 2 |
| `/api/v2/backup` | 10 | 2 |
| `/api/v2/users`, `/api/v2/audit` | 300 | 50 |
| `/api/v2/certificates` | 600 | 100 |
| `/acme/`, `/scep/`, `/.well-known/est/` | 250 | 50 |
| `/ocsp`, `/cdp/` | 500 | 100 |
| Default | 600 | 100 |

The four base rates can be changed with `RATE_LIMIT_{AUTH,HEAVY,STANDARD,PROTOCOL}_{RPM,BURST}`. Two limiters apply, as described under [Rate limits](HA.md#rate-limits) in the HA guide: a flask-limiter default of 200 requests per minute and 2000 per hour per client address on routes without their own limit, and the UCM limiter whose tiers the table lists. Counts are kept per node. Unless `RATE_LIMIT_TRUST_LAN` is set to false, neither limiter counts requests from RFC 1918, loopback and link-local addresses. Neither limiter counts the interface's own files (build assets, favicon, fonts, Swagger UI files); index.html, the guide pages, the API and the protocols are counted.

#### Response Headers
```
X-RateLimit-Limit: 600
X-RateLimit-Remaining: 595
X-RateLimit-Reset: 1706789123
```

#### When Limited (429)
```json
{
  "success": false,
  "error": "Rate limit exceeded",
  "retry_after": 45
}
```

#### Configuration
```bash
# Get config and stats
GET /api/v2/system/security/rate-limit

# Add IP whitelist
PUT /api/v2/system/security/rate-limit
{"whitelist_add": ["192.168.1.100"]}

# Reset counters for IP
POST /api/v2/system/security/rate-limit/reset
{"ip": "192.168.1.50"}
```

---

### 5. Audit Logging

Comprehensive logging of all security-relevant actions.

#### Logged Actions
- Authentication (login, logout, failures)
- User management (create, update, delete)
- Certificate operations (issue, revoke, export)
- CA operations (create, delete, sign)
- Settings changes
- Security events (rate limited, permission denied)

#### Retention Policy
```bash
# Get retention settings
GET /api/v2/system/audit/retention

# Update retention (days)
PUT /api/v2/system/audit/retention
{"retention_days": 365, "auto_cleanup": true}

# Manual cleanup
POST /api/v2/system/audit/cleanup
{"retention_days": 90}
```

Default: logs are kept forever. Setting a retention enables the cleanup, which runs every 24 hours.

#### Integrity
Each entry is chained to the previous one. With a master key (`/etc/ucm/master.key` or
`KEY_ENCRYPTION_KEY`), entries are sealed with HMAC-SHA256 under a key derived from it
(HKDF-SHA256). Without that key, an entry sealed under it cannot be edited, inserted,
relabelled or removed from the middle or the start of the log without the check reporting
it. Without a master key, entries are sealed with SHA-256, which anyone able to write the
database can recompute, and the check reports the log as not protected. A retention purge
removes the oldest entries only and records, sealed, where the log now starts.

`GET /api/v2/audit/verify` (Activity > Verify integrity) reports `intact`, `broken` at
entry N, or `unprotected`. It runs as a background job in the scheduler process, page by page,
so the web worker stays available and other writes go on meanwhile; past 25 seconds the route
answers `202` and the job is followed at `/api/v2/system/jobs/<id>` (see API_REFERENCE.md,
Background Jobs). A purge during the check makes it start again, so it never reads as a break. Once the key has sealed an entry, an entry written after it
without the key is a break.

Changing the master key re-anchors the chain. UCM keeps the ids of the keys it has sealed
with in `audit-chain.keys`, beside `master.key` (in the same directory when the key comes
from `KEY_ENCRYPTION_KEY`), outside the database. The first entry under a new key records
the entries of the previous keys listed there: they are reported as no longer attested,
not as verified, until retention removes them. Entries under a key that file does not list
are a break. Every entry sealed under the key brings the file up to date, so a missing or
older file is rewritten on the next entry. Without the file when the first entry under the
key is written (a new host, for instance), that entry is the starting point, and entries
under other keys leave the log reported as not protected. A database restored on a host
that has already sealed under another key, or a backup taken before a rotation, is reported
as a break: the file there does not list the keys of those entries. To start again, change
the master key, after removing `audit-chain.keys` in the first case. Back the file up with
`master.key`. Going back to an earlier master key is reported as a break: use a new key.

Removing the most recent entries cannot be detected from the database alone: keep a copy
outside it, for example with syslog forwarding.

---

### 6. Certificate Expiry Alerts

Proactive email notifications before certificates expire.

#### Alert Schedule
- 30 days before expiry
- 14 days before expiry
- 7 days before expiry
- 1 day before expiry

CAs have their own schedule: 365, 180, 90, 30, 14, 7 and 1 days before expiry (`ca_alert_days`), kept to the days shorter than the lifetime of the CA.

#### Configuration
```bash
# Get settings
GET /api/v2/system/alerts/expiry

# Update settings
PUT /api/v2/system/alerts/expiry
{
  "enabled": true,
  "alert_days": [30, 14, 7, 1],
  "recipients": ["admin@example.com"]
}

# List expiring certificates
GET /api/v2/dashboard/expiring-certs?limit=10

# Manual check
POST /api/v2/system/alerts/expiry/check
```

Alerts switched on need at least one recipient: a `PUT` that would leave them on without one answers `400` (`details.reason` `recipients_required`), and while a stored configuration has none the check reports `skipped: "no_recipients"` instead of sending.

Alerts leave only through a mail server ready to send, set in Settings > E-mail and alerts; `GET` says so in `delivery`.

---

### 7. SSRF Protection (v2.52+)

Two guards, because the two jobs have different answers.

**Network scan endpoints** (Discovery and the SSL Checker) connect to hosts you name, and UCM is installed on premises, where scanning the internal network is the point. They therefore do not block private networks:

- Discovery accepts RFC 1918 targets and IPv4 loopback. It rejects link-local, multicast and reserved addresses, for a literal IP address and for the address a hostname resolves to (the first one returned). It runs at most three scans at a time.
- The SSL Checker needs `admin:system` and accepts private targets. It rejects cloud metadata, loopback, unspecified, link-local and multicast addresses, refuses a hostname when any address it resolves to is one of them or it does not resolve, and connects to the addresses it checked. The `SSRF_ALLOWED_DOMAINS` environment variable (comma-separated hostnames, exact match) lets a named host be loopback or link-local; cloud metadata stays refused.

**User-supplied outbound URLs** (webhooks, SSO, ACME, imports) use `validate_url_not_cloud_metadata`, which blocks cloud metadata and loopback while deliberately allowing the LAN. UCM is deployed on premises: an RFC1918 webhook or an internal SSO endpoint is the primary use case, not an attack.

An upstream ACME directory URL goes through one check (`validate_upstream_directory_url`) wherever it enters: the CA account's creation and registration, the proxy connection test and the two URL fields of the ACME client settings. It requires `https://` and lets loopback through only when **Allow loopback ACME CA** (`acme.client.allow_loopback_upstream`, off by default) is on, the rule the ACME client and proxy transport already follow, redirects included; cloud metadata stays refused. A redirect from https to http is refused on every request to the upstream CA. The setting and these routes need the same `write:acme` permission.

- The host judged is the host the request joins: it is read by the HTTP client's own parsers, a URL they read differently is refused, a URL holding a control character, or a backslash or white space in its authority, is refused, and while a request is held to the addresses checked, no connection goes to another host (except the proxy named by the service's `HTTPS_PROXY`, `HTTP_PROXY` or `ALL_PROXY`; the hosts of `NO_PROXY` are not exempted)
- Cloud metadata endpoints always blocked: the link-local address every major provider answers on, plus the ones that sit elsewhere (Oracle Cloud, Scaleway, and Google's and Alibaba's named forms)
- An IPv4 address written as IPv6 is read back and judged the same way, in each of the six forms that reach the same host: mapped, the deprecated compatible form, 6to4, Teredo, ISATAP and NAT64. For NAT64's local-use prefix, where the specification allows several layouts and the address does not say which is in use, every layout is read and judged against the metadata endpoints

### 8. WebAuthn Brute-Force Protection (v2.52+)

WebAuthn authentication includes rate limiting:

- Attempts counted per username in the database, as are second-factor attempts per pending login: the count and the lockout apply on every node and survive a restart
- A code checked in an open session (disabling 2FA, regenerating recovery codes) counts against the same per-account budget as the login's second step
- A password checked in an open session counts on a per-account counter of its own, with the same threshold and duration, and never locks the login
- Account lockout after repeated failures; at the password and LDAP login each attempt is counted before its password is checked (at LDAP on the local account the directory entry opens, not the name typed), so attempts sent together on any node check at most `max_login_attempts` passwords
- The lockout is the password's and the LDAP bind's: a client certificate or a security key is not refused by it, and its success neither resets the password's count nor lifts its lock
- Separate rate limit from password login

### 9. SSO Audit Logging (v2.52+)

All SSO authentication events are logged:

- Login attempts (success/failure) with provider type
- LDAP bind errors (generic messages to prevent enumeration)
- OAuth2/SAML token validation failures
- Session creation from SSO providers

### 10. v2.142 hardening pass

A consolidated audit landed in v2.142. All changes are operator-transparent except where noted in the right column.

| Area | Change | Action required |
|------|--------|-----------------|
| **HSM runtime installer** | `POST /api/v2/hsm/dependencies/install` is opt-in (`UCM_ALLOW_RUNTIME_PIP=1`), returns `403` by default | `python-pkcs11` ships with every package and image; if it is missing, run `/opt/ucm/venv/bin/pip install python-pkcs11` or set the env var. See [HSM_DOCKER.md](./HSM_DOCKER.md). |
| **Session directory perms** | UCM sets the session directory to `0700` at start; if the mode stays wider (for example the directory belongs to another user), it logs `Session directory <path> has world/group-readable perms` and refuses to start | DEB/RPM/Docker handle this; manual installs: make the directory owned by the `ucm` user |
| **Reverse-proxy mTLS** (mTLS / EST / SCEP) | Proxy-injected `X-SSL-Client-*` headers only honoured from the addresses or CIDRs listed in `UCM_TRUSTED_PROXIES` | Set `UCM_TRUSTED_PROXIES` if you terminate TLS on a reverse proxy; direct deployments unaffected |
| **CSV bulk import** (`/api/v2/users/import`) | Capped at 5 MB / 10 000 rows, returns `413` on overflow | Split larger imports |
| **CRL on-demand** (`/cdp/<ca>.crl`) | Per-CA serialisation lock, returns `503` + `Retry-After: 5` under contention | None, clients honour `Retry-After`. Cached CRL endpoint unaffected. |
| **Webhooks** | DNS revalidated at delivery time (closes DNS-rebinding window between config and delivery) | None. RFC1918/.lan/.local still allowed by design (on-prem) |
| **2FA backup codes** | Hashed at rest (PBKDF2-HMAC-SHA256), atomic single-use consumption (optimistic `UPDATE ... WHERE backup_codes = <previous list>`: the loser of a race is refused) | None: re-generate codes after upgrade for fresh hashes |
| **Approval quorum** | Per-request DB lock, recount-in-transaction, idempotent re-submit | None |
| **ACME account keys** | Encrypted at rest with master key | None: migrated transparently on first read |
| **Audit IP** | `client_ip()` honours `X-Forwarded-For` only behind trusted proxy | None: same as mTLS row |
| **SCEP CSR copy** | KU/EKU stripped to whitelist (`digitalSignature`, `keyEncipherment`, `serverAuth`, `clientAuth`); arbitrary client-supplied bits are dropped | Use templates/policies for non-default usages |
| **EST endpoints** | Per-request `est_enabled` check returns `503 EST disabled` instead of falling through to SPA HTML | None |
| **Database commits** | Most `api/v2/*` routes commit through `safe_commit()` (rollback + log on failure) | None |

### Backend security helpers

The hardening pass also exposed reusable helpers in `backend/utils/` (and `audit_event` in `backend/services/audit`):

| Helper | Module | Purpose |
|--------|--------|---------|
| `is_request_from_trusted_proxy()` | `trusted_proxy` | Bool: true only if the immediate peer is in `UCM_TRUSTED_PROXIES` |
| `client_ip()` | `trusted_proxy` | Resolves XFF only behind trusted proxy, else `remote_addr` |
| `reject_untrusted_proxy_headers()` | `trusted_proxy` | Bool: true when the named proxy headers must be ignored because the request did not come from a trusted proxy (logs a warning when they are present) |
| `validate_url_not_cloud_metadata()` | `ssrf_protection` | Default for user-supplied outbound URLs (webhooks, SSO, ACME proxy, imports) |
| `validate_url_not_private()` | `ssrf_protection` | Strict, only when target MUST be public Internet (rare) |
| `safe_commit()` | `db_transaction` | Wrapped `db.session.commit()` with rollback + log |
| `audit_event(action=..., resource_type=..., ...)` | `services/audit` | Shorthand for `AuditService.log_action` |
| `require_json_body` | `decorators` | Decorator: 400 if body is missing/invalid JSON |
| `parse_request_pagination()` | `pagination` | `(page, per_page)` from query string with bounds |

> **SSRF policy reminder.** UCM is on-prem. RFC1918, loopback, `.lan`/`.local`/`.corp` are the **primary use case**, not an attack vector. Use `validate_url_not_cloud_metadata` (blocks cloud-metadata + loopback only) for any user-supplied outbound URL, never `validate_url_not_private`, which would break LAN webhooks, internal SSO, and local ACME validation.

### 11. v2.152 hardening pass

Second consolidated audit. Operator-transparent unless noted.

| Area | Change | Action required |
|------|--------|-----------------|
| **OCSP (RFC 6960)** | Mixed-format serial lookup, cache invalidation on revoke, correct `keyHash`, `nonce` bypasses cache, delegated responder must carry `id-pkix-ocsp-nocheck` | None |
| **CRL (RFC 5280)** | Mixed-format serial handling, no silent truncation of serials >159 bits, auto-regen of expired CRL on CDP fetch; AKI from signing CA SKI (§5.2.1, #202); IDP omitted on base+delta; FreshestCRL guarded; omit `unspecified` reasonCode; `removeFromCRL` delta-only; optional `invalidityDate`; unhold emits delta `removeFromCRL` when delta CRL enabled | Regenerate intermediate CRLs after upgrade |
| **Cert profile (RFC 5280)** | 5 issues fixed in CA/CSR signing paths (SKI/AKI format, BasicConstraints, EKU consistency, KU bit ordering, validity bounds); SKI/AKI never copied from CSR (forced from subject key + issuer SKI); CA AIA includes `caIssuers` when configured | NameConstraints IP subset and policy/`anyPolicy` product choices remain |
| **ACME (RFC 8555/8737)** | EAB JWK match via thumbprint, JWS algorithm allowlist (asymmetric only), wildcard restricted to DNS-01, ALPN extension marked critical, case-insensitive domains; pre-authz §7.4.1 (migration `033`) | None |
| **TSA (RFC 3161/5035)** | `signing-certificate-v2` mandatory, body cap 64 KiB, correct `PKIStatus` separation | None |
| **EST (RFC 7030)** | `serverkeygen` encrypts the generated key under the **client mTLS pubkey**, not the issued cert | None |
| **SCEP (RFC 8894)** | Renewal rejected when signer cert expired or not yet valid | None |
| **CA/cert/CSR APIs** | Whitelisted key params, validity bounded to an end before 9999-12-31 (no expiry only under an issuer without expiry), URL validation (CRL DP / AIA / OCSP / IDP), HSM key lock on bind, EC curve whitelist, CSR proof-of-possession (`is_signature_valid`) | None |
| **RBAC** | Reserved role names rejected (the built-in roles: `admin`, `operator`, `auditor`, `viewer`, `none`), permission whitelist with wildcard, system roles immutable | Use custom role names |
| **SSO OIDC** | PKCE (S256) + nonce on auth flow | None |
| **HSM** | Provider secrets encrypted at rest, sign payload cap 1 MiB, FK-guarded deletes | None |
| **MSCA** | Fail-closed encryption, EOBO admin gate, audit, size caps | None |
| **Webhooks** | Secret encrypted at rest, event allowlist, reserved headers locked, events ≤64 per webhook | None |
| **Discovery** | Port validation, IPv6 subnet cap (≤1024), `update_profile` gated | None |
| **Audit** | Trusted-proxy XFF, post-cleanup integrity check | None |
| **Reports / SSH / Trust store** | Param caps, principal/extension caps, PEM size cap (256 KB), sync limit 1–1000 | None |
| **EAB** | HMAC keys encrypted at rest | None |
| **Imports** | CA / certificate import paths now encrypt private keys (silent regression fix) | None |
| **Decoder tools** | `tools/decode-csr` and `tools/decode-cert` capped at 256 KiB → `413`; `decode-cert` reads at most 32 certificates → `400` | None |
| **Users** | Self-change requires current password; `≥1 active admin` invariant enforced | None |

### 12. CA Offline Mode (v2.153)

Operators can now take any CA offline to prevent unauthorized signing. Two modes are exposed:

| Mode | Where the key lives | Restore input |
|------|--------------------|---------------|
| `password_protected` | UCM database, re-wrapped with `BestAvailableEncryption(password)` (PKCS#8) under the existing master-key wrap (two layers at rest) | Password only |
| `file_exported` | Returned to the operator as a single-layer password-encrypted PKCS#8 PEM; `ca.prv` set to `NULL` in the database | Password + re-uploaded `.key.pem` |

Threat model:
- **Stolen DB only**: `password_protected` keys remain encrypted under both the master key and the offline password. `file_exported` keys are absent entirely.
- **Stolen DB + master key**: `password_protected` keys still require the offline password. `file_exported` keys are absent.
- **Stolen offline file**: useless without the password (PKCS#8 password-encrypted; standard cryptography library hardening).
- **Forgotten password**: no recovery. The CA is unrecoverable. This is by design.

Every signing path (issuance, CSR signing, CRL, SCEP, TSA) refuses an offline CA. The `update_ca` endpoint can no longer flip the `offline` flag, only the dedicated `take_offline` / `restore` endpoints do, both of which require the password.

Audit actions: `ca_offline` and `ca_restored`, with the mode (`password_protected` or `file_exported`) in the entry's details. The legacy free-text "offline reason" field is no longer collected, the mode IS the audit record.

The offline password follows the user password policy (see section 3).

---

## Security Best Practices

### 1. Initial Setup
```bash
# 1. Sign in with the initial administrator password (generated into DATA_DIR/initial-admin-password, or the one you provided) and change it
# 2. Generate and set encryption key
# 3. Configure HTTPS with proper certificate
# 4. Set strong SECRET_KEY in /etc/ucm/ucm.env
```

### 2. Environment Variables
```bash
# /etc/ucm/ucm.env
SECRET_KEY=<random-64-char-string>
KEY_ENCRYPTION_KEY=<fernet-key>
FLASK_ENV=production
```

### 3. Network Security
- Run behind reverse proxy (nginx, Caddy)
- Enable firewall, restrict access to port 8443
- Restrict the web interface and the management API to your admin networks with the admin access allowlist (Settings > Security, or `UCM_ADMIN_ALLOWED_NETWORKS`); PKI protocol endpoints stay reachable. See the [Admin Guide](ADMIN_GUIDE.md#admin-access-allowlist)
- Use proper TLS certificate (not self-signed in production)

### 4. Backup Security
- Encrypted backups include encryption key
- Store backups securely off-server
- Test restore procedures regularly

---

## Security Monitoring

### Audit Dashboard
Access security metrics at **Governance > Activity**:
- Failed login attempts
- Rate limited requests
- Permission denied events
- Certificate operations

### Scheduled Tasks
| Task | Interval | Description |
|------|----------|-------------|
| `audit_log_cleanup` | Daily | Remove audit logs past the retention, when one is set |
| `cert_expiry_alerts` | Daily | Send expiry notifications |
| `crl_auto_regen` | Hourly | Regenerate expiring CRLs |

---

## Reporting Security Issues

See the [security policy](../SECURITY.md).
