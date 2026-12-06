# UCM Upgrade Guide

This guide covers upgrading UCM to newer versions across different installation methods.

## Table of Contents

- [Docker Upgrade](#docker-upgrade)
- [DEB Package Upgrade](#deb-package-upgrade)
- [RPM Package Upgrade](#rpm-package-upgrade)
- [Source Installation Upgrade](#source-installation-upgrade)
- [Version-Specific Notes](#version-specific-notes)

---

## Docker Upgrade

### Using Docker Compose

```bash
# 1. Backup current data (SQLite's online backup: consistent while UCM runs, WAL included)
docker-compose exec ucm python3 -c "import sqlite3, sys; d = sqlite3.connect(sys.argv[2]); sqlite3.connect(sys.argv[1]).backup(d); d.execute('PRAGMA journal_mode=DELETE')" /opt/ucm/data/ucm.db /opt/ucm/data/backups/manual-backup-$(date +%Y%m%d).db

# 2. Pull new image
docker-compose pull

# 3. Restart containers
docker-compose down
docker-compose up -d

# 4. Check logs
docker-compose logs -f ucm
```

### Manual Docker Commands

```bash
# 1. Stop container
docker stop ucm

# 2. Backup data: the database and, when there is one, its WAL (writes not yet in ucm.db)
docker cp ucm:/opt/ucm/data/ucm.db ./backup-$(date +%Y%m%d).db
docker cp ucm:/opt/ucm/data/ucm.db-wal ./backup-$(date +%Y%m%d).db-wal 2>/dev/null || true

# 3. Remove old container
docker rm ucm

# 4. Pull new image
docker pull neyslim/ultimate-ca-manager:latest

# 5. Start new container
docker run -d \
  --name ucm \
  -p 8443:8443 \
  -v ucm-data:/opt/ucm/data \
  -v ucm-config:/etc/ucm \
  -e UCM_FQDN=ucm.example.com \
  neyslim/ultimate-ca-manager:latest
```

Moving from 2.254 to 3.x: see [Upgrading to v3.0](#upgrading-to-v30) first.

`/etc/ucm` holds `master.key`. If the old container ran without a volume there, copy the key out before `docker rm` (`docker cp ucm:/etc/ucm/master.key ./master.key`) and into the new container afterwards.

### Major versions: tags and consent

Besides the exact version and `latest`, each stable release is tagged with its major version: `3` (and `3-fips`) follows every stable 3.x and never a later major version, `2` (and `2-fips`) the 2.254.N maintenance releases. Release candidates get only their own tag. Pin `3` (or `2` to stay on 2.x) rather than `latest` when images are pulled automatically.

A 3.x image started on a database last started by 2.254 stops before writing anything, exit code 78, until `UCM_ACCEPT_MAJOR_UPGRADE=3` is set: back up the volume (and run `pg_dump` on a PostgreSQL database), set the variable, start again. See *Upgrading to v3.0* below and [docs/installation/docker.md](docs/installation/docker.md#image-tags-and-major-upgrades).

---

## DEB Package Upgrade

### Automatic Upgrade

```bash
# Download new version (replace VERSION, e.g. 2.48)
wget https://github.com/NeySlim/ultimate-ca-manager/releases/latest/download/ucm_VERSION_all.deb

# Install
sudo dpkg -i ucm_VERSION_all.deb

# Fix dependencies if needed
sudo apt-get install -f
```

**What happens during upgrade:**
1. No backup is taken by the package: make one first (below). From 2.254 to 3.0, UCM copies a SQLite database itself at its first start (see Upgrading to v3.0)
2. Service stopped gracefully
3. Files updated
4. Database migrated (if schema changed)
5. Configuration preserved
6. Service restarted

### Manual Backup Before Upgrade

```bash
sudo systemctl stop ucm
sudo cp -p /opt/ucm/data/ucm.db ~/ucm-backup-$(date +%Y%m%d).db
# Writes not yet in ucm.db are in ucm.db-wal: it belongs to the copy when it exists
sudo test ! -e /opt/ucm/data/ucm.db-wal || sudo cp -p /opt/ucm/data/ucm.db-wal ~/ucm-backup-$(date +%Y%m%d).db-wal
sudo cp /etc/ucm/ucm.env ~/ucm-config-backup.env
sudo systemctl start ucm
```

### Rollback

```bash
sudo systemctl stop ucm

# Restore the database from the manual backup taken above, never beside another WAL
sudo rm -f /opt/ucm/data/ucm.db-wal /opt/ucm/data/ucm.db-shm
sudo cp -p ~/ucm-backup-YYYYMMDD.db /opt/ucm/data/ucm.db
sudo test ! -e ~/ucm-backup-YYYYMMDD.db-wal || sudo cp -p ~/ucm-backup-YYYYMMDD.db-wal /opt/ucm/data/ucm.db-wal

# Reinstall previous version
sudo dpkg -i ucm_<previous-version>_all.deb

sudo systemctl start ucm
```

Going back from 3.0 to 2.254, `dpkg` warns that it is downgrading the package and that it cannot delete a few directories 3.0 added: they hold only compiled Python files, and 2.254 starts all the same.

---

## RPM Package Upgrade

### Using DNF/YUM

```bash
# Download new version (replace VERSION, e.g. 2.48)
wget https://github.com/NeySlim/ultimate-ca-manager/releases/latest/download/ucm-VERSION-1.noarch.rpm

# Upgrade
sudo dnf upgrade ./ucm-VERSION-1.noarch.rpm
```

### Manual Backup

```bash
sudo systemctl stop ucm
sudo cp -p /opt/ucm/data/ucm.db ~/ucm-backup-$(date +%Y%m%d).db
# Writes not yet in ucm.db are in ucm.db-wal: it belongs to the copy when it exists
sudo test ! -e /opt/ucm/data/ucm.db-wal || sudo cp -p /opt/ucm/data/ucm.db-wal ~/ucm-backup-$(date +%Y%m%d).db-wal
sudo systemctl start ucm
```

---

## Source Installation Upgrade

### Git-based Installation

```bash
# 1. Stop service
sudo systemctl stop ucm

# 2. Backup database
sudo cp -p /opt/ucm/data/ucm.db ~/ucm-backup-$(date +%Y%m%d).db
# Writes not yet in ucm.db are in ucm.db-wal: it belongs to the copy when it exists
sudo test ! -e /opt/ucm/data/ucm.db-wal || sudo cp -p /opt/ucm/data/ucm.db-wal ~/ucm-backup-$(date +%Y%m%d).db-wal

# 3. Pull updates
cd /opt/ucm
git fetch --tags
git checkout <version-tag>

# 4. Update dependencies
cd backend
pip install -r requirements.txt --upgrade

# 5. Restart service
sudo systemctl start ucm
```

Database migrations run automatically at startup.

---

## Version-Specific Notes

### Upgrading to v3.7

- **An intermediate CA named like its parent is an intermediate.** A CA whose certificate carries exactly its parent's DN but was signed by the parent's key (RFC 5280 self-issued) now appears as an intermediate under its parent, with `type` `intermediate` and `is_root` false in the API, instead of a root. The global search, reports (counts and the CA line of the PDF) and the "CA created" e-mail now decide a root by its signature as `/api/v2/cas` does, so an intermediate imported without its parent in UCM, or a CA still awaiting its signed certificate, counts there as an intermediate, no longer as a root. Nothing to do.
- **No keyAgreement on an RSA certificate.** An RSA key transports keys and cannot agree on them (RFC 3279 §2.3.1): a template, a request or a CSR asking keyAgreement, encipherOnly or decipherOnly for an RSA key now gets a certificate without them, digitalSignature when no other bit is left, and a notice naming the bits removed. Review the templates that ask keyAgreement for RSA keys.
- **A pending certificate request with an invalid `key_usage` is closed when approved.** `POST /api/v2/certificates` now checks `key_usage`; a request queued before the upgrade whose body carried a `key_usage` that is not a list of end-entity key usage names is closed as rejected by the vote that completes its approvals, with the reason in `issue_error`, instead of issuing.

### Upgrading to v3.6

- **Connection tests: one contract.** Every connection test route answers `200` only when the test passed. A failed test answers `400` as a problem of type `urn:ucm:problem:connection-test-failed`, with `data.success` false and `details.reason`. This changes a failed test on HSM providers, DNS providers and `database/test` (was `200`), deploy targets, the ACME proxy and `reports/send-test` (was `502`), the e-mail test (was `500`) and the OPNsense import (was `408` or `503`). Other status changes:
  - An unknown webhook (`POST /api/v2/webhooks/{id}/test`) answers `404` (was `400`), and an unknown Microsoft CA connection tested without a body `404` (was `400`).
  - An SSO LDAP provider whose saved bind password cannot be decrypted answers `400` with `details.reason` `secret_unreadable` (was `500`); a webhook, a saved Microsoft CA, a saved AD connector, an HSM provider, the LDAP mapping test, and the e-mail and report tests (a saved SMTP password) now name that reason.
  - The OPNsense test answers `400` with `details.reason` `auth` when the appliance refuses the key (HTTP `401` or `403`, was `500`), and `400` with `failed` when it answers without its API's JSON (was `500`).
  - The ACME proxy test, the OPNsense test and the OAuth2 test of an SSO provider answer a host the DNS does not resolve with a failed test, `details.reason` `unreachable`, instead of the `about:blank` refusal of cloud metadata and loopback targets; a name that resolves to such an address is still refused.
  - The SSO LDAP test and the LDAP mapping test fail when the directory ends the search with an error (a base DN that does not exist, insufficient rights), naming it; they used to pass, the mapping test with `found` false.
  - The e-mail test refuses an address that is not `name@domain`, and the database test a URL scheme UCM cannot use, with a plain `400` before any attempt (was a failed test).

### Upgrading to v3.5

- **No Windows enrollment policy under a revoked CA.** When the issuing CA of a Windows enrollment profile is revoked, itself or up its chain, `GetPolicies` on `/ADPolicyProvider_CEP_UsernamePassword/service.svc` and `/ADPolicyProvider_CEP_Kerberos/service.svc` answers `503` with a SOAP fault naming that CA, as the Certificate policy URL does, and audits it as `windows_enrollment.refused`; a client that read the policy of such a profile no longer gets it. Move the profile to a valid issuing CA.
- **Cancelling a backup job needs `admin:system`.** `POST /api/v2/system/jobs/<id>/cancel` on a backup job answers `403` to an account or key that holds `write:backups` without `admin:system`; it still starts the backup and reads the job.
- **Helm chart: `REDIS_URL` comes from a Secret.** With `ha.enabled=true` and `redis.url` set, the URL is now stored in the chart Secret and the Deployment references it, instead of carrying it as a plain value; `redis.existingSecret` and `redis.existingSecretKey` (`REDIS_URL`) name your own Secret. The pods restart in a rolling update at `helm upgrade`. If the URL holds a password and accounts could read pods without reading Secrets, change the Redis password. A URL set through `extraEnv` stays in the pod spec.
- **Permissions limited to some CAs, and the built-in role `none`.** The upgrade adds `scoped_permissions` to custom roles and groups, the tables naming the CAs they cover, `ca_id` on approval requests (filled from each request's data) and the system role `No access`. Every role and group stays global until an administrator limits it. A limited read is possible only on an account whose built-in role is `none`, since `viewer` and the others read every CA. Going back to 3.4, or a 3.4 node during a rolling update, ignores the limited permissions: such an account holds less there, never more. An archive written by 3.5 and restored on 3.4 loses them the same way; a 3.4 archive restored on 3.5 restores its roles and groups global as they were. See [Access Control](docs/RBAC.md). For accounts that are not limited, this changes:
  - An approval request for a certificate, a CSR, a renewal or a revocation whose requester no longer holds `write:certificates` on its CA (a role taken back since the request) is closed as rejected at the first approve vote, with the comment `The requester no longer holds write:certificates on this CA`; it used to be carried out.
  - The certificate count of a CA (`certs`, in the CA list and the CA details) and `usage_count` of templates count only the certificates the caller reads: 0 for an account without `read:certificates`.
  - `GET /api/v2/cas?for=<permission>` no longer requires `read:cas`: it lists, to any account, the CAs it holds that permission on, those it does not read with the fields of a picker only, and an action of that permission (issuing, signing, importing) is accepted on them. A `for` value that is not a permission limitable to CAs (`foo:bar`, `read:*`, `read:audit`) answers `400`.
  - `decision_rights` of an approval request reads `no_permission` for an account that holds `write:approvals` on no CA.
  - `POST /api/v2/csrs/bulk/sign` on a CA without its key or certificate answers `400` `CA is not valid for signing`, as signing one request does, instead of `404` `CA not found or not valid for signing`.
- **API keys: a key stops with the key it came from, and reaching another key needs `write:apikeys`.**
  - A call authenticated by an API key that creates a key, or regenerates, renames, revokes or deletes another key of its account, now needs `write:apikeys`; listing the keys or reading another one needs `read:apikeys` (`403` naming the scope). A key still reads, renames, regenerates and revokes itself, and a signed-in session needs neither. Deleting a revoked or expired key (the second `DELETE`, on the account or on `/api/v2/users/{id}/apikeys/{key_id}`) now needs a signed-in session: an API key gets `403`. The built-in roles `operator`, `auditor` and `viewer` hold both, administrators through `*`, and keys holding `write:*`, `read:*` or `*` include them; give them to a custom role or group whose members need such keys. A key's permissions do not change: create the key that needs them again from a session.
  - A key created by an API key descends from it and stops working when that key is revoked, deleted or expires; revoking a key revokes every key that descends from it. An automation that creates a new key with the old one and then revokes the old one now revokes the new key too: rotate a key by regenerating it with itself (`POST /api/v2/account/apikeys/{id}/regenerate` sent with that key), or create the new key from a session.
  - Regenerating a key keeps its row: the answer carries the same `id` and name (no ` (regenerated)` suffix), and the old secret stays as a revoked row of the same name. Regenerated by a session or by another key, the keys it had created are revoked.
  - Keys created by a key before 3.5 have no known parent and stay independent, and a 3.4 node still creates keys without a parent during a rolling update: once every node runs 3.5, review each account's keys (`GET /api/v2/users/{id}/apikeys`) and revoke those you do not know.
  - A key name is now a text of 1 to 100 characters, spaces at its ends dropped (`400` otherwise); the upgrade cuts a longer name, which only SQLite could hold, to 100 characters.
- **A `write:updates` key installs the instance's channel only.** `POST /api/v2/system/updates/install` with that key follows the channel set on the instance (`stable` or `rc`); `include_prereleases`, `include_dev` and `major_upgrade` answer `403` without `admin:system`, so a console that sent `include_prereleases` must have the instance channel set to `rc`, and the next major version is installed from the interface or with an `admin:system` key. On the install, an option that is not a JSON boolean (`"false"`, `1`) answers `400` for every caller; on the update check (`GET /api/v2/system/updates/check`), `include_prereleases` and `include_dev` take `true` or `false` in the query string and any other value answers `400`; and `GET /api/v2/system/updates/whatsnew` needs a signed-in session, not an API key.
- **Database backend: a session, and the password again.** `POST /api/v2/database/test`, `/database/switch` and `/database/migrate` now answer 403 (`This operation requires an interactive session`) to an API key, whatever its scopes; an automation signs in (`POST /api/v2/auth/login`) and calls them with the session cookie. `switch` and `migrate` also need the caller's `password` in the body, or `code`, the authenticator code, for an account without a local password, and answer 403 with `details.reauth` without it; the interface asks for it in the confirmation dialog. An administrator opened by the identity provider alone with no authenticator app (`reauth` `none`) can no longer switch or migrate the database: set up an authenticator app on the account page first, or have an administrator with a local password do it.
- **Email settings and Base URL: a session only.** An API key, whatever its scopes, `*` and `admin:settings` included, can no longer move the SMTP target (`PATCH /api/v2/settings/email` changing the host, port, transport security, authentication method, user name, sender address or OAuth2 client and endpoints: 403 naming the fields), start or complete an OAuth2 consent (`POST /api/v2/settings/email/oauth/authorize-url` and its callback), change or reset the email templates, or change `base_url` (`PATCH /api/v2/settings/general`: 403 naming `base_url`, even from a key holding only `write:settings`, which used to have it dropped). A key still saves the other email fields and the password of the same server, and may send back the `base_url` it read. An automated installation that set these through an API key now sets them in a signed-in session.
- **Reports need `read:certificates`.** The reports that list or count certificates (inventory, expiring, revoked, CA hierarchy, compliance status, and the executive PDF) now require `read:certificates` besides `read:audit` and `export:audit`, and hold only the certificates and CAs the caller reads. A custom audit role without `read:certificates` keeps the audit summary only; give it `read:certificates` to get the others back. Scheduled reports are unchanged.
- **Overview figures follow the permissions.** The overview counters, the work queue and the dashboard cards count only the certificates, CAs, approval requests and key recovery requests the account may read; a figure governed by a permission the account lacks reads 0, where it used to count everything. The work queue lists ACME and SCEP items only to holders of `read:acme` and `read:scep`, and the ACME, SCEP and EST health series need `read:acme`, `read:scep` and `read:est`. In `GET /api/v2/dashboard/system-status`, the OCSP and CDP counts hold only the CAs the account reads (`Enabled` when it reads none of them), and the ACME account and SCEP profile counts show to holders of `read:acme` and `read:scep` only; `GET /api/v2/stats/overview` gives `acme_accounts` to holders of `read:acme` and `active_users` (now the real count, it always read 1) to holders of `read:users`, 0 to others, which includes `viewer`, `auditor` and `operator` for `active_users` and `viewer` for both.
- **Reusing a stored key in the ACME client needs the right to read it.** An order with `key_source` `reuse` and a `source_certificate_id` now requires `read:certificates` and `read:private_keys` on that certificate's CA besides `write:acme`; `write:acme` alone was enough before, which let an `operator` put any stored key into a new certificate.
- **FIPS mode: Kerberos is judged on what its library does.** Besides a `libk5crypto` built on the system OpenSSL, FIPS mode now requires that OpenSSL to be in FIPS mode and to derive the keys of the AES-SHA1 encryption types Active Directory uses; a library that cannot is refused (400 for a Microsoft CA sign-in, 503 on the Kerberos binding of XCEP and WSTEP, blockers `msca.kerberos_outside_fips` and `kerberos.acceptor_outside_fips`). Those keys need KRB5KDF (RFC 3961), outside the approved functions. Where only the `default` provider serves it, as on RHEL with the `FIPS:AD-SUPPORT` subpolicy or with a krb5 rebuilt on OpenSSL, Kerberos keeps working and the readiness check warns under `kerberos.krb5kdf_default_provider`; where the FIPS module serves it without approving it, under `kerberos.krb5kdf_not_approved`. Before the switch, the check warns under `kerberos.krb5kdf_unjudged` that this is judged only in FIPS mode: run it again after the switch.
- **API keys reach only what their scopes name.** Sessions are unchanged. With an API key:
  - `GET /api/v2/account/profile`, `GET` and `PUT /api/v2/account/preferences`, `GET /api/v2/account/sessions`, `POST /api/v2/auth/logout`, `GET /api/v2/mtls/certificates`, `GET /api/v2/mtls/available-certificates`, `GET /api/v2/webauthn/credentials` and `GET /api/v2/websocket/status` answer `403` (`This operation requires an interactive session`), whatever the key's scopes.
  - The overview and dashboard counters (`GET /api/v2/stats/overview`, `/dashboard/stats`, `/dashboard/certificate-trend`, `/dashboard/system-status`) need `read:dashboard`; `GET /api/v2/account/activity` and `/dashboard/activity` need `read:audit`; `GET /api/v2/policies/effective` needs `read:policies`, `write:certificates` or `write:csrs`; the certificate tools (`POST /api/v2/tools/convert`, `/decode-csr`, `/decode-cert`, `/match-keys`) need `read:certificates`, `write:certificates`, `read:csrs` or `write:csrs`. A key without them gets `403` naming the scope: create a key that holds it.
  - `GET /api/v2/auth/verify` answers `authenticated`, `auth_method`, `user_id`, `user` (`id`, `username`, `role`, `custom_role_name`), `role`, `permissions`, `ca_scopes` and `api_key` (`id`, `name`, `expires_at`); the e-mail, full name, `mfa`, `preferences`, session fields, display settings and `csrf_token` are no longer sent to a key.
- **Authenticator app secrets are encrypted with the database key.** The upgrade widens `users.totp_secret` and leaves the secrets as they are. Once no node older than 3.5 runs (at once on a single node, at the end of an HA rolling update), the elected node encrypts every secret still in the clear at the next pass of its task (every 15 minutes), and a secret whose code is accepted is encrypted at that moment; the secrets of new authenticator apps are written encrypted. A `UCM_DB_ENCRYPTION_KEY` that is not a Fernet key (such as the output of `openssl rand -hex 32`) leaves them in the clear, as before. Two consequences:
  - Going back to 3.4 after that refuses every authenticator code, since 3.4 reads the stored value as the secret. Sign in with a recovery code, or have an administrator reset the account's two-factor authentication, then set up the app again.
  - Without `UCM_DB_ENCRYPTION_KEY` the database key is derived from the machine identifier (`/etc/machine-id`). A database moved to another host, restored there from a file copy, or a cloned VM whose identifier was regenerated no longer decrypts the secrets: every authenticator code is refused, where only the integrations failed before. Set `UCM_DB_ENCRYPTION_KEY` before moving the database and re-encrypt with `python -m scripts.rewrap_db_key` (see [Environment Variables](docs/ADMIN_GUIDE.md#environment-variables)); otherwise recovery codes still sign in, and an administrator can reset the second factor. A backup archive is not affected: it carries the secrets under its password and the restore encrypts them with the target's key. After such a move, though, every backup, manual or scheduled, fails as long as one account keeps a secret this key does not open, and its message names the account: reset that account's two-factor authentication, or re-encrypt with `rewrap_db_key` and the former key, then back up again.

### Upgrading to v3.4

- **Deleting a CA closes its pending approval requests.** The requests that would be issued by the CA (certificate, CSR signing, ACME, EST, SCEP and WSTEP) or that would revoke it are closed as rejected, with the comment `CA deleted` and the rejection webhook, in the same transaction as the deletion. A pending certificate request whose CA no longer exists is closed by the first vote instead of failing at each approval. On SQLite the upgrade rebuilds the `certificate_authorities` and `certificate_templates` tables so their ids are never handed out again; it keeps every row.
- **API: UTC times end in `Z`.** The fields below were sent as UTC without zone (`2026-12-01T10:00:00`) and now end in `Z`, as the other times of the API: `requested_at`, `decided_at` and `recovered_at` of key recovery, `approvals[].timestamp` of an approval request (stored votes included), `created_at` and `updated_at` of Windows enrollment profiles and ACME client accounts, `oldest_log`, `newest_log`, `last_cleanup` and `cutoff_date` of the audit retention, `valid_to` of TSA signer candidates and `signer.not_after` of `GET /api/v2/tsa/config`, `ca_cert.not_after`, `crl.last_update` and `crl.next_update` of the Microsoft CA health, the `started_at`, `finished_at`, `current.since` and `failed.at` of the rolling update campaign, `valid_from` and `valid_to` of a certificate issued on approval, `activity[].timestamp` of `GET /api/v2/dashboard/activity` on SQLite, and `started_at` of each challenge state in `challenges` of an ACME proxy order (`GET /api/v2/acme/client/orders`). In the same states, `submitted_at`, `abandoned_at` and `failed_at` were the server's local time without zone: they are now UTC with their `Z`, the stored ones converted. A script that appended a `Z` itself must stop doing so.
- **Webhooks: UTC times end in `Z`.** The `timestamp` of each webhook body and the `test_timestamp` of the test event were UTC without zone (`2026-12-01T10:00:00.123456`) and now end in `Z` (`2026-12-01T10:00:00.123456Z`), deliveries queued before the upgrade included. A receiver that appended a `Z` itself must stop doing so; one that parses the time with Python older than 3.11 `datetime.fromisoformat` must accept the `Z`.
- **Discovery: the reverse DNS resolution answers 202.** `POST /api/v2/discovery/bulk-resolve-dns` now starts a background job and answers `202` with `job` at once, instead of `200` with `updated` and `total` once every name was resolved; a second call while one runs answers `409`. A script reads the counts with `GET /api/v2/discovery/bulk-resolve-dns` once the job's `state` is `succeeded`. The audit line `discovery_bulk_dns` is written when the job ends.
- **Certificate tools: alternative names as `TYPE:value`.** `POST /api/v2/tools/decode-cert`, `/tools/decode-csr` and `/tools/check-ssl` now list `extensions.subject_alt_names` as `DNS:www.example.com`, `IP:192.0.2.1`, `Email:…`, `URI:…`, `UPN:…` (and `DirName:…`, `RegisteredID:…`, `OtherName(<OID>):…` or `Unknown:…` for the rarer types), instead of the Python representation `<DNSName(value='www.example.com')>`: a script that parsed the old strings reads the type before the first colon and the name after it.

### Upgrading to v3.2

- **Browsers: Chrome or Edge 117, Safari 16.6, Firefox 128 or later.** The interface is now built with Tailwind CSS 4, whose styles rely on cascade layers, registered custom properties and `color-mix()`: an older browser shows its pages with a broken layout (Chrome and Edge already needed 117, for CSS subgrid). Update the browser before upgrading.
- **Native installations without a Base URL read the host name at startup.** With no Base URL, `FQDN` or `UCM_FQDN` set, UCM now runs `hostname -f` once when the service starts instead of on every request: after changing the host name, restart the service, or set a Base URL.
- **Installing an update answers 409 when the offered version changed.** `POST /api/v2/system/updates/install` with a `version` in its body (the interface sends the one the operator confirmed) answers 409 when GitHub now offers another version: check again, then install. A call without `version` within the same major version is unchanged.

### Upgrading to v3.1

- **Email settings: the SMTP target needs `admin:settings`.** Host, port, transport security, authentication method, user name, sender address, the OAuth2 client ID and endpoints, and a new OAuth2 consent (`POST /api/v2/settings/email/oauth/authorize-url` and its callback) are now refused (403) to an account holding only `write:settings`, such as an operator or a custom role; that account still saves the other fields and the password of the same server. Changing or resetting the email templates (`PATCH /api/v2/settings/email/template`, `POST …/template/reset`) needs `admin:settings` as well.
- **Email: the SMTP relay's certificate is checked.** With STARTTLS or SSL/TLS, the relay must present a certificate that chains to the system trust store and names the configured host; a relay with a self-signed, expired or mismatched certificate, or reached by an IP address its certificate does not list, now fails with a certificate error. Set the host to a name on the certificate, or add the relay's CA to the system store (`update-ca-certificates` on Debian, `update-ca-trust` on RPM distributions, a derived image for Docker).
- **Passkeys and mTLS enrolment ask for the password.** `POST /api/v2/webauthn/register/options`, `POST /api/v2/mtls/certificates`, `/api/v2/mtls/enroll`, `/api/v2/mtls/enroll-import` and `/api/v2/mtls/assign` now need the caller's `password` in the body (or `code`, the authenticator code, for an account without a local password) and, once the request is otherwise valid, answer 403 without it. The interface asks for it; a script calling these routes must send it. An account opened by its identity provider alone with no authenticator app can no longer add a passkey or certificate from its session: set up the app first.
- **Creating an API key from a session asks for the password.** `POST /api/v2/account/apikeys` and `POST /api/v2/account/apikeys/{id}/regenerate` called with a session cookie now need `password` (or `code` for an account without a local password) in the body and answer 403 without it; a call made with an API key is unchanged.
- **Changing the profile email asks for the password.** `PATCH /api/v2/account/profile` with a new `email` now needs `current_password` for an account with a local password (403 otherwise); the old address receives a notice when email is configured. On one's own account, `PUT /api/v2/users/{id}` with a new `email` needs `current_password` under the same rule, and `POST /api/v2/users/{id}/mtls/certificates` needs `password` (or `code`) as `POST /api/v2/mtls/certificates` does.
- **ACME auto-approved domains and CAA `validationmethods`.** An auto-approved authorization now lists no challenge, since none was performed, and a CAA record carrying `validationmethods` no longer authorizes its issuance (RFC 8657 §4): such an order is refused at finalization. Remove the parameter from the record, or turn auto-approval off for that domain so the client proves control with a listed method.
  An auto-approved wildcard authorization created before 3.1 still carries a valid `dns-01` challenge and passes `validationmethods=dns-01` until it expires, 7 days at most. An authorization validated by several challenges passes only when every method used is listed.
- **ACME CAA lookup reaches the top-level domain.** The CAA search now queries every ancestor of the name up to its top-level label (RFC 8659 §3). Where the resolver cannot answer and lookups time out (closed or split-horizon networks), each identifier waits one more resolver timeout at finalization.
- **ACME proxy connection test needs `write:acme`.** `POST /api/v2/acme/client/proxy/test-connection` answers 403 to an account or API key holding only `read:acme` (the auditor role).
- **SSL Checker needs `admin:system`.** Certificate Tools no longer lists it for other accounts and `POST /api/v2/tools/check-ssl` answers 403 to them; it now also refuses loopback targets, unless the host is named in `SSRF_ALLOWED_DOMAINS`.
- **Docker: the generated session key is kept.** Without `UCM_SECRET_KEY` the image now writes the key it generates to `/etc/ucm/secret.key` (mode 0600, the `ucm` account's) at the first 3.1 start and uses it at every later start, instead of a new one each time. The first 3.1 start still signs the open sessions out. A `UCM_SECRET_KEY` that is set wins and the file is neither read nor written. Without a volume on `/etc/ucm` the key is lost with the container, as `master.key` is. In HA every node still needs the same `UCM_SECRET_KEY` (the Helm chart stores it in its Secret): a file per node would differ.
- **Docker: at most `UCM_BACKUP_KEEP` pre-start copies.** The image now keeps the newest `UCM_BACKUP_KEEP` copies of the SQLite database (default 5) whatever `UCM_BACKUP_RETENTION_DAYS` allows, so the first 3.1 start removes the older ones (`docker-compose.prod.yml` keeps 90 days): raise `UCM_BACKUP_KEEP` to keep them.
- **Packages: `UCM_FIREWALL=ask` no longer opens the port.** Only `yes` (or `y`, `Y`, `true`, `1`) changes the firewall; any other value, `ask` included, now leaves it as it is.
- **Helm chart, HA rendered without a cluster: `secrets.secretKey` is required.** With `ha.enabled=true`, `helm template`, GitOps (ArgoCD) and a client-side `--dry-run` now refuse to render until `secrets.secretKey` is set, as they already did for `secrets.keyEncryptionKey` and `secrets.dbEncryptionKey`; put the value of `UCM_SECRET_KEY` from the release's Secret there to keep the open sessions.
- **Key recovery: an approved request opened before 3.1 is collected by an administrator.** Requests now name their requester by account id; one opened before the upgrade has none, so only an account holding `admin:key_recovery` downloads it (`403` for its requester otherwise), and a new request can be opened instead.
- **An API key manages only the keys it covers.** `PATCH` and `DELETE /api/v2/account/apikeys/{key_id}` called with an API key now answer `403` for another key of the account holding a scope the calling key or its owner lacks; a key still renames and revokes itself, and a session manages every key.
- **SSH CA description: one line of text.** `POST /api/v2/ssh/cas`, `PUT /api/v2/ssh/cas/{ca_id}` and `POST /api/v2/ssh/cas/import` now answer `400` for a `descr` holding a control character or a line break. A description stored before keeps working; the setup scripts print it on one line, and saving it again from the CA's panel needs those characters removed.
- **Helm chart, cleartext protocol Ingress:** the `<release>-protocol` Ingress (`ingress.protocolHttp.enabled`) no longer copies `ingress.annotations`. Put the annotations it needs (a TLS issuer, an ingress class option) under `ingress.protocolHttp.annotations`; a `backend-protocol: "HTTPS"` must not go there, as its port 8080 speaks plain HTTP.

- **Custom Command DNS provider: hooks only.** The provider now runs only an executable of `/etc/ucm/dns-hooks/`, named by its file name, with the arguments that follow it; the directory and the file must belong to root and be writable by no group or other account, and a symbolic link that leads out of the directory is refused. A command that starts with a path (`/usr/local/bin/dns.sh --zone x`) is refused when the provider is saved and when it runs, so an order or a renewal through such a provider fails until it is changed. The DEB and RPM packages and the Docker image create the directory, root's and mode 0755. A Docker volume for `/etc/ucm` created before 3.1 does not receive it: create it as root (`docker compose exec -u 0 ucm install -d -o root -g root -m 0755 /etc/ucm/dns-hooks`), or mount a root-owned host directory read-only at `/etc/ucm/dns-hooks`. On Kubernetes a ConfigMap or Secret volume does not work (its files are links into a dated subdirectory, refused as leading out of the directory, and `fsGroup` makes the volume writable by its group): only a root-owned `hostPath` or an image derived from UCM's that adds root-owned hooks to `/etc/ucm/dns-hooks` qualifies. The Helm chart mounts no extra volume, and outside HA its `/etc/ucm` volume hides the image's directory, so under the chart as shipped the provider is available only in HA mode with such a derived image. To move a script on a package installation:

  ```bash
  sudo install -o root -g root -m 0755 /usr/local/bin/dns.sh /etc/ucm/dns-hooks/dns.sh
  ```

  then edit the provider (ACME > DNS Providers) and replace the command with `dns.sh --zone x`. A script that ran an interpreter by its path (`/usr/bin/python3 /srv/hook.py`) needs a first line naming it (`#!/usr/bin/python3`) once moved.

- **Package updates are checked again by root.** The `ucm-watcher` unit that installs an update now accepts only a release package of `/opt/ucm/data/updates/` matching the `.sha256` of its release, fetched by root directly from GitHub over HTTPS, without the proxy configured for UCM, whose version is the update's and above the one the package database holds (an older or the same release is refused), and no longer forces an RPM install (`rpm -U --force`). A host whose root cannot reach github.com sees the install fail at step `precheck`: install the package by hand there.
- **The update watcher logs to the journal.** `ucm-watcher` no longer writes to `/var/log/ucm/ucm.log`: its lines and the output of `dpkg`, `apt-get` and `dnf` during an update are read with `journalctl -u ucm-watcher`, and appear in the Journal source of the system logs page and in the diagnostic bundle beside the `ucm` unit.
- **`/opt/ucm` belongs to root.** A DEB or RPM install or upgrade now gives `/opt/ucm` (code, `scripts/`, `venv/`, `frontend/`) to root and removes group and other write and set-id bits there; only `/opt/ucm/data` and `/opt/ucm/backend/data` stay the `ucm` account's. A file added under `/opt/ucm` by hand for the service to write must move to `/opt/ucm/data`, and `pip install` into the venv is run as root (`sudo /opt/ucm/venv/bin/pip install ...`).
- **Docker: `/opt/ucm` belongs to root in the image.** The code, the venv and the start scripts (`/entrypoint.sh` and the scripts beside it) are now root's and not writable by the `ucm` account the container runs as; only `/opt/ucm/data`, `/var/log/ucm` and `/etc/ucm` (except `dns-hooks`) stay its own. The entrypoint no longer writes `/opt/ucm/.env` nor `/opt/ucm/.docker-ready`: the configuration reaches UCM through the environment, as it already did. A derived image that writes under `/opt/ucm` at run time must write to `/opt/ucm/data` instead, and a `pip install` into the venv runs as root (`USER root` in the derived image). With encryption off, rotating the session secret from Settings (`POST /api/v2/system/security/rotate-secrets`) now answers 409 in Docker: change `UCM_SECRET_KEY` (or `/etc/ucm/secret.key`) and recreate the container, or enable encryption to rotate it from the interface.
- **`/etc/ucm/ucm.env` must be a regular file.** A DEB or RPM install or upgrade now stops, before the Python environment is built, when `ucm.env` is a symbolic link, a hard link (a second name of another file) or not a regular file; replace it with a regular file (`sudo cp --remove-destination "$(readlink -f /etc/ucm/ucm.env)" /etc/ucm/ucm.env` for a symbolic link, `sudo cp -p /etc/ucm/ucm.env /etc/ucm/ucm.env.new && sudo mv /etc/ucm/ucm.env.new /etc/ucm/ucm.env` for a hard link) after checking that its content is UCM's configuration, then run `sudo dpkg --configure -a` or reinstall the RPM.
- **CA display name: kept on re-import, never empty.** Importing again the certificate of a CA already held (`POST /api/v2/cas/import`) no longer resets its display name to the Common Name; send `name` to change it. `PATCH /api/v2/cas/{ca_id}` now answers `400` for an empty or blank `name`, which it used to store.
- **New API key scopes and category wildcards.** 3.1 adds the admin-only scopes `read:instance`, `write:backups` and `write:updates` (see [Managing several instances](docs/MANAGING_INSTANCES.md)). An administrator's existing key holding `write:*` (the Read & Write preset) can now start a backup and install an update, and one holding `read:*` reads the instance state; revoke such a key and create a narrower one if it should not.
- **HA rolling upgrade: source networks and the password check wait for every node.** A node still on 3.0 ignores the source networks of an API key and creates keys without asking for the password. While a node with a fresh heartbeat runs a version older than 3.1, `POST /api/v2/account/apikeys` with source networks (given, or inherited from the calling key) answers 409 and names that node; create such keys once every node runs 3.1. A key limited before the upgrade is accepted from any address by a 3.0 node until that node is upgraded.

### Upgrading to v3.0

Some changes below were already delivered by a 2.254.N security update; each says which one. Coming from that update or a later one, they are not new.

#### Before you upgrade

- **Start from 2.254.** 3.0 upgrades a database last started by UCM 2.254, nothing older. From an earlier 2.x, install 2.254 first (package or image), start it once so it completes its own migrations, then install 3.0. The same applies to a database copied from SQLite to PostgreSQL: it is the database that must have been started by 2.254. 3.0 reads the backup archives of every 2.x version; what a restore refuses is under *Backup archives* below.
- **What a refused start looks like.** On a database that 2.254 has not started, 3.0 stops before writing anything: `This database was last started by a release older than 2.254 (N migration(s) of 2.254 are missing from its registry, first ...). Install 2.254, start it once, then upgrade. Nothing was changed: 2.254 still starts on this database.` A database without a migration registry gives the same message with `it has no migration registry`. A package installation shows it in the service journal (`journalctl -u ucm`) and the service does not come up; a container shows it in its log (`docker logs <container>`) and exits. Since nothing was written, put 2.254 back (the 2.254 package, or the 2.254 image on the same volume), start it once, then upgrade to 3.0 again. The 2.254.x security updates add no migration, so a database they started upgrades like a 2.254 one; a database whose registry names a migration that neither 2.254 nor this release knows (started by a later release, or edited by hand) is refused the same way, without writing, by `This database names N migration(s) this release does not know, first ...`.
- **A refused start or a failed upgrade is not restarted.** The DEB and RPM packages now install the same systemd unit. When 3.0 refuses the database (one 2.254 has not started, on SQLite or PostgreSQL, a PostgreSQL database not in UTF8, or a copy before the upgrade it could not take), or when a step of the upgrade fails, the server exits with code 78 and the unit stays `failed`, without restarting, until you act (`systemctl status ucm` shows the code). Once the cause is fixed, start it again: `sudo systemctl start ucm`. A failure while the service runs restarts it after 10 seconds, at most 5 times in 5 minutes; past that, run `sudo systemctl reset-failed ucm` before starting it. A restart asked from the interface, an update or a package install is not counted.
- **The DEB and RPM packages check the installed version first.** Installing 3.0 over an installed UCM package older than 2.254 (1.x included) stops in the pre-installation script, before any file is written: `UCM 2.253 is installed, and this package upgrades UCM 2.254 or later only: its database must have been started by 2.254 first. Install 2.254, start it once, then install this package. Nothing was changed: UCM 2.253 is still installed.` The installed version stays installed, and the 3.0 package stops nothing. Release candidates of 2.254 (`2.254~rc1`) and the 2.254.x security updates are accepted. The 3.0 packages no longer carry the 1.x to 2.0 upgrade: a 1.x installation goes through 2.254 too.
- **An older UCM removed with its data left in place is archived, not upgraded.** After an RPM removal, or a DEB removed or purged, no UCM package is installed and the 3.0 package installs as new. Before it writes its configuration, it asks the 3.0 migration runner whether it starts on the SQLite database left there. When it does not, the package moves everything that installation left, unchanged, into `/opt/ucm-archive/<UTC date and time>/` (readable by root only, outside every path UCM serves, writes or backs up): the contents of `/opt/ucm/data` and `/etc/ucm`, and the database file with its `-wal` when `DATABASE_PATH` placed it elsewhere. It then sets up a new, empty UCM and starts it; `UCM_FIPS_BUILD=1`, when the archived `ucm.env` set it, is written into the new one, and the output says so; when a retry had built the Python environment while that `ucm.env` was still in the archive, the environment is built again against the system OpenSSL. The installation output and `/var/log/ucm/leftover-archive.log` say what was found and where it went. Every item is renamed, never copied or removed: one that cannot be renamed out of its filesystem (another filesystem, a bind mount, overlayfs) goes into a `.ucm-archive-<UTC date and time>/` directory beside it, readable by root only, and a directory that cannot be renamed at all stays where it is while its contents move the same way. The output lists each such directory, and the archive's `README.txt` lists each one with what it holds; UCM never uses or removes them, and `apt purge ucm` leaves them in place: it removes the rest of `/etc/ucm`, `/var/lib/ucm` and `/var/log/ucm` and names what it kept. `README.txt` in the archive gives the way back: install 2.254 in place of 3.0, stop it, put the archived data and configuration back, start it once, then install 3.0 again. Data that 3.0 starts on (left by 2.254 or later) is kept and used as before. A database whose registry names migrations 3.0 does not know (written by a later release) is not archived either: that is a downgrade, the service refuses to start, and the output says to reinstall the release that wrote it. A database it cannot read, or a PostgreSQL database it refuses, is left where it is, the output says so (the SQLite file, or `postgresql` without its address), and the service then refuses to start as described above. In these cases where nothing is archived, the installation does not end on its `UCM INSTALLED` banner. If a move fails, the installation stops there: what was moved is put back (the output says whether all of it could be), nothing else is written, and the service is not started. Once the cause is fixed, `dpkg --configure -a` or `dnf reinstall ucm` retries, first putting back whatever could not be. On EL9, dnf reports that failure as a warning (`%post(...) scriptlet failed`) and still ends with `Complete!` and exit code 0: `systemctl is-active ucm` then answers `inactive`, and `/var/log/ucm/leftover-archive.log` holds the reason.
- **Docker: the move to 3.x is asked for.** The 3.x image started on a database last started by 2.254 (SQLite, at the data path or at a path from before 2.70, or PostgreSQL through `DATABASE_URL`; when several 3.0 nodes are started on it, each needs the variable) stops before writing anything, with exit code 78 and this message in `docker logs`: `This database was last started by UCM 2.254 and this image is UCM 3: starting it would upgrade the database to the new major version, which 2.254 cannot start afterwards. Nothing was changed.`, followed by how to accept and how to stay on 2.x. Back up the volume (and run `pg_dump` on PostgreSQL), then set `UCM_ACCEPT_MAJOR_UPGRADE=3` and start again; any other value is refused the same way. To stay on 2.x, run the image tag `2` or an exact `2.254.N` on the same volume, which nothing has changed. A fresh volume, or one 3.x already started, starts with or without the variable, and so does an accepted upgrade that stopped partway (see *When an upgrade stops partway*): it resumes, the consent having been given for that database, and 2.254 must not be started on it (see *Going back to 2.254 with that copy*); a database older than 2.254 keeps the refusal above. The Helm chart sets the variable itself (`majorUpgrade.accept`, `true` by default), a `helm upgrade` to the 3.x chart being that consent. The DEB and RPM packages do not ask: installing the package is the consent.
- **Docker has no package step.** The 3.0 image starts and refuses a database older than 2.254 as described above; it never archives a volume, since starting a newer image on it is an upgrade. A container that still mounts its volume at a path used by images before 2.70 (`/opt/ucm/backend/data` or `/app/backend/data`) has those files copied into `/opt/ucm/data` at startup, as before; a database carried over that way is checked the same way.
- **SQLite runs in WAL.** At its first start 3.0 switches the SQLite database to write-ahead logging: reads no longer wait for a write, and `ucm.db-wal` and `ucm.db-shm` sit beside `ucm.db`. The last writes can be in `ucm.db-wal` only, UCM stopped or not: a copy by hand takes `ucm.db` and, when it exists, `ucm.db-wal` (as `<copy>-wal`), as the commands of this guide do; a copy put back first removes the `ucm.db-wal` and `ucm.db-shm` beside it. Never delete `ucm.db-wal` or `ucm.db-shm` otherwise: the writes the log holds are lost. A write that meets another one waits up to 5 seconds, without stopping the other requests, then answers `503` with `Retry-After: 5`. Keep the database on a local filesystem: SQLite's WAL does not work over a network filesystem (https://www.sqlite.org/wal.html).
- **A copy of the SQLite database before the upgrade.** At its first start on a 2.254 SQLite database, before changing anything, 3.0 copies it next to itself as `ucm.db.2.254-before-3.0` (`/opt/ucm/data/` for the packages and the image, so the Docker data volume keeps it), mode 0600 and with the owner of the database. The copy goes through SQLite's online backup, so it includes what the WAL holds, and is checked (integrity, the 2.254 migration registry, the row count of every table). It takes about the size of the database: the start checks that this size plus 8 MB is free. When the copy cannot be taken or checked, the start stops, the database is left as it was and the log says why, how much space is needed and where. UCM never deletes the copy and it is not listed among the backup archives: remove it yourself once 3.0 suits you.
- **When an upgrade stops partway.** Once the copy is checked, and before the first upgrade step, 3.0 records in the database that the upgrade has started (a table named `_upgrade_from_2_254_started`, which the copy does not hold and which a completed upgrade removes). A start that finds this record does not copy the database again, since it is no longer the 2.254 one: it keeps the existing copy and says `kept the copy taken by an earlier start` in the log, or, when that copy is missing or fails its check, says that no copy of the 2.254 database exists, makes none, and resumes the upgrade. A start on a database without the record (the copy put back, or a 2.254 database that was never upgraded) takes a fresh copy that replaces the previous one. The `dry-run` and `status` commands of `migration_runner.py` say which of these applies, and where the copy is, without writing anything.
- **Going back to 2.254 with that copy.** Stop UCM, put the copy back in place of the database, remove the `-wal` and `-shm` files left by 3.0, then reinstall the 2.254 package or start the 2.254 image on the same volume. Everything written by 3.0 since the upgrade is lost. Do the same after an upgrade that failed: put the copy back before starting 2.254, never start 2.254 on the half-upgraded database, because the steps already applied have changed tables that 2.254 reads and writes. If 2.254 was started on it anyway, the next 3.0 start keeps the original copy, and what 2.254 wrote in between is not in that copy. On a package installation:

  ```bash
  sudo systemctl stop ucm
  sudo cp -p /opt/ucm/data/ucm.db.2.254-before-3.0 /opt/ucm/data/ucm.db
  sudo rm -f /opt/ucm/data/ucm.db-wal /opt/ucm/data/ucm.db-shm
  ```
- **PostgreSQL: UTF8 only.** A database whose `server_encoding` is not `UTF8` (`SQL_ASCII`, the default of a cluster created under the C locale) is refused at startup and by the package's check, with its encoding named; 2.254 failed on it too, without naming it. Create a UTF8 database as the Admin Guide shows (PostgreSQL Backend) and point `DATABASE_URL` at it.
- **PostgreSQL: back the database up yourself.** No copy is taken on PostgreSQL; the upgrade log says so. Stop UCM, then run `pg_dump` on the database before installing 3.0.
- **A longer first start on a large database.** The first start of 3.0 reads every stored certificate once, in batches (subject index, key size, serial spelling): on 255,000 certificates and a million audit lines it was measured at about 31 seconds on SQLite and 50 on PostgreSQL until the service answers, growing in proportion to the number of certificates and of audit lines (the step that keeps a user id from being handed out again reads the audit log: under a second of the 27 seconds of upgrade measured on SQLite, 44 on PostgreSQL), longer on a slow disk or a busy host. The service answers nothing until it ends. The log shows each step of the upgrade with its start, its end and its duration, and a progress line at most every 30 seconds while a step reads certificates. Let it finish: stopped, the upgrade starts over at the next start.
- **Start limits during that first start.** The DEB and RPM services and the Docker image never stop a start that takes long: its container is only reported unhealthy after one to two minutes (its health check), and `docker-compose.prod.yml` then leaves nginx unstarted until `docker compose up -d` is run again once UCM answers. On Kubernetes the chart's startup probe allows 360 seconds before the liveness probe begins, with or without HA (before 3.0 the chart had none, and the liveness probe restarted the pod after about 100 seconds): for a database several times larger than the one above, raise `startupProbe.failureThreshold` for the upgrade.
- **Disk space for the upgrade on SQLite.** At its peak the upgrade holds the database, its rollback journal and the copy the Docker image takes before each start (`UCM_BACKUP_ENABLED`, on by default): about 2.7 times the database (4.5 GB for a 1.65 GB database). Before that copy the image checks each part on its own filesystem and refuses to start, with the space needed and available, when one is short: the copy needs the database's size free in `/opt/ucm/data/backups` (unless `UCM_BACKUP_ENABLED=false`), and a start that will upgrade the database (one whose migration registry lacks a migration of the image) needs its size again beside the database; both are summed when they share a filesystem. The DEB package itself copies only `/etc/ucm/ucm.env` (into `/var/lib/ucm/backups`) before it installs: the database is copied by the first 3.0 start, as described above.
- **High availability is new in 3.0.** UCM 2.x ran as a single instance. Upgrade that instance to 3.0 first, then add nodes as [High availability](docs/HA.md#from-one-node-to-a-cluster) describes. Later 3.x upgrades of a cluster go one node at a time unless the release notes say otherwise; see [Upgrading](docs/HA.md#upgrading).
- **Two X.509 CAs on one HSM key.** 3.0 binds an HSM key to one X.509 CA at most, on every database (2.x enforced it on some databases only). A 2.254 database where two X.509 CAs share a key, left by a race or a restore, stops the upgrade before anything is written: `Upgrade refused: HSM key '<label>' (#<id>) backs 2 X.509 CAs: '<CA>' (#<id>), '<CA>' (#<id>). ... Nothing was changed: 2.254 still starts on this database.` Start 2.254 again, keep one CA on each key and delete the others, then upgrade. A backup archive that gives one HSM key to two authorities is refused by a restore the same way, naming them.
- **Two SSO providers of one type.** 3.0 holds one SSO provider per type (SAML, OIDC, LDAP) in the database, where 2.x refused a second one only when it was created. A 2.254 database that holds two of one type stops the upgrade before anything is written: `Upgrade refused: 2 SSO providers of type oauth2: '<name>' (#<id>), '<name>' (#<id>). ... Nothing was changed: 2.254 still starts on this database.` Start 2.254 again, keep one provider of each type and delete the others with `DELETE /api/v2/sso/providers/<id>` (Settings > SSO shows one provider per type and can delete only the one it shows), then upgrade. A provider 2.254 let be renamed blank takes its type as its name at the upgrade (`ldap`, or `ldap (2)` when another provider is named `ldap`). A restore never leaves two of one type: an archive holding two is refused, naming them; a replacing restore removes the provider of a type the archive brings under another name, its accounts kept as orphans of its IdP unless a 2.254 archive carries them; a merge keeps the provider here and leaves the archive's out, its accounts restored as orphans of its IdP, each case named in the restore report. An archived provider with the name and type of the one here but another IdP (OIDC issuer, SAML entity ID, LDAP server and base DN) is handled the same way (already in 2.254.6), where 2.254.5 and earlier rewrote the provider here and left its accounts bound to it. An OIDC provider is told by its issuer, or by its UserInfo URL when it has none: an archive saved without the issuer counts as another IdP than a provider here that has one.
- **FIPS image on a new module.** The `-fips` Docker image now carries the OpenSSL FIPS Provider 3.5.9 (CMVP certificate #5586) instead of 3.1.2 (#4985): pulling the new tag changes the module and the certificate number with nothing to do, and an instance created on 3.1.2 starts on 3.5.9 with its keys, CAs and backups. In FIPS mode the module now approves ML-DSA, Ed25519 and Ed448, which UCM then allows; the DEB and RPM packages on RHEL 9 and Ubuntu 24.04 keep refusing them, their modules do not approve them. A key of these types made on 3.5.9 does not load if the image is rebuilt on 3.1.2.
- **FIPS image: TLS 1.2 without Extended Master Secret is refused.** The 3.5.9 module enforces EMS (RFC 7627) for TLS 1.2, in both directions: a client that does not send it cannot connect, and an outgoing connection (ACME server, LDAP, SMTP, webhook, DNS API, PostgreSQL) to a TLS 1.2 server without it fails with a TLS internal error. TLS 1.3 is not affected; there is no setting to lift it in the approved mode, update the peer instead.
- **FIPS image: the module is checked against the build.** (already in 2.254.3) In FIPS mode the `-fips` image refuses to start when the module-mac that `openssl fipsinstall` computes for its FIPS module differs from the one recorded at build time in `/usr/share/ucm/fips-module.mac`, or when that file is missing or malformed. An image derived from it that replaces the module must record the new value in that file in its own build, or it no longer starts in FIPS mode. FIPS mode also refuses to start when `OPENSSL_MODULES` is set to anything but the absolute path of the directory of the checked module, and an `OPENSSL_MODULES` in `ucm.env` is ignored.
- **FIPS mode: RSA sizes.** In FIPS mode a request whose RSA key has an even length other than 2048, 3072 and 4096 bits, up to 16384 (RSA-8192 among them), refused by 2.254, is now signed; an odd length or one over 16384 bits stays refused at issuance and is now also refused for an OCSP responder or a TSA signer key.
- **FIPS mode: HMAC secrets of 14 bytes or more.** Saving a webhook secret or an RFC 2136 TSIG key shorter than 14 bytes (112 bits) is refused in FIPS mode, on every module. A TSIG key already saved keeps working; a webhook secret, Constellix, DNS Made Easy, INWX or Tencent Cloud secret or external EAB key already saved that short now fails when used in FIPS mode, with the FIPS reason, and a `SECRET_KEY` that short makes every sign-in fail. The FIPS readiness check lists them under `hmac.short_secret`, and the `SECRET_KEY` as the blocker `session.short_secret_key`: replace them before the switch.
- **FIPS mode: HSM keys.** 2.x checked an HSM key against FIPS mode only when it was generated, so a CA bound to a key that FIPS mode refuses (RSA under 2048 bits, of an odd length or over 16384 bits, an elliptic curve other than P-256, P-384 and P-521, or Ed25519, Ed448 and ML-DSA, which not every FIPS module approves) kept signing. In FIPS mode 3.0 refuses to sign with such a key, whatever the module: its CA issues no certificate and no CRL, and its OCSP answers `unauthorized`, unless a valid delegated responder answers for it (until that responder expires). The FIPS readiness check lists these keys under `hsm.unapproved_keys`: replace them before the switch, or keep their CAs on an instance without FIPS mode.
- Backup archives: 3.0 writes every archive in format 4, which 2.254 refuses (`Unsupported backup format version: 4`), and it has no setting to write an older format. Keep an archive taken by 2.254, with its password, out of the retention: going back to 2.254 needs it or a copy of the database taken before the upgrade, and loses what 3.0 changed since. A restore of a 2.x archive on 3.0 is refused for the same reasons as on 2.254 (wrong password, an archive over `BACKUP_MAX_UPLOAD_MB`, an Argon2id archive in FIPS mode) and for one more, before anything is written: two certificates of one CA sharing a serial number, once the database carries the unique serial index (every 3.0 database except an upgraded one in which two certificates of one CA still store the same serial, see *Duplicate serial numbers* below). It is refused the same way when one of its SSO providers has no name or a name that is not text, or a type other than `saml`, `oauth2` or `ldap`, empty included; a provider without a type is restored as `oauth2`, and one named blank under its type, as the upgrade names it. A list or an object in a column that holds a single value is refused too, naming the section and the column.
- Approval policies: 2.x applied a policy that requires approval to the requests made in the interface and the API, while ACME, EST, SCEP and WSTEP requests were issued without waiting for approval (the rules of the policy still applied). 3.0 holds the protocol requests such a policy covers too, a SCEP profile that approves automatically included, until an approver decides: the ACME order stays `processing`, EST answers 202 with `Retry-After`, SCEP answers PENDING and WSTEP returns a pending response. Before upgrading, review the scope of these policies, name the approvers, and check that the clients wait and retry.
- Windows enrollment (XCEP, WSTEP, Kerberos): the upgrade turns the configuration into the profile `default`, whose Kerberos realm is now explicit: the base DN of the enabled AD connector, else the `@REALM` of the SPN, else the single realm of the keytab, else the base DN of a disabled connector when the keytab holds that realm, or, with no keytab at all, once the first start finds none (a keytab the upgrade could not read leaves the realm to the start or the upload that takes it). When none of them names it, Kerberos is refused while the UsernamePassword and certificate bindings answer as before; the profile screen (or `GET /api/v2/windows-profiles/{id}`, `kerberos_refusal`) gives the reason, and `PUT /api/v2/windows-profiles/{id}` with `{"realm": "CORP.EXAMPLE"}` sets it (in capitals, a realm of the keytab). Kerberos clients of any other realm, such as a trusted forest served while the connector was disabled, are refused until a profile serves their realm. A 2.x backup restored on 3.0 is converted the same way.
- Helm chart: no value is renamed or removed; the new `majorUpgrade.accept` (`true`) sets `UCM_ACCEPT_MAJOR_UPGRADE`. The liveness and readiness probes now call `/health/live` and `/health/ready` instead of `/health`. With `initialAdminPassword` empty the chart now generates a password into its Secret (`UCM_INITIAL_ADMIN_PASSWORD`), which UCM reads only on a database that holds no account.
- Environment and settings: no environment variable of 2.254 is renamed or removed. `BACKUP_MAX_UPLOAD_MB` now bounds only the archives written by 2.x; a 3.0 archive is bounded by `BACKUP_MAX_ARCHIVE_MB`, unlimited by default. The new variables `UCM_CONFIG_DIR` (default `/etc/ucm`), `UCM_HA`, `UCM_NODE_ID`, `INITIAL_ADMIN_PASSWORD_FILE`, `INITIAL_ADMIN_PASSWORD_FORCE_CHANGE` and `KEY_ENCRYPTION_KEY_PREVIOUS` change nothing while unset; `UCM_ACCEPT_MAJOR_UPGRADE` must be `3` for the Docker image to upgrade a 2.254 database (above). The settings `xcep_ca_refid`, `xcep_username`, `xcep_password`, `wstep_ca_refid`, `wstep_username`, `wstep_password` and `wstep_validity_days` move into the profile `default` and are removed; the XCEP, WSTEP and Kerberos switches and the SPN stay settings.

#### What changes for clients and scripts

- **API clients of the manual backup.** `POST /api/v2/system/backup` (and `/backup/create`) and `POST /api/v2/settings/backup/create` still answer `200` with the same body, or the same error, when the backup ends within 25 seconds. Past that they answer `202 Accepted` with a `Location` header: poll `GET /api/v2/system/jobs/<id>` until `state` is final, the archive then named in `result.data`. A password generated by the settings route is given in the creation answer only, `200` or `202`. A second backup while one runs answers `409` naming it; `Prefer: respond-async` asks for the `202` at once (see docs/API_REFERENCE.md, Background Jobs). A manual backup that finds a scheduled backup, the retention or a restore at work now answers `409` after 15 seconds, where 2.x waited 30.
- **API clients of the restore.** `POST /api/v2/system/restore` (and `/backup/restore`) and `POST /api/v2/settings/backup/restore` still answer `200` with the same body, or the same error, when the restore ends within 25 seconds. Past that they answer `202 Accepted` with a `Location` header: the restore signs every session out, so sign in again, then read `GET /api/v2/system/jobs/<id>`, the restore's answer in `result` once `state` is final. A restore can be cancelled until it commits (`POST /api/v2/system/jobs/<id>/cancel`, `409` after). A start while another job or restore runs answers `409` naming it; `Prefer: respond-async` asks for the `202` at once (see docs/API_REFERENCE.md, Background Jobs).
- **Writes during a restore.** While a restore runs, UCM now refuses every write with `503` and `Retry-After: 30`, sign-ins included, and serves reads, OCSP, CRLs and health checks; before 3.0 the worker busy with the restore held every other request. A client that writes during a restore retries after the delay. With SQLite, while the restore's transaction holds the database, reads also answer `503` with `Retry-After: 30` and OCSP answers `tryLater`: an OCSP client or a monitor that treats either as an outage should retry instead.
- **API clients of the audit chain verification.** `GET /api/v2/audit/verify` still answers `200` with the same body when the check ends within 25 seconds. Past that it answers `202 Accepted` with a `Location` header: poll `GET /api/v2/system/jobs/<id>` until `state` is `succeeded`, `failed` or `cancelled`, the report then in `result.data`. `Prefer: respond-async` asks for the `202` at once. A second verification over another range, or a `POST`, while one runs answers `409` (see docs/API_REFERENCE.md, Background Jobs).
- **Deleting a CA a setting names.** (already in 2.254.5) As for the default SCEP CA, deleting a CA chosen as the default ACME issuing, EST, TSA or trusted mTLS CA, or reached through an EST label, is refused with `409` until that setting names another CA or none. An ACME issuing CA setting that already names a deleted CA refuses the orders it would sign, instead of signing with the first CA: choose the CA again in the ACME settings.
- **An ACME issuing CA without a private key refuses its orders.** (already in 2.254.5) 2.254.4 and earlier signed the orders of an ACME domain whose issuing CA had no private key with the default ACME issuing CA, and those of a default without one with the first CA able to sign. 3.0 refuses them (`serverInternal`, the order becomes `invalid`): choose a CA able to sign for the domain in the ACME domain settings, or as the default in the ACME settings.
- **ACME finalize failures follow RFC 8555.** A failure on the server once an order is `processing` (issuing CA offline or outside its signing window, signing key unavailable, CAA lookup error) now leaves the order `invalid` with a `serverInternal` error, where 2.x put it back to `ready`: a client that retried the same order places a new one, and its valid authorizations are reused. A CSR refused for itself (identifiers, policy, subject already taken) answers `badCSR` and leaves the order `ready` for an amended CSR, where 2.x made it `invalid` once signing had started. A requested window longer than a policy allows (`malformed`, was `badCSR`), a profile withdrawn since the order (`invalidProfile`) and a profile template refusing the order's identifier types or a policy refusing their number (now `rejectedIdentifier`, was `badCSR`) leave the order `invalid`; in 2.x the last two left it `ready`. A DNS name carried by the CN alone now counts in that number (already in 2.254.6): 2.254.5 and earlier issued such an order past the limit. An order held for approval follows the same rule when the approval issues it.
- No default administrator password: a new installation no longer creates `admin` / `changeme123`. Automation that logged in with `changeme123` after a fresh install must provide the password (`INITIAL_ADMIN_PASSWORD_FILE` or `INITIAL_ADMIN_PASSWORD`) or read the generated one from `DATA_DIR/initial-admin-password` and change it, as the first login requires for a generated password. An existing installation is not touched: its administrator and its password stay as they are, and no file is generated (for its sessions, see *Sessions* below).
- The line `INITIAL_ADMIN_PASSWORD=changeme123` that 2.x packages wrote into `/etc/ucm/ucm.env` is removed by the DEB and RPM upgrade; any other value stays, and none is read while an account exists. Without the removal, a later database reset would have recreated the administrator with that public password. A Docker or Compose setup that still passes `INITIAL_ADMIN_PASSWORD=changeme123` keeps it: remove it, it is unused once the administrator exists.
- Audit clean-up: `POST /api/v2/audit/cleanup` now answers `400` to a `retention_days` above 3650, where 2.x lowered it to 3650 and deleted the logs between the two; a value under 30 is still raised to 30.
- Sessions: 2.x kept sessions in files unless Redis was configured. 3.0 keeps them in files on SQLite and in Redis when `REDIS_URL` is set, as before, but on PostgreSQL without Redis it keeps them in the database (table `flask_sessions`), with or without HA, and does not take up the files: after the upgrade everyone signs in again once, browsers and scripts that reuse a session cookie alike. Accounts, passwords and API keys are not affected.
- `CORS_EXTRA_ORIGINS`: each origin is now compared in its serialized form (RFC 6454): scheme and host in lower case, a default port dropped, so `https://ucm.example.com:443` is `https://ucm.example.com`. One that holds `*` or another character of a regular expression (`\ [ ] ? $ ^ ( )`) is ignored: in 2.x `*` let every origin call the API with the browser's credentials, and any other such entry was matched as a regular expression. The API's CORS ignores an IPv6 origin in brackets (`https://[2001:db8::1]:8443`) for the same reason: in 2.x its brackets were read as a pattern, so the API never matched it either; the WebSocket compares it as written and accepts it, as in 2.x. List each origin in full, by host name.
- WebSocket origin: 2.x accepted only `localhost`, the host's names on `HTTPS_PORT` and `CORS_EXTRA_ORIGINS`, fixed at start, and answered any other origin with `101` and an immediate close. 3.0 also accepts the origin of the admin base URL, read at each connection, and answers a refused origin with `403` before the upgrade and a warning in the log; an address outside the admin allowlist gets the same `403` before the upgrade. Behind a reverse proxy on port 443, setting the admin base URL is enough. The API's CORS keeps its own list, without the host's names: `localhost`, the admin base URL (or, without one, the FQDN) and `CORS_EXTRA_ORIGINS`.
- Windows administration API: the single-row routes `/api/v2/xcep/config`, `/api/v2/wstep/config`, `/api/v2/kerberos/config`, `/api/v2/kerberos/keytab` and `/api/v2/ad-connector` (with `/test` and `/test-saved`) are removed. The profiles are a paginated list (`data`, `meta.total`); take the profile marked `is_default`, not the first one. Every profile and settings route needs the XCEP scope first, so a key that only held the WSTEP or Kerberos scope of 2.x now gets 403; in `/settings`, the WSTEP and Kerberos fields are then left out of a read, and refused with 403 on a write, without that service's own scope:

  | 2.x call (scope) | 3.0 call | Scopes in 3.0 |
  |---|---|---|
  | `GET /xcep/config` (`read:xcep`) | `GET /windows-profiles/{id}` (`policy_ca_refid`, `xcep_username`), `GET /windows-profiles/settings` (`xcep_enabled`) | `read:xcep` |
  | `PATCH /xcep/config` (`write:xcep`) | `PUT /windows-profiles/{id}`, `PATCH /windows-profiles/settings` (`xcep_enabled`) | `write:xcep` |
  | `GET /wstep/config` (`read:wstep`) | `GET /windows-profiles/{id}` (`issuing_ca_refid`, `wstep_username`, `validity_days`), `GET /windows-profiles/settings` (`wstep_enabled`) | `read:xcep`; `wstep_enabled` also needs `read:wstep` |
  | `PATCH /wstep/config` (`write:wstep`) | `PUT /windows-profiles/{id}` (CA, account, validity), `PATCH /windows-profiles/settings` (`wstep_enabled`) | `write:xcep`; `wstep_enabled` also needs `write:wstep` |
  | `GET /kerberos/config` (`read:kerberos`) | `GET /windows-profiles/settings` (`kerberos_enabled`, `kerberos_spn`, keytab state) | `read:xcep` and `read:kerberos` |
  | `PATCH /kerberos/config` (`write:kerberos`) | `PATCH /windows-profiles/settings` (`kerberos_enabled`, `kerberos_spn`) | `write:xcep` and `write:kerberos` |
  | `POST /kerberos/keytab` (`write:kerberos`) | `POST /windows-profiles/{id}/keytab` | `write:xcep` and `write:kerberos` |
  | `/ad-connector`, `/test`, `/test-saved` | `/ad-connectors`, `/ad-connectors/{id}`, `/ad-connectors/test`, `/ad-connectors/{id}/test` | `read:ad_connector`, `write:ad_connector`, unchanged |

  All paths are under `/api/v2`. `write:xcep` alone now changes the WSTEP CA, account and validity of a profile: review who holds it, and add the scopes your scripts need to their roles and API keys, nothing is widened automatically.
- Session key rotation: with private-key encryption enabled, `POST /api/v2/system/security/rotate-secrets` stores the new key in the database without a restart, and the previous key stays accepted for 24 hours (`previous_accepted_until` in the answer); another rotation is refused until then. `auto_apply: false`, which returned the manual steps in 2.x, now answers 400 in this mode. A rotation signs nobody out: to close sessions, reset the account's password (`POST /api/v2/users/{id}/reset-password`), or let the user close the others (`POST /api/v2/account/sessions/revoke-all`). With encryption disabled the rotation rewrites `ucm.env` and restarts the service, as in 2.x, and is refused in HA.
- New permission `read:dashboard`: the overview routes `/api/v2/dashboard/compliance`, `/api/v2/dashboard/health`, `/api/v2/dashboard/issuance` and `/api/v2/dashboard/queue` require it. Every built-in role grants it, so accounts keep the overview; an API key whose scopes are listed one by one needs it added to call them. The other dashboard routes of 2.x keep their checks.
- Certificate serial numbers: `serial_number` is stored and returned as a decimal string; 2.x stored the hexadecimal one for the certificates issued from the form, renewed in place, issued on policy approval, issued by a Microsoft CA or used as TSA signer, and the decimal one elsewhere; the upgrade rewrites the stored serials of certificates and revocation records (duplicates aside, below), and the serial inside each signed certificate does not change. Update scripts that compare or parse it as hexadecimal, and keep it a string (it can exceed the integer range of JavaScript).
- API clients of `POST /api/v2/database/switch`: a switch stopped by a transient failure (lost connection, deadlock, locked database) once the target answered its connection test, before or during the copy, answers 503 instead of 409 or 500, and a target whose copied accounts did not pass their verification is copied again on retry instead of being taken as it is. A target that a failed attempt wrote no longer has to be reset: once the cause is corrected, retrying on it resumes the switch. A switch to a target, or back to SQLite, whose database 3.0 would refuse to start (see *Start from 2.254*) answers 409 before anything is written.
- Account API clients: a password checked again in a session (`POST /api/v2/account/password`, `current_password` on one's own `PUT /api/v2/users/{id}` or `reset-password`, `PUT /api/v2/account/2fa/webauthn`) answers 429 after `max_login_attempts` wrong tries, even for the right one, until `lockout_duration` has passed. A change of second factor (TOTP, recovery codes, security keys) now closes the account's other sessions, as a password change already did: a script holding a second session of that account gets 401 and signs in again.
- Login lockout: `max_login_attempts` below 3 is refused with 400 when saved (`PATCH /api/v2/settings/general`).
- Dashboard activity: `GET /api/v2/dashboard/activity` answers 500 (`Activity log unavailable`) when the audit log cannot be read, where 2.x answered 200 with an empty list; treat it as an error, not as an empty feed.
- Revocations under a CA held without its key (#450): a valid certificate of such a CA, or of none, is now deleted without being revoked first, and an administrator may lift a revocation made there (`POST /api/v2/certificates/{id}/lift-local-revocation`). The revocation records written by 2.x carry no note of whether they were published: their lift asks to acknowledge that risk (`acknowledge_unknown_publication`), and is refused while the CA holds its key in UCM.
- Certificate hold of a related pair: `POST /api/v2/certificates/{id}/unhold` now lifts the hold of the other member of the pair too, as a revocation already takes both; send `{"unhold_related": false}` to lift one alone. The answer names the other one in `related_unheld`, and the webhook event `certificate.unheld` is now sent for each certificate lifted.
- Renewal of a related certificate (RFC 9763): 2.254 made a certificate B renewed alone name the current certificate of its A, even an A renewed since B was issued. 3.0 names only the certificate B's own extension named, since a CA may include only a certificate the request lists (RFC 9763 §4.1): once that certificate is replaced, revoked, archived or expired, the renewed B carries no `relatedCertificate` extension and leaves the pair, and the renewal says why in `meta.notices` (single renewal), `notices` (bulk renewal), the scheduler log and the `certificate_renewed` audit entry. To keep B linked, renew the pair together, or sign a new CSR whose relatedCertRequest names the current A.
- Audit and syslog consumers (SIEM): a restore refused before its archive was read is now audited as a failed `system_restore` whose text starts with `Restore request refused: ` followed by the reason; match on that prefix. Version 2.x wrote no audit line for these refusals.
- SCEP: a PKCSReq signed by a certificate issued through the same endpoint is now a renewal. Its CSR must keep that certificate's subject and SANs, and the signer must not be revoked, expired or superseded: 2.x issued such a request as a new certificate when its challenge was valid, 3.0 refuses it with `badMessageCheck`. A device that changes its subject must sign its request with a self-signed key.
- Windows enrollment, renewal by certificate: 2.x renewed over the Certificate binding any certificate of the WSTEP CA, including one signed in the interface and then renewed with `certreq -Renew`. 3.0 renews there only a certificate issued through Windows enrollment and refuses the others (`The certificate was not issued through Windows enrollment`, audited); reissue such a certificate through Windows enrollment (autoenrollment or `certreq` against the policy), whose renewals then work.
- Windows enrollment, renewal limits: renewal with the TLS client certificate works only for a certificate issued under the mTLS CA of the server (the CA or a CA under it), or by a former CA its profile lists. A certificate the listener does not trust is refused during the TLS handshake, before UCM sees a request; one it trusts for another profile only is refused with `Certificate renewal over TLS is served only for a certificate issued under the mTLS trusted CA, or by a former CA its profile lists; renew over the Kerberos binding`. Both renew over Kerberos. A renewal by certificate re-checks the SID of the account against the connector of the profile but not the AD group (a renewal over Kerberos checks the group as an enrollment does), so a computer or user removed from the group keeps renewing until its certificate is revoked. EST `/simplereenroll` and SCEP RenewalReq now refuse to renew a certificate of a Windows profile (403, `badMessageCheck`, audited as `windows_enrollment.refused`); renew it over WSTEP. An administrator's manual renewal is not blocked, and the scheduled automatic renewal leaves these certificates alone.
- Windows enrollment, template OIDs: with an XCEP CA apart from the WSTEP CA, 2.x also issued a request naming the template OID derived from the WSTEP CA, which its policy never announced. 3.0 issues only the template OIDs the policy of the profile announces (for the profile `default` of an upgrade, those 2.x announced, derived from its XCEP CA) and refuses any other with `Certificate template <OID> is not offered by this CA`; the renewal of a certificate carrying such an OID is accepted as before.
- Windows enrollment, change of the issuing CA: the upgrade lists, on each profile, every CA of UCM other than its issuing CA that issued a certificate it holds (for the profile `default`, the `wstep` certificates of 2.x too), so the certificates of an earlier WSTEP CA keep renewing; such a certificate now also renews with the TLS client certificate, the listener trusting the listed CA when mTLS is on. Check **Former CAs that still renew** on each profile after the upgrade and remove a CA you left because it was compromised. While the listener trusts a listed CA (mTLS on), a client certificate whose issuer is not a CA of UCM under the mTLS CA, such as one under an intermediate CA held outside UCM, no longer reaches certificate login or EST: it serves WSTEP renewal only. This setting aside applies to the native listener only: behind a reverse proxy that terminates TLS, a former CA added to the proxy's trust is trusted on every route, so add it there only for the WSTEP renewal path.
- Windows enrollment, renewal over Kerberos: 2.x issued a Kerberos request signed by the requester's certificate as a new certificate and left the old one valid. 3.0 renews it when the request names that certificate's template (a request for another template stays an enrollment): the old certificate is marked superseded by the new one, as on the Certificate binding, and a second request signed by that old certificate is refused (`Renewed certificate superseded by a newer one`), so a client must sign its next renewal with the newer certificate. A renewal held for approval is refused at the approval once the old certificate is revoked, renewed or expired meanwhile.
- Windows enrollment, requests without template: on the Kerberos binding, 2.x issued a request that names no template (no certificate template extension, by OID or name) and whose Extended Key Usages match none of the templates offered as a server certificate (`serverAuth`), with its subject built from Active Directory. 3.0 refuses it with `The request names no certificate template and its Extended Key Usages match none this profile offers`, audited as `windows_enrollment.refused`, as AD CS does. A request that names its template (the extension XCEP announces with each template, for CertEnroll to copy into its request) or carries the EKUs of an offered template, as the Windows CertEnroll requests captured for the tests do, is served as before; a script that sends its own PKCS#10 must add the template extension (1.3.6.1.4.1.311.21.7 with the OID the policy announces, or 1.3.6.1.4.1.311.20.2 with the template name) or the EKUs of the template, and sign it with SHA-256 (`HashAlgorithm = sha256` in the `certreq` INF): a PKCS#10 sent alone and signed with SHA-1 is refused, while the autoenrollment request, signed with SHA-1 inside its CMC envelope, is served. The UsernamePassword binding keeps the 2.x behavior, and so does a Kerberos renewal signed by a certificate issued without template, provided that certificate is valid (not revoked, expired or superseded), was issued by Windows enrollment under the same profile, and belongs to the requester (its SID, else its subject or the computer's `dNSHostName` in the directory); any other is refused as an initial request. A renewal held for approval is checked again when it is approved, as AD CS processes an approved request as a new one: it is refused once the renewed certificate is revoked, renewed or expired meanwhile, and the client must then send a new request (with a template, or signed by a valid certificate).
- Microsoft CA API clients: `GET /api/v2/microsoft-cas/{id}/requests/{request}` requires `write:certificates` instead of `read:certificates` (it imports the certificate the CA issued, as in 2.x); a read-only token receives 403. The inventory sync now also completes pending requests the CA issued or denied, and closes as `superseded` a pending request whose CSR already holds a certificate from another source.
- Microsoft CA Kerberos keytab: `kerberos_keytab_path` may no longer name a file inside the UCM data folder (`DATA_DIR`, `/opt/ucm/data` for the packages and the image), where the keytab XCEP and WSTEP accept with lives. Saving or testing such a path answers `400`, and a connection saved with one fails its Kerberos authentication. Move the client keytab outside that folder (for instance under `/etc/ucm`) and save its new path.
- Microsoft CA, Kerberos: creating a Kerberos connection, switching one to Kerberos or turning on a Kerberos WinRM channel, moving it (server, TLS settings, an enabled WinRM channel), changing its keytab path or principal, and testing it against another target now need `admin:system`, with or without a keytab; a disabled WinRM channel does not count. An operator keeps editing its other fields, testing it as saved, signing through it, and leaving Kerberos with the new method's secret as long as no remaining Kerberos sign-in changes (an enabled Kerberos WinRM channel that would follow the change answers `403`).
- Microsoft CA, Kerberos library: a Kerberos connection and its Kerberos WinRM channel sign in through python-gssapi, from `pyspnego[kerberos]`, instead of `requests-kerberos` (and `pykerberos` for WinRM). The Docker images ship it, so the Kerberos method now works there. A DEB or RPM upgrade installs `pyspnego[kerberos]` in the new venv when the old one held `requests-kerberos`, `pykerberos` (from `pywinrm[kerberos]`) or `gssapi` (it needs `libkrb5-dev` or `krb5-devel` and a compiler, as `requests-kerberos` did); a source install runs `pip install "pyspnego[kerberos]"` in its venv. With a keytab, a connection takes its tickets from that keytab alone, into a cache of its own: tickets of the same principal obtained by `kinit` no longer stand in for a keytab that is wrong or missing. A failed Kerberos sign-in answers `400` with its cause where signing answered `500`.
- Microsoft CA, Kerberos in FIPS mode: a Kerberos connection or Kerberos WinRM channel signs in only when the Kerberos library UCM loads hands its cryptography to the system OpenSSL, as on RHEL; elsewhere, the `-fips` Docker image among them, FIPS mode refuses it with `400` and the FIPS readiness check lists it under the blocker `msca.kerberos_outside_fips`. Move such connections to certificate or Basic authentication and turn off their WinRM channel before the switch, or keep FIPS mode off for them.
- Windows enrollment, Kerberos in FIPS mode: the same rule holds for the Kerberos binding of XCEP and WSTEP, whose service key decrypts the clients' tickets in that library. Elsewhere both endpoints answer `503` in FIPS mode, the policy no longer offers the binding, and the readiness check lists the profiles the binding serves (enabled, with a realm and a key for it) under the blocker `kerberos.acceptor_outside_fips`; enroll these clients over the UsernamePassword or Certificate binding instead.
- Microsoft CA, client certificate: a `PUT /api/v2/microsoft-cas/{id}` that changes `server`, `use_ssl`, `verify_ssl` or `ca_bundle` of a `certificate` connection holding a saved client key, without that key, answers `400` with `secret_required_for_target`; send `client_key_pem` again in the same request, as a `basic` connection already sends its password.
- CA creation on an HSM key: `POST /api/v2/cas` with the `hsm_key_id` of a key another CA already holds answers `409` (2.x answered `400`), and the key of an SSH CA is refused the same way; `GET /api/v2/hsm/keys?unused=true` leaves out the keys of SSH CAs too.
- Custom roles and API keys that create CAs on an HSM key: `POST /api/v2/cas` with `hsm_key_id`, or with `hsm_provider_id` to generate a new key on the token, internal or external CA alike, requires `read:hsm` besides `write:cas` (2.x asked `write:cas` only) and answers `403` naming `read:hsm` otherwise. The built-in administrator and operator roles already hold it; add `read:hsm` to a custom role or an API key that does this. A CA with a key UCM keeps asks nothing more.
- CA import: a CA whose RSA key is under 2048 bits is refused when imported with its private key; import its certificate without the key to keep it for chain building. Existing CAs are not touched.
- API clients of `GET /api/v2/dashboard/system-status`: 2.x returned `smtp` (its message naming the mail host), `webhooks` and `auto_renewal` to any authenticated caller. 3.0 returns them only to a caller holding `read:settings`; an API key that reads them must carry that scope, the other entries are unchanged.
- SSO account linking: `POST /api/v2/users/{id}/link-sso` and `unlink-sso` are gone. An account holds one row per provider that opens it, under `/api/v2/users/{id}/sso-identities`: `POST` with `{"provider_id": n}` attaches a provider (`201`; `409` when it is already attached; the providers the account has keep opening it, where `link-sso` moved the account), `POST .../{identity_id}/reset` clears the stable identity of one attachment (what `link-sso` did on the provider the account already had), and `DELETE .../{identity_id}` detaches one (what `unlink-sso` did, for one provider; the account becomes local when the last one goes). A script that moved an account attaches the new provider, then detaches the old one. Detaching now closes the account's sessions, as attaching and resetting do. The user objects no longer carry `sso_provider_id`, `sso_external_id`, `sso_provider_name` and `sso_provider_type`: `sso_identities` lists the attachments, and `auth_source` is `local` or `sso`, where 2.x gave the provider type. The audit actions are `user_sso_attach`, `user_sso_reset` and `user_sso_detach`, where 2.x wrote `user_link_sso` and `user_unlink_sso`. The login page receives two new refusal codes, `sso_email_conflict` and `sso_no_default_role` (the latter was `sso_unmapped` in 2.254.3 and earlier); both are already in 2.254.4.
- Trust store export: `GET /api/v2/truststore/export?format=p7b` answers `404`, with the unreadable entries in `details.skipped`, instead of `400` when no entry is readable.
- PEM exports of several certificates, CAs or trust store entries (`/api/v2/certificates/export`, `/certificates/bulk/export`, `/cas/export`, `/cas/bulk/export`, `/truststore/export`): a selection none of whose rows is readable answers `404` instead of `200`; a selection in part unreadable returns a file without those rows, named in `X-Skipped-Certificates` or `X-Skipped-CAs` (first 100) and counted in `X-Skipped-Certificates-Count` or `X-Skipped-CAs-Count`. The screens warn when an export left rows out.
- Trust store additions (already in 2.254.5): `POST /api/v2/truststore/import` and `POST /api/v2/truststore` refuse an entry that contains a private key with `400` (`A trust store holds certificates only; remove the private key`), and an entry with a `CERTIFICATE` (or legacy `X509 CERTIFICATE`) block that cannot be read or is left open with `400` (other blocks and the text around are left out); 2.254.4 and earlier stored the whole text received. An entry is stored as its certificates re-encoded in PEM, without the text around them, and `certificate_pem` in the answers holds only certificates.
- CA export (`/api/v2/cas/{id}/export`, `include_key` already in 2.254.7): `include_key` and `include_chain` must be JSON booleans in a POST body and `true` or `false` in the query string. 2.254.6 and earlier read `"true"` or `"false"` in JSON as true for both and `include_chain=1` as false, and 2.254.7 still does so for `include_chain`; 3.0 answers `400` naming the field.
- Certificate and user certificate exports: a private key leaves `/api/v2/certificates/{id}/export` and `/api/v2/user-certificates/{id}/export` only for a POST with a JSON body. 2.x answered a GET with `include_key=true` or `format=key` with the key in clear; 3.0 answers `400` and asks for a JSON body. A GET of a user certificate now returns it without its key unless `include_key` is given, which is refused the same way.
- Export options (in part already in 2.254.7): the exports that can return a private key (`/certificates/{id}/export`, `/cas/{id}/export`, `/user-certificates/{id}/export`, `/csrs/{id}/export`, `/mtls/certificates/{id}/download`, `/key-recovery/{id}/recover`) read only the options each one lists in `docs/API_REFERENCE.md`, spelled exactly, from the query string of a GET that carries no body or from the JSON object body of a POST whose query string is empty. Anything else answers `400` where 2.x ignored it: a body on a GET, a form or `text/plain` body, a POST without a JSON body, an option in the query string of a POST, an unknown name such as `Password` or `passphrase`, a name given twice, a value of another type (`legacy` as a string on the CA and key recovery routes included) and an unknown format (the mTLS download served PEM for `der` or `PKCS12`; it now reads `pkcs12`, `p12` and `pfx` in any case). `GET /csrs/{id}/export?format=key` without a password is unchanged. 2.254.7 already refuses a body on a GET, a form or `text/plain` body, a name holding `password` or `passphrase` other than `password` itself, a name given twice and a password that is not a string.
- List sorting: a server-paged list that takes `sort_by` (the certificates, CSRs, user certificates, SSH certificates and the other lists the Sorting section of `docs/API_REFERENCE.md` names) answers `400` to a `sort_by` or `sort_order` it does not know, with the accepted keys in `details.allowed_sort_by`, where 2.x ignored the unknown value and answered `200`. Check the keys your scripts send against that section.

#### What changes without an error

- **OIDC role mapping reads more claims.** (already in 2.254.4) Role mapping rules of an OIDC provider now match the `groups` and `roles` of the ID token as well as those of the UserInfo response, and a `roles` claim no longer hides `groups`. A rule can therefore match users it did not match before, and with role sync at sign-in a user takes the highest role among the matches: review the rules of each OIDC provider against what its ID token carries.
- Private-key encryption becomes an envelope: the key in `master.key` or `KEY_ENCRYPTION_KEY` (the KEK) wraps a data key stored in the database. Nothing is re-encrypted at the upgrade and the KEK stays the only secret to back up. A KEK is now changed by hand with the previous one in `master.key.previous` or `KEY_ENCRYPTION_KEY_PREVIOUS` (see the Admin Guide); swapping the key without it puts UCM in safe mode while encryption is enabled, and in HA also once it was disabled. Disabling encryption with `KEY_ENCRYPTION_KEY` set no longer answers 409: the variable stays configured and unused.
- SSO accounts: the upgrade moves the provider, the stable identity and the IdP of a deleted provider of each account into `user_sso_identities` and removes `auth_source`, `sso_provider_id`, `sso_external_id` and `sso_orphan_of` from `users`; each account keeps the access it had. An account 2.x had attached to a provider no longer present, and one that shared a stable identity of a provider with an older account (2.x only ever opened the older one), is kept as an orphan of an unknown IdP, which no sign-in takes back by itself. An account from before UCM 2.185, which began recording the provider of each account, that 2.x tied to a provider is attached to it, and also matches a sign-in by its email, as any account attached and not bound yet does; one that carries a stable identity and no provider, which 2.x opened by no name, is kept as an orphan of an unknown IdP. A 2.x archive restored into 3.0 gets the same rows. E-mail stays unique among local accounts, held by the index `ix_users_email_local` on the new column `users.has_sso_identity` (set for an account with at least one row): detaching the last provider of an account whose e-mail a local account already uses answers `409`.
- Trust store (the private key removal already in 2.254.5): the upgrade keeps only the certificate blocks of each entry, and the restore of an archive does the same for an entry holding a private key. An entry that held a private key (a file imported with its key in 2.x) loses it; the upgrade logs a warning naming the entry and its fingerprint, and the first start, like the restore, writes a `truststore_private_key_removed` audit entry for it. That key was readable by every account allowed to read the trust store and by every backup: replace it.
- SSH certificate serials: a serial is held once per SSH CA (a unique index on `ssh_certificates (ssh_ca_id, serial)`, serial 0 aside, which OpenSSH reads as no number), and every SSH CA counter is moved past the serials its certificates hold. 2.x could issue one serial twice under an SSH CA. The upgrade keeps such certificates with their number, which their signature carries: the oldest stays under the index and the others are marked `serial_duplicate`; it logs a warning for each serial, and the first start writes one `ssh_serial_duplicate_marked` audit entry for each. The SSH certificates screen marks them **Shared serial**, and the API returns the other holders in `serial_shared_with`. The KRL revokes by serial, so revoking one revokes them all, which the revocation now does on the records too (`revoked_with` in its answer); where one of them is already revoked, the upgrade revokes the others with the date and reason of the oldest revocation among them, and the audit entry says so: revoke them and issue new certificates. A restore of an archive that holds such a pair restores both, marked and revoked the same way (the restore answer counts the certificates it revoked this way in `ssh_revoked_with_serial`, and each gets an `ssh_cert_revoked` audit entry naming the certificate it was revoked with), and a restore or an import never lowers a counter. The KRL revokes a certificate of serial 0 by its key ID: a valid certificate bearing the key ID of a revoked serial 0 certificate of its CA is revoked with it by the upgrade and by a restore (logged, audited `ssh_cert_revoked` at the first start, counted in `ssh_revoked_with_serial`), and no certificate bearing that key ID is issued or imported under that CA while the revoked one is kept.
- CA hierarchy: a CA whose recorded parent provably did not issue its certificate (a certificate replaced by one from another issuer kept the former parent in 2.x) is moved by the first chain repair, at start, under the stored CA that did, or left without a parent, and each change is audited as `ca_parent_unlinked`; the chain exported and served for that CA changes with it. The proof is a parent whose subject is not the issuer name of the certificate, or a parent holding the key the certificate's authority key identifier names whose signature check fails, a signature algorithm of another key type (an Ed25519 signature under an RSA or EC parent) included. A parent of another name that an earlier version linked by its key alone is thus dropped too, at the first chain repair or the next change of the CA's certificate. On both paths, a revoked CA (while its certificate keeps its serial number), a parent re-keyed since the link (the certificate names its former key) and a link whose signature this build or its FIPS module cannot check are left as they are; the chain repair also leaves a parent confirmed by hand.
- CA import: an imported CA is attached to a parent only when the parent's key verifies its signature, on every import path. Smart import used to attach by identifier or name without checking, so a CA under a parent whose key type the server cannot verify (SLH-DSA, GOST) is now imported without a parent, and the hourly chain repair leaves it so. Such a CA names its probable parent (import response and CA details), and an administrator with `write:cas` links it on an explicit confirmation (CA details, or `POST /api/v2/cas/{id}/parent-confirmation`); the hourly chain repair keeps that link, and so does a re-import or an installed renewal certificate while that parent is still the one proposed.
- CA import: a new CA or certificate whose issuer is stored as a root and as a cross or link certificate of the same key is chained under the root, a pending CA's installed certificate included. A CA or certificate already chained under the cross or link certificate stays there: the hourly chain repair applies this preference only to one with no parent recorded. It does not protect a CA whose parent is proven wrong, which the chain repair removes as described under *CA hierarchy* above. A CA with no recorded parent and no authority key identifier now resolves its issuer to the root for its chain status, and an export that completes a missing chain adds the root, where either could pick the cross or link certificate before.
- Windows enrollment, XCEP without its own CA: 2.x answered GetPolicies with 503 when only the WSTEP CA was set. The upgrade, like the restore of a 2.x backup, switches XCEP off in that case, so clients still get no policy; switch it on to serve the policy of the WSTEP CA.
- Windows enrollment, keytab: the keytab of 2.x becomes that of the default profile at the first start, and UCM composes the file the acceptor reads from the keytabs of all profiles. A forest added later gets its own profile and keytab; nothing is merged by hand.
- Duplicate serial numbers: the upgrade adds a unique index on the serial number within each CA. Where certificates of one CA share a serial, it changes none of them, logs their identifiers and reports `serial_unique_index_pending` in `/health`; delete all but one of each (revoke it first if it is in use), then restart UCM, which creates the index at the next start. Until then a full backend switch is refused, and so is the restore of an archive holding them onto a database with the index.
- Subject uniqueness per CA is new and off on every CA the upgrade carries over: no request is refused for a subject already issued until you switch it on in the CA settings.
- Key defaults: a request that names no key, and whose template names none, was RSA-2048 in 2.x and refused when a policy forbade it. 3.0 takes the first of RSA-2048, RSA-3072, EC-P256 and EC-P384 that the policies and the CA's compliance profile allow; name the key in the request to keep a fixed result.
- CA digest: an intermediate CA created without a digest (`auto`) is now signed with a hash at least as strong as the parent key's own (SHA-384 under a P-384 parent, where 2.x could choose SHA-256 for an RSA child). Existing certificates are not reissued.
- SCEP replies: 2.x signed every CertRep with SHA-256. 3.0 signs it with the digest of the request when it is SHA-256, SHA-384 or SHA-512; test devices that accept only a SHA-256 reply.
- Login lockout: a `max_login_attempts` below 3 saved by 2.x is applied as 3.
- LDAP role mapping (already in 2.254.4): rule keys and required groups compare with the directory's group names ignoring case, edge spaces and the length of inner space runs, so a rule can match a group it missed in 2.254.3 and earlier. A provider saved with two keys equal in that sense keeps signing in (both rules apply, the highest-privilege role wins), and saving the provider with that mapping is refused until one key is removed.
- PostgreSQL connections: each pooled connection is checked before use and carries TCP keepalives, and a server that does not accept a connection within 10 seconds fails the attempt, where 2.x set no timeout; `connect_timeout` or a `keepalives` setting in `DATABASE_URL` takes precedence. Without Redis, each UCM process also opens for the sessions a second pool sized like the first (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`), and each web worker keeps one more connection open to receive events: check the server's `max_connections` against the number of processes.
- HTTP protocol port: saving a new `http_protocol_port` (`PATCH /api/v2/settings/general`) now restarts the service of a package installation at once, a rolling restart in HA, and asks for a restart of a container (`needs_restart`, `restart_message`); 2.x saved it and bound it at the next restart. With `HTTP_PROTOCOL_PORT` set, the setting reads that port, and another value saved stays unused, which the answer says.
- HTTPS listener: applying, regenerating or renewing the HTTPS certificate, and changing the mTLS settings, a Windows profile's former CAs or the WSTEP switch, now reload the TLS listener (SIGHUP to the gunicorn master) instead of restarting the service, in a container too, where 2.x asked to restart the container; HA keeps its rolling restart. API clients: the answers of `POST /api/v2/system/https/apply` and `/regenerate`, `PUT /api/v2/mtls/settings` and `PATCH /api/v2/windows-profiles/settings` carry `listener_reload` (`reloading`, `restarting`, `rolling`, or `failed` with `error`) and no longer `requires_container_restart` or `restart_failed`, and `GET /api/v2/system/https/cert-info` adds `served`.
- Webhooks and notifications: `certificate.issued` (`certificate.renewed` for a renewal) is now also sent for a certificate issued after an approval, through an AD CS connection or through the ACME proxy, and for a first certificate, or a renewal into a new row, obtained by the ACME client (2.x already sent `certificate.renewed` for an ACME client renewal in place); `certificate.imported` for a certificate imported by the import route, an mTLS import or an OPNsense import; `ca.created` (then `ca.updated`) for a CA brought in by the certificate import. 2.x did not send the other events on these paths: review the webhooks subscribed to them.
- Expiry webhooks: `certificate.expired` now covers every certificate expired since the previous pass, up to 30 days back, so a stop of UCM no longer loses the expiries in between and a second pass does not announce them again. 2.x announced those of the last 24 hours at each pass; the first pass of 3.0 does the same.
- Revoking a certificate obtained by the ACME client (in the interface or the API, one by one, in bulk or after an approval) now also revokes it at the ACME CA that issued it, and a revocation that CA does not confirm is sent again by the scheduler until it does; a hold stays in UCM. 2.x revoked it in UCM only. Keep the network access and the ACME account the certificate was ordered with.
- Renewal over EST, SCEP or WSTEP: the deploy bindings and the HTTPS listener binding of the renewed certificate now move to the new one, where 2.x left them on the archived certificate. A binding that sends the private key, and the HTTPS binding, move only when UCM holds the new key; otherwise they stay on the previous certificate and are flagged (event `certificate.binding_left_behind`) until the key is imported or the binding is set again.
- CRL signing key: a CA whose stored key is not the key of its certificate (a certificate or key replaced alone) no longer signs a CRL that nobody can verify: the scheduled CRL is skipped with an error in the log, and `POST /api/v2/crl/{id}/regenerate` and `/delta/regenerate` answer 409.
- Replacing restore (the default): the authorizations and challenges of an ACME server account the archive does not hold are removed with it, where 2.254 kept them without an owner. A webhook or ACME CA account that matches a row here under another name (same URL, same registration) is restored under the archive's name, where 2.254 kept the name here; a merge still keeps it.
- After a restore, UCM signs a new CRL (and delta CRL) for each CA that publishes one with its own key, so the distribution point no longer serves the CRL of the replaced instance until the next scheduled one; the restore summary names the CAs whose CRL could not be signed.
- Common names with a comma: `common_name` of certificates and CAs, and `cn` and `issuer_name` of certificates, now return the whole name, unescaped (`Doe, John` for `CN=Doe\, John`, where 2.x returned `Doe\`); the signed subject does not change. Update scripts that match on the shortened name.
- Discovery on a PostgreSQL server whose time zone is not UTC: the validity dates of discovered certificates are now stored in UTC like every other date; those a 2.x scan stored stay shifted by the server's offset until the next scan of their target rewrites them.
- TSA: a new installation requires a dedicated signing certificate (`tsa_require_dedicated_cert` absent now reads as on, RFC 3161 §2.3), so `/tsa` answers 503 while only a CA is chosen. An upgraded installation, or a restored 2.x backup, whose TSA was enabled and signed with its CA certificate keeps signing that way: the setting is written off explicitly, and the overview shows the TSA line as a warning until a dedicated signer is issued (TSA page, **Generate a signing certificate**); then switch the setting back on.
- Rate limiting: both limiters now read `RATE_LIMIT_ENABLED` the same way. `1`, `yes` and `on` (any case) turn the route limits on, where 2.254 put them on for `true` only, and an empty value keeps the default, on, where 2.254 read it as off. An installation that ran without these limits through one of those spellings gets them back: write `false` to keep them off.
- OIDC attribute mapping rows to `groups`: 2.x ignored a row `claim → groups` (or the older `groups → claim`) of an OIDC provider and always read the `roles` and `groups` claims. 3.0 applies it: the mapped claim, by exact name or as a dotted path such as `realm_access.roles`, becomes the only source of groups for role mapping, and `roles` and `groups` are no longer read for that provider. Before upgrading, open each OIDC provider's attribute mapping: remove a `→ groups` row you did not mean, or check that the claim it names carries the values the role mapping rules expect, else users those rules admitted through `roles` or `groups` are refused (`sso_unmapped`) or given another role.
- SSO sign-ins sharing an email (already in 2.254.4): a sign-in whose email belongs to an account attached to other providers only or left by another or an unknown IdP (after a restore, for instance), or to an account an administrator attached to this provider while the OIDC IdP marks that email unverified, received a second account with the default role in 2.254.3 and earlier; it is now refused with an audit entry naming the account. Attach this provider to that account if it is the same person, or create an account under the name the provider sends and attach the provider with its local password removed. An email shared with a local account still gives the SSO identity an account of its own.
- Alwaysdata DNS provider: 2.x required the `account` field but never sent it; 3.0 makes it optional and sends it, when given, with the token (`<token> account=<name>`, as the vendor documents). Check that the field of a provider you saved holds the right account name, or empty it, before the next issuance or renewal.
- Compliance score: `GET /api/v2/certificates/compliance` scores the active certificates only (issued, not revoked, not archived, not expired), the set `/api/v2/dashboard/compliance` counts, where 2.x scored every issued certificate not revoked, expired and archived ones included; `average_score`, `distribution` and `total` change for the same inventory, and the new `population` names the set.

#### Interface

- Inactivity timeout: the warning five minutes before is a banner with Extend instead of a dialog, and at the end, where 2.x signed the browser out, 3.0 locks the screen; the session is closed all the same, and signing in again returns to the page that was open. The timeout counts only key presses, clicks, scrolls and touches in any tab: the console's background refreshes, which kept a 2.x session from ever timing out, no longer count, and the end is not checked with the server first. The sign-in page asks for the username and password on one form, without the Continue step.
- In-app help is available in English, French, Spanish, Russian and Chinese only; with the interface in German, Italian, Japanese, Portuguese or Ukrainian the help panel shows the English text. The interface has ten languages, Russian added.
- The side bar is replaced by a top bar with the Modules menu and pinned modules, and the floating detail windows by one docked inspector with a tab per object (an object can still be detached into a window of its own). Page addresses are kept, `/dashboard` included.
- An authority opens in the Authorities page, in a panel beside its hierarchy; a link `/cas/<id>` leads there (`/cas?authority=<id>`). The columns view of the authorities is removed: the hierarchy and the list stay, and a stored choice of the columns view opens the hierarchy.
- The overview replaces the dashboard: its choice of cards is saved with the account, and the widget layout 2.x kept in the browser is not carried over. The Gray theme is now called Atelier and is applied in its place.
- The Purple Night and Orange Sunset themes are removed: 3.0 offers the Atelier and Aurore themes only, each in a dark, light or system mode. An account set to Purple Night, Orange Sunset or another theme 3.0 does not offer opens in Atelier with its dark, light or system mode kept; the stored preference is left as it was until the user picks a theme.

### Upgrading to v2.243

Several fixes change what an existing installation does once upgraded. The CHANGELOG lists them under **Upgrade notes**; before upgrading:

- Back up `audit-chain.keys` with `master.key` from now on (same directory), and on Docker Compose follow the `ucm-config` volume steps below.
- Review custom roles and their assignments, and the members of the default Certificate Operators and Auditors groups: they now grant their permissions.
- SAML: set the admin Base URL and check that the IdP matches `/api/v2/sso/saml/metadata` and that its clock is within five minutes.
- Check policies (notification e-mails, 50-name maximum now applied to ACME and the other protocols), ACME "Allow wildcard" per domain, discovery profile notifications and the scheduled reports in Reports.
- Integrations whose server or account changes ask for their secret again; SMTP OAuth needs a new consent after such a change.
- API clients: a failing key is refused even with a session, and `Authorization: Bearer` is read as a key only for `ucm_ak_` tokens; exporting a CA private key needs `read:private_keys`.

### Docker Compose: `/etc/ucm` is now a named volume

The bundled compose files now mount `ucm-config` at `/etc/ucm`, which holds `master.key`. Before, it lived in an anonymous volume that `docker compose down` left behind. If your compose file had no `/etc/ucm` volume, copy the key out before switching, then into the new volume:

```bash
docker compose cp ucm:/etc/ucm/master.key ./master.key   # old file, container running
docker compose down && docker compose up -d                # new file
docker compose cp ./master.key ucm:/etc/ucm/master.key
docker compose exec -u root ucm chown 1000:1000 /etc/ucm/master.key
docker compose exec -u root ucm chmod 600 /etc/ucm/master.key
docker compose restart ucm
```

With `docker-compose.simple.yml` the service is `ultimate-ca-manager` rather than `ucm`. Without the key UCM starts in safe mode and says so; the key stays in the old anonymous volume (`docker volume ls`) until you prune it.

### Upgrading past v2.200 (protocol conformance sweep)

v2.200 tightened many protocol paths in ways that broke existing deployments; later releases restore compatible defaults. If you upgraded to 2.200–2.202 and saw any of the following, upgrading to the latest release fixes them without manual action: TSA answering 503 on every request, ACME finalize failing with `CAA check failed` on networks without public DNS, renewals rejected by `name constraints`, SCEP devices failing with `badMessageCheck`/`badTime`, EST scripts getting 415, syslog TCP+TLS streams corrupted after upgrade.

Notes:

- **Strictness is now opt-in.** The 2.200 fail-closed behaviours remain available as explicit settings: CAA enforcement (ACME settings), SCEP signingTime enforcement + clock skew (SCEP settings), SCEP GetCACert full chain, EST chain-in-response, CT require-SCTs. Review them if you operate a public-facing CA.
- **OIDC SSO**: ID-token verification (introduced in 2.200, fail-closed) is now configurable in Settings → SSO, including the issuer and JWKS URI it requires. Existing OIDC providers need their issuer set there for logins to work with verification enabled.
- **EST `/serverkeygen` response format changed in 2.200** and stays RFC 7030-conformant: the private key is delivered as CMS EnvelopedData (`smime-type=server-generated-key`) and the multipart part order follows the RFC. Clients written against the pre-2.200 proprietary format must be updated; mTLS clients using non-RSA certificates are not supported for key transport.
- **OCSP cache** is purged once at upgrade (migration 066) so responses cached before the revocation-invalidation fix cannot outlive it; the cache repopulates on demand.
- **Wildcard ACME authorizations** stored before 2.200 are normalized at upgrade (migration 067) so authorization reuse works again.

### Upgrading to v2.193

**No breaking changes for typical deployments**: safe to upgrade directly.

**ACME proxy: loopback upstreams now rejected.** The ACME proxy's upstream calls (directory, nonce, signed POST) now go through the same SSRF-hardened HTTP path as the ACME client: cloud-metadata and **loopback** targets are rejected. If your proxy upstream directory URL points at `localhost` / `127.0.0.1` (e.g. a self-referencing test setup), the proxy directory endpoint will return an error after upgrade. Point it at a routable address instead (a LAN IP or hostname; RFC1918 and `.lan`/`.local` remain fully supported). Regular upstreams (Let's Encrypt, internal CAs on LAN addresses) are unaffected.

**SoftHSM provider config normalized automatically.** Migration 057 rewrites legacy `library_path`/`pin` config keys to `module_path`/`user_pin` on all PKCS#11 providers; the `SoftHSM-Default` provider's *Test connection* works again after upgrade with no manual action.

### Upgrading to v2.56 from v2.5x

**No breaking changes**: safe to upgrade directly.

**Fixed in v2.55–v2.56:**
- Certificate subject/issuer fields now use standard RFC 4514 format (CN=, C=, O= instead of verbose names)
- Existing certificates with wrong format are auto-corrected by migration on startup
- ACME/CSR-signed certificates now include Extended Key Usage (`serverAuth`), which fixes Edge/Chrome rejecting certs
- CSRs with empty subject (common from ACME clients) now get CN populated from SAN

**Note:** Existing ACME certificates need to be re-issued to benefit from the EKU fix.

### Upgrading to v2.52 from v2.48–v2.51

**No breaking changes**: safe to upgrade directly.

**New in v2.49–v2.52:**
- Certificate Discovery with network scanning (scan profiles, scheduling, results management)
- EST protocol (RFC 7030) for device enrollment
- Certificate Templates (server, client, VPN, code signing, email)
- Certificate Toolbox (SSL checker, CSR decoder, key matcher, format converter)
- SSO integration (LDAP/Active Directory, OAuth2, SAML 2.0) with role mapping
- HSM support (SoftHSM, PKCS#11, Azure Key Vault, Google Cloud KMS)
- ACME client for Let's Encrypt integration
- Intermediate CA signing from CSRs
- Email notifications with customizable templates
- Certificate policies and approval workflows

### Upgrading to v2.48 from v2.1.x

**No breaking changes**: safe to upgrade directly.

> **Note:** UCM switched from Semantic Versioning (2.1.x) to Major.Build versioning (2.48) starting with this release. The version jump from 2.1.x to 2.48 is intentional and expected.

**New in v2.48:**
- Comprehensive backend test suite (1364 tests, ~95% route coverage)
- ucm-watcher system for safe service restarts and auto-updates
- Experimental badges for untested features (mTLS, HSM, SSO)
- TOTP 2FA login flow with QR code setup
- Auto-update mechanism via GitHub releases

**Auto-update (DEB/RPM):**
UCM can now check for and install updates automatically. The ucm-watcher systemd service monitors signal files:
- `/opt/ucm/data/.restart_requested`: triggers a service restart
- `/opt/ucm/data/.update_pending`: triggers package installation + restart

No manual action required: updates are triggered from Settings > Updates.

### Upgrading to v2.1.0 from v2.0.x

**No breaking changes**: safe to upgrade directly.

**New features:**
- AKI/SKI-based certificate chain matching (automatic migration at startup)
- Chain repair scheduler (hourly background task)
- Chain repair widget on CAs page
- Smart import deduplication (prevents duplicate CAs)
- Webhook management UI
- 9-language i18n

**Automatic migration:**
- On first startup, UCM populates SKI/AKI fields for all existing CAs and certificates
- Orphan CAs and certificates are automatically re-chained if their parent CA exists
- Duplicate CAs (same Subject Key Identifier) are merged

No action required: all migration happens automatically.

### Upgrading from v1.8.x

Bring the installation to 2.254 first: 3.0 starts only on a database 2.254 has started, and its packages no longer handle a 1.x installation. Then follow [Upgrading to v3.0](#upgrading-to-v30).

---

## Troubleshooting

### Upgrade Failed - Service Won't Start

```bash
# Check logs
sudo journalctl -u ucm -n 100 --no-pager

# Common fixes:

# 1. Permission issues
# A local archive (.ucm-archive-*) holds an earlier installation's keys: it stays root's
sudo find /opt/ucm/data/ -name '.ucm-archive-*' -prune -o -exec chown -h ucm:ucm {} +
sudo chown -R ucm:ucm /var/log/ucm

# 2. Missing dependencies
sudo apt-get install -f     # Debian/Ubuntu
sudo dnf install -y ucm     # RHEL

# 3. Database corruption
sudo systemctl stop ucm
sudo rm -f /opt/ucm/data/ucm.db-wal /opt/ucm/data/ucm.db-shm
sudo cp -p /opt/ucm/data/backups/ucm-pre-upgrade-*.db /opt/ucm/data/ucm.db
sudo systemctl start ucm
```

### Configuration Lost

```bash
sudo cp ~/ucm-config-backup.env /etc/ucm/ucm.env
sudo systemctl restart ucm
```

### Port Conflict After Upgrade

```bash
sudo netstat -tlnp | grep 8443
# Change port in /etc/ucm/ucm.env: HTTPS_PORT=8444
sudo systemctl restart ucm
```

---

## Best Practices

### Before Upgrading

1. Read release notes for breaking changes
2. Backup database manually
3. Test in staging environment first
4. Ensure enough disk space: on SQLite, the database's size free beside it for the upgrade's journal, and its size again where its copy goes

### After Upgrading

1. Check service status: `systemctl status ucm`
2. Review logs for errors
3. Test login and basic operations
4. Verify existing CAs and certificates

---

## Support

- **Logs:** `journalctl -u ucm -f` or `docker logs -f ucm`
- **Issues:** https://github.com/NeySlim/ultimate-ca-manager/issues
- **Wiki:** https://github.com/NeySlim/ultimate-ca-manager/wiki
