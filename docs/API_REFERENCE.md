# UCM API v2 - Complete Reference

> **Base URL**: `https://your-server:8443/api/v2`  
> **Coverage**: `backend/tests/test_api_reference_routes.py` checks this file against the application's route table.  
> **Operation format**: each operation is written `METHOD /path` at the start of a line (`{id}` marks a path parameter).

---

## Table of Contents

1. [Authentication](#authentication)
2. [Account Management](#account-management)
3. [Certificate Authorities](#certificate-authorities)
4. [Certificates](#certificates)
5. [User Certificates (mTLS)](#user-certificates-mtls)
6. [Certificate Signing Requests](#certificate-signing-requests)
7. [Templates](#templates)
8. [Trust Store](#trust-store)
9. [ACME Server](#acme-server)
10. [SCEP](#scep)
11. [EST](#est)
12. [Time Stamping (TSA)](#time-stamping-tsa)
13. [Code Signing](#code-signing)
14. [Windows Enrollment Profiles](#windows-enrollment-profiles)
15. [Active Directory Connectors](#active-directory-connectors)
16. [Microsoft CA](#microsoft-ca)
17. [SSH Certificates](#ssh-certificates)
18. [Deployment](#deployment)
19. [Discovery](#discovery)
20. [Key Recovery](#key-recovery)
21. [CRL & OCSP](#crl--ocsp)
22. [AIA CA Issuers](#aia-ca-issuers)
23. [Users](#users)
24. [Roles & Permissions (RBAC)](#roles--permissions-rbac)
25. [Dashboard](#dashboard)
26. [Audit Logs](#audit-logs)
27. [Settings](#settings)
28. [System](#system)
29. [Import/Export](#importexport)
30. [Certificate Tools](#certificate-tools)
31. [Global Search](#global-search)
32. [User Groups](#user-groups)
33. [Smart Import](#smart-import)
34. [DNS Providers](#dns-providers)
35. [ACME Client (Let's Encrypt)](#acme-client-lets-encrypt)
36. [ACME Domains](#acme-domains)
37. [SSO (LDAP/OAuth2/SAML)](#sso-ldapoauth2saml)
38. [HSM](#hsm)
39. [WebAuthn](#webauthn)
40. [Webhooks](#webhooks)
41. [Certificate Policies & Approvals](#certificate-policies--approvals)
42. [Reports](#reports)
43. [WebSocket](#websocket)
44. [Health](#health)
45. [Protocol and Health Endpoints](#protocol-and-health-endpoints)
46. [HTTP Status Codes](#http-status-codes)
47. [Rate Limiting](#rate-limiting)
48. [Permissions](#permissions)
49. [Examples](#examples)

---

## Response Format

All API responses follow this structure:

```json
// Success
{
  "data": { ... },
  "message": "Optional success message",
  "meta": { "page": 1, "per_page": 50, "total": 100 }  // For paginated responses
}

// Error (Content-Type: application/problem+json, RFC 7807 members plus the legacy ones)
{
  "type": "about:blank",
  "title": "Bad Request",
  "status": 400,
  "detail": "Error description",
  "instance": "/api/v2/...",
  "error": true,
  "code": 400,
  "message": "Error description"
}
```

An error carries `details` too when the route gives any.

### Request bodies

Except for file uploads, a body is a JSON object sent with `Content-Type: application/json`. An action whose body is optional may be called without one (an empty body, or `null`); a body it cannot read, or that is not an object, answers `400` (`415` on some routes for another content type) and nothing is done. `POST /api/v2/auth/lock` is the exception: it locks the session whatever the body holds.

**Unknown fields and wrong types.** The routes below judge the whole body before they write anything. A field they do not know, or a value of another type or out of bounds, answers `400` and nothing is saved, so a protection sent with a typo is never taken for one that is in place:

```json
{ "status": 400, "message": "Unknown field: rules.max_validity_dayz. Did you mean rules.max_validity_days?",
  "details": { "reason": "unknown_field", "field": "rules.max_validity_dayz", "suggestion": "rules.max_validity_days" } }
{ "status": 400, "message": "session_timeout must be a whole number between 300 and 86400 (received 0)",
  "details": { "reason": "invalid_value", "field": "session_timeout",
               "expected": "a whole number between 300 and 86400", "received": "0" } }
```

- A boolean is a JSON boolean: `"false"`, `0` and `null` are refused where `true` or `false` is expected.
- The numbers of the settings may be sent as decimal digits in a text (`"30"`); those of a policy may not.
- What a `GET` of the same route answers can be sent back as it is: the read-only fields it adds are accepted and change nothing.
- For a password or another secret, `received` gives the type only, never the value.

The routes: `PATCH /api/v2/settings/general`, `/settings/public-endpoints`, `/settings/backup/schedule`, `/settings/auto-renewal`, `/settings/notifications`, `/settings/email` and `/settings/ct`; `PUT /api/v2/system/audit/retention`, `/system/audit/syslog`, `/system/alerts/expiry` and `/system/security/rate-limit`, `PATCH /api/v2/system/updates/settings`; `PUT /api/v2/mtls/settings` and `/reports/schedule`; the settings, EAB credentials, devices, domains and local domains of ACME, and the ACME client settings; the configuration of EST, SCEP and the TSA, SCEP profiles and Intune applications, Windows enrollment profiles and their settings; the CRL schedule, automation and delta settings of a CA; webhooks, API keys, users, custom roles, groups, policies and SSO providers. The other routes keep ignoring a field they do not know.

### Sorting

The lists whose section below names a `sort_by` key sort with `sort_by` (a key the list names) and `sort_order` (`asc` or `desc`; an empty value takes the list's default). Text is compared without regard to ASCII letter case, byte by byte otherwise, the same on SQLite and PostgreSQL; rows with no value in the sorted column come last in both directions; ties are broken by `id` in the same direction, so two pages never share a row. A key or direction the list does not know answers `400`, with the keys it accepts in `details.allowed_sort_by`:

```json
{ "status": 400, "detail": "Unknown sort_by 'size'; allowed: created_at, name", "details": { "allowed_sort_by": ["created_at", "name"] } }
```

The other paged lists keep a fixed order and ignore `sort_by`: `/api/v2/cas`, `/api/v2/cas/{id}/certificates`, `/api/v2/ssh/cas`, `/api/v2/acme/client/orders`, `/api/v2/account/activity`, `/api/v2/webhooks/{id}/deliveries`, `/api/v2/settings/backup/history`, `/api/v2/settings/notifications/logs` and `/api/v2/settings/audit-logs`. The archive list (`/api/v2/system/backups`) sorts by its own `sort` parameter (`created_desc` by default, `created_asc`, `size_desc`, `size_asc`, `name_asc`, `name_desc`), and an unknown value takes the default.

### Connection tests

Every route that tests a connection answers `200` only when the test passed, with `data.success` `true` and `data.message` beside the route's own fields. A test that ran and failed answers `400` as a problem of type `urn:ucm:problem:connection-test-failed` (title `Connection test failed`), with `data.success` `false`, `data.message` (the same text as `message`) and `details.reason`: `unreachable`, `timeout`, `tls`, `auth`, `host_key_mismatch`, `not_configured`, `secret_unreadable`, `record_create_failed`, `record_delete_failed`, `loopback_blocked`, `forbidden_target` or `failed`. The list may grow: read an unknown reason as `failed`. A body refused before any attempt (a missing field, an e-mail address or database URL scheme no test could use, a URL that resolves to loopback or cloud metadata) stays a plain `400` (`about:blank`), some with their own `details.reason` (the [upstream ACME directory](#upstream-acme-directory-urls) refusals); a host the DNS does not resolve is a failed test with `details.reason` `unreachable`; `403`, `404` and the FIPS refusal are unchanged, and a `500` is a fault of UCM, never a verdict.

```json
{
  "type": "urn:ucm:problem:connection-test-failed",
  "title": "Connection test failed",
  "status": 400,
  "detail": "Connection failed. Check host and port.",
  "instance": "/api/v2/import/opnsense/test",
  "error": true,
  "code": 400,
  "message": "Connection failed. Check host and port.",
  "details": { "reason": "unreachable" },
  "data": { "success": false, "message": "Connection failed. Check host and port." }
}
```

The routes: `POST /api/v2/hsm/providers/{id}/test`, `/api/v2/dns-providers/{id}/test`, `/api/v2/database/test`, `/api/v2/deploy/targets/{id}/test`, `/api/v2/acme/client/proxy/test-connection`, `/api/v2/settings/email/test`, `/api/v2/reports/send-test`, `/api/v2/import/opnsense/test`, `/api/v2/sso/providers/{id}/test`, `/api/v2/sso/providers/{id}/test-mapping`, `/api/v2/webhooks/{id}/test`, `/api/v2/system/audit/syslog/test`, `/api/v2/scep/intune-apps/test`, `/api/v2/scep/profiles/test-intune-connection`, `/api/v2/ad-connectors/{id}/test`, `/api/v2/ad-connectors/test`, `/api/v2/microsoft-cas/test`, `/api/v2/microsoft-cas/{id}/test`, `/api/v2/microsoft-cas/{id}/admin-channel/test` and `/api/v2/acme/domains/test`. The SSO sign-in test (`test-sign-in`) is a flow in the browser, not a connection test.

---

## Authentication

UCM supports multiple authentication methods: Password, WebAuthn (Hardware Keys), and mTLS (Client Certificates).

### Login with Password
```http
POST /api/v2/auth/login/password
Content-Type: application/json

{
  "username": "admin",
  "password": "your-password"
}
```

**Response:**
```json
{
  "data": {
    "user": {
      "id": 1,
      "username": "admin",
      "email": "admin@ucm.local",
      "role": "admin",
      "custom_role_name": null
    },
    "role": "admin",
    "permissions": ["*"],
    "ca_scopes": {},
    "auth_method": "password",
    "force_password_change": false
  },
  "message": "Login successful"
}
```

`permissions` lists what the account holds on every CA; `ca_scopes` maps each permission it holds on some CAs only to their ids (see [Roles & Permissions](#roles--permissions-rbac)). Every sign-in answer, the unlock and `GET /api/v2/auth/verify` carry both; for an API key, `/verify` gives the key's own.

**Lockout.** Each attempt is counted before its password is checked, on every node: here on a known, active account; at `POST /api/v2/sso/ldap/login` on the local account the directory entry opens, active or not, whatever name the user filter matched, and an entry with no local account yet is not counted. After `max_login_attempts` attempts without a success, the next ones answer 401 `Invalid credentials` without checking the password, the right one included, until `lockout_duration` has passed. An account whose count already reached a lowered `max_login_attempts` is locked by its next attempt, refused unchecked. A bind that proves the password but opens no session (account disabled here or in the directory, not in the required groups, no role mapped) stays counted, except the attempt that armed the lock, while that lock still runs: it lifts it and is not counted, so such binds never lock the account by themselves. Each lock is logged and sends the `account_locked` alert once. A success resets the count, and so does a new password: reset by link, set by an administrator (`POST /api/v2/users/{id}/reset-password`) or changed in a session (`POST /api/v2/account/password`). The count and the lock are those of the password and the LDAP bind: a client certificate or a security key is not refused by them, and its success neither resets the count nor lifts the lock. When the count cannot be stored, the login answers 500 `Failed to record login attempt`; when a success cannot reset it, 500 `Failed to update login stats`, with no session opened and a lock armed by that attempt left in place. Either answers 503 with `Retry-After` instead when another write holds the SQLite database.

**Forced password change.** While `force_password_change` is `true` (the first-boot `admin` account when its password was generated, for instance), the session may only set a new password with `POST /api/v2/account/password` and `{"new_password": "..."}`, or log out. Every other call answers `403` with `"must_change_password": true`. API keys are not affected: creating one already needs a session past the change.

### Login with WebAuthn
```http
# Step 1: Get authentication options
POST /api/v2/auth/login/webauthn/start
Content-Type: application/json

{
  "username": "admin"
}

# Step 2: Verify authentication
POST /api/v2/auth/login/webauthn/verify
Content-Type: application/json

{
  "username": "admin",
  "response": { ... }  // WebAuthn credential response
}
```

### Second factor after a password
When the password login answers `"requires_2fa": true`, its `methods` list says which second factors the account has: `totp` (code or recovery code) and/or `webauthn` (a registered security key). A security key also satisfies enforced 2FA in place of enrolling TOTP.
```http
# TOTP code or recovery code
POST /api/v2/auth/login/2fa
{ "code": "123456" }

# Security key: options bound to this login session, then one verification attempt per challenge
POST /api/v2/auth/login/2fa/webauthn/options
POST /api/v2/auth/login/2fa/webauthn/verify
{ "response": { ... } }  // from navigator.credentials.get()
```
A recovery code is matched whatever its case, spaces or dashes. Failures with either factor count toward the same 2FA lockout.

A user can also make a key the second factor of password logins without enforcement:
```http
PUT /api/v2/account/2fa/webauthn
{ "enabled": true }                          // needs an enabled key
{ "enabled": false, "password": "..." }      // the account password (local accounts)
```
`{"enabled": false}` answers 403 (`reason: last_second_factor`) when 2FA is enforced for the account, the key second factor is on, TOTP is not confirmed and the account has an enabled key: the key stays the account's second factor once enforcement is lifted. Otherwise the request goes ahead.
`GET /api/v2/account/profile` reports `webauthn_2fa`, `two_factor_enforced` and `two_factor_methods` (the factors a password login asks for).

Under enforced 2FA, a forced-enrollment session may register a key (`/api/v2/webauthn/register/*`) instead of confirming TOTP. `POST /api/v2/account/2fa/disable` and removing or disabling one's own last key answer 403 (`reason: last_second_factor`) when required 2FA (enforced, or a key turned on as second factor) would be left with neither TOTP nor an enabled key. `POST /api/v2/users/{id}/reset-2fa` also turns the key second factor off, as does removing or disabling the account's last enabled key.

An administrator (`write:users`) manages another user's keys, for instance to cut off a lost one, which would otherwise still sign in without a password:
```http
GET    /api/v2/users/{id}/webauthn                     // the user's keys
PATCH  /api/v2/users/{id}/webauthn/{key_id}            // { "enabled": false }
DELETE /api/v2/users/{id}/webauthn/{key_id}
```
Removing or disabling the last second factor of an account whose 2FA is required answers 409 (`reason: last_second_factor`); repeating the request with `?confirm=last_factor` goes ahead, and the user enrols a factor again at the next login, as after a 2FA reset. Each change is audited with the administrator, the account and the key. The own-key routes under `/api/v2/webauthn/credentials` only reach the caller's keys.

### Login with mTLS
```http
POST /api/v2/auth/login/mtls
# Requires client certificate in TLS handshake
```
Refused with `400` while mTLS is turned off, the certificate coming from the TLS handshake or from a trusted proxy's headers; `GET /api/v2/auth/methods` then reads no certificate (`mtls: false`, `mtls_status: not_present`) and never answers `auto_logged_in`. A session a client certificate opened or unlocked is refused (`401`) while mTLS is off.

### Get Available Auth Methods
```http
GET /api/v2/auth/methods
POST /api/v2/auth/methods
```
Public. Both forms answer the same whatever the body: nothing is revealed about a user before sign-in.

**Response:**
```json
{
  "data": {
    "password": true,
    "mtls": false,
    "mtls_status": "not_present",
    "webauthn": true,
    "webauthn_credentials": 0,
    "mtls_certificates": 0,
    "api_keys": true,
    "sso_providers": []
  }
}
```
`mtls_status` is `not_present`, `enrolled`, `present_not_enrolled`, `error`, or `auto_logged_in` when the TLS handshake already signed the caller in. `mtls_user` names the account when `mtls_status` is `auto_logged_in` or `enrolled` (the presented certificate is enrolled to that account). `sso_providers` lists the enabled providers. The two credential counts are always `0` before sign-in.

### Legacy Login
```http
POST /api/v2/auth/login
```
Public. Kept for older clients: it delegates to `POST /api/v2/auth/login/password`, with the same body.

### Verify Session
```http
GET /api/v2/auth/verify
```
Public: answers `{"authenticated": false}` without a valid session or key. Signed in, it returns the session payload of the login responses with, besides:

```json
{
  "data": {
    "authenticated": true,
    "user": { "id": 3, "username": "alice", "email": "alice@example.com", "full_name": "Alice Martin", "role": "operator", "custom_role_name": "PKI desk" },
    "auth_method": "sso",
    "auth_provider": "Company SSO",
    "mfa": { "enabled": true, "methods": ["totp", "webauthn"] },
    "session": { "idle_timeout_s": 1800, "expires_at": "2026-11-23T08:00:00Z" },
    "session_timeout": 1800
  }
}
```
`user.custom_role_name` (also in the login answers) names the account's custom role, `null` without one; `role` stays its built-in role. `auth_method` is how the session was opened, kept from its login: `password` (with or without a second factor), `mtls` (client certificate: its sign-in, the automatic sign-in or an unlock), `webauthn`, `sso` (OIDC or SAML) or `ldap`; a call with an API key says `api_key`. `auth_provider` is the display name of the SSO or LDAP provider, else `null`. `mfa.methods` lists the second factors a password sign-in asks for (`totp`, `webauthn`). `session.idle_timeout_s` is the inactivity timeout and `session.expires_at` the end of the session's maximum lifetime. An API key gets a shorter answer, without e-mail, factors, preferences or CSRF token (see [API keys](#api-keys)).

Each answer carries a new `csrf_token` for the session. Every write of a session sends one in `X-CSRF-Token`; a token stays valid for 24 hours and only for the session it was issued to, also after a restart of the service. A missing, expired or foreign token is answered `403` with the problem type `urn:ucm:problem:csrf-invalid`: get a new one from this route and send the request again.

### Logout
```http
POST /api/v2/auth/logout
```

### Lock Session
```http
POST /api/v2/auth/lock
Content-Type: application/json
X-CSRF-Token: <token>

{
  "reason": "manual"
}
```
Locks the caller's session: it keeps its account, on every node of a shared session store, and serves nothing until that account unlocks it or signs out. Needs an interactive session and its CSRF token (an API key gets 403); locking a locked session again changes nothing. `reason` is `manual` (the default) or `idle` (the console's inactivity lock); the audit records `session_locked` with it. The WebSocket connections of this session (and of no other) are closed before the answer on the node that takes the request, and on the other nodes when the notice reaches them (see [HA.md](HA.md#session-affinity)); a locked session cannot open a new one.

`200` means the session store holds the lock. When it does not, the answer is `409` with the problem type `urn:ucm:problem:session-lock-not-stored`, `Retry-After: 1` and `details.cause`: `gone` (the session's record was removed by a sign-out, or moved to a new identifier by a password, second factor or security key change, or by closing the other sessions, after the lock's session check) or `busy` (the session store did not take the write: the file store stayed held, an HA maintenance paused the writes of the shared store, or the record kept changing under the write). Nothing is locked or audited then: send the lock again, with the cookie the renewal set if any, and sign out if it keeps failing. A lock stored before such a renewal moves with the session to its new identifier.

While the session is locked, every route that needs a session answers `401` with the problem type `urn:ucm:problem:session-locked` (not `authentication-required`) and `details.username` and `details.reason` (`manual` or `inactivity`). A client certificate presented, an SSO return (`/login?error=session_locked`) or any sign-in door (`401` locked) never reopens or replaces it; `POST /api/v2/auth/logout` still ends it, and an API key sent with the cookie is its own credential. `GET /api/v2/auth/verify` answers `authenticated: false` with a `locked` block (`username`, `name`, `role`, `method`, `reason`, and `methods`: the unlock methods of the account on this instance, among `password`, `certificate`, `passkey`) and the CSRF token the unlock needs.

### Unlock Session
```http
POST /api/v2/auth/unlock/password
X-CSRF-Token: <token>

{
  "password": "..."
}
```
```http
POST /api/v2/auth/unlock/2fa
POST /api/v2/auth/unlock/2fa/webauthn/options
POST /api/v2/auth/unlock/2fa/webauthn/verify
POST /api/v2/auth/unlock/certificate
POST /api/v2/auth/unlock/webauthn/options
POST /api/v2/auth/unlock/webauthn/verify
```
Lifts the lock with a factor of the session's own account and opens a new session for it under a new identifier, answered like a sign-in (`user`, `permissions`, `auth_method`, `csrf_token`, and `requires_2fa_enrollment` when an enrollment is enforced). The password is checked locally, or at the account's LDAP directory for a session it opened or an account without a local password; when the account has a second factor the answer is `{"requires_2fa": true, "methods": [...]}` and the lock stays until `unlock/2fa` (TOTP or recovery code, body `{"code": "..."}`) or the security key (`unlock/2fa/webauthn/options`, then `verify` with `{"response": {...}}`). The second factor has 30 minutes: past that, `409`, and the password is asked again. A new `lock` also asks for it again (`401`). `unlock/certificate` takes the client certificate of the request, refused when it belongs to another account or mTLS is off (`400`). `unlock/webauthn/options` then `verify` (`{"response": {...}}`) take a security key of the account. Password, second-factor and security key attempts count against the same limits as at the sign-in (the account lockout; `429` with `Retry-After` for a second factor or a security key), and every attempt is audited: `session_unlocked` with the method, `session_unlock_failure` with the method and the reason (a certificate or security key of another account is named). `401` locked stays the answer of every other route until then; without a locked session the unlock routes answer `409` (session open) or `401`.

### Forgot Password
```http
POST /api/v2/auth/forgot-password
Content-Type: application/json

{
  "email": "user@example.com"
}
```

The answer is the same whether or not an account holds the address. No link is sent to an SSO account (linked to a provider or left without one) that has no local password: its provider alone opens it, and a token cannot set a password on it either. An administrator can still give it one.

### Reset Password
```http
POST /api/v2/auth/reset-password
Content-Type: application/json

{
  "token": "reset-token-from-email",
  "password": "NewSecurePassword123!"
}
```

### Check Email Configuration
```http
GET /api/v2/auth/email-configured
```

**Response:**
```json
{
  "data": {
    "configured": true
  }
}
```

---

## Account Management

### Profile

```http
# Get profile
GET /api/v2/account/profile

# Update profile
PATCH /api/v2/account/profile
Content-Type: application/json

{
  "full_name": "John Doe",
  "email": "john@example.com",
  "current_password": "..."
}

# Change password
POST /api/v2/account/password
Content-Type: application/json

{
  "current_password": "old-password",
  "new_password": "new-password"
}
```

A new `email` on an account with a local password needs `current_password` (`403` with `details.reauth` `password` without it or when it is wrong); the same address, or another field alone, needs nothing. The change is audited as `profile_email_change` and, when email is configured, a notice goes to the old address (a notice that cannot be sent is logged and does not undo the change).

### Two-Factor Authentication (2FA/TOTP)

```http
# Enable 2FA - returns the QR code (qr_code) and the secret it holds (secret)
POST /api/v2/account/2fa/enable

# Confirm 2FA with TOTP code
POST /api/v2/account/2fa/confirm
Content-Type: application/json

{
  "code": "123456"
}

# Disable 2FA
POST /api/v2/account/2fa/disable
Content-Type: application/json

{
  "code": "123456"
}
# or, without the authenticator: { "backup_code": "1A2B-3C4D-5E6F-7A8B" }

# How many recovery codes are left (`count`); the codes themselves are never returned again
GET /api/v2/account/2fa/recovery-codes

# Regenerate recovery codes
POST /api/v2/account/2fa/recovery-codes/regenerate
{ "code": "123456" }   // authenticator code only; answers the new backup_codes, shown once
```

A code checked by `2fa/disable` or `2fa/recovery-codes/regenerate` counts against the same `max_login_attempts` as the second step of a login for that account; past it, both answer 429 until `lockout_duration` has passed, and a code accepted resets the count. `2fa/confirm` answers 409 once TOTP is enabled.

**Password checked in a session.** `POST /api/v2/account/password`, `PUT /api/v2/users/{id}` and `POST /api/v2/users/{id}/reset-password` on one's own account (`current_password`), and `PUT /api/v2/account/2fa/webauthn` with `"enabled": false` count each wrong password against the account, on a counter apart from the login's: after `max_login_attempts` failures they answer 429 (`Too many failed attempts. Try again later.`, with `Retry-After` and `details.retry_after` in seconds), even for the right password, until `lockout_duration` has passed. A right password before that resets the count, and the login is not locked by it.

**Other sessions closed.** Confirming or disabling TOTP, regenerating recovery codes, registering, deleting or toggling a security key (`/api/v2/webauthn/...`, or an administrator's `/api/v2/users/{id}/webauthn/{key_id}`) and `PUT /api/v2/account/2fa/webauthn` close every other session of the account, as a password change does; the session making the change stays. The response's `meta.other_sessions_closed` gives how many were closed (`null` when the session store cannot be listed), and so does the audit entry. A request that leaves the factors as they are (a key or the key second factor set to its current state, a TOTP setup dropped before it was confirmed) closes none and answers `other_sessions_closed: 0`. API keys are not affected.

### API Keys

```http
# List API keys
GET /api/v2/account/apikeys

# Create API key
POST /api/v2/account/apikeys
Content-Type: application/json

{
  "name": "CI/CD Integration",
  "expires_days": 365,
  "permissions": ["read:certificates", "write:certificates"],
  "allowed_networks": ["192.0.2.0/24", "2001:db8::/32"],
  "password": "the caller's password"
}

# Get API key details
GET /api/v2/account/apikeys/{key_id}

# Update API key
PATCH /api/v2/account/apikeys/{key_id}
Content-Type: application/json

{
  "name": "Updated Name"
}

# Regenerate API key
POST /api/v2/account/apikeys/{key_id}/regenerate

# Delete API key
DELETE /api/v2/account/apikeys/{key_id}
```

**CA scope.** A key may name a permission its owner holds on some CAs only, and holds it on those CAs alone, as they are at each request: a CA taken out of the owner's role is out of the key at the next call. `*` and `read:*` stand for these permissions too. A listing and `GET .../{key_id}` give each key's `ca_scopes`, `{permission: [CA id, ...]}`.

**Wildcards.** Only an administrator creates a key with `*`, `read:*` or another wildcard: any other account names each permission, among those it holds (`403` otherwise: `Only admins can create wildcard API keys` for `*`, `Cannot grant permission you do not have` for the rest). `GET /api/v2/auth/verify` lists them in `permissions` and `ca_scopes`.

A key outlives a password change, so creating or regenerating one from a session needs the caller's `password` in the body, or `code`, the authenticator code, for an account without a local password (`403` with `details.reauth` otherwise). A call authenticated by an API key needs neither: the key it creates holds at most its scopes and expires with it.

**Keys managed by a key.** A call authenticated by an API key reads, renames, regenerates and revokes the key itself. To list the keys of the account or read another one it needs `read:apikeys`; to create a key, or to regenerate, rename or revoke another one, `write:apikeys`; deleting a key takes a signed-in session (`403` naming the scope otherwise). A session needs neither. `name` is a text of 1 to 100 characters, spaces at its ends dropped (`400` otherwise), at creation and on `PATCH`.

**Lineage.** A key created by an API key descends from it, and a key works only while every key it descends from is present, active and unexpired (`401` otherwise). Revoking or deleting a key revokes, in the same transaction, every key that descends from it, which frees their places in the limit of 10 active keys; the audit entry counts them (`and 2 keys it created`). So the sequence "create a new key with the old one, then revoke the old one" revokes the new key too: rotate a key by regenerating it with itself, or create the new one from a session. Keys created before 3.5 have no known parent.

**Regenerating.** `POST .../{key_id}/regenerate` puts a new secret on the same row: the answer carries the key's `id`, `name`, `permissions` and networks, its lifetime starting again (never past the expiry of a calling key), and the new `key`, shown once. The old secret stops at once and keeps a revoked row of the same name, which a signed-in session deletes as any revoked key. A key regenerating itself keeps its expiry, its parent and the keys it created. Regenerated by a session or by another key, the keys it created are revoked; by another key, that key becomes its parent, and a key cannot regenerate a key it descends from (`403`). A revoked or expired key answers `409`.

**Expiry and fixed fields.** `expires_days` is a whole number of days, 36500 at most; `null`, `0` or no field makes a key that never expires, and any other value answers `400`. `PATCH` changes the `name` only: `permissions`, `allowed_networks`, `expires_at` or `is_active` sent with another value than the key's answers `400`; create a new key instead.

**Source networks.** `allowed_networks` (optional, a list or a comma or line separated string of
IP addresses and CIDR networks, at most 100) limits the key to those sources; absent, `null` or `[]`, any
address. A blank text or a list of blank entries answers `400`. The address checked is the one UCM resolves for the request, after its trusted proxy hops.
From another address the key is refused with `403` (`This API key is not allowed from this address`)
and its `last_used_at` is not updated. An invalid entry answers `400`. A stored list UCM cannot read refuses the key from every address, and the system log says so. A key created by a limited API
key gets its networks when none is given, and `403` when one lies outside them; regenerating keeps
them, under the same rule when a limited API key regenerates another key. Every key in a listing carries `allowed_networks` (`[]` for any address). In HA, creating a key with networks answers `409` while a node with a fresh heartbeat runs a version older than 3.1, which would accept the key from any address; `details.nodes` names those nodes.

The first `DELETE` revokes a key that still works (kept for the audit history); a second one, or one on an expired key, deletes it; both revoke the keys that descend from it. Only a signed-in session deletes: a call authenticated by an API key, here or on `DELETE /api/v2/users/{user_id}/apikeys/{key_id}`, revokes and answers `403` on a revoked or expired key. Such a call renames (`PATCH`) or revokes itself, or, holding `write:apikeys`, another key of the account only when both the calling key and its owner still hold every scope of that key, as `regenerate` requires (`403` otherwise, a `*` key included when the owner has lost one of them); a session manages every key of its account.

An administrator (`write:users`) lists another user's keys and revokes a leaked or unused one, with the same revoke-then-delete rule, the keys that descend from it revoked with it. The secret is never returned. Each change is audited with the administrator, the account and the key. An API key cannot revoke or delete through them a key of its own account.
```http
GET    /api/v2/users/{id}/apikeys                      // the user's keys
DELETE /api/v2/users/{id}/apikeys/{key_id}             // revoke, then delete
```

**Scopes for a fleet console.** Three admin-only scopes let a key do what a console does without
`admin:system`: `read:instance` reads [the instance state](#instance-state), `write:backups` starts a
backup (`POST /api/v2/system/backup/create`) and follows its job, `write:updates` installs the update of the instance's channel
(`POST /api/v2/system/updates/install`) and follows an HA rolling update
(`GET /api/v2/system/updates/campaign`). Settings are read with `read:settings`. None of them reads,
downloads or restores an archive, nor changes a setting.

A key is sent as `X-API-Key: ucm_ak_...` or, equivalently, `Authorization: Bearer ucm_ak_...`. Both get the key's scopes and need no CSRF token; a key that fails is refused (401) even when a session cookie is present. A bearer token that does not start with `ucm_ak_` (an IdP token relayed by an authenticating proxy, for instance) is not taken for a key: it is ignored, gets no CSRF exemption, and the session cookie applies.

**Routes that name no permission.** A session reaches them as before; an API key reaches only what its scopes name:
- session only, whatever the key's scopes (`403`): `GET /api/v2/account/profile`, `GET` and `PUT /api/v2/account/preferences`, `GET /api/v2/account/sessions`, `POST /api/v2/auth/logout`, `GET /api/v2/mtls/certificates`, `GET /api/v2/mtls/available-certificates`, `GET /api/v2/webauthn/credentials`, `GET /api/v2/websocket/status`;
- a scope asked of keys only (`403` naming it otherwise), held on every CA or on some CAs only: `read:dashboard` for `GET /api/v2/stats/overview`, `/dashboard/stats`, `/dashboard/certificate-trend` and `/dashboard/system-status`; `read:audit` for `GET /api/v2/account/activity` and `/dashboard/activity`; one of `read:policies`, `write:certificates` or `write:csrs` for `GET /api/v2/policies/effective`; one of `read:certificates`, `write:certificates`, `read:csrs` or `write:csrs` for `POST /api/v2/tools/convert`, `/tools/decode-csr`, `/tools/decode-cert` and `/tools/match-keys`;
- open to any key, reference data: `GET /api/v2/export/password-policy`, `GET /api/v2/import/formats`, `GET /api/v2/system/compliance-profiles`.

`GET /api/v2/auth/verify` with a key answers what the key is: `authenticated`, `auth_method` (`api_key`), `user_id`, `user` (`id`, `username`, `role`, `custom_role_name`), `role`, `permissions`, `ca_scopes` and `api_key` (`id`, `name`, `expires_at`); never the account's e-mail, name, second factors, preferences or a CSRF token.

### WebAuthn Credentials

Security-key management for the signed-in account is served under `/api/v2/webauthn/`; see [WebAuthn](#webauthn). There is no `/api/v2/account/webauthn/` prefix.

### mTLS Certificates

Served under `/api/v2/mtls/` (not under `/account/`). Except for the two settings routes, every route here needs an interactive session (`403` otherwise). A user works on their own enrollments; an admin may act on another user's where noted.

```http
GET /api/v2/mtls/settings
```
Permission `read:settings`. Returns `enabled`, `required`, `trusted_ca_id` (a CA refid, or `null`) and `trusted_ca` (`refid`, `name`, `valid_to`, `has_private_key`, or `null`).

```http
PUT /api/v2/mtls/settings
Content-Type: application/json

{ "enabled": true, "required": false, "trusted_ca_id": "<CA refid>" }
```
Permission `admin:system`. Every field is optional; an empty body, or one that is not a JSON object, answers `400`. `enabled` and `required` are booleans, and `null` keeps the stored value; `trusted_ca_id` is a string. Another type answers `400`. `trusted_ca_id` left out keeps the stored CA; `null` or `""` clears it. A `trusted_ca_id` that names no CA answers `404` when it differs from the stored one, or comes with `enabled` as `true`. A change that leaves `required` and `enabled` true (the fields sent, the stored values otherwise) answers `400` unless the caller holds an enabled, unexpired, unrevoked enrolled certificate issued by the trusted CA (the one sent, else the stored one) or by a CA under it, no CA of that chain revoked or expired. A change that turns mTLS off closes every session a client certificate opened or unlocked, the caller's included, audited as `session_revoke`. The change reloads the TLS listener, in a container too (in HA mode a rolling restart is queued instead): the response carries `needs_restart`, `restart_message` and `listener_reload`, as for `POST /api/v2/system/https/apply`.

```http
GET /api/v2/mtls/certificates
```
Any signed-in user, session only. The caller's enrolled certificates, newest first; `has_private_key` tells whether UCM holds the key.

```http
POST /api/v2/mtls/certificates
Content-Type: application/json

{ "name": "My Laptop", "validity_days": 365, "organization": "UCM Users", "ca_id": 1, "password": "..." }
```
Permission `write:user_certificates`, session only. Issues a client certificate (CN `<username>@mtls`) from the configured mTLS CA and enrolls it. The body also carries the caller's `password` or, for an account without a local password, the `code` of its authenticator app (see Confirming it is you); without it `403`. `ca_id` (numeric id or refid) overrides the configured CA and then also requires `write:cas` (`403`). `400` when no mTLS CA is configured and none is given, when `validity_days` is outside the allowed range or `validity_seconds` is refused (see Issue Certificate), or when `organization` is not 1 to 64 letters, digits, spaces, dots or hyphens. Responds `201` with `id` (the enrollment id), `certificate_id`, `name`, `serial`, `certificate`, `private_key`, `created_at`, `expires_at`, `status`.

```http
DELETE /api/v2/mtls/certificates/{cert_id}
```
Session only. Removes an enrollment; `{cert_id}` is the enrollment id. `404` if unknown, `403` if it belongs to someone else and the caller is not an admin.

```http
GET /api/v2/mtls/certificates/{cert_id}/download?format=pem&include_chain=true&include_root=false
POST /api/v2/mtls/certificates/{cert_id}/download
Content-Type: application/json

{ "format": "pkcs12", "password": "at-least-8-chars", "include_chain": true, "include_root": false, "legacy": false }
```
Session only. `format` is `pem` (default) or `pkcs12` (also spelled `p12` or `pfx`, in any case); any other value answers `400`. A PEM download is the certificate alone; it adds the issuing chain (and the root with `include_root=true`) only when `include_chain` or `include_root` is sent in the request, and `include_chain=false` keeps the certificate alone. A PKCS12 carries the chain unless `include_chain` is `false`. An incomplete chain is told, and refused with `require_chain`, as under Export Certificate. PKCS12 is refused on the query-string form with `400` (the password must travel in a POST JSON body); it also needs a stored private key. Options are read as described under Export Certificate (where the options go). Options of this route: `format`, `include_chain`, `include_root`, `require_chain` (which asks for the chain in a PEM too) and, in a POST body, `password` and `legacy`. `legacy` selects the 3DES/SHA-1 profile. Returns the file as a download. `404` when the enrollment is not the caller's (admins may download any).

```http
POST /api/v2/mtls/enroll
Content-Type: application/json

{ "name": "Work laptop", "password": "..." }
```
Session only. Enrolls the client certificate presented with the request: the TLS handshake's, or one forwarded by a trusted proxy. The body also carries the caller's `password` or, for an account without a local password, the `code` of its authenticator app (see Confirming it is you); without it `403`. `400` when none is presented, it is expired, not yet valid, revoked, or its issuer is revoked or unknown; `409` when already enrolled.

```http
POST /api/v2/mtls/enroll-import
Content-Type: application/json

{ "pem": "-----BEGIN CERTIFICATE-----...", "name": "Work laptop", "user_id": 2, "password": "..." }
```
Session only. Imports a certificate issued by a CA of this server and enrolls it. The body also carries the caller's `password` or, for an account without a local password, the `code` of its authenticator app (see Confirming it is you); without it `403`. `pem` is the PEM text, base64 of it, or `BASE64:` followed by the base64 of a DER file (a `.cer` or `.crt`). It is required; `user_id` is honoured for admins only. `400` for unparsable data, an expired or revoked certificate, or a foreign issuer; `409` when already enrolled. Responds `201`.

```http
GET /api/v2/mtls/available-certificates
```
Any signed-in user, session only. User certificates (`usr_cert`, not revoked) that no account has enrolled. Non-admins see only the ones made for them.

```http
POST /api/v2/mtls/assign
Content-Type: application/json

{ "cert_id": 12, "name": "Work laptop", "user_id": 2, "password": "..." }
```
Session only. Enrolls an existing user certificate (`cert_id` is the certificate id, required). The body also carries the caller's `password` or, for an account without a local password, the `code` of its authenticator app (see Confirming it is you); without it `403`. `user_id` is honoured for admins only; a non-admin may assign only a certificate made for their account (`403`). `400` when the certificate is not a user certificate or is revoked, `404` when unknown, `409` when already enrolled. Responds `201`.

### Confirming it is you
A request that adds a credential able to sign in alone (a security key, an mTLS certificate) proves the account holder again: `password` for an account with a local password (`GET /api/v2/account/profile` reports `has_local_password`), else `code`, a current code of its authenticator app. A missing or wrong proof answers `403` with `details.reauth` set to `password` or `code`; an account with neither a local password nor an authenticator app gets `403` with `details.reauth` `none` and must set up the app first. Wrong passwords count towards the same lock as the other password checks of a session (`429` once locked), wrong codes towards the second factor's. A change of the account e-mail follows its own rule, `current_password` only for an account with a local password (see Profile and Update User).

### Preferences
```http
GET /api/v2/account/preferences
PUT /api/v2/account/preferences
Content-Type: application/json

{ "language": "fr", "theme_mode": "dark" }
```
Any authenticated user, for their own account. Without `theme_family` or `theme_mode` the account follows the instance theme for that value (see Instance Theme). `PUT` replaces the stored preferences with the object sent; keys the server does not know are dropped and the persisted object is returned. `sidebar_collapsed` (boolean) keeps the side menu folded to its icons, and `dashboard` holds the layout of the overview: `order`, `hidden` and `folded` (lists of card ids) and `queueShowAll` (boolean). `inspector` holds the detail panel: `position` (`right` or `bottom`), `height`, `width` and `width_set` (boolean): a `width` of 460 without it counts as never set. `pins`, the pinned pages of 3.0 to 3.12, is no longer a known key: it is dropped, whatever its value. `400` for a body that is not JSON, a `notifications_read` list that is not distinct item keys, or an invalid `inspector` value.

### Sessions

```http
# List active sessions
GET /api/v2/account/sessions

# Revoke specific session
DELETE /api/v2/account/sessions/{session_id}

# Revoke all sessions except current
POST /api/v2/account/sessions/revoke-all
```

### Activity

```http
GET /api/v2/account/activity?limit=50
```

---

## Certificate Authorities

### List CAs
```http
GET /api/v2/cas
GET /api/v2/cas?page=1&per_page=20
GET /api/v2/cas?for=write:certificates
GET /api/v2/cas?ca_tag=Production
```

Permission `read:cas`, held on every CA or on some (see [CA scope](#what-a-limited-account-gets)), and included on every CA in `write:cas`: the list holds the CAs the caller reads. With `for=<permission>` no permission is required: the list holds the CAs on which the caller holds that permission and only them (the CAs it may issue from with `for=write:certificates`, none when it holds it nowhere), and the caller acts on each with that permission even without `read:cas`; a CA it does not read through `read:cas` carries only `id`, `refid`, `descr`, `name`, `common_name`, `caref`, `parent_id`, `is_root`, `type`, `status`, `revoked`, `revoked_in_chain`, `on_hold`, `on_hold_in_chain`, `pending`, `offline`, `has_private_key`, `uses_hsm`, `issuance_hidden`, `valid_from`, `valid_to`, `issued`, `expires` and `expiry`. A `for` value that is not a permission a role may limit to CAs (`meta.scopable` of `GET /api/v2/rbac/permissions`) answers `400`: `read:audit`, `write:cas` and a wildcard (`read:*`) included. Each CA's certificate count is that of the certificates the caller reads: 0 for a CA outside its `read:certificates` scope.

`ca_tag`, repeatable, keeps the CAs whose effective tag is one of the values, whatever the case; an empty value (`ca_tag=`) keeps those without a tag, and a tag no CA carries gives an empty list. It narrows the list above, never widens it: with `for=`, a CA the caller does not read through `read:cas` is left out of every `ca_tag` filter, the empty one included, so the filter does not tell its tag. Each CA read carries `tag` (its own, or `null`), `effective_tag` (its own, else that of its nearest tagged ancestor, else `null`) and `tag_inherited` (`true` when an ancestor gives it; which one is not told). A tag sorts CAs in lists: no permission, certificate, CRL or issuance decision reads it (#499).

**Response:**
```json
{
  "data": [
    {
      "id": 1,
      "descr": "Root CA",
      "name": "Root CA",
      "common_name": "UCM Root CA",
      "type": "root",
      "serial": "...",
      "valid_from": "2025-01-01T00:00:00Z",
      "valid_to": "2035-01-01T00:00:00Z",
      "key_type": "RSA 4096",
      "key_size": 4096,
      "signature_algorithm": "sha256WithRSAEncryption",
      "certs": 42
    }
  ],
  "meta": { "page": 1, "per_page": 20, "total": 3 }
}
```

**Key fields** (CAs, certificates and CSRs): `key_type` (`"RSA 4096"`, `"EC secp384r1"`,
`"ML-DSA-65"`), `key_algorithm` (`"RSA"`, `"EC"`, `"ML-DSA-65"`), `key_size` (bits of an RSA key, `256`
or `448` for Ed25519 or Ed448; `0` for EC and `null` for a post-quantum key), `security_level` (NIST level
`2`, `3` or `5` for ML-DSA-44/65/87, `null` otherwise), `post_quantum` (boolean) and `verifiable` (`false`
for an SLH-DSA signature, which UCM reads but cannot check). An ML-DSA CA reports `signature_algorithm`
as its parameter set, e.g. `"ML-DSA-65"`, an EdDSA CA as `"Ed25519"` or `"Ed448"`. A certificate in a hybrid pair (RFC 9763) also
reports `related_certificate_id` (the other member) and `hybrid_role` (`"classical"` or `"pq"`);
both are `null` otherwise. The detail, the certificate lists, the signed CSR history and a CSR's detail give `related_certificate_id` as `null`
to an account that does not read the other member (it is on a CA outside its `read:certificates` scope).

### Create CA
```http
POST /api/v2/cas
Content-Type: application/json

{
  "commonName": "My Root CA",
  "organization": "My Company",
  "country": "US",
  "state": "California",
  "locality": "San Francisco",
  "keyAlgo": "RSA",
  "keySize": 4096,
  "validityYears": 10,
  "type": "root"
}
```

`validityYears` (default 10) and `validityDays` take any whole number from 1 that ends before
9999-12-31T23:59:59Z; `validityDays` sets a duration that is not a whole number of years and takes
precedence when both are sent. `no_expiry: true` (or `noExpiry`), without either, creates a root or
intermediate CA whose notAfter is 99991231235959Z (RFC 5280 4.1.2.5): refused (`400`) in the CA/Browser
Forum mode and under a parent CA that has an end. An intermediate CA never outlives its parent. A CA of type
`external` takes neither: its signer decides. An intermediate whose parent is deleted while it is
being created (the parent's tree deleted meanwhile) answers `409` (`The parent CA was deleted
meanwhile`) and nothing is created. So do a sub-CA imported under a parent deleted meanwhile
(`POST /api/v2/cas/import`, `POST /api/v2/import/execute`, `POST /api/v2/import/opnsense/import`),
a pending CA completed under a parent deleted meanwhile (`POST /api/v2/cas/{ca_id}/certificate`,
`POST /api/v2/certificates/import`), and `POST /api/v2/csrs/{csr_id}/sign` when the signing CA goes meanwhile (`The signing CA was
deleted meanwhile`).

An issuance judges its CA again when it stores the certificate: a CA taken offline, or revoked (it or a
CA above it), during the signature stores nothing and `POST /api/v2/csrs/{csr_id}/sign`,
`POST /api/v2/certificates`, `POST /api/v2/cas`, the user certificates, a renewal, a cross-signature and a
SCEP approval answer `409` with the reason. A CA above it that is offline refuses nothing. A CSR deleted
during its signature answers `409` too.

An intermediate CA is an issuance of its parent: when an approval policy holds the parent's issuances, nothing is
created and the answer is `200` with `approval_required: true`, `approval_id` and `request_type` `ca_creation` (see
[Certificate Policies & Approvals](#certificate-policies--approvals)). `approval_comment` goes with the request. A root
signs itself and is never held; an administrator is not held either.

`keyAlgo` is `RSA` (`keySize` 2048, 3072 or 4096), `ECDSA` or `EC` (`keySize` a curve:
`prime256v1`, `secp384r1`, `secp521r1`, or a Brainpool curve), `EdDSA` (`keySize` `Ed25519` or
`Ed448`) or `ML-DSA` (`keySize` 44, 65 or 87, required). A full label such as `RSA-3072`, `EC-P384`,
`Ed25519` or `ML-DSA-65` is also accepted,
and `keyType` is an alias of `keyAlgo`. An unknown `keyAlgo`, or a `keySize` that does not
belong to it, answers `400`. Without `keySize`, `RSA` gives RSA-2048, `ECDSA` P-256 and `EdDSA`
Ed25519; a request without any key field gets RSA-2048. An EdDSA CA key is generated in software
only (no HSM provider holds one), is refused in FIPS mode unless the loaded FIPS module approves
EdDSA (the `-fips` Docker image does) and signs without a separate digest,
like ML-DSA below. Web browsers (Chrome, Firefox, Safari), Windows (CryptoAPI/CNG) and SCEP clients
do not verify an Ed25519 or Ed448 signature on a certificate, so they reject anything such a CA issues,
whatever the leaf key: keep it for clients that do (OpenSSL, Go, Java 15 and later). SCEP refuses
any CA whose key is not RSA (EC, EdDSA and ML-DSA included) or is held by an HSM, XCEP refuses an
EdDSA CA, and an EdDSA CA cannot sign timestamps itself (it can issue the TSA signer). ML-DSA needs
OpenSSL 3.5 or later and is refused in FIPS mode unless the loaded FIPS module approves it (the
`-fips` Docker image does); `keyAlgo` generates it in software, and
an HSM-held ML-DSA key is chosen with `hsm_key_algorithm` on a provider that has it (see [HSM](#hsm)).
An ML-DSA key signs without a separate digest: a `digest` sent for it is ignored and named
in `meta.notices`. An intermediate under an ML-DSA parent likewise takes no digest; an
ML-DSA intermediate under an RSA or EC parent uses its parent's digest.

In HA mode, a CA on a SoftHSM or local smart card reader (OpenSC, YubiKey PIV) key (`hsm_key_id` of a key on such a provider, or a new key
through `hsm_provider_id`) answers `409` with code `ha_mode`, whatever the CA type.

An HSM key backs one authority: `hsm_key_id` of a key an X.509 or SSH CA already holds answers `409`, naming that CA.

A CA on an HSM key (`hsm_key_id`, or `hsm_provider_id` for a new key on the token), internal or `external`, requires `read:hsm` besides `write:cas`: `403` names the missing permission otherwise, before the key is looked up or generated.

Optional `namedUrls: true` gives the CA an immutable unique slug derived from
its name, used instead of the random id in CDP/AIA URL paths (both forms keep
resolving). Returned as `url_slug` (null when not opted in).

**For Intermediate CA:**
```json
{
  "commonName": "My Intermediate CA",
  "parentCAId": 1,
  "type": "intermediate",
  "validityDays": 1825,
  "keyAlgo": "RSA",
  "keySize": 4096
}
```

`parentCAId` is required for `type: intermediate`: without it the request answers `400` instead of creating a self-signed root. A `root` or `external` (CSR) CA takes none. `tag` is optional, under the rules of [Update CA](#update-ca).

### Get CA Details
```http
GET /api/v2/cas/{ca_id}
```

`on_hold` is true while the latest CRL of the CA's issuer lists its certificate as `certificateHold`: the CA then reads `revoked` true with status `Revoked` and cannot issue until a later CRL no longer lists it. `revoked_in_chain` is true when a CA above this one is revoked or on hold (false when this CA itself reads `revoked`); `on_hold_in_chain` tells that the cause is a hold, not a revocation (#494).

### Read a CA Certificate File (Prefill)
```http
POST /api/v2/cas/prefill
```

Body `{"pem": "-----BEGIN CERTIFICATE-----..."}`: one PEM certificate block and nothing else (a private key, a second certificate or text around the block is refused with `400`; at most 256 KB, else `413`). It answers what `GET /api/v2/cas/{ca_id}` answers for that certificate once imported, so the Create CA form prefills from a file as it does from a stored CA (#474). Nothing is stored. `id` and `refid` are null; `parent_id` and `caref` name the managed CA whose SKI is the file's AKI, else null; what describes a stored row (revocation, certificate counts, cross-certificates, previous certificates, the parent to confirm) is empty. Same right as `POST /api/v2/cas`: `write:cas` (an API key needs that scope).

### Update CA
```http
PATCH /api/v2/cas/{ca_id}
Content-Type: application/json

{
  "name": "Updated Name",
  "description": "Issues the VPN gateways",
  "tag": "Production"
}
```

`name` is the display name (`descr` and `name` in the CA object): trimmed, 1 to 255 characters,
no control character; an empty name answers `400`. `description` is free text of at most 1000
characters, line feed and tab kept; `""` or `null` clears it, and the CA object reads it back as
`description` (`""` when there is none). Neither touches the certificate, whose subject keeps
its Common Name. A refused field leaves the CA as it was, and the `ca_updated` audit entry names
the old and the new value of each.

`tag` is the CA's own tag, at most 64 characters: trimmed, inner spaces reduced to one, no control
character; `""` or `null` removes it, and the CA then reads its nearest tagged ancestor's as
`effective_tag`. A tag another CA already carries under another case is stored in that spelling.
It follows the same audit and refusal rules.

`issuanceHidden` (`true` or `false`, nothing else) keeps the CA out of the CA lists of the manual
issuance forms (Issue Certificate, Sign CSR, bulk CSR signing, user mTLS certificates, TSA signing
certificate), behind a
"show hidden CAs" link. It is presentation only: the CA still signs whatever it is asked to. The
CA object reads it back as `issuance_hidden`, and the change is audited.

`enforceUniqueSubject` (`true` or `false`) makes the CA refuse a certificate whose subject a
certificate of another entity already carries under it, whatever its status (RFC 5280 §4.1.2.6,
see the user guide for what makes the same entity). The CA object reads it back as
`enforce_unique_subject`, and the change is audited. The answer that turns it on carries
`shared_subjects`, the number of subjects certificates of the CA already carry for more than one
entity (rows joined by a shared key, lineage, recorded identity or SID being one entity), and
`shared_subject_examples`, the first 20 of them in issuance order:
`[{"subject": "CN=…", "serial_numbers": ["…", "…"]}]`. Those certificates stay. A renewal of any
of them (in place, automatic or by a protocol) is refused as it is; only a manual issuance or a
CSR signing of such a subject goes through, with the override below.

`shortLivedRevocation` (`true` or `false`, also `short_lived_revocation`) keeps CRL Distribution
Points and the OCSP pointer on the CA's end-entity certificates of 7 days or less, which otherwise
carry noRevAvail (RFC 9608, see Issue Certificate). The CA object reads it back as
`short_lived_revocation`: `true` on every CA that existed before 3.7, `false` on a CA created since.
It binds the certificates signed from then on, and the change is audited.

`cabfMode` (`true` or `false`, also `cabf_mode`) puts the CA in CA/Browser Forum mode: every
certificate its key signs from then on, on every path (form, CSR signing, ACME, EST, SCEP,
WSTEP, renewals, approvals), is checked against the TLS Baseline Requirements 2.3.2 and linted
with pkilint before the key signs; a certificate that breaks a requirement is not signed (see
CA/Browser Forum refusals below). Turning it on runs the preflight of
`GET /api/v2/cas/{ca_id}/cabf-preflight` on the CA as the request leaves it: a blocker answers
`409` with `details.findings` and changes nothing. Turning it off is refused (`409`) on a TLS
subordinate whose parent is in the mode (BR 1.1). `cabfValidationType` (`dv`, `ov`, `iv`, `ev`;
`null` or `""` clears it outside the mode, and sets it back to `dv` in the mode) is the CA/Browser
Forum type of the CA, `dv` when the mode is turned on without one. The CA object reads back `cabf_mode`, `cabf_validation_type` and `cabf_enabled_at`
(when the mode was turned on, `null` when off); each change is audited (`cabf_mode off -> on`).
`POST /api/v2/cas` takes the same two fields: a root created with `cabfMode: true` has its own
certificate checked the same way (a refusal creates nothing); a subordinate of a CA in the mode
is in it unless its certificate excludes serverAuth, and `cabfMode: false` is then refused;
`cabfMode: true` under a parent outside the mode is refused (`400`): create the subordinate,
then turn the mode on. While a running node of the cluster is older than 3.7, turning the mode
on or creating a CA in it is refused.

### CA/Browser Forum Preflight
```http
GET /api/v2/cas/{ca_id}/cabf-preflight
```

Read-only (`read:cas`), answers what turning the mode on would meet:

```json
{
  "ca_id": 3, "cabf_mode": false, "br_version": "2.3.2", "can_enable": false,
  "findings": [
    {"severity": "blocker", "section": "7.1.2.11.2", "code": "cabf.cdp_not_http",
     "message": "CRL distribution point https://pki.example.com/ca.crl is not http",
     "params": {"url": "https://pki.example.com/ca.crl"}},
    {"severity": "warning", "section": "1.1", "code": "cabf.operator_duties", "message": "..."}
  ]
}
```

Blockers: a CA key other than RSA of 2048 bits or more in whole bytes or ECDSA P-256, P-384,
P-521, or a weak one as below (`cabf.ca_key_*`); a CA certificate without SKI, excluding serverAuth
(`cabf.non_tls_ca`), or whose pkilint finds an ERROR at its profile (root or TLS subordinate);
a CRL distribution point, OCSP or caIssuers URL not in http, a CPS URI not in http or https;
automatic CRL regeneration off (`cabf.crl_not_published`, BR 4.9.7: while the mode is on,
`cdp_enabled: false` and `POST /api/v2/crl/{id}/auto-regen` with `enabled: false` answer `409`,
unless the same update turns the mode off); a running node older than 3.7
(`cabf.cluster_node_version`); no CAA issuer domain name configured,
neither `acme_caa_identifiers` nor `acme_public_vhost` (`cabf.caa_identity_missing`, BR 4.2.2.1:
the mode never takes the Host a request names for the CA's own name, and refuses every TLS
certificate, ACME included, while none is configured; outside the mode ACME still falls back to the
request's host); Debian weak key lists that are not
in the data directory and cannot be downloaded or read from the files an administrator dropped
there (`cabf.weak_key_list_unavailable`, its message says what to do). The preflight and the
activation fetch the lists when they are missing, and so does `POST /api/v2/cas` for a CA created
in the mode (a `400` problem with that code otherwise). Warnings: the linter's warnings on
the CA certificate, a parent outside the mode (`cabf.parent_not_in_mode`), and
`cabf.operator_duties`, always present: the mode makes certificates conform to the profiles, it
does not make the CA auditable or publicly trusted (domain and identity validation outside ACME,
audits, CP and CPS stay the operator's). Information: the subordinates not in the mode, which
turning it on does not switch.

The preflight also lists what issues from the CA: ACME (`cabf.bound_acme`, and each profile's
duration, `cabf.bound_acme_profile`), EST (`cabf.bound_est`: `/serverkeygen` is refused in the
mode; `cabf.bound_est_validity`), SCEP (`cabf.bound_scep`), Windows enrollment profiles
(`cabf.bound_wstep`, refused in the mode) and the TSA or mTLS settings (refused in the mode); a
duration beyond the SHOULD of BR 6.3.2 is a warning. `issued_before_activation` counts the CA's
active certificates (issued before `cabf_enabled_at` when the mode is on) that pkilint refuses:
`{"active", "checked", "nonconform", "nonconform_ids", "truncated"}`, the 200 newest checked. The
mode changes none of them.

**CA/Browser Forum refusals.** A certificate a CA in the mode refuses answers `400` with
`type` `urn:ucm:problem:cabf-refused` and `details` `{"br_version": "2.3.2", "violations":
[{"section", "code", "message"}]}`, one entry per requirement broken (the code is UCM's
`cabf.*` or pkilint's). A code of UCM may add `params`, the values its English message names
(a name, a URL, a duration), and a `variant` among them when one code has several wordings; a
finding of the preflight has them too. Nothing is signed or stored. A certificate other than a TLS server one
(client only, S/MIME, code signing, time stamping, no EKU) is refused (BR 7.1.2), and so is a
TLS server certificate for a key UCM generated, the issue form's included (BR 6.1.1.3): send a
CSR. Weak keys are refused in the CSR, in the certificate and as the CA's own key (then on each
certificate it would sign): an RSA exponent that is even or below 3 (`cabf.key_rsa_exponent`, BR
6.1.6); a modulus with a factor below 752 or a perfect power (`cabf.key_rsa_modulus_factorable`);
a Debian weak key of github.com/cabforum/Debian-weak-keys, RSA-2048, 3072, 4096, 8192 and P-256,
P-384, P-521, whatever the RSA exponent (`cabf.key_debian_weak`); a subscriber RSA key of 8192
bits or less of another size, which those lists cannot clear (`cabf.key_debian_unchecked_size`);
the ROCA fingerprint (`cabf.key_roca`); primes Fermat's method finds within 100 rounds
(`cabf.key_close_primes`), all BR 6.1.1.3. The CA's key carries `cabf.ca_key_*` codes instead.
Lists that cannot be read or downloaded on the node refuse every key (`cabf.weak_key_list_unavailable`).
A finding the Baseline Requirements only advise against (a SHOULD NOT, such as a subscriber
SKI) comes back in `meta.notices` of `POST /api/v2/csrs/{id}/sign`.

Under a CA in the mode, UCM also builds what the profile requires: the reserved policy OID of the
template, else the CA's `cabf_validation_type`, with or without a CPS URI; no subscriber SKI;
`digitalSignature` alone for an RSA key unless the template or CSR asks for more; CRL and OCSP
pointers kept on a certificate of 7 days or less, never noRevAvail. A duration from a template, a
profile or a setting is capped at 199 days (99 from 2027-03-15, 46 from 2029-03-15) with a notice;
one the requester asked (`validity_days` or `validity_seconds` of the CSR signing or renewal
routes, an ACME `notAfter`) is refused beyond 200 days (100, 47). Saving an EST validity beyond
that maximum is refused (`400`) while the default EST CA is in the mode, and an ACME profile while
the default ACME CA or the CA of an ACME domain is.
The CA's key also refuses: a key revoked as compromised (BR 6.1.1.3), a key UCM generated (a
certificate, an approved request or a CSR created in UCM, a CA or HSM key, a re-key or renewal with a
new key, EST `/serverkeygen` and its key generator, the ACME client's certificate and account keys,
an ACME account created in UCM, a Microsoft CA renewal with a new key, a TSA signer, the HTTPS
key UCM generates itself (a regeneration, a first start by the application; the key an installer
writes with `openssl`, `docker/entrypoint.sh` or `native-setup.sh`, is not recorded), SSH CA, SSH
certificate and deploy target keys), whatever row held it
since and whatever path sends it; a private key imported or uploaded is the subscriber's own and is
not refused, except a key UCM already held when upgrading to 3.7, whose origin was not recorded and
is presumed generated (`generated_keys.origin` `presumed`, said in the refusal); a dNSName whose CAA records do not name the CA, a CAA lookup that fails included (BR 4.2.2.1), an onion name, an extension outside the subscriber
profile (custom, Microsoft template or SID, RFC 9763, noRevAvail), a subscriber `notBefore` more
than 48 hours from the signature; a root signs only CA and OCSP responder certificates, and only
from an operator's session, never an API key, a protocol or the scheduler (BR 4.3.1.1, 6.1.7).
A subordinate created under a CA in the mode gets serverAuth and anyPolicy by default; a CA out of
the mode cannot be cross-certified by one in it (BR 7.1.2.2). ACME refuses at newOrder an
identifier the mode refuses (`rejectedIdentifier`, one subproblem each), a `notBefore` beyond 48
hours or a `notAfter` beyond the maximum (`malformed`); at finalize a CAA refusal is `caa`, a
failure of the server (linter, weak key lists, an older node) `serverInternal`, and anything else,
a refused key included, `badCSR`, the order staying ready for another CSR (RFC 8555 §7.4). EST
answers a refusal `400` with the requirement.

**Revocation under a CA in the mode.** No certificate is put on hold (`cabf.certificate_hold`),
and a reason outside BR 7.2.2 is refused (`cabf.revocation_reason`). A subscriber certificate may
be revoked without reason; a CA certificate (`POST /api/v2/cas/{id}/revoke`, a cross-certificate)
may not, and its reason is published on the CRL and answered by OCSP
(`cabf.revocation_reason_required`, BR 7.2.2, 7.3). No entry carries invalidityDate: the compromise
date given with keyCompromise or cACompromise becomes its revocationDate (BR 7.2.2). OCSP never answers a certificate suspended: one left on hold by a
restore is answered revoked without reason, and its CRL is refused until the hold becomes final or
is lifted, listed in the work queue as `crl_refused` (BR 4.9.13). A root's CRL is an ARL (12 months, cACompromise
allowed) only while no subscriber certificate it issued is still valid and unrevoked; until then it
is a CRL of 10 days at most, published every 4 days, and the preflight counts those certificates
(`cabf.root_subscriber_certificates`, warning, BR 7.2). A CRL cadence
(`publish_interval_hours`) above 94 hours is refused (`cabf.crl_publish_interval`), an ARL root's
included, leaving a margin under the 4 days of BR 4.9.7; a CA in the mode publishes every 72 hours
without one, and a row restored above 94 hours publishes every 94 hours. The entry of a CA certificate keeps
cACompromise on its root's CRL of 10 days too. Subscriber certificates under any record of the
root's key count.

With the option on, `POST /api/v2/certificates` and `POST /api/v2/csrs/{id}/sign` answer `409`
when the subject is taken, with `details` `{"subject", "serial_number", "override_field":
"override_unique_subject"}`. Sending the request again with `"override_unique_subject": true`
(`write:certificates`) attests that this certificate is for the same entity as the one that
already carries this subject. When a single entity carries it, the new certificate is recorded
as that entity's, as a renewal would be, and the existing and the new certificates renew
afterwards without the override; when several do, the subject stays shared (see the user
guide). Either way the issuance writes a `certificate.subject_override` audit entry naming the
operator, the subject, the new certificate and the certificate whose entity it joins, or the
number of entities sharing the subject. A renewal refused for the same reason answers `409` and
has no override.

### Confirm a Parent Whose Signature Cannot Be Verified
```http
POST /api/v2/cas/{ca_id}/parent-confirmation
Content-Type: application/json

{
  "parent_id": 12,
  "confirm": true
}
```

A CA is linked to a parent on its own only when the parent's key verifies its signature. When
the parent's key or signature algorithm cannot be checked here (SLH-DSA, GOST), the CA is left
without a parent and its object carries `parent_candidate` (`id`, `name`, `algorithm`, `reason`:
`signature not verifiable here: <algorithm>`); `GET /api/v2/cas/{ca_id}` and the import responses
fill it, the list returns `null`. The candidate is a stored CA whose subject is the CA's issuer
(RFC 5280 name comparison) and whose SKI is the CA's AKI when both are present, the self-signed
record first.

The route needs `write:cas`, which includes `read:cas` on every CA, and `"confirm": true` (the
boolean, 400 otherwise); a parent id that does not exist answers `404` `Parent CA not found`. It checks again
that the CA has no parent, that `parent_id` is the candidate and that the signature still cannot
be checked, and answers 409 with the reason otherwise: a parent whose key does not verify the
signature is refused even confirmed, and one whose key verifies needs no confirmation. On success
it sets the parent, records `parent_confirmed_by` and `parent_confirmed_at`, writes the audit
entry `ca_parent_confirmed` and returns the CA.

```http
DELETE /api/v2/cas/{ca_id}/parent-confirmation
Content-Type: application/json

{ "confirm": true }
```

Withdraws a parent confirmed by hand (409 for any other link), audited as `ca_parent_unconfirmed`;
the CA is left without a parent and carries its `parent_candidate` again.

When the certificate of a CA changes (`POST /api/v2/cas/import`, `POST /api/v2/certificates/import`,
the certificate upload of a pending or renewing CA, `POST /api/v2/cas/{ca_id}/restore-primary`), the
CA takes the stored CA whose subject is the issuer name and whose key verifies the new certificate.
When none does, a parent linked without a confirmation stays unless the chain repair would drop it
(its subject is not the issuer name, or the key the authority key identifier names disproves the
signature), audited as `ca_parent_unlinked` when dropped; a revoked CA keeps its parent while the
certificate keeps its serial number.

`POST /api/v2/import/execute` (smart import) and `POST /api/v2/import/opnsense/import`
list such CAs in `unverifiable_parents`: `ca_id`, `ca_name`, `candidate`
(`id`, `name`), `algorithm` and `reason`. `POST /api/v2/cas/import` and
`POST /api/v2/certificates/import` return the CA object with its `parent_candidate`.

The proposed parent is named only within the caller's `read:cas` scope: for a parent outside it,
`GET /api/v2/cas/{ca_id}` gives `parent_candidate: null`. The routes that install a certificate on
a CA, import CAs or confirm a parent need `write:cas`, which includes `read:cas` on every CA: their
answers always name it. The `ca.created` and `ca.updated` webhooks and the audit entries always name it.

### Delete CA
```http
DELETE /api/v2/cas/{ca_id}
```

Answers `204`, or `409` with the reason while the CA is still in use: intermediate CAs or certificates under it, SCEP or Windows enrollment profiles, ACME domains, issuance policies, CRL deployments, or a setting that names it (the default SCEP, ACME issuing or EST CA, the TSA CA, the trusted mTLS CA, an EST label), or, while it holds certificates or revocation records, another record of its subject and key that stays and publishes its revocations (it signs for the key, or UCM serves its external CRL): deleting the CA would drop them from that CRL. The message says where to change it, and names the EST labels only for a caller with `read:est` (their number otherwise); the CA is deleted once nothing names it. The mTLS enrollments of the certificates it signed (found by signature, else by the issuer name an enrollment without a certificate recorded), disabled ones included, are removed with it, each audited as `mtls_cert_delete`, and the sessions they opened end.

The final revocations of unexpired certificates the CA made outlive it (RFC 5280 §3.3): they are kept for its name and key, as its CRL number is, and a CA imported or restored later with the same name and key takes them back in its register, so its next CRL lists them and OCSP answers `revoked`. A suspension goes with the CA. When another record of its name and key stays, it takes them at once.

```http
GET /api/v2/cas/kept-revocations?ids=1,2
```

Needs `delete:cas`. Returns `kept_revocations`, how many revocations deleting these CAs (100 at most) would keep; changes nothing. `400` when `ids` is not a list of numbers.

### Delete CA with what it issued
```http
GET /api/v2/cas/{ca_id}/delete-tree
POST /api/v2/cas/{ca_id}/delete-tree
Content-Type: application/json

{ "confirm": "Example Root CA" }
```

Deletes the CA, every sub-CA below it and every certificate these CAs issued, in one transaction: all of them or nothing (#490). The caller needs `delete:cas` and `delete:certificates`, and `delete:certificates` must cover every CA of the tree when it is limited to some CAs. `confirm` must be the CA's name (`name` of the preview); certificates still valid are deleted without being revoked, except those of a CA in CA/Browser Forum mode, revoked first (below), and the CRL and OCSP responder of every deleted CA stop. The files of the CAs and certificates are removed after the commit; a key held in an HSM is never destroyed, as for a single CA.

`GET` changes nothing and returns `id`, `name`, `cas` (the CA included), `sub_cas`, `certificates`, `cabf_to_revoke` (the certificates still valid of CAs of the tree in CA/Browser Forum mode and not revoked yet, by their row or by the revocation record of their serial, or only suspended, which `POST` revokes first, a suspended one for good), `kept_revocations` (the final revocations of unexpired certificates kept for the return of these CAs, those of `cabf_to_revoke` included, see above), `mtls_enrolments` (the mTLS enrollments withdrawn with them, as for a single CA), `includes_own_enrolment` (one of them is the caller's), `mtls_accounts` (their usernames, only for a caller with `read:users`), `blockers` and `can_delete`. `POST` takes `confirm` and an optional `revocation_reason` for those revocations (`keyCompromise`, `affiliationChanged`, `superseded`, `cessationOfOperation` or `privilegeWithdrawn`, BR 7.2.2; default `cessationOfOperation`). Each one is an ordinary revocation (`cert_revoked` audit entry, webhook, CRL), committed before the deletion and made in the caller's name: `write:certificates` must cover each CA whose certificates are revoked, and for a caller who is not an administrator, an active policy that requires approval to revoke one of them refuses the whole, every certificate being weighed before the first revocation. A pending revocation request of one of them stays open through its revocation and is closed as rejected (`Certificate deleted`) with the deletion, its row kept. One whose revocation was committed and whose follow-up (CRL, OCSP cache, sessions) then failed counts as revoked. `POST` answers `200` with `data.deleted` (`cas`, `sub_cas`, `certificates`, `mtls_enrolments`, `revoked`), `400` when `confirm` does not match or `revocation_reason` is not one of these, `404` for an unknown CA, or `409` with `details.blockers`: each one has `ca_id`, `ca_name`, `reason` (`binding`, `out_of_scope` for a CA outside the caller's scope, `revoke_out_of_scope` for a CA whose certificates to revoke first `write:certificates` does not cover, `approval` for a revocation policy holding them (`count` certificates, the policies in `names` for a caller with `read:policies`: request their revocation through the approval workflow, then delete), `policy_error` in the preview when the policies could not be evaluated, or `too_large` with `max_certificates` for a tree holding more than 2,000 certificates: delete its sub-CAs one by one first) and `message`, and `count` says how many bindings are in the way; `names` lists the SCEP profiles, Windows enrollment profiles, ACME domains, issuance policies or EST labels in the way only for a caller who reads them (`read:scep`, `read:xcep`, `read:acme`, `read:policies`, `read:est`), and is empty otherwise. Every blocker of `DELETE /api/v2/cas/{ca_id}` applies to each CA of the tree, except its sub-CAs and certificates, and a same-key record inside the tree. Each CA and certificate deleted has its own audit entry (`ca_deleted`, `cert_deleted`), and the whole one more, `ca_tree_deleted`. `409` without `details` means nothing was deleted and the request may be sent again: a CA of the tree was deleted meanwhile (`A CA of the tree was deleted meanwhile. Try again.`), the tree changed while it was being deleted (a sub-CA appeared under it, or PostgreSQL aborted a deadlock with another writer: `The tree changed while it was being deleted: nothing was deleted. Try again.`), or the deletion was still staging after a third of the worker timeout (`UCM_WORKER_TIMEOUT`), which answers to delete the sub-CAs one by one first. `500` (`Failed to delete the CA with what it issued: nothing was deleted`) means the database refused it and rolled the whole back, audited as a failed `ca_tree_deleted`; `500` (`The revocation of a certificate failed: nothing was deleted.`) means a revocation failed before it was committed, and the deletion did not start; `500` (`The revocation policies could not be evaluated: nothing was revoked or deleted.`) means nothing was revoked. When certificates were revoked first and the deletion is then refused or fails, the message says so and `details.revoked` gives their number: they stay revoked. Revoking takes at most a third of the worker timeout too: past it the answer is `409`, and the same request sent again goes on with the certificates left.

### List CA Certificates
```http
GET /api/v2/cas/{ca_id}/certificates
GET /api/v2/cas/{ca_id}/certificates?status=active&page=1&per_page=50
```

### Export CA
```http
GET /api/v2/cas/{ca_id}/export?format=pem
GET /api/v2/cas/{ca_id}/export?format=der
POST /api/v2/cas/{ca_id}/export

# Chain through a cross-certificate (POST accepts the same field in its JSON body)
GET /api/v2/cas/{ca_id}/export?format=pem&include_chain=true&chain_variant=cross:4
```

`POST` takes `format`, `include_key`, `include_chain`, `password` (required for the PKCS12, PFX and JKS formats; with `format=pem` and `include_key` or with `key`, it encrypts the key as PKCS#8) and `legacy` in a JSON body. `chain_variant` is `auto` (default: the chain UCM serves), `primary` (the self-signed root)
or `cross:<id>`; any other value, or one that is not part of the chain of this CA, answers 400.

Options are read as described under Export Certificate (where the options go). Options of this route: `format` (`pem` by default, `der`, `pkcs7`, `p7b`, `key`, `pkcs12`, `pfx`, `jks`), `include_key`, `include_chain`, `require_chain`, `password`, `legacy`, `chain_variant`. The chain goes on with the CAs and the trust store certificates UCM knows; what it lacks is told as described there (an incomplete chain is told), always as `upper`. A GET that asks for a private key (`include_key=true`, `format=key`, `pkcs12`, `pfx`, `jks`) answers `400`.

`include_key` with a format that carries no key (`der`, `p7b`, `pkcs7`) answers `400`. A `password` that is not a string, or outside the rule (8 to 256 characters, at most 1023 bytes in UTF-8), answers `400` whatever the format; a valid one is ignored when the output carries no private key (`der`, `p7b`, `pkcs7`, `pem` without `include_key`). The key of an offline CA kept under its offline password is exported as stored, already encrypted under that password, by its `pem` (with `include_key`) or `key` export without a `password`; with a `password`, or as `pkcs12`, `pfx` or `jks`, it answers `409`, as does any key export of an HSM-backed CA, once the password has passed the rule. A key export is audited as `private_key_exported`, `password-protected` (an offline CA's key included) or `unencrypted`. `legacy` applies to `pkcs12` and `pfx` only and is ignored for the other formats: a JKS keeps its own format, the Sun key protector for the key entry and a SHA-1 integrity digest, whatever `legacy` says.

### Export All CAs
```http
GET /api/v2/cas/export
GET /api/v2/cas/export?chain_variant=all
POST /api/v2/cas/export
```

`chain_variant` adds cross-certificates after each CA certificate: `primary` (default) adds none,
`auto` the served ones, `all` every attached one, `cross:<id>` that one.

An unreadable CA certificate (or cross-certificate, named `cross:<id>`) is skipped, logged, and named in `X-Skipped-CAs` (the first 100) with the total in `X-Skipped-CAs-Count`; the others are exported. When none is readable the answer is `404` in both PEM and P7B, with `details.skipped` (the first 100) and `details.skipped_count` (the total).

### Bulk Delete CAs
```http
POST /api/v2/cas/bulk/delete
Content-Type: application/json

{
  "ids": [1, 2, 3]
}
```

**Response:**
```json
{
  "data": {
    "success": [1, 2],
    "failed": [{"id": 3, "error": "default ACME issuing CA"}]
  }
}
```

Each CA is judged as `DELETE /api/v2/cas/{ca_id}` judges it; a refused one is listed in `failed` with the short reason and the others are still deleted.

### Bulk Export CAs
```http
POST /api/v2/cas/bulk/export
Content-Type: application/json

{
  "ids": [1, 2, 3]
}
```

Returns the selected CA certificates as `format` `pem` (default) or `p7b`. `ids` holds at most 10,000. `X-Exported-Count` holds the number of certificates in the file: unknown ids and unreadable ones are not counted.

An unreadable CA certificate (or cross-certificate, named `cross:<id>`) is skipped, logged, and named in `X-Skipped-CAs` (the first 100) with the total in `X-Skipped-CAs-Count`; the others are exported. When none is readable the answer is `404` in both PEM and P7B, with `details.skipped` (the first 100) and `details.skipped_count` (the total).

### Cross-certificates

A cross-certificate carries a CA's subject and public key under another issuer. It is stored beside
the CA's own certificate, which is never replaced. At most one per CA is *served* (placed in the
default chain); a revoked, expired or not yet valid one, one of a revoked or held CA, or one whose key is recorded as
[compromised](#compromised-keys) (`key_compromised` is then `true`), is kept and exportable alone but
never served, and `servable` is then `false`. Asking for the chain through a revoked one, one of a revoked CA or one of a compromised key
answers `400`. Each entry of the list also carries `issuer_held`: whether UCM holds the CA that issued it, so can revoke it.
Reading needs `read:cas`, everything else `write:cas`. Refusals carry `details.code`.

```http
GET    /api/v2/cas/{ca_id}/cross-certificates
POST   /api/v2/cas/{ca_id}/cross-certificates
GET    /api/v2/cas/{ca_id}/cross-certificates/{xid}
PATCH  /api/v2/cas/{ca_id}/cross-certificates/{xid}
DELETE /api/v2/cas/{ca_id}/cross-certificates/{xid}
POST   /api/v2/cas/{ca_id}/cross-certificates/{xid}/revoke
GET    /api/v2/cas/{ca_id}/cross-certificates/{xid}/export?format=pem|der
GET    /api/v2/cas/{ca_id}/chain-variants
GET    /api/v2/cas/{ca_id}/chain-usage
POST   /api/v2/cas/{ca_id}/cross-sign
```

**Attach** (`201`; `warnings` lists NameConstraints or PolicyConstraints the certificate carries):
```json
{"certificate": "-----BEGIN CERTIFICATE-----...", "served": false}
```
`409`, problem type `urn:ucm:problem:compromised-key` and `details.code` `ca_key_compromised`, when the key is
recorded as [compromised](#compromised-keys), unless the certificate arrives revoked by its issuer or UCM can
revoke it: it has not expired, and UCM signs the CRL or the OCSP answers of its issuer (it holds the key of that CA, or the CA is
offline). It is then attached (`201`) with a warning that asks to revoke it, and not served whatever `served` says.

**Serve or stop serving** (`PATCH`): `{"served": true}`. Serving another one of the same CA un-serves the first.
`409` for one that is not `servable`, with the problem type and code above when its key is compromised.

**Revoke** (`POST .../revoke`): `{"reason": "superseded", "invalidity_date": "2026-10-01T00:00:00Z"}`.
The serial is published on the issuer's CRL and OCSP; the CA it certifies is not revoked.
A revocation under an approval policy answers with the approval request instead.
A cross-certificate revoked without a reason its issuer's CRL would publish in the CA/Browser Forum mode
is given the `reason` sent, one the mode accepts, its revocation date unchanged, under the same approval
policies; the issuer's preflight blocks the mode until then (`cabf.cross_revocation_reason_missing`).
`409` for any other cross-certificate already revoked. `DELETE` only detaches it: relying parties accept a
cross-certificate that was not revoked until it expires. A CRL uploaded for its issuer that lists it for good marks it
revoked, and one attached afterwards arrives revoked.

**Chain variants** (`GET .../chain-variants`): the chains the CA can present, `primary` and one per
cross-certificate on its path. Each entry has `id` (`primary` or `cross:<id>`), `ca_id`, `ca_name`,
`cross_certificate_id`, `issuer`, `valid_to`, `served`, `servable`, `default` (what a plain export of this CA returns) and `chain_gap` (what the chain of that variant lacks, `null` when complete: see Export Certificate).

**Chain usage** (`GET .../chain-usage`, needs `read:cas` and `read:certificates`): what still chains to the CA, to tell when
it can be retired. A chain depends on the CA when one of its links is a CA of its subtree (records of the same key included), or a
cross-certificate of such a CA or issued by one (the issuer is resolved by signature when `issuer_caref` is empty or dangling).
`issued`: unrevoked, unexpired, unarchived certificates issued by the CA or a CA below it, those with no `caref` included
(their issuer is found as an export does: AKI, then signature). A leaf issued directly by a root is counted there; its binding is not
counted under `deployments` unless the root is pushed (`include_root`). `via_cross`: the others whose default chain
goes through a servable cross-certificate that depends on the CA. `via_cross.cross_certificates` always lists the cross-certificates
issued by the CA, its subtree or a record of its key (`id`, `ca_id`, `ca_name`, `served`, `servable`), even when no certificate
uses them: a servable one can still be served, pinned or offered as an ACME alternate chain. `deployments`: enabled bindings with a
non-empty full chain path whose pushed chain depends on the CA. `subordinate_cas`: the active (unrevoked, unexpired) CAs below the
CA, its records of the same key left out; a CA that still has some is not ready to retire even with no certificate left.
`crl_deployments`: enabled CRL bindings on the CA, its records of the same key or a CA below it. Without `read:deploy`, `deployments.count`
and `crl_deployments.count` are returned but `items` is empty. Each section has `count`, `items` (at most 100; certificates, CAs and bindings soonest expiry first
with no expiry last, CRL bindings and `cross_certificates` by id) and `truncated`; `note` says UCM only sees what it issues and delivers. Items are certificates (`id`, `name`, `cn`,
`ca`, `ca_refid`, `valid_to`), CAs (`id`, `name`, `valid_to`), bindings (`id`, `target_id`, `target`, `certificate_id`, `certificate`,
`variant`) or CRL bindings (`id`, `target_id`, `target`, `ca_id`, `ca_name`, `crl_path`). An intermediate CA with no `caref` (not
linked to its parent yet) is not seen below the parent, so its certificates can read as zero until the hourly backfill links it.

**Cross-sign from UCM** (`POST /api/v2/cas/{issuer_id}/cross-sign`, `201`): signs the key of another
CA held in UCM with this one and stores the result on the subject CA.
```json
{"subject_ca_id": 5, "validity_days": 1825, "path_length": 0}
```
`validity_days` (default 1825, ending before 9999-12-31T23:59:59Z) and `path_length` are optional. An issuer in CA/Browser Forum mode
refuses a subject outside it (`400`, `cabf.cross_subject_not_in_mode`); the refusal names the subject in
`params.ca`. When an approval policy holds the issuer's issuances, nothing is signed and the answer is `200` with
`approval_required: true`, `approval_id` and `request_type` `cross_signing`; `approval_comment` goes with the request.

**Findings and repairs** for records damaged before cross-certificates were modelled. Nothing runs by itself:
```http
GET  /api/v2/cas/cross-findings
POST /api/v2/cas/{ca_id}/convert-to-cross      # write:cas and delete:cas
POST /api/v2/cas/{ca_id}/restore-primary       # {"certificate": "<self-signed PEM>"}
```
`cross-findings` returns `{"findings": [...], "note": "..."}` with `kind` `shadowed_root` (a record whose
subject and key match a held self-signed root; action `convert_to_cross`) or `same_key_distinct_certs`
(action `restore_primary` when no self-signed record exists). `convert-to-cross` moves the record's child CAs,
issued certificates and settings to the root and deletes the duplicate; `restore-primary` puts a
self-signed certificate back and keeps the replaced one as a cross-certificate. `restore-primary` answers
`409` with `details.code` `not_restorable` (the record holds no certificate to replace, or a self-signed one), `root_held`
(another record holds that self-signed root), `key_unverifiable` (the stored or HSM key cannot be checked
against the certificate), `later_certificate_held` or `ca_deleted` (the CA was deleted during the operation). `convert-to-cross` reads the record and its root under their row locks and answers `409` with `details.code` `ca_deleted` or `changed` when one was deleted or another root took its place meanwhile: nothing is changed and the request may be sent again.
A self-signed root that was
overwritten or deleted only comes back from a backup or through `restore-primary`.

### Serial numbers that are not positive

RFC 5280 §4.1.2.2 requires a positive serial. A CA whose certificate has a zero or negative serial stays usable:
`GET /api/v2/cas` and `GET /api/v2/cas/{ca_id}` carry `serial_non_positive`, `certificate_readable` (false when the
cryptography library refuses the certificate: the CA is then listed from its stored subject and dates) and
`conformity_issues`, a list of `{code, reference, action}` with `code` `serial_non_positive` (action
`reissue_same_key` for a root, `reissue_by_parent` for an intermediate, null for a root whose certificate the library refuses) or `certificate_unreadable`. The compliance
preflight reports them as `ca.serial_positive`, whatever the profile. The journal names each CA at most once per process, when the CA is read; cryptography's own warning on such serials is silenced for every certificate the process loads.

```http
GET  /api/v2/cas/{ca_id}/reissue-same-key                       # write:cas, reads only
POST /api/v2/cas/{ca_id}/reissue-same-key                       # write:cas
GET  /api/v2/cas/{ca_id}/previous-certificates/{row_id}         # read:cas, PEM, see Replaced certificates
```

The `GET` answers `eligible`, `reason` (why not), `old_serial`, `valid_to`, `issued_certificates`, `signature_hash`
(the hash the new certificate is signed with: the old one while it is a SHA-2 the CA's policies and compliance profile
allow, else the one they take for this key, so a SHA-1 root comes back in SHA-256; the policies are read as for a root
creation, unscoped ones and the CA's profile, not those scoped to this CA, which bind what it signs),
`remaining_validity_refused` (why the policies refuse to keep the remaining validity, else null), `aki_serial_bound_items`,
the first 100 of what `aki_serial_bound` counts (`[{kind, id, name}]`, `kind` being `ca`, `cross_certificate`, whose `id` and
`name` are those of the CA it certifies, or `certificate`, named only to an account that holds `read:certificates` on this CA),
and `aki_serial_bound`, the number of certificates, CAs and cross-certificates it signed whose authority key identifier names it by issuer
and old serial:
those keep chaining to the old certificate only. The `POST` (`{"validity_days": 3650, "acknowledge_aki": true}`, both
optional; without `validity_days` the new certificate ends when the old one does) signs a new certificate with the same
subject, key, SKI and extensions under a positive random serial, keeps the old one (listed in the CA detail as
`previous_certificates`) and audits `ca_reissued_same_key`. Everything the key signed before still verifies. It answers
`409` for a CA with a positive serial, an intermediate (its parent CA reissues it), a CA without its key or whose
stored key is not the certificate's, an offline or revoked CA, and when `aki_serial_bound` is not zero without `acknowledge_aki`; `400` for an unusable `validity_days`, and when the CA's policies or compliance profile refuse the signature or
the validity (a `max_validity_days` cap is refused, not applied, and so is an end past a key type horizon).

### CAs Awaiting an External Certificate
A CA created from an external CSR holds no certificate until one is installed. Unknown CAs answer `404`.

```http
GET /api/v2/cas/{ca_id}/csr
POST /api/v2/cas/{ca_id}/certificate
POST /api/v2/cas/{ca_id}/key
GET /api/v2/cas/{ca_id}/hsm-keys?provider_id={id}
POST /api/v2/cas/{ca_id}/hsm-key
POST /api/v2/cas/{ca_id}/crl
GET /api/v2/cas/{ca_id}/crl/missing
POST /api/v2/cas/{ca_id}/renew-csr
```
- `csr` (`read:cas`) downloads the outstanding CSR as PEM; `404` when there is none.
- `certificate` (`write:cas`) installs the signed certificate: a multipart `file`, or `pem_content` in a form field or a JSON body, and optionally `cross_mode` (`auto` or `replace`, else `400`). `409` when the CA is offline (`details.code` `ca_offline` when it went offline during the request), when its key changed during the request (`ca_key_changed`), when its parent CA was deleted meanwhile, or when the certificate conflicts with the CA's current one (the response details say how: `cross_certificate_detected`, or `later_certificate_held` for a certificate of its key issued no later than the one it holds, except one of another issuer with `cross_mode` `replace`). The certificate the CA holds, installed by another request meanwhile or on an offline CA included, answers `200` `CA certificate already installed` and changes nothing. On an offline CA the checks run in this order: a malformed request (no file or PEM content, a file that is not a readable certificate, an invalid `cross_mode`) answers `400`, then the certificate the CA holds answers `200`, then any other readable certificate answers `409`, whatever else would refuse it.
- `key` (`write:cas`) attaches the private key to a CA that holds only its certificate: JSON `key` (PEM or base64 PEM, required) and optional `passphrase`. `409` for a pending CA, `400` when the CA already has a key, lives in an HSM, is offline, or the key does not match the certificate or is refused as weak.
- `hsm-keys` (`write:cas` and `read:hsm`) reads the keys of HSM provider `provider_id` on the token and lists, in `data.keys`, those whose public key (SubjectPublicKeyInfo) is the certificate's: `key_identifier`, `label`, `algorithm`, `hsm_key_id` (the key's record, or null), `held_by` (the authority already on it, or null) and `refusal` (why the provider cannot sign with it, or null). Same refusals as below, `400` when `provider_id` is absent or not an integer, `404` for an unknown provider.
- `hsm-key` (`write:cas` and `read:hsm`) attaches one of those keys to a CA that holds only its certificate: JSON `provider_id` (integer) and `key_identifier`. The key must sign a test CRL that the certificate's public key verifies before the CA takes it; audited as `ca_hsm_key_attached`. `400` when the CA already has a key or the key does not match the certificate or does not sign for it, `404` for an unknown provider or a key absent from the token, `409` for a pending or offline CA or a key another authority holds, `502` when the provider cannot be reached, `403` without `read:hsm`.
- `crl` (`write:crl`) installs a CRL generated elsewhere on a key-less or offline CA, or on one whose uploaded CRL cannot be read (`signing_block` `crl_unreadable`): a multipart `file` or `pem_content`. Returns the installed CRL's `next_update` and `revoked_count`, with `revoked_cas`, the number of CAs managed in UCM this CRL revoked for good, and `held_cas`, the number it lists on hold (`certificateHold`); `409` or `400` when it is refused. For a CA in the CA/Browser Forum mode the CRL is checked and linted as one UCM signs, `400` with `urn:ucm:problem:cabf-refused` and its violations otherwise. Every entry is kept as a revocation in UCM, even when UCM does not hold the certificate, and is on the first CRL UCM signs if the CA gets its key later. A CRL that does not list a final revocation UCM knows, of a certificate not expired, is not installed: `409` with `details.missing_revocations`: `count`, `items` (100 at most: `kind`, `id`, `name`, `serial_number`, `revoked_at`, `reason`, `invalidity_at`, `expires_at`, `expiry_known`; `id` and `name` are `null` for a caller who may not read the certificate or CA) and `fingerprint`. Send the same CRL again with `confirm_missing` set to that fingerprint to install it all the same: `missing_count` gives the number, and the revocations stay to be published. A fingerprint of another list answers `409` again. `unreadable_crls` is the number of earlier uploaded CRLs that could not be read and that this one replaces: UCM does not know the revocations they alone listed.
- `crl/missing` (`read:crl`) lists the final revocations the served CRL does not list, to revoke on the machine that holds the key: `ca_id`, `crl_number`, `count` and `items` (100 at most, same fields). `all=true` lists every revocation the next CRL must carry, as does a CA without a CRL. `format=csv` downloads the whole list.
- `renew-csr` (`write:cas`) issues a new CSR from the CA's existing key. Optional `digest` (`sha256`, `sha384` or `sha512`). `409` when the CA is offline or revoked, when its key is recorded as compromised (problem type `urn:ucm:problem:compromised-key`), or with `details.code` `ca_changed` when its key or certificate changed while the CSR was signed (nothing stored); `400` when it has no key.

### Offline CAs
```http
POST /api/v2/cas/{ca_id}/offline
POST /api/v2/cas/{ca_id}/restore
```
Both need `write:cas`. `offline` takes `{"password": "...", "mode": "password_protected"}`: the key is re-encrypted under the password and kept (`password_protected`, the default), or returned as a `.key` download and removed from UCM (`file_exported`, which also needs `read:private_keys`). The password must meet the password policy (`400`). `409` when the CA is already offline, revoked or pending, or with `details.code` `ca_key_changed` when its key changed during the request; `400` when it has no key in UCM (HSM-backed, for instance). `restore` takes the `password` (JSON or form) and, for a `file_exported` CA, the uploaded `key_file`; `401` for a wrong password, `400` when the file is not this CA's key, `409` when the CA is not offline, or with `details.code` `ca_changed` when it changed during the request.

### Replaced certificates
Each time a CA certificate is replaced, the old one is kept: it stays valid until its end unless it is revoked. `previous_certificates` of `GET /api/v2/cas/{ca_id}` lists them with `id`, `fingerprint_sha256`, `serial_number`, `issuer`, `issuer_held`, `valid_from`, `valid_to`, `reason` (`serial_reissue`, `csr_renewal`, `reinstalled`, `imported`, `restored`), `replaced_at`, `replaced_by`, `expired`, `revoked`, `revoked_at` and `revoke_reason`; `GET /api/v2/cas/{ca_id}/previous-certificates/{row_id}` returns the PEM. The OCSP responder of the CA that issued one answers for it, and that CA's CRL lists it once revoked, until it expires. Certificates replaced before 3.14 by anything but a serial reissue were not kept: attach them as cross-certificates to revoke them.

### Revoke a CA
```http
POST /api/v2/cas/{ca_id}/revoke
Content-Type: application/json

{ "reason": "keyCompromise", "invalidity_date": "2026-01-01T00:00:00Z", "certificates": ["<sha-256>"] }
```
Permission `write:cas`. Revokes an intermediate CA from its parent. `reason` defaults to `unspecified`; `invalidity_date` (or `invalidity_at`) may not be in the future. `409` when the CA is already revoked, `400` for an invalid reason or date. A CA revoked without a reason its parent's CRL would publish in the CA/Browser Forum mode (unspecified, or one the mode drops) is given the `reason` sent, one the mode accepts, its revocation date unchanged, under the same approval policies as its revocation (`400` for an invalid reason); the parent's preflight blocks the mode until then (`cabf.ca_revocation_reason_missing`, BR 7.2.2). When an approval policy applies, the answer carries `approval_required: true` and the approval instead (see [Certificate Policies & Approvals](#certificate-policies--approvals)).

A revocation names a certificate by its number, so the other certificates of the same key stay valid: those the CA had before, its cross-certificates, and copies of the CA held under another issuer. `certificates` lists the SHA-256 fingerprints of those to revoke in the same transaction, with the same date, reason and invalidity date. Without it, `keyCompromise` and `cACompromise` revoke every one whose issuer UCM holds, and the other reasons revoke none; an empty list revokes the CA alone. A fingerprint that is not another certificate of the key, or that UCM cannot revoke, answers `400` and nothing is revoked. An issuing CA in the CA/Browser Forum mode that may not list `cACompromise` lists `keyCompromise`. The answer carries `key_certificates`, with `revoked` and `still_valid`, `message` names those left, and `warning_codes` says what is not published yet (`parent_crl_not_regenerated`, `parent_cdp_disabled`, `other_crl_not_regenerated`, `other_cdp_disabled`).

```http
GET  /api/v2/cas/{ca_id}/key-certificates                       # read:cas
POST /api/v2/cas/{ca_id}/key-certificates/revoke                # write:cas
Content-Type: application/json

{ "certificates": ["<sha-256>"], "reason": "superseded", "invalidity_date": "2026-01-01T00:00:00Z" }
```
The `GET` lists the other certificates of the CA's key: `fingerprint_sha256`, `kind` (`previous`, `cross`, `ca`), `id`, `ca_id`, `serial_number`, `subject`, `issuer`, `issuer_ca_id` and `issuer_ca_name` (`null` when UCM does not hold the issuer or the caller may not read it), `issuer_offline`, `valid_from`, `valid_to`, `expired`, `revoked` and `action`: `revoke`, `at_issuer` (only its issuer can revoke it) or `trust_stores` (self-signed, on no CRL). The `POST` revokes the named ones while the CA keeps the certificate it holds, or once the CA is revoked, under the same approval policies; `409` when all are already revoked or expired.

### Delegated OCSP Responder
```http
GET /api/v2/cas/{ca_id}/ocsp-responder
POST /api/v2/cas/{ca_id}/ocsp-responder
DELETE /api/v2/cas/{ca_id}/ocsp-responder
GET /api/v2/cas/{ca_id}/eligible-ocsp-responders
```
`GET` (`read:cas`) returns `responder`, `null` when none is set. `POST` (`write:cas`) takes `{"certificate_id": 12}`: the certificate must be issued by this CA and able to sign OCSP responses (`400` with the reason otherwise); `409` while the CA awaits its certificate. `DELETE` needs `delete:cas` and answers `204`. `eligible-ocsp-responders` lists the certificates that pass those checks.

### Template Pins
```http
GET /api/v2/cas/{ca_id}/templates
POST /api/v2/cas/{ca_id}/templates/{template_id}/pin
DELETE /api/v2/cas/{ca_id}/templates/{template_id}/pin
```
`GET` needs `read:cas` and `read:templates` and returns `ca_id`, `ca_name` and every template with an `is_pinned` flag. `POST` and `DELETE` need `write:cas` and `write:templates`. When a CA has pinned templates, the issuance form offers only those by default. `POST` answers `201` (`400` when the pin is refused); `DELETE` answers `404` when the template is not pinned.

---

## Certificates

### List Certificates
```http
GET /api/v2/certificates
GET /api/v2/certificates?status=valid&ca_id=1&page=1&per_page=50
GET /api/v2/certificates?status=expiring&per_page=10
GET /api/v2/certificates?search=example.com
```

**Query Parameters:**
| Parameter | Type | Description |
|-----------|------|-------------|
| `status` | string | Filter, repeatable: `valid`, `expiring`, `expired`, `revoked`, `orphan`, `archived`; `valid` and `expiring` leave out a certificate under a revoked CA (`chain_revoked=true` selects it) |
| `chain_revoked` | boolean | `true`: neither revoked nor expired, issued by a CA held in UCM that is revoked or sits under a revoked CA, or whose chain loops; see [Certificate under a revoked CA](#certificate-under-a-revoked-ca) |
| `ca_id` | integer | Filter by issuing CA |
| `ca_tag` | string | Filter, repeatable: the effective tag of the issuing CA (its own, else its nearest tagged ancestor's), whatever the case; empty (`ca_tag=`) for none, certificates without a CA known here included; an unknown tag gives an empty list. Only the CAs the caller reads through `read:cas` answer: a certificate under another CA is left out, whatever the value, the empty one included |
| `validation_type` | string | Filter, repeatable: `dv`, `ov`, `iv`, `ev` (the CA/Browser Forum validation type each item carries in `validation_type`) or `none`; another value answers `400` |
| `search` | string | Contained in the subject, an alternative name (DNS, IP, email, URI, UPN), the issuer, display name (`descr`), comment or serial number, or a whole serial in hex. A [previous version](#previous-versions) is found by its serial only |
| `sort_by` | string | `subject` (default; the CN, else the description), `subject_cn`, `descr`, `comment`, `issuer`, `valid_to`, `valid_from`, `created_at`, `serial_number`, `key_algo`, `source` (none reads `manual`), `revoked`, `status` (revoked, expired, expiring, valid), `compliance_grade`; see [Sorting](#sorting) |
| `sort_order` | string | `asc` (default) or `desc` |
| `page` | integer | Page number (default: 1) |
| `per_page` | integer | Items per page (default: 20, max: 100) |

Each item carries `revocation_published`, as the certificate itself does: `true` when a revocation would reach clients, and a valid certificate is then deleted only once revoked.

### Issue Certificate
```http
POST /api/v2/certificates
Content-Type: application/json

{
  "cn": "server.example.com",
  "ca_id": 2,
  "template_id": 1,
  "validity_days": 365,
  "key_size": 2048,
  "san_dns": ["server.example.com", "www.example.com"],
  "san_ip": ["192.168.1.10"],
  "key_usage": ["digitalSignature", "keyEncipherment"],
  "extra_ekus": ["serverAuth", "clientAuth"]
}
```

`cn` (the subject common name) and `ca_id` (an id or a refid) are required: a body without `cn`
answers `400` `Common Name (cn) is required`, and `common_name` is not read. The names go in
`san_dns`, `san_ip`, `san_email`, `san_uri` and `san_upn`; without any of them, `san` takes one
list of entries prefixed `dns:`, `ip:`, `email:`, `uri:` or `upn:` (an entry without a prefix is
recognised by its form). For a `cert_type` of `server` or `combined`, a `cn` that is a DNS name with a dot
or an IP address is also added to them; a `cn` of one label (`nas`) is added as a DNS name only when the
body gives no name of its own, since clients match a server by its SAN (RFC 9110 §4.3.4, RFC 9525). The other subject fields are `organization`, `organizational_unit`,
`country`, `state` and `locality`. `extra_ekus` (dotted OIDs or names such as `serverAuth`) adds
Extended Key Usages to those of the template or the certificate type; `extended_key_usage` is not
read.

**Duration in seconds.** Every door that takes `validity_days` for an end-entity certificate (this
one, Sign CSR and Bulk Sign CSRs, Renew Certificate, the mTLS certificates of `/api/v2/mtls` and
`/api/v2/users/{id}/mtls`, templates and their import) also takes `validity_seconds`, an integer from
of at least 60 that ends before 9999-12-31T23:59:59Z, for an exact duration: `"validity_seconds": 3600` issues a certificate
whose notAfter is one hour from now, its notBefore 15 minutes back like every UCM certificate. A
boolean, a fraction or text answers `400`, and so does a value out of range. `validity_days` alone
issues what it always did. Given together, the two must agree (`validity_days` equal to
`validity_seconds` / 86400 rounded up), else `400` `validity_days and validity_seconds disagree`. A
policy's `max_validity_seconds` caps it like `max_validity_days` (the lower binds), with a notice
in `meta.notices`; an issuing CA that expires before the end shortens it to the second, and one
that leaves less than 60 seconds refuses it. CAs, cross-signatures, the TSA signer, the OCSP
responder and the EST server stay in whole days: signing a CSR as `intermediate_ca` refuses a
`validity_seconds` that is not a multiple of 86400 (`400`), and a policy cap under one day refuses it
rather than shortening the CA. A request held for approval shows the exact duration in
`request_summary.validity_seconds` when it is not whole days (null otherwise), beside `validity_days`.

**Short-lived certificates (noRevAvail).** An end-entity certificate whose notBefore to notAfter,
both included, spans 604 800 seconds or less (CA/Browser Forum BR 1.6.1, the 15 minutes of
backdating counted: 7 days asked keep their pointers) carries the noRevAvail extension (RFC 9608,
OID `2.5.29.56`, NULL, non-critical) and neither CRL Distribution Points nor an OCSP URL in its
Authority Information Access; the caIssuers URL stays. This holds on every issuance path (this one,
CSR signing, approvals, renewal, mTLS, ACME, EST, SCEP, WSTEP), and the CT pre-certificate carries
the same. Not for a CA certificate, nor for a certificate that signs durably (EKU timeStamping,
codeSigning, documentSigning or emailProtection, key usage contentCommitment, qcStatements), nor
under a CA with `short_lived_revocation` set. `ocsp_must_staple` on such a certificate answers `400`.

`key_type` is `rsa` (default; `key_size` 2048, 3072 or 4096), `ec` (`key_size` 256, 384 or
521, or `curve`) or `ml-dsa` (`key_size` 44, 65 or 87); a label such as `ML-DSA-65` names
both at once. Without them, the template's key type applies. An unknown key type answers
`400`. A certificate for an ML-DSA key keeps only signature bits: `keyEncipherment`,
`dataEncipherment` and `keyAgreement` are removed from the key usage and named in
`meta.notices`. ML-DSA private keys cannot be exported as PKCS#12 or JKS: those exports
answer `400` with the reason `unsupported_for_key_algorithm`; PEM and DER work.

**Hybrid pair (RFC 9763).** `"hybrid": {"classical": "EC P-256", "pq": "ML-DSA-65"}` issues two
certificates from the same CA, with the same subject, names and validity: A for the classical key
and B for the post-quantum key. B carries the non-critical relatedCertificate extension naming A,
and the two rows name each other through `related_certificate_id`. `key_type` and `key_size`
are ignored; a `classical` member that is post-quantum, a `pq` member that is not, or an unknown
key type answers `400`, and so does a policy that requires approval. The response is
`201` with `data.certificate` (A) and `data.related` (B).

**Key usage (#474).** `key_usage` lists the key usage bits by their RFC 5280 names: `digitalSignature`, `nonRepudiation` (or `contentCommitment`), `keyEncipherment`, `dataEncipherment`, `keyAgreement`, `encipherOnly`, `decipherOnly`. It replaces the template's key usage, which replaces the one of `cert_type`; absent or `[]`, those apply as before. The bits are then fitted to the generated key, as any key usage is: an EC key loses `keyEncipherment` and `dataEncipherment`, an RSA key loses `keyAgreement`, `encipherOnly` and `decipherOnly` (RFC 3279 §2.3.1), each named in `meta.notices`. `keyCertSign` and `cRLSign` (CA bits, RFC 5280 §4.2.1.3), an unknown name, or `encipherOnly`/`decipherOnly` without `keyAgreement` answer `400` before anything is issued or queued for approval. A key usage other than the template's is recorded in `template_overrides` as `key_usage`; both are compared once fitted to the key, so a bit the key drops anyway is no divergence. A request held for approval shows the requested bits in `request_summary.key_usage` (`[]` when none was given).

**Custom extensions.** `custom_extensions` takes the list described under [Templates](#templates). They join the template's; an entry with the OID of one of the template's replaces it. An invalid list answers `400` before anything is issued or queued for approval. A renewal keeps the extensions of the certificate it renews, the template's current entries replacing those of the same OID and joining the others; one the template no longer lists stays, since UCM cannot tell it from one the request added.

**Response:**
```json
{
  "data": {
    "id": 42,
    "serial_number": "42",
    "common_name": "server.example.com",
    "status": "valid",
    "valid_from": "2026-01-28T00:00:00Z",
    "valid_to": "2027-01-28T00:00:00Z",
    "has_private_key": true
  },
  "message": "Certificate created successfully"
}
```

### Get Certificate Details
```http
GET /api/v2/certificates/{cert_id}
```

`POST /api/v2/certificates/prefill` answers the same detail for a certificate that is not stored (#474): see [Read a Certificate File (Prefill)](#read-a-certificate-file-prefill).

`validation_type` is `dv`, `ov`, `iv` or `ev` when the certificate carries exactly one CA/Browser Forum reserved policy OID, read from the certificate and not from its template; it is null without one, with several, and for a CA certificate. `extensions.certificate_policies.policies` names those OIDs (`domain-validated`, `organization-validated`, `individual-validated`, `ev-guidelines`). `GET /api/v2/cas/{ca_id}` has no `validation_type`. The list (`GET /api/v2/certificates`) carries the same field on each item and filters on it (`validation_type=dv`, or `none`; see [Certificate list filters](#certificate-list-filters)).

`no_rev_avail` is true when the certificate carries noRevAvail (RFC 9608), read from the certificate, an imported one included; the list carries it on each item too, and `extensions.other_extensions` names the extension `noRevAvail`.

`extensions.authority_key_identifier` gives the fields the extension carries: `key_id`, `issuer` (`[{type, value}]`, a `DirName` in RFC 4514 form) and `serial` (hexadecimal, `0` included); an absent field has no key (#527).

`extensions.other_extensions` lists the extensions without a section of their own, custom ones included: `[{oid, name, critical, value_hex, reserved}]`, `name` being null for an OID UCM cannot name. `reserved` is true for an extension UCM sets itself or the X.509 parser models (TLS Feature, relatedCertificate, qcStatements...), whose OID `custom_extensions` refuses. `GET /api/v2/cas/{ca_id}` returns the same under `extensions`, and `GET /api/v2/csrs/{csr_id}` lists under `other_extensions` the extensions of the request outside basic constraints, key usage, extended key usage, names, key identifiers, CRL distribution points, authority information access, certificate policies, name constraints and SCT.

#### Certificate under a revoked CA

Path validation fails under a revoked CA (RFC 5280 §6), while the certificate's own state stays as it is (`status`, `revoked`: neither its CRL nor its OCSP lists it). The detail's `chain_status` says so (#479):

| Field | Meaning |
|-------|---------|
| `status` | `revoked` when the CA the certificate's `caref` names, one of its ancestors or a CA of the path presented through a served cross-certificate is revoked, `broken` when the chain of CAs loops or is too deep to walk; otherwise what `completeness` says |
| `completeness` | the path itself: `complete`, `incomplete`, `partial` (issuer found by its key, no caref) or `unknown` |
| `revoked_ca` | the revoked CA nearest to the certificate, `{id, refid, name, revoked_at, revoke_reason}`, with `id` and `refid` null when that CA is out of the caller's `read:cas` scope; null otherwise, `broken` included. A CA met only on the path served through a cross-certificate is named here and is not in `chain[]`, which follows the CA's own chain |
| `own_chain` | true when the revoked or broken link is on the issuing CA's own chain, which renewal refuses; false when the revoked CA is met only on a path served through a cross-certificate |
| `chain[]` | each CA of the path, issuer first, with `revoked` (`true`/`false`), and `revoked_at` and `revoke_reason` when revoked; a trust store anchor is never marked |

Each item of `GET /api/v2/certificates` carries `chain_status` only for this: `{status: "revoked" | "broken", revoked_ca, own_chain}`, else null. Both the list and the detail decide the revocation from the CA the certificate's `caref` names, walked once per CA and request; a certificate without `caref` whose issuer is found by its key is `partial`, never `revoked`, though the link of a revoked issuer is marked. `chain_revoked=true` selects the certificates neither revoked nor expired among them; `GET /api/v2/certificates/stats` and `GET /api/v2/dashboard/stats` count them as `chain_revoked`, out of `valid` and `expiring`, so `valid`, `expiring`, `expired`, `revoked` and `chain_revoked` add up to the total. An expired or revoked certificate under a revoked CA stays counted as expired or revoked. The compliance score and the Prometheus status gauges do not read the chain; the gauge `ucm_certificates_chain_revoked` counts the live certificates of that bucket.

The detail also says who renews the certificate: `client_renews` is true when the client that requested it keeps its key and renews it (ACME, ACME proxy, SCEP, EST, WSTEP), and `replaced_by_id` is the later certificate that replaces it when both were obtained over ACME from another CA (same common name, DNS and IP SANs, live, ending later), else null.

### Read a Certificate File (Prefill)
```http
POST /api/v2/certificates/prefill
```

Body `{"pem": "-----BEGIN CERTIFICATE-----..."}`: one PEM certificate block and nothing else (a private key, a second certificate or text around the block is refused with `400`; at most 256 KB, else `413`). It answers what `GET /api/v2/certificates/{cert_id}` answers for that certificate once imported, so the issue form prefills from a file as it does from a stored certificate (#474). Nothing is stored. `id` and `refid` are null, `source` is `import`; `caref` names the managed CA whose SKI is the file's AKI, and only when the caller's `write:certificates` covers it, else null; `chain_status`, `revocation_published`, `ocsp_answers_revocation`, `local_revocation_lift`, `related_on_hold_id` and `ct_scts` are null. Same right as `POST /api/v2/certificates`: `write:certificates`, held on every CA or on some CAs only (an API key needs that scope).

### Export Certificate
```http
# PEM format (certificate only)
GET /api/v2/certificates/{cert_id}/export?format=pem

# PEM with private key: POST with a JSON body, as for every export carrying a key
POST /api/v2/certificates/{cert_id}/export
{"format": "pem", "include_key": true}

# PKCS12 (PFX): POST with a JSON body, the password never goes in the query string
POST /api/v2/certificates/{cert_id}/export
{"format": "pkcs12", "password": "export-password", "include_chain": true}

# Include the self-signed Root CA as an explicit opt-in
POST /api/v2/certificates/{cert_id}/export
{"format": "pkcs12", "password": "export-password", "include_chain": true, "include_root": true}

# PKCS12 compatibility profile (3DES/SHA-1) for Android 15 and earlier, macOS 14 and
# earlier, Windows Server 2016 and earlier, Java before 8u301 / 11.0.1 (#331)
POST /api/v2/certificates/{cert_id}/export
{"format": "pkcs12", "password": "export-password", "legacy": true}

# PEM with the private key encrypted (PKCS#8): POST only, 8 to 256 characters
POST /api/v2/certificates/{cert_id}/export
{"format": "pem", "include_key": true, "password": "export-password"}

# DER format
GET /api/v2/certificates/{cert_id}/export?format=der

# TLS chain: leaf plus intermediates, without the self-signed trust anchor
GET /api/v2/certificates/{cert_id}/export?format=pem&include_chain=true
```

`include_chain` applies to PEM, PKCS#7, PKCS#12/PFX and JKS exports. When it is
`true`, `include_root` controls whether the final self-signed Root CA is also
packaged. `include_root` defaults to `false`, because a TLS server normally sends
the leaf and intermediate certificates while clients keep the Root CA in their
trust store. Both options, as well as `include_key` and `legacy`, must be actual
JSON booleans in POST bodies; strings such as `"false"` are rejected.

`include_key` with `der`, `pkcs7` or `p7b`, and `include_chain` with `der`, answer `400`
naming the field: those formats carry no key, and DER a single certificate.

**An incomplete chain is told.** A chain asked for is complete when it goes from the certificate to a self-signed root UCM holds, among its CAs or in the trust store, whether or not the root is in the file. When UCM holds several certificates of a CA key (a root and its cross-certificate), the chain goes on with one in its validity period, then with a self-signed one, unless `chain_variant` names another. Otherwise the file is delivered with these response headers, on every route that delivers a chain (this one, Export CA, Export User Certificate, the mTLS download and the key recovery download):

| Header | Value |
|--------|-------|
| `X-Chain-Incomplete` | `direct`: the CA that issued the certificate is missing, so a server sending this file fails with most clients. `upper`: the chain stops at a CA whose own issuer is missing. When that issuer is the root, a TLS server does not need it: it "MAY be omitted from the chain" (RFC 5246 section 7.4.2, RFC 8446 section 4.4.2). `not-included`: a chain was asked for from a format or a route that carries none (`key`, `hybrid-bundle`, an export of several objects) |
| `X-Chain-Missing-Issuer` | With `direct` and `upper`, the subject of the missing CA: its first 256 characters, percent-encoded outside printable ASCII (`%` included) |

A complete chain, and an export that asked for none, carry neither. `chain_gap` in `chain_status` of `GET /api/v2/certificates/{cert_id}` and in each of its `variants`, in each entry of `GET /api/v2/cas/{ca_id}/chain-variants` and in `GET /api/v2/user-certificates/{id}` tells the same before the export: `{missing_issuer, position}` with `position` `direct`, `upper`, or `not-built` when UCM failed to build the chain (its log says why; `missing_issuer` is then the issuer of the certificate), `null` when complete.

`require_chain` (boolean, default `false`) refuses an incomplete chain instead: `409` with `details` `{"code": "chain_incomplete", "missing_issuer": "CN=...", "position": "direct" | "upper"}`, and nothing is exported nor audited as exported. It needs a chain to be asked for, in a format that carries one, else `400`.

**Where the options go.** The exports that can return a private key (this route, Export CA, Export User Certificate, the CSR export, the mTLS download and the key recovery download) read only the options their section lists, spelled exactly: from the query string of a `GET`, which carries no body, or from the JSON object body (`Content-Type: application/json`) of a `POST`, whose query string stays empty. Anything else answers `400`: a body on a GET (chunked included), a POST body that is a form, `text/plain` or a JSON value that is not an object, a POST without a body, an option in the query string of a POST, a name the route does not list (named in the message, its value never repeated), an option given twice (in the query string, or as a name repeated in any object of the JSON body), a body that is not valid UTF-8 JSON, a value of another type and a format the route does not know. Booleans are JSON booleans in a body and `true` or `false` in a query string; `format`, `chain_variant` and `password` are strings (a `null` password reads as none). `password` and `legacy` are read from a POST body only. A HEAD is read like a GET and never returns a key.

Options of this route: `format` (`pem` by default, `der`, `pkcs7`, `p7b`, `key`, `pkcs12`, `pfx`, `jks`, `hybrid-bundle`), `include_key`, `include_chain`, `include_root`, `require_chain`, `password`, `legacy`, `chain_variant`. A private key leaves it only through a POST: a GET that asks for one (`include_key=true`, `format=key`, `pkcs12`, `pfx`, `jks`) answers `400`.

The `password` encrypts every private key the response carries: required for `pkcs12`, `pfx` and `jks`; optional for `key`, `hybrid-bundle` and `pem` with `include_key`, where the key is PKCS#8 encrypted when one is given and written in clear when not. A `password` that is not a string, or outside the rule (8 to 256 characters and at most 1023 bytes in UTF-8, valid Unicode), answers `400` whatever the format, `der` and `pkcs7` included; a valid one is ignored when the output carries no private key (`der`, `pkcs7`/`p7b`, `pem` without `include_key`). The `private_key_exported` audit entry says `password-protected` or `unencrypted` accordingly. `legacy` applies to PKCS#12/PFX only: the JKS format keeps its own protection (Sun key protector and SHA-1 integrity digest) whatever `legacy` says.

`chain_variant` (`auto` by default, `primary`, or `cross:<id>`) picks the chain a cross-certificate makes
possible; it is read from the JSON body or the query string. The variants of a certificate are listed in
`chain_status.variants` of `GET /api/v2/certificates/{cert_id}`. An unknown value, or one that is not part of
the chain, answers 400.

`format=hybrid-bundle` returns a ZIP holding both members of a hybrid pair, named
`<hybrid_role>-<id>.crt`, plus `<hybrid_role>-<id>.key` with `include_key` (encrypted with
`password` when one is given). A certificate without a related one answers `400`, and so does
`include_key` when either member has no private key.

### Renew Certificate
```http
POST /api/v2/certificates/{cert_id}/renew
Content-Type: application/json

{
  "validity_days": 365
}
```

`validity_days` or `validity_seconds` (see Issue Certificate) sets the duration; without either the
original's is kept: whole days from a day up, and under a day its own span less the 15 minutes of
backdating. Bulk renewal refuses both with `400`.

Renewing a member of a hybrid pair renews both, and the new B names the new A, since the
server holds both keys and renews the pair as one; the response
lists the other member in `related_renewed`. A certificate renewed alone names only the
certificate its original named (RFC 9763 §4.1): once that one is replaced, revoked, archived or
expired, the renewed certificate carries no `relatedCertificate` extension, leaves its pair, and
`meta.notices` says why. A renewal answers `409`, naming the certificate, when its own stored certificate, the other member's
certificate or the renewed certificate's own `relatedCertificate` extension cannot be read;
nothing is written and the pair stays as it is. When the two members require approval under
different policies, the renewal answers `409` and only an administrator can perform it. A
certificate or a pair link changed by another request while the renewal runs also answers
`409`: reload the certificate and retry.

**The replaced certificate.** A renewal writes the new certificate into the record, which keeps its
`id` and `refid`. The certificate and key it held become a certificate of their own, archived, with
`version_of_id` naming the record: OCSP, the CRL, the search, an export and a key recovery treat it as
any other certificate. It is not revoked by the renewal unless asked, so a service that still uses it
goes on working (NIST SP 1800-16B 5.1.12). `old_certificate` says what becomes of it:

| Value | The replaced certificate |
|-------|--------------------------|
| `after_deployment` | revoked (`superseded`) one hour after every deployment of the record delivered the new certificate and its reload command succeeded; a paused one, by itself or with its server, holds the revocation until it is enabled and delivered, or removed. Without a deployment, or when one has no reload command or is an HTTP target, nothing proves the new certificate is in use: it stays valid until its end |
| `after_days` | revoked `old_certificate_days` days after the renewal (1 to 3650, 7 when absent), or left to its end when that comes first |
| `keep` | valid until its end |
| `now` | revoked with the renewal: a service that still uses it stops working |

Without `old_certificate`, the instance's default applies (`old_certificate` of
[Auto-Renewal](#auto-renewal), `after_deployment` until it is changed). Another value, or
`old_certificate_days` with another choice than `after_days`, answers `400`. Where a policy requires approval to
revoke the certificate, only an administrator revokes through a renewal: for anyone else the default is `keep`, and
another choice answers `403` (renew it, then ask for the revocation of the previous version). Scheduled renewals
follow the instance's default. When the renewal needs an approval, the choice is kept in the request and shown to the
approver; a request made before 3.14, which carries none, keeps the replaced certificate. The response carries
`previous_version`, the replaced certificate as [Previous versions](#previous-versions) returns it. Both
members of a hybrid pair follow the same choice. A certificate whose key is recorded as compromised
is not renewed (`409`), by a Microsoft CA or an ACME CA neither: issue another one with a new key, deploy it, then
revoke this one with `keyCompromise`.

A certificate issued by a Microsoft CA is renewed through its connection; there, a Kerberos sign-in that fails answers `400` with its cause, and the certificate and its requests are left as they were. The replaced one stays valid until its end: `old_certificate` accepts `keep` only there.

### Previous Versions
```http
GET /api/v2/certificates/{cert_id}/versions
DELETE /api/v2/certificates/{cert_id}/planned-revocation
```
- `versions` (`read:certificates`) lists the certificates that renewals and imports replaced on this one, latest first: `id`, `refid`, `serial_number`, `valid_from`, `valid_to`, `status`, `revoked`, `revoked_at`, `revoke_reason`, `key_algorithm`, `has_private_key`, `version_of_id`, `replaced_at`, `old_certificate_policy` (what the renewal chose), `planned_revocation_at` (when it is due, `null` when nothing is dated), `replacement_deployed_at` (when every deployment was seen using a later certificate) and `deployment`: `ready`, `no_deployment`, `no_reload` or `paused` (a deployment or its server is disabled), whether the deployments of the record can prove that, `null` once they did.
- `planned-revocation` (`write:certificates`), on the `id` of a version, cancels its revocation and keeps it until its end; `409` when nothing is planned any more. Audited `certificate_planned_revocation_cancelled`.
- `GET /api/v2/certificates/{cert_id}` adds `previous_versions` (`total` and `valid`), `old_certificate_default` (the choice a renewal by the caller makes by default, with `deployment` as above, and `held_by`, the policy that requires approval to revoke this certificate and leaves only `keep`, else `null`; `null` on a version) and, on a version, `current_version` (`id`, `descr`, `common_name`; `null` when gone or outside the caller's scope).
- A version is left out of the certificate list, of the statistics and of the reports, where the record stands for it; `status=archived` lists it, and a search by its serial finds it. It is not renewed (`409`). It stays in UCM until it is deleted, or until `crl_auto_delete_expired_revoked` removes it once revoked and expired, which never happens to one whose private key UCM holds. Deleting the record keeps its versions.

### Revoke Certificate
```http
POST /api/v2/certificates/{cert_id}/revoke
Content-Type: application/json

{
  "reason": "keyCompromise",
  "invalidity_date": "2026-07-10T12:00:00Z"
}
```

Optional **`invalidity_date`** / **`invalidity_at`** (ISO 8601): RFC 5280 §5.3.2 date on which the certificate became invalid (may precede revocation). Emitted as CRL entry `invalidityDate` when set.

**`revoke_related`** (JSON boolean, default `true`): revoking a member of a hybrid pair revokes the
other one too, reported as `related_revoked` (its id). `false` keeps it, except under a policy that
requires approval, which revokes both: such a request answers `400` for a non-administrator. Under two
different approval policies, one request is queued for both members under the most demanding of the
two (see **Which policy holds a request** under [Get Approval Request](#get-approval-request)). When the other member could not be
revoked, the certificate stays revoked and the answer carries `related_not_revoked` (its id) and a
message asking to revoke it separately.

**`revoke_previous`** (JSON boolean, default `true`): the [previous versions](#previous-versions) of the
certificate still valid are revoked with it, for the same reason, except that a version of another key is
`superseded` when the reason is `keyCompromise`. `false` keeps them, except under a policy that requires
approval, which revokes them all: such a request answers `400` for a non-administrator. A revocation
waiting for approval while the certificate is renewed applies to the certificate it was asked for, now a
previous version; it is closed as rejected when its reason is `keyCompromise` and the renewed certificate
kept the same key: ask again. A revocation made directly closes a pending request only when it covers the
certificate, by its serial, and the previous versions the request names.

The answer names those the caller may read (`id`, `serial_number`):
- `previous_revoked`: revoked, and their CA says so;
- `previous_unpublished`: revoked in UCM, but not yet on the CRL of their CA, nor in its OCSP answers when it has no CRL;
- `previous_not_revoked`: the revocation failed. With `retried` `true`, UCM tries again every five minutes.

**`same_key_certificates`**, after a revocation for `keyCompromise`, names the certificates still valid on the same
key, or on that of the related certificate revoked with it, which must be revoked too: `certificates` (`id`, `name`, `serial_number`), those the caller may read, and
`others`, `true` when there are some it may not read. `null` when there is none. The bulk revocation gives one for the
whole batch, and an approved revocation gives it in `certificate`.

**`code_signatures`**: what was [signed](#code-signing) with the revoked certificate and the previous versions revoked
with it: `count` signed files, `pending` more that may have been, `first_at`, `last_at`. `null` when nothing was; the bulk revocation then leaves it out. An approved revocation gives it in
`certificate`.

A certificate carrying noRevAvail (`no_rev_avail`) is revoked without a CRL: the row says revoked, an
mTLS sign-in with it is refused and the OCSP responder answers revoked if asked, but no revocation
record is written, no CRL or delta CRL lists it, and the CRL is not signed again for it. The answer
says so in its message; `revocation_published` is `false`. `local_revocation_lift` is `local` only
under a CA UCM does not sign for; under one it signs for, its responder may have answered revoked, so
the revocation is never lifted.

**Revocation Reasons** (RFC 5280 §5.3.1; an unknown value is rejected with `400`, snake_case spellings such as `key_compromise` are accepted and stored in the canonical form):
- `unspecified` (default when omitted)
- `keyCompromise`
- `cACompromise`
- `affiliationChanged`
- `superseded`
- `cessationOfOperation`
- `certificateHold` (temporary; can be lifted via unhold)
- `privilegeWithdrawn`
- `aACompromise`

### Where a Revocation Stands
The answers that revoke a certificate, a CA or a cross-certificate, an approval that revokes, and the detail of
a revoked certificate or CA carry `revocation_publication`, or `null` when there is nothing to say (not
revoked, expired, or issued by a Microsoft or ACME CA):

```json
{"status": "pending", "crl": "missing", "ocsp": "off", "cause": "ca_offline", "ca_id": 3, "ca_name": "Root CA",
 "message": "It is not published: CA \"Root CA\" is offline, so clients still accept it. Restore its key, or revoke it where the key is kept and upload the new CRL."}
```

| `status` | meaning |
|----------|---------|
| `published` | the CRL served lists it, or the CA distributes no CRL and its OCSP responder answers it |
| `partial` | OCSP answers it, the CRL served does not list it yet |
| `pending` | no client learns of it |
| `local` | no CRL may list it (noRevAvail, RFC 9608) and no OCSP responder answers it |

`cause` says what stops the CRL: `ca_offline`, `no_key`, `awaiting_certificate`, `hsm_unreachable`, `key_unreadable`,
`key_mismatch`, `refused` (compliance mode), `crl_unreadable` (an uploaded CRL), `signing_error`, `not_signed_yet` or `not_served` (neither CRL nor
OCSP). The message of the answer says the same, and a revocation that is not published is audited
`revocation_not_published`. The bulk revocation gives `unpublished`, one entry per CA and cause with the `ids`
of its certificates. `ca_id` and `ca_name` are `null` for a caller who may not read the CA.

### Compromised Keys
The key of a certificate, a CA, a cross-certificate or an SSH certificate
revoked with `keyCompromise` is never certified again (RFC 5280 §5.3.1, BR 4.9.12 and
6.1.1.3); nor is the key of a CA, a cross-certificate or a former CA certificate revoked with `cACompromise`. On an
end certificate `cACompromise` speaks of its issuer: its own key stays usable. The refusal stands even once that certificate is deleted, its local revocation lifted or a backup restored. The key of
the CA refuses when it signs, whatever the path: CSR, bulk signing, renewal, intermediate
CA, cross-certificate, EST, SCEP, WSTEP, ACME, SSH. UCM does not send such a key to a Microsoft CA or to an
ACME CA either. The API answers `400` with the problem type `urn:ucm:problem:compromised-key` (`409` on
a renewal, which asks to issue another certificate with a new key, deploy it, then revoke this one, `POST /api/v2/acme/client/request` and `POST /api/v2/scep/{request_id}/approve`); the message and `details` (`certificate_id` or `ca_id`, `name`,
`revoked_at`; a renewal gives the message alone) name what the key was revoked with, for a caller who may read it. Protocol clients get the
refusal alone: EST `400`, SCEP `badRequest`, WSTEP a sender fault, ACME `badCSR` (RFC 8555 §7.4), the order
staying `ready` for a CSR with another key.

### Unhold Certificate (lift certificateHold)
```http
POST /api/v2/certificates/{cert_id}/unhold
```

Requires reason `certificateHold` / `certificate_hold`. `409` while the external CRL UCM serves for the CA lists the hold: only a newer CRL lifts it. When the issuing CA has delta CRL enabled, UCM emits a delta entry with reason `removeFromCRL` (RFC 5280 §5.3.1) before regenerating the full CRL. Until the hold is lifted, OCSP and the full CRL still answer `certificateHold`.

**`unhold_related`** (JSON boolean, default `true`): lifting the hold on a member of a related pair also lifts
the other member when it is on hold for `certificateHold`; a partner revoked for another reason stays revoked.
The response carries `related_unheld` (the partner's id) when it was lifted, and each lifted certificate emits
a `certificate.unheld` event. A request body that is not a JSON object is refused with 400 (415 for a
non-JSON media type). The previous versions put on hold with the certificate come off hold with it. `GET /api/v2/certificates/{cert_id}` reports in `related_on_hold_id` the partner an
unhold would lift, or `null`.

### Lift a Local Revocation
```http
POST /api/v2/certificates/{cert_id}/lift-local-revocation
Content-Type: application/json

{"confirm": true}
```

Requires `admin:system`. Lifts a revocation no relying party ever saw: the issuing CA is held in UCM
without its key (an imported public CA), is not offline, has no delegated OCSP responder, and held none
of them when the revocation was recorded or since, so UCM never signed a CRL or an OCSP answer carrying
it; an external CRL UCM serves for the CA does not list it. The revocation of a certificate carrying
noRevAvail is lifted under such a CA only: under a CA UCM signs for, no CRL lists it but the OCSP
responder answers revoked if asked, so the lift answers `409`. Every stored copy of the certificate (same serial
under the CA or a record of its key) becomes valid again and the serial's revocation records are
deleted, so neither an import nor the hourly repair revokes it again. Each lifted copy is audited
`certificate_local_revocation_lifted`. The answer is the certificate as `GET` returns it.

- `confirm` (JSON boolean, required `true`): `400` without it.
- `acknowledge_unknown_publication` (JSON boolean, default `false`): a record written before UCM noted
  whether it was published (an upgraded installation) is lifted only with it, since the CA may have held
  its key at the time; without it the answer is `409` and says the risk.
- `409` for a published revocation (the CA, or a record of its key, holds its key in UCM, software, HSM or
  key provider, is offline or has a delegated OCSP responder; or did at the write or since; or UCM signed
  a CRL for one of them after the revocation; or an external CRL it serves lists the serial): RFC 6960
  §2.2 and RFC 5280 §5.3.1 lift only a `certificateHold`, through unhold. Also `409` for a copy obtained
  from a Microsoft CA or over ACME (UCM tells that CA of the revocation), for a revoked certificate with no
  revocation record, for one linked to no CA in UCM, revoked again while the lift ran, or with a copy
  another operation is changing (try again); `400` for one not revoked. A key revoked as
  compromised stays refused after the lift; `500` when it could not be kept, nothing lifted.

`GET /api/v2/certificates/{cert_id}` reports `revocation_published` (whether a revocation would be
published for relying parties to find: the issuing CA publishes revocations, the external CRL UCM serves
for it lists the serial, or the certificate comes from a Microsoft CA or over ACME; always `false` for a
certificate carrying noRevAvail, which no CRL lists and whose certificate names no OCSP responder, though
the responder of a CA UCM signs for answers revoked if asked; `false` lets a valid certificate be
deleted without revocation), `ocsp_answers_revocation` (whether UCM signs for the issuing CA, so its
OCSP responder answers the certificate's revocation; for a noRevAvail certificate, the only answer its revocation gets) and
`local_revocation_lift`:
`local`, `unknown` (lift needs `acknowledge_unknown_publication`) or `null` (nothing to lift).

### Import Certificate
```http
POST /api/v2/certificates/import
Content-Type: multipart/form-data
```

Form fields: `file` (PEM, DER, PKCS#12 or PKCS#7) or `pem_content` (pasted PEM, which may hold the key), with optional `password` (PKCS#12), `name`, `ca_id`, `import_key` (default `true`) and `update_existing` (default `true`); a CA certificate also takes `replace_key` (default `false`), `description` and `tag`, as `POST /api/v2/cas/import` does. `import_chain` (`true` or `false`, default `false`) also adds the CAs of the file: see [Certificate Import](#certificate-import-file-upload). A JSON body is not read: it answers `400` (`No file or PEM content provided`).

A certificate that replaces a stored one of the same subject and issuer (`update_existing`) takes its record; the replaced certificate stays, with its private key, among the [previous versions](#previous-versions), valid until its end: an import revokes nothing. An older certificate (it starts before and ends no later) is refused: `409` with `details.code` `newer_certificate_held`, nothing changed. Smart Import stores it as a record of its own.

### Deploy Bindings Left Behind by a Renewal
```http
GET  /api/v2/deploy/bindings?certificate_id={id}
POST /api/v2/deploy/bindings/{binding_id}/reattach
```
When EST, SCEP or WSTEP renews a certificate into a new row whose key UCM does not hold, a binding that sends the
private key stays on the previous certificate. Each binding carries `needs_attention`, `null` or
`{reason: "successor_without_key", successor_id, successor_refid, successor_has_key, successor_archived,
can_reattach}`. `reattach` (scope `write:deploy`) moves the binding to the renewed certificate, clears the state and
deploys it; it answers 409 when the renewed certificate was itself superseded, while it has no key and the binding
sends one, or when the target is already bound to it. A later renewal of the renewed certificate moves the state to
the newest successor and sends a new `certificate.binding_left_behind` event when that one has no key either and the
binding sends the key; otherwise the state is cleared without an event and the binding moves to the successor, unless
its target is already bound to it. Uploading or
importing the renewed certificate's key moves such bindings on its own; deleting the binding or the renewed
certificate clears the state.

### Delete Certificate
```http
DELETE /api/v2/certificates/{cert_id}
```

A valid certificate is refused with `409` until it is revoked (by its row or by its serial's
revocation record), when its CA publishes revocations or it comes from a Microsoft CA or over ACME (UCM
tells that CA); any other certificate of a CA held without its key, or linked to no CA, is deleted
without revocation: no revocation would reach a relying party. A revoked certificate carrying
noRevAvail under a CA UCM signs for is refused with `409` until it expires: no CRL lists it and no
record survives its row, so the OCSP responder answers revoked from that row. The certificate of a
[code signing profile](#code-signing) is refused with `409`, whatever its state.
`POST /api/v2/certificates/bulk/delete` applies the same rule per id. The approval requests about the certificate stay:
they answer `deleted_certificate` (`serial_number`, `name`) in place of `certificate_id`.

### Certificate Statistics
```http
GET /api/v2/certificates/stats
```

`total`, `valid`, `expiring`, `expired`, `revoked`, `chain_revoked` (these five add up to `total`), `orphan` (counted within them) and `sources`. See [Certificate under a revoked CA](#certificate-under-a-revoked-ca).

### Upload Private Key
```http
POST /api/v2/certificates/{cert_id}/key
Content-Type: application/json

{
  "key": "-----BEGIN PRIVATE KEY-----\n...",
  "passphrase": "optional, to decrypt an encrypted key"
}
```

Attaches a private key to a certificate stored without one (`write:certificates`). `400` when the certificate already has a key, or the key is missing or invalid. This route never returns a key: to get one, use [Export Certificate](#export-certificate) with `include_key`.

### Export All Certificates
```http
GET /api/v2/certificates/export
POST /api/v2/certificates/export
```

An unreadable certificate is skipped, logged, and named in `X-Skipped-Certificates` (its first 100 ids) with the total in `X-Skipped-Certificates-Count`; the others are exported. When no certificate is readable the answer is `404` in both PEM and P7B, with `details.skipped` (the first 100) and `details.skipped_count` (the total).

### Bulk Revoke Certificates
```http
POST /api/v2/certificates/bulk/revoke
Content-Type: application/json

{
  "ids": [1, 2, 3],
  "reason": "keyCompromise",
  "revoke_related": true
}
```

`revoke_related` applies as for a single revocation; the ids of other members that could not be
revoked are listed in `related_not_revoked`, the certificates themselves counting as successes.
Bulk renewal also renews the other member of each hybrid pair; a member already renewed or
revoked with its pair counts as a success. What a renewal did on other terms, such as a
`relatedCertificate` extension left out, is listed in `notices` as `{"id", "notices"}` entries,
present only when there is one. A member whose pair cannot be read fails with the refusal of
a single renewal. `previous_revoked`, `previous_unpublished`, `previous_not_revoked` and `same_key_certificates` are those of a
[single revocation](#revoke-certificate), present only when there is something to say.

**Response:**
```json
{
  "data": {
    "success": [1, 2],
    "failed": [{"id": 3, "error": "Already revoked"}]
  }
}
```

### Bulk Renew Certificates
```http
POST /api/v2/certificates/bulk/renew
Content-Type: application/json

{
  "ids": [1, 2, 3],
  "old_certificate": "after_days",
  "old_certificate_days": 14
}
```

Each certificate is renewed under its own CA with its own duration; `validity_days` or `validity_seconds` is refused with `400`. `old_certificate` and `old_certificate_days` say what becomes of the replaced certificates, as for a [single renewal](#renew-certificate); a certificate whose revocation needs an approval fails with any other choice than `keep`.

### Bulk Delete Certificates
```http
POST /api/v2/certificates/bulk/delete
Content-Type: application/json

{
  "ids": [1, 2, 3]
}
```

### Bulk Export Certificates
```http
POST /api/v2/certificates/bulk/export
Content-Type: application/json

{
  "ids": [1, 2, 3]
}
```

Returns the selected certificates as `format` `pem` (default) or `p7b`. `ids` holds at most 10,000. `X-Exported-Count` holds the number of certificates in the file: unknown ids, certificate requests and unreadable ones are not counted.

An unreadable certificate is skipped, logged, and named in `X-Skipped-Certificates` (its first 100 ids) with the total in `X-Skipped-Certificates-Count`; the others are exported. When no certificate is readable the answer is `404` in both PEM and P7B, with `details.skipped` (the first 100) and `details.skipped_count` (the total).

### Certificate Metadata, Linting and Transparency
```http
PATCH /api/v2/certificates/{cert_id}
Content-Type: application/json

{ "descr": "Web server", "comment": "Owner: PKI team\nTicket INC-1234" }
```
Permission `write:certificates`. The display name and the comment change apart or together, and at least one of them is required. `descr` is a non-empty string of at most 255 characters. `comment` is plain text of at most 4,000 characters, kept as sent, with line feeds and tabs as its only control characters and no text direction control (U+061C, U+200E, U+200F, U+202A to U+202E, U+2066 to U+2069); `""`, `null` or a text of blanks only removes it. Neither field may hold a lone UTF-16 surrogate. An invalid field refuses the whole request with `400` and changes nothing; `404` for an unknown certificate. The answer is the certificate as `GET /api/v2/certificates/{id}` gives it. Every certificate read carries `comment` (`""` when there is none), and so does the `certificate` of every webhook event. A changed comment is audited as `certificate_comment_updated` with its former and new lengths, never its text.

```http
GET /api/v2/certificates/{cert_id}/lint?profile=rfc5280
GET /api/v2/certificates/lint/status
GET /api/v2/certificates/compliance
POST /api/v2/certificates/{cert_id}/submit-ct
POST /api/v2/certificates/export
```
- Reads need `read:certificates`. `lint` checks one stored certificate against `profile` (`rfc5280` by default, `cabf` or `etsi`; `400` for another); `422` when the certificate cannot be linted. `lint/status` reports which linters are available and the accepted `profiles`. `compliance` returns `average_score`, the grade `distribution` (`A+` to `F`) and `total` over the active certificates, named in `population` as on `/dashboard/compliance`, scored in SQL from the stored key, signature hash, SANs and dates.
- `submit-ct` (`write:certificates`) submits the certificate to the configured Certificate Transparency logs and returns the `logs` that accepted it with their `timestamp`. `400` when CT is not enabled in the [settings](#certificate-transparency), no valid log is configured, the certificate has no PEM, or no log accepted it.
- `POST /certificates/export` is the body form of `GET /certificates/export`: `format` (`pem` or `p7b`, else `400`), `password` and `include_chain`; `404` when there is nothing to export. The bulk export carries public certificates only, so `password` and `legacy` are ignored there, and `include_chain` is checked as a boolean (`400` otherwise) but adds nothing: the answer then carries `X-Chain-Incomplete: not-included`, and `require_chain` answers `400`. The exports of all or several CAs and `POST /certificates/bulk/export` do the same.

### Catalogs
```http
GET /api/v2/eku/known
GET /api/v2/revocation-reasons
GET /api/v2/export/password-policy
```
`eku/known` (`read:certificates`) returns the catalog of well-known Extended Key Usage OIDs. `revocation-reasons` (`read:certificates`) returns `reasons`, the CRLReason names the revocation routes accept (RFC 5280 section 5.3.1). `export/password-policy` (any authenticated user) returns `min_length` and `max_length`, the length rule every export route applies to its password.

---

## User Certificates (mTLS)

Manage mTLS client certificates enrolled via the Account page. These certificates are stored in the main `certificates` table (with `cert_type='usr_cert'`) and linked to users via `auth_certificates`.

**Permissions**: `read:user_certificates`, `write:user_certificates`, `delete:user_certificates`  
**Ownership**: admins, operators and auditors see all user certificates; other accounts see only their own.

### List User Certificates
```http
GET /api/v2/user-certificates
GET /api/v2/user-certificates?status=valid&page=1&per_page=50
```

**Query Parameters**:
| Param | Type | Description |
|-------|------|-------------|
| status | string | Filter by status: `valid`, `expiring`, `expired`, `revoked`, `chain_revoked` (repeatable; `valid` does not include `expiring`; `valid` and `expiring` leave out a certificate under a revoked CA, which `chain_revoked` selects). Applied before paging: `total` and `pages` count the matching rows only; an unknown value answers `400` |
| search | string | Name, subject or serial contains |
| sort_by | string | `created_at` (default), `name`, `valid_until`, `last_used_at`, `owner` (login), `status` (expired, expiring, valid, revoked, then a certificate no longer found); see [Sorting](#sorting) |
| sort_order | string | `asc` or `desc` (default); rows with no value in the sorted column come last in both directions |
| page | int | Page number (default: 1) |
| per_page | int | Items per page (default: 25) |

**Response** `200`:
```json
{
  "data": {
    "items": [
      {
        "id": 1,
        "cert_id": 52,
        "common_name": "admin@mtls",
        "cn": "admin@mtls",
        "status": "valid",
        "days_remaining": 364,
        "has_private_key": true,
        "chain_status": null,
        "created_at": "2026-02-20T19:05:19",
        "not_valid_after": "2027-02-20T19:05:19",
        "issuer": "CN=example.com,O=Example Org",
        "username": "admin"
      }
    ],
    "total": 1,
    "page": 1,
    "per_page": 50
  }
}
```

### User Certificate Stats
```http
GET /api/v2/user-certificates/stats
```

**Response** `200`:
```json
{
  "data": {
    "total": 5,
    "valid": 3,
    "expiring": 0,
    "expired": 1,
    "revoked": 1,
    "chain_revoked": 0
  }
}
```

An item's `chain_status` is `{status: "revoked" | "broken", revoked_ca, own_chain}` when its CA sits under a revoked chain, as in the certificates list, else null. mTLS refuses the sign-in when the revoked CA is on the CA's own chain; one met only on a path served through a cross-certificate is reported, not enforced. Such a certificate, neither revoked nor expired, is counted as `chain_revoked`, out of `valid` and `expiring`.

### Get User Certificate
```http
GET /api/v2/user-certificates/{id}
```

**Response** `200`: Full certificate details including `common_name`, `cn`, `days_remaining`, `key_algorithm`, `signature_algorithm`, `serial_number`, `fingerprint`.

### Export User Certificate
```http
GET /api/v2/user-certificates/{id}/export?format=pem&include_chain=true
POST /api/v2/user-certificates/{id}/export
{"format": "pkcs12", "password": "mypassword", "include_chain": true, "include_root": false}
```

Options are read as described under Export Certificate (where the options go). Options of this route: those of the table below and `chain_variant`. A GET returns no key: its `include_key` defaults to false, and a request for a key there (`include_key=true`, `format=key`, `pkcs12`, `p12`, `pfx`, `jks`) answers `400`. With `format=pem` and `include_key`, a `password` (POST) encrypts the key as PKCS#8; without one the key is written in clear. `password` is not read when the output carries no private key (it is not checked either), the same rule applies to the ones that are read (400 for a value that is not a string, or outside 8 to 256 characters and 1023 bytes in UTF-8), and `legacy` applies to `pkcs12` only (a JKS keeps the Sun key protector and its SHA-1 integrity digest). Each export is audited as `user_certificate_exported`; an export of the key alone also writes `private_key_exported`.

**Query Parameters**:
| Param | Type | Description |
|-------|------|-------------|
| format | string | `pem` (default), `der`, `pkcs7` (or `p7b`), `key` (the private key alone, `.key`), `pkcs12` (`p12`, `pfx`) or `jks`; any other value is `400` |
| include_key | bool | Include private key (default: true in a POST, false for `der`, `pkcs7`, `p7b`, and false for a GET; `true` in a GET or with those formats is `400`) |
| include_chain | bool | Include CA chain (default: true, false for `der` and `key`; `true` with `der` is `400`) |
| include_root | bool | Include the final self-signed Root CA when the chain is included (default: false) |
| require_chain | bool | `409` instead of an incomplete chain, told in the response headers otherwise, as under Export Certificate (default: false) |
| password | string | POST only. PKCS12 and JKS password (required, min 8 chars); optional for `key`, where it encrypts the key as PKCS#8 |
| legacy | bool | POST only. PKCS12 compatibility profile, 3DES/SHA-1 instead of AES-256/SHA-256 (default: false) |

**Response** `200`: Binary file download with `Content-Disposition` header. A name that is not ASCII is sent as an ASCII `filename` fallback plus `filename*=UTF-8''<percent-encoded name>` (RFC 6266); every export route named after an object does the same (a CRL keeps its ASCII name).

> **Note**: Auditors are explicitly blocked from exporting user certificates.

### Revoke User Certificate
```http
POST /api/v2/user-certificates/{id}/revoke
```

**Body**:
```json
{
  "reason": "unspecified"
}
```

**Reason values**: the RFC 5280 names listed by `GET /api/v2/revocation-reasons` (`unspecified`, `keyCompromise`, `cACompromise`, `affiliationChanged`, `superseded`, `cessationOfOperation`, `certificateHold`, `privilegeWithdrawn`, `aACompromise`), case-insensitive; snake_case spellings such as `key_compromise` are accepted too.

**Response** `200`:
```json
{
  "message": "Certificate revoked successfully",
  "data": { ... }
}
```

### Delete User Certificate
```http
DELETE /api/v2/user-certificates/{id}
```

**Response** `204`: No content.

> **Note**: Requires `delete:user_certificates` (admins and operators). The certificate is revoked first, so the removal is published on the CRL and OCSP, then the `auth_certificates` link and the certificate are deleted. Unless the caller is an administrator, the request is refused while a policy requires approval to revoke the certificate.

---

## Certificate Signing Requests

### List CSRs
```http
GET /api/v2/csrs
GET /api/v2/csrs?status=pending&page=1&per_page=50
```
Both CSR lists (this one and the [history](#csr-history-signed-csrs)) take `search` (subject, alternative names, description, requester) and sort by `sort_by`: `created_at` (default, with `sort_order` `desc`), `id`, `cn`, `requester`, `key_type`, `signed_at`, `valid_to`; see [Sorting](#sorting).

### Generate CSR
```http
POST /api/v2/csrs
Content-Type: application/json

{
  "cn": "server.example.com",
  "organization": "My Company",
  "country": "US",
  "state": "California",
  "locality": "San Francisco",
  "key_type": "EC P-256",
  "sans": ["DNS:server.example.com", "IP:192.168.1.10"]
}
```

UCM generates the key pair and keeps the private key. The subject takes `cn` (required), `organization`, `department` (OU), `country`, `state`, `locality` and `email` (a string, trimmed, an ASCII address); each is validated and a refused value answers `400`. `key_type` is `RSA 2048`, `RSA 3072`,
`RSA 4096`, an EC curve (`EC P-256`, `EC P-384`, `EC P-521`, Brainpool), or `ML-DSA-44`,
`ML-DSA-65` or `ML-DSA-87`; an unknown value answers `400`. To submit an existing CSR, use
`POST /api/v2/csrs/upload` below.

`related_to` (certificate id) adds an RFC 9763 relatedCertRequest signed by the key of that
certificate A, which UCM must hold; a revoked or unknown A, or one without its key, answers `400`.
It requires the `read:private_keys` permission (`403` otherwise); an A that is an RA certificate
(source `scep_ra`) answers `403`, its key signing nothing outside its profile. Each use of A's key is
audited as `certificate_key_used` on A.

### Get CSR Details
```http
GET /api/v2/csrs/{csr_id}
```

### Sign CSR (Issue Certificate)
```http
POST /api/v2/csrs/{csr_id}/sign
Content-Type: application/json

{
  "ca_id": 2,
  "validity_days": 365,
  "template_id": 1
}
```

`custom_extensions` adds extensions to the template's, as on `POST /api/v2/certificates`; the template's apply to end-entity certificates only. Extensions the CSR itself asks for outside the usual ones are not copied. `validity_seconds` sets an exact duration (see Issue Certificate), here and in Bulk Sign CSRs; an approval queued for it issues that duration.

A CSR carrying a relatedCertRequest (RFC 9763), here or through ACME, EST or WSTEP, issues a
certificate linked to the A it names. A must be held here, valid, unrevoked and an end-entity
certificate issued by a CA of this instance whose chain passes RFC 5280 path checks now (validity,
`cA`, `pathLenConstraint`, `keyCertSign`), the request must be at most 7 days old and verify with
A's key, and the new certificate may assert no key usage or EKU that A lacks; otherwise `400`.
A request serves the first key it is presented with: the same key again (a retried enrollment) is
accepted, another key is refused with `400`. A's own link moves to the newest such certificate; the previous one keeps
naming A but no longer revokes or renews with it.

### Preview the Names of a Signed CSR
```http
POST /api/v2/csrs/preview-sans
Content-Type: application/json

{
  "pem": "-----BEGIN CERTIFICATE REQUEST-----...",
  "cert_type": "server",
  "template_id": 1,
  "san_ip": ["192.0.2.10"]
}
```

Returns the Subject Alternative Names a certificate signed from `pem` would carry with the same
`cert_type`, `template_id` and added names as `POST /api/v2/csrs/{csr_id}/sign`, by the same rule:
the CSR's own names, the subject's emailAddress, the names its CN implies when the CSR has none,
the names added, then the template's SAN types. Nothing is stored. Each name is `"TYPE:value"`,
as `san_entries`: `{"sans": ["DNS:www.example.com", "Email:ops@example.com", "IP:192.0.2.10"]}`.
It needs `write:csrs` and `write:certificates`, plus `write:cas` for `intermediate_ca` (`403`);
a request whose names the signature would refuse is answered `400` with its reason.

### Delete CSR
```http
DELETE /api/v2/csrs/{csr_id}
```

### Upload CSR (Multipart)
```http
POST /api/v2/csrs/upload
Content-Type: application/json

{
  "pem": "-----BEGIN CERTIFICATE REQUEST-----\n...",
  "name": "My Server CSR"
}
```

### Import CSR (File Upload)
```http
POST /api/v2/csrs/import
Content-Type: multipart/form-data

file: <CSR file>
name: "My Server CSR"
```

`pem_content` and `name` may also be sent as form fields (multipart or URL-encoded) instead of a file. For a JSON body, use `POST /api/v2/csrs/upload` with `pem` and `name`.

### CSR History (Signed CSRs)
```http
GET /api/v2/csrs/history
GET /api/v2/csrs/history?page=1&per_page=50
```

### Export CSR
```http
GET /api/v2/csrs/{csr_id}/export
```

Returns the CSR as a PEM file download.

### Attach Private Key to CSR
```http
POST /api/v2/csrs/{csr_id}/key
Content-Type: application/json

{
  "key": "-----BEGIN PRIVATE KEY-----\n...",
  "passphrase": "optional-passphrase"
}
```

### Bulk Sign CSRs
```http
POST /api/v2/csrs/bulk/sign
Content-Type: application/json

{
  "ids": [1, 2, 3],
  "ca_id": 2,
  "validity_days": 365
}
```

**Response:**
```json
{
  "data": {
    "success": [1, 2],
    "failed": [{"id": 3, "error": "Already signed"}]
  }
}
```

A request that met another write on SQLite is listed in `failed` with the error `The database is busy with another write: retry shortly.`: nothing was stored for it, and the requests after it are still signed. Send it again.

### Bulk Delete CSRs
```http
POST /api/v2/csrs/bulk/delete
Content-Type: application/json

{
  "ids": [1, 2, 3]
}
```

### CSR Export (body form) and Resubmission
```http
POST /api/v2/csrs/{csr_id}/export
Content-Type: application/json

{ "format": "csr" }
```
Permission `read:csrs`. `format` is `csr` (default) or `key` (the private key, with an optional `password` for an encrypted export, which follows the shared export password rule: 8 to 256 characters, `400` otherwise; an empty one means an unencrypted key). With `format=csr` a `password` is ignored: a request holds no secret. Options are read as described under Export Certificate (where the options go). Options of this route: `format` and, in a POST body, `password`. `GET /api/v2/csrs/{csr_id}/export?format=key` returns the key in clear; a password goes in a POST body only. `400` when the CSR has no private key for `key`; `404` for an unknown CSR.

```http
POST /api/v2/csrs/{csr_id}/resubmit
```
Permissions `write:csrs` and `read:certificates`. Puts a signed request back in the pending list so it can be signed again. `201` with the new pending request, `200` when one is already pending, `400` when the stored request cannot be read, `404` when the signed request is not found.

---

## Templates

### List Templates
```http
GET /api/v2/templates
```

### Create Template
```http
POST /api/v2/templates
Content-Type: application/json

{
  "name": "Web Server",
  "description": "Template for web server certificates",
  "validity_days": 365,
  "key_size": 2048,
  "key_usage": ["digitalSignature", "keyEncipherment"],
  "extended_key_usage": ["serverAuth"],
  "basic_constraints": {
    "ca": false
  }
}
```

`validity_seconds` (see Issue Certificate) stores an exact duration; reads return both,
`validity_seconds` (the duration) and `validity_days` (it rounded up to whole days), and the
export carries `validity_seconds` only for a duration that is not whole days (`null` otherwise).
An update with `validity_days` alone equal to the stored day count keeps the exact duration;
another day count replaces it, and `"validity_seconds": null` keeps the days alone.

`key_type` is a registry label (`RSA-2048`, `RSA-3072`, `RSA-4096`, `EC-P256`, `EC-P384`,
`EC-P521`, `EC-BP256`, `EC-BP384`, `EC-BP512`, `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87`). Other
spellings of these keys (`EC P-384`, `secp384r1`, `RSA 2048`) are normalised; an unknown key
answers `400`. `digest` is the issuing CA's signing hash, so it still applies to an
ML-DSA key under an RSA or EC CA, and an ML-DSA CA ignores it.

**qcStatements and policy OIDs (ETSI EN 319 412-5).** `extensions_template` accepts two optional keys, validated on create, update and import:

```json
"extensions_template": {
  "certificate_policies": ["0.4.0.194112.1.2"],
  "qc_statements": {
    "compliance": true,
    "type": "esign",
    "sscd": true,
    "pds": [{"url": "https://pki.example.com/pds-en.pdf", "language": "en"}],
    "retention_period": 15,
    "limit_value": {"currency": "EUR", "amount": 10000, "exponent": 0},
    "semantics": "eidas-natural"
  }
}
```

- `certificate_policies`: up to 20 dotted OIDs, added after the CA's CPS policy. At most one of the CA/Browser Forum reserved OIDs, `2.23.140.1.2.1` (DV), `2.23.140.1.2.2` (OV), `2.23.140.1.2.3` (IV) and `2.23.140.1.1` (EV) (BR 7.1.2.7.9): two, or anyPolicy (`2.5.29.32.0`) beside one, answer `400` on create and update, and skip the template on import. That OID is issued first instead; when the CA's own policy is anyPolicy, or another reserved OID, the CA's CPS URI is attached to it and the CA's policy is left out, anyPolicy never being issued beside it, even from a template stored with it. UCM does not check that the certificate meets the requirements the OID asserts: `GET /api/v2/certificates/{id}/lint?profile=cabf` does.
- `qc_statements`: `compliance` is QcCompliance and `cc_legislation` (ISO 3166 country codes, QcCClegislation) names the non-EU legal framework of a qualified certificate, left out for an EU one; `type` is `esign`, `eseal` or `web`; `pds` entries need an `https` URL and a two-letter language, at most one per language, and an EU qualified certificate (QcCompliance without QcCClegislation) needs one in English; `semantics` is `natural`, `legal`, `eidas-natural` or `eidas-legal` (RFC 3739 semantics identifier). Unknown keys are refused.
- Certificates issued from the UI, Sign CSR (single and bulk), ACME, SCEP, WSTEP (the template it matched) and approvals carry both; renewals keep them, a policy OID only while the template still lists it. EST and mTLS enrollment, which use no template, do not add them. `GET /api/v2/certificates/{id}` decodes the extension under `extensions.qc_statements`, and `GET /api/v2/certificates/{id}/lint?profile=etsi` runs the ETSI EN 319 412 checks.

**Custom extensions (#437).** `custom_extensions` adds extensions UCM does not model, each given by its OID and the DER bytes of its value:

```json
"custom_extensions": [
  {"oid": "1.3.6.1.4.1.99999.1", "critical": false, "value": "0c0568656c6c6f"}
]
```

- `value` is the DER encoding of the extension value (the content of `extnValue`) in hex; colons and spaces are ignored. `value_base64` may be given instead. It must be a single DER element (tag, minimal definite length, content of that length); UCM checks nothing more and copies the bytes as they are. Stored and returned as lowercase hex in `value`.
- `critical` defaults to `false`. A client that does not recognise a critical extension must reject the certificate (RFC 5280, section 4.2): mark one critical only when every relying party understands it.
- `400` for an OID that is not dotted (`1.2.840...`), an empty value, a value above 4096 bytes, more than 20 entries, the same OID twice, or an extension UCM sets itself or parses (basic constraints, key usage, extended key usage, names, key identifiers, CRL distribution points, authority and subject information access, certificate policies, name constraints, TLS feature, OCSP no-check, SCT, qcStatements, relatedCertificate, the Microsoft template and SID extensions...): those keep their dedicated settings. The rule is "set by UCM or parsed by the X.509 library": any other OID is accepted, an unparsed `2.5.29.x` included.
- `[]` clears the list. Duplicate, export, import and backups carry it. A stored list that no longer validates (a restored or hand-edited row) is reported in `custom_extensions_error`, and issuance from the template is refused until it is fixed: `400` with the reason for an operator, `serverInternal` without the template's name for an ACME client, `badRequest` for SCEP (RFC 8894 has no server-side failInfo).
- Certificates issued from the template carry the list: issue form, Sign CSR (single and bulk, end-entity certificates only), ACME profiles bound to the template, SCEP profiles, WSTEP (the matched template) and approvals. EST and mTLS enrollment use no template and add none.

**Common name pattern (Windows enrollment).** `subject_cn_pattern` (text, at most 255 characters, `null` or blank for none) and `subject_cn_keep_path` (boolean, default `false`) set the CN of certificates issued over the WSTEP Kerberos binding, and of their renewals, for a template whose subject UCM builds: a computer type (`web_server`, `vpn_server`, `vpn_client`, `ocsp_signing`) or one with `ad_derived_subject`.

- Variables in braces, read from the requester's directory object: `{hostname}` and `{fqdn}` for a computer type; `{username}`, `{upn}`, `{mail}`, `{displayName}`, `{givenName}` and `{surname}` for a user template; `{domain}` and `{realm}` for both. `{{` and `}}` are literal braces.
- `400` on create, update and import (where the template is skipped with the reason) for an unknown variable, a variable of the other kind, a stray brace, a control character, or a pattern on a template whose requester supplies the subject. An update is judged on the template it leaves: changing `template_type` or `ad_derived_subject` under a pattern is refused the same way.
- Saving does not check that a pattern tells accounts apart; issuance does. A subject built by the pattern that a certificate of the same CA, whatever its status, already carries without the requester's SID in its SID extension is refused at issuance, renewal and approval (see the Administrator Guide, "Windows enrollment: common name pattern").
- Duplicate, export, import and backups carry both fields. With a pattern, the policy announces the template's SAN flags without the subject flag (`0x08000000` for a computer, `0x02000000` for a user).

### Get Template
```http
GET /api/v2/templates/{template_id}
```

### Update Template
```http
PUT /api/v2/templates/{template_id}
Content-Type: application/json

{
  "name": "Updated Web Server",
  "validity_days": 730
}
```

### Delete Template
```http
DELETE /api/v2/templates/{template_id}
```

### Bulk Delete Templates
```http
POST /api/v2/templates/bulk/delete
Content-Type: application/json

{
  "ids": [1, 2, 3]
}
```

### Export Single Template
```http
GET /api/v2/templates/{template_id}/export
```

Returns the template as a JSON file.

### Export All Templates
```http
GET /api/v2/templates/export
```

Returns all templates as a JSON array.

### Import Templates
```http
POST /api/v2/templates/import
Content-Type: multipart/form-data

file: <template JSON file>
update_existing: true
```

`json_content` may also be sent as a form field instead of a file. `update_existing` is a form field whose value `true` enables updates. A JSON request body is not read.

**Response:**
```json
{
  "data": {
    "imported": 2,
    "updated": 1,
    "skipped": 0
  }
}
```

### Duplicate a Template
```http
POST /api/v2/templates/{template_id}/duplicate
```
Permission `write:templates`. Creates a copy named `<name> (Copy)` (numbered when that name is taken); `201`, `404` for an unknown template.

---

## Trust Store

### List Trusted Certificates
```http
GET /api/v2/truststore
```

### Add Trusted Certificate
```http
POST /api/v2/truststore
Content-Type: application/json

{
  "certificate_pem": "-----BEGIN CERTIFICATE-----\n...",
  "name": "External Root CA",
  "description": "Third-party CA for partner integration"
}
```
The trust store holds certificates only: an entry that contains a private key (any `... PRIVATE KEY` block, encrypted or not, or a PuTTY key file) is refused with `400` and `A trust store holds certificates only; remove the private key`, and so is an entry with a `CERTIFICATE` (or legacy `X509 CERTIFICATE`) block that cannot be read or is left open; other blocks and the text around are left out. A certificate offered under the legacy label is stored and returned under `CERTIFICATE`. The entry is judged and fingerprinted by its first certificate and stored as its certificates re-encoded in PEM; other text is dropped. `certificate_pem` in the list and the detail holds only certificates. The same rules apply to the file upload below.

### Get Trusted Certificate
```http
GET /api/v2/truststore/{cert_id}
```

### Delete Trusted Certificate
```http
DELETE /api/v2/truststore/{cert_id}
```

### Sync with System
```http
POST /api/v2/truststore/sync
```

### Trust Store Statistics
```http
GET /api/v2/truststore/stats
```

**Response:**
```json
{
  "data": {
    "total": 25,
    "root_ca": 10,
    "intermediate_ca": 12,
    "expired": 3,
    "valid": 22
  }
}
```

### Import Trusted Certificate (File Upload)
```http
POST /api/v2/truststore/import
Content-Type: multipart/form-data

file: <certificate file>
name: "External Root CA"
purpose: "root_ca"
description: "Third-party CA"
notes: "Optional notes"
```
A PEM or DER file; a file that contains a private key is refused with `400` as above.

### Trust Store Bulk Operations
```http
POST /api/v2/truststore/add-from-ca/{ca_refid}
POST /api/v2/truststore/bulk/delete
GET /api/v2/truststore/expiring?days=90
GET /api/v2/truststore/export?format=pem&purpose=all
```
- `add-from-ca` (`write:truststore`) adds a managed CA's certificate. Optional body `purpose` (default `root_ca` for a root, else `intermediate_ca`) and `notes`. `201`; `409` when it is already there, `400` when the CA awaits its certificate or the purpose is invalid, `404` for an unknown CA.
- `bulk/delete` (`delete:truststore`) takes `{"ids": [1, 2]}` (a non-empty list of at most 100) and returns `success` (the removed ids) and `failed` (`{id, error}`).
- `expiring` (`read:truststore`) lists trusted certificates expiring within `days` (default 90).
- `export` (`read:truststore`) downloads a bundle: `format` `pem` (default) or `p7b`, `purpose` filters (default `all`; repeat it to keep several purposes) and `expiry` (`expired`, `expiring` or `valid`, repeatable, `400` for another value; under a day left counts as expired and up to 90 days as expiring, as the page lists them). `404` when nothing matches. Unreadable entries are skipped and named in `X-Skipped-Certificates` and `X-Skipped-Certificates-Count` (first 100 ids and the total); `404` also when none is readable, with `details.skipped` (the first 100) and `details.skipped_count` (the total).

---

## ACME Server

### Get Settings
```http
GET /api/v2/acme/settings
```
`account_key_types` (`GET` only) lists the key types [an account](#acme-server-accounts) can be created with: ML-DSA-44, ML-DSA-65 and ML-DSA-87 are among them when the server has ML-DSA and FIPS mode allows it.

`signing_ca` (`{id, name}`) is the CA that signs the orders today: the one chosen (`issuing_ca_id`), else the first intermediate able to sign that is not hidden from the issuance pickers (`issuance_hidden`), is not in CA/Browser Forum mode and has no name constraints nor an extended key usage without server authentication, nor extensions that cannot be read, on it or on an intermediate above, else the first able to sign, a root included. It is `null` when the chosen CA cannot sign, or when none can.

### Update Settings
```http
PATCH /api/v2/acme/settings
Content-Type: application/json

{
  "enabled": true,
  "issuing_ca_id": 2,
  "profiles": {
    "mtls": {
      "description": "client certificate",
      "validity_days": 30,
      "digest": "sha256",
      "template_id": 4
    }
  }
}
```

The duration of a certificate comes from its profile, and a [policy](#create-policy) decides which orders wait for an approval. `validity_days` at the top level and `require_approval: false`, shown here before 3.14, are still accepted and do nothing; `require_approval: true` answers `400`.

`profiles` holds the certificate profiles advertised in the ACME directory (draft-ietf-acme-profiles), keyed by the name a client sends in `profile`. `template_id` (optional) binds a certificate template: its key usage and extended key usage govern every certificate issued under the profile, while validity and digest stay those of the profile. CA templates and templates carrying OCSP signing, timestamping, any-purpose or smartcard logon EKUs are refused (400), and a bound template cannot be deleted until the profile is unbound. `GET` returns the profiles with `template_id` (null when unbound).

A profile's duration is `validity_days` or `validity_seconds` (at least 60, ending before 9999-12-31T23:59:59Z; the seconds serve a certificate shorter than a day); given together they must agree, else `400`. `GET` returns both, `validity_seconds` being the duration and `validity_days` its ceiling in days. A profile sent back with `validity_days` alone, equal to the stored one, keeps its seconds; other days, or `"validity_seconds": null`, replace them. A newOrder whose `notAfter` leaves less than 60 seconds after `notBefore` (or now) is `malformed`, and so is one past the profile's duration (plus the 15 minutes of backdating). The ARI window (`/acme/renewalInfo/{certid}`, RFC 9773) always falls inside the certificate's life: it is centred on the renewal lead time, at most a third of the lifetime before notAfter, and spans at most a sixth of the lifetime either side, so a one-hour certificate is told to renew in its second half.

`"revoke_superseded": true`, sent with `"revoke_on_renewal": true`, also revokes the certificates of the server that a later order replaced. For anyone but an administrator, those whose revocation a policy submits to approval stay valid. The answer and the audit entry count both: `revoked_count` and `held_count`.

### Alternate chains (RFC 8555 section 7.4.2)
```http
POST /acme/cert/{order_id}
POST /acme/cert/{order_id}/alt/{variant}
```

The certificate is served with the default chain (`auto`: the served cross-certificate when there is one,
otherwise the primary chain). Every other servable chain is offered in a `Link: <.../acme/cert/{order_id}/alt/{variant}>;rel="alternate"`
header, `variant` being `primary` or `cross:<id>`. The alternate route applies the same checks as the main
one (account, ownership, order state, exact URL, JWS) and answers `404` for a chain that is not offered.
A client picks one with `certbot --preferred-chain`, which matches the CN of the issuer of the topmost
certificate; `auto` is tried first.

### Get Statistics
```http
GET /api/v2/acme/stats
```
`read:acme`. Counts of the ACME server: `total_orders`, `pending_orders`, `valid_orders`, `invalid_orders`, `active_accounts`, `total_accounts`, `local_domains`, `eab_credentials`, `devices` and `issued_certificates`, with the [last operation and failure](#last-operation-and-last-failure).

#### Last operation and last failure
The `stats` routes of ACME, SCEP, EST and the TSA answer `last_operation_at` and `last_failure_at`: when the protocol last served or refused a client, and when it last refused one (ISO 8601, UTC, `null` when there is none). A change of settings is not an operation.

### List ACME Accounts
```http
GET /api/v2/acme/accounts?page=1&per_page=100&sort_by=created_at&sort_order=desc
```
`data` is the list of accounts; `meta` carries `total`, `page` and `per_page` (default 100, 100 at most). `sort_by`: `created_at` (default, newest first), `account_id`, `status` (valid, deactivated, revoked), `contact`, `orders` (the number of orders); see [Sorting](#sorting).

### List ACME Orders
```http
GET /api/v2/acme/orders
GET /api/v2/acme/orders/{order_pk}
```
The list filters on `status` and `domain`, pages with `page` and `per_page` (default 50) and sorts by `sort_by`: `created_at` (default, newest first), `expires`, `status` (pending, ready, processing, valid, invalid), `account`, `domain`; see [Sorting](#sorting). `meta.states` counts the orders per status, for the `domain` asked and whatever the `status`. The second form reads one local order (`read:acme`), whatever its age; 404 when it does not exist. It adds `csr`, the request its client sent: `pem` and `key_type`, or `null` before the client finalizes; the list does not carry it.

### ACME Proxy Upstream Account
The proxy's upstream account is a CA account of the [ACME Client](#acme-client-lets-encrypt) (`acme_account_id`, or the one selected as proxy account).

```http
POST /api/v2/acme/client/proxy/register
Content-Type: application/json

{
  "email": "admin@example.com",
  "acme_account_id": 1
}
```
Permission `write:acme`. Registers the upstream account with its CA. `email` falls back to the account's own; it must be a valid address on a public domain (`400` for `.local`, `.lan`, `.internal`). `502` when the upstream CA refuses the registration. Returns `registered`, `email`, `account_url`, `acme_account_id` and `account`.

```http
POST /api/v2/acme/client/proxy/unregister
```
Permission `write:acme`. Body `acme_account_id` optional. Clears the upstream registration (the account row stays). Returns `registered: false`.

```http
POST /api/v2/acme/client/proxy/test-connection
```
Permission `write:acme`. Body `acme_account_id` or `url` optional (otherwise the proxy account's directory). The URL passes the [upstream ACME directory](#upstream-acme-directory-urls) check (`400`, `details.field` names the body field the URL came from, `url`, `acme_account_id` or `proxy_acme_account_id`, and is absent when the URL came from the settings); a host the DNS does not resolve is a failed test with `details.reason` `unreachable`, and a redirect to a refused address one with `loopback_blocked` or `forbidden_target`. Returns `connected`, `ca_name`, `directory_url`, `terms_of_service`, `website`, `eab_required` and `endpoints`; a directory that cannot be fetched is a failed [connection test](#connection-tests) (`400`).

### ACME Server Accounts
`{account_id}` is the numeric id or the RFC 8555 account id. Unknown accounts answer `404`.

```http
POST /api/v2/acme/accounts
Content-Type: application/json

{ "email": "ops@example.com", "key_type": "...", "agree_tos": true }
```
Permission `write:acme`. `email` is required (`400`); `key_type` is one of the `account_key_types` of the [settings](#get-settings), `RSA-2048` by default (`400` lists them); an existing email answers `409`.

```http
GET /api/v2/acme/accounts/{account_id}
PATCH /api/v2/acme/accounts/{account_id}
DELETE /api/v2/acme/accounts/{account_id}
POST /api/v2/acme/accounts/{account_id}/deactivate
GET /api/v2/acme/accounts/{account_id}/orders
GET /api/v2/acme/accounts/{account_id}/challenges
```
`GET` (account, orders, challenges) needs `read:acme`. `PATCH` needs `write:acme` and a string `email` (the contact address; `400` when absent or too long). `DELETE` needs `delete:acme` and removes the account with its orders, authorizations and challenges. `deactivate` needs `write:acme`.

### ACME Server Orders and History
```http
DELETE /api/v2/acme/orders/{order_pk}
POST /api/v2/acme/orders/purge
GET /api/v2/acme/history?source=all
```
`DELETE` (`delete:acme`) removes one local order with its authorizations and challenges (`404` when unknown). `purge` (`delete:acme`) runs the expired-order purge now and returns the counts of orders, authorizations and challenges removed. `history` (`read:acme`) lists certificates issued through ACME, local and external CAs; `source` filters: `acme` (UCM's own server), `external` (UCM as the client of an outside CA: the sources `acme_client` and `letsencrypt`, which can also be asked one by one) or `all` (default, also for any other value). `history` filters on `status` (`valid` or `revoked`), `ca` (an issuer name listed in `meta.cas`) and `search`, sorts by `sort_by` (`common_name`, `valid_to`, `source`, `status`, `created_at`; `status` puts valid before revoked) and `sort_order` (rows with no value come last in both directions), and pages with `page` and `per_page` (default 50, 100 at most); `meta` carries `total` and `cas`.

### Attested Devices
Devices allowed to obtain a certificate by ACME device attestation (`device-attest-01`, an IETF draft). See the
[administration guide](ADMIN_GUIDE.md#acme-device-attestation-apple-devices).

```http
GET /api/v2/acme/devices?search=C02&enabled=true&page=1&per_page=50
POST /api/v2/acme/devices
GET /api/v2/acme/devices/{device_id}
PATCH /api/v2/acme/devices/{device_id}
DELETE /api/v2/acme/devices/{device_id}
POST /api/v2/acme/devices/import
GET /api/v2/acme/devices/settings
PATCH /api/v2/acme/devices/settings
```
Reads need `read:acme`, writes and the import `write:acme`, `DELETE` `delete:acme`.

- The list answers `items` and `meta` (`page`, `per_page`, `total`, and `states`, the `enabled` and `disabled` devices the search finds, whatever the `enabled` filter); `search` looks in the identifier and the name, `enabled` takes `true` or `false`, `sort_by` one of `created_at` (default, newest first), `name`, `identifier`, `enabled`, `last_issued_at`. Each item carries `last_certificate_id`.
- `POST` body: `identifier` (serial number or UDID, 255 bytes at most, no slash, its case kept) and `name` (the CN of the certificates, 64 bytes at most in UTF-8: an accented letter takes two) required; `san_dns` and `san_email` (lists, 20 names each at most) and `enabled` (a boolean, default `true`) optional. `409` when the identifier is already listed; `400` with `details.field` for a refused value.
- `PATCH` takes the same fields except `identifier`, which never changes (`400`).
- Reading one device adds `valid_certificates` (`id`, `serial_number`, `subject`, `valid_from`, `valid_to`). `DELETE` answers the same list: those certificates stay valid, `POST /api/v2/certificates/bulk/revoke` revokes them.
- `import` takes a CSV in the multipart field `file` (UTF-8, first line `identifier,name` with `san_email` and `san_dns` if needed, 1 MB and 5000 devices at most). It answers `imported`, `skipped` and `errors` (`{line, error}`, the first 100); a device already listed is skipped, never changed.
- `settings`: `enabled`, `issuing_ca_id` (id or refid), `profile` (the name of an ACME profile, empty for 90 days of client authentication) and `identifier_in_san` (default `false`). The answer adds `directory_url`, `problem` (why nothing can be issued now, or `null`) and `warnings` (`code`: `acme_disabled`, `ca_post_quantum`, `approval_policy`, `older_nodes`). `409` when the service is turned on while a running node of the cluster is older than 3.12 (`details.nodes`). `400` when the service is turned on, or the CA or profile changed, with a CA that cannot issue these certificates or a profile that does not grant client authentication.

The ACME side is `GET /acme/device/directory` and `POST /acme/device/new-account`, which answer `503` while the service is off, or while a running node of the cluster is older than 3.12; every other resource is the one of the ACME server. `PATCH /api/v2/acme/settings` answers `409` when `profiles` drops the profile the devices use.

### External Account Binding
```http
GET /api/v2/acme/eab-credentials?status=active
POST /api/v2/acme/eab-credentials
GET /api/v2/acme/eab-credentials/{cred_id}
PATCH /api/v2/acme/eab-credentials/{cred_id}
DELETE /api/v2/acme/eab-credentials/{cred_id}
GET /api/v2/acme/eab-required
PATCH /api/v2/acme/eab-required
PUT /api/v2/acme/eab-required
```
Reads need `read:acme`, writes `write:acme`, `DELETE` `delete:acme`. `POST` body: optional `label` (255 characters at most), `expires_in_days` (a whole number from 1 to 36500, or `null` for no end; `400` otherwise) and `allowed_domains` (a list of patterns, `["*"]` for any); the response carries the credential and, once only, its `hmac_key`. `PATCH` changes `allowed_domains` (never `null`) and `notes`. `DELETE` revokes an active credential (and its DNS UPDATE keys); a credential already revoked or used is deleted for good (`204`). The list never shows an `hmac_key`; it pages with `page` and `per_page` (default 200, 200 at most), `meta` carries `total`, and it sorts by `sort_by`: `created_at` (default, newest first), `label`, `kid`, `status`, `expires_at`, `used_at` (see [Sorting](#sorting)). `eab-required` reads or sets `{"eab_required": true}` (`eab_required` is required and a JSON boolean; `PATCH` and `PUT` are the same route).

`POST` and `PATCH` also take the restrictions of the accounts bound to the credential (#491); `null`, or absent at creation, restricts nothing:
- `allowed_validation_types`: a list among `dv`, `ov`, `iv`, `ev` and `none` (a certificate without a CA/Browser Forum reserved policy), case-insensitive. The type of an order is the one of the template bound to its ACME profile, else the one a CA in CA/Browser Forum mode adds, else the CA's own policy OID when it is a reserved one and the CA's CPS is enabled with a URI, else `none`. `[]` allows nothing.
- `allowed_profiles`: a list of ACME profile names; an order without a profile is allowed only by `null`. `[]` allows nothing.
- `quotas`: at most 20 rules `{"count": 10, "window_seconds": 600, "validation_type": null}`; `count` from 1 to 1,000,000, `window_seconds` from 1 to 315,360,000 (ten years), `validation_type` `null` for every type or one of the types above. Every rule applies; each counts the certificates issued to the bound accounts over the sliding window, renewals included.

Any other value answers `400` and changes nothing. Each credential of the list and of `GET` carries `quota_usage`: its rules, each with `used`, the certificates it counts now. On the ACME server, a type or profile not allowed refuses newOrder with `urn:ietf:params:acme:error:unauthorized` (`403`, RFC 8555 §6.7), and finalize too when it changed since the order (which becomes `invalid`); a quota reached refuses newOrder and finalize with `urn:ietf:params:acme:error:rateLimited` (`429`, RFC 8555 §6.6) and `Retry-After`, the seconds until the most constraining rule allows one more certificate; on finalize the order stays `ready`. Under a policy requiring approval, finalize checks the quota before opening a request: a quota already reached answers the same way and opens none. Requests awaiting approval do not count against the quota: an approval that would exceed it closes the request and the order becomes `invalid` with `rateLimited`. The ACME proxy applies `allowed_domains` only.

---

## SCEP

### Get Configuration
```http
GET /api/v2/scep/config
```

Response:
```json
{
  "data": {
    "enabled": true,
    "ca_id": 2,
    "ca_name": "Issuing CA",
    "auto_approve": false,
    "auto_approve_blocked": false,
    "no_challenge_allowed": false,
    "challenge_validity": 24
  }
}
```
`auto_approve_blocked` is true when auto-approval is on and the configured CA has no challenge: every new enrollment on the default endpoint is then refused. `no_challenge_allowed` is true when `UCM_SCEP_ALLOW_NO_CHALLENGE` lets auto-approval run without a challenge.

### Update Configuration
```http
PATCH /api/v2/scep/config
Content-Type: application/json

{
  "enabled": true,
  "ca_id": 2,
  "auto_approve": false,
  "challenge_validity": 24
}
```
Turning `auto_approve` on, or changing `ca_id` while it is on, toward a CA that has no challenge answers `400` with `details.reason` `scep_challenge_required`, `details.field` `auto_approve` and `details.ca_id`, and changes nothing: generate the CA's challenge first. A setting already saved so is kept while the request changes neither. An expired challenge is not checked here.

### Get Statistics
```http
GET /api/v2/scep/stats
```
`read:scep`. Returns the requests, `total`, `pending`, `approved` and `rejected`, with the [last operation and failure](#last-operation-and-last-failure).

### List Requests
```http
GET /api/v2/scep/requests
GET /api/v2/scep/requests?status=pending&search=host&page=2&per_page=50
GET /api/v2/scep/requests/{request_id}
```
The list is newest first and paged: `page` and `per_page` (default 50, 100 at most), `meta` carries `total` and `total_pages`; `sort_by` takes `created_at` (default), `status` (pending, approved, rejected), `subject`, `transaction_id` or `client_ip` (see [Sorting](#sorting)); `status` (repeatable: `pending`, `approved` or `rejected`, `400` for any other value) and `search` (subject, transaction ID or client address) filter before the page is cut. The last form reads any one request (`read:scep`), 404 when it does not exist, with `terms`, what approving it would issue, and `terms_error`, why it cannot be told, as `request_summary` gives them for an [approval request](#get-approval-request): both `null` once decided, or while a policy holds it, its approval request telling them. Each carries `names`, every name it asks for as `TYPE:value` (empty when its CSR does not read), and `held_by`: `null`, or the policy that holds it while it is pending (`approval_id`, `policy_name`, `trigger_names`).

### Approve Request
```http
POST /api/v2/scep/{request_id}/approve
Content-Type: application/json

{
  "terms_digest": "5e0c..."
}
```
`terms_digest`, optional, is the `terms.digest` that was read, empty when it could not be told: when the request would now issue something else, the answer is `409` with the type `urn:ucm:problem:approval-terms-changed`, and nothing is signed.

An issuance the CA refuses answers `409` with its reason and the request stays pending; a refusal
of the CA/Browser Forum mode has the type `urn:ucm:problem:cabf-refused` and lists its violations
in `details`, as on the direct routes.

### Reject Request
```http
POST /api/v2/scep/{request_id}/reject
Content-Type: application/json

{
  "reason": "Invalid device"
}
```
A request decided meanwhile, by a rejection during its approval or the other way round, keeps that decision: the second one answers `409`.

### List Challenge States
```http
GET /api/v2/scep/challenges
```
Needs `read:scep`. One entry per CA: `ca_id`, `configured`, `expired`, `generated_at` and `expires_at` (`null` when unknown). The secret is never returned and the listing writes no audit entry.

### Get Challenge Password
```http
GET /api/v2/scep/challenge/{ca_id}
```
Needs `write:scep`. Returns the secret and records one `scep_challenge_read` audit entry per call.

### Regenerate Challenge Password
```http
POST /api/v2/scep/challenge/{ca_id}/regenerate
```

### SCEP Profiles
A profile serves SCEP at `/scep/<url_slug>/pkiclient.exe` with its own CA, template and challenge. Reads need `read:scep`, changes `write:scep` (including `DELETE`). Challenge passwords are never returned.

```http
GET /api/v2/scep/profiles
POST /api/v2/scep/profiles
PATCH /api/v2/scep/profiles/{profile_id}
PUT /api/v2/scep/profiles/{profile_id}
DELETE /api/v2/scep/profiles/{profile_id}
POST /api/v2/scep/profiles/{profile_id}/challenge/regenerate
POST /api/v2/scep/profiles/{profile_id}/ra/rotate
```
- Writable fields: `name` (required, 100 characters at most, unique), `url_slug` (1 to 64 lowercase letters, digits and hyphens, unique; derived from `name` when omitted), `description` (255 at most), `enabled` (default true), `ca_id` or `ca_refid` (required; the CA must be able to serve SCEP), `template_id` (not a CA template, not disabled), `auto_approve` (default false), `challenge_password`, `intune_enabled`, `intune_app_id` and `ra_enabled` (a boolean, default false). `PATCH` and `PUT` are the same partial update. Each list item adds `ca_name` and `template_name`.
- `DELETE` answers `409` while requests that came through the profile are pending.
- `ra_enabled` true gives the profile its own RA certificate, issued by its CA within the request: when it cannot be issued, the answer is `503` with the reason and nothing is saved (a `POST` creates no profile). It is refused with `409`, the nodes named in `details.nodes`, while another node older than 3.7 runs in high availability. Turned off, the certificate is kept and reused when turned on again. Under a CA in the CA/Browser Forum mode it is refused with `400` (BR 7.1.2: the Certificate Request Agent EKU is no profile of the Baseline Requirements), on a new profile, when turned on, or when a profile that has it moves to such a CA; a profile without RA serves as before.
- Each profile carries `ra_certificate` and `previous_ra_certificate`, null when there is none: `id` (the certificate), `serial_number`, `subject`, `thumbprint_sha256`, `thumbprint_sha1`, `valid_from`, `valid_to` and `status` (`valid`, `expired` or `revoked`).
- `ra/rotate` (`write:scep`) replaces the RA certificate now with a new key and answers the profile; the former one becomes `previous_ra_certificate`, still accepted for decryption until it expires. A second rotation revokes the RA it drops (reason `superseded`): only the current and the previous RA ever decrypt. Rotating leaves the former RA decrypting: when its key is suspected, revoke it as well (`keyCompromise`). `409` when the profile has no RA, `503` with the reason when the CA cannot issue it. Audited as `scep_ra.rotate_now`.
- `DELETE` first revokes the current and previous RA certificates still valid (reason `cessationOfOperation`), and answers `500` without deleting the profile when one cannot be revoked.
- The private key of an RA certificate (source `scep_ra`) never leaves UCM and serves no other role. These answer `403`: `POST /api/v2/certificates/{id}/export` with a key format or `include_key`, the user certificate export with its key, a key recovery request and recovery, a deploy binding (created or updated) with a key path or on an HTTP target whose template names `key_pem`, `POST /api/v2/system/https/apply`, `acme_public_tls_cert_id` in `PATCH /api/v2/settings/general`, `saml_sp_cert_source` in `POST` and `PUT /api/v2/sso/providers`, `POST /api/v2/mtls/assign`, the PKCS#12 download of `/api/v2/mtls/certificates/{id}/download`, `POST /api/v2/acme/client/request` with `key_source` `reuse` and that `source_certificate_id`, and `POST /api/v2/csrs` with that `related_to`. A SAML provider saved with it before signs with the HTTPS certificate, and an ACME client order stored with it fails at finalize. It is no candidate in `/api/v2/sso/saml/certificates`, `/api/v2/mtls/available-certificates`, `/api/v2/cas/{id}/eligible-ocsp-responders` and `/api/v2/tsa/signer-candidates`. `POST /api/v2/certificates/{id}/renew` answers `409` for it (and for the EST key generator certificate): `ra/rotate` replaces it. `POST /api/v2/certificates/import` with `update_existing` on the subject and issuer of an RA certificate answers `409`: its profile rotates it.
- On a profile with `ra_enabled`, `GetCACert` answers `application/x-x509-ca-ra-cert` with the RA certificate, the profile's CA and its parents up to the root, whatever `scep_getcacert_chain` says. A request may be encrypted for the current RA, the previous one while it is valid and not revoked, or the CA (accepted with a warning in the log); the CertRep is signed by the one it was encrypted for, and a failure found before decryption by the current RA. `GetNextCACert` stays signed by the CA. With no RA certificate valid and none issuable, `GetCACert` and `PKIOperation` answer `503`. A profile without RA answers as before. On every SCEP endpoint, the global one and a profile with its RA turned off included, a request encrypted for an RA certificate of the CA that this endpoint does not serve (revoked, expired or replaced, of a profile with its RA turned off, of another profile, or sent to the global endpoint) fails with `badMessageCheck` and is never tried with the CA key.
- `challenge/regenerate` returns a fresh `challenge` once.
- Auto-approval needs a challenge: a `POST`, or an update that changes `auto_approve`, `intune_enabled` or `challenge_password` (a blank value clears it), leaving `auto_approve` on with no challenge and Intune off answers `400` with `details.reason` `scep_challenge_required` and `details.field` `challenge_password`, unless `UCM_SCEP_ALLOW_NO_CHALLENGE` is set. Each profile carries `enrollment_blocked`, `no_challenge` for a profile already in that state (its new enrollments are refused), null otherwise.
- A profile issues for its template's duration, to the second when the template has `validity_seconds`, else 365 days; its notBefore is 15 minutes back, like every UCM certificate.
- `400` carries the reason for an invalid field; `409` an Intune configuration conflict.

### Intune App Registrations
Microsoft Entra app registrations that SCEP profiles use to validate Intune requests. Client secrets are stored encrypted and never returned. Reads need `read:scep`, writes `write:scep`.

```http
GET /api/v2/scep/intune-apps
POST /api/v2/scep/intune-apps
PATCH /api/v2/scep/intune-apps/{app_id}
PUT /api/v2/scep/intune-apps/{app_id}
DELETE /api/v2/scep/intune-apps/{app_id}
POST /api/v2/scep/intune-apps/test
POST /api/v2/scep/profiles/test-intune-connection
```
- `POST` takes `name`, `tenant_id`, `client_id` and `client_secret` (all required: `400`); a name, or a tenant and client pair, already in use answers `409`. `PATCH` and `PUT` are the same partial update; a blank `client_secret` keeps the saved one. `DELETE` answers `409` while a profile uses the app.
- `test` checks the credentials, either the submitted `tenant_id`, `client_id` and `client_secret` or a saved app by `app_id`; a failed check is a failed [connection test](#connection-tests) (`400`, `details.reason` `secret_unreadable` for a saved secret this node cannot open).
- `profiles/test-intune-connection` is the older form of the same test, which takes the profile (`profile_id` or `intune_app_id`) or the `intune_tenant_id`, `intune_client_id` and `intune_client_secret` trio.

---

## EST

Management of the EST service (RFC 7030). The protocol itself is served under `/.well-known/est/`; see [Protocol and Health Endpoints](#protocol-and-health-endpoints).

```http
GET /api/v2/est/config
PATCH /api/v2/est/config
GET /api/v2/est/stats
```
- Reads need `read:est`, `PATCH` needs `write:est`.
- `GET` returns `enabled`, `ca_refid`, `ca_id`, `ca_name`, `username`, `password_set`, `validity_days`, `validity_seconds` (the duration issued; `validity_days` is its ceiling in days), `response_include_chain`, `csrattrs_legacy_encoding`, `allow_empty_username`, `ignore_challenge_password`, `certificate_names` and `labels` (RFC 7030 section 3.2.2 CA labels, each with `ca_refid` and `ca_name`).
- `PATCH` changes any of `enabled`, `ca_id` or `ca_refid` (`ca_id` wins when both are sent; `404` for an unknown CA, `400` when it cannot sign), `username`, `password` (stored hashed), `validity_days` (an integer), `validity_seconds` (at least 60, ending before 9999-12-31T23:59:59Z, which must agree with `validity_days` sent beside it, else `400`; `null` keeps the days alone; `validity_days` alone equal to the stored one keeps the seconds), and `labels` (an object of at most 50 labels, each a CA refid or `{ca_refid}`). `csrattrs_legacy_encoding`, `allow_empty_username` and `ignore_challenge_password` must be JSON booleans (`400` otherwise).
- `certificate_names` is `own` (the default, also after an upgrade) or `any` (`400` otherwise). It says what a request authenticated by a client certificate alone may ask on `simpleenroll`, `simplereenroll` and `serverkeygen`; a request that also carries the EST password is not concerned. `simplereenroll` wants the subject and names of the certificate it renews in every case, with the password too.
  - `own`: every subject attribute and every subject alternative name asked for must be in the presented certificate, else `403` naming what is missing; a part of them is accepted. DNS names compare without case and a wildcard only equals itself, IP addresses compare by value. The CN counts as a DNS name, an IP address or an e-mail address only when the certificate has no such name in its subject alternative name. The certificate issued has no extended key usage the presented one lacks: usages asked beyond it are left out, and a request for nothing else answers `403`. A certificate without extended key usage, or with `anyExtendedKeyUsage`, restricts nothing (RFC 5280 section 4.2.1.12).
  - `any`: any name on `simpleenroll` and `serverkeygen`, with the usages of a first enrollment.
- HTTP Basic needs a password: a request that changes `username`, `password` or `allow_empty_username` and leaves a username, or the empty username allowed, with no password saved or sent answers `400` with `details.reason` `est_password_required` and `details.field` `password`, and changes nothing. A new `username` containing a colon answers `400` with `details.reason` `est_username_invalid` (RFC 7617 section 2). `username` is stored without its surrounding spaces; an empty one turns Basic off and keeps the saved password unused. A configuration already saved with a username and no password is kept while the request leaves these fields as they are.
- `stats` returns `successful` (the certificates issued over EST that UCM holds), `failed` (the refusals recorded in the audit log: those of `serverkeygen`, `est_serverkeygen_denied`, and those of a client certificate on the other operations, `est_enroll_denied`; a wrong password or a malformed request is not recorded) and `total`, their sum, with the [last operation and failure](#last-operation-and-last-failure).

---

## Time Stamping (TSA)

Management of the RFC 3161 time-stamp authority. The protocol is served at `/tsa`; see [Protocol and Health Endpoints](#protocol-and-health-endpoints). Reads need `read:settings`, `PATCH` needs `write:settings`.

```http
GET /api/v2/tsa/config
PATCH /api/v2/tsa/config
GET /api/v2/tsa/signer-candidates
POST /api/v2/tsa/signer-certificate
GET /api/v2/tsa/stats
```
- `GET /config` returns `enabled`, `ca_refid`, `ca_id`, `ca_name`, `policy_oid`, `require_dedicated_cert` (`true` unless set to `false`: the CA certificate signs only then, which RFC 3161 does not allow), `signer_cert_refid` (empty when no dedicated signer is set) and `signer` (subject, serial, expiry, chain status and usability of the configured signer).
- `PATCH /config` changes any of `enabled`, `ca_id` or `ca_refid`, `policy_oid` (`400` unless a valid OID), `require_dedicated_cert` and `signer_cert_refid`; `400` when the chosen signer cannot sign time stamps, when the chosen CA cannot issue, or, with `require_dedicated_cert` off and no dedicated signer (including a request that turns it off), when the CA cannot sign time stamps.
- `signer-candidates` lists the certificates eligible as the dedicated signer.
- `signer-certificate` (`write:settings` and `write:certificates`) issues a dedicated TSA signing certificate in one step. Optional body: `ca_refid` or `ca_id`, `cn` (a string), `validity_days`, `key_type`, `key_size`, `curve`, and `select` (a boolean: make it the signer; defaults to selecting it when the current signer is not usable).
- `stats` returns `total`, `successful` and `failed` requests counted from the audit log, with the [last operation and failure](#last-operation-and-last-failure).

---

## Code Signing

Signs Windows files (EXE, DLL, MSI) from a CI without sending the file nor the private key: the tool sends the Authenticode digest, UCM returns the signature. The setup is in the [admin guide](ADMIN_GUIDE.md#code-signing).

`read:code_signing` reads; `write:code_signing`, for administrators only, manages the profiles and their keys. None of the code signing permissions can be limited to some CAs.

### Code Signing Profiles
```http
GET    /api/v2/code-signing/profiles
GET    /api/v2/code-signing/profiles/{profile_id}
POST   /api/v2/code-signing/profiles
PUT    /api/v2/code-signing/profiles/{profile_id}
DELETE /api/v2/code-signing/profiles/{profile_id}
```

| Field | Value | Default |
|---|---|---|
| `name` | unique, 1 to 100 characters | required |
| `certificate_refid` | a certificate with the codeSigning and digitalSignature usages, an RSA 2048 to 4096, P-256, P-384 or P-521 key held by UCM, issued by a CA in UCM | required |
| `digest_algorithms` | list of `sha256`, `sha384`, `sha512` | `["sha256"]` |
| `file_types` | list of `pe` (EXE, DLL), `msi` | both |
| `program_name`, `program_url` | shown by Windows; 256 characters at most, an http or https URL; `null` for none | `null` |
| `timestamp` | `true`: every signature carries a timestamp of UCM's [TSA](#time-stamping-tsa), which needs a dedicated RSA or ECDSA certificate, or is refused. `false`: none does, and a signature stops being valid when the certificate expires | `true` |
| `hourly_quota` | signatures in any 60 minutes, 1 to 3600 | `60` |
| `enabled` | `false` refuses every signature at once | `true` |

- `PUT` changes only the fields sent.
- The answer adds `certificate` (with `problem` when it cannot sign now), `keys`, `quota_used` (places taken over the last 60 minutes, `pending` lines included) and `warnings` (`code`, `message`): `key_exported`, `key_deployed`, `key_imported`, `rsa_2048`, `timestamp_unavailable`, `no_timestamp`.
- `key_exported`, `key_deployed` and `key_imported` also look at the other certificates, requests and CAs of the same key. `key_exported` comes from the audit log: an export older than its retention is not seen, nor that of a copy deleted since. `key_imported`: UCM did not generate the key, or cannot tell (a key held before 3.7).
- `400` when the certificate cannot sign, with the cause in `details.reason`. `409` for a name already taken, for the certificate of UCM's own HTTPS or another of its key, and in HA while a node runs a version older than 3.17.
- `DELETE` revokes the keys of the profile. Its signatures stay in the journal. The key of its certificate can then be exported again, as after a change of certificate, unless another profile holds it: the audit log says which.

**The private key is reserved.** While a profile names a certificate, enabled or not, its private key leaves UCM by no route: export, key recovery, a CA taken offline to a file, deployment, mTLS, HTTPS, SAML and ACME reuse answer `403`, an import over it and its deletion `409`. The same holds for every record with the same key, earlier versions included. The SQL dump leaves it out. Encrypted backups and the migration from SQLite to PostgreSQL still carry it.

### Code Signing API Keys
```http
POST /api/v2/code-signing/profiles/{profile_id}/keys
Content-Type: application/json

{"name": "Release pipeline", "expires_days": 90, "allowed_networks": ["192.0.2.0/24"], "password": "your password"}
```

Creates an API key bound to the profile, with `sign:code_signing` only, and returns `key` once, with its `key_reference`. From a session only, with the [holder's proof](#confirming-it-is-you). `expires_days` is required, 1 to 365. The key belongs to the account that creates it: it stops when that account is disabled or loses `sign:code_signing`.

- `key_reference` names the key for good in `keys`, the journal and the audit log: renaming or regenerating the key keeps it, and no other key receives it.
- Only such a key signs. `POST /api/v2/account/apikeys` does not give this right, and a `*` key does not sign.
- It does nothing else: every other route answers `403`, those of its own account included.
- [Renaming, regenerating and revoking](#api-keys) it takes a session, of its owner or, to revoke it, of an administrator. `keys` gives its `owner` and `owner_id`, for `DELETE /api/v2/users/{owner_id}/apikeys/{key_id}`. Any API key gets `403`. Regenerated, it stays bound.

### Sign a File Digest
```http
POST /api/v2/code-signing/sign
X-API-Key: ucm_ak_...
Content-Type: application/json

{"profile": "Releases", "request": "MIGUBgkqhkiG...", "file_name": "setup.exe"}
```

- `profile`: the name (text) or the id (number) of the profile.
- `request`: base64 of what `osslsigncode extract-data` writes, 512 bytes at most.
- `file_name`: optional, 255 characters at most, kept in the journal as declared, not verified.

Returns `signature` (base64 of the PKCS#7 to attach to the file), `id` (its journal line), `profile_name`, `file_type`, `digest_algorithm`, `digest`, `certificate_serial`, `certificate_sha256`, `timestamp_serial` and `timestamp_time`.

| Status | `details.reason` | Meaning |
|---|---|---|
| `400` | `request`, `content`, `digest_algorithm` | the request is malformed, is not the digest of a PE or MSI file, or does not suit the key |
| `403` | `api_key_required` | asked from a session |
| `403` | `not_linked` | the key is not bound to this profile, whether it exists or not |
| `403` | `profile_disabled`, `file_type`, `digest_algorithm` | the profile does not allow it |
| `409` | `revoked`, `validity`, `usage`, `key`, `issuer`, `issuer_revoked`... | the certificate cannot sign now |
| `409` | `profile_changed` | the profile changed meanwhile: try again |
| `429` | `quota` | quota reached; `Retry-After` says when to come back |
| `503` | `timestamp_disabled`, `timestamp_not_configured`, `timestamp_algorithm`, `timestamp_failed`... | no timestamp, so no signature |
| `503` | `journal` | the signature could not be recorded, so none is returned |

A refusal costs no quota, except `journal` and a `500`: their line may stay open and counts. Refusals are audited (`code_signing_refused`), once every five minutes per `key_reference` and reason on each web process.

### Code Signing Journal
```http
GET /api/v2/code-signing/signatures
GET /api/v2/code-signing/signatures/{signature_id}
```

One line per signature, newest first, [paginated](#response-format). Filters: `digest` (of the file, hexadecimal), `profile` (name), `certificate` (refid, serial or SHA-256), `key` (`key_reference` or name), `state`, `since`, `until` (ISO 8601; a date in `until` is included). Another filter answers `400`. Beside `total`, `meta` counts the lines the filters keep, on every page: `signed` and `pending`.

`state` is `signed`, or `pending` when UCM opened the line and could not complete it: a signature may have been made, and was not returned. A line keeps the names of its profile and key after they are deleted. The audit retention never removes it.

---

## Windows Enrollment Profiles

One profile per Active Directory realm, served by XCEP, WSTEP and Kerberos. Reading needs `read:xcep`, changing needs `write:xcep`. Passwords and the keytab are never returned, only `*_password_set` and `keytab_set`.

```http
GET /api/v2/windows-profiles?q=corp&ca=<refid>&state=keytab_missing&page=1&per_page=25
GET /api/v2/windows-profiles/{id}
POST /api/v2/windows-profiles
PUT /api/v2/windows-profiles/{id}
PATCH /api/v2/windows-profiles/{id}
DELETE /api/v2/windows-profiles/{id}
POST /api/v2/windows-profiles/{id}/keytab
GET /api/v2/windows-profiles/settings
PATCH /api/v2/windows-profiles/settings
GET /api/v2/windows-profiles/withdrawal
POST /api/v2/windows-profiles/withdrawal
```

- `q` matches the name or the realm; `ca` a refid of the issuing, policy or a former renewal CA; `state` one of `complete`, `keytab_missing`, `connector_failing` (the connector's last probe says down) and `disabled`, else 400. Each profile carries its `state`, its connector's name, health and realm, and its `template_ids`; the detail (`GET /{id}`) adds `keytab_entries` (principal, realm, kvno, enctype). `per_page` is capped at 200; `meta` carries `total`, `page`, `per_page`, `total_pages`. `sort_by`: `name` (default, ascending), `realm`, `created_at`, `status` (connector failing, keytab missing, complete, disabled); see [Sorting](#sorting).
- `PUT` and `PATCH` are the same partial update: only the fields sent change.
- Each profile carries `policy_id` (the MS-XCEP policy identifier) and `policy_oid_root` (the root of its template OIDs, `<policy_oid_root>.1.<template id>`). Both are read-only: set at creation (at random, or the values 2.254 served for the default profile of an upgraded installation), never changed by a change of CA, and ignored in a `POST`, `PUT` or `PATCH` body. A replacing restore puts back the archived values; a merge keeps those of a profile that already exists.
- Writable fields: `name`, `realm` (upper-cased; refused when another profile holds it or the keytab does not name it; `null` clears it, an empty or blank string is a 400), `enabled` and `is_default` (JSON booleans, else 400; `is_default` is accepted at creation only, for the first default profile), `connector_id` (an integer or `null`) (its base DN domain must equal the realm), `issuing_ca_refid` (a string; must be able to sign), `policy_ca_refid` (a string; no EdDSA key), `validity_days`, `validity_seconds` (at least 3600, ending before 9999-12-31T23:59:59Z: a profile is not shorter than an hour; it must agree with `validity_days` sent beside it, `null` keeps the days alone, `validity_days` alone equal to the stored one keeps the seconds), `xcep_username`, `xcep_password`, `wstep_username`, `wstep_password`, `allowed_ad_group`, `pinned_subject_fields`, `template_ids` (the templates offered; empty: those of the CA), `renewal_ca_refids` (see below).
- `renewal_cas` lists the former issuing CAs whose certificates still renew under the profile (`refid`, `name`, `null` for a deleted CA). A change of `issuing_ca_refid` adds the outgoing CA, and a CA becoming the issuing one again leaves the list. `renewal_ca_refids` (a list of refids) may only remove entries: a refid not on the list, other than the outgoing CA of the same request, is a 400. The outgoing CA of a change of `issuing_ca_refid` is added after the list sent is applied, even when that list leaves it out (audited as listed); a later request removes it. A `PUT`, `PATCH` or `DELETE` that changes the former CAs the TLS listener trusts (mTLS on, not revoked, not under the mTLS CA) reloads the TLS listener, or queues a rolling restart in HA; its answer carries `needs_restart` and `restart_message`. It needs `admin:system` beside `write:xcep`, the permission of `PUT /api/v2/mtls/settings`: without it the request is a 403 whose message names that permission, and nothing is saved.
- `pinned_subject_fields` takes an object, or its JSON text, with the keys `O`, `OU`, `C` (two letters, upper-cased), `ST` and `L` only; an empty object, an empty string or `null` stores none, anything else is a 400. It is returned as JSON text.
- There is at most one default profile; it cannot be deleted while another profile remains (409; disable it) and `is_default` cannot be changed on an existing profile. The last profile, default or not, is deleted like any other.
- A profile through which valid certificates were issued (not revoked and not expired; a certificate on hold counts as valid) cannot be deleted (409 with the count); disable it, or revoke them first.
- `withdrawal` withdraws Windows enrollment once no profile remains. `GET` (`read:xcep`) answers `profiles` (the number left), `settings_left` (true while a switch is on or the SPN is set), `templates` (`id`, `name`, `autoenroll_enabled`, `ad_derived_subject`, `loses_cn_pattern`, by name; only with `read:templates`) and `templates_flagged` (their number). `POST` (`write:xcep`, `write:wstep` and `write:kerberos`; `write:templates` too when `template_ids` is not empty) takes `{"template_ids": [..]}` (integers; absent or empty: no template is touched): it turns off `xcep_enabled`, `wstep_enabled` and `kerberos_enabled`, clears `kerberos_spn`, and clears both flags of the templates named, in one transaction; a template whose `subject_cn_pattern` the editor would then refuse (`loses_cn_pattern`) loses it too. It is refused with 409 while a profile remains, and with 404 naming an unknown template id, nothing written. Each effect is an audit entry `windows_enrollment_withdraw`. Its answer carries `templates_flagged`, the templates still flagged, and `cn_patterns_cleared`, the names of the templates that lost their pattern; when WSTEP was on, the TLS listener reloads as for the switch, and the answer carries `listener_reload`.
- `POST /{id}/keytab` takes a multipart `file` (a keytab GSSAPI loads, 256 KiB at most; every entry must be `HTTP/<SPN host>@<realm of the profile>`, else 400) and replaces the profile's keytab; with the form field `dry_run=1` it stores nothing and lists the entries by realm, `foreign_entries` being those the server would refuse. It needs `write:xcep` and `write:kerberos`, the scope of the retired `POST /api/v2/kerberos/keytab`.
- `settings` holds what every profile shares: `xcep_enabled`, `wstep_enabled` (needs `read:wstep` / `write:wstep`; changing it reloads the TLS listener, which reads the TLS cap as it loads, and the answer carries `listener_reload`), `kerberos_enabled`, `kerberos_spn` (`read:kerberos` / `write:kerberos`), the state of the served keytab, and the `default_profile` with its realm.
- The single-row routes `/api/v2/xcep/config`, `/api/v2/wstep/config`, `/api/v2/kerberos/config`, `/api/v2/kerberos/keytab` and `/api/v2/ad-connector` (with `/test` and `/test-saved`) are gone since 3.0; the connectors are under `/api/v2/ad-connectors`. A refused connector deletion (409) lists the profiles that use it in `details.profiles` (50 names at most, by name) and their number in `details.total`.
- `PUT /api/v2/ad-connectors/{id}` that changes the domain of `base_dn` also moves the realm of the profiles that use the connector: a profile without keytab whose realm was the old domain takes the new one in the same transaction (the audit entry of `ad_connector_update` names it). A profile with no realm, or already on the new domain, is left as is. If any other profile has a keytab, has a realm other than the old domain, or the new realm is served by another profile, the answer is 409, the message names the profile and says to change its realm or connector first (`details.profiles` lists them with a `reason`, `details.total` counts them) and nothing is written.
- Each profile carries `connector_domain_mismatch`, true when its realm and the domain of its connector differ (list and detail); it is a warning only, such a profile still serves.
- Each profile carries `validity_seconds`, the duration WSTEP issues when no template's duration applies. A template's own duration wins, to the second when it has `validity_seconds`, and XCEP announces that duration in `validityPeriodSeconds`, with `renewalPeriodSeconds` a fifth of it. An hour is the floor of Windows enrollment: a template shorter than an hour is announced and issued for an hour, and `GET`, `POST`, `PUT` and `PATCH` of a profile name in `meta.notices` each template the floor raises among those it offers: those XCEP announces from its policy CA, else from its issuing CA (the `template_ids` that CA offers, else every template it offers); with neither CA, its `template_ids` as listed, unfiltered; the audit entry of the WSTEP issuance or renewal (the approval's, for a request held for approval) gives the template's duration, the hour it was raised to and, when less was issued, the duration applied. A policy's `max_validity_seconds` and the expiry of the issuing CA apply after the floor, so WSTEP may issue less than an hour. XCEP announces neither: a policy can depend on the names of a request, and XCEP answers before any request is made; the CA's expiry shortens only the certificate issued, XCEP announcing the template's period as AD CS does.

## Active Directory Connectors

One stored LDAP connection per forest or domain; a Windows enrollment profile points at one. Reading needs `read:ad_connector`, changing and testing need `write:ad_connector`. The bind password is never returned: it reads back as `***`, and sending `***` keeps the saved one.

```http
GET /api/v2/ad-connectors
GET /api/v2/ad-connectors/{id}
POST /api/v2/ad-connectors
PUT /api/v2/ad-connectors/{id}
DELETE /api/v2/ad-connectors/{id}
POST /api/v2/ad-connectors/{id}/test
POST /api/v2/ad-connectors/test
```

- Writable fields: `name` (required, unique, 100 characters at most), `servers` (the domain controllers; the older single `server` string is accepted), `port` (389 by default; 3268 and 3269, the global catalog, are refused), `use_ssl`, `verify_ssl`, `ca_bundle`, `base_dn` (must name the domain with DC components, such as `DC=corp,DC=example`, else 400; its domain is the realm of the connector), `bind_dn`, `bind_password`, `enabled` (`bind_dn` and `bind_password` are required while it is true) and `health_probe_interval` (seconds, bounded).
- Read-only fields: `id`, `domain_sid` (read from the directory on save and test, dropped when `base_dn` or the domain controllers change), `realm`, `health`, `health_fresh`, `health_stale_after`, `last_test_at`, `last_test_result`, `created_at`, `updated_at`, `created_by`.
- `POST /{id}/test` tests the saved connector and stores the verdict and the domain SID on its row; `POST /test` tests submitted values without saving them (an `id` in the body lends the saved password to a blank one, for the target it was saved for only). Both follow the [connection test](#connection-tests) contract; a failure carries the per-controller breakdown in `details.servers`.
- `DELETE` answers 204; it is refused with 409 while a profile uses the connector (`details.profiles`, `details.total`).
- A `PUT` that changes the domain of `base_dn` moves the realm of the profiles that use the connector, or is refused with 409: see the note under Windows Enrollment Profiles.

## Microsoft CA

Connections to Active Directory Certificate Services CAs, used to sign CSRs on a Windows CA and to keep UCM and that CA in step. These are separate from the [Active Directory Connectors](#active-directory-connectors), which are LDAP connections.

```http
GET /api/v2/microsoft-cas
GET /api/v2/microsoft-cas/enabled
POST /api/v2/microsoft-cas
GET /api/v2/microsoft-cas/{id}
PUT /api/v2/microsoft-cas/{id}
DELETE /api/v2/microsoft-cas/{id}
POST /api/v2/microsoft-cas/test
POST /api/v2/microsoft-cas/{id}/test
```
- Permissions: the list, `GET /{id}` need `read:settings`; `enabled` (the enabled connections, for the signing dialog) needs `read:certificates`; `POST`, `PUT` and the two tests need `write:settings`; `DELETE` needs `delete:settings`.
- `POST` fields: `name` (required, unique: `409`), `server` (required hostname), `auth_method` (`certificate` by default, `kerberos` or `basic`, else `400`), `ca_name`, `verify_ssl` (default true), `ca_bundle` (the PEM that signs the CA web server certificate, used while `verify_ssl` is true), `use_ssl` (stored but without effect: enrollment always uses HTTPS), `default_template` (`WebServer`), `enabled` (true), `username` and `password` (basic), `client_cert_pem` and `client_key_pem` (certificate), `kerberos_principal` (the identity Kerberos authenticates as, when the cache or keytab holds several, also on a Kerberos WinRM channel without `winrm_username`) and `kerberos_keytab_path` (the client keytab, used whenever set; a path inside the UCM data folder, or a keytab type other than `FILE:` or `WRFILE:`, answers `400`, on save and on both tests), `crl_sync_enabled`, `crl_url`, `inventory_sync_enabled`, and the WinRM admin channel fields `winrm_enabled`, `winrm_host`, `winrm_port`, `winrm_use_ssl`, `winrm_verify_ssl`, `winrm_transport`, `winrm_username`, `winrm_password`. `PUT` is a partial update of the same fields; a masked secret sent back keeps the stored one. A text field the request reads (the common ones and those of its `auth_method`) sent as `null` or another JSON type answers `400` naming it. A Kerberos connection signs in as an identity of the server (its keytab, or without one the tickets the process holds), so a save that leaves a Kerberos sign-in other than the saved one needs `admin:system`, judged on the connection as the save leaves it: creating a Kerberos connection or one with an enabled Kerberos WinRM channel, switching `auth_method` to Kerberos, turning on a Kerberos WinRM channel (`winrm_enabled` or `winrm_transport`), changing `kerberos_keytab_path` or `kerberos_principal`, and changing `server`, `use_ssl`, `verify_ssl`, `ca_bundle` or a WinRM target field (`winrm_host`, `winrm_port`, `winrm_use_ssl`, `winrm_verify_ssl`, `winrm_username`) while it signs in with Kerberos; a disabled WinRM channel does not count, so its fields may be set freely until it is turned on. Otherwise `403`, before anything is written. Leaving Kerberos while no remaining Kerberos sign-in changes (an enabled Kerberos WinRM channel that would follow the change answers `403`), and editing the other fields, stay with `write:settings`; switching to another method clears the keytab and principal.
- `DELETE` answers `204`, or `409` while requests are pending on the connection.
- `POST /test` checks the connection with the submitted values before saving (`server` required); `POST /{id}/test` checks a saved one. With no body it tests the saved values and records the result; with a JSON body of form values (`server`, `ca_name`, `auth_method`, `username`, `password`, `client_cert_pem`, `client_key_pem`, `kerberos_principal`, `kerberos_keytab_path`, `use_ssl`, `verify_ssl`, `ca_bundle`) it tests those, takes a secret left out or masked from the saved connection, saves nothing, and reads a blank `password` or `client_key_pem` as no secret. The saved password or client key only goes to the saved target: a body that leaves it out or masked and changes `server`, `use_ssl`, `verify_ssl`, `ca_bundle`, `auth_method` or, for `basic`, `username` is refused with `400` (`details.code` `secret_required_for_target`, `details.fields` the changed fields) unless the secret is retyped, and `PUT` applies the same rule. A Kerberos keytab path and principal are not secrets (a read returns them): a Kerberos test other than the saved one (another target, keytab or principal, or `auth_method` switched to `kerberos`) needs `admin:system` (`403`, before any request goes out), as does any Kerberos `POST /test`. The keytab and principal of a connection saved under another method are never used by these tests (the WinRM channel still reads them). A failed check is a failed [connection test](#connection-tests) (`400`); a Kerberos sign-in that fails gives its cause (`Kerberos sign-in failed: Preauthentication failed`, for instance). `POST /{id}/test` answers `404` for an unknown connection.

### Signing and Requests
```http
GET /api/v2/microsoft-cas/{id}/templates
POST /api/v2/microsoft-cas/{id}/sign/{csr_id}
GET /api/v2/microsoft-cas/{id}/requests/{request_id}
GET /api/v2/microsoft-cas/requests/pending?msca_id=1
```
- `templates` and `requests/pending` need `read:certificates`; `sign` and `GET /{id}/requests/{request_id}` (which refreshes the request and imports an issued certificate) need `write:certificates`. `templates` answers `400` with the cause when its Kerberos sign-in fails.
- `sign` submits the CSR `{csr_id}` to the CA. Optional body: `template` (defaults to the connection's `default_template`; `400` when none), `enrollee_name`, `enrollee_upn`. `404` when the connection or CSR is unknown, `400` when the connection is disabled, the CSR was already signed, is empty or its signature is invalid. The CA is reached with the saved connection only, whatever the body carries. A Kerberos sign-in that fails answers `400` with its cause, and no request is recorded. An issued certificate is imported into UCM ("Certificate issued by Microsoft CA"); a request the CA holds for approval answers "Request pending approval" and is tracked.
- `GET /{id}/requests/{request_id}` refreshes one request and imports the certificate once issued; `404` for an unknown request. A Kerberos sign-in that fails answers `400` with its cause, and the request is left as it was. A request the CA holds for approval reads `disposition_message` `Pending approval on the CA`.

### Synchronisation
```http
POST /api/v2/microsoft-cas/{id}/sync-crl
POST /api/v2/microsoft-cas/{id}/inventory-sync
POST /api/v2/microsoft-cas/{id}/publish-crl
GET /api/v2/microsoft-cas/{id}/reconciliation
```
- `sync-crl` (`write:certificates`) fetches the CA's CRL and revokes the matching UCM certificates, one way from the CA to UCM; `400` when the connection is disabled. It returns the counts `revoked` and `checked`.
- `inventory-sync` (`admin:system`) imports certificates issued directly on the CA that UCM does not know. Optional body `{"full": true}`. Returns the counts `imported`, `skipped` and `failed`. Needs the WinRM admin channel (`400` otherwise).
- `publish-crl` (`admin:system`) makes the CA publish a new CRL through the admin channel.
- `reconciliation` (`read:certificates`) compares the CA's issued certificates with the ones UCM knows, read-only.

### WinRM Admin Channel
```http
POST /api/v2/microsoft-cas/{id}/admin-channel/test
GET /api/v2/microsoft-cas/{id}/ca/health
GET /api/v2/microsoft-cas/{id}/ca/pending
POST /api/v2/microsoft-cas/{id}/ca/pending/{request_id}/approve
POST /api/v2/microsoft-cas/{id}/ca/pending/{request_id}/deny
```
All answer `404` for an unknown connection and `400` when the admin channel is not enabled or configured on it. `admin-channel/test` (`admin:system`) tests the channel (connection and CA service) and follows the [connection test](#connection-tests) contract (`details.reason` `not_configured` when the channel is not enabled); its body may carry the `winrm_*` fields, `ca_config`, `kerberos_principal` and `kerberos_keytab_path` as overrides, and saves nothing. The saved NTLM password only goes to the saved channel: a body that changes the host (`winrm_host`, or the saved `server` it falls back to when blank), the port, `winrm_use_ssl`, `winrm_verify_ssl`, `winrm_transport` or the account is refused with `400` (`details.code` `secret_required_for_target`, `details.fields` the changed fields) unless it retypes `winrm_password`. A Kerberos channel signs in with the keytab and principal of the body, else the saved ones. A Kerberos sign-in that fails answers `400` with its cause. `ca/health` and `ca/pending` (`read:certificates`) return the CA's service, certificate and CRL state, and the requests awaiting a CA manager. `approve` and `deny` (`admin:system`) resubmit or refuse a pending request on the CA; `approve` imports the issued certificate.

---

## SSH Certificates

OpenSSH user and host certificates, signed by SSH CAs held in UCM. Permissions: `read:ssh`, `write:ssh`, `delete:ssh` for certificates; `read:ssh_cas`, `write:ssh_cas`, `delete:ssh_cas` for CAs. A missing CA or certificate answers `404`.

### SSH CAs
```http
GET /api/v2/ssh/cas?search=prod&type=user
POST /api/v2/ssh/cas
GET /api/v2/ssh/cas/{ca_id}
PUT /api/v2/ssh/cas/{ca_id}
DELETE /api/v2/ssh/cas/{ca_id}
POST /api/v2/ssh/cas/import
GET /api/v2/ssh/cas/{ca_id}/public-key
GET /api/v2/ssh/cas/{ca_id}/krl
GET /api/v2/ssh/cas/{ca_id}/setup-script?type=user&hostname=host.example.com&platform=unix
```
- `GET` list filters by `search` and by `type` (repeatable). Without `page` or `per_page` it returns every CA; with either it returns that page (`per_page` defaults to 20, 100 at most) and `meta` carries `total` and `total_pages`.
- `POST` creates a CA (`201`): `descr` (or `name`, required), `ca_type` (`user` by default, or `host`), `key_type`, `default_ttl`, `max_ttl` (default `0`), `default_extensions`, `allowed_principals` (a list of non-empty strings), `allow_any_principal` and `allow_custom_key_id` (JSON booleans, default off), `comment`. `400` for an invalid value, among them a `descr` holding a control character or a line break (the same on `PUT` and `POST /import`).
- `POST` with `hsm_key_id` (a JSON integer above zero, `400` otherwise) creates a CA whose key stays on an HSM token: the key must be an RSA or NIST P-256, P-384 or P-521 signing key, `key_type` is read from it and the CA carries `key_source: "hsm"` and `hsm_key_id` (`"software"` and `null` for any other CA). It requires `read:hsm` besides `write:ssh_cas` (`403` naming the missing permission otherwise). An HSM key backs one authority: `409` names the X.509 or SSH CA that already holds it. A token that cannot be reached answers `503`, a key no longer on its token `409`, a key without a public half or disabled `409` (`details.cause`), a misconfigured provider `400`, any other HSM failure `502`. In FIPS mode a key FIPS mode does not approve is refused before the CA is created; in HA mode a SoftHSM or local smart card reader (OpenSC, YubiKey PIV) key answers `409` with code `ha_mode`.
- `PUT` updates the same metadata (`descr`, `default_ttl`, `max_ttl`, `comment`, `default_extensions`, `allowed_principals`); `400` for an invalid value. `default_ttl` or `max_ttl` sent as `null` is emptied; a key left out is kept. `max_ttl` is the CA's policy: `0` means no maximum. A `default_ttl` above a non-zero `max_ttl` is refused (`400`) on create, import and update (left out on create or import, it is the default of the CA type brought down to `max_ttl`); a CA saved before in that state keeps signing its default brought down to the maximum. Without a default a certificate is signed for the default of the CA type (24 hours for a user CA, 365 days for a host CA).
- `DELETE` answers `204`, or `409` when the service refuses (certificates still depend on the CA).
- `POST /import` imports an existing CA from `private_key` (required) with `descr`, `ca_type` (`user` or `host`), `default_ttl`, `max_ttl` and `comment`; `201`, or `400` for an unusable key.
- `public-key` downloads the CA public key in OpenSSH format. `krl` downloads the CA's key revocation list; a revoked certificate of serial 0, which OpenSSH reads as not numbered, is listed as `ssh-keygen -k` lists it, by its key ID under the CA, which revokes every certificate of the CA with that key ID, whatever its serial, an empty key ID included. Revoking it revokes those certificates too and lists them in `revoked_with`; issuing or importing a certificate with that key ID under the CA is refused with `400`. `setup-script` returns a server setup script for trusting the CA: `type` (`user` or `host`), `hostname` (validated, `400` when invalid) and `platform` (`unix` by default, or `windows`).

### SSH Certificates
```http
GET /api/v2/ssh/certificates?search=alice&status=valid&type=user&ca_id=1
POST /api/v2/ssh/certificates
POST /api/v2/ssh/certificates/generate
POST /api/v2/ssh/certificates/import
POST /api/v2/ssh/certificates/verify
GET /api/v2/ssh/certificates/{cert_id}
GET /api/v2/ssh/certificates/{cert_id}/export
POST /api/v2/ssh/certificates/{cert_id}/revoke
DELETE /api/v2/ssh/certificates/{cert_id}
GET /api/v2/ssh/stats
```
- The list is paginated and sorted by `sort_by` (`id`, `key_id`, `cert_type`, `serial`, `valid_from`, `valid_to` or `created_at`) and `sort_order` (`asc` or `desc`); `created_at` descending by default; `ca` (the CA's name) and `status` (expired, expiring within 7 days, valid, revoked) sort too, and an unknown key or direction answers `400` (see [Sorting](#sorting)). `status`, `type` and `ca_id` may be repeated, an unknown `status` answers `400`.
- `POST` signs a public key (`write:ssh`, `201`). Body: `ca_id` and `public_key` (required), `cert_type` (`user` by default, or `host`), `principals` (a list or a comma-separated string, at least one, no comma inside a name, 64 at most), `validity_seconds` (an integer of at least 60), or a range `valid_from` and `valid_to` (ISO 8601, UTC when no offset is given; `valid_to` alone starts now; `valid_from` may lie at most five minutes in the past; the range lasts at least 60 seconds; not combined with `validity_seconds`), or `no_expiry: true` (a JSON boolean, with neither), `key_id`, `extensions`, `critical_options`, `descr`. Every end falls before 9999-12-31T23:59:59Z, and an explicit `validity_seconds` or range beyond the CA's non-zero `max_ttl` is refused; only the CA's default is brought down to `max_ttl`. `no_expiry` is allowed under a CA whose `max_ttl` is `0` only: valid_before is then all ones (no expiry), the certificate reads `valid_to` `9999-12-31T23:59:59` and `no_expiry: true`, and only the KRL withdraws it. `400` for any invalid field or a CA policy refusal.
- `POST /generate` takes the same fields without `public_key`, plus `key_type`: UCM creates the key pair and returns the certificate with the `private_key` once. Both answer `409` when the serial they take is held by another certificate of the CA even after its counter was moved past its certificates; try again.
- `POST /import` stores an existing certificate: `certificate` (required), optional `descr` and `ssh_ca_id`; `201`.
- `POST /verify` (`read:ssh`) decodes and verifies `certificate` (required, at most 32,768 characters, as for `/import`) and returns the result.
- `export` returns the certificate in OpenSSH format. `revoke` takes an optional `reason` (default `unspecified`) and returns the certificate, with `revoked_with`: the ids of the other certificates of the CA that this revocation revoked with it, since the KRL revokes by serial, or by key ID for a certificate of serial 0: those holding the same serial, or bearing the same key ID whatever their serial (a certificate already revoked is not listed; empty but for a pair kept by an upgrade from 2.x or by the restore of a 2.x archive, and for a serial 0 certificate, which only an import brings), and `revoked_by`: the KRL entries that took them, in order, each `{"serial": n}` or `{"key_id": "..."}` (a key ID takes numbered certificates, whose serial then takes its other holders, so a serial 0 revocation may list its key ID and serials). Every certificate carries `serial_shared_with`, the ids of the other holders of its serial (always empty for serial 0). `DELETE` answers `204` or `409` when it cannot be deleted: a valid certificate is revoked first, and a revoked one waits for its end; a revoked certificate without expiry is deleted at once and its entry stays in the KRL until its CA is deleted. That entry revokes the key ID of a serial 0 certificate, otherwise its serial: a certificate bearing that key ID is refused (`400`) when issued or imported, and one holding that serial when imported; issuance never takes a serial again, since the CA's counter only rises.
- `stats` returns the counts shown on the SSH dashboard.

### Public KRL

```
GET /ssh/krl/{refid}
```

The KRL of an SSH CA, without authentication, as a CRL is (`404` for an unknown CA). It is the KRL `GET /api/v2/ssh/cas/{ca_id}/krl` downloads: one per CA, stored in the database so every node of a cluster serves the same bytes. Its version (PROTOCOL.krl) changes only when the CA's revocations change, and a revocation publishes the new KRL at once. The response carries `ETag` (the version, quoted), `X-KRL-Version`, `Last-Modified` and `Cache-Control: public, no-cache`; a request whose `If-None-Match` names the current version gets `304` without a body. `503` with `Retry-After` when the KRL cannot be built.

### SSH Agent

```
GET /ssh/setup/{refid}/agent
```

A POSIX `sh` installer, without authentication, run on a server as `curl -fsSL https://<ucm>/ssh/setup/{refid}/agent | sudo sh` (`sh -s -- --interval 15 --cacert ca.pem` to pass options, `--uninstall` to remove it). It holds no secret: only the URL it was fetched from (`400` when that URL is not one a shell can hold) and the CA refid (`404` for an unknown CA). For a user CA it installs `/usr/local/sbin/ucm-ssh-agent`, downloads the KRL to `/etc/ssh/ucm/revoked_keys` before pointing `RevokedKeys` at it (in `/etc/ssh/sshd_config.d` when sshd_config includes it, else at the top of sshd_config), and a systemd timer, else a cron job, that runs `ucm-ssh-agent sync` every 15 minutes. A sync sends the installed version as `If-None-Match`, checks a new KRL with `ssh-keygen -Q` and refuses one older than the installed one, replaces the file atomically and reloads sshd only when the KRL changed and `sshd -t` passes. It needs `ssh-keygen` and `curl` or `wget`; enrolling and renewing a host also need OpenSSH 8.1 or later, whose `ssh-keygen -Y sign` signs the token and the challenges.

For a host CA the installer enrolls the server instead: `curl -fsSL https://<ucm>/ssh/setup/{refid}/agent | UCM_ENROLL_TOKEN=ucmh_... sudo --preserve-env=UCM_ENROLL_TOKEN sh` (the token is read from the environment only: set before `sudo` and kept by `--preserve-env`, it is in no argument the process list shows, as `sudo UCM_ENROLL_TOKEN=... sh` would put it), with `--principal NAME` (repeated) to ask for some of the token's names only, and `--host-key /etc/ssh/ssh_host_ecdsa_key` to pick a key (the first of Ed25519, ECDSA and RSA by default). The agent sends the public host key, checks that the certificate it gets certifies that key, writes it beside the key (`ssh_host_ed25519_key-cert.pub`; a file found there comes back at `--uninstall`), points `HostCertificate` at it and reloads sshd. The token is passed in the environment and never stored: the agent hands the request body to curl on a pipe, and to wget, which reads no body from a pipe, in a file only root can read, deleted after the request. One server may follow the KRL of one user CA and hold the host certificate of one host CA.

### SSH Hosts and Enrollment Tokens

```
GET /api/v2/ssh/enrollment-tokens?ca_id=1
POST /api/v2/ssh/enrollment-tokens
POST /api/v2/ssh/enrollment-tokens/{token_id}/revoke
GET /api/v2/ssh/hosts?ca_id=1&state=valid&search=web
GET /api/v2/ssh/hosts/{host_id}
POST /api/v2/ssh/hosts/{host_id}/revoke
POST /api/v2/ssh/hosts/{host_id}/auto-renew
POST /ssh/enroll/{refid}
POST /ssh/renew/{host_refid}/challenge
POST /ssh/renew/{host_refid}
```

- `POST /api/v2/ssh/enrollment-tokens` (`write:ssh`, `201`) creates a single-use enrollment token for a host CA: `ca_id` (`404` when unknown, `400` for a user CA) and `principals` (host names or IP addresses, 32 at most, each allowed by the CA), optional `validity_seconds` of the certificates (at least 60 seconds, ending before 9999-12-31T23:59:59Z, refused beyond the CA's non-zero `max_ttl` at creation and at renewal; the CA's default when absent), `lifetime_seconds` of the token (300 to 604800, 3600 by default), `renew_percent` (5 to 90, 30 by default: the share of its lifetime a certificate has left when the agent renews it) and `descr`. The answer carries the token in `token`, the only time it is shown: UCM keeps its SHA-256. A listed token shows its `token_prefix` and `state` (`active`, `used`, `expired` or `revoked`); `revoke` answers `409` for a token already used or revoked. Reading needs `read:ssh`.
- `POST /ssh/enroll/{refid}` (public, no session) exchanges a token for a host certificate: a JSON body with `token`, `public_key` (the host's OpenSSH public key; Ed25519, ECDSA, or RSA of 2048 bits at least; never a certificate), `signature` (the token signed with that key, `ssh-keygen -Y sign -n ucm-ssh-host-enrollment`, which proves the host holds it; `403` when missing or wrong, the token left unspent) and optional `principals`, which must all be names of the token (all of them by default). `201` answers `host_refid`, `certificate`, `principals`, `valid_to` and `renew_percent`, as JSON or, with `Accept: text/plain`, as `key=value` lines. A malformed, unknown, used, expired or revoked token, or one of another CA, answers `403` with the same message; the audit log records the reason. A token is spent by the first exchange whose body is valid, before the certificate is signed; when the CA then refuses the certificate (`400`), the token is given back. The same key enrolled again under the same CA for the same names keeps its host and refid; for other names it answers `409` until that host is revoked. Rate limited (10 requests per minute per address).
- `GET /api/v2/ssh/hosts` (`read:ssh`) lists the enrolled hosts, 25 per page, with `meta.counts` by `state` (`valid`, `expired`, `revoked`). A host carries its `principals`, key `fingerprint`, current certificate (`certificate_id`, `valid_from`, `valid_to`), `auto_renew`, `enrolled_at`, `last_renewed_at`, `last_seen_at` and `last_krl_sync_at`. The last two are set by unauthenticated requests naming the host refid (a renewal check, a KRL download), so they tell what was claimed for the host, never that the host itself made the request.
- Renewal is authenticated by the host key alone, never by a stored secret. `POST /ssh/renew/{host_refid}/challenge` (public) answers `due: 0` with `renew_after` while the current certificate has more than `renew_percent` of the lifetime it was issued with left, then `due: 1` with a `challenge` and the `namespace` `ucm-ssh-host-renewal`; a challenge stays the same for five minutes, however often it is asked for. `POST /ssh/renew/{host_refid}` takes `challenge` and `signature`, the `ssh-keygen -Y sign -n ucm-ssh-host-renewal` signature of the challenge made with the key the current certificate certifies (Ed25519, ECDSA, or RSA with SHA-2), and answers `200` with a new `certificate` for the same names and validity. The challenge is spent by the renewal that uses it. A revoked host or certificate, an expired certificate, another key, another namespace or an unknown challenge answers `403`, an unknown host `404`, each with a `state` (`revoked`, `expired`, `unknown`, `refused`) and an audit entry; a host whose renewals are switched off answers `403` with `state: disabled`, not audited, and the agent asks again at its next sync. Rate limited at the standard rate (`RATE_LIMIT_STANDARD_RPM`, 600 requests per minute per address by default), so a fleet of hosts behind one address can sync every few minutes. The agent asks at every sync and stops asking once UCM answers `revoked`, `expired` or `unknown`; any other refusal, a proxy's `403` or `404` without that `state` included, is asked again at the next sync. `ucm-ssh-agent status` shows why it stopped. A KRL download with `?host={host_refid}` records the host's `last_krl_sync_at`, as the agent does when the server is enrolled: it is what the agent says, at most once a minute.
- `revoke` (`write:ssh`) revokes every unexpired certificate of the host's key under its CA, the current one and those a renewal or a new enrollment replaced, which the host CA's KRL then lists, and ends its renewals for good; a revoked server enrolls again with a new token. Revoking a host already revoked answers `200` while a certificate its revocation owes to the KRL is still live (one issued before the revocation, or by its renewal, and before the key was enrolled again as another host), revokes it and writes the audit entry `ssh_host_revocation_finished`; otherwise it answers `409`. Every five minutes, a scheduled task revokes such certificates by itself, after a revocation or a renewal cut short. `auto-renew` takes `{"enabled": false}` to stop the renewals of a host and `true` to resume them (`400` for a revoked host).

---

## Deployment

Pushes certificates and CRLs to targets: an SSH (SFTP) host, or an HTTP endpoint that receives a templated body. In this body, `{{cn}}` is the first common name of the subject, not the most specific one UCM shows when there are several. Reading needs `read:deploy`, creating, changing, pushing and testing `write:deploy`, deleting `delete:deploy`. A missing target, binding or delivery answers `404`. Bindings a renewal leaves on the previous certificate are described under [Deploy Bindings Left Behind by a Renewal](#deploy-bindings-left-behind-by-a-renewal); `GET /api/v2/deploy/bindings` is documented there.

### Targets
```http
GET /api/v2/deploy/targets
POST /api/v2/deploy/targets
GET /api/v2/deploy/targets/{target_id}
PATCH /api/v2/deploy/targets/{target_id}
DELETE /api/v2/deploy/targets/{target_id}
POST /api/v2/deploy/targets/{target_id}/test
```
- `POST` takes `kind`, `ssh` by default or `http` (it cannot be changed afterwards), and `name` (required, 120 characters at most, unique: `409`). `400` carries the reason for an invalid field.
- An SSH target takes `host` (required), `port` (1 to 65535), `username` (required), `enabled` and optionally `private_key` (UCM generates a key pair when absent; the response carries the public key). Changing `host` or `port`, or sending `reset_host_key`, forgets the pinned host key; it is pinned again on the next successful test.
- An HTTP target takes `url`, `http_method` (`POST`, `PUT` or `PATCH`; default `POST`), `http_headers`, `body_template` (required), `tls_ca_pem`, `allow_private_key` and `enabled`.
- `GET /{target_id}` adds the target's `bindings` and `crl_bindings`.
- `test` connects and authenticates without writing, and pins the host key of an SSH target on the first success; an HTTP target is probed. A refusal or a failed connection is a failed [connection test](#connection-tests) (`400`); a host key that no longer matches the pinned one has `details.reason` `host_key_mismatch`.

### Certificate Bindings
```http
POST /api/v2/deploy/bindings
PATCH /api/v2/deploy/bindings/{binding_id}
DELETE /api/v2/deploy/bindings/{binding_id}
POST /api/v2/deploy/bindings/{binding_id}/deploy
```
- `POST` binds a certificate to a target: `target_id` and `certificate_id` (required, `404` when unknown), then for an SSH target `cert_path`, `key_path`, `fullchain_path` (absolute file paths of 512 characters at most; at least one is required and they must differ), `reload_command` (512 at most), `include_root`, `chain_variant` (default `auto`) and `enabled`. `key_path` needs a certificate whose private key UCM holds. On an HTTP target the paths and `reload_command` are refused (`400`) and a template that sends `key_pem` needs the key. The same pair twice answers `409`. A first push is queued on creation.
- `PATCH` changes the same fields; `DELETE` removes the binding.
- `deploy` pushes now and waits: `200` with the delivery, or `502` with its `last_error`. The delivery is recorded as `pending` before the push. If UCM stops during the push, or cannot record its outcome (`502`, which says so), the scheduler pushes again about three minutes after the request. An SSH target gets the same files and runs its reload command again; an HTTP target gets the same request again, so its API should accept the same certificate twice. `409` when the deployment is removed during its push.
- A push that delivers a chain (`fullchain_path`, or a template that names `chain_pem` or `fullchain_pem`) UCM cannot complete is made all the same: the `detail` of the delivery carries `chain_incomplete` (`{missing_issuer, position}`, see Export Certificate), and the audit entry names the missing issuer. A chain UCM failed to build (`not-built`) does not stop the push either: the certificate goes alone.
- A push has 150 seconds in all, asked for now or scheduled: name and connection, files or HTTP request, reload command. Past that UCM closes the connection and the attempt fails, with an error that names the step (`The reload command did not finish in 148 s (a push has 150 s in all)`). The command itself may go on running on the target. The wait before the next attempt starts at the end of the push. A slow service has to be restarted in the background: `systemctl --no-block restart <service>`, or a command whose output is redirected (`nohup <command> >/dev/null 2>&1 &`).

### CRL Bindings
```http
GET /api/v2/deploy/crl-bindings?ca_id=1&target_id=2
POST /api/v2/deploy/crl-bindings
PATCH /api/v2/deploy/crl-bindings/{binding_id}
DELETE /api/v2/deploy/crl-bindings/{binding_id}
POST /api/v2/deploy/crl-bindings/{binding_id}/deploy
```
CRL bindings need an SSH target (`400` otherwise). `POST` takes `target_id` and `ca_id` (required), `crl_path` (an absolute file path, required), `format` (`pem` by default, or `der`), `include_parent_crls` (PEM only), `reload_command` and `enabled`; the same pair twice answers `409`. Each list item carries its `last_delivery`. `deploy` pushes now (`200`, or `502` with the error), within the same 150 seconds, and is taken over by the scheduler as for a certificate.

### Deliveries
```http
GET /api/v2/deploy/deliveries?binding_id=1&certificate_id=2&binding_type=certificate
POST /api/v2/deploy/deliveries/{delivery_id}/retry
```
`GET` needs `read:deploy` and lists the newest first, `limit` of them (50 by default, 200 at most). Each delivery carries `target_id`, `target_name`, the `certificate_id` or `ca_id` it sends and `object_name`, its name, `null` for a caller without `read:certificates` (`read:cas` for a CRL); the ids and names are `null`, without `certificate_id` or `ca_id`, once the deployment is removed. `binding_type` is `certificate` (default) or `crl`, else `400`. `failed_at` is when UCM gave a delivery up. `retry` (`write:deploy`) requeues a failed delivery; any other status answers `400`. A delivery made while another write holds the database stays `pending` until the next pass records its outcome, without pushing again, unless the binding was changed meanwhile, the scheduler process stopped or, in HA mode, another node took over the scheduled tasks.

---

## Discovery

TLS certificate discovery: scan hosts and subnets, then review what was found. Reading needs `read:certificates`; scanning and managing profiles need `admin:system`; deleting one record needs `delete:certificates`.

### Discovered Certificates
```http
GET /api/v2/discovery?limit=50&offset=0&profile_id=1&status=new&expiry=expiring&search=example
GET /api/v2/discovery/{disc_id}
DELETE /api/v2/discovery/{disc_id}
DELETE /api/v2/discovery?profile_id=1
GET /api/v2/discovery/export?format=csv&profile_id=1&status=new&expiry=expiring&search=example
GET /api/v2/discovery/stats?profile_id=1
POST /api/v2/discovery/bulk-resolve-dns
GET /api/v2/discovery/bulk-resolve-dns
```
- The list returns `items` and `total`; `search` matches the subject, issuer, target, serial number, SNI name (`sni_hostname`) and reverse DNS name (`dns_hostname`). It pages with `limit` (default 50, 200 at most) and `offset`, or with `page` and `per_page` when either is given. `status` may be repeated. `expiry=expired` keeps the certificates past their end date, `expiry=expiring` those ending within 30 days; both leave out the records in error, as the `expired` and `expiring_soon` counters of `stats` do, and another value answers `400`. `sort_by`: `last_seen` (default, most recent first), `first_seen`, `not_after`, `target`, `issuer`, `subject`, `status` (error, unmanaged, managed); see [Sorting](#sorting).
- Each record carries `protocol`, the one its certificate was read with: `tls` for direct TLS (every record found before 3.8), else `smtp`, `imap`, `pop3`, `ldap` or `ftp`; the CSV export has it as a column.
- `previous_version_of` (`id`, `name`, `replaced_at`) is set when the certificate seen is a [previous version](#previous-versions) of one renewed in UCM: the endpoint still serves the old one, and `status` is `managed`. `null` otherwise.
- `GET /{disc_id}` adds the parsed `extensions`, key and signature details and the SHA-1 and SHA-256 fingerprints; `404` when unknown. `DELETE /{disc_id}` answers `204`.
- It also adds `inspection`, the certificate as the [SSL checker](#check-ssltls) answers one: `pem`, `tls_version`, `cipher` (`name` only), `issues` and the `chain` the server sent, read from what the last scan kept, without a new connection. `hostname_match` is `null` when the target is an IP address scanned without a server name. `handshake_kept` is `false` when the certificate was last read before UCM kept these details: `tls_version` and `cipher` are then `null` and `chain` holds the certificate alone, until the next scan. `inspection` is `null` when the stored certificate cannot be read.
- `status` turns to `managed` as soon as the certificate enters UCM, by an import, an issuance or a completed request, without waiting for the next scan. This is written after the certificate is stored and never fails or delays that by more than a second: when the discovery cannot be written then, the next scan of the host does it. The certificate of a CA stored in UCM is `managed` too: `ucm_certificate_id` is then `null` and `GET /{disc_id}` gives `ucm_ca_id`.
- `DELETE /api/v2/discovery` (`admin:system`) deletes every record, or those of `profile_id`, and returns `deleted`.
- `export` returns CSV (default) or JSON (`format=json`) as a download, for the same `profile_id`, `status`, `expiry` and `search` filters as the list (10 000 rows at most). A CSV text cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return is written with a leading `'`, so a spreadsheet does not run it as a formula.
- `POST bulk-resolve-dns` (`admin:system`) resolves the reverse DNS names (`dns_hostname`) as a background job and answers `202` at once with `job` and a `Location`. The body is optional: `profile_id` (that profile's records but those in error or without a fingerprint) or `ids` (those records, whatever their status), else every record but those in error or without a fingerprint; `concurrency` (lookups in flight, 1 to 32, default 8) and `timeout` (seconds per lookup, 0.5 to 10, default 2). A name the system resolver finds (`/etc/hosts` included) replaces the stored one. When it says there is no such host or no data, a PTR query sent straight to the DNS servers (for a host name target, about its first address), within the same `timeout`, decides: NXDOMAIN or no PTR record clears the stored name, a PTR record that is a valid host name replaces it, a time-out, no server answering or any other failure keeps it. A time-out or a server failure of the system resolver keeps the stored name without that query. The option `resolve_dns` of a scan follows the same rule. One resolution runs at a time: another request answers `409` with the running `job` in `details`; while another kind of job holds the slot (a restore), the `409` says `Another job is active (<kind>)` and `details.job` gives its `id`, `kind`, `state`, `created_at` and `requested_by`. The job's end writes the audit line `discovery_bulk_dns`, named after its scope.
- `GET bulk-resolve-dns` (`admin:system`) reads the latest resolution, running or ended, from any node: `job` with `state`, `progress` (`done` of `total` records), `counts` (`updated`, `cleared`, `failed`), `scope` and, once ended, `message`; `job` is `null` when none ran. The job is also readable and cancellable through `/api/v2/system/jobs/{job_id}`.

### Scan Profiles and Runs
```http
GET /api/v2/discovery/profiles
POST /api/v2/discovery/profiles
GET /api/v2/discovery/profiles/{profile_id}
PUT /api/v2/discovery/profiles/{profile_id}
DELETE /api/v2/discovery/profiles/{profile_id}
POST /api/v2/discovery/profiles/{profile_id}/scan
POST /api/v2/discovery/scan
GET /api/v2/discovery/runs?profile_id=1
GET /api/v2/discovery/runs/{run_id}
GET /api/v2/discovery/runs/{run_id}/hosts?outcome=tls&outcome=dns&search=192.0.2&sort_by=outcome&page=1&per_page=50
GET /api/v2/discovery/runs/{run_id}/hosts/export?format=csv&outcome=tls
```
- `POST /profiles` (`201`): `name` (required, unique: `409`), `targets` (required, a non-empty list of at most 1000 hostnames, IP addresses or CIDR ranges), `ports` (a non-empty list of at most 100 integers from 1 to 65535), and optionally `description`, `schedule_enabled`, `schedule_interval_minutes` (1440 by default), `notify_on_new`, `notify_on_change`, `notify_on_expiry` (all true by default), `notify_email` (one valid address), `timeout` (1 to 30, default 5), `max_workers` (1 to 50, default 20), `resolve_dns` and `protocol`, which applies to every port of the profile (see the [SSL checker](#check-ssltls); a profile reads `auto` when none was set). `PUT` updates the same fields; `DELETE` answers `204`.
- `PUT /profiles/{profile_id}`: a new `schedule_interval_minutes` on a scheduled profile, or `schedule_enabled` turned on again, sets `next_scan_at` to now plus the interval, as creation does; any other update leaves it.
- `POST /profiles/{profile_id}/scan` starts a scan with the profile's settings and returns `scan_run_id`.
- `POST /scan` scans without a saved profile: `targets` (at most 500) or `subnet` (at most 1024 addresses), one of the two being required, plus `ports` (default `[443]`), `timeout` (1 to 30, default 5), `max_workers` (1 to 50, default 20), `resolve_dns` and `protocol` (as a profile's). It returns `scan_run_id`.
- `runs` lists scan runs (`items`, `total`); `runs/{run_id}` reads one, `404` when unknown. `outcomes` counts the hosts handled so far by outcome (`{"found": 2, "timeout": 40}`), while the scan runs too; it is `null` for a run made before 3.15 and empty for a run that stopped before its first host. `runs/{run_id}` adds `hosts_kept`: whether the list of its hosts can still be read.
- `runs/{run_id}/hosts` lists what the scan made of each host and port, while it runs and after: `target`, `port`, `sni_hostname` (set when the address served another certificate for that name), `outcome`, `error`, `checked_at` and `certificate` (`id`, `subject`, `issuer`, `not_after`, `status`, `dns_hostname`; `null` without one, or once its record was deleted). `outcome` is `found` (first certificate seen there), `changed`, `unchanged`, `tls` (the port is open but no certificate could be read), `error` (the check itself failed, or what the host sent could not be stored), `dns`, `network`, `blocked` (an address UCM does not scan), `timeout` or `refused`. `outcome` may be repeated as a filter, another value answers `400`; `search` matches the target, the server name, the error, the certificate subject and the reverse DNS name. It pages with `page` and `per_page` (default 50, 200 at most) or `limit` and `offset`. `sort_by`: `checked_at` (default), `target`, `outcome` (in the order above).
- `runs/{run_id}/hosts/export` downloads the same list, whole, as CSV (default) or JSON (`format=json`), with the same filters; CSV cells are neutralised as those of the certificates' export.
- The hosts are kept for the last ended scan of each profile, the last 20 ended scans without a profile and the running ones; older runs keep their counts.

---

## Key Recovery

Recovery of a certificate's archived private key goes through a request that an approver decides. Scopes: `write:key_recovery` opens a request and collects an approved key, `read:key_recovery` reads requests, `admin:key_recovery` approves and rejects. An unknown request answers `404`.

```http
POST /api/v2/certificates/{cert_id}/key-recovery
Content-Type: application/json

{ "reason": "Server rebuilt after a disk failure" }
```
Opens a request (`201`). `reason` is required, a string of at most 2000 characters; `400` when missing or when the certificate has no archived private key; `404` for an unknown certificate.

```http
GET /api/v2/key-recovery?status=pending
GET /api/v2/key-recovery/{id}
```
The list returns `requests` and `dual_control`, whether the approver must differ from the requester; it pages with `page` and `per_page` (default 500, 500 at most), `meta` carries `total`, and it sorts by `sort_by`: `id` (default, newest first), `requested_at`, `status` (pending, approved, recovered, expired, rejected, cancelled), `cert_cn`, `requested_by` (see [Sorting](#sorting)). `GET /{id}` reads one request whatever its age. A request carries `requested_by` and `decided_by`, the account names, and `requested_by_id` and `decided_by_id`, their account ids (`null` on a request opened before 3.1, and once that account is deleted; a restore points them at the account of the same username, or leaves them `null`).

A request opens one key. When the certificate is renewed before the key is collected, the request follows the certificate it was opened on, now a [previous version](#previous-versions), and `cert_id` names it; it never hands out the key of the new one. A request opened before 3.14 on a certificate renewed since answers `410`.

An approval stands until `expires_at`: the approval date plus `key_recovery_approval_hours` ([Settings](#settings), 1 to 720 hours, default 168), or plus 168 hours for one given before 3.12. Past it, `status` reads `expired`; a change of the setting moves no deadline already set. `?status=approved` leaves the expired requests out and `?status=expired` lists them. `expires_at` is `null` on a request never approved, and stays on a recovered one. A pending request does not expire.

```http
POST /api/v2/key-recovery/{id}/approve
POST /api/v2/key-recovery/{id}/reject
Content-Type: application/json

{ "note": "Ticket 1234" }
```
`admin:key_recovery`. `note` is optional; a longer note is cut to its first 2000 characters, one that is not a string, or a body that is not a JSON object, answers `400` and decides nothing. `409` when the request is no longer pending, an expired approval included: open a new request on the certificate. `approve` answers `403` when dual control is on and the caller is the requester (the same account id, or the same name), and `410` when the certificate no longer exists.

```http
POST /api/v2/key-recovery/{id}/recover
Content-Type: application/json

{ "password": "at-least-8-chars", "legacy": false }
```
Returns the key and certificate as a PKCS#12 download, once, after approval. `password` is required (`400` when it does not meet the export password rules); `legacy` selects the 3DES/SHA-1 profile. The bundle carries the whole chain UCM knows, the root included; an incomplete one is told in the headers, as under Export Certificate, and `require_chain` answers `409` instead, which leaves the approval as it was. These are the only options, in a JSON object body, read as described under Export Certificate (where the options go). `409` when the request is not approved, a concurrent download included: the first one claims the request and the others get `409`; a download that fails before the bundle is returned leaves it approved, with the same deadline. An expired approval answers `409` to everyone, administrators included, and the refusal is audited (`key_recovery.recover_denied`, reason `approval_expired`). `403` unless the caller is the requester's account (by id: a later account with the same name is not) or holds `admin:key_recovery`, `410` when the certificate or key is gone.

---

## CRL & OCSP

### Get CRL List
```http
GET /api/v2/crl
```

### Get CRL for CA
```http
GET /api/v2/crl/{ca_id}
```

Each CRL carries `unlisted_revocations`, the number of final revocations of unexpired certificates it does not
list, and `signing_block`, what stops UCM from signing the next one (a `cause` of
[Where a Revocation Stands](#where-a-revocation-stands)) or `null`. A revoked certificate stays on the CRL
until a complete CRL issued after its expiry has listed it (RFC 5280 §3.3).

`crl_number` and `base_crl_number` are JSON numbers, which a JavaScript client rounds above 2^53 (a number made of
the date and time passes it). `crl_number_text` and `base_crl_number_text` carry the same values as text, always exact.
For an uploaded CRL without a CRL number, `crl_number_text` is `null` and `crl_number` is only the rank UCM gives it.

### Regenerate CRL
```http
POST /api/v2/crl/{ca_id}/regenerate
```

Requires `write:crl`. Offline CAs return `400`. A CRL that cannot be signed answers with the cause and what to do, audited `crl_generation_failed`. Response metadata omits PEM by default; fetch PEM with `GET /api/v2/crl/{ca_id}`.

Generated CRLs include **Authority Key Identifier** = issuing CA **Subject Key Identifier** (RFC 5280 §5.2.1).

### Get Delta CRL
```http
GET /api/v2/crl/{ca_id}/delta
```

### Regenerate Delta CRL
```http
POST /api/v2/crl/{ca_id}/delta/regenerate
```

Requires CDP + delta CRL enabled on the CA, and an existing complete CRL.

### CRL Schedule
```http
GET /api/v2/crl/{ca_id}/config
POST /api/v2/crl/{ca_id}/config
```

Full CRL schedule per CA. `POST` takes these names, not the `crl_...` ones `GET` answers with. It accepts `validity_days` (1 to 1825, default 7; values above 365 are meant for offline root CAs),
`publish_interval_hours` (1 to 8760 or null for the legacy regenerate near expiry
behaviour) and `digest` (`sha256`, `sha384`, `sha512`). The publish interval must
not exceed the validity window: publishing more often than the validity gives
relying parties a grace period. Responses include the computed `next_publish`,
also present in CRL metadata responses when a cadence is configured.

A CA whose key signs without a separate digest (ML-DSA, Ed25519, Ed448) has
`crl_digest: null`; a non-empty `digest` is refused with `400` and an empty one
clears the stored value. A digest stored before that was known is ignored when
signing and shown in the CA object as `crl_digest_ignored`, so it can be cleared
(`null` otherwise).

### OCSP Status
```http
GET /api/v2/ocsp/status
```

### OCSP Statistics
```http
GET /api/v2/ocsp/stats
```

### CRL Automation
```http
POST /api/v2/crl/{ca_id}/auto-regen
Content-Type: application/json

{ "enabled": true }
```
Permission `write:crl`. Turns the CA's CRL distribution point, and so automatic regeneration, on or off; `enabled` is a JSON boolean and toggles the current state when omitted. Enabling without a CDP URL generates one from the protocol base URL; `400` when none is configured in Settings.

```http
POST /api/v2/crl/{ca_id}/delta-config
Content-Type: application/json

{ "enabled": true, "interval": 24 }
```
Permission `write:crl`. `interval` is the delta CRL period in hours, from 1 to 168 (`400` otherwise). Both fields are optional.

---

## AIA CA Issuers

Public endpoints for downloading CA certificates (RFC 5280 §4.2.2.1). No authentication required.

### Download CA Certificate (DER)
```http
GET /ca/{ca_refid}.cer
```

**Response**: `application/pkix-cert`: DER-encoded X.509 certificate

Also accepts legacy numeric CA ID: `GET /ca/{ca_id}.cer`

```bash
curl http://your-server:8080/ca/550e8400-e29b-41d4-a716-446655440000.cer -o ca.cer
openssl x509 -in ca.cer -inform DER -text -noout
```

### Download CA Certificate (PEM)
```http
GET /ca/{ca_refid}.pem
```

**Response**: `application/x-pem-file`: PEM-encoded X.509 certificate

```bash
curl http://your-server:8080/ca/550e8400-e29b-41d4-a716-446655440000.pem -o ca.pem
```

### Download CA Certificates Bundle (PKCS#7)
```http
GET /ca/{ca_refid}.p7c
```

**Response**: `application/pkcs7-mime`: certs-only CMS (RFC 5280 section 4.2.2.1) holding the CA certificate
and its servable cross-certificates. An unreadable certificate is left out and logged; `404` when none is readable.

### Download a Cross-certificate
```http
GET /ca/{ca_refid}/cross/{xid}.cer
```

**Response**: `application/pkix-cert`. A revoked, expired or not yet valid cross-certificate, or one of a revoked CA, answers `404`.
`.cer` and `.pem` return the served cross-certificate when the CA has one, otherwise its own certificate. Responses are cached for 24 hours, so a change reaches clients after that delay.

### AIA CA Issuers Configuration

Per-CA toggle available via the CRL/OCSP management page or API:

```http
GET /api/v2/cas/{ca_id}          # Returns aia_ca_issuers_enabled, aia_ca_issuers_url
PATCH /api/v2/cas/{ca_id}        # Set aia_ca_issuers_enabled: true/false (write:cas)
```

When enabled, issued certificates include the CA Issuers URL in their Authority Information Access extension:

```
Authority Information Access:
    OCSP - URI:http://your-server:8080/ocsp
    CA Issuers - URI:http://your-server:8080/ca/{ca_refid}.cer
```

---

## Users

### List Users
```http
GET /api/v2/users
```

### Create User
```http
POST /api/v2/users
Content-Type: application/json

{
  "username": "newuser",
  "email": "newuser@example.com",
  "password": "SecurePassword123!",
  "role": "operator",
  "full_name": "New User"
}
```

### Get User
```http
GET /api/v2/users/{user_id}
```

### Update User
```http
PUT /api/v2/users/{user_id}
Content-Type: application/json

{
  "email": "updated@example.com",
  "role": "admin",
  "full_name": "Updated Name"
}
```
On one's own account, a new `email` needs `current_password` when the account has a local password (`403` with `details.reauth` `password` without it or when it is wrong), and the change is audited as `profile_email_change` with a notice to the old address, as on `PATCH /api/v2/account/profile`. Another user's email needs no proof.

### Toggle User Status
```http
PATCH /api/v2/users/{user_id}/toggle
```

### Reset User Password
```http
POST /api/v2/users/{user_id}/reset-password
Content-Type: application/json

{
  "new_password": "NewSecurePassword123!"
}
```

### Import Users
```http
POST /api/v2/users/import
Content-Type: multipart/form-data

file=@users.csv
```
```csv
username,email,full_name,role,password
john.doe,john@example.com,John Doe,operator,SecurePass123!
```
- The `file` field holds a UTF-8 CSV file whose name ends in `.csv` (`400` otherwise), of 5 MB at most (`413`); the import stops after 10 000 rows and says so in `errors`. `username`, `email` and `password` are required on each row, `role` is one of the built-in roles (`viewer` when empty) and `full_name` is optional. Each account is local and created active with that password.
- A row is skipped, and named in `errors`, when a field is missing, the password fails the password policy, the role is unknown, the username exists or a local account already uses the e-mail (an SSO account's e-mail may be taken). The answer gives `imported`, `skipped` and `errors`; `409` names the e-mail or username another request took first, and nothing is imported then.
- It needs `write:users` and an admin caller (`403` otherwise). Audit action `user_import`.

### Delete User
```http
DELETE /api/v2/users/{user_id}
```

The approval requests the account made and the votes it gave stay, under the name it had. Its requests still open are
cancelled with that reason, and its approvals on the open requests of others no longer count. The number of an account
is never given to another one.

### More User Operations
```http
POST /api/v2/users/{user_id}/toggle-active
POST /api/v2/users/{user_id}/unlock
POST /api/v2/users/{user_id}/reset-2fa
GET /api/v2/users/{user_id}/sso-identities
POST /api/v2/users/{user_id}/sso-identities
POST /api/v2/users/{user_id}/sso-identities/{identity_id}/reset
DELETE /api/v2/users/{user_id}/sso-identities/{identity_id}
POST /api/v2/users/bulk/delete
GET /api/v2/users/password-policy
POST /api/v2/users/password-strength
```
- `toggle-active` is the same route as `PATCH /api/v2/users/{user_id}/toggle`. `403` for your own account, `409` when it would deactivate the last active admin. Demoting, deactivating and deleting an administrator, and the SSO role sync, decide under one lock on the set of administrators (a PostgreSQL advisory lock, on every HA node; the write lock on SQLite): two administrators acting on each other at once never leave none, one of the two is refused (`409`, or a `failed` entry of `bulk/delete`). These routes need `write:users` and an admin caller (`403` otherwise); `404` for an unknown user.
- `unlock` clears a lockout and answers `Account is not locked` when there was none.
- `reset-2fa` clears the user's second factor, the break-glass for a locked-out user.
- `sso-identities` lists the providers that open the account (`read:users`): `id`, `provider_id`, `provider_name`, `provider_type`, `external_id` (the stable identity, `null` until the first sign-in binds it), `orphan_of` (the IdP key a deleted provider left, `provider_id` then `null`), `state` (`bound`, `pending` or `orphan`), `created_at`, `bound_at` and `created_by` (the administrator who attached it), `expected_tenant` (for a provider with accepted tenants, the only tenant whose sign-in may bind a pending attachment by username or e-mail; `null` for none) and `provider_tenants` (the tenants its provider accepts, `[]` for none). The user objects carry the same list as `sso_identities`, and `auth_source` is `local` (no row) or `sso`.
- `POST sso-identities` takes `{"provider_id": 1}` (required, `400` otherwise) and attaches that provider to any account; the providers it has keep opening it, and an orphan the same IdP left on it is taken back with its identity. It answers `201` with the user, `409` when the provider is already attached (reset its identity instead) or when the identity of that orphan already opens another account through the provider, `404` for an unknown user or provider. The next sign-in through the provider with the account's username or email binds its identity. A password the account has is kept unless `"remove_password": true` is sent (a boolean, `400` otherwise), which removes it and any pending reset link so no password login opens the account (the password reset by e-mail sends it no link either; `400` on the caller's own account), and an account without password is not asked to set one. For a provider with accepted tenants, `"expected_tenant"` names the tenant whose sign-in may bind the attachment by username or e-mail (one of the accepted tenants, `400` otherwise, and `400` for a provider without them); without it no sign-in binds it. Audit action `user_sso_attach`, which names the account's providers before.
- `POST sso-identities/{identity_id}/reset` clears the stable identity of that attachment (the IdP changed it): the next sign-in through the provider with the account's username or verified e-mail binds the new one. An attachment not bound yet is left as it is (`200`, nothing closed). For a provider with accepted tenants, the binding sign-in must come from the expected tenant: by default the tenant of the cleared `<tid>/<sub>` while the provider still accepts it, else none; `{"expected_tenant": "<tid>"}` sets another accepted one (`400` otherwise) and `null` none, also on an attachment not bound yet. Audit action `user_sso_reset`.
- `DELETE sso-identities/{identity_id}` detaches that provider; the account's other providers keep opening it. When the last one goes the account becomes local, and one without password must set one (`force_password_change`); `409` while a local account already uses its e-mail (e-mail is unique among local accounts). Audit action `user_sso_detach`; `404` for an attachment of another account.
- Attaching, resetting and detaching close the account's sessions (the caller's own session stays) and give their count in `meta.other_sessions_closed` (`null` when the session store cannot count them); API keys, security keys and mTLS certificates are kept. They need `write:users`, a permission reserved to the administrator role (`403` otherwise), and an API key cannot use them on its owner's account.
- `bulk/delete` needs `delete:users` and an admin caller, and takes `{"ids": [...]}` (a non-empty list of at most 100). Each user is deleted with the mTLS certificates it enrolled. The result lists `success` ids, `failed` entries (`{id, error}`: own account, last active admin, not found) and `unrevoked` certificates left valid.
- `password-policy` and `password-strength` are public: the first returns the password requirements, the second takes `{"password": "..."}`, 4,096 characters at most (`400` above), and returns its strength.

### User mTLS Certificates (admin)
```http
GET /api/v2/users/{user_id}/mtls/certificates
POST /api/v2/users/{user_id}/mtls/certificates
DELETE /api/v2/users/{user_id}/mtls/certificates/{cert_id}
```
Permission `admin:users`. `POST` takes `mode`: `generate` (default) issues a certificate for the user from `ca_id` (or the configured mTLS CA; `validity_days` default 365, or `validity_seconds`, see Issue Certificate; `name` optional) and returns the `certificate` and `private_key` once; `import` takes `pem` (required) and `name` and enrolls an existing certificate (`409` when it is already enrolled, `400` when revoked or invalid). `201` in both cases. For one's own account, `POST` also needs `password` (or `code` for an account without one; `403` with `details.reauth` otherwise), as `/api/v2/mtls/certificates`. `DELETE` removes the enrollment (`404` for an unknown user or certificate).

---

## Roles & Permissions (RBAC)

### List Roles
```http
GET /api/v2/rbac/roles
```

`data` is the list of custom roles, each with `id`, `name`, `description`, `permissions`, `all_permissions`, `scoped_permissions`, `ca_ids`, `inherits_from`, `inherited_permissions`, `inherited_scopes`, `parent_name`, `is_system`, `user_count` and `created_at`. Permission `read:users`.

### Get Role Details
```http
GET /api/v2/rbac/roles/{role_id}
```

`role_id` is the numeric id of a custom role. Permission `read:users`.

### List All Permissions
```http
GET /api/v2/rbac/permissions
```

### Update or Delete a Custom Role
```http
PUT /api/v2/rbac/roles/{role_id}
DELETE /api/v2/rbac/roles/{role_id}
```

Renaming or deleting a custom role that an SSO provider's `role_mapping` cites is refused with `409`; the message lists the providers. Update the mapping first. A user's `custom_role_source` is `"sso"` when the role came from the SSO role mapping and `null` when it was assigned by hand; writing `custom_role_id` through `PUT /api/v2/users/{user_id}` resets it to `null`.

### Custom Roles and Effective Permissions
```http
POST /api/v2/rbac/roles
GET /api/v2/rbac/effective-permissions/{user_id}
GET /api/v2/groups/available-permissions
```
Permission `admin:users` for the first two, `read:groups` for the third. `POST` creates a custom role: `name` (required, letters, digits, spaces, hyphens and underscores, not a built-in name: `409`; unique: `409`), `description`, `permissions` (a list drawn from `GET /api/v2/rbac/permissions`) and `inherits_from`, the id of the parent role: a custom role, or the built-in Operator, Auditor or Viewer row of `GET /api/v2/rbac/roles` (Administrator, No access and any other built-in row: `400`). `PUT` applies the same rule, and accepts the parent a role already has. `effective-permissions` returns exactly what authorization applies to a user. `available-permissions` returns the sorted list of permissions a group may grant.

The built-in roles are `admin`, `operator`, `auditor`, `viewer` and `none`. `none` grants no permission: the account holds what its custom role and groups give, nothing more. It is accepted wherever a built-in role is chosen (account creation and update, CSV import, SSO role mapping and `default_role`) and its name is reserved.

**Limiting permissions to some CAs.** A custom role (`POST`, `PUT /api/v2/rbac/roles/...`) and a group (`POST`, `PUT /api/v2/groups/...`) take two more fields, returned by their `GET`:

- `scoped_permissions`: permissions granted on the CAs of `ca_ids` only. Allowed: `meta.scopable` of `GET /api/v2/rbac/permissions` for a role (`read:certificates`, `write:certificates`, `delete:certificates`, `read:private_keys`, `read:csrs`, `write:csrs`, `delete:csrs`, `read:cas`, `read:approvals`, `write:approvals`, `read:key_recovery`, `write:key_recovery`), `meta.scopable` of `GET /api/v2/groups/available-permissions` for a group (the same, less `delete:certificates` and `read:private_keys`). Another permission answers `400` `Permission cannot be limited to CAs: <name>`; one also in `permissions`, sent in the same request or already stored, answers `400` `Permission both global and limited to CAs: <name>`, except a stored `read:cas` beside `write:cas` (below). `write:cas` includes `read:cas` on every CA, so a `read:cas` limited beside a `write:cas` of the role or group is stored in `permissions` instead, `ca_ids` unchanged: on creation and on every update, a partial one included (sending only `permissions` with `write:cas`, or only `scoped_permissions` with `read:cas` to one already holding `write:cas`); the answer and the `GET` show the stored lists.
- `ca_ids`: the ids of the CAs, a flat list (a CA does not cover its sub-CAs). An unknown id answers `400` `CA not found: <id>`. A deleted CA leaves every list, with an audit entry on each role and group concerned; a list left empty grants nothing.

A custom role also returns, read only, what its parent chain grants (for a built-in parent, what that role grants in the running version, as authorization reads it): `inherited_permissions`, the permissions granted on every CA, and `inherited_scopes`, `{"read:csrs": [3]}`, those the parents limit to some CAs, less any granted on every CA. With `write:cas` up the chain, `read:cas` is in `inherited_permissions` and never in `inherited_scopes`; `all_permissions` also lists `read:cas` beside `write:cas`. Both are empty without a parent and for a built-in role.

The permissions of every source are united: a permission granted on every CA by the built-in role, a link of the custom role or a group is global; otherwise it covers the union of the CAs of the sources that limit it. `GET /api/v2/rbac/effective-permissions/{user_id}` lists the global ones in `data` and the limited ones in `meta.ca_scopes`, `{"read:certificates": [3, 5]}` (empty for an administrator); `write:cas` adds `read:cas` to `data`, and the session and `/auth/verify` list it the same way. A route that does not apply the CA scope refuses a permission held on some CAs only with `403`: certificate discovery, the Microsoft CA connections, the OPNsense import, the smart import (`/api/v2/import/analyze`, `/execute`) and the TSA signer certificate, whose certificates have no CA of UCM or span every CA. The guide is [Access Control](RBAC.md).

#### What a limited account gets

- **Lists, searches and counts** (certificates, CSRs, CAs, global search, exports, bulk export, statistics, dashboard, template usage counts, approvals, key recovery requests) hold only the rows of the caller's CAs, and `meta.total` counts them. A `ca_id` filter outside the scope gives an empty list.
- **One object outside the read scope** (certificate, CSR, CA, approval or recovery request) answers `404` with the message of an absent one (`Certificate not found`, `CA not found`...). **Readable, but the action's permission does not cover its CA**: `403` `Insufficient permissions for this CA`.
- **Bulk routes** report an id outside the scope in `failed` with `Not found`, as an absent id, and one readable but not covered with `Insufficient permissions for this CA`; the others are carried out.
- **Issuing** (`POST /api/v2/certificates`, CSR signing) to a CA the caller does not read answers `404` `CA not found`, to a CA it reads without `write:certificates` on it `403`.
- **Importing** a certificate whose issuer is not a CA of the caller's `write:certificates` scope, a CA UCM does not hold included, answers `400` `The certificate was not issued by a CA in your scope`.
- **Hybrid pairs (RFC 9763)**: revoking a member with its partner, lifting their hold together, renewing a member and the `hybrid-bundle` export need the scope on both members, else `403` `The related certificate is outside your scope`.
- **Pending CSRs** have no CA: a holder of `read:csrs` on some CAs lists the pending requests it created (`created_by`) and the signed requests of its CAs.
- **Approvals**: a request is in a scope by its `ca_id`; one with no `ca_id` is for holders on every CA, and so is every `ca_revocation` and `cross_revocation` request. A `ca_creation` or `cross_signing` request is in the scope of the CA that signs, and its requester must still hold `write:cas` when it is approved. An approve vote on a certificate, CSR, renewal or revocation request whose requester no longer holds `write:certificates` on its CA closes it as rejected, with the comment `The requester no longer holds write:certificates on this CA`.
- **Certificates without a CA of UCM** (unknown issuer, Microsoft CA, ACME client toward an outside CA, orphan) are for holders on every CA only.
- **WebSocket**: `read:certificates` held on some CAs opens a socket, which receives the certificate and CA events of the CAs its `read:certificates` and `read:cas` scopes cover.

---

## Dashboard

### Get Statistics
```http
GET /api/v2/dashboard/stats
```

**Response:**
```json
{
  "data": {
    "total_cas": 3,
    "total_certificates": 150,
    "valid": 112,
    "expiring_soon": 8,
    "expired": 25,
    "revoked": 5,
    "chain_revoked": 0,
    "pending_csrs": 3,
    "acme_renewals": 4,
    "ssh_cas": 1,
    "ssh_certificates": 10,
    "ssh_user_certs": 6,
    "ssh_host_certs": 4
  }
}
```

`valid` and `expiring_soon` leave out the certificates under a revoked CA, counted in `chain_revoked`; see [Certificate under a revoked CA](#certificate-under-a-revoked-ca).

### Get Expiring Certificates
```http
GET /api/v2/dashboard/expiring-certs?limit=10
```

The next certificates to expire, neither expired nor revoked, soonest first. The previous versions of a renewed certificate are not among them.

### Get Recent CAs
```http
GET /api/v2/dashboard/recent-cas?limit=5
```

### Get Recent Activity
```http
GET /api/v2/dashboard/activity?limit=20
```

No paging: only `limit` is read.

A database failure returns 500, never an empty `activity` list.

### Get System Status
```http
GET /api/v2/dashboard/system-status
```

Any authenticated caller; an API key needs `read:dashboard`. Each service is a `{status, message}` pair, `status` being `online`, `warning` or `offline`: `database`, `acme`, `scep`, `est`, `ocsp`, `crl`, `tsa` and `core` for every caller, `key_encryption` only for a caller holding `admin:system`, and `smtp`, `webhooks`, `auto_renewal` and `strict_readers` only for a caller holding `read:settings` (the gate and the rules of the same witnesses on `/dashboard/health`; one that cannot be read is `{"status": "warning", "message": "Status unavailable"}`). The CAs counted by `ocsp` and `crl` are those of the caller's `read:cas` scope (`ocsp` reads `Enabled` when OCSP runs only on CAs it does not read); the ACME account count and the SCEP profile count show only to holders of `read:acme` and `read:scep`.

**Response:**
```json
{
  "data": {
    "database": { "status": "online", "message": "Connected" },
    "acme": { "status": "online", "message": "Enabled" },
    "smtp": { "status": "online", "message": "Host: mail.example.com" },
    "webhooks": { "status": "offline", "message": "No endpoints" },
    "auto_renewal": { "status": "online", "message": "Scheduled" },
    "core": { "status": "online", "message": "Operational" }
  }
}
```

### Get Certificate Trend
```http
GET /api/v2/dashboard/certificate-trend?days=30
```

**Response:**
```json
{
  "data": {
    "trend": [
      { "date": "2026-01-28", "issued": 5, "revoked": 1 },
      { "date": "2026-01-29", "issued": 3, "revoked": 0 }
    ]
  }
}
```

`days` is kept between 1 and 90; each entry is a UTC day, the oldest first. A failure to read the
counts answers `500`, never an empty `trend`.

### Overview Aggregates
```http
GET /api/v2/dashboard/queue?limit=100
GET /api/v2/dashboard/queue?kind=crl_due&kind=crl_missing
GET /api/v2/dashboard/health?days=7
GET /api/v2/dashboard/compliance
GET /api/v2/dashboard/issuance?days=7
GET /api/v2/dashboard/expirations?days=90
GET /api/v2/dashboard/revocation?limit=10
```
Scope `read:dashboard`. A `days` outside its range is refused with 400.

`queue` lists `{kind, tier, id, label, due_at, href_hint}` items, critical first then by `due_at` (at most `limit`, 100); an expired trust anchor comes after the other critical items, the most recently expired first, with the full total per kind in `counts`. A repeated `kind` restricts the items, not the counts, to those kinds; an unknown kind is refused with 400. An `approval_pending` item adds `request`, which names it as `GET /api/v2/approvals` does: `id`, `request_type`, `requester_username`, `request_summary` (`cn`, `label`, `reason_only`, `trigger`) and `created_at`; and `decidable`, whether the caller may approve it (not its own request, one it voted on, or one of a group it is not in). `decidable` beside `counts` is the number of those, the one `GET /api/v2/approvals/stats` gives. A `crl_due` or `crl_missing` item adds `can_publish`, `false` when the CA is offline or has no key, and so cannot sign its CRL.

| kind | critical | warning |
|------|----------|---------|
| `acme_order_failed` | invalid server order of the last 7 days | |
| `acme_client_renewal_failed` | client order with renewal failures | |
| `approval_pending` | expires within 24 h | otherwise |
| `scep_request_pending`, `key_recovery_pending` | | always |
| `revocation_unpublished` | CA whose CRL does not list a final revocation of an unexpired certificate; the item adds `count`, `cause` and `can_publish`, `due_at` is the oldest of these revocations. The CA is then not listed under `crl_due` | |
| `crl_due` | newest full CRL stale | `next_update` within min(24 h, half the CA's CRL validity) |
| `crl_missing` | active CA with CDP and no CRL | |
| `crl_refused` | active CA in CA/Browser Forum mode with an unexpired certificate or record on hold: the mode refuses to sign its CRL (BR 4.9.13) | |
| `manual_renewal_due` | expires within 24 h | expires within 30 days |
| `client_renewal_overdue` | | protocol certificate without a stored key, expires within 7 days |
| `auto_renewal_blocked` | due for auto-renewal (within `auto_renewal_days` of expiry and in the last third of its lifetime), its CA offline, revoked, expired or keyless | |
| `renewal_declined` | | renewal rejected by an approver during the current lifetime, expires within 30 days, not superseded by a live certificate |
| `ca_expiring` | expires within 90 days | expires within a year |
| `deploy_binding_left_behind` | deploy binding a renewal left on the previous certificate; `href_hint` is `/certificates/{certificate_id}?binding={id}` | |
| `https_binding_left_behind` | HTTPS binding a renewal left on the previous certificate | |
| `truststore_expiring` | trust anchor already expired, however long ago | trust anchor expiring within 90 days |
| `hsm_provider_suspended` | HSM provider whose module refused its PIN or credentials: UCM no longer uses it. `due_at` is when | |
| `hsm_provider_failing` | HSM provider that cannot be reached, or does not answer in time, since `due_at` | |
| `auto_renewal_failed` | certificate the last auto-renewal pass could not renew, listed past its expiry too, until it is renewed, replaced, revoked, archived or its renewal rejected | |
| `deploy_failed`, `crl_deploy_failed` | certificate, or CRL of a CA, whose last delivery to at least one server failed after its last attempt | |
| `acme_client_order_failed` | first order to a public CA, of the last 7 days, that ended in error, and no newer order for the same names | |
| `alert_email_failing` | none of the alert recipients received its last message | alerts on without a recipient or without a mail server ready to send, or some recipients refused |

A failure adds `cause`, the error recorded (`auto_renewal_failed`, `acme_client_renewal_failed`, `acme_client_order_failed`). A failed deployment adds, for a caller holding `read:deploy` only, `cause`, `targets` (names) and `deliveries` (the ids to send to `POST /api/v2/deploy/deliveries/{id}/retry`), 20 at most. `alert_email_failing` adds `reason` (`no_recipient`, `no_server` or `refused`) and `cause`, its `label` holds the addresses.

Each kind needs the read permission of its rows: `read:acme` (`acme_order_failed`, `acme_client_renewal_failed`), `read:approvals` (`approval_pending`), `read:scep` (`scep_request_pending`), `read:key_recovery` (`key_recovery_pending`), `read:cas` (the CRL kinds and `ca_expiring`), `read:certificates` (the certificate and binding kinds) and `read:truststore` (`truststore_expiring`), `read:hsm` (the HSM kinds), `read:settings` (`alert_email_failing`). `auto_renewal_failed` and `deploy_failed` follow `read:certificates`, `crl_deploy_failed` follows `read:cas`, `acme_client_order_failed` follows `read:acme`. Without it the kind is neither listed nor counted; held on some CAs only, it lists the rows of those CAs. `truststore_expiring` has `href_hint` `/truststore/{id}`, the HSM kinds `/hsm?item={id}`.

Certificates counted are issued, not revoked, not archived and, except for `auto_renewal_failed` and `deploy_failed`, not expired. For its renewal a certificate appears under one kind only, by precedence `auto_renewal_blocked` > `auto_renewal_failed` > `renewal_declined` > `manual_renewal_due` > `client_renewal_overdue`. `manual_renewal_due` leaves out what auto-renewal, the enrolling client (ACME, the ACME proxy, SCEP, EST, WSTEP without a stored key), UCM's ACME client or the delegated OCSP responder task renews, a declined renewal, and a certificate superseded by a live one beyond the 30 days with the same subject, DNS and IP SANs from the same CA. For certificates obtained over ACME from another CA (UCM's ACME client or proxy), the replacement is a live one obtained the same way, with the same common name, DNS and IP SANs, that ends later, whichever CA issued it.

`href_hint` carries the object in the query (`request`, `order`, `ca`) and the tab (`tab`) the page reads; `contracts/queue_links.json` lists them. `GET /api/v2/key-recovery/{id}` (`read:key_recovery`) reads one recovery request like the two reads above.

`health` gives per protocol (`acme`, `scep`, `est`, `tsa`, `scheduler`) the `basis` it is measured on and, for `acme`, `scep` and `est`, one `{date, ok, failed}` entry per UTC day (`days` 1 to 30) in `periods`; `periods` is null for `tsa` and `scheduler`. `tsa` is present while the TSA is enabled, with the `state`, `alert` and `severity` of the table below. `scheduler` carries `by_status` and `stale`, which the latest `last_status` does not replace. `smtp`, `webhooks` and `auto_renewal` are present only for a caller holding `read:settings`, with a `state` and no series: `smtp` is `not_configured`, `disabled`, `incomplete` (port or From address missing) or `ready`; `webhooks` is `not_configured`, `none_active` or `active` (`count`); `auto_renewal` is `enabled` or `disabled`; `strict_readers` (also `read:settings`) is `ok`, or `found` with `alert` true, `count` the stored CAs (of the caller's `read:cas` scope) and certificates (of its `read:certificates` scope) strict X.509 readers refuse and `items` the first 50 of them, CAs first, as `{type, id, refid, name, defects}` (`type` `ca` or `certificate`, `defects` such as `subject emailAddress (IA5String)` or `empty subjectAltName`); a witness whose read fails is `unavailable`, with `alert` true. `alert` is true for `disabled` and `incomplete` mail and for `none_active`, never for a setting that is simply not configured. `compliance` counts the live certificates by key algorithm and weakness; each counter, and each key algorithm, carries `filter_available` and a `filter_hint`: query parameters that the certificate list applies as given and that reproduce the count exactly (see below). `population` names the set counted, the one `GET /api/v2/certificates/compliance` scores: `{"definition": "active", "criteria": ["issued", "not_revoked", "not_archived", "not_expired"], "filter_hint": {"live": "true"}, "count": 211}`. `compliant` counts its certificates under none of the five counters. `score` is `{average, grade, distribution}`: the average compliance score (0 to 100, rounded), its grade (null on an empty set) and the number of certificates per grade `A+` to `F`, the figures of `/certificates/compliance`.

`issuance` gives per CA and per day (`days` 1 to 90) `issued` (by `created_at`) and `renewed` (in place, by `renewed_at`: the last renewal of each certificate in the window, so a certificate renewed several times counts once), and the issuances per source. `flow` counts issuances and in-place renewals together per UTC day and source group: `groups` maps `acme` (`acme`, `acme_client`, `letsencrypt`), `scep`, `est`, `wstep` and `import` to their sources, `manual` taking every other source, unset included; `periods` holds `{date, acme, scep, est, wstep, import, manual, total}` per day, `by_group` and `total` the window, and `previous` (`from`, `to`, `by_group`, `total`) the `days` days before it, where a certificate renewed in both periods counts in the later one only.

```json
"flow": {
  "groups": {"acme": ["acme", "acme_client", "letsencrypt"], "scep": ["scep"], "est": ["est"], "wstep": ["wstep"], "import": ["import"], "manual": null},
  "periods": [{"date": "2026-11-22", "acme": 4, "scep": 1, "est": 0, "wstep": 0, "import": 0, "manual": 2, "total": 7}],
  "by_group": {"acme": 121, "scep": 30, "est": 12, "wstep": 0, "import": 3, "manual": 18},
  "total": 184,
  "previous": {"from": "2026-09-24", "to": "2026-10-23", "by_group": {"acme": 98, "scep": 25, "est": 10, "wstep": 0, "import": 1, "manual": 17}, "total": 151}
}
```

`expirations` (`days` 1 to 365, 90 by default) counts, per UTC day from today to `days` - 1 days ahead, the issued certificates not revoked that expire that day, today from now on (archived ones included: the list's `valid` and `expiring` statuses together). Each `periods` entry is `{date, total, manual, automatic, to_renew, signers, cas, infrastructure}`: `automatic` counts the sources in `automatic_sources` (`acme`, `letsencrypt`, `scep`, `est`, `wstep`, `acme_client`), `manual` the rest; `to_renew` those to renew by hand now, the queue's `manual_renewal_due` (a short-lived certificate only in the last third of its life); `signers` the dedicated TSA signer and delegated OCSP responders among them; `cas` the active CAs (not revoked, not expired, holding their certificate) expiring that day, which are not certificates and not in `total`; `infrastructure` is true when `signers` or `cas` is. The top level repeats `days`, `from`, `to`, `after` (the instant counted from), the totals, and a `filter_hint` that reproduces the window in the certificate list; one day or week is the same `status` with `expires_from` set to its first day and `expires_to` to the day after its last.

```json
{
  "days": 90, "from": "2026-11-22", "to": "2027-02-19", "after": "2026-11-22T14:03:00.120000Z",
  "total": 64, "manual": 40, "automatic": 24, "to_renew": 3, "cas": 1, "signers": 0,
  "automatic_sources": ["acme", "letsencrypt", "scep", "est", "wstep", "acme_client"],
  "filter_hint": {"status": ["valid", "expiring"], "expires_to": "2027-02-20"},
  "periods": [{"date": "2026-12-14", "total": 10, "manual": 8, "automatic": 2, "to_renew": 0, "signers": 0, "cas": 0, "infrastructure": false}]
}
```

`revocation` sorts the active CAs (not revoked, not expired, holding their certificate) by their newest full CRL, as the queue's `crl_due` and `crl_missing` read it: `current` (next update ahead), `stale` (next update past), `incomplete` (a final revocation the CRL does not list, whatever its dates), `missing` (distribution point, no CRL) and `no_cdp` (no distribution point), which add up to `total`; `ocsp_enabled` counts those with OCSP, `to_publish` is `stale` plus `missing` plus `incomplete`. `items` lists at most `limit` (10 by default, 100 at most) CAs with a distribution point, missing first, then stale by oldest next update, then current by next update: `{ca_id, name, state, next_update, ocsp_enabled, offline, can_publish, href_hint}`, `can_publish` false for an offline CA or one without a key.

```json
{
  "total": 136, "current": 126, "stale": 2, "missing": 1, "incomplete": 0, "no_cdp": 7, "ocsp_enabled": 3, "to_publish": 3,
  "items": [{"ca_id": 12, "name": "Intermediate Tests", "state": "missing", "next_update": null, "ocsp_enabled": false,
             "offline": false, "can_publish": true, "href_hint": "/crl-ocsp?ca=12"}]
}
```

The tiles of CAs and HSM modules need no route of their own: `GET /api/v2/cas` gives each CA's validity, key (`uses_hsm`, `hsm_provider_id`, `hsm_provider_name`), `offline`, `ocsp_enabled` and `cdp_enabled`, `GET /api/v2/crl` its CRL's `next_update` and `is_stale`, `issuance?days=30` its activity per day, and `GET /api/v2/hsm/providers` each module's `status`, `last_tested_at` and `key_count`.

| `tsa` state | meaning | `alert` | `severity` |
|-------------|---------|---------|------------|
| `dedicated` | a dedicated signing certificate signs | false | null |
| `no_signer` | no dedicated signer configured and the CA certificate cannot sign in its place (a dedicated certificate is required, or no CA is designated, or the designated CA is not found, has no certificate or key, is offline, outside its validity period, revoked in its chain or has a key that does not sign timestamps): `/tsa` answers 503 | false | null |
| `ca_certificate` | the CA certificate signs (dedicated certificate no longer required): its tokens fail RFC 3161 §2.3 | true | `warning` |
| `expiring` | dedicated signer within 30 days of expiry, `days_left` | true | `critical` |
| `unusable` | dedicated signer that cannot sign, `reason`: `expired`, `revoked`, `key_unavailable` or `invalid` | true | `critical` |
| `unavailable` | the check itself failed | true | `critical` |

#### Certificate list filters

`GET /api/v2/certificates` accepts the filters below, ANDed with the existing ones. A counter and its filter are built from the same SQL expression (`services/dashboard_aggregates.py`). An unknown parameter is ignored; an invalid value of a known filter is refused with 400.

| Parameter | Meaning |
|-----------|---------|
| `live=true` | issued, not revoked, not archived, not expired (the set the compliance counters are taken over) |
| `key_algo` (repeatable) | exact `key_algo` value |
| `key_algo_prefix`, `key_bits_below` | key family (`RSA`) and a size threshold; RSA below 3072 bits is `key_algo_prefix=RSA&key_bits_below=3072`; `key_bits_below` from 0 to 1000000 |
| `sig_hash` (repeatable) | signature hash |
| `server=true`, `lifetime_over_days=N` | server certificate (type or `web_server` template), lifetime of more than N days, N from 0 to 100000 |
| `no_key=true`, `incomplete_chain=true` | no stored private key; issuing CA unknown to this instance |
| `chain_revoked=true` | neither revoked nor expired, under a revoked CA held in UCM or a looping chain; see [Certificate under a revoked CA](#certificate-under-a-revoked-ca) |
| `renewal` (repeatable) | one of `manual_renewal_due`, `client_renewal_overdue`, `auto_renewal_blocked`, `auto_renewal_failed`, `renewal_declined`: the rows of that `queue` kind. `queue` returns `filter_hints` with this parameter for each |
| `expires_from`, `expires_to` | expiry from `expires_from` (included) to `expires_to` (excluded), each an ISO 8601 date (`2026-12-14`, midnight UTC) or date and time (an offset is converted to UTC) |
| `created_from`, `created_to` | creation (`created_at`) from `created_from` (included) to `created_to` (excluded), in the same forms; one day of the `issuance` flow is that day and the next. The flow also counts in-place renewals, which keep their creation date and are not in this list |
| `validation_type` (repeatable) | `dv`, `ov`, `iv` or `ev`: the CA/Browser Forum validation type of the certificate; `none`: no type. Any other value answers 400. Each item of the list carries its `validation_type` (null without one), stored when the certificate is written |

### Get Stats Overview
```http
GET /api/v2/stats/overview
```

**Response:**
```json
{
  "data": {
    "total_cas": 3,
    "total_certs": 150,
    "acme_accounts": 2,
    "active_users": 5
  }
}
```

`total_cas` and `total_certs` count what the caller reads; `acme_accounts` is 0 without `read:acme` and `active_users` (active accounts) 0 without `read:users`.

---

## Audit Logs

### List Audit Logs
```http
GET /api/v2/audit/logs
GET /api/v2/audit/logs?page=1&per_page=50
GET /api/v2/audit/logs?username=admin&action=login_success
GET /api/v2/audit/logs?success=false&date_from=2026-01-01
GET /api/v2/audit/logs?resource_type=certificate&resource_id=42&date_from=2026-03-01T09:15:00.123456Z
```

**Query Parameters:**
| Parameter | Type | Description |
|-----------|------|-------------|
| `page` | integer | Page number |
| `per_page` | integer | Items per page (max: 100) |
| `username` | string | Filter by username |
| `action` | string | Filter by action type |
| `resource_type` | string | Filter by resource type (`certificate`, `ca`, `user`...); repeatable |
| `resource_id` | string | Entries of one resource: exact match on its id, with `resource_type` to name its kind (a bulk entry listing several ids is not matched) |
| `include_foreign` | boolean | With `resource_id`: also the entries a restore marked `foreign_resource` (their id names another object here, or none), left out by default |
| `success` | boolean | Filter by success/failure |
| `date_from` | string | Start date (ISO format) |
| `date_to` | string | End date (ISO format) |
| `search` | string | Search in details |
| `sort_by` | string | `timestamp`, the only key (the filters do the rest) |
| `sort_order` | string | `desc` (default) or `asc`; see [Sorting](#sorting) |

**Response:**
```json
{
  "data": [
    {
      "id": 1,
      "timestamp": "2026-01-28T18:00:00",
      "username": "admin",
      "action": "login_success",
      "resource_type": "user",
      "resource_id": "1",
      "details": "Password login successful",
      "ip_address": "192.168.1.100",
      "user_agent": "Mozilla/5.0...",
      "success": true,
      "foreign_resource": false
    }
  ],
  "meta": { "page": 1, "per_page": 50, "total": 100 }
}
```

`foreign_resource` is true on an entry a restore marked: its `resource_id` is an id of another installation (or of an object restored under a new id), and it does not name its subject by that subject's id here (the id names another object, or none). It is outside the entry's seal.

### Get Audit Log by ID
```http
GET /api/v2/audit/logs/{log_id}
```

### Get Audit Statistics
```http
GET /api/v2/audit/stats?days=30
```

**Response:**
```json
{
  "data": {
    "total_logs": 1250,
    "success_count": 1200,
    "failure_count": 50,
    "success_rate": 96.0,
    "top_actions": [
      { "action": "login_success", "count": 500 },
      { "action": "certificate_issued", "count": 200 }
    ],
    "top_users": [
      { "username": "admin", "count": 800 }
    ],
    "recent_failures": [...]
  }
}
```

### Get Available Actions
```http
GET /api/v2/audit/actions
```

### Export Audit Logs
```http
GET /api/v2/audit/export?format=json&limit=10000
GET /api/v2/audit/export?format=csv&date_from=2026-01-01
```

The export takes the filters of the list (`username`, `action` and `resource_type`, repeatable, `resource_id`, `include_foreign`, `category`, `success`, `search`, `date_from`, `date_to`) and holds only the rows they select. The CSV columns are `id`, `timestamp`, `username`, `action`, `resource_type`, `resource_id`, `details`, `ip_address`, `success` and, last, `foreign_resource`. A CSV text cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return is written with a leading `'`, so a spreadsheet does not run it as a formula.

### Cleanup Old Logs
```http
POST /api/v2/audit/cleanup
Content-Type: application/json

{
  "retention_days": 90
}
```

Permission `delete:audit`. `retention_days` is the number of days kept: a value under 30 is raised to 30, one above 3650 is refused with `400`.

### Verify Audit Log Integrity
```http
GET /api/v2/audit/verify
GET /api/v2/audit/verify?start_id=1&end_id=1000
POST /api/v2/audit/verify          {"start_id": 1, "end_id": 1000}
```

Permission `read:audit`. The verification runs as a [background job](#background-jobs) of
kind `audit_verify`. `GET` joins the verification already running over the same range, or
starts one; `POST` starts one and answers `409` while another runs (as does `GET` for another
range). A verification finished within 25 seconds answers `200` with the body below, as before;
a longer one answers `202 Accepted` with a `Location` to follow, its result then in the job's
`result.data`.

**Response:**
```json
{
  "data": {
    "status": "intact",
    "valid": true,
    "first_error_id": null,
    "first_error_code": null,
    "checked": 1000,
    "attested": 998,
    "unsealed": [12, 13],
    "error_count": 0,
    "errors": [],
    "protection": {
      "key_available": true,
      "protected": 600,
      "protected_from_id": 401,
      "not_attested": 400,
      "retired_key": 390,
      "key_rotation_id": 405,
      "rotation_attested": true
    }
  }
}
```

`status` is one of:

- `intact`: every entry from `protected_from_id` on is sealed by the master key, or bound by
  the first entry it sealed. `key_rotation_id` names the first entry under the current key
  when the key was changed; the `not_attested` entries before `protected_from_id` (sealed
  under a previous key, or never sealed) can no longer be attested.
- `broken`: `first_error_id` names the first entry that fails, `first_error_code` says how:
  `tampered`, `link` (does not follow the entry before it), `not_sealed_by_key` (written
  without the key after it took over), `unattested_key` (claims a key no rotation of the
  current one recorded), `truncated` (entries removed from the start outside a purge),
  `before_start` (an entry added before where the log started), `marked_here` (an entry sealed
  under this server's key that is marked `foreign_resource`, unless an `audit_marks_attested`
  entry a restore sealed under that key lists it) or `unknown_version`. `errors` lists up to 1000 of the `error_count` violations.
- `unprotected`: no master key, or no entry sealed under it yet (entries are sealed with
  SHA-256 then, which anyone able to write the database can recompute), or entries under
  another key that this server has no record of rotating from (`rotation_attested: false`,
  for instance after a restore on another host).

`unsealed` lists entries written with no seal at all by older versions. The checks of where
the log starts apply only without `start_id` and `end_id`.

---

## Settings

### General Settings
```http
# Get settings
GET /api/v2/settings/general

# Update settings
PATCH /api/v2/settings/general
Content-Type: application/json

{
  "system_name": "pki-01",
  "timezone": "UTC",
  "date_format": "iso"
}
```

Some keys need `admin:settings`: `enforce_2fa`, `session_timeout`, `session_max_lifetime`, `max_login_attempts`, `lockout_duration`, `metrics_token`, `key_recovery_dual_control`, `key_recovery_approval_hours`, the password policy (`min_password_length`, `max_password_length`, `password_require_uppercase`, `password_require_lowercase`, `password_require_numbers`, `password_require_special`), `hsts_enabled`, `hsts_include_subdomains`, `hsts_max_age`, the public addresses (`base_url`, `protocol_base_url`, `acme_public_vhost`, `acme_public_port`, `acme_public_tls_cert_id`), the whole backup schedule (`auto_backup_enabled`, `backup_frequency`, `backup_retention_days`, `backup_max_total_mb`, `backup_password`, `backup_kdf`, `clear_backup_password`), OCSP responder renewal (`ocsp_responder_auto_renew`, `ocsp_responder_renew_days`), the CRL housekeeping (`crl_auto_delete_expired_revoked`, `crl_auto_purge_stale_serials`), `audit_retention_days`, `admin_allowed_networks` and `compliance_profile_default`. Without it they are dropped, and the response lists them in `data.ignored_keys` (empty when nothing was dropped); a body made only of such keys is refused with 403. `base_url` changes only in a signed-in session: an API key that sends a value other than the stored one gets 403 naming it, whatever its scopes.

Scheduled backups never run without a backup password: turning `auto_backup_enabled` on with no password stored or sent in the same body answers `400` with `details.reason` `backup_password_required` (`details.field` `backup_password`), and `clear_backup_password` while the schedule stays on answers `400` with `details.reason` `backup_schedule_active`; send `auto_backup_enabled: false` with it. A schedule already stored on without a password does not block a save that leaves both unchanged.

The numbers of the general settings and their bounds; anything else answers `400`:

| Key | Accepted | Default |
|---|---|---|
| `session_timeout` | 300 to 86400 seconds | 28800 |
| `session_max_lifetime` | 3600 to 2592000 seconds | 86400 |
| `max_login_attempts` | 3 to 20 | 5 |
| `lockout_duration` | 60 to 3600 seconds | 900 |
| `min_password_length` | 6 to 32 | 8 |
| `max_password_length` | 32 to 1024 | 128 |
| `hsts_max_age` | 0 to 2147483647 seconds | 31536000 |
| `key_recovery_approval_hours` | 1 to 720 | 168 |
| `ocsp_response_validity_hours` | 1 to 168 | 24 |
| `ocsp_responder_renew_days` | 1 to 365 | 30 |
| `backup_retention_days` | 1 to 3650 | 30 |
| `backup_max_total_mb` | 0 to 1048576 (0: no ceiling) | 0 |
| `audit_retention_days` | 7 to 1825, or 0 (kept for ever) | 0 |
| `http_protocol_port` | 1024 to 65535, or 0 (off) | 8080 |

A stored value that is not one of them (written by an older version or straight into the database) never closes UCM: text, a negative number or a 0 with no meaning reads as the default, a number outside the bounds as the nearest bound (as the default for a port, `audit_retention_days` and `key_recovery_approval_hours`), and the system log names the setting once. The screen and `GET` show the value in force, with one exception: a `backup_retention_days` of 0 or below shows the default but removes no archive until it is saved again.

`timezone` is an IANA name (`Europe/Paris`, `UTC`).

### Instance Theme
```http
# Public, no session: the sign-in page reads it
GET /api/v2/instance-theme

# Set it (write:settings), audited as instance_theme_update
PATCH /api/v2/settings/general
Content-Type: application/json

{ "instance_theme_family": "sunset", "instance_theme_mode": "dark" }
```

The theme of every account that has not chosen its own family or mode, and of the sign-in page. `GET /api/v2/instance-theme` answers `{"theme_family": ..., "theme_mode": ...}` and nothing else; unset, it is `atelier` and `system`. `instance_theme_family` is one of `atelier`, `aurore`, `sunset`, `metal`, `verre`, `encre`, `phosphore`, `instance_theme_mode` one of `system`, `dark`, `light`; any other value is refused with `400` and nothing is saved. `GET /api/v2/settings/general` returns both. An account's own `theme_family` and `theme_mode` (Preferences) win over it, each on its own; an account without them follows it from each sign-in on the sign-in page (password, security key, certificate or SSO), whatever the browser kept from an earlier session. A session restored by a reload or another tab, or opened by an automatic certificate sign-in, keeps the choice stored in that browser until the next sign-in on the sign-in page. After a sign-out, the sign-in page shows it.

### Email Settings
```http
# Get settings
GET /api/v2/settings/email

# Update settings
PATCH /api/v2/settings/email
Content-Type: application/json

{
  "enabled": true,
  "smtp_host": "smtp.example.com",
  "smtp_port": 587,
  "smtp_username": "alerts@example.com",
  "smtp_password": "password",
  "smtp_security": "starttls",
  "from_email": "alerts@example.com"
}

# Test email
POST /api/v2/settings/email/test
Content-Type: application/json

{
  "email": "test@example.com"
}
```

`smtp_security` is `none`, `starttls` or `ssl` (implicit TLS, usually port 465). With `starttls` and `ssl` the relay's certificate must chain to the system trust store and name `smtp_host`; there is no setting to skip the check. The older booleans `smtp_tls` and `smtp_ssl` are still accepted and are ignored when `smtp_security` is present. `smtp_auth_method` is `none`, `password` or `oauth2`, and `smtp_content_type` `html`, `text` or `both`; another value answers `400`.

`smtp_port` is a whole number from 1 to 65535, as a number or as text; anything else answers `400`. `null`, which `GET` gives when none is stored, means no port: no mail is sent until one is saved, and saving one, `587` included, is a change of target.

The test email follows the [connection test](#connection-tests) contract (`details.reason` `not_configured` without an enabled SMTP server; it answered `500` before).

`PATCH` needs `write:settings`. The SMTP target (`smtp_host`, `smtp_port`, `smtp_security` or the older booleans, `smtp_auth` and `smtp_auth_method`, `from_email`, `smtp_username` when authentication is on and, under OAuth2, `smtp_oauth_provider`, `smtp_oauth_tenant_id`, `smtp_oauth_client_id`, `smtp_oauth_authorize_url`, `smtp_oauth_token_url` and `smtp_oauth_redirect_uri`) changes only in a signed-in session holding `admin:settings`: without it, or from an API key whatever its scopes, a request that would change one of them is refused with 403 naming them, and nothing is saved. Sending them with their stored values is accepted, and so is a new password or client secret for the same account.

### Webhooks
See [Webhooks](#webhooks): `/api/v2/settings/webhooks` does not exist.

### Backup Settings
```http
# Get backup configuration
GET /api/v2/settings/backup

# Get backup schedule
# last_run: the latest reservation; last_outcome / last_outcome_at: the latest run that reported
# in_progress: true while a run reserved last_run and has not written its archive (two-hour lease);
#   last_run is then that run's, the outcome still the previous run's
# max_total_mb: the ceiling; stored_bytes / stored_count: what the archives retention counts take now
#   (every archive of the database in HA, the ucm_backup_*.ucmbkp files of the disk otherwise);
#   over_ceiling: true when they are above it; uncounted_count: other archive files of the directory
#   (0 in HA), neither counted nor removed by retention
# Retention (daily, or POST /api/v2/system/backups/run-retention, which returns "warning" while the
#   archives are still above the ceiling) removes the oldest archives over the ceiling and audits each
#   one (backup_delete). It never removes, on disk, the newest archive that matches its validation
#   record, up to 2 archives with no validation record and the backup_min_keep newest archives not
#   found altered; in HA, the backup_min_keep newest archives
GET /api/v2/settings/backup/schedule

# Update backup schedule
PATCH /api/v2/settings/backup/schedule
Content-Type: application/json

{
  "enabled": true,
  "frequency": "daily",              # no time of day: runs follow the frequency from the last run
  "retention_days": 30,
  "max_total_mb": 0,              # size ceiling of all archives in MiB, 0 = none (400 when negative, above 1048576 or not a whole number)
  "kdf": "pbkdf2"                 # auto (default), pbkdf2 or argon2id; argon2id refused in FIPS mode
}
# enabled: true over a schedule that was off, with no backup password stored (this route takes none):
#   400, details.reason backup_password_required; set the password through PATCH /api/v2/settings/general

# Create backup ("kdf": "pbkdf2" writes an archive a FIPS-mode instance can restore)
# Removes nothing for the ceiling: "warning" is set when the archives are then above it, null otherwise
# A background job (see Background Jobs): 200 as before within 25 s, else 202. Without "password"
# one is generated and given in this answer only ("password", "password_generated"), 200 or 202:
# the job never holds it in clear and its result does not carry it
POST /api/v2/settings/backup/create
{
  "password": "...",
  "kdf": "pbkdf2"
}

# List backups (in HA, each item carries "node" and "sha256")
GET /api/v2/settings/backup/history

# Download backup (Range, ETag and Repr-Digest as for /api/v2/system/backup/{filename}/download)
GET /api/v2/settings/backup/{filename}/download

# Restore backup (in HA, as POST /api/v2/system/backup/restore: see Backup Operations)
# A background job, like the system route: 200 as before within 25 s, else 202 (see Background Jobs)
POST /api/v2/settings/backup/restore
Content-Type: multipart/form-data

# Delete backup
DELETE /api/v2/settings/backup/{filename}
```

### Certificate Transparency
```http
GET /api/v2/settings/ct
PATCH /api/v2/settings/ct
Content-Type: application/json

{ "enabled": true, "log_urls": ["https://ct.example.com/log"], "auto_submit": false, "embed_sct": false, "required": false }
```
`GET` needs `read:settings`, `PATCH` needs `admin:settings`; all fields are optional. `log_urls` is a list of http or https URLs that must resolve and not to loopback or a cloud metadata address, or `null` for the built-in list (`400` otherwise). The `GET` response has the same five fields. Submission of a single certificate is `POST /api/v2/certificates/{cert_id}/submit-ct`.

### Auto-Renewal
```http
GET /api/v2/settings/auto-renewal
PATCH /api/v2/settings/auto-renewal
POST /api/v2/settings/auto-renewal/run
```
`GET` (`read:settings`) and `PATCH` (`write:settings`) use `enabled`, `days_before_expiry` (1 to 365), `renewal_sources` (a list among `manual`, `scep`, `acme`, `est`, `webui`, `api` and `approval`, `400` for any other; default `manual`, `scep`, `acme`, `est`), `notify_on_renewal`, `notify_on_failure` (both default true), `notify_emails` (a list of valid addresses; when empty, failures go to the recipients of the expiry alerts), and `old_certificate` with `old_certificate_days`, what becomes of the certificate a renewal replaces (see [Renew Certificate](#renew-certificate); default `after_deployment`, 7 days): the choice of every automatic renewal, and the default of the others; `400` for a wrongly typed value. `run` (`admin:settings`) triggers a renewal pass now and returns its counts `renewed`, `failed` and `skipped`, and in `waiting` the certificates left for later by reason (`not_yet_due`, `no_private_key`, `source_excluded`, `too_short`). The pass runs every 12 hours and renews a certificate in the last third of its lifetime, so it renews only certificates of 36 hours or more (`min_lifetime_seconds` in `GET`, 129600); a shorter one renews through its protocol (ACME, EST, SCEP, Windows) and is counted as `too_short`.

### Notifications
```http
GET /api/v2/settings/notifications
PATCH /api/v2/settings/notifications
GET /api/v2/settings/notifications/logs?type=cert_expiring&page=1&per_page=50
```
All need `read:settings` (`write:settings` for `PATCH`). `GET` returns `configs`, each with `id`, `notification_type`, `enabled`, `recipients`, `threshold_days`, `alert_days` (`cert_expiring` and `ca_expiring` only), `cooldown_hours` and `description`. `PATCH` identifies a config by `id` (`404` when unknown) or by `notification_type` (created when it does not exist; `400` when neither is sent, or for a type UCM never sends) and changes `enabled`, `recipients`, `threshold_days` (an integer) and `cooldown_hours` (an integer from 0 to 8760). On `cert_expiring` it keeps the rule of `PUT /api/v2/system/alerts/expiry`: a change of `enabled` or of the addresses that leaves the alerts on without a recipient answers `400`, `details.reason` `recipients_required`. `ca_expiring`, `deploy_failed`, `acme_renewal_failed` (the first refusal of a certificate request by a public CA, or five failed renewals of an order) and `auto_renewal` (failures, when the auto-renewal settings name no address) have no config at first: they write to the recipients of the expiry alerts while these are on. A config with `enabled` false switches the type off; its `recipients` replace those of the expiry alerts. `logs` returns `logs` (`notification_type`, `recipient`, `subject`, `sent_at`, `status`, `error_message`, `retry_count`) and `pagination`.

### Email Templates and SMTP OAuth
```http
GET /api/v2/settings/email/template
PATCH /api/v2/settings/email/template
POST /api/v2/settings/email/template/preview
POST /api/v2/settings/email/template/reset
GET /api/v2/settings/email/oauth/providers
POST /api/v2/settings/email/oauth/authorize-url
GET /api/v2/settings/email/oauth/callback
POST /api/v2/settings/email/oauth/revoke
```
- `template` reads and `preview` need `read:settings`; `PATCH` and `reset` need `admin:settings` in a signed-in session, as the SMTP target, since the template wraps every password-reset link (an API key gets 403). `GET` returns the HTML `template` and `text_template` in force (the defaults when none is customized), `is_custom`, `is_text_custom` and the two defaults. `PATCH` takes `template` and/or `text_template` (`400` for an empty body). `preview` renders `template` of `type` `html` (default) or `text` with sample data and returns it under `html` or `text`. `reset` restores both defaults.
- `oauth/providers` (`read:settings`) returns the provider presets (`smtp_host`, `smtp_port`, TLS flags, `needs_tenant`, `default_tenant`).
- `oauth/authorize-url` (`admin:settings` in a signed-in session, as the consent picks the mailbox that sends; an API key gets 403) builds the consent URL from the saved SMTP settings (`404` when none are saved) and returns `authorize_url` and `redirect_uri`; optional `redirect_uri` in the body. The state is kept in the caller's session.
- `oauth/callback` (`admin:settings`, signed-in session) is the redirect target: it exchanges `code` for tokens, stores the refresh token and answers an HTML page saying whether authorization succeeded (state mismatch, missing parameters and provider errors are reported there).
- `oauth/revoke` (`write:settings`) drops the stored refresh and access tokens (`404` when no SMTP settings exist).

### Public Endpoints
```http
GET /api/v2/settings/public-endpoints
PATCH /api/v2/settings/public-endpoints
POST /api/v2/settings/public-endpoints/preflight
```
`GET` (`read:settings`) returns the effective public URLs, CORS origins and host-role status. `cors_origins` lists the origins the API's CORS answers, read from the settings at each request: `localhost`, the admin base URL as written and with the port UCM serves, and `CORS_EXTRA_ORIGINS` except an IPv6 origin, each with its scheme and host in lower case and without a default port (`https://ucm.example.com:443` is listed as `https://ucm.example.com`). The Socket.IO channel accepts these, the host's own names and an IPv6 origin of `CORS_EXTRA_ORIGINS`. `PATCH` (`write:settings`) updates the admin, protocol and ACME public endpoint settings with the same body and validation as `PATCH /api/v2/settings/general`. `preflight` (`write:settings`) runs DNS and TLS diagnostics for the configured admin and ACME hosts.

### Settings Audit Logs
```http
GET /api/v2/settings/audit-logs?user_id=1&action=login&start_date=2026-01-01&end_date=2026-02-01&page=1&per_page=50
```
Permission `admin:system`. Audit entries, newest first, with `meta` (`total`, `page`, `per_page`). `start_date` and `end_date` are ISO 8601 and ignored when unparsable. The fuller audit routes are under [Audit Logs](#audit-logs).

---

## System

### Instance State

What a console that watches several instances reads of this one (see
[Managing several instances](MANAGING_INSTANCES.md)). It needs `read:instance`, a
scope only an administrator holds and that a key can be limited to; nothing narrower reads it. The answer
carries no secret: the database is named by its engine, never by its URL, and `Cache-Control:
no-store` is set. No request leaves the instance to answer it.

The answers a console relies on are kept in `contracts/api/` (`system_instance`, `system_instance_ha`,
`system_instance_ha_maintenance`, `system_instance_database_down`, `auth_verify_api_key`, `account_apikey`), and a test
fails when a field is removed, renamed or retyped.

```http
GET /api/v2/system/instance
```

```json
{
  "data": {
    "schema_version": 1,
    "instance_id": "5f0c2b9e8d7a4c1e9b3a6d2f1e0c9b8a",
    "generated_at": "2026-11-26T10:00:00Z",
    "version": "3.1",
    "update_channel": "stable",
    "install": {"family": "deb"},
    "mode": {"ha": true, "node_id": "ucm-a", "nodes": [
      {"node_id": "ucm-a", "leader": true, "stopped": false, "stale": false, "version": "3.1",
       "heartbeat_at": "2026-11-26T09:59:42Z", "package_family": "deb"}]},
    "database": {"engine": "postgresql", "server_version": "16.4"},
    "health": {"status": "ok", "checks": {"database": {"status": "ok"},
               "filesystem": {"status": "ok"}, "cluster": {"status": "ok"}}, "maintenance": null},
    "cas": {"total": 4, "active": 3, "expired": 1, "expiring_90_days": 0, "expiring_365_days": 1,
            "next_expiry": "2027-03-01T00:00:00Z"},
    "update": {"available": true, "latest_version": "3.2", "checked_at": "2026-11-26T03:00:12Z"},
    "backup": {"scheduled": true, "last_archive_at": "2026-11-26T02:00:05Z",
               "last_outcome": "ok", "last_outcome_at": "2026-11-26T02:00:07Z"},
    "fips": {"requested": false, "active": false}
  }
}
```

- `schema_version`: `1`. A later release only adds fields to it; removing a field or changing
  what one means takes `2`.
- `instance_id`: 32 hexadecimal characters, created once and kept in the database: the same
  after a restart, a change of address or a restore, and the same on every node of an HA
  cluster. A restore keeps the id of the database it restores into; a restore on another
  machine therefore keeps that machine's id. A copy of the database itself (file copy,
  `pg_dump`) carries the id with it.
- `install.family`: `deb`, `rpm-elN`, `rpm-fedora`, `container` or `unknown`.
- `mode`: `node_id` and `nodes` are `null` on a single node; in HA, `nodes` lists every node
  registered and not gone, `null` when the registry cannot be read.
- `health.status`: `ok`, `degraded` (a check of `/health/ready` failed), `maintenance` (an HA
  cluster maintenance). In safe mode the route answers `503` like the rest of the API, and
  `/health/ready` says why. When the database check of
  `/health/ready` fails or times out, what the database holds is `null` (`instance_id`,
  `update_channel`, `cas`, `update`, `backup`, and `mode.nodes` in HA) instead of an error.
- `cas`: active means holding its certificate, not revoked, not expired; `expiring_90_days` and
  `expiring_365_days` count active CAs, `next_expiry` is the nearest end of an active CA.
- `update`: the verdict of the last scheduled update check, all `null` before the first one;
  `latest_version` is set only when `available` is `true`. A version found on the `rc` channel
  and newer than the running one gives `available: null` once the channel is back to
  `stable`, until a check finds an update on that channel.
- `backup`: whether the scheduled backup is on, when the newest archive was written (`null`
  without one) and the outcome of the last scheduled run (`ok`, `failed`, `skipped`, `null`
  before the first).

### Background Jobs

Long operations (the manual backup, a restore, the audit chain verification, the reverse DNS of a
discovery scan) run outside the web worker, in the scheduler process. The route that starts one waits at most 25 seconds:

- finished by then, it answers exactly what it answered before jobs existed (code, `message`,
  `data`);
- otherwise `202 Accepted`, a `Location: /api/v2/system/jobs/<id>` header and
  `{"data": {"job": {...}}}`.

`Prefer: respond-async` (RFC 7240) answers `202` at once, with
`Preference-Applied: respond-async`; `Prefer: wait=N` shortens the wait to `N` seconds (never
beyond 25). A second start while the job's slot is taken answers `409` with
`details.job` naming the active job (`id`, `kind`, `state`, `created_at`, `requested_by`).
One job is active per slot on the whole installation, HA cluster included. During an HA
cluster maintenance no job starts: `GET` and `POST` of a starting route both answer `503`
with `Retry-After: 30`, code `maintenance` and the message `A cluster maintenance is in
progress, no background job starts until it ends`, and no job is created. A `GET` that would
join a job already running answers `503` too: follow that job at `GET /api/v2/system/jobs/<id>`.

```http
GET  /api/v2/system/jobs                  # ?kind=backup|restore|audit_verify|discovery_dns&state=active|final&limit=20 (max 100)
GET  /api/v2/system/jobs/<id>
POST /api/v2/system/jobs/<id>/cancel
```

Each job is read with its own permission (`admin:system` or `write:backups` for `backup`,
`admin:system` for `restore` and `discovery_dns`, `read:audit` for `audit_verify`) and cancelled with the type's main one only (`admin:system` for
`backup`: `write:backups` answers `403`); the list shows only the kinds the caller may read, and
the id of another kind answers `404`.

```json
{
  "data": {
    "id": "0b6f5c1e-...", "kind": "audit_verify", "state": "running", "reason": null,
    "phase": "verifying", "progress": {"done": 400000, "total": 1000000},
    "cancel_requested": false, "requested_by": {"id": 1, "username": "admin"},
    "created_at": "2026-11-16T10:00:00Z", "started_at": "2026-11-16T10:00:01Z",
    "finished_at": null,
    "result": null
  }
}
```

- `state`: `pending`, `running`, then one of `succeeded`, `failed`, `cancelled`.
- `reason` once final: `done`; `refused` (the operation answered a `4xx`, kept in `result`);
  `error` (the operation answered a `5xx`, kept in `result`, or its run failed, `result` then
  `null`); `cancelled`; `executor_lost` (the process running it stopped: run it again) or
  `not_taken` (no process took it within 5 minutes). A lost job is never started again on its own.
- A `restore` job that committed but could not finish (sessions not revoked, or a later step
  failed) ends `succeeded`, reason `done`, with `result.code` 500: the backup is restored, and `result.message`
  asks to restart the application before using it.
- `result` once final, for `done`, `refused` and an `error` the operation answered:
  `{"code", "message", "data"}`, the answer the starting route would have given, plus
  `problem_type` when that answer was a typed problem (RFC 9457 `type`, such as a refusal in FIPS
  mode); `null` otherwise.
- Cancel: a pending job ends at once (`200`, `Job cancelled`); a running one stops at its next
  page (`200`, `Cancellation requested`); an ended one answers `409`. A backup stops between two
  sections of the export, or within a second inside one: no archive is kept. During a cluster
  maintenance, or a restore on a single node, the cancel route answers the maintenance's `503`
  for every job but the restore holding it.

A job of an audited operation (the backup) writes one audit line when it ends. If that write
fails twice, the job still ends, without the line, and the service log records it at level
`ERROR` (`Background job <id> concluded without its audit line: ...`, with the line's action,
resource, success and phrase).

A finished job is kept 30 days, and the latest of each kind always.

A `restore` job (`admin:system`) holds every slot: nothing else runs beside it. Its `phase` is
`checking`, `reading`, `applying` and `committing`, then, once the restore has committed,
`committed`, `sessions_revoked`, `session_files_removed`, `caches_purged` and
`crls_regenerated` as each step after the commit is done; `progress` is empty while the archive
is read, then counts the steps passed and the rows written (`total`: the ten steps plus the rows
the archive carries) and reaches its total at the commit. While the restore's SQLite transaction
holds the database, `phase` and `progress` come from the restore's local state; from `committed`
on, and on PostgreSQL, from the job's row. It can be cancelled until its commit:
nothing is restored, and a cancellation is read inside the loops over the rows too. From
`committed` on, the cancel route answers `409` `The restore has committed: it can no longer be
cancelled`. A restore that commits revokes every session, the caller's included: following the
job then answers `401`; sign in again and read the job, whose `result` is the restore's answer.
A restore whose process stopped before its commit fails (`executor_lost`, `The restore stopped
before it committed: nothing was restored`); one that stopped after it is finished by the next
start of the scheduler process, each step done once. A restore refused by the HA maintenance
keeps its members in `result.problem` (`code`, and `nodes` for `maintenance_not_acknowledged`),
and the route answers them as before. Every audit line of a restore job names its archive, a
cancelled, lost or never started one included.

### Database Operations
```http
GET /api/v2/system/database/stats
```
Permission `read:settings`. Returns `size_mb`, `counts` (`cas`, `certificates`, `crls`, `ocsp_responses`), `last_vacuum` and `last_check` (a timestamp or `"Never"`).

```http
GET /api/v2/system/database/export
```
Permission `admin:system`. Downloads a SQL dump (`application/sql`). Only a SQLite database can be dumped; on PostgreSQL the call fails. The private keys that never leave UCM (a SCEP RA's, a [code signing profile](#code-signing)'s) are left out, and the first line says how many.

```http
POST /api/v2/system/database/optimize
```
Permission `admin:system`. Runs VACUUM and ANALYZE (SQLite and PostgreSQL). On SQLite, ANALYZE reads about 1,000 rows of each index (`PRAGMA analysis_limit`).

```http
POST /api/v2/system/database/integrity-check
```
Permission `admin:system`. Returns `passed`, `errors` and a message. On PostgreSQL the check verifies connectivity and counts the schema's tables.

```http
POST /api/v2/system/database/reset
```
Permission `admin:system`. Dangerous: drops and recreates every table, then seeds the configured administrator as at first start. No request body is read. `409` when the initial administrator password cannot be settled (nothing is dropped); `500` when the reset happened but the administrator could not be created.

### Database Backend
Moving UCM between SQLite and PostgreSQL. `test`, `switch` and `migrate` need a signed-in session: an API key gets `403` (`This operation requires an interactive session`), whatever its scopes. `switch` and `migrate` answer `409` in HA mode (`ha_mode`), `409` while a migration holds the lock or a switch awaits its restart, and `500` with a generic message on an unexpected failure. Connection URLs in responses and audit entries are redacted.

```http
GET /api/v2/database/status
```
Permission `read:settings`. The current backend: type, version, size, table count and health.

```http
POST /api/v2/database/test
Content-Type: application/json

{ "database_url": "postgresql://..." }
```
Permission `admin:settings`, signed-in session. Opens a test connection; returns `{success, message}` when it opens, else a failed [connection test](#connection-tests) (`400`). A missing `database_url` is a plain `400`.

```http
POST /api/v2/database/switch
Content-Type: application/json

{ "database_url": "postgresql://...", "password": "..." }
```
Permission `admin:settings`, signed-in session. `password` is the caller's (`code`, the authenticator code, for an account without a local password), checked after the container and pending-switch refusals: without it or when wrong, `403` with `details.reauth` (`password`, `code`, or `none` for an account that has neither and cannot switch). Switches the backend without copying data: the auth, RBAC, SSO and MFA tables are bootstrapped to the empty target so administrators are not locked out, the configuration is persisted and the service restarts. An empty or null `database_url` reverts to the default SQLite file. `400` in a container (set `DATABASE_URL` on it instead) or when the target is unreachable; `503` on a transient bootstrap failure (retrying resumes). Returns `persisted`, `bootstrap`, `validation`, `restart_initiated`, `restart_message`.

```http
POST /api/v2/database/migrate
Content-Type: application/json

{ "database_url": "postgresql://...", "password": "..." }
```
Permission `admin:settings`, signed-in session, and the caller's `password` (or `code`) as for `switch`, checked after `database_url` (`400` when missing). Copies all data from the current backend to the target and verifies it. On a native install the configuration is then persisted and the service restarts; in a container only the data moves (`docker: true`, `next_step` tells what to set). Returns `migrated`, `stats`, `proof`, `restart_initiated`. A refusal before anything was written to the target is `409`; a failure once the copy was under way is `500`.

### HTTPS Certificate
`cert-info` returns `bound_certificate.needs_attention` (`reason`, `successor_id`, `successor_refid`, `successor_descr`,
`successor_has_key`, `successor_archived`) when a renewal left the HTTPS binding on the previous certificate, else `null`; applying a
certificate or unbinding clears it, and importing the renewed certificate's key moves the binding to it.
Its `fingerprint` is the whole SHA-256 of the certificate, in colon-separated uppercase hex (`-` when no certificate could be read).
`served` compares it with the certificate the TLS listener presents, read on the server as the listener loaded its files:
`fingerprint` (same notation) and `matches`, `false` for a certificate written but not served yet, `null` (with a `null`
fingerprint) when the process answering serves no TLS listener.
`regenerate` and `apply` answer `listener_reload`: `reloading` (outside HA, in a container as under systemd, the gunicorn
master was sent SIGHUP: it re-reads its configuration and replaces its workers, which load the new files, without the
service stopping), `restarting` (DEB/RPM without a gunicorn master to signal: the service restarts), `rolling` (HA: a
rolling restart) or `failed`, with `error`, a message saying the listener was not reloaded and an error in the service log.
```http
# Get current certificate info
GET /api/v2/system/https/cert-info

# Regenerate self-signed certificate
POST /api/v2/system/https/regenerate
Content-Type: application/json

{
  "common_name": "ucm.example.com",
  "validity_days": 365
}

# Whether a managed certificate covers the names this interface is reached by (admin:system, read only)
GET /api/v2/system/https/name-check?cert_id=42

# Apply a managed certificate (with its private key) to HTTPS
POST /api/v2/system/https/apply
Content-Type: application/json

{
  "cert_id": 42
}
```

`name-check` answers `names` (the `dNSName` and `iPAddress` entries of the certificate's subject alternative name; the CN is never read), `references` (each `host`, its `source`: `request` for the host of the request, `base_url`, or `fqdn` for `UCM_FQDN` and `FQDN`, each unless it is `localhost`, `ucm.local` or `ucm.example.com`, and `covered`), `covered` (every reference covered), `hsts` (an HSTS header is sent) and `skipped`. Matching follows RFC 9525: no case, no final dot, internationalized names in A-labels, a wildcard only as the whole left-most label for exactly one label, and an address only against an equal `iPAddress` entry. Behind a trusted proxy (`UCM_BEHIND_PROXY` or `UCM_TRUSTED_PROXY_HOPS`) the browser sees the proxy's certificate: `skipped` is `behind_proxy`, `references` is empty and `covered` is `null`. `chain_gap` says what the chain served with the certificate would lack, `null` when complete (see Export Certificate). `400` without `cert_id` or for a certificate not issued, `404` for an unknown one. `apply` never refuses a certificate for its names: its answer carries the same object as `name_check`, and the audit entry lists the hosts not covered. Nor does it refuse one whose chain is incomplete: its answer carries `chain_gap`, and the audit entry names the missing CA. The chain goes on with the CAs and the trust store certificates UCM knows, up to the root, and stops below the first CA the TLS listener refuses to load (a key or a signature too weak for its security level): `chain_left_out` lists the subjects not served, empty otherwise. A certificate or key the listener itself refuses answers `400`, and the pair in use is not replaced; at a renewal, that pair stays too, with a critical system alert.

### Backup Operations
```http
# List backups (page, per_page, search, sort)
# In HA, meta.storage is "database" and each item carries "node" and "sha256";
# on a single node meta.storage is "disk" and meta carries the disk figures
GET /api/v2/system/backup/list
GET /api/v2/system/backups

# Create backup (body: "password", optional "kdf": "pbkdf2" or "argon2id"; POST /api/v2/system/backup is the same route)
# admin:system or write:backups; every other route of this block takes admin:system
# Removes nothing for the ceiling: "warning" is set when the
# archives are then above it, null otherwise; the next retention applies it
# A background job of kind "backup" (see Background Jobs): within 25 s the answer of before
# (200, or 400, 409 and 500 with their messages), else 202 with the job, its "result.data" once
# succeeded; 409 naming the job while another backup is active; the password is stored only
# encrypted until the job is taken, then cleared
POST /api/v2/system/backup/create
POST /api/v2/system/backup

# Download backup (in HA from any node, with a Repr-Digest: sha-256=:...: header)
# Resumable: a Range of one byte range answers 206 with Content-Range, 416 past the end;
# ETag, If-None-Match (304) and If-Range apply. In HA the ETag is the archive's SHA-256
# and a Range of several ranges gets the whole archive (200).
GET /api/v2/system/backup/{filename}/download

# Restore backup (POST /api/v2/system/restore is the same route; multipart "file", "password", optional "mode")
POST /api/v2/system/backup/restore
POST /api/v2/system/restore
```

In HA mode a restore holds the cluster maintenance (see [HA](HA.md#restoring-a-backup)). It answers `409` with
code `maintenance_in_progress` while another maintenance holds, `maintenance_not_acknowledged` when a node with a
fresh heartbeat did not acknowledge it within 30 s (`nodes` maps each one to the processes missing, `web` or
`scheduler`), and `maintenance_lost` when the maintenance ended or was lifted before the commit; in each case
nothing is restored. Both restore routes answer `409` "The restore was refused: this server cannot write to
<directories>. Nothing has been changed." when the CA, certificate or key directory is not writable, and `409`
when the backup lock cannot be taken. A restore writes no file: `data.files` gives the files `generation` it
committed and the number of `removals` listed, and each node then reconciles its files (see the
[Administration Guide](ADMIN_GUIDE.md#files-after-a-restore)). A successful restore answers `restart_detail` "Rolling restart requested: the nodes
restart one at a time". Both restore routes also answer `data.todo`, a list of strings with one line per warning
(sections not restored, a CA whose CRL could not be signed, a secret to enter again); it is empty when there is
nothing to do. `data.todo_info` repeats the lines of `todo` that only tell what was done (a row restored under another
name, a dependent row removed) and ask nothing. The backup listing's `meta.restore_limits` gives `upload_bytes` (archives before v4) and
`archive_bytes` (v4, `0` for no ceiling), the sizes a restore accepts.

Both restore routes start a background job of kind `restore` (see Background Jobs). The route
keeps the uploaded archive in a file of its own, still encrypted, and answers what it answered
before when the restore ends within 25 seconds, failures included: a wrong password of a v4
archive is still refused at once, that of an older archive once the job has decrypted it, with
the same `400`. Past 25 seconds it answers `202`. While a restore runs, on a single node as in
HA, writes answer `503` with `Retry-After: 30`, code `maintenance` and the message `This UCM
instance is restoring a backup: writes are refused until the restore ends. Retry later.`
(single node); reads, OCSP, CRL, health and `GET /api/v2/system/jobs/<id>` are served. On a
single node with SQLite, while the restore's transaction holds the database (or its writes keep
it locked past a request's one-second wait), only the health probes, `GET /api/v2/system/jobs/<id>` and `POST /api/v2/system/jobs/<id>/cancel` of the restore
are answered, from its local state and for a session or API key checked during this restore
(same host; a session also sends its CSRF token; a start request still waiting when the restore
begins checks its caller again at that moment): a credential not checked since the restore began answers
`503`, a request with none `401`. A start request waits out the held database on the
restore's local state: a restore that ends within the wait answers its result, one still held when
the wait ends answers `202` with the job as its local state shows it. Every other request answers `503` with
`Retry-After: 30` and the message `This UCM instance is restoring a backup and its transaction
holds the database: only the health checks and the restore job are served until it ends. Retry
later.`; OCSP answers the `tryLater` status (RFC 6960 section 2.3). A request that meets a SQLite
lock outside a restore and would answer `500`, whether or not its route caught the error, answers
`503` with `Retry-After: 5` and the problem type `urn:ucm:problem:database-busy` instead; a route that answers another status for it keeps that status. Another
job, or a second restore, answers `409` naming the active job, and no archive file is kept.

```http
DELETE /api/v2/system/backup/{filename}
POST /api/v2/system/backups/bulk-delete
POST /api/v2/system/backups/run-retention
```
All need `admin:system`. The first deletes one archive (`400` for an invalid name, `404` when missing, `409` while a backup or restore holds the lock). The second takes `{"filenames": ["..."]}` (a non-empty list of at most 1000 names) and returns the counts `deleted`, `missing`, `invalid`, `failed`. The third applies the retention policy now and returns `removed` and `warning`.

### Cluster Maintenance (HA)
`admin:system`. A node in maintenance answers its writes with `503`, `Retry-After: 30` and code `maintenance`;
these three routes stay served. Outside HA, `POST` and `DELETE` answer `409`.
```http
# The maintenance (reason, phase, node_id, actor, started_at, expires_at, restored_at, or null),
# whether the answering node refuses writes, and each node's acknowledgement
GET /api/v2/system/maintenance

# Set it by hand (or extend a manual one), once every fresh node acknowledged it;
# 409 maintenance_not_acknowledged (with "nodes") or maintenance_in_progress otherwise
POST /api/v2/system/maintenance
Content-Type: application/json

{"lease_minutes": 60}

# Lift it, from any node; a restore that committed is completed first (sessions revoked,
# rolling restart requested)
DELETE /api/v2/system/maintenance
```

### Chain Repair
```http
# Get chain repair status and last run stats
GET /api/v2/system/chain-repair

# Response:
{
  "task": {
    "name": "ski_aki_backfill",
    "description": "Backfill SKI/AKI and repair certificate chain links",
    "enabled": true,
    "interval": 3600,
    "last_run": "2026-02-12T01:51:14.502202Z",
    "next_run": "2026-02-12T02:51:14.502204Z",
    "run_count": 2,
    "last_duration_ms": 9.2,
    "last_error": null
  },
  "stats": {
    "total_cas": 4,
    "total_certs": 39,
    "orphan_cas": 1,
    "orphan_certs": 1,
    "updated_cas": 0,
    "updated_certs": 0,
    "rechained_cas": 0,
    "rechained_certs": 0,
    "deduplicated": 0
  },
  "stats_at": "2026-02-12T02:51:14.512000Z",
  "running": false,
  "error": null
}

# Trigger chain repair immediately
POST /api/v2/system/chain-repair/run

# Response: same as GET, with the counts of this run
```

`stats` holds the counts the last run stored, whichever process or HA node ran it, and `stats_at` when that run ended; both are `null` before the first run. The run happens in the scheduler process: when it is still going after 30 seconds, `POST` answers `running: true` with the previous run's counts (`null` before the first one), and the new counts are read by `GET` once `task.run_count` moves. Until then `GET` answers `running: true` too, from any worker or HA node, as it does for a run asked by `POST /api/v2/system/scheduler/ski_aki_backfill/run`; a run that no scheduler takes within an hour is no longer reported as running. A restore drops the stored counts, which described the database before it: `stats` is `null` until the next run.

`error` is the failure of the last run (the task's `last_error`), with `stats` still those of the last run that succeeded; it is `null` once a run succeeds, while a run is still going, and after a restart (it is not stored). The strip shows it in place of the next pass countdown.

### Security - Encryption Status
```http
GET /api/v2/system/security/encryption-status
```

Permission `admin:system`.

**Response:**
```json
{
  "data": {
    "enabled": true,
    "dek_version": 1,
    "key_source": "file",
    "encrypted_count": 12,
    "unencrypted_count": 0,
    "total_keys": 12,
    "rotation_available": true,
    ...
  }
}
```

### Security - Enable Encryption
```http
POST /api/v2/system/security/enable-encryption
```

No body, permission `admin:system`. Without a configured `KEY_ENCRYPTION_KEY`, generates a master key in `master.key`; with one, uses it. Every stored private key is then encrypted.

### Security - Disable Encryption
```http
POST /api/v2/system/security/disable-encryption
```

No body, permission `admin:system`.

`data.key_files` says what became of the plaintext key files the disable writes: `written`, `incomplete` (a file could not be written), or `pending` when the file directories were busy (another reconciliation, a restore, another node) or could not be locked; they are then written at the next start of the service, and `key_files_written` is `0`.

### Security - Generate Encryption Key
```http
GET /api/v2/system/security/generate-key
```

**Response:**
```json
{
  "data": {
    "key": "generated-encryption-key"
  }
}
```

### Security - Rotate Secrets
```http
POST /api/v2/system/security/rotate-secrets
Content-Type: application/json

{
  "new_secret": "optional, at least 32 characters"
}
```

With encryption enabled (in HA, the KEK every node holds) the key is stored in the database and every node reloads it without a restart; the previous key stays accepted until `previous_accepted_until`, and a second rotation before then answers 409. `reloaded: false` means the answering node did not load the new key yet and retries on its own. Without encryption `SECRET_KEY` is written to `ucm.env` and the service restarts (`auto_apply: false` returns the key with manual steps instead); in HA that mode answers 409 `ha_mode`, and in Docker 409 with a message naming where the key lives (`UCM_SECRET_KEY` or `/etc/ucm/secret.key`), since the image cannot rewrite it.

**Response (encryption enabled):**
```json
{
  "data": {
    "rotated": true,
    "mode": "database",
    "reloaded": true,
    "previous_accepted_until": "2026-11-13T10:00:00Z"
  }
}
```

### Security - Secrets Status
```http
GET /api/v2/system/security/secrets-status
```

**Response:**
```json
{
  "data": {
    "session_secret": {
      "configured": true,
      "source": "database",
      "previous_accepted_until": "2026-11-13T10:00:00Z",
      "rotation": "database",
      "ha": false,
      "docker": false
    },
    "encryption_key": {"configured": true}
  }
}
```

`rotation` is `database`, `blocked` (a disable of encryption is unfinished) or `environment_file`. `ha` and `docker` say that an `environment_file` rotation would be refused with 409.

### Security - Anomaly Detection
```http
GET /api/v2/system/security/anomalies
```

### Security - Rate Limit Configuration
```http
GET /api/v2/system/security/rate-limit
PUT /api/v2/system/security/rate-limit
GET /api/v2/system/security/rate-limit/stats
POST /api/v2/system/security/rate-limit/reset
```
`GET` (`read:settings`) returns `config` and `stats`. `PUT` (`admin:system`) takes any of the fields below, at the top level. `config` and `stats` may be sent back as read and change nothing; a `config` that differs from the current one returns `400`:

```json
{
  "enabled": true,
  "custom_limits": { "/api/v2/certificates": { "rpm": 300, "burst": 50 } },
  "whitelist_add": ["192.0.2.10"],
  "whitelist_remove": ["192.0.2.11"]
}
```
`enabled` must be a boolean, `rpm` and `burst` integers of at least 1, and the whitelists lists of IP addresses (single addresses, not networks); anything else is a 400 that names the field and stores nothing. `burst` defaults to a third of `rpm`, at least 1. The change is stored in the database, so it survives a restart, and read again when UCM starts; in HA mode it is also applied on every node. Only the process that answers applies it at once; any other worker process reads it when it starts. `stats` (`read:settings`) returns the counters. `reset` (`admin:system`) clears the buckets, of one address with `{"ip": "..."}` or all, and the statistics too with `{"reset_stats": true}`.

### Audit Retention
```http
# Get retention settings
GET /api/v2/system/audit/retention

# Update retention settings
PUT /api/v2/system/audit/retention
Content-Type: application/json

{
  "retention_days": 90
}

# Manual cleanup
POST /api/v2/system/audit/cleanup
Content-Type: application/json

{
  "retention_days": 90
}
```

### Syslog Configuration
```http
# Get syslog settings
GET /api/v2/system/audit/syslog

# Update syslog settings
PUT /api/v2/system/audit/syslog
Content-Type: application/json

{
  "host": "syslog.example.com",
  "port": 514,
  "protocol": "udp",
  "enabled": true
}

# Test syslog connection
POST /api/v2/system/audit/syslog/test
```

The `PUT` changes only the keys it is given (`enabled`, `host`, `port`, `protocol`, `tls`, `tls_verify`, `framing`, `categories`): a key left out keeps its stored value, and the result as a whole is checked. A value of another type is refused (`400`), `null` included: `enabled`, `tls` and `tls_verify` are booleans, `port` a whole number, as a number or as text, `protocol` and `framing` names; only `host` takes `null`, which clears it, and `categories`, which forwards every category; an unknown category is refused. When `protocol` or `tls` changes without a `framing`, the framing becomes that of the new transport: `octet` over TLS, `line` otherwise.

The syslog test follows the [connection test](#connection-tests) contract (`details.reason` `not_configured` without a host).

### Expiry Alerts
```http
# Get alert configuration
GET /api/v2/system/alerts/expiry

# Update alert configuration
PUT /api/v2/system/alerts/expiry
Content-Type: application/json

{
  "alert_days": [30, 7],
  "ca_alert_days": [365, 180, 90, 30],
  "enabled": true,
  "recipients": ["admin@example.com"],
  "include_revoked": false,
  "exclude_acme": false
}

# Trigger expiry check
POST /api/v2/system/alerts/expiry/check
```

`ca_alert_days` holds the thresholds of the CAs, sent to the same recipients: `[365, 180, 90, 30, 14, 7, 1]` by default, `[]` to switch these messages off. A CA is told only at the thresholds shorter than its lifetime, once each, and the CAs due in one pass share one message. CAs without a key in UCM and offline CAs are included, revoked ones are not.

The check answers `cert_expiring`, `ca_expiring` and `crl_expiring` (`checked`, `notified`, `failed`) and, when an address was not served, `undelivered` (`recipient`, `error`), also named in the message. A refused address is told again at the next pass; the others are not.

A `PUT` that changes `enabled` or the addresses and leaves the alerts on without a recipient (blank addresses count for nothing) answers `400` with `details.reason` `recipients_required` (`details.field` `recipients`) and changes nothing; a `PUT` that sends them back unchanged passes on a row already stored that way, so the whole object read by `GET` can be sent back with a new threshold. Without a stored row, `GET` answers `enabled: false` and a `PUT` that creates the row starts from off. While the alerts are on without a recipient, the check (manual or scheduled) sends nothing and its `cert_expiring` result carries `skipped: "no_recipients"`. `GET` and `PUT` also answer `delivery`, whether a mail server can send the alerts: `ready`, `not_configured`, `disabled` or `incomplete` (no port or From address). Only `ready` sends.

### Updates
```http
# Check for updates (within the installed major version; the highest final release of the
# next major version (installed + 1) is reported apart in major_upgrade: {version, published_at,
# release_notes, html_url, download_url, package_name, checksum_url, assets}, null when
# there is none, never a release candidate). The answer is the last one this node got from
# GitHub, up to 6 hours old, and carries checked_at (UTC, when GitHub was asked); a failed
# check (error) is kept 15 minutes. force=true always asks GitHub.
GET /api/v2/system/updates/check

# Upgrade to the next major version reported by the check (502 with the message of a
# failed check, 400 without one or without
# version, 409 when version is not the one the check now reports; without
# "major_upgrade": true the route refuses any release of another major version)
POST /api/v2/system/updates/install
{"major_upgrade": true, "version": "<major_upgrade.version>"}

# Install update (HA mode: starts a rolling update of every node, 409 when one runs, a node
# has no package family (Docker, unknown), the release lacks a present family's package or
# SHA-256, or its full-stop-migrations.json is missing or names a migration not yet applied;
# Docker/Kubernetes: 400, the orchestrator updates; 502 with the message of a failed check;
# 409 when the optional "version", the one the operator confirmed, is not the one GitHub now gives)
POST /api/v2/system/updates/install
{"version": "<latest_version>"}

# install and campaign take admin:system or write:updates; the other routes admin:system.
# write:updates alone installs the instance's channel: include_prereleases, include_dev and
# major_upgrade are 403 without admin:system; a non-boolean option is 400 for everyone
# HA rolling update state: {ha, campaign: {status (running|stopped|done), target, order,
# done, skipped, current: {node, since, state}, failed: {node, reason, at},
# packages: {family: {download_url, package_name, sha256}}, families: {node: family}} or null}
GET /api/v2/system/updates/campaign

# Resume a stopped rolling update from the node where it stopped (HA only; 409 otherwise)
POST /api/v2/system/updates/campaign/resume

# Get current version
GET /api/v2/system/updates/version
```

**Response (version, public, no authentication):**
```json
{
  "data": {
    "version": "3.7"
  }
}
```

### HSM Status
```http
GET /api/v2/system/hsm-status
```

### Service Management
```http
# Get service status (includes the crypto block below)
GET /api/v2/system/service/status

# "crypto" in the response: FIPS mode asked for (UCM_FIPS=1), in force,
# the OpenSSL library cryptography uses, the loaded FIPS provider and the
# approved-mode settings it reports (each null when the provider does not
# report it; the block is null without an active provider). UCM refuses
# to start when one is not 1 on the OpenSSL FIPS Provider; a distribution
# module follows its own security policy. "blockers": the blocker findings
# (id, severity, title, count, examples, remedy) of the FIPS readiness check
# this node ran when it started in FIPS mode, and "blockers_checked_at" when
# (ISO 8601 UTC); the same in every worker, never changed by fips-preflight,
# which answers a fresh report. Both null outside FIPS mode. Without
# admin:system each finding keeps only id, severity, title and count.
"crypto": {
  "fips_requested": true,
  "fips_active": true,
  "provider_active": true,
  "library": "OpenSSL 3.5.7 9 Jun 2026",
  "provider": {"name": "OpenSSL FIPS Provider", "version": "3.5.9", "buildinfo": "3.5.9"},
  "module_settings": {"security-checks": 1, "tls1-prf-ems-check": 1, "drbg-no-trunc-md": 1},
  "blockers": [],
  "blockers_checked_at": "2026-11-14T08:00:00Z"
}

# "cluster.nodes" in the response (HA mode): every registered node with node_id, leader,
# stale, stopped (released by a clean stop: never stale, never leader), version, started_at,
# heartbeat_at, command_seen, kek_fingerprint and package_family (deb, rpm-elN,
# rpm-fedora, container or unknown: the package a rolling update gives the node)

# Restart service
POST /api/v2/system/service/restart
Content-Type: application/json

{
  "service": "ucm"
}
```

### FIPS Readiness
```http
# What FIPS mode would refuse on this instance; reads only (admin:system).
# Same report as `python -m scripts.fips_preflight --json` run from backend/
# (exit code 1 with blockers, 2 when a check could not run or UCM_FIPS is set
# without the FIPS provider).
GET /api/v2/system/fips-preflight

# Response
{
  "data": {
    "fips_active": false,
    "module_known": true,           # false: no FIPS module was asked (no loaded module, no
                                    # build record of the -fips image), EdDSA and ML-DSA listed as refused
    "ready": false,                 # no blocker and every check ran
    "summary": {"blocker": 1, "warning": 0, "info": 0},
    "findings": [{
      "id": "users.password_scrypt",
      "severity": "blocker",        # blocker, warning or info
      "title": "Local users with an scrypt password hash: ...",
      "count": 3,
      "examples": ["alice (#2)", "bob (#5)", "carol (#9)"],   # at most 5
      "remedy": "Have each user sign in once before the switch: ..."
    }],
    "errors": [],                   # [{"id": "...", "error": "..."}] for a check that failed
    "checked": ["users.password_scrypt", "users.backup_codes_scrypt", "..."]
  }
}
```

Check ids: `users.password_scrypt`, `protocols.secret_scrypt`, `ca.eddsa_key`, `ca.weak_key`,
`ca.unapproved_algorithm`, `ssh_ca.eddsa_key`, `deploy.ssh_eddsa_key`, `deploy.ssh_eddsa_host_key`, `tsa.signer_unapproved_key`, `dns.tsig_hmac_md5`,
`session.short_secret_key`, `msca.winrm_ntlm`, `msca.kerberos_outside_fips`, `kerberos.acceptor_outside_fips`,
`database.postgres_without_tls`,
`database.postgres_gssenc`, `https.unapproved_key` (blockers);
`users.backup_codes_scrypt`, `ocsp.responder_unapproved_key`, `templates.unapproved_key_type`,
`policies.unapproved_key_type`, `acme_client.unapproved_key_type`, `hsm.softhsm`, `hsm.gcp_grpc`,
`hsm.unapproved_keys`, `hmac.short_secret`, `kerberos.krb5kdf_not_approved`, `kerberos.krb5kdf_default_provider`, `kerberos.krb5kdf_unjudged`,
`backup.schedule_argon2id`, `backup.archives_argon2id`, `keys.no_master_key` (warnings);
`certificates.unapproved_key`, `ssh_certificates.eddsa_key` (information).


### Compliance Profiles
```http
# The profiles and the rules they apply (any signed-in user): title, reference,
# key types, digests, signature schemes, horizons, HSM requirement
GET /api/v2/system/compliance-profiles

# Instance default for new CAs (admin:settings); empty string clears it
PATCH /api/v2/settings/general
{"compliance_profile_default": "bsi"}

# What a compliance profile (anssi, bsi or eu-acm) would refuse or advise against
# on this instance, or on one CA; reads only (admin:system). Same report shape as
# fips-preflight, plus the profile and the CA. 400 for an unknown profile or a
# malformed ca, 404 for a CA that does not exist.
# CLI: python -m scripts.compliance_preflight --profile bsi [--ca ID] [--json]
# (exit code 0 nothing blocks, 1 blockers, 2 a check could not run or unknown profile/CA)
GET /api/v2/system/compliance-preflight?profile=bsi
GET /api/v2/system/compliance-preflight?profile=bsi&ca=3

# Response
{
  "data": {
    "profile": {"name": "bsi", "title": "BSI", "reference": "BSI-TR-02102-1 2026-01"},
    "ca_id": null,
    "ready": false,
    "summary": {"blocker": 1, "warning": 0, "info": 0},
    "findings": [{
      "id": "ca.key_type",
      "severity": "blocker",
      "title": "Certificate authorities whose key type the profile does not allow",
      "count": 1,
      "examples": ["Root CA (#1): RSA-2048"],
      "remedy": "Create an authority with an allowed key type and move issuance to it; ..."
    }],
    "errors": [],
    "checked": ["ca.key_type", "ca.key_type.advisory", "..."]
  }
}
```

Check ids (each also exists with an `.advisory` suffix, at warning level, or information for
`ca.eddsa_key` and `certificates.key_horizon`, for what the profile only advises against):
`ca.key_type`, `ca.eddsa_key`, `ca.signature_scheme`, `ca.key_horizon`, `ca.key_protection`, `ca.hsm_certification` (blocker only, no advisory twin),
`certificates.key_horizon`, `templates.key_type`, `templates.digest`, `policies.key_type`,
`policies.digest`, `acme.digest`, `ocsp.responder_key`, `tsa.signer_key`; and the blocker
`policies.unknown_key_types_only`.

**CA profile.** `POST /api/v2/cas` accepts `complianceProfile` (`anssi`, `bsi`, `eu-acm`;
`null` or `""` for none; omitted means the instance default, the `compliance_profile_default`
system setting). The CA being created must meet the profile. `PATCH /api/v2/cas/{id}` with
`complianceProfile` attaches, changes or (with `null` or `""`) removes it; it binds future
issuance only, nothing issued is re-checked, and the change is audited. The API runs no preflight
(the interface does, and asks for confirmation): run it first.
Every CA object returns `compliance_profile` (string or `null`). A refusal by a profile names
the rule; a recommendation comes back in `meta.notices` of the issuance response.

**Policy rule keys.** Policies (`rules`) also accept `max_validity_seconds` (an integer of at least 60 that ends
before 9999-12-31T23:59:59Z, checked on save: a cap in seconds beside `max_validity_days`, the lower one binding; a
CA or a cross-signature capped under one day is refused), `allowed_signature_schemes`
(`rsa_pkcs1v15`, `rsa_pss`, `ecdsa`, `eddsa`, `ml_dsa`, `slh_dsa`), `key_type_horizons` (`{"RSA-2048": "2030-12-31"}`:
the certificate must not be valid beyond the date), `key_type_issue_until` (no issuance of that
key type after the date), `require_hsm_ca_key` (boolean: software, SoftHSM and OpenBao CA keys refused, an Azure or Google
key accepted only when its protection level is HSM),
`hsm_certifications` (`{"eucc-high": null, "fips-140-3-l3": "2030-12-31"}`: when the CA key is in an
HSM, the certification declared for its provider must be listed and not past its last accepted date,
`null` meaning no end; the profile `eu-acm` carries `cc-eal4+`, `eucc-high` and `fips-140-3-l3` until
2030-12-31, values from the HSM provider list below),
`tsa_signer_key_types`, `pq_standalone` (boolean) and `advisories` (an object using the same
keys, producing notices instead of refusals). A policy whose `allowed_key_types` holds only
unknown labels refuses issuance.

```http
# Key types, digests, signature schemes and horizons left by the active policies
# (system policies included: FIPS mode, the compliance profile of the CA), null = unrestricted
GET /api/v2/policies/effective?ca_id=3&template_id=1

# Response
{
  "data": {
    "allowed_key_types": ["EC-P256", "EC-P384", "RSA-3072"],
    "allowed_digests": ["sha256", "sha384", "sha512"],
    "allowed_signature_schemes": ["rsa_pss", "ecdsa"],
    "key_type_horizons": {},
    "key_type_issue_until": {},
    "require_hsm_ca_key": false,
    "hsm_certifications": null,  # {"eucc-high": null, ...} when a policy sets the rule
    "tsa_signer_key_types": ["EC-P256", "EC-P384", "EC-P521"],
    "pq_standalone": false,      # true: a post-quantum key only as a member of a hybrid pair
    "ml_dsa": true,              # false when this build's OpenSSL has no ML-DSA
    "default_key_type": "RSA-3072",  # key issued when neither the request nor the template names one
    "baseline_key_type": "RSA-2048", # the starting candidate of that rule
    "fips": true,                # only present in FIPS mode
    "fips_key_types": ["RSA-2048", "RSA-3072", "RSA-4096", "EC-P256", "EC-P384", "EC-P521",
                       "ED25519", "ED448", "ML-DSA-44", "ML-DSA-65", "ML-DSA-87"]
                                 # FIPS mode only: what the loaded module approves (here 3.5.9)
  }
}
```

`default_key_type` is `null` when the policies leave no default candidate; `default_key_error` then holds the reason.

### System Logs
```http
GET /api/v2/system/logs?source=app&level=INFO&lines=200&q=text&exclude=text&component=name&since=...&until=...
GET /api/v2/system/logs/bundle
```
Permission `admin:system`. `logs` reads the tail of one source as filtered records: `source` is `app` (default), `access`, `error` or `journal`; `level` one of `DEBUG`, `INFO` (default), `WARNING`, `ERROR`, `CRITICAL`; `lines` an integer from 1 to 5000 (default 200); `q` and `exclude` are substrings (a `regex` parameter is refused); `component` filters by logger. Each invalid value answers `400`. `bundle` downloads a diagnostic ZIP.

### Scheduler
```http
GET /api/v2/system/scheduler
POST /api/v2/system/scheduler/{task_name}/run
```
`GET` (`read:settings`) lists the registered scheduler tasks with their live status and a `label`, sorted by label, with a count of tasks in warning and a `stale` flag. `run` (`admin:system`) runs a task now, or queues it; `404` for an unknown task.

### Update Settings
```http
GET /api/v2/system/updates/settings
PATCH /api/v2/system/updates/settings
GET /api/v2/system/updates/whatsnew
```
`GET` and `PATCH` need `admin:system`. `PATCH` takes `channel` (`stable` or `rc`), `hour` (an integer from 0 to 23, the hour of automatic installation), `auto_install` (a boolean; refused with `400` on a container install) and `popup_enabled` (a boolean); the response is the stored settings. `whatsnew` (a signed-in session; an API key gets `403`) returns `{"enabled": false}` while the post-update popup is off, otherwise `version`, `baseline_version`, `installed_at`, `release_notes` and `published_at`.

### Encryption Key Operations
```http
GET /api/v2/system/security/master-key/download
POST /api/v2/system/security/encrypt-all-keys
POST /api/v2/system/security/rotate-encryption-key
POST /api/v2/system/https/unbind
```
All need `admin:system`.
- `master-key/download` returns the master key file (`ucm-master.key`, `no-store`) and audits the download. `400` when encryption is not enabled, `409` when the key is not stored as a file (it comes from `KEY_ENCRYPTION_KEY`, so it must be backed up by hand).
- `encrypt-all-keys` takes `{"dry_run": true}` (the default: nothing is written) and returns `dry_run`, `encrypted`, `skipped` and `errors`.
- `rotate-encryption-key` rotates the data-encryption key and rewrites every stored value under it; the master key does not change. `400` when encryption is not enabled. `200` when the rotation is done, `202` while some nodes have not loaded the new key yet (run it again to finish); `500` when interrupted (run it again to resume).
- `https/unbind` stops following renewals of the bound HTTPS certificate; `400` when none is bound.

---

## Import/Export

### Certificate Import (File Upload)
```http
POST /api/v2/certificates/import
Content-Type: multipart/form-data

file: <certificate file>          # Required: .pem, .crt, .cer, .der, .p12, .pfx
name: "My Certificate"            # Optional: display name
description: "Partner root"       # Optional: a CA certificate's free text, at most 1000 characters
password: "pkcs12password"        # Optional: for PKCS12 files
ca_id: 1                          # Optional: link to this CA, which must have signed it (400 otherwise)
import_key: true                  # Optional: import private key (default: true)
import_chain: false               # Optional: also add the CAs of its chain found in the file (default: false; needs write:cas)
cross_mode: auto                  # Optional: auto | attach | replace | refuse (default: auto)
replace_key: false                # Optional: a CA certificate may replace the key of the CA of its name (default: false)

# Response (201 Created)
{
  "data": {
    "id": 123,
    "refid": "uuid",
    "descr": "My Certificate",
    "subject": "CN=example.com",
    "issuer": "CN=My CA",
    ...
    "file_cas": [
      {"subject": "CN=My CA", "fingerprint_sha256": "9f3c...", "in_chain": true, "known": true, "imported": false},
      {"subject": "CN=My Root", "fingerprint_sha256": "41d0...", "in_chain": true, "known": false, "imported": false}
    ],
    "warnings": ["The file holds CA certificates UCM does not have, and they were not imported: CN=My Root"],
    "warning_details": [{"code": "file_cas_not_imported", "message": "The file holds ...", "subjects": ["CN=My Root"]}]
  },
  "message": "Certificate \"My Certificate\" imported successfully; The file holds CA certificates UCM does not have, and they were not imported: CN=My Root"
}

# If CA certificate detected (CA:TRUE basic constraint):
{
  "data": { ... },  # CA object, not certificate
  "message": "CA certificate \"My CA\" imported successfully (detected as CA)"
}
```

A CA certificate takes `name`, `description` and `tag` under the rules of `POST /api/v2/cas/import`: a blank
`name` means the CN, an invalid one answers `400`, a re-import keeps the stored name unless `name` is
sent, and the `ca_updated` audit entry names the old and the new value of each label that changes.

Without `ca_id`, the certificate is linked to the stored CA whose key verifies its signature (AKI, then issuer name, are only used to find candidates); with none it is stored as a third-party certificate.

**Which certificate of the file.** One is imported, whatever the order of the file: the certificate of the private key when the file holds one, else the certificate that issued no other of the file, a CA only when nothing else is left. When that leaves several, the answer is `400` with `details` `{"code": "several_certificates", "subjects": [...]}` and nothing is imported: send one with its chain, or its key, or use the Smart Import (`POST /api/v2/import/execute`), which imports them all. When the private key itself matches several (an old certificate and its renewal), the message gives the serial number and the end date of each. A file of more than 100 certificates or 10 private keys answers the same `400`, and one of more than 5 MB a plain `400`, here as on `POST /api/v2/cas/import`.

**The CAs of the file.** `file_cas` lists the other CA certificates of the file: `subject`, `fingerprint_sha256`, `in_chain` (it belongs to the chain of the certificate imported), `known` (before this import, UCM had a CA or a trust store certificate of that name and key) and `imported` (added by this request). `known` is `null` for a CA the account cannot see (its `read:cas` is limited to some CAs, or it lacks `read:truststore`), whether UCM has it or not. `warnings` and `warning_details` say what was left out, by `code`: `file_cas_not_imported` (CAs of the chain UCM does not have: an export of the certificate lacks them), `file_certificates_ignored` (certificates outside the chain), `file_blocks_unreadable`, `file_keys_ignored`. The three fields are empty lists when there is nothing to say.

**`import_chain=true`** adds the CAs of the chain by the rules of the Smart Import: one UCM has is not added twice, a cross-certificate is attached to its CA, a CA waiting for its certificate receives it. A CA the trust store holds stays there; an account without `read:truststore` is not told so, and the CA is added. No private key of a CA is ever read from the file into it, and certificates outside the chain are not added. The certificate and its CAs are stored together or not at all, and each CA is audited as `import_ca`. Without `write:cas` the answer is `403` before anything is read; a value other than `true` or `false` is `400`.

A certificate with its chain, then a PFX for IIS that is refused if its chain is not whole. It needs PowerShell 6.1 or later (`-Form`), so it does not run in Windows PowerShell 5.1:

```powershell
$ucm = 'https://ucm.example.com:8443/api/v2'
$auth = @{ 'X-API-Key' = $env:UCM_API_KEY }

$import = Invoke-RestMethod "$ucm/certificates/import" -Method Post -Headers $auth -Form @{
    file = Get-Item .\www-with-chain.pem; import_chain = 'true' }
$import.data.warnings

$body = @{ format = 'pkcs12'; password = $env:PFX_PASSWORD; include_chain = $true; require_chain = $true } | ConvertTo-Json
Invoke-WebRequest "$ucm/certificates/$($import.data.id)/export" -Method Post -Headers $auth `
    -ContentType 'application/json' -Body $body -OutFile .\www.pfx
```

A PEM can also be sent as text, without `-Form`: `-Body @{ pem_content = Get-Content -Raw .\www-with-chain.pem; import_chain = 'true' }`.

**Features:**
- Auto-detects format: PEM, DER, PKCS12, PKCS7
- Handles PEM files with text before/after the certificate block
- Auto-detects CA certificates (CA:TRUE) and stores in CAs table
- Auto-links certificates to parent CA by issuer matching

### CA Import (File Upload)
```http
POST /api/v2/cas/import
Content-Type: multipart/form-data

file: <CA certificate file>       # Required
name: "My Root CA"                # Optional: display name (default: the CN)
description: "Partner root"       # Optional: free text, at most 1000 characters
tag: "Production"                 # Optional: sorts CAs in lists, at most 64 characters; a re-import without it keeps the stored one
password: "pkcs12password"        # Optional: for PKCS12 files
import_key: true                  # Optional: import private key (default: true)
replace_key: false                # Optional: replace the key of the CA of the same name (default: false)

# Response (201 Created)
{
  "data": {
    "id": 5,
    "refid": "uuid",
    "descr": "My Root CA",
    "description": "Partner root",
    "subject": "CN=My Root CA,O=Org",
    "is_root": true,
    ...
  },
  "message": "CA \"My Root CA\" imported successfully"
}
```

A certificate imported again over a CA already held keeps the CA's display name unless `name` is
sent; `description` replaces the CA's only when sent, and the `ca_updated` audit entry names the old
and the new value of each label that changes. An invalid `name` or `description` answers `400` and
imports nothing.

A certificate that carries the subject of a CA already held but another key is refused, on this route and
on `POST /api/v2/certificates/import`: `409` with `details.code` `ca_key_differs` and `details.ca_id`, nothing changed.
Smart Import adds it as a second CA. With `replace_key=true`, and when a single CA has that name, it replaces the certificate of that CA, whose private key is
replaced by the one in the file, or removed when the file has none, and the `ca_updated` audit entry says so. This needs
`delete:cas` besides `write:cas` when that CA has its private key here (stored or in an HSM) or issued a
certificate or a CA held in UCM: `403` otherwise. An offline CA still answers `409` `ca_offline`, and a CA
holding a renewal request takes no certificate of another key (`400`), with or without the option.

A certificate that carries the subject and key of a CA already held, under another issuer, is a
cross-certificate (#400). `cross_mode` decides what happens: `auto` attaches it to a self-signed root
and answers `409` for an intermediate, `attach` attaches it in both cases, `replace` lets an
intermediate be overwritten, `refuse` never attaches. The attached answer is `201` with the CA,
`cross_certificate` and `warnings`. The `409` carries `details.code = "cross_certificate_detected"`,
`details.ca_id` and `details.options` (`["attach"]` for a self-signed root, `["attach", "replace"]`
otherwise). Installing such a certificate on a CA that is not awaiting one, after **Renew via CSR**
(`POST /api/v2/cas/{ca_id}/certificate`), answers the same `409`; that route accepts only `cross_mode=auto` or `replace` (`400` otherwise). The same options apply to `POST /api/v2/certificates/import`.
With `cross_mode=auto`, an intermediate's certificate is taken for a cross-certificate when its issuer has another name, or the same name while UCM holds CAs of that name and none of them signed it (a homonym from another hierarchy). The same issuer name under a key UCM does not hold, or under a held new root, is a root rollover and replaces the certificate as a renewal does. A self-signed root is never replaced by another issuer's certificate, `attach` and `refuse` treat any such certificate as a cross-certificate, and a real revocation in the CA's chain lets `auto` replace it.

Smart Import (`POST /api/v2/import/execute`) attaches a cross-certificate found next to a held root and
reports it in `warning_details` with `code` `cross_certificate_attached`, `cross_certificate_held` (a CA has it already) or `cross_certificate_skipped`
(the self-signed CA is kept in every case); its `cas_imported` does not count it.

A CA certificate whose key is the one a CA waits for (a pending CA, or one holding a renewal request,
its key stored or in an HSM) is installed on that CA, found by the key whatever the subject (#504);
a CA that already holds a certificate waits only for one whose notBefore is later than its own:
Smart Import counts it in `cas_completed` and lists its id in `imported_ids.completed_cas`, not in
`cas_imported`. With `update_existing` true, `POST /api/v2/cas/import` and `POST /api/v2/certificates/import`
and `POST /api/v2/cas/{ca_id}/certificate` refuse a certificate of the key a CA holds whose notBefore is
earlier than that CA's certificate, or the same under another serial number (the rule Smart Import
follows, which skips it): `409` with `details.code` `later_certificate_held`, the CA, its request and its revocation
unchanged. With `cross_mode` `replace`, a certificate of another issuer is installed whatever its date.
The very certificate the CA holds, sent again, answers `200` `CA certificate already installed` and
changes nothing: the CA keeps its key (software or HSM, even when the file carries one), its request
and its parent; on the two import routes only a `name` or `description` given is applied (none on an offline CA), audited as
`ca_updated` and announced by a `ca.updated` webhook when it changes. With that same certificate, a key in the file is stored only on a CA that holds none.
Another certificate of a revoked CA follows one rule on every route that installs or imports it. When its key is recorded as [compromised](#compromised-keys), it is refused: `409`, problem type `urn:ucm:problem:compromised-key`, `details.code` `ca_key_compromised` (Smart Import skips the CA with `ca_key_refused` in `warning_details`, the OPNsense import refuses the row with `compromised_key`). The imports, not `POST /api/v2/cas/{ca_id}/certificate`, attach it to the CA instead when UCM can revoke it, as [Attach](#cross-certificates) does, whatever its date and issuer: `201` with `cross_certificate` and a warning for `cross_mode` `auto`, `attach` and `replace`, `cross_certificate_attached` for Smart Import, `cross_compromised` for OPNsense. A certificate its issuer already revoked is still imported, as revoked, when no CA here holds it. Otherwise the CA takes it and is no longer revoked, unless its issuer revoked that serial number too: a revocation is of one certificate (RFC 5280 §3.3), and the replaced one stays on the CRL of its issuer.
Every decision is made again under the CA row lock: the certificate installed meanwhile by another request answers as above, without its own audit entry or webhook (Smart Import skips it as a duplicate and the OPNsense import skips its row, neither counted in `cas_completed`); a CA whose key changed during the request answers `409` `ca_key_changed`, one that took a renewal request meanwhile `409` `ca_changed` (`/cas/import` and `/certificates/import`, whose update path decides on the request), an offline CA `409` `ca_offline` (Smart Import fails the import with the same message, the OPNsense import refuses the row in `errors`), a deadlock with another writer `409` (`Another operation locked the same records at the same time: nothing was changed. Try again.`).
Several CAs waiting for the same key, or a certificate the CA refuses (its HSM out of
reach included), fail the whole import with an error naming the certificate. Installing a certificate
on a CA (this import, `POST /api/v2/cas/import`, `POST /api/v2/certificates/import` or
`POST /api/v2/cas/{ca_id}/certificate`) adds to `warning_details` an entry with `code`
`keyless_duplicate_ca`, `duplicate_id`, `duplicate_name` and `message` for each other CA holding the
same certificate without a key, readable by the caller; nothing is deleted.

### OPNsense Import
```http
# Test connection
POST /api/v2/import/opnsense/test
Content-Type: application/json

{
  "host": "192.168.1.1",
  "api_key": "...",
  "api_secret": "..."
}

# Import certificates
POST /api/v2/import/opnsense/import
Content-Type: application/json

{
  "host": "192.168.1.1",
  "api_key": "...",
  "api_secret": "...",
  "items": ["<id>", "..."]
}
```

`items` lists the ids of the CAs and certificates to import; an empty list imports every CA and certificate; above 1,000 in all the answer is `413`. Optional `port` (default 443) and `verify_ssl` (default `true`). Both routes need `write:certificates`, and importing a CA needs `write:cas` too.

The import lands on what UCM already holds. A CA waiting here for its certificate (pending, or holding a renewal request) is completed by the row whose certificate has its key, counted in `cas_completed`; the key the row carries is stored on it when it has none. The row is refused in `errors`, without creating anything, when the key it carries does not match its certificate or is too weak, when the waiting CA holds no key and the row carries none, when the waiting CA is offline, when its key changed during the import, when it already holds a certificate of this key issued no earlier, or when several waiting CAs hold its certificate's key. A waiting CA that took this very certificate during the import is skipped, as a CA already held. A CA already held is skipped: a self-signed row matches a self-signed CA of the same subject key identifier, another row any CA of that identifier, and either one the same serial number, issuer and fingerprint. A certificate already held is skipped too, and the certificates the appliance files under a CA held are linked to it. A certificate issued for a request pending here completes that request, which keeps its private key.

`errors` lists the import's messages as English lines. `messages` lists the same messages in the same order, one entry each: `{"kind", "type", "name", "code", "params", "text", "held"}`. `kind` is `refused` (the row was not imported), `held` (the CA or certificate is already in UCM, the row is skipped) or `note` (a notice on a row imported or a CA completed); `type` is `ca` or `certificate`; `name` is the row's name on the appliance; `text` is the line of `errors`; `held` is `{"id", "name"}` of the record already holding the row, `null` when there is none or, for a certificate, when the caller's `read:certificates` scope does not cover it (importing CA rows needs `write:cas`, which includes `read:cas` on every CA). `params.reason` is an English text taken from the check that refused the row, `params.target` the name of the CA concerned. The codes:

| `code` | `kind` | `params` |
|---|---|---|
| `missing_data` | `refused` | none: the row has no refid or certificate |
| `unreadable_certificate` | `refused` | `reason` |
| `ambiguous_target` | `refused` | `reason`: several waiting CAs hold the key |
| `pending_weak_key` | `refused` | `target`, `reason` |
| `pending_key_mismatch` | `refused` | `target`: the key carried does not match the certificate |
| `pending_offline` | `refused` | `target`, `reason` |
| `pending_key_changed` | `refused` | `target`, `reason` |
| `pending_changed` | `refused` | `target`, `reason` |
| `pending_deleted` | `refused` | `target`, `reason` |
| `pending_later_held` | `refused` | `target`, `reason`: the CA holds a certificate of this key issued no earlier |
| `pending_refused` | `refused` | `target`, `reason`: any other refusal of the waiting CA |
| `cross_certificate_refused` | `refused` | `reason` |
| `weak_key` | `refused` | `reason` |
| `key_refused` | `refused` | `reason`: a DH key, one out of proportion, or an RSA key whose numbers are not valid |
| `duplicate_serial` | `refused` | `serial`: another certificate of this serial number under the CA |
| `held_meanwhile` | `held` | `target`: the waiting CA took this certificate during the import |
| `ca_held` | `held` | none |
| `ca_held_key_skipped` | `held` | none: the key the row carries is left to the CA's key import |
| `same_name` | `held` | `refid` of the record imported before from OPNsense under this name |
| `completion_warning` | `note` | `target`, `reason`: a warning on the completed CA |
| `cross_compromised` | `note` | `target`, `reason`: a certificate of a compromised key, attached to the CA to be revoked |
| `cross_key_unavailable` | `note` | `target`: the counterpart CA is offline, HSM-bound or awaiting its certificate |
| `cross_key_unreadable` | `note` | `target` |
| `cross_key_weak` | `note` | `target`, `reason` |
| `cross_key_conflict` | `note` | `target`: the CA already has another key |
| `cross_key_mismatch` | `note` | `target`: the key does not match the certificate |

For a caller holding `write:cas`, the connection test marks each CA row the import would not create: `status` `completes`, with `target` the name of the CA waiting for it, or `held`, with `target` the name of the CA held. A row without `status` is in neither case: the import may create it, attach it as a cross-certificate, or refuse it (same name as a CA imported before from OPNsense, weak key, unreadable certificate). `completes` is a forecast: the import still refuses the row when its key does not match its certificate or is too weak, when the waiting CA holds no key and the row carries none, or when it is offline.

The OPNsense test follows the [connection test](#connection-tests) contract: a timeout, a TLS failure, an unreachable host and refused API credentials have `details.reason` `timeout`, `tls`, `unreachable` and `auth` (it answered `408` or `503` before).

---

## Certificate Tools

### Check SSL/TLS
```http
POST /api/v2/tools/check-ssl
Content-Type: application/json

{
  "hostname": "example.com",
  "port": 443,
  "protocol": "auto"
}
```
Permission `admin:system`, as the discovery scans. The name is resolved once and the connection goes to the addresses checked: cloud metadata, loopback, unspecified, link-local and multicast addresses answer `403`, a port outside 1 to 65535 `400`. A host named in `SSRF_ALLOWED_DOMAINS` may be loopback or link-local, never cloud metadata. `503` means the host was not checked, too many earlier name resolutions still running on the server: send it again a moment later, as the interface does for a list.

`protocol` says what is spoken before the TLS handshake: `auto` (the default) uses STARTTLS on ports 25 and 587 (SMTP, RFC 3207), 143 (IMAP, RFC 3501), 110 (POP3, RFC 2595), 389 (LDAP, RFC 4511) and 21 (FTP, RFC 4217) and direct TLS on any other port; `tls`, `smtp`, `imap`, `pop3`, `ldap` or `ftp` forces one, whatever the port. Another value answers `400`. The STARTTLS exchange sends no credentials and no command past STARTTLS, and shares the 15 seconds the check has per host with the name resolution, the connection and the handshake. A server that does not offer STARTTLS, or refuses it, answers `400` with a message naming the protocol, such as `the server does not offer STARTTLS on SMTP` or `the server refused STARTTLS on SMTP (454)`.

The answer describes the server certificate (subject, issuer, validity, key, SANs, fingerprints, `tls_version`, `cipher`, `hostname_match`, `issues`) and adds:

- `protocol`: the protocol used, `tls` for direct TLS or the STARTTLS one.

- `pem`: the server certificate in PEM.
- `chain`: every certificate the server presented, read on the same connection, the server certificate first, then each one whose subject is the previous one's issuer, then any other presented in the order sent. The server's order is not trusted and the chain is not verified. Each entry has `pem`, `subject`, `issuer`, `serial_number`, `not_valid_before`, `not_valid_after`, `status`, `days_until_expiry`, `is_ca`, `self_signed`, `fingerprints` `presented_index`, its position in what the server sent (0 for the server certificate), and `on_path`, true for the server certificate and the certificates of its issuance path (whole names compared), false for the others. The server certificate's entry also has `completes_pending_request`, as the [decoder](#decode-certificate) says it.

The interface saves this answer without a new connection: the download is built in the browser, and the import goes through `POST /api/v2/certificates/import` (`import_key=false`, `update_existing=false`) and `POST /api/v2/truststore` for the CA certificates of the chain, with their permissions. A `409` that means the certificate is already stored (on `/api/v2/certificates/import`, `/api/v2/cas/import` and the trust store routes) carries `details.code` `already_stored`; the other conflicts of an import (several stored records match, a CA changed during the import) carry none or another code, `later_certificate_held` when the CA already holds another certificate of the same key whose notBefore is later or the same (#504).

### Decode CSR
```http
POST /api/v2/tools/decode-csr
Content-Type: application/json

{
  "pem": "-----BEGIN CERTIFICATE REQUEST-----\n..."
}
```

### Decode Certificate
```http
POST /api/v2/tools/decode-cert
Content-Type: application/json

{
  "pem": "-----BEGIN CERTIFICATE-----\n..."
}
```
`pem` is a PEM (every `CERTIFICATE` block is read, other blocks are skipped), a PKCS#7 bundle, or `BASE64:` followed by a DER certificate, a PKCS#7 or a PKCS#12 opened without a password. At most 32 distinct certificates are read (a repeated one counts once); more answer `400`.

The answer describes the subject, the certificate that issues none of the others (by name, the first given when several or none qualify), with the fields of the checker's certificate and:

- `pem`: the subject in PEM; `self_signed`; `presented_index`, its position in what was given; `on_path`, always true.
- `input_format`: `pem`, `der`, `pkcs7` or `pkcs12`. A PKCS#12's key is never returned.
- `certificate_count`: the number of distinct certificates read.
- `unread_blocks`: the positions (from 1) of the PEM `CERTIFICATE` and `X509 CERTIFICATE` blocks that could not be read, a cut-off one included; the others are decoded. Empty when every block was read; nothing readable at all still answers `400`. A block with no `END` line after it ends the reading, and more than 32 blocks, readable or not, answer `400`.
- `completes_pending_request`: true when the subject is a CA certificate whose import would complete a request waiting in UCM and take its key; said only to an account holding `write:cas`, false otherwise.
- `chain`, only when more than one was read: the other certificates, first the subject's issuance path (each one's subject is the previous one's issuer, whole names compared, a CA certificate chosen over a non-CA of the same name), then the rest in the order given. Each entry has every field of the subject (extensions, key, fingerprints) and `pem`, `self_signed`, `presented_index` and `on_path` as in the [SSL checker](#check-ssltls). The chain is not verified.

The interface saves this answer as it saves the checker's: the download is built in the browser (the chain only offered when more than one certificate was read), and the import sends the subject alone to `POST /api/v2/certificates/import`, which stores a CA certificate among the CAs, without a key unless it completes a request waiting in UCM, whose key it then takes, and asks `write:cas` for it; the CA certificates of the path go to the trust store when the chain is included.

Both decoders, and the SSL checker, list `extensions.subject_alt_names` as `TYPE:value` strings: `DNS:www.example.com`, `IP:192.0.2.1`, `Email:…`, `URI:…`, `UPN:…`, and for the rarer types `DirName:commonName=…, organizationName=…`, `RegisteredID:<OID>`, `OtherName(<OID>):<UTF-8 value, else hex>` and `Unknown:<description>`. The type is always what comes before the first colon.

The certificate decoder and the SSL checker give the authority key identifier in `extensions.authority_key_identifier` (the key identifier) and, when the certificate carries them, `authority_cert_issuer` (a list of the same `TYPE:value` strings, a `DirName` in RFC 4514 form) and `authority_cert_serial_number` (hexadecimal).

### Match Keys
```http
POST /api/v2/tools/match-keys
Content-Type: application/json

{
  "certificate": "-----BEGIN CERTIFICATE-----\n...",
  "private_key": "-----BEGIN PRIVATE KEY-----\n...",
  "csr": "-----BEGIN CERTIFICATE REQUEST-----\n...",
  "password": "optional-key-password"
}
```

At most 1 MB for all the fields together (`413` above). The private key is compared, not checked: whether its primes are prime is not verified.

### Convert Certificate Format
```http
POST /api/v2/tools/convert
Content-Type: application/json

{
  "pem": "-----BEGIN CERTIFICATE-----\n...",
  "input_type": "pem",
  "output_format": "pkcs12",
  "password": "input-password",
  "output_password": "output-password",
  "chain": "-----BEGIN CERTIFICATE-----\n...",
  "private_key": "-----BEGIN PRIVATE KEY-----\n..."
}
```

At most 1 MB for `pem`, `chain` and `private_key` together (`413` above). `password` opens the input (a PKCS#12/PFX file or an encrypted PEM) and the separate `private_key`, and is never logged. `output_password` (the older name `pkcs12_password` is still accepted; two different values answer `400`) protects the OUTPUT: it is required for `pkcs12` and `jks`, and encrypts a private key written as `pem` (PKCS#8, 8 to 256 characters, else `400`). A `der` output that would carry a private key refuses an `output_password` with `400`; with a certificate or a request in `der`, a `pkcs7` output, or a `pem` without a key, it is ignored. A value that is not a string answers `400` whatever the output. The web interface shows the password field as soon as a separate key, an encrypted PEM or a PKCS#12 file is given.

---

## Global Search

### Search All Resources
```http
GET /api/v2/search?q=example.com&limit=20
```

**Query Parameters:**
| Parameter | Type | Description |
|-----------|------|-------------|
| `q` | string | Search query (required) |
| `limit` | integer | Max results per category (default: 5) |

Certificates match on their subject, alternative names (DNS, IP, email, URI, UPN), issuer, display name, serial number and comment.

**Response:**
```json
{
  "data": {
    "certificates": [...],
    "cas": [...],
    "users": [...],
    "templates": [...],
    "acme_accounts": [...],
    "scep_profiles": [...]
  }
}
```

Each entry of `certificates` carries its `status`: `revoked`, else `expired` once its notAfter has
passed, else `valid` (the state of the certificate list, a revoked certificate never `expired`).

`certificates` needs `read:certificates`, `cas` needs `read:cas`, `templates` needs `read:templates`, `users` needs `read:users`, `acme_accounts` (matched on contact and account ID, named by the first contact) needs `read:acme`, and `scep_profiles` (matched on name, URL path and description) needs `read:scep`; without the permission the group is empty.

---

## User Groups

### List Groups
```http
GET /api/v2/groups
GET /api/v2/groups?search=engineering
```

### Create Group
```http
POST /api/v2/groups
Content-Type: application/json

{
  "name": "Engineering",
  "description": "Engineering team",
  "permissions": ["read:certificates", "write:certificates"]
}
```

### Get Group
```http
GET /api/v2/groups/{group_id}
```

### Update Group
```http
PUT /api/v2/groups/{group_id}
Content-Type: application/json

{
  "name": "Engineering",
  "description": "Updated description",
  "permissions": ["read:*", "write:certificates"]
}
```

### Delete Group
```http
DELETE /api/v2/groups/{group_id}
```

`409` while the group approves the requests of a policy; `details.policies` names these policies.

### List Group Members
```http
GET /api/v2/groups/{group_id}/members
```

### Add Member to Group
```http
POST /api/v2/groups/{group_id}/members
Content-Type: application/json

{
  "user_id": 5,
  "role": "member"
}
```

### Remove Member from Group
```http
DELETE /api/v2/groups/{group_id}/members/{user_id}
```

### Group Statistics
```http
GET /api/v2/groups/stats
```

---

## Smart Import

### Analyze Content
```http
POST /api/v2/import/analyze
Content-Type: application/json

{
  "content": "-----BEGIN CERTIFICATE-----\n...",
  "password": "optional-password"
}
```

**Response:**
```json
{
  "data": {
    "type": "certificate",
    "format": "pem",
    "details": { ... }
  }
}
```

It needs `write:certificates`, as the import does. One import holds at most 1000 private keys and 5000 objects, those inside a PKCS#7 or PKCS#12 included (413 above). Its RSA keys are limited by what checking them costs: one RSA-8192, 16 RSA-4096, about 37 RSA-3072 or 128 RSA-2048 (413 above); a larger key is refused. The analysis applies the same limits, but only the import checks that the primes of an RSA key are prime. Chains that would hold more than 64 MB of PEM, a CA counted in each of its chains, are refused with 413. So is an import of more than 3,000 certificates, counted once per CA of their issuer's name after the first, a CA counted 8 times. A PKCS#12 with a key derivation of more than 2,000,000 iterations, or whose derivations add up to more than 4,000,000, is not opened, and its entry says so. All the derivations of one request share about 2 seconds, counted beforehand, and what comes after is not opened: in one PKCS#12, two layers of 1,000,000 iterations open when its MAC has at most 2,000,000 iterations (AES, SHA-256) or 200,000 (3DES, SHA-1).

Also refused with 413: a PKCS#12 of more than 1,000 containers and bags (5,000 in one import), a certificate or a request over 128 KB, and public keys that would take too long to verify with (more than 625 RSA-16384, 2,600 brainpoolP512 or 3,900 DSA-3072, fewer RSA keys with a large exponent).

On every route that takes a private key, a DH key, a key over 16 KB and a key with a number larger than its size allows are refused (400; an entry with an `error` here). An RSA key with a public exponent over 256 bits (FIPS 186-5, section 5.1) or a DSA key over 3072 bits (FIPS 186-4, section 4.2) verifies no signature.

With `"include_pem": true` each `certificate` object of `data.objects` also carries its `pem`, and each `private_key` object its unencrypted PKCS#8 `pem` once the password opened it (a key still sealed has none). Without it no object has a `pem`.

`content` is one string: PEM text, or a DER value in base64 without a header line; any other JSON type is refused with 400. Instead of `content`, both routes take `parts`, one entry per file read one after the other: `[{"name": "root.pem", "content": "…"}, {"name": null, "content": "…"}]` (1 to 1000 parts, each `content` a non-empty string, a name of at most 255 characters or `null`, 5 MB in all); a request with both `content` and `parts` is refused with 400. Text around a PEM block is ignored, as OpenSSL ignores it. `X509 CERTIFICATE` and `X.509 CERTIFICATE` are read as `CERTIFICATE` under the backwards-compatibility exception of RFC 7468 section 5.1, with a warning per block (`"root.pem, block 1 (X509 CERTIFICATE) read as CERTIFICATE for backwards compatibility"`), `TRUSTED CERTIFICATE` as its certificate alone (UCM keeps no per-usage trust settings: settings that reject a use or do not decode give a warning naming the block and its subject, the others one warning for the whole request, and the alias is never repeated), a certificate block whose `END` label is not its `BEGIN` label is an error, and a key encrypted under `Proc-Type`/`DEK-Info` headers is opened with the password. A PKCS#12 sent without a password is reported as `the PKCS#12 needs its password`. A block or a file that gives no object is an entry of `validation.errors`, `"root.pem, block 2 (CERTIFICATE) could not be read"` or, without a name, `"Block 2 (CERTIFICATE) could not be read"`, followed by the reason when one is known. A certificate that is not DER (RFC 5280 section 4.1) names its defect: `"…could not be read: not DER: the attributes of a multi-valued RDN in its issuer are not in DER order (X.690 11.6); the tool that made it must be fixed or the certificate regenerated"`, or `"not DER: <kind> at <field>"` for another rule DER adds to BER (`invalid length at subjectPublicKeyInfo`), `"not DER: <kind>"` when no field is named (`extra data`); the certificate, CA and trust store imports and the certificate installation of an external CA (`POST /api/v2/cas/<id>/certificate`) refuse it with 400 and `"The certificate cannot be imported: not DER: …"`. A `CERTIFICATE` block that holds another structure, an element missing or of another type, reads `"not a certificate: <kind> at <field>"` or `"not a certificate: <kind>"` (`not a certificate: unexpected tag at tbsCertificate` for a key); the certificate, CA, trust store and external CA routes refuse such a block with 400 and `"The certificate cannot be imported: not a certificate: …"`; DER outside such a block that is another object (a CRL, a public key) keeps the general reason. A constructed string (X.690 10.2) reads `"not DER: constructed string at <field>"`. A block of a type the import does not read (`PUBLIC KEY`, `EC PARAMETERS`) is one of `validation.warnings`. The execution lists both among its `warnings`.

A part may carry an archive instead of a `content` (both together are refused with 400): `[{"name": "backup.zip", "archive": "<base64>"}, {"name": "root.pem", "content": "…"}]`. ZIP (stored or deflated entries), TAR and TAR.GZ are read, told apart by their content and not by their name, in memory. Each file named `.pem`, `.crt`, `.cer`, `.key`, `.csr`, `.p7b`, `.p7c`, `.der`, `.p12` or `.pfx` becomes a part of its own named `backup.zip/folder/file.pem` (control characters replaced, `..` and leading `/` dropped, cut in its middle past 255 characters), then read as any other part. `__MACOSX`, `.DS_Store`, `Thumbs.db`, `._*` and folders are ignored; another file, a link or a device (a document that is a ZIP, such as a `.docx` or a `.jar`, included) is one of `validation.warnings` (100 named per archive, the others counted; the same for the errors), and a file of those extensions that holds none of the formats read is one of `validation.errors`.

Refused with 400 and the reason, nothing being imported: an archive that is not valid base64, damaged, truncated, of another format (RAR, 7z, bzip2, xz), with oversized headers (more than 8 KB for one TAR extension header, more than 100 digits in a row in a PAX header, 2 KB for the global headers of a TAR, 4 KB for the extra field of a ZIP entry) or with nothing to import, in which case the message names the first files that could not be read; an entry that is encrypted (the import passwords are not tried on it), that uses another compression method, or that is itself an archive under the extension of one (`.zip`, `.tar`, `.tgz`, `.gz`, `.7z`, `.rar`, `.bz2`, `.xz`) or of a file the import reads. Refused with 413, on the bytes actually unpacked: more than 5 MB of files read, the other parts included (a binary file counts as its base64, another one for no less than its size on disk), more than 5 MB of archives as sent, more than 20 MB for the unpacked TAR.GZ archives, files left out included, more than 5000 entries, folders and ignored files included, more than 2000 gzip members, or more than 1000 files read.

### Execute Import
```http
POST /api/v2/import/execute
Content-Type: application/json

{
  "content": "-----BEGIN CERTIFICATE-----\n...",
  "password": "optional-password",
  "options": { ... }
}
```

`options`: `import_cas`, `import_certs`, `import_csrs`, `import_keys` (each `true` by default),
`skip_duplicates`, `description_prefix`, and `selected_indices`, the positions in the analysis
`objects` list to import (all of them when absent; a position outside the list is refused).
`ca_labels` names and describes the CAs imported: `{"<position>": {"name": "…", "description":
"…"}}`, the same rules as `PATCH /api/v2/cas/{ca_id}`; a CA it leaves out is named by its CN, and
an invalid entry imports nothing. `ca_tag` is the tag given to every CA the import creates, under
the same rules; a CA already held, or completed by the import, keeps its own.
`write:cas` is required only when a CA certificate is among the objects imported.

Both routes also take `file_passwords`, an object or a list of passwords (one per uploaded file,
32 in all with `password`): each is tried in turn on every encrypted key and PKCS#12 bundle.

### List Supported Formats
```http
GET /api/v2/import/formats
```

---

## DNS Providers

### List DNS Providers
```http
GET /api/v2/dns-providers
```

### List Provider Types
```http
GET /api/v2/dns-providers/types
```

### Create DNS Provider
```http
POST /api/v2/dns-providers
Content-Type: application/json

{
  "name": "Cloudflare",
  "provider_type": "cloudflare",
  "credentials": {
    "api_token": "..."
  },
  "is_default": true,
  "enabled": true
}
```

Cloudflare takes `api_token`, or `api_key` together with `email` (400 otherwise, on creation and on update). Alwaysdata takes `api_key`; `account` is optional and, when given, is sent with the token as `<token> account=<name>`.

### Get DNS Provider
```http
GET /api/v2/dns-providers/{provider_id}
```

### Update DNS Provider
```http
PATCH /api/v2/dns-providers/{provider_id}
Content-Type: application/json

{
  "name": "Updated Name",
  "credentials": { "api_token": "new-token" },
  "enabled": true,
  "is_default": false
}
```

Fields left out or blank keep their saved values. Saved credentials this node's database key cannot decrypt are never merged: `credentials` must then hold every required field, and a secret when the provider has one, in one request (400 naming the missing fields otherwise), and the entry replaces them whole, so an optional secret not sent again (INWX `shared_secret`, Cloudflare `api_key`) is no longer saved. A type without credential fields (`manual`, or one this release no longer knows) refuses any such entry, and a `manual` provider never reads its saved credentials.

### Delete DNS Provider
```http
DELETE /api/v2/dns-providers/{provider_id}
```

### Test DNS Provider
```http
POST /api/v2/dns-providers/{provider_id}/test
```

Follows the [connection test](#connection-tests) contract; credentials this node cannot decrypt have `details.reason` `secret_unreadable`.

---

## ACME Client (Let's Encrypt)

UCM can act as an ACME client to obtain certificates from Let's Encrypt and other ACME-compatible CAs. This is distinct from the ACME Server section, which covers UCM acting as its own ACME server.

### Get Client Settings
```http
GET /api/v2/acme/client/settings
```

### Update Client Settings
```http
PATCH /api/v2/acme/client/settings
Content-Type: application/json

{
  "email": "admin@example.com",
  "environment": "production",
  "renewal_enabled": true,
  "renewal_days": 30
}
```

`renewal_days` (1 to 60) applies when the CA suggests no renewal window (ARI). When it is more
than two thirds of a certificate's lifetime, that certificate is renewed in the last third of
its lifetime instead; one of two days or less, 15 hours before its end, and 9 hours after its issue at the earliest.

`proxy_acme_account_id` is the id of the CA account the ACME proxy uses upstream, or `null` for
none; an id no account has answers `404` and changes nothing.

`account_key_type` is the key type of new CA accounts. `account_key_types` (`GET` only) lists those the
server accepts: `RS256`, `ES256`, `ES384`, and `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87` when it has ML-DSA
and FIPS mode allows it.

Fields of the DNS UPDATE (RFC 2136) listener of the ACME proxy:

| Field | Method | Description |
|-------|--------|-------------|
| `dns_update_port` | GET, PATCH | Port of the listener (UDP and TCP). `0` = disabled (default). Otherwise 1024 to 65535, and not the HTTPS port, the HTTP protocol port or the TLS-ALPN-01 port. A change needs a restart. The PATCH response has `restart_required` (`true` only when the new value differs from the port the listener uses now and `UCM_DNS_UPDATE_PORT` is not set) and, when that variable is set, `dns_update_port_env_override: true` |
| `dns_update_port_env` | GET | Value of `UCM_DNS_UPDATE_PORT`, or `null` when it is not set or empty. When set, it wins over `dns_update_port` |
| `dns_update_listening` | GET | `true` when the listener is running now |
| `dns_update_port_effective` | GET | The port the listener uses at the next start: the environment variable when it is set, else `dns_update_port`; `0` when the value is invalid or the listener is off |

```http
PATCH /api/v2/acme/client/settings
Content-Type: application/json

{ "dns_update_port": 8053 }
```

### Upstream ACME directory URLs

The directory URL of an upstream ACME CA is checked the same way by `POST /api/v2/acme/client/accounts`, `POST /api/v2/acme/client/accounts/{account_id}/register`, `POST /api/v2/acme/client/proxy/test-connection` and the `directory_url` and `proxy_upstream_url` fields of `PATCH /api/v2/acme/client/settings`. A refusal is a `400` with `details.reason` and `details.field`:

| `details.reason` | When |
|------------------|------|
| `not_https` | The URL does not start with `https://` (RFC 8555 section 6.1) |
| `loopback_blocked` | The host is or resolves to a loopback or unspecified address while `allow_loopback_upstream` is `false` (the default) |
| `forbidden_target` | The host is or resolves to a cloud metadata endpoint, refused whatever `allow_loopback_upstream` says |
| `unresolvable` | The DNS does not resolve the host (the connection test answers a failed test with `unreachable` instead) |
| `invalid` | The URL has no host, holds a control character, or has a backslash or white space in its authority |

`allow_loopback_upstream` (`PATCH /api/v2/acme/client/settings`, boolean) is read after the rest of the same request is applied: one `PATCH` that turns it on and sets a loopback URL is accepted.

### List Orders
```http
GET /api/v2/acme/client/orders
GET /api/v2/acme/client/orders?status=pending&environment=production
GET /api/v2/acme/client/orders?page=2&per_page=100
```

Newest first, 100 per page at most (`per_page`, default 100); `meta` gives `total`, `page`
and `total_pages`. Orders left `pending` for more than 7 days, whose order at the CA has expired
or whose expiry is unknown, are removed by the renewal task, and so are the orders whose finalization was refused
and that never issued. An order whose request was sent and not refused is kept longer, as the CA may have certified its key:
one a renewal opened goes 30 days after its expiry at the CA (120 days after its creation when the CA gave no expiry), or 30
days later when the CA, read one last time, has the certificate, works on it or does not answer. A first order that holds a
key it sent stays until it is deleted.

An order's `environment` is `staging` or `production` when its CA account uses the Let's
Encrypt staging or production directory URL exactly, and `custom` for any other CA; orders of
the ACME proxy follow the same rule. The `environment` filter takes these three values.

Each order carries `renewal_failures`, `renewal_retry_daily`, `last_error_at` and
`error_message`, and `upstream_revocations_owed`: the replaced certificates whose revocation the
CA has not confirmed yet (with `acme.revoke_on_renewal`). The renewal task sends them again
until the certificate expires, and each failure emits the `acme_order.revocation_failed`
webhook event (`order`, `serial_number`, `error`, `attempts`). Deleting the order abandons them;
its audit entry says how many.

### Get Order Details
```http
GET /api/v2/acme/client/orders/{order_id}
```

The fields of the list, with `csr`: the certificate request sent to the CA, or provided for the order, as `pem` and
`key_type` (`null` on an order finalized before UCM kept it, or not finalized yet). For an order of the ACME proxy it
is the CSR of the ACME client. The list does not carry it, and no answer carries the private key.

`finalize_problem` is the last refusal of the CA at finalize, `null` without one, whichever path sent the request
(the finalize route, the automatic finalization, a renewal, the proxy):

| Field | Description |
|-------|-------------|
| `type` | Problem type the CA answered (RFC 8555 §6.7), such as `urn:ietf:params:acme:error:badCSR` or `urn:ietf:params:acme:error:malformed`; `null` without one |
| `detail` | Detail the CA gave |
| `status` | HTTP status of the answer; `null` when the CA first took the request, then made the order invalid |
| `key_type` | Key type of the CSR sent; `null` when it cannot be read |
| `csr_refused` | `true` when the CA refused the certificate request for certain (`badCSR`, `malformed` or `badPublicKey` in a 4xx answer, with the order still `ready` or made `invalid`). After `badCSR` the request is never sent again. After the two others the automatic renewal sends it again once a day at most |
| `at` | Date of the refusal |

On an order of the ACME proxy, UCM relays the answer of the CA to the ACME client and records it. `csr_refused` then rests
on that answer alone: the order is not read again at the CA. The key is the client's, so `can_change_key` and
`can_send_again` stay `false`, and the client may finalize again: each request it sends goes to the CA.

`can_change_key` says whether [Finalize Order](#finalize-order) or [Renew Order](#renew-order) takes another key now, and
`can_send_again` whether they send the same request again when called without a body (`malformed` and `badPublicKey` only).

`holds_sent_key` is `true` while the order holds a key it sent and the CA has not refused: a certificate may exist for it.
An order whose request was sent and not refused becomes `error`, not `invalid`, when the CA answers
404 for it with an ACME problem. A 404 without one leaves the order as it is.

### Turn Automatic Renewal On or Off
```http
PATCH /api/v2/acme/client/orders/{order_id}
Content-Type: application/json

{
  "renewal_enabled": false
}
```

Takes a JSON boolean only (`400` otherwise). Refused with `409` on a proxy order and on an
order a renewal opened.

### Change the DNS Provider of an Order
```http
PATCH /api/v2/acme/client/orders/{order_id}
Content-Type: application/json

{
  "dns_provider_id": 4
}
```

`dns_provider_id` can be sent alone or with `renewal_enabled`; any other key is refused with
`400`. The next renewal uses the new provider, so a manual DNS-01 order can move to an
automatic provider and back: `null` is manual DNS, as for an order placed without a provider,
and keeps every order check. The checks are those of the request: `404` for an unknown
provider, `400` for a disabled one, for a non-integer id, for an order that is not DNS-01 and
for a provider that cannot validate the order's names in one order; `409` on a proxy order and
on an order a renewal opened, on an order still in progress (`pending`, `ready`, `validating`,
`processing`, or `valid` without its certificate) and on an order whose renewal or finalization
lease is held. The audit entry `acme_order_update` names the old and the new
provider.

### Change the DNS Provider of Several Orders
```http
POST /api/v2/acme/client/orders/bulk/dns-provider
Content-Type: application/json

{
  "ids": [12, 13, 14],
  "dns_provider_id": 4
}
```

Needs `write:acme`. Up to 100 ids (`400` beyond); `dns_provider_id` is required, `null` for
manual DNS; the provider is checked once (`404`, `400`).
Each order is judged and committed on its own, as the other bulk routes do, with the refusals
of the single route. The answer lists `success` (ids moved) and `failed` (`id`, `error`).

### Request Certificate
```http
POST /api/v2/acme/client/request
Content-Type: application/json

{
  "domains": ["example.com", "www.example.com"],
  "email": "admin@example.com",
  "challenge_type": "dns-01",
  "environment": "production",
  "dns_provider_id": 1
}
```

With `dns_provider_id`, UCM creates the TXT records, waits for them and carries the order to its certificate
alone (`auto_polling: true`). Without it, or with a provider of type `manual`, the DNS is manual (`manual_dns:
true`): the order stays `pending` with the records to create in `order.challenges`, and nothing is submitted to
the CA until [Verify Challenge](#verify-challenge) is called, however long it takes and across a restart. An order still
pending after 7 days is removed once it has expired at the CA.

A CSR (`key_source: "csr"`) whose key was [revoked as compromised](#compromised-keys) is refused with `409`
before any order is opened at the CA.

`key_type` sets the certificate key UCM generates: `RSA-2048`, `RSA-4096`, `EC-P256`,
`EC-P384`, `EC-BP256`, `EC-BP384`, or `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87` when this build
has ML-DSA. Without it the `key_type` client setting applies (RSA-2048 when unset); a value
this instance cannot generate answers `400` and is never replaced by another type. FIPS mode
refuses Brainpool, and ML-DSA unless the loaded FIPS module approves it, with `400`, both as `key_type` and as the key of
`source_certificate_id` (`key_source: "reuse"`).

Reusing the key of `source_certificate_id` needs, besides `write:acme`, `read:certificates` and `read:private_keys` on
that certificate's CA: a certificate the caller cannot read answers `400` as one without a stored key, one it reads
without `read:private_keys` on its CA answers `403`.

### Verify Challenge
```http
POST /api/v2/acme/client/orders/{order_id}/verify
Content-Type: application/json

{
  "domain": "example.com",
  "force": false
}
```

Both fields are optional; without `domain`, every name of the order is verified. UCM looks for the TXT record (or the
HTTP-01 file) first: while it is not visible, the answer carries `dns_not_ready` (or `http_not_ready`) with `missing`,
and nothing is submitted; `force: true` skips that check. On an order with manual DNS, once every name is submitted
UCM follows the order and finalizes it: read [Get Order Status](#get-order-status) until `issued`.

### Get Order Status
```http
GET /api/v2/acme/client/orders/{order_id}/status
```

### Finalize Order
```http
POST /api/v2/acme/client/orders/{order_id}/finalize
Content-Type: application/json

{
  "key_type": "EC-P256"
}
```

Needs `write:acme`. The body is optional: without it UCM sends the CSR of the key chosen with the order. A refusal of the
CA answers `400` with its detail, and is written on the order (`error_message`, `finalize_problem`).

When the CA refuses the request (`badCSR`, `malformed` or `badPublicKey`) and still has the order ready, `can_change_key`
is `true` and the body takes another key: `key_type`, or `csr_pem` for an order placed with an external CSR. The same order
is then finalized, without new challenges. Without a body, the same request is sent again after `malformed` or
`badPublicKey`, and answers `400` without asking the CA after `badCSR`. The new key is checked as in [Request Certificate](#request-certificate)
(`400`; `409` for a key revoked as compromised). Outside that case a body with `key_type` or `csr_pem` answers `409`,
with the reason: the CA refused nothing, may have issued a certificate for the key UCM holds, or closed the order. An order placed with the key of a certificate
(`source_certificate_id`) takes a generated key instead.

### Delete Order
```http
DELETE /api/v2/acme/client/orders/{order_id}
```

The audit entry says when the order held a key it sent to the CA (`holds_sent_key`): a certificate issued for that key can
no longer be imported.

### Renew Order
```http
POST /api/v2/acme/client/orders/{order_id}/renew
Content-Type: application/json

{
  "key_type": "EC-P256"
}
```

Needs `write:acme`. The body is optional. When the CA refused the CSR of the last renewal, `can_change_key` is `true` on
the order renewed, which takes `key_type` here (or `csr_pem` for an order placed with an external CSR). Until then, after
`badCSR`, every renewal answers the refusal without asking the CA; after `malformed` or `badPublicKey`, a call without a
body sends the same request again, and the scheduled renewal does so once a day at most. The renewal then finishes the order it
had opened at the CA, or opens one when that one is gone, and later renewals keep the type chosen. Outside that case the
body is refused with `409`, which is not counted as a failure. A CSR of another key is refused with `409` when UCM holds
the key of the certificate renewed.

A failure answers `409` when the renewal is blocked before the CA (account gone, key revoked
as compromised, DNS provider disabled, CSR refused by the CA) and `422` otherwise, with the reason; both are counted
on the order and emit `acme_order.renewal_failed`. The waits and bounds of the automatic renewal do not apply here, with
a session or an API key: the call finishes an order an earlier renewal left at the CA, else opens another at once. `409` also answers while another renewal or
finalization of the order runs, and that one is not counted.

Where a policy requires approval to revoke the certificate, only an administrator revokes it by renewing the
order: for anyone else the replaced certificate is kept, whatever `acme.revoke_on_renewal` says.

### Register ACME Account
```http
POST /api/v2/acme/client/account
Content-Type: application/json

{
  "email": "admin@example.com",
  "environment": "production"
}
```

### DNS UPDATE Keys (RFC 2136)

TSIG keys of the DNS UPDATE listener of the ACME proxy. A key belongs to one proxy account. Optionally it is linked to an EAB credential: it then accepts only values for orders of the ACME account bound to that credential.

```http
GET /api/v2/acme/client/accounts/{account_id}/dns-update-keys
```
Requires `read:acme`. Lists the keys. The response never contains the secret.

```http
POST /api/v2/acme/client/accounts/{account_id}/dns-update-keys
Content-Type: application/json

{
  "name": "proxy1-key.",
  "algorithm": "hmac-sha256",
  "eab_credential_id": 3,
  "notes": "cert-manager, cluster A"
}
```
Requires `write:acme`. All fields are optional: `name` is generated when omitted, `algorithm` is `hmac-sha256` (also `hmac-sha384`, `hmac-sha512`), `notes` has at most 1000 characters. Answers `201`. The response contains the base64 `secret` **once**; UCM stores it encrypted and cannot show it again. A name that exists already gives `409`. An account whose ACME proxy is off also gives `409`: a key of such an account would not work, so turn the proxy on first.

```http
DELETE /api/v2/acme/client/accounts/{account_id}/dns-update-keys/{key_id}
```
Requires `delete:acme`. An active key is revoked at once (answer `200` with the key). A revoked key is deleted (answer `204`).

Each account of `GET /api/v2/acme/client/accounts` has the integer field `dns_update_key_count`: the number of its DNS UPDATE keys of any status. It is `0` for an account without keys. The web interface uses it to show the keys of an account whose ACME proxy is off.

### ACME CA Accounts
Accounts UCM holds with external ACME CAs. Unknown accounts answer `404`.

```http
GET /api/v2/acme/client/accounts
POST /api/v2/acme/client/accounts
Content-Type: application/json

{
  "directory_url": "https://acme.example.com/directory",
  "label": "Production CA",
  "email": "ops@example.com",
  "account_key_algorithm": "ES256",
  "account_key_pem": "...",
  "is_default": false,
  "eab_kid": "...",
  "eab_hmac_key": "..."
}
```
`GET` needs `read:acme`; `POST` needs `write:acme` and answers `201`. Required: `directory_url` (500 characters at most, passing the [upstream ACME directory](#upstream-acme-directory-urls) check), `label` (100 at most, unique: `409`) and `email` (254 at most). `account_key_algorithm` is one of the `account_key_types` of the [client settings](#get-client-settings), `ES256` by default; `account_key_pem` imports an existing RSA, EC or ML-DSA key (64 KB at most, `413` above; an ML-DSA key must carry its seed).

```http
GET /api/v2/acme/client/accounts/{account_id}
PATCH /api/v2/acme/client/accounts/{account_id}
DELETE /api/v2/acme/client/accounts/{account_id}
POST /api/v2/acme/client/accounts/{account_id}/change-key
POST /api/v2/acme/client/accounts/{account_id}/deactivate
POST /api/v2/acme/client/accounts/{account_id}/default
POST /api/v2/acme/client/accounts/{account_id}/register
```
`PATCH` (`write:acme`) updates `label`, `email`, `account_key_algorithm`, `eab_kid`, `eab_hmac_key` and `is_default`. `is_default: true` makes the account the default; `is_default: false` on the default account answers `400` (make another account the default instead). `account_key_algorithm` answers `400` when it differs from the algorithm of the key the account already holds, and is applied only while the account has no key. `DELETE` (`delete:acme`) answers `409` while issued orders still renew through the account, or while it is the account chosen for the ACME proxy (`proxy_acme_account_id` of the [client settings](#update-client-settings)): choose another one, or `null`, first. `deactivate` (`delete:acme`) deactivates the account at the CA (RFC 8555 section 7.3.6), then removes it; it answers `400` for an account that is not registered and `502` when the CA refuses. It answers the same `409`s before the CA is told, also when the orders or the proxy use another entry with the same `account_url`. Any other entry with the same `account_url` loses its registration too. If the proxy is set to use one of these entries while the CA is answering, the account is deactivated but its entries stay, without their registration, and the answer is a `409` that says so. `default` (`write:acme`) makes it the account used when a request names none. `register` (`write:acme`) registers or re-registers it with its CA; optional `email`, `400` without a valid contact, and `400` when its `directory_url` fails the [upstream ACME directory](#upstream-acme-directory-urls) check.

`change-key` (`delete:acme`) replaces the account key at the CA (RFC 8555 section 7.3.5) and answers the account. Optional `account_key_algorithm`: one of the `account_key_types` of the [client settings](#get-client-settings), by default the type of the present key.

| Status | Meaning |
|---|---|
| `400` | The account is not registered, the CA offers no key change, the type is unknown, or FIPS mode refuses the type or the present key |
| `404` | No such account, or it was deleted during the change |
| `409` | Orders of the account await validation (the message counts them), another change is running, or FIPS mode refuses the new key of an unfinished one |
| `502` | The CA refused, and the present key stays (UCM may ask once more, within 25 minutes, before it gives the new one up); or it did not confirm, and UCM finishes the change by itself; or it has no account with either key: UCM keeps both, and `register` finds the account or opens another |

Each account has `key_change_pending`: the type of the new key while the CA has not confirmed it, otherwise `null`. Meanwhile `register` only finds the account the CA has under one of the two keys; it opens another when the CA has none under either, and answers `400` while the CA does not say.

### ACME Client Preflight
```http
POST /api/v2/acme/client/preflight
Content-Type: application/json

{ "domains": ["www.example.com"], "challenge_type": "dns-01", "mode": "full" }
```
Permission `write:acme`. Dry-run of a certificate request; returns a report with `ok` and per-step results. `domains` is required; `challenge_type` defaults to `dns-01`; `mode` is `full` (default) or `validate_only`; optional `email`, `acme_account_id`, `dns_provider_id` (integers), `key_source` (default `generate`), `csr_pem` and `verify_dns`. `key_type` is checked as the certificate request checks it: an unknown type, or one FIPS mode refuses, answers `400` before any step runs.

---

## ACME Domains

### List Domains
```http
GET /api/v2/acme/domains
```

### Get Domain
```http
GET /api/v2/acme/domains/{domain_id}
```

### Create Domain
```http
POST /api/v2/acme/domains
Content-Type: application/json

{
  "domain": "example.com",
  "dns_provider_id": 1,
  "is_wildcard_allowed": true,
  "auto_approve": false
}
```

### Update Domain
```http
PUT /api/v2/acme/domains/{domain_id}
Content-Type: application/json

{
  "dns_provider_id": 2,
  "is_wildcard_allowed": false,
  "auto_approve": true
}
```

### Delete Domain
```http
DELETE /api/v2/acme/domains/{domain_id}
```

### Resolve Domain
```http
GET /api/v2/acme/domains/resolve?domain=example.com
```

### Test Domain DNS
```http
POST /api/v2/acme/domains/test
Content-Type: application/json

{
  "domain": "example.com",
  "dns_provider_id": 1
}
```

Creates and deletes a TXT record. Follows the [connection test](#connection-tests) contract: a record the provider refuses to create fails the test with `details.reason` `record_create_failed`, one it refuses to delete with `record_delete_failed`; both carry the provider's own answer in `details.provider_message`.

### Local Domains
Maps a domain to the local CA that signs for it when UCM answers ACME requests itself.

```http
GET /api/v2/acme/local-domains
POST /api/v2/acme/local-domains
GET /api/v2/acme/local-domains/{domain_id}
PUT /api/v2/acme/local-domains/{domain_id}
DELETE /api/v2/acme/local-domains/{domain_id}
```
Reads need `read:acme`, `POST` and `PUT` `write:acme`, `DELETE` `delete:acme`. `POST` body: `domain` (required, `400` for an invalid name), `issuing_ca_id` (required; `404` unknown, `400` when that CA cannot sign) and optional `auto_approve` (default `false`). `PUT` changes `issuing_ca_id` and `auto_approve`.

`auto_approve`, here and on `/api/v2/acme/domains`, grants an authorization without any challenge, and only while the most specific entry covering the name has it on. Once it is turned off or the entry deleted, such an authorization is `revoked` and its open order `invalid` with an `unauthorized` error, an order held for approval included (RFC 8555 §7.1.6): the client opens a new order and answers a challenge. An authorization proven by a challenge is reused until it expires, whatever the setting.

---

## SSO (LDAP/OAuth2/SAML)

### List SSO Providers (admin)
```http
GET /api/v2/sso/providers
```

### Get SSO Provider (admin)
```http
GET /api/v2/sso/providers/{provider_id}
GET /api/v2/sso/providers/{provider_id}?include_secrets=true
```

### Create SSO Provider (admin)
```http
POST /api/v2/sso/providers
Content-Type: application/json

{
  "name": "corporate-ldap",
  "provider_type": "ldap",
  "display_name": "Corporate LDAP",
  "icon": "ldap",
  "enabled": true,
  "default_role": "viewer",
  "auto_create_users": true,
  "auto_update_users": false
}
```

Additional fields depend on `provider_type` (ldap, oauth2, saml).

The body of a creation and of an update is judged whole (see [Request bodies](#request-bodies)): an unknown field, or a text where a boolean is expected (`"enforce_2fa": "false"`), returns `400` with its name and nothing is saved. The fields of another provider type are accepted and have no effect. `oauth2_scopes` is a list, or a text separated by blanks; `ldap_port` is between 1 and 65535.

`name` is required and must be text that is not blank; a creation or an update with an empty, blank, null or non-text `name` returns `400`.

For an `oauth2` provider, `oauth2_tenants` is the list of Microsoft Entra tenant IDs accepted through a multi-tenant authority (`oauth2_issuer` of `organizations` or `common`): GUIDs, given as a list or as text separated by commas or blanks, saved in lower case without repeats and returned as a list (`[]` when none). A value that is not a GUID (a wildcard, `common`, a name) returns `400`; so do tenants with `id_token_verify` false or without `oauth2_issuer`. An empty list clears them and the provider validates one issuer again. `oauth2_role_tenants` lists, in the same forms, the accepted tenants whose `roles` and `groups` claims the role mapping reads (`[]` by default): a tenant outside `oauth2_tenants` returns `400`, also when an update takes off the list a tenant still in it. When `role_mapping` has rules, a sign-in from an accepted tenant not listed is refused (`sso_unmapped`); without rules, every accepted tenant gets `default_role`. A stored value that does not read as a list is returned as it is.

#### Role mapping

`role_mapping` maps an external group to a UCM role. Each value is either a base role (`admin`, `operator`, `auditor`, `viewer`) or an object naming a base role, a custom role, or both:

```json
{
  "role_mapping": {
    "pki-admins": "admin",
    "pki-auditors": { "role": "auditor", "custom_role": "Certificate Reviewer" },
    "pki-helpdesk": { "custom_role": "Helpdesk" }
  }
}
```

Custom roles are referenced by name. Among the groups a user belongs to, the base role is the most privileged one given; the custom role is the first one, in mapping order, that names one. A custom role never grants the permissions reserved to administrators.

The mapping is checked when the provider is created or updated: an unknown base role, an unknown custom role, a malformed entry, or two keys the provider compares equal (an LDAP provider ignores case, edge spaces and the length of inner space runs) returns `400` and nothing is saved. A key is saved without its edge spaces. For an LDAP provider, `ldap_group_base_dn` sets where the groups are searched: an empty value clears it, a value that is not a DN returns `400`. `ldap_nested_groups` (boolean, default `false`; any other value returns `400`) adds, on Active Directory only, the groups above the user's groups at any depth, searched under the group base, and the primary group to the groups the rules apply to; elsewhere, when role mapping rules or required groups exist, the login is refused as groups unreadable. At login, a value that has become invalid is not trusted: an invalid base role counts as `viewer` and an unknown custom role is ignored.

With `sync_role_on_login` on, each login also updates the custom role, and removes it when no matching group names one, but only if it came from the mapping (`custom_role_source` is `"sso"`). A custom role assigned by hand is never replaced nor removed. System roles cannot be used as the custom role of a mapping. Changes are recorded in the audit log as `role_change`.

The sync never demotes the last active administrator (role `admin`, account active, no other such account): the login succeeds with the admin role kept, a mapped custom role is still applied, and each such login records `role_change_skipped` in the audit log with the provider, the mapped role and the reason `last_active_admin`. The guard lifts by itself once another active administrator exists: create a second administrator so that a rule demoting an administrator applies. An active administrator who cannot sign in (lost password, deleted provider) still counts: the guard does not cover that case.

### Update SSO Provider (admin)
```http
PUT /api/v2/sso/providers/{provider_id}
Content-Type: application/json

{ ... }
```

### Delete SSO Provider (admin)
```http
DELETE /api/v2/sso/providers/{provider_id}
```

### Toggle SSO Provider (admin)
```http
POST /api/v2/sso/providers/{provider_id}/toggle
```

### Test SSO Provider (admin)
```http
POST /api/v2/sso/providers/{provider_id}/test
```

Follows the [connection test](#connection-tests) contract; a success keeps `data.status` `success`. An LDAP bind password this node cannot decrypt has `details.reason` `secret_unreadable` (was a `500`); a SAML provider without a certificate has `not_configured`.

### Test an OIDC or SAML Sign-in (admin)
```http
POST /api/v2/sso/providers/{provider_id}/test-sign-in
GET /api/v2/sso/sign-in-tests/{test_id}
```
- `test-sign-in` (`write:sso`, no body) starts a sign-in test of the saved OIDC or SAML provider, enabled or not, and returns `id`, `url` (the IdP address to open in the browser) and `expires_at` (30 minutes); it sets a cookie that ties the test to this browser. The IdP returns to the login callback (`/api/v2/sso/callback/oauth2` or the ACS URL), which recognises the test by its server-side transaction, runs the login's checks and its account decision, opens no session and changes no account, and redirects to `/sso-test-complete?result=done` (`used`, `expired` or `other_browser` when the return is refused). At the expiry the report and the secrets of the test are erased, but its transaction is kept for 24 hours, so a late return still redirects to `result=expired` (`used` once it returned) and is audited as a failed `sso_sign_in_test`, never as a login. `400` for an LDAP provider or one without an authorization URL and client ID or a SAML SSO URL; `404` for an unknown provider; `503` with `Retry-After` during a cluster maintenance.
- `sign-in-tests/{test_id}` (`write:sso`) returns `state` (`pending`, `running` or `done`), `provider_id`, `protocol`, `expires_at` and, once done, `report`: `verdict` (`accepted` or `refused`), `stage` (`protocol` for a refusal of the IdP's answer, `account` for one of the account decision), `code` (the login page's error code), `reason`, `identity` (`username`, `email`, `fullname`, `external_id`), `groups` (at most 20 values of 64 characters, `groups_more` counts the rest), `group_source`, `candidates` (at most 20 names of received claims or attributes that may carry groups, when none was read), `diagnosis` and `detail` (the audit text of a refusal), `account` (`outcome`: `open`, `create`, `disabled` or `refused`, with `username`, and for `open` whether it `binds_identity`), `role`, `custom_role`, `role_change`, `role_change_skipped` (`last_active_admin` when the sync would demote the last active administrator, with the rule's role in `mapped_role`; `role` stays `admin` and `role_change` `null`), `not_verified` (compatibility mode), `provider_enabled` and `other_enabled_providers` (`id` and `name` of every other enabled provider of the same type, by `id`: empty, since the database holds one provider per type). No token, assertion, authorization code or PKCE verifier is part of it. `404` for a test another account started, an unknown one, or one whose 10 minutes after the return have passed.

### List SSO Sessions (admin)
```http
GET /api/v2/sso/sessions
```

### Get Available SSO Providers (public)
```http
GET /api/v2/sso/available
```

Returns enabled SSO providers for display on the login page. No authentication required.

### Initiate SSO Login (public)
```http
GET /api/v2/sso/login/{provider_type}
```

`provider_type` is `oauth2` or `saml` (one provider per type). Redirects the user to the enabled provider of that type. No authentication required. LDAP signs in through `POST /api/v2/sso/ldap/login`.

### SSO Callback (public)
```http
GET /api/v2/sso/callback/{provider_type}
POST /api/v2/sso/callback/{provider_type}
```

Handles the SSO provider's callback after authentication. POST is used for SAML responses, of 1 MB at most. No authentication required.

### LDAP Login (public)
```http
POST /api/v2/sso/ldap/login
Content-Type: application/json

{
  "username": "jdoe",
  "password": "ldap-password",
  "provider_id": 1
}
```

No authentication required.

### SAML Service Provider and LDAP Mapping
```http
GET /api/v2/sso/saml/sp-info
GET /api/v2/sso/saml/certificates
GET /api/v2/sso/saml/metadata
POST /api/v2/sso/saml/metadata/fetch
POST /api/v2/sso/providers/{provider_id}/test-mapping
```
- `sp-info` (`read:sso`) returns the service provider URLs as UCM computes them, its `metadata_url` and `origin_configured` (whether they rest on a configured origin).
- `certificates` (`read:sso`) lists the valid certificates usable for the SP metadata, the HTTPS certificate included.
- `metadata` is public and returns the SAML 2.0 SP metadata XML to give the IdP.
- `metadata/fetch` (`write:sso`) fetches and parses IdP metadata from `{"metadata_url": "https://..."}` (required; http or https with a hostname, not loopback or a cloud metadata address: `400`); optional `provider_id`, `verify_ssl` (default true) and `ca_bundle` (PEM). Values sent win over the saved provider's `saml_verify_ssl` and `saml_ca_bundle`, which apply for each value left out.
- `test-mapping` (`write:sso`) is a dry run of an LDAP login past the password for `{"username": "..."}` (required), without creating a session: the same entry, groups and verdict as the login. `found: false` when the user filter finds no entry; otherwise `user_dn`, `username`, `email`, `groups`, `groups_readable`, `groups_error` (why the groups could not be read, else `null`), `access_allowed`, `refusal` (`null`, `account_disabled`, `groups_unreadable`, `group_denied`, `unmapped` or `no_default_role`), `resolved_role` and `resolved_custom_role` (`null` when refused), `group_source` (where the groups were read: the group search base, the `memberOf` attribute of the user entry, or not read), `diagnosis` (for `unmapped` and `no_default_role` only, else `null`: the groups read, bounded to 20 values of 64 characters, their source and the remedy, the same text as the audit entry of the login), `role_mapping`, `default_role`, `required_groups`, and `account_checked: false` with a `note`: the password and the UCM account the sign-in would open are not checked. `400` for a provider that is not LDAP or without `username` ("Username is required"); a failed user lookup is a failed [connection test](#connection-tests) (`400`); `404` for an unknown provider. `found: false` is a passed test (`data.success` `true`).

---

## HSM

### List HSM Providers
```http
GET /api/v2/hsm/providers
```

### Create HSM Provider
```http
POST /api/v2/hsm/providers
Content-Type: application/json

{
  "name": "Network HSM",
  "type": "pkcs11",
  "config": {
    "module_path": "/usr/lib/vendor/libpkcs11.so",
    "token_label": "ucm",
    "user_pin": "..."
  },
  "certification": "eucc-high"
}
```

`type` is one of `pkcs11`, `aws-cloudhsm`, `azure-keyvault`, `google-kms` and `openbao`; another value answers `400`.

In HA mode a SoftHSM provider (a PKCS#11 module path or a name that says `softhsm`) answers `409`
with code `ha_mode`, and so does an update that points a provider at SoftHSM (see [HA](HA.md)).

`config.call_timeout` (number of seconds, 1 to 120, 15 when absent) is the time a call to the module may
take, on any provider type; making or listing keys may take four times as long. Another value answers `400`.

`certification` is optional: the certification the operator declares for the hardware
(`cc-eal4+`, `eucc-high`, `fips-140-3-l3`, `fips-140-2-l3` or `other`; `null`, absent or `""` means
not declared). UCM does not verify it. Any other value is a 400. Providers return it as
`certification` (string or `null`). It is read by the `hsm_certifications` policy rule (see the
profile `eu-acm`) and by the preflight check `ca.hsm_certification`; it travels in backups.

### Get HSM Provider
```http
GET /api/v2/hsm/providers/{provider_id}
```

A provider, here and in the list, says whether its module can be used:

| Field | Value |
|-------|-------|
| `suspended` | `true` after the module refused the PIN or the credentials: UCM does not use it until they change or `POST .../retry` succeeds |
| `failure_cause` | `credentials_refused`, `timeout`, `unreachable`, or `null` when nothing is wrong |
| `failing_since` | when that began, or `null` |
| `call_timeout` | the time limit of a call that applies, in seconds |

#### When a module cannot sign

An API request that needs the module answers with the cause, in `details.cause`, and the type
`urn:ucm:problem:hsm`:

| `details.cause` | Status | Meaning |
|-----------------|--------|---------|
| `credentials_refused` | `503` | the module refused the PIN or the credentials in this request: the provider is now suspended. A cloud key service must name them as wrong or expired: a `403` for a missing right is not such a refusal |
| `suspended` | `503` | it refused them before, and was not asked again |
| `timeout` | `503` | it did not answer within `call_timeout`, or a call that had no answer still holds it. When a key was being made, the message says that the module may still make it: sync the keys before you ask again |
| `unreachable` | `503` | the library, the token or the service cannot be reached |
| `busy` | `503` | other calls were using it for the whole wait, one minute or `call_timeout` when that is longer (`call_timeout` alone for work already partly written, such as an approval), or the quota of Google Cloud KMS is exceeded |
| `key_missing` | `409` | the key is no longer in the module. For Google Cloud KMS, the message tells apart a version scheduled for destruction, which can still be restored there, and one the service could not make or import, which never existed |
| `public_key_missing` | `409` | the module holds the key and gives no public key for it: restore it in the module, then sync the keys |
| `symmetric_key` | `409` | the key is symmetric in the module and has no public key: sync the keys |
| `key_disabled` | `409` | Azure Key Vault or Google Cloud KMS keeps the key disabled: enable it, or delete it with the tools of the service, then sync the keys |
| `key_not_ready` | `409` | Google Cloud KMS is still making or importing the key: sync the keys in a moment, then try again. For a key just asked for, choose it as an existing key once synced: its name is taken |
| `key_unread` | `409` | Google Cloud KMS made the new key, or may have, and UCM could not read it: the message names the missing permission when there is one. Sync the keys, then choose it as an existing key |
| `provider_deleted` | `409` | the provider was deleted while a new Google Cloud KMS key was being made: the key stays in the service, delete it there |
| `key_ambiguous` | `409` | UCM knows a Google Cloud KMS key without its version and it has several, none known as the one meant: sync the keys, then use the version you want |
| `signs_otherwise` | `409` | the Google Cloud KMS version signs only with the digest and the padding its algorithm names, and the operation asks for others: the message names them. No signature was asked |
| `wrong_key` | `409` | what the module signed does not verify with the public key of the CA: nothing is issued |

After a call without an answer, UCM waits 30 seconds before the next one, then up to 5 minutes, and answers
`timeout` at once meanwhile. A change of the provider's configuration ends that wait. OCSP answers `tryLater` for the causes that give `503`, and the last CRL stays published.

### Update HSM Provider
```http
PUT /api/v2/hsm/providers/{provider_id}
Content-Type: application/json

{
  "name": "Updated Name",
  "config": { ... },
  "certification": "fips-140-3-l3"
}
```

On update, an absent or `null` `certification` keeps the declared one and `""` clears it.

A new PIN, token, account or address lifts the suspension of the provider. A masked secret (`***`), the same
secret typed again, a new name or another `call_timeout` does not, nor does a default value sent or left out
(`mount_path` `transit`, `tls_skip_verify` `false`, `location` `global`, `use_managed_identity` `false`).

### Delete HSM Provider
```http
DELETE /api/v2/hsm/providers/{provider_id}
```

Deletes the provider and its keys. `409`, naming the authorities, while one of its keys backs an X.509 or SSH CA.

### Test HSM Provider
```http
POST /api/v2/hsm/providers/{provider_id}/test
```

Answers `200` when the test passes; a failed test answers `400` (`urn:ucm:problem:connection-test-failed`) with `data.success` false
and one of the causes above in `details.reason`. A suspended provider is not asked: the reason is `suspended`. A refused PIN suspends it. With the reason `busy` nothing was tested, and the state of the provider stays as it was.

### Retry a Suspended HSM Provider
```http
POST /api/v2/hsm/providers/{provider_id}/retry
```

Permission `write:hsm`. Makes one login attempt with the stored PIN or credentials and answers as the test does. The
module counts the attempt: many lock the PIN or erase their keys after a few refusals. A success lifts the suspension.
Two retries sent together make one attempt.

### Sync HSM Provider
```http
POST /api/v2/hsm/providers/{provider_id}/sync
```

In HA mode, syncing a SoftHSM provider answers `409` with code `ha_mode`: its keys exist on one node only.

In FIPS mode, a sync of an `openbao` provider lists only the Transit keys of an approved type: RSA, ECDSA, AES-GCM, HMAC and
AES-CMAC. Any other type (ChaCha20-Poly1305, XChaCha20-Poly1305, Ed25519, ML-DSA, a type UCM does not know) is left out, as if the
engine no longer held it. The keys of the other providers are all listed, and those FIPS mode refuses do not sign.

A key the token no longer lists is removed, except a key an X.509 or SSH CA holds (counted in `missing_kept`) or any key when the listing reported errors (`listing_errors`); the CA keeps its key and its signing fails until the key is back on the token.

On `google-kms`, each version of a key pair that is enabled is a key of its own, and `key_identifier` ends with
`/cryptoKeyVersions/{n}`. The label is the name of the key, followed by `/{n}` from version 2 on. A symmetric key is one row, without a version. A row an earlier
version of UCM stored without its version keeps its `id` and takes the identifier and the label of its version.

A sync of a `google-kms` provider reads for up to one and a half times `call_timeout`. When the key ring is too large for that,
the answer counts it in `listing_errors` and nothing is removed; the next sync goes on with the keys not read yet, the new ones
first. Raise `call_timeout` to read the ring in one sync.

### List HSM Keys
```http
GET /api/v2/hsm/keys
GET /api/v2/hsm/keys?provider_id=1
GET /api/v2/hsm/keys?unused=true
```

`unused=true` keeps the asymmetric signing keys no X.509 or SSH CA holds, through that key row or another row with the same public key (the same token key under a second provider).
No module is read for this list: a key whose public key UCM has not read yet is listed, then checked when it is used.

### Create HSM Key
```http
POST /api/v2/hsm/providers/{provider_id}/keys
Content-Type: application/json

{
  "label": "ca-signing-key",
  "algorithm": "RSA-2048",
  "purpose": "signing",
  "extractable": false
}
```

`algorithm` also takes `EC-BP256`, `EC-BP384` and `EC-BP512` on a `pkcs11` provider, and
`ML-DSA-44`, `ML-DSA-65` and `ML-DSA-87` on a provider that signs with them: `pkcs11` (a
PKCS#11 3.2 token with the ML-DSA mechanisms), `openbao` (Transit `mldsa-*` keys) and
`google-kms` (`PQ_SIGN_ML_DSA_*` versions, mapped from the KMS API but not tested against the
service). `azure-keyvault` and `aws-cloudhsm` answer `400` for both families, and FIPS mode
refuses ML-DSA on every provider, whatever the loaded FIPS module approves: the provider signs, not the module. An ML-DSA key signs the data itself: no digest applies.
Google Cloud KMS signs at most 64 KiB of data with it, so a larger CRL fails with a message
that says so.

Google Cloud KMS makes a key after it has answered: UCM waits for it, for up to three times `call_timeout` (45 seconds by
default), then answers `409` with the cause `key_not_ready`, or `key_unread` when it cannot read it. The key stays in the
service: sync the keys, then create the CA with its `hsm_key_id`. A second attempt under the same name is refused.

When a CA held for approval asks for a new Google Cloud KMS key, the vote that decides makes the key while the
request is not locked, then locks it and reads it again. If it was rejected, expired, changed or carried out meanwhile, the key is deleted; a
deletion that fails is audited (`hsm_key_deleted`, failed). When the CA cannot be made on the key, `issue_error` says so and the
request stays pending: no later vote takes a key by its name alone, and Google keeps the name of a deleted key. Sync the keys,
reject the request and make it again with that key, or under another key name if the sync does not list it.

In HA mode, a key on a SoftHSM provider answers `409` with code `ha_mode`.

### Get HSM Key
```http
GET /api/v2/hsm/keys/{key_id}
```

### Delete HSM Key
```http
DELETE /api/v2/hsm/keys/{key_id}
```

Destroys the key in the module. `409`, naming the X.509 or SSH CA, while the key backs one, through this key row or another
row of the same token key (a second provider on one token). To remove such a duplicate from UCM, delete its provider: the keys
stay in the module.

`409` too when the module would delete the key of a CA with this one, on the same provider or on another one: Azure Key Vault
and OpenBao delete every version of a name at once, PKCS#11 every object of an identifier. After a rotation,
the new version stays as long as a CA uses the old one. On Google Cloud KMS the version of the key alone is scheduled for
destruction, and the other versions stay; a symmetric key goes with all its versions. When the configurations do not tell whether two providers open the
same module, the answer is `409` as well: delete the key with the tools of the module, then sync the keys.

Once a CA uses an HSM key, the public key is read in the module first. `409` when the module gives none, since UCM cannot tell
the key from the key of a CA, even if UCM read one before. When the module does not answer or refuses to give it, nothing is
deleted. A key the module says is symmetric has no public key and is deleted, unless it would take the key of a CA with it.
When the module no longer holds the key, the row alone is deleted. `409` too when a CA is still being created
on an HSM key after 60 seconds: try again. `409` at every try when the data directory does not support file locks: the message
says so. A refusal for a CA is audited (`hsm_key_deleted`, failed).

### Get Public Key
```http
GET /api/v2/hsm/keys/{key_id}/public
```

### Sign with HSM Key
```http
POST /api/v2/hsm/keys/{key_id}/sign
Content-Type: application/json

{
  "data": "base64-encoded-data",
  "algorithm": "SHA256withRSA"
}
```

In FIPS mode only an RSA key of an even length from 2048 to 16384 bits or an ECDSA P-256/P-384/P-521 key signs: any other key answers `400`
with the `urn:ucm:problem:fips-restricted` problem type, as do certificate issuance and CRL
regeneration for a CA on such a key; its OCSP responder answers `unauthorized`.

A key that backs an X.509 or SSH CA, through this key row or another row of the same token key, answers `409`: it signs
through its CA only, where a CA in the CA/Browser Forum mode checks what it signs first. So does a key whose public key
neither UCM nor the module gives, once a CA uses an HSM key. The refusal is audited.

A signature that does not verify with the public key UCM holds for the key is not returned: `409`, cause `wrong_key`.

### List Provider Types
```http
GET /api/v2/hsm/provider-types
```

### Check Dependencies
```http
GET /api/v2/hsm/dependencies
```

### Install Dependencies
```http
POST /api/v2/hsm/dependencies/install
Content-Type: application/json

{
  "provider": "pkcs11"
}
```

---

## WebAuthn

Credential management for the signed-in user's own security keys. Served under `/api/v2/webauthn/`; there is no `/api/v2/account/webauthn/` prefix. The login-time WebAuthn routes are under [Authentication](#authentication).

### List Credentials
```http
GET /api/v2/webauthn/credentials
```
Any signed-in user, session only. Returns the caller's keys.

### Delete Credential
```http
DELETE /api/v2/webauthn/credentials/{credential_id}
```
Session only. Closes the account's other sessions; `meta.other_sessions_closed` carries the count. `404` when the key is not the caller's; refused when it is the last second factor of an account that requires one.

### Toggle Credential
```http
POST /api/v2/webauthn/credentials/{credential_id}/toggle
Content-Type: application/json

{
  "enabled": true
}
```
Session only. `enabled` defaults to `true`. Disabling the last enabled factor of an account that requires two-factor is refused. Leaving the key as it is changes nothing and closes no session.

### Register - Get Options
```http
POST /api/v2/webauthn/register/options
Content-Type: application/json

{ "password": "..." }
```
Session only. Returns the creation options for the host the request was made to. The body also carries the caller's `password` or, for an account without a local password, the `code` of its authenticator app (see Confirming it is you); without it `403`. Under forced two-factor enrollment, right after the password login, no proof is asked.

### Register - Verify
```http
POST /api/v2/webauthn/register/verify
Content-Type: application/json

{
  "credential": { ... },
  "name": "YubiKey 5"
}
```
Session only. `name` defaults to `Security Key`. `400` when the attestation does not verify. Registering a key closes the account's other sessions.

---

## Webhooks

One webhook subsystem, served under `/api/v2/webhooks`. The old `/api/v2/settings/webhooks` routes no longer exist. Reads need `read:settings`, writes `write:settings`, delete `delete:settings`. Event names are dotted (`certificate.issued`); `events` defaults to `["*"]` (all) and an unknown name answers `400`. A name already in use answers `409`; a URL that targets cloud metadata services or loopback answers `400`.

### List Webhooks
```http
GET /api/v2/webhooks
```

### Get Webhook
```http
GET /api/v2/webhooks/{endpoint_id}
```

### Create Webhook
```http
POST /api/v2/webhooks
Content-Type: application/json

{
  "name": "Slack Notification",
  "url": "https://hooks.slack.com/...",
  "secret": "webhook-secret",
  "events": ["certificate.issued", "certificate.expiring"],
  "ca_filter": "6f1c2b7a9d3e4f50",
  "enabled": true,
  "custom_headers": {
    "X-Custom": "value"
  }
}
```
`name` and `url` are required. `secret` is generated when omitted. Optional `auth_type` is one of `none`, `bearer`, `basic`, `api_key`, `custom`, with `auth_token` and related fields. `ca_filter` limits the webhook to one CA, named by its `refid` or its `id` (stored and returned as the `refid`); `null`, the default, sends every event, and a value that names no CA answers `400`. See [Events and their CA](#events-and-their-ca). `payload_template` (text or `null`, 65,536 characters at most) replaces the body: see [Custom payload](#custom-payload).

### Events and their CA

A webhook with a `ca_filter` receives the events of that CA only. An event tied to no CA, or to a CA UCM does not know, is not sent to it.

| Event | CA it belongs to |
|---|---|
| `certificate.*` | the CA that issued the certificate; none when its issuer is not in UCM |
| `ca.*` | the CA itself, not its parent |
| `deployment.failed` | the CA of the certificate or of the CRL |
| `crl.updated` | the CA of the CRL |
| `csr.submitted` | none while the request names no CA: a CSR created or uploaded waits for the CA that will sign it |
| `csr.approved`, `csr.rejected` | the CA the approval request names, protocols included; the CA to revoke for a CA revocation; otherwise the CA of its certificate |
| `acme_order.renewal_failed`, `acme_order.revocation_failed` | the CA of the order's certificate when that CA is in UCM, which a public CA usually is not |
| `acme.preflight`, `template.*`, `system.update_*` | none |

Discovery and SSH send no webhook event.

### Custom payload

Without a `payload_template`, a delivery carries `{"event": ..., "timestamp": ..., "data": {...}}`. With one, the template is the whole JSON body:

```json
{"title": "UCM: {{event}}", "desp": "{{summary}}", "tags": ["UCM"]}
```

| Variable | Value |
|---|---|
| `{{event}}` | Event name, `certificate.issued`; `test` for a test |
| `{{timestamp}}` | Time of the event, UTC (`2026-12-01T10:00:00.123456Z`) |
| `{{summary}}` | One sentence in English: `Certificate www.example.com was issued` |
| `{{data}}` | The whole `data` object |
| `{{data.certificate.common_name}}` | One field of `data`, by its path; a number is a place in a list (`{{data.domains.0}}`) |

`data` holds, per event:

| Event | Fields of `data` |
|---|---|
| `certificate.*` | `certificate`; also `reason` (revoked), `previous_certificate`, `binding` and `reason` (binding left behind) |
| `certificate.expiring` | `days_left`, and a shorter `certificate`: `id`, `serial_number`, `common_name` (the display name), `subject`, `valid_to`, `days_until_expiry`, `issuer_ca_id` (the refid of the CA), `revoked`; for the [previous version](#previous-versions) of a renewed certificate, also `previous_version_of` (`id`, `name`) and `replaced_at`, as in `certificate.expired` |
| `certificate.auto_renewal_failed` | `certificate`, `error`. Sent when scheduled auto-renewal first fails for a certificate, not on the passes that follow |
| `deployment.failed` | `certificate` (`id`, `refid`, `descr`, `common_name`, `serial_number`) or `ca` for a CRL (`id`, `refid`, `descr`), `target` (`id`, `name`), `delivery_id`, `attempts`, `error`. Sent when a queued delivery fails its last attempt |
| `ca.*` | `ca`; also `days_left` and `threshold_days` (expiring) |
| `csr.submitted` | `csr`, the request as the API reads it |
| `csr.approved`, `csr.rejected` | `csr`, the approval request (`id`, `request_type`, `request_summary.cn`, `.label` and `.names`); also `reason` (rejected) |
| `crl.updated` | `crl` (`id`, `ca_id`, `crl_number`, `is_external`). Sent to the webhooks subscribed to `*`; it cannot be named in `events` |
| `template.*` | `template` |
| `acme.preflight` | `domains`, `ok`, `mode`, `steps` |
| `acme_order.renewal_failed` | `order`, `renewal_failures`, `error`, `retry_daily` |
| `acme_order.revocation_failed` | `order`, `serial_number`, `error`, `attempts` |
| `system.update_*` | `update` (`current_version`, `latest_version`; also `error` and `step` when it failed) |
| `test` | `message`, `endpoint_name`, `test_timestamp` |

`ca.expiring` is sent once at each threshold of `ca_alert_days` (the default ones when they are off) and `ca.expired` once, whether or not the e-mail alerts are on.

For a cross-certificate, `certificate.expiring` and `certificate.expired` carry in `certificate`: `type` (`ca_cross_certificate`), `cross_certificate_id`, `ca_id`, `ca_refid`, `subject`, `issuer`, `serial_number`, `served`, `valid_to`, `days_until_expiry`.

- Without a filter a value is escaped for the inside of a JSON string: write it between quotes. An object or a list is then its JSON text. This is the filter `jsonstr`.
- `{{name|json}}` writes a whole JSON value, without quotes around it: `{"left": {{data.days_left|json}}, "cert": {{data.certificate|json}}}`.
- `{{name|b64}}` writes the value in base64, `{{name|urlencode}}` for the inside of a URL (`%20`, `%26`).
- Variables are for values: one in the name of a field, `{"{{event}}": 1}`, is refused.
- A template uses variables 200 times at most, and a body is 1 MiB at most: past it the delivery fails and its history says so. An event about a certificate of 1,000 names fits twice.
- A field the event does not carry is empty, or `null` with `|json`; it never stops a delivery.
- A template that would not always give valid JSON, that names an unknown variable or filter, or that is over a bound, answers `400` with `details.field` `payload_template`.
- `X-UCM-Signature` covers the bytes sent. The body is built at each attempt, so a retry follows the template as it is then. A template that cannot be rendered fails that delivery with the reason in its history.
- A delivery sent while another write holds the database stays `pending` until the next pass records its outcome, before anything else is sent. The same event is sent again only when an attempt failed, when the scheduler process stopped between the sending and its record, or, in HA mode, when another node took over the scheduled tasks before that record was written: a receiver should accept it twice.
- One sending has 30 seconds in all: name, every address tried, redirects, answer. Past that the attempt fails (`No answer in 30 s`). The status is the answer: the body is not read.
- The template is readable with `read:settings`: keep a key of the receiving service in the authentication of the webhook. The secret, the token and the headers of the webhook are never available to a template.

### Update Webhook
```http
PUT /api/v2/webhooks/{endpoint_id}
Content-Type: application/json

{
  "name": "Updated Name",
  "url": "https://hooks.slack.com/...",
  "events": ["certificate.issued"],
  "enabled": true
}
```
A `payload_template` left out is kept; `null` or an empty text goes back to the UCM body.

### Delete Webhook
```http
DELETE /api/v2/webhooks/{endpoint_id}
```

### Toggle Webhook
```http
POST /api/v2/webhooks/{endpoint_id}/toggle
```

### Test Webhook
```http
POST /api/v2/webhooks/{endpoint_id}/test
```

Sends a test event. Follows the [connection test](#connection-tests) contract; `404` for an unknown endpoint.

### Regenerate Webhook Secret
```http
POST /api/v2/webhooks/{endpoint_id}/regenerate-secret
```

### List Available Events
```http
GET /api/v2/webhooks/events
```
Returns `events` (the accepted names) and a `descriptions` map.

### List Deliveries
```http
GET /api/v2/webhooks/{endpoint_id}/deliveries?status=failed&page=1&per_page=25
```
Delivery history of one endpoint, newest first. `status` is `pending`, `delivered` or `failed`; `per_page` is at most 100. `404` for an unknown endpoint.

The `certificate` of a `certificate.*` event (except `certificate.expiring`, see [Custom payload](#custom-payload)) is the certificate as the API reads it, its `comment` included: a comment written for operators reaches every endpoint subscribed to the event.

### Retry Delivery
```http
POST /api/v2/webhooks/{endpoint_id}/deliveries/{delivery_id}/retry
```
Permission `write:settings`. Re-queues a delivery for immediate redelivery with its attempts reset. `404` when the delivery does not belong to the endpoint.

`certificate.binding_left_behind` is sent once per binding when an EST, SCEP or WSTEP renewal leaves a deploy
binding or the HTTPS binding on the previous certificate, after the renewal's commit: `certificate` is the renewed
certificate, `previous_certificate` `{id, refid, descr}`, `binding` `{type: "deploy", id, target_id, target_name}`
or `{type: "https"}`, and `reason` `successor_without_key`. It also reaches the WebSocket `certificates` room.

---

## Certificate Policies & Approvals

### List Policies
```http
GET /api/v2/policies
```

A policy that requires approval carries `eligible_approvers`: how many users can vote on its requests (see [Create Policy](#create-policy)). Below `min_approvers`, none of its requests can be approved.

### Get Policy
```http
GET /api/v2/policies/{policy_id}
```

### Create Policy
```http
POST /api/v2/policies
Content-Type: application/json

{
  "name": "Production Certificate Policy",
  "description": "Requires approval for production certificates",
  "operations": ["issuance", "renewal", "revocation"],
  "ca_id": 2,
  "template_id": 1,
  "requires_approval": true,
  "approval_group_id": 1,
  "min_approvers": 2,
  "acme_renewal_without_approval": false,
  "notify_on_violation": true,
  "is_active": true,
  "priority": 10,
  "rules": { ... },
  "notification_emails": ["security@example.com"]
}
```

`rules.allowed_key_types` takes registry labels: `RSA-2048`, `RSA-3072`, `RSA-4096`,
`EC-P256`, `EC-P384`, `EC-P521`, `EC-BP256`, `EC-BP384`, `EC-BP512`, `ML-DSA-44`,
`ML-DSA-65` and `ML-DSA-87`. In FIPS mode a rule allowing ML-DSA, Ed25519 or Ed448 is refused
unless the loaded FIPS module approves it, and `GET /api/v2/policies/effective` leaves such a key
type out. `allowed_digests` does not bind an ML-DSA CA,
which signs without a separate digest; use
`allowed_signature_schemes` (`ml_dsa`) for that.

`operations` lists what the policy governs: `issuance` (issue form, Sign CSR, bulk signing and the renewals an operator performs), `renewal` (operator renewals and the renewal scheduler) and `revocation` (certificate, bulk, user certificate and intermediate CA revocations). Without it, the legacy `policy_type` names a single operation; with neither, the policy governs `issuance`.

With `notify_on_violation`, a refusal by the policy's rules or a request held for approval is e-mailed to `notification_emails` (mailbox addresses, checked: `400` otherwise), or when empty to the policy's approvers; the same refusal is reported once per hour.

When a policy requires approval, `POST /certificates/{id}/revoke`, `POST /certificates/bulk/revoke` (under `pending_approval`), `POST /user-certificates/{id}/revoke` and `POST /cas/{id}/revoke` and `POST /cas/{id}/key-certificates/revoke` (held by the policies of the CA itself and of every CA whose CRL will list the revocation) answer `approval_required: true` with the `approval_id` and the `request_type` (`revocation` or `ca_revocation`) instead of revoking; the approval revokes with the stored reason and invalidity date. ACME `revokeCert` answers `403 unauthorized` for such a certificate (it revokes the certificate presented and never its related one), and removing an mTLS enrollment `409` until its certificate is revoked (administrators bypass). A pending request whose requester performs the action directly, or approves a duplicate, is closed as `cancelled`.

`POST /cas` with a parent and `POST /cas/{id}/cross-sign` are issuances of the CA that signs: its issuance policies hold them the same way (`ca_creation`, `cross_signing`), for everyone but an administrator. The CA or the cross-certificate exists once approved, from the options of the request; the key of a new CA is generated at that moment, in software or in the HSM. A policy limited to a CA does not cover the CAs below it.

`acme_renewal_without_approval` (boolean, `false` by default) lets the ACME orders that renew a certificate near its end pass a policy that holds issuance for approval, under the conditions of [ACME renewals without approval](ADMIN_GUIDE.md#acme-renewals-without-approval). It has no effect on a policy without `requires_approval`, without `issuance` among its `operations`, or with `renewal` among them.

`rules` takes these keys, all optional; another key, or a value of another type, answers `400` with the full name (`rules.san_restrictions.max_dns_names`):

| Key | Value |
|---|---|
| `max_validity_days` | whole number, 1 or more, or `null` |
| `max_validity_seconds` | whole number, 60 or more, or `null` |
| `allowed_key_types`, `allowed_digests`, `allowed_signature_schemes` | lists, see above |
| `key_type_horizons`, `key_type_issue_until`, `hsm_certifications` | object: a key type or a certification to a date |
| `tsa_signer_key_types` | list of key types |
| `require_hsm_ca_key`, `pq_standalone` | boolean |
| `san_restrictions` | object: `max_dns_names` (whole number, 1 or more, or `null`) and `dns_pattern` |
| `advisories` | object, the notices that never refuse |

`priority` is a whole number from 0 to 1000000. `required_extensions`, `forbidden_extensions` and `require_approval_for_external`, which never had an effect, are still accepted and dropped.

The scope and the approval fields are checked (`400`, `details.reason` and `details.field`):

| `details.reason` | Refused value |
|---|---|
| `ca_not_found` | `ca_id` that names no CA (`null` is every CA) |
| `template_not_found` | `template_id` that names no template (`null` is every template) |
| `requires_approval_invalid` | `requires_approval` that is not `true` or `false` |
| `acme_renewal_without_approval_invalid` | `acme_renewal_without_approval` that is not `true` or `false` |
| `min_approvers_invalid` | `min_approvers` that is not a whole number from 1 to 10 |
| `approval_group_not_found` | `approval_group_id` that names no group (`null` is no group) |
| `not_enough_approvers` | an active policy requiring approval whose `min_approvers` is above the users who can approve its requests; `details.eligible` and `details.min_approvers` give both numbers |

The users who can approve are the active administrators, and the active holders of `write:approvals` on every CA or, for a policy that names a CA, on that CA; when `approval_group_id` names a group, only its members among the latter. Without a group, every such holder votes. Nobody approves their own request: when the users who can approve are exactly `min_approvers`, the policy is saved and the answer's `warnings` holds `approver_may_be_requester`, since a request made by one of them cannot gather enough votes. The answers of create, update and toggle carry `warnings` (empty when there is none).

### Update Policy
```http
PUT /api/v2/policies/{policy_id}
Content-Type: application/json

{ ... }
```

A field left out of the body keeps its value. `rules`, when sent, replaces the policy's rules as a whole: a rule key left out of it is removed. A rule UCM does not know, saved by an earlier version and sent back unchanged, is dropped by the save; changed, it is refused. A limit saved as text (`"60"`) and sent back unchanged is stored as the number.

The approval fields are checked as on creation, except that a value sent back as stored is not refused, and `not_enough_approvers` applies only when the body changes `requires_approval`, `min_approvers`, `approval_group_id`, `is_active` or `ca_id`: a policy already stored in a state that cannot be approved keeps saving its other fields.

### Delete Policy
```http
DELETE /api/v2/policies/{policy_id}
```

`400` while one of its approval requests is open. The decided ones stay, under the name of the policy.

### Toggle Policy
```http
POST /api/v2/policies/{policy_id}/toggle
```

Turning on a policy that requires approval answers `400` `not_enough_approvers` when fewer users can approve than `min_approvers`; turning a policy off is never refused.

### List Approval Requests
```http
GET /api/v2/approvals
GET /api/v2/approvals?status=pending
```

### Get Approval Request
```http
GET /api/v2/approvals/{request_id}
```

Each request, listed or read, carries `decision_rights`: for `approve` and `reject`, `null` when the signed-in user may take that decision, else the reason the server would refuse it, the first that applies: `no_permission` (the user holds `write:approvals` on no CA), `not_in_scope` (the user holds `write:approvals` on some CAs, not on the request's), `not_in_group` (the policy names an approver group the user is not in; an administrator passes), `already_voted`, `own_request` (approve only: a requester may still reject, to withdraw, their own request), `unreadable` (approve only: what the request asks for cannot be read), or `requester_disabled` (approve only: the account that made the request is disabled; `409` until it is enabled).

In `approvals`, an approval of a pending request that no longer counts carries `void`: `account_deleted`, `account_disabled` (disabled since, even if enabled again), `no_permission` or `not_in_group`. `requester_username`, `policy_name` and the names in `approvals` are those of the time: they stay after the account or the policy is deleted.

`request_summary` names the request from what will be issued, renewed or revoked, never from what the requester claims. `names` lists every name as `TYPE:value` (`CN`, `DNS`, `IP`, `Email`, `URI`, `UPN`, and `DirName`, `RegisteredID` or `OtherName(<oid>)`), the common names first; for a CSR they are those the signature would give. `trigger_names` are those the DNS pattern of the policy covers, empty when it has none. `label` is the short name of the request: its `cn`, one name that brought the policy, and how many more (`bob.sandbox.test, db.prod.test +3`). A request queued before 3.13 has no `trigger_names`. `unreadable` is `true` when the stored request cannot be read whole: `names` and `label` then give what it holds, the other fields are absent, and approving it answers `409`, whoever asks; reject it and have it made again.

Beside its names, `request_summary` gives what else the certificate would be: `template_id` and `template_name`, `key_type` (issue form only, as asked, `null` when the default applies), `organization` and `organizational_unit` (lists), `extra_ekus`, `key_usage`, `custom_extensions` (`oid`, `critical`, `value`), `ocsp_must_staple` and `override_unique_subject`. A character that does not print, or shows nothing, is replaced by U+FFFD.

`request_summary.terms` describes the certificate itself, read from its own issuance run up to the signature: `kind` (`ca` or `leaf`), `cert_type` (`null` when the usages make no usual type), `path_length` and `name_constraints` (`permitted`, `excluded`), `subject` (RFC 4514), `names`, `issuer`, `key_type`, `public_key` (SHA-256 of the key certified, `null` when UCM makes one for each issuance), `signature_algorithm`, `extended_key_usage` (list of `{oid, name, sensitive}`), `key_usage` and `key_usage_as_usual` (`false` when it is not the one of a CA or of the type), `ocsp_nocheck`, `tls_features`, `policies` (`oid`, `name`, `cps`), `crl_distribution_points` and `authority_info_access` when they are not the CA's own, `extensions` (every other one: `oid`, `name`, `critical`, `value` in hexadecimal, cut at 1024 digits and followed by the SHA-256 of the whole), `critical` (the extensions marked critical that usually are not), `validity_seconds`, `not_after`, `no_expiry`, `ends_with_ca` (cut at the end of the CA), `fixed_end` and `fixed_start` (an end and a start date asked for, by an ACME order; `not_before` gives the start, `null` otherwise), `template_name` and `digest`. Key identifiers, SCTs and the CA's own addresses and policies, which UCM puts on every certificate, are not listed. A renewal adds `renewal_changes`, the fields that differ from the certificate it renews (empty: identical), and `related`, the terms of the second certificate of a pair, for a caller who may read it, and the one the request was made with when the pair changed since.

`GET /api/v2/approvals/{id}` reads the terms of a pending request as of now: `terms_changed` lists the fields that differ from those at the time of the request, `terms_error` says why they cannot be told (a template that no longer reads, a CA that cannot sign), `terms` being then `null`. The CAA records a CA in CA/Browser Forum mode looks up are read when the certificate is signed only. A request of an enrolment protocol whose names or SID come from the directory asks it at each reading. The list gives the terms at the time of the request, `null` for one made or decided before 3.14; read alone, a decided one gives those of its certificate. An approved request keeps the terms of its decision, a rejected one those it was made with. `terms` is `null` for a revocation.

A `ca_creation` or `cross_signing` request adds `description` (the name of the CA in UCM), `key_origin` (`generated`: made in software at the approval, `hsm`: in the provider and under the name `hsm` gives, `here`: the certified CA holds its key in UCM, `outside`: it does not, compare `terms.public_key` with its owner) and, for `cross_signing`, `target_ca_id`, the CA certified.

`description` and `target_ca_id` of a `cross_signing` are `null` for a caller who does not hold `read:cas` on the CA certified; its subject is in `terms`.

A `revocation` request lists in `previous_certificates` the previous versions still valid when it was made (`serial_number`, `valid_to`). Its approval revokes the certificate and these, and `certificate.previous_revoked` names them.

`related_certificate` is `null` unless a second certificate, of another CA, is renewed or revoked with the first. It then carries `names`, `trigger_names` and, for a revocation, the `previous_certificates` of that certificate when it has some; `names` is `null` for a caller who does not hold `read:certificates` on that CA, and in the answers to `approve` and `reject`. When both certificates are of the same CA, `names` lists those of both.

**Which policy holds a request.** Each DNS name, a CN that can be a host name included, falls under the first policy requiring approval, by priority, whose DNS pattern covers it (a policy without a pattern covers every name; a wildcard name is covered as soon as it can stand for a covered one, `*.prod.test` by `db.prod.test`). The names are those the certificate will carry: a renewal over EST or WSTEP whose request has no alternative name keeps those of the certificate it renews. Of these policies, the one asking for at least as many votes as each other, from the same approval group (or when the other has no group), governs the request. With `*.sandbox.test` needing one vote and `*.prod.test` two, a request for `bob.sandbox.test` and `db.prod.test` needs two, whichever is the CN.

The other names (e-mail, UPN, IP, URI, a CN in free text that no pattern covers) fall under the first policy without a pattern: it governs when it asks for at least as much as the others, and never causes a refusal for them. `request_summary.trigger_names` lists the names the pattern of the holding policy covers.

When no policy covers the approvals of the others for the DNS names (two approval groups, or one with a group and the other asking for more votes without it), a new request is refused, a policy without a pattern counting like any other. Issuing or signing answers `409` with the problem type `urn:ucm:problem:names-need-separate-approvals` and `details.groups`, a list of `{"policy": "Production", "names": ["db.prod.test"], "more": 0}` (`names`: three at most, `more`: how many others); a bulk action reports the item as failed; a protocol refuses the request for good (EST `403`, ACME `unauthorized` with the order `invalid`, SCEP `badRequest`, WSTEP a sender fault) and gives its client the names to separate, never the policies. Request a separate certificate for the names of each policy, or widen a pattern: `*.example.com` does not cover `example.com`, the pattern `example.com` covers both. An administrator needs no approval.

The template and the CA that scope a policy are found by their id, a JSON number or the same number as a text. A `template_id` that names no template answers `400` (`Template not found`) when issuing, signing, signing in bulk or previewing names. A `dns_pattern` outside ASCII is stored in its A-label form (`*.xn--mnchen-3ya.example`) and covers the names written either way.

A renewal is not refused for this when the certificate it renews, checked by the server (same CA, valid, not revoked nor replaced), has every name asked for already, compared exactly and by type (a wildcard does not stand for its subdomains; DNS names ignore case and the final dot), and every attribute of the subject (organization, units, locality, title, serial number and the others), in any order. The policy asking for the most votes then governs, the first by priority when equal. This holds for a renewal by an operator, in bulk or by the scheduler, EST `simplereenroll`, SCEP, WSTEP, and an ACME order for the same names as the newest certificate of its account from the same CA and profile. EST `simpleenroll` is always a new request, and so is a SCEP PKCSReq validated by Intune, which is how an Intune device renews.

A revocation is never refused for this, whatever the certificate: it is queued under the strictest of the policies that apply, or, when they do not combine, under the one asking for the most votes, the first by priority when equal. This holds for a certificate, in bulk, for a user certificate, both members of a hybrid pair, a CA and a cross-certificate. When a certificate, its template or a policy cannot be read, the revocation is queued under the most demanding of the policies that may apply; when none may, it is performed. An administrator is never held. ACME `revokeCert` (`unauthorized`) and the removal of an mTLS enrollment (`409`) queue nothing: they name the policy that governs.

`request_summary.posed_names` lists every name of the certificate when UCM sets them itself, for an order of [ACME device attestation](#attested-devices) (`CN=...`, `DNS:...`, `email:...`, and `permanent-identifier` when the serial number or UDID goes in the SAN): the CSR then gives its public key alone. It is empty for any other request, whose names are those of the request.

`request_summary.unproven_names` lists the names of an ACME order granted by the auto-approval of their domain (`DNS:...`): no challenge proved that the client controls them. It is empty when every name was proven, and for any other request; the e-mail sent to the approvers says the same.

### Approve Request
```http
POST /api/v2/approvals/{request_id}/approve
Content-Type: application/json

{
  "comment": "Approved for production use",
  "terms_digest": "5e0c..."
}
```

`terms_digest` is the `request_summary.terms.digest` the approver read, optional; send it empty when the terms could not be told (`terms_error`), and nothing is signed if they can be told since. UCM issues these terms or nothing: when the request would now issue others, the answer is `409` with the problem type `urn:ucm:problem:approval-terms-changed` and the differing fields in `details.changes`; read the request again, then send its new digest. Without `terms_digest`, the terms compared are those at the time of the request. Each approval in `approvals` carries the digest it was given on (`terms`); once the terms change, it is marked `outdated`, no longer counts, and its author may approve again. `POST /api/v2/scep/{request_id}/approve` takes `terms_digest` too.

The account and its rights are read again when the vote is recorded: `403` when it was disabled or lost `write:approvals` since
the request began. The same holds for a rejection.

A vote that completes the approvals issues the request. When the issuance is refused, the answer
is `200` with `certificate_issued` `false` and the reason in `issue_error`, the vote not kept and the
request still pending; a refusal of the CA/Browser Forum mode, or of a compromised key (type `urn:ucm:problem:compromised-key`), also carries `issue_refusal`, the problem the
direct route would answer: `{"type": "urn:ucm:problem:cabf-refused", "details": {"br_version",
"violations": [{"section", "code", "message"}]}}`.

### Reject Request
```http
POST /api/v2/approvals/{request_id}/reject
Content-Type: application/json

{
  "comment": "Missing justification"
}
```

### Approval Statistics
```http
GET /api/v2/approvals/stats
```
`read:approvals`. Counts the requests the caller may read: `pending`, `approved`, `rejected`, `expired`, `cancelled` and `total`. `decidable` counts the pending ones it may approve itself: it holds `write:approvals` on their CA, belongs to the approval group when the policy names one (an administrator need not), has not voted yet and is not the requester.

---

## Reports

UCM provides 6 built-in report types, an executive PDF report, and a full report scheduler with email delivery.

Generating or downloading a report needs `read:audit` and `export:audit`. The reports that list or count certificates (every type but `audit_summary`, and the executive PDF) also need `read:certificates`, on every CA or on some: `403` `This report lists certificates: it also requires the read:certificates permission` otherwise. They hold only the certificates the caller reads under `read:certificates` and the CAs it reads under `read:cas`. Scheduled reports are not limited.

**Available Report Types:**

| Type Key | Description |
|----------|-------------|
| `expiring_certificates` | Certificates expiring within N days |
| `revoked_certificates` | Certificates revoked within the period, with revocation date and reason |
| `ca_hierarchy` | CA tree with issued certificate counts |
| `audit_summary` | Audit log activity grouped by action type |
| `compliance_status` | Policy compliance across all certificates |
| `certificate_inventory` | Full certificate inventory with metadata |

### List Report Types
```http
GET /api/v2/reports/types
```

**Response:** `data` is an object keyed by report type, each entry holding `name` and `description`:
```json
{
  "data": {
    "certificate_inventory": {
      "name": "Certificate Inventory",
      "description": "Complete list of all certificates with status"
    },
    "expiring_certificates": {
      "name": "Expiring Certificates",
      "description": "Certificates expiring within specified days"
    },
    "ca_hierarchy": {
      "name": "CA Hierarchy",
      "description": "Certificate Authority structure and statistics"
    },
    "audit_summary": {
      "name": "Audit Summary",
      "description": "Security events and user activity summary"
    },
    "compliance_status": {
      "name": "Compliance Status",
      "description": "Policy compliance and violation summary"
    },
    "revoked_certificates": {
      "name": "Revoked Certificates",
      "description": "Certificates revoked within the period, with date and reason"
    }
  }
}
```

### Generate Report
```http
POST /api/v2/reports/generate
Content-Type: application/json

{
  "report_type": "expiring_certificates",
  "params": {
    "days": 30
  }
}
```

**Parameters:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `report_type` | string | Yes | One of the 6 report type keys |
| `params.days` | integer | No | Look-ahead days for `expiring_certificates`, look-back period for `revoked_certificates` and `audit_summary` (default: 30) |
| `params.reason` | string | No | `revoked_certificates` only: keep one RFC 5280 reason (e.g. `keyCompromise`) |
| `params.format` | string | No | `json` (default) or `csv` |

**Response:**
```json
{
  "data": {
    "report_type": "expiring_certificates",
    "report_name": "Expiring Certificates",
    "generated_at": "2026-01-15T08:00:00Z",
    "parameters": { "days": 30 },
    "format": "json",
    "content": "...",
    "summary": { ... }
  }
}
```

`content` is the report as JSON text, or CSV text with `params.format` `csv`.

### Download Executive PDF
```http
GET /api/v2/reports/executive-pdf
```

Returns a downloadable PDF document containing:
- Cover page with organization name and generation date
- Executive summary with key metrics
- Risk assessment
- Certificate inventory breakdown
- Compliance status
- Lifecycle analysis
- CA infrastructure overview
- Recommendations

**Response:** `application/pdf` binary (Content-Disposition: attachment)

### Get Report Schedules
```http
GET /api/v2/reports/schedule
```

**Response:**
```json
{
  "data": {
    "expiring_certificates": {
      "enabled": true,
      "frequency": "weekly",
      "time": "08:00",
      "day_of_week": 1,
      "day_of_month": 1,
      "recipients": ["admin@example.com"],
      "format": "csv"
    },
    "pdf_compliance": {
      "enabled": false,
      "frequency": "monthly",
      "time": "09:00",
      "day_of_week": 0,
      "day_of_month": 1,
      "recipients": [],
      "format": "pdf"
    }
  }
}
```

### Update Report Schedule
```http
PUT /api/v2/reports/schedule
Content-Type: application/json

{
  "expiring_certificates": {
    "enabled": true,
    "frequency": "weekly",
    "time": "08:00",
    "day_of_week": 1,
    "day_of_month": 1,
    "recipients": ["admin@example.com", "security@example.com"],
    "format": "json"
  }
}
```

The body maps schedule keys to their configuration. Keys are the report type keys, plus `pdf_<template>` for the PDF templates (`pdf_executive`, `pdf_certificate_inventory`, `pdf_compliance`, `pdf_ca_overview`, `pdf_security_audit`). The report is emailed as an attachment in the schedule's format: CSV or JSON for data reports, PDF for templates.

**Schedule Config Fields:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `enabled` | boolean | Yes | Enable or disable the schedule |
| `frequency` | string | Yes | `daily`, `weekly`, or `monthly` |
| `time` | string | Yes | Execution time in `HH:MM` (24-hour format) |
| `day_of_week` | integer | No | For weekly: `0` (Mon) – `6` (Sun) |
| `day_of_month` | integer | No | For monthly: `1` – `28` |
| `recipients` | array | Yes | Email addresses (max 50) |
| `format` | string | No | `csv` (default) or `json`; `pdf`, the default and only value, for the PDF templates |

An invalid entry answers `400` and nothing of the body is saved. For a `format` the report cannot be sent in, `details.allowed_formats` lists those it takes. A schedule saved before 3.13 with such a format is still sent, as CSV (PDF for a template), and `GET` shows the format that is sent.

### Send Test Report
```http
POST /api/v2/reports/send-test
Content-Type: application/json

{
  "report_type": "expiring_certificates",
  "recipient": "admin@example.com"
}
```

Generates the report immediately and sends it to the specified recipient, attached in the schedule's saved format. Use this to verify email delivery and report content before enabling a schedule. An email that could not be sent is a failed [connection test](#connection-tests) (`400`; `details.reason` `not_configured` without an enabled SMTP server).

**Parameters:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `report_type` | string | Yes | A schedule key (report type or `pdf_<template>`) |
| `recipient` | string | Yes | Email address to send the test report to |
| `format` | string | No | A format of this report, as in the schedule: overrides the saved one; another answers `400` |

### Report Downloads and PDF Templates
```http
GET /api/v2/reports/download/{report_type}?format=csv&days=30
GET /api/v2/reports/pdf/templates
POST /api/v2/reports/pdf/generate
```
- `download` needs `read:audit` and `export:audit`. `format` is `csv` (default) or `json`, `days` an integer from 1 to 3650 (default 30); `400` for an unknown `report_type` or invalid value. Returns the report as a download. A CSV text cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return is written with a leading `'`, so a spreadsheet does not run it as a formula.
- `pdf/templates` (`read:audit`) lists the PDF templates and sections.
- `pdf/generate` (`read:audit` and `export:audit`) builds a PDF from `template` (a template name) or an explicit `sections` list; `400` when no valid section results, `500` when PDF generation is not available.

---

## WebSocket

### WebSocket Status
```http
GET /api/v2/websocket/status
```

### List Connected Clients
```http
GET /api/v2/websocket/clients
```

### Broadcast Message
```http
POST /api/v2/websocket/broadcast
Content-Type: application/json

{
  "message": "System maintenance in 10 minutes",
  "alert_type": "warning",
  "severity": "medium"
}
```

### List Event Types
```http
GET /api/v2/websocket/events
```

---

## Health

These endpoints are served at `/api/v2/health` (primary) with backward-compatible aliases at `/api/health` and `/health`. They do not require authentication and are intended for load balancers, monitoring systems, and frontend reconnection detection.

### Basic Health Check
```http
GET /api/v2/health
```

**Response:**
```json
{
  "status": "ok",
  "service": "ucm",
  "version": "2.1.0",
  "started_at": 1707123456.789,
  "websocket": true,
  "fips_active": false,
  "ha": false,
  "node_id": "ucm-1",
  "leader": true
}
```

| Field | Description |
|-------|-------------|
| `status` | Always `"ok"` when the service is running |
| `service` | Service identifier (`"ucm"`) |
| `version` | Current application version |
| `started_at` | Unix timestamp when the service started |
| `websocket` | Indicates whether the WebSocket (Socket.IO) server is initialized and ready to accept connections |
| `fips_active` | `true` when FIPS mode is in force (`UCM_FIPS=1` on an active FIPS provider); versions are only in the authenticated service status |
| `ha` | `true` when the node runs with `UCM_HA` |
| `node_id` | Node identifier (`UCM_NODE_ID`, defaults to the hostname) |
| `leader` | `true` when this node runs the scheduler, `false` when it does not, `null` when unknown |
| `safe_mode`, `safe_mode_reason` | Present only in safe mode |

### Readiness Check
```http
GET /api/v2/health/ready
```

Verifies the application can serve traffic (database, filesystem, Redis when configured). Returns 200 if ready, 503 if not. The response also carries `ha`, `node_id` and `leader` as above. A database that does not answer `SELECT 1` within 5 seconds fails the check; once it failed nothing else is read from the database, so in HA mode `checks.cluster` is an error too and `leader` is `null`.

**Response:**
```json
{
  "status": "ready",
  "checks": {
    "database": { "status": "ok" },
    "filesystem": { "status": "ok" }
  },
  "ha": false,
  "node_id": "ucm-1",
  "leader": true
}
```

In safe mode, `status` is `"safe_mode"`, `reason` gives the cause and `checks` is still reported. The code is 503 with `UCM_HA` or when a check fails, otherwise 200 so a single node keeps serving the safe-mode UI.

### Liveness Check
```http
GET /api/v2/health/live
```

Returns 200 if the application process is alive, regardless of dependency status. Neither the route nor any request hook reads the database for it (nor for the readiness check, apart from its own checks), and neither response carries `Strict-Transport-Security`, whose settings are in the database.

**Response:**
```json
{
  "status": "alive",
  "service": "ucm"
}
```

### Metrics
```http
GET /api/v2/metrics
GET /metrics
```
Prometheus text exposition. Off until a `metrics_token` is configured: without one the route answers `404`. With one, `Authorization: Bearer <token>` is required (`401` otherwise). No session is used.

`ucm_certificates_expiring{days="30"|"7"}` counts the live certificates, neither revoked nor expired, that expire within that many days; a certificate valid 7 days or less is counted only in the last third of its life, as the certificate list counts it expiring.

---

## Protocol and Health Endpoints

These endpoints are not part of the `/api/v2` management API. Clients such as ACME clients, SCEP and EST devices, OCSP and CRL consumers, time-stamp clients and Windows enrollment run them, and each protocol applies its own authentication. The admin access allowlist does not apply to them (see the [Admin guide](ADMIN_GUIDE.md#admin-access-allowlist)). The protocols are described in their own guides; only the paths are listed here. Rate limits: see [Rate Limiting](#rate-limiting).

| Protocol | Paths | Guide |
|----------|-------|-------|
| ACME (RFC 8555) | `/acme/directory`, `/acme/new-nonce`, `/acme/new-account`, `/acme/new-order`, `/acme/new-authz`, `/acme/order/{id}`, `/acme/order/{id}/finalize`, `/acme/authz/{id}`, `/acme/challenge/{id}`, `/acme/cert/{id}`, `/acme/cert/{id}/alt/{variant}`, `/acme/acct/{id}`, `/acme/acct/{id}/orders`, `/acme/key-change`, `/acme/revoke-cert`, `/acme/renewalInfo/{certid}`, `/acme/terms`, `/acme/health`, and `/acme/device/directory`, `/acme/device/new-account` for [attested devices](#attested-devices) | [User guide](USER_GUIDE.md#acme), [admin guide](ADMIN_GUIDE.md#acme-administration) |
| ACME proxy | `/acme/proxy/` and `/acme/proxy/{slug}/` followed by `directory`, `new-nonce`, `new-account`, `new-order`, `order/{id}`, `order/{id}/finalize`, `authz/{id}`, `challenge/{id}`, `cert/{id}`, `acct/{id}`, `acct/{id}/orders`, `key-change`, `revoke-cert`, `renewal-info/{certid}`; the proxy has no terms, health or new-authz route | [Admin guide](ADMIN_GUIDE.md#acme-administration), [proxy clients](integrations/acme-proxy-clients.md) |
| ACME HTTP-01 | `/.well-known/acme-challenge/{token}` | [Admin guide](ADMIN_GUIDE.md#acme-client-http-01-challenges) |
| SCEP | `/scep/pkiclient.exe`, `/scep/{profile_slug}/pkiclient.exe`, `/cgi-bin/pkiclient.exe` | [User guide](USER_GUIDE.md#scep), [admin guide](ADMIN_GUIDE.md#scep-administration), [Intune](integrations/intune-scep.md) |
| EST (RFC 7030) | `/.well-known/est/` and `/.well-known/est/{label}/` followed by `cacerts`, `csrattrs`, `simpleenroll`, `simplereenroll`, `serverkeygen`, `fullcmc` | [User guide](USER_GUIDE.md#est), [admin guide](ADMIN_GUIDE.md#est-administration) |
| OCSP (RFC 6960) | `/ocsp` (POST), `/ocsp/{encoded_request}` (GET) | [User guide](USER_GUIDE.md#crl-and-ocsp), [admin guide](ADMIN_GUIDE.md#ocsp-configuration) |
| CRL distribution | `/cdp/{ca_ref}.crl`, `/cdp/{ca_ref}-delta.crl` | [Admin guide](ADMIN_GUIDE.md#crl-distribution) |
| CA issuers (AIA) | `/ca/{ca_ref}.cer`, `/ca/{ca_ref}.pem`, `/ca/{ca_ref}.p7c`, `/ca/{ca_ref}/cross/{xid}.cer` | [AIA CA Issuers](#aia-ca-issuers) |
| Time stamping (RFC 3161) | `/tsa` (POST) | [Time Stamping (TSA)](#time-stamping-tsa) |
| Windows enrollment (XCEP and WSTEP) | `/ADPolicyProvider_CEP_Kerberos/service.svc`, `/ADPolicyProvider_CEP_UsernamePassword/service.svc`, `/ADPolicyProvider_CEP_Certificate/service.svc`, `/ADCertificateService_CES_Kerberos/service.svc`, `/ADCertificateService_CES_UsernamePassword/service.svc`, `/ADCertificateService_CES_Certificate/service.svc` | [Admin guide](ADMIN_GUIDE.md#windows-autoenrollment-xcepwstep-kerberosspnego), [Windows Enrollment Profiles](#windows-enrollment-profiles) |
| SSH setup | `/ssh/setup/{refid}`, `/ssh/setup/{refid}/public-key`, `/ssh/setup/{refid}/agent` | [SSH Certificates](#ssh-certificates) |
| SSH KRL | `/ssh/krl/{refid}` | [Public KRL](#public-krl) |
| SSH host enrollment and renewal | `/ssh/enroll/{refid}`, `/ssh/renew/{host_refid}/challenge`, `/ssh/renew/{host_refid}` | [SSH Hosts and Enrollment Tokens](#ssh-hosts-and-enrollment-tokens) |

The routes are always served; a protocol turned off in Settings refuses its requests with `503` (ACME, SCEP, EST, TSA, XCEP and WSTEP).

`/ADPolicyProvider_CEP_Certificate/service.svc` authenticates by the TLS client certificate, read before the body: natively when mTLS is on (the certificate's issuer must be the mTLS trusted CA or under it, or a former CA its profile lists), or from a trusted proxy that reports `SSL_CLIENT_VERIFY=SUCCESS`. Only a valid certificate issued through Windows enrollment is served, with the policy of the profile recorded on it; every template then announces `subjectNameFlags` `0x00010009` (the subject and SAN of the certificate renewed) and `enrollmentFlags` `0x40`. A refusal is a SOAP fault `400` (`503` for a profile without issuing CA), audited as `windows_enrollment.refused` when the certificate is stored by UCM.

### Probes
`GET /health`, `/health/ready`, `/health/live` and their `/api/health` and `/api/v2/health` forms are described under [Health](#health). `GET /metrics` and `GET /api/v2/metrics` expose Prometheus metrics, see [Metrics](#metrics). The interactive API description is served at `/api/docs` (`/api/docs/apispec.json`, Swagger 2.0): generated from the route table, it lists every `/api/v2` route with its methods, path parameters and summary; bodies and answers are described here.

---

## HTTP Status Codes

| Code | Description |
|------|-------------|
| 200 | Success |
| 201 | Created |
| 204 | No Content (successful deletion) |
| 400 | Bad Request (invalid parameters) |
| 401 | Unauthorized (not authenticated). A request refused by the authentication check, before the route ran, carries the problem type `urn:ucm:problem:authentication-required` |
| 403 | Forbidden (insufficient permissions) |
| 404 | Not Found |
| 409 | Conflict (resource already exists) |
| 422 | Unprocessable Entity (validation error) |
| 500 | Internal Server Error |
| 503 | Service Unavailable. A write that met another one on SQLite answers with `Retry-After: 5` and the problem type `urn:ucm:problem:database-busy`: the request may be sent again. So does a report or an export during which the database was restored, without that type: nothing of it is sent |

---

## Rate Limiting

Two limiters run in every node, and a request must pass both. A refused request answers `429` with `Retry-After`, `X-RateLimit-Limit` and `X-RateLimit-Remaining` headers, whichever limiter refused it; a refusal by a route limit also carries `X-RateLimit-Reset`.

- **Route limits (flask-limiter).** 200 requests per minute and 2000 per hour per client address on every route without a limit of its own, and per-route limits on sign-in: `POST /api/v2/auth/login/password` 5 per minute, `POST /api/v2/auth/login/webauthn/verify` 5 per minute, `POST /api/v2/sso/ldap/login` 5 per minute, `POST /api/v2/auth/login/2fa`, `/auth/login/2fa/webauthn/options`, `/auth/login/2fa/webauthn/verify`, `/auth/login/mtls` and `/auth/login/webauthn/start` 10 per minute, `POST /api/v2/auth/forgot-password` 3 per hour and `POST /api/v2/auth/reset-password` 5 per hour. The lock-screen routes have the same limits: `POST /api/v2/auth/unlock/password` and `/auth/unlock/webauthn/verify` 5 per minute, `/auth/unlock/2fa`, `/auth/unlock/2fa/webauthn/options`, `/auth/unlock/2fa/webauthn/verify`, `/auth/unlock/certificate` and `/auth/unlock/webauthn/options` 10 per minute.
- **Tiered limiter (API and protocol endpoints).** Rates by path prefix in four tiers (auth, heavy, standard, protocol), each with a requests-per-minute rate and a burst. The defaults are set with `RATE_LIMIT_{AUTH,HEAVY,STANDARD,PROTOCOL}_{RPM,BURST}`; `RATE_LIMIT_ENABLED=false` (or `0`, `no`, `off`, any case) turns off both limiters, this one and the route limits above. Settings > Security, or `PUT /api/v2/system/security/rate-limit`, changes the limit of a path, the switch and the whitelist; the switch acts on this limiter only, never on the route limits, and has no effect while `RATE_LIMIT_ENABLED` turns the limiters off.

Requests from private (RFC 1918), loopback and link-local addresses are exempt from both limiters unless `RATE_LIMIT_TRUST_LAN=false`. Neither limiter counts the interface's own files (build assets, favicon, fonts, Swagger UI files); index.html, the guide pages, the API and the protocols are counted. Counters are kept in memory, per node. Behind a proxy, set `UCM_BEHIND_PROXY` and `UCM_TRUSTED_PROXIES` so the limits see the client's address. The tier table is in [SECURITY.md](SECURITY.md#4-rate-limiting); the effect of several nodes is in [HA.md](HA.md#rate-limits).

---

## Permissions

| Permission | Description |
|------------|-------------|
| `*` | Full access (admin only) |
| `read:*` | Read access to all resources |
| `read:certificates` | Read certificates |
| `write:certificates` | Create/update certificates |
| `delete:certificates` | Delete/revoke certificates |
| `read:cas` | Read CAs |
| `write:cas` | Create/update CAs |
| `delete:cas` | Delete CAs |
| `read:ssh` | Read SSH certificates |
| `write:ssh` | Sign, import and revoke SSH certificates |
| `delete:ssh` | Delete SSH certificates |
| `read:ssh_cas` | Read SSH CAs, their public keys, KRLs and setup scripts |
| `write:ssh_cas` | Create, import and update SSH CAs |
| `delete:ssh_cas` | Delete SSH CAs |
| `read:users` | Read users |
| `write:users` | Create/update users |
| `delete:users` | Delete users |
| `read:code_signing` | Read code signing profiles and the journal of signatures |
| `write:code_signing` | Manage code signing profiles and their API keys (administrators only) |
| `sign:code_signing` | Sign, with an API key bound to a profile |
| `read:audit` | View audit logs |
| `export:audit` | Generate and download reports, with `read:audit` |
| `delete:audit` | Cleanup audit logs |
| `admin:system` | System administration |

---

## Examples

### cURL with Session Cookie
```bash
# Login and save cookie
# Replace localhost with your server FQDN for remote access
curl -sk -c cookies.txt \
  -X POST https://localhost:8443/api/v2/auth/login/password \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"Your-Admin-Password"}'

# Use cookie for subsequent requests
curl -sk -b cookies.txt https://localhost:8443/api/v2/certificates
```

### Python Example
```python
import requests

# Login
session = requests.Session()
session.verify = False  # For self-signed certs

response = session.post('https://localhost:8443/api/v2/auth/login/password', 
    json={'username': 'admin', 'password': 'Your-Admin-Password'})

# List certificates
certs = session.get('https://localhost:8443/api/v2/certificates')
print(certs.json())
```

### JavaScript Example
```javascript
// Login
const login = await fetch('/api/v2/auth/login/password', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ username: 'admin', password: 'Your-Admin-Password' }),
  credentials: 'include'
});

// List certificates
const certs = await fetch('/api/v2/certificates', {
  credentials: 'include'
});
const data = await certs.json();
```

---

**Coverage**: `backend/tests/test_api_reference_routes.py` checks this file against the application's route table.
