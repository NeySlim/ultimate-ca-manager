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
# 1. Backup current data
docker-compose exec ucm cp /opt/ucm/data/ucm.db /opt/ucm/data/backups/manual-backup-$(date +%Y%m%d).db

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

# 2. Backup data
docker cp ucm:/opt/ucm/data/ucm.db ./backup-$(date +%Y%m%d).db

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

`/etc/ucm` holds `master.key`. If the old container ran without a volume there, copy the key out before `docker rm` (`docker cp ucm:/etc/ucm/master.key ./master.key`) and into the new container afterwards.

---

## DEB Package Upgrade

### Automatic Upgrade

```bash
# Download new version (replace VERSION, e.g. 2.48)
wget https://github.com/NeySlim/ultimate-ca-manager/releases/latest/download/ucm_VERSION_all.deb

# Install (automatically backs up database)
sudo dpkg -i ucm_VERSION_all.deb

# Fix dependencies if needed
sudo apt-get install -f
```

**What happens during upgrade:**
1. Pre-upgrade backup created automatically
2. Service stopped gracefully
3. Files updated
4. Database migrated (if schema changed)
5. Configuration preserved
6. Service restarted

### Manual Backup Before Upgrade

```bash
sudo systemctl stop ucm
sudo cp /opt/ucm/data/ucm.db ~/ucm-backup-$(date +%Y%m%d).db
sudo cp /etc/ucm/ucm.env ~/ucm-config-backup.env
sudo systemctl start ucm
```

### Rollback

```bash
sudo systemctl stop ucm

# Restore database
sudo cp /opt/ucm/data/backups/ucm-pre-upgrade-*.db /opt/ucm/data/ucm.db

# Reinstall previous version
sudo dpkg -i ucm_<previous-version>_all.deb

sudo systemctl start ucm
```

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
sudo cp /opt/ucm/data/ucm.db ~/ucm-backup-$(date +%Y%m%d).db
sudo systemctl start ucm
```

---

## Source Installation Upgrade

### Git-based Installation

```bash
# 1. Stop service
sudo systemctl stop ucm

# 2. Backup database
sudo cp /opt/ucm/data/ucm.db ~/ucm-backup-$(date +%Y%m%d).db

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

### 2.254.14: check this before the upgrade

The import, key and signature limits apply to what UCM receives. What it already holds is still listed, exported, backed up and restored.

| You use | What changes |
|---|---|
| Certificate or CA imports of files over 5 MB | They answer `400`. Split the file; the Smart Import already had this limit. |
| Smart Import of many objects | At most 1,000 certificates, keys and requests per file, those inside a PKCS#7 or PKCS#12 included (`413`). Split the file. |
| Imports with many RSA keys | At most one RSA-8192, 16 RSA-4096, 37 RSA-3072 or 128 RSA-2048 keys at once, and none above RSA-8192 (`413`, `400` outside the Smart Import). Split the file; other key types are not affected. |
| Imports of many certificates under a very large CA | The chains, repeated CAs included, hold 64 MB at most (`413`). Split the file. |
| Imports under an issuer name that several CAs share | At most 11 new CAs of one name, or 1,000 certificates counted once per CA of that name after the first (`413`). Split the file. |
| Files with strong password protection | About 2 seconds of key derivation per request, counted beforehand; the rest is not opened. A PKCS#12 with two layers of 1,000,000 iterations still opens. Import these files one by one. |
| DH private keys, or a private key over 16 KB | Refused (`400`). No certificate holds a DH key. |
| RSA keys with a public exponent over 256 bits, DSA keys over 3072 bits | They verify no signature: certificates, requests, CRLs, JWK, SSH. Use an ordinary key. |
| Imports with RSA-16384 certificates | At most 625 per import, fewer with a large exponent (`413`). Split the file. |
| PKCS#12 files with many entries | 1,000 containers and bags per file, 5,000 per import (`413`, `400` outside the Smart Import). Split the file. |
| Certificates or requests over 128 KB | Refused (`400` or `413`). Use fewer names. |
| OPNsense import | At most 1,000 items (`413`). Select fewer. |
| SSH certificate verification | 32 KB per certificate (`400`), as the import. |
| SAML sign-in | Responses of 1 MB at most. A signature with an XPath or XSLT transform, or more than 4 transforms or references, is refused: SAML advises against them. |
| Windows enrollment | A signed request with an XPath or XSLT transform, or more than 16 transforms or references, is refused; Windows sends neither. |
| **Convert** and **Match keys** | 1 MB per request (`413`). Split the input. |
| ACME server and proxy | At most 250 names per order, 10 contacts of 500 characters per account, 512 KB per request. Split the certificate. |
| OCSP requests for several certificates | At most 100 per request (`malformedRequest`). Split the request. |
| `POST /api/v2/hsm/keys/<id>/sign` with a key rotated in the HSM itself | It answers `409` until you sync the keys of the provider. |
| `DELETE /api/v2/hsm/keys/<id>` | It answers `409` when the module would delete the key of a CA too, or when UCM cannot tell. If it is another key, delete it with the tools of the module, then sync the keys. |
| Auto-approval of an ACME domain, when you turn it off or remove the domain | Orders still open on that approval become `invalid`: the client opens a new one and answers a challenge. |

### 2.254.13: check this before the upgrade

- **EST devices that enroll with a manufacturer certificate (IDevID), and gateways that request certificates for others.** A client certificate alone now obtains only its own names: see [EST](#est-a-client-certificate-gives-only-its-own-names).
- **Scripts that create intermediate CAs or cross-certificates without being an administrator.** They answer `403` where a policy requires approval: see [Intermediate CAs](#intermediate-cas-and-cross-certificates-follow-the-approval-policies).
- **Requests waiting for approval.** The votes of accounts disabled or deleted since, or that lost the right to approve, no longer count and have to be given again by someone entitled: see [Votes](#votes-and-requests-of-accounts-that-are-no-longer-entitled).
- **Certificates and CAs that share their key with one revoked for key compromise, or with a CA revoked for CA compromise.** They are no longer renewed: see [Compromised keys](#a-compromised-key-is-never-certified-again).
- **Scripts that sign with `POST /api/v2/hsm/keys/{id}/sign`.** The key of a CA no longer signs there: see [HSM keys](#hsm-the-key-of-a-ca-signs-through-that-ca-only).
- **Approval policies whose operations cannot be read.** They governed nothing and now govern issuance, renewal and revocation: see [Policies](#a-policy-whose-operations-cannot-be-read-governs-everything).
- **HSM providers.** Test each PKCS#11 and AWS CloudHSM provider: after the upgrade, a wrong PIN suspends it at its first use. See [HSM](#hsm-a-refused-pin-suspends-the-provider).

### A compromised key is never certified again

Once a certificate is revoked for **Key compromise**, or a CA or a cross-certificate for **Key compromise** or **CA compromise**, nothing UCM signs or requests holds its key again, whatever the CA and even if the certificate was deleted since. This covers the revocations made before the upgrade: each start records the ones that were missing before it answers a request. A suspension does not count, nor does **CA compromise** on an end-entity certificate: it says that the key of its issuer is out, not its own.

UCM does not know every key revoked before the upgrade: those of a CA or a cross-certificate deleted since, and of a certificate deleted before version 2.251, are not refused. Do not have them certified again.

- Signing a CSR of such a key answers `400` with the type `urn:ucm:problem:compromised-key`, and a protocol gives its own refusal. Generate a new key.
- A valid certificate that shares its key with one revoked for key compromise is no longer renewed, even with a new key: the renewal answers `409` with the same type, and the automatic renewal records the reason. Issue a new certificate with a new key, deploy it, then revoke the old one for **Key compromise**. A certificate the ACME client obtained is the exception: its renewal goes on and takes a new key, unless it uses a CSR you supplied, which is refused.
- EST, and the SCEP and Windows renewals, no longer accept such a certificate as a proof of identity.
- Revoking, and signing CRLs and OCSP responses, are never prevented.

If **Key compromise** was chosen by mistake for a certificate whose key is still in use, its next renewal is refused: replace the key.

The same goes for the certificates of CAs:

- Importing a CA certificate or a cross-certificate of such a key, installing the certificate of a CA signed outside UCM, attaching a cross-certificate and the repair of a CA record answer `409` with the same type and `details.code` set to `ca_key_compromised`. So does the request of a new certificate for such a CA (`POST /api/v2/cas/{id}/renew-csr`). A bundle and an OPNsense import leave the certificate out and give the reason. Have the CA certified with a new key.
- Creating a CA on such a key of the HSM answers `400` with the same type.
- A certificate that its issuer, a CA of this instance, already revoked is accepted and arrives revoked. The certificate a CA already holds can be imported again, with its private key for instance.
- An end-entity certificate of such a key can still be imported, to be revoked. A backup that holds such certificates is restored as it is.

This version does not attach a cross-certificate of a compromised key in order to revoke it. Attach every cross-certificate of the CA **before** you revoke the CA or the first one for **Key compromise** or **CA compromise**: those already attached can all be revoked, one after the other. A cross-certificate found later has to be revoked by the CA that issued it.

### EST: a client certificate gives only its own names

A request authenticated by a certificate alone obtains only names that certificate carries (subject attributes and alternative names), and no extended key usage it lacks. One that asks for server and client authentication with a client certificate gets client authentication only. Other requests answer `403` with what is missing. `/simplereenroll` follows the same rule on extended key usages, and keeps the names of the certificate it renews as before. A certificate without extended key usages, or with `anyExtendedKeyUsage`, limits none. Enrollment with the EST password, sent with or without a certificate, does not change.

Check it before the upgrade if a device enrolls first with a manufacturer certificate (IDevID), if a gateway requests certificates for others, if the organization or the unit of the request differs from the certificate, or if a client certificate is turned into one for servers.

To get the former behavior back, set **Names a certificate may request** to **Any name** under **Operations** > **EST**, or send `{"certificate_names": "any"}` to `PATCH /api/v2/est/config`. Any device certificate can then obtain a certificate for any name, and a re-enrollment the usages it asks for. Sending the EST password with the request also works, and leaves the setting closed for the others.

Whatever the setting, EST refuses the sign-in certificate of a disabled account, or of one disabled for sign-in.

### SCEP and Windows: a renewal keeps its usages

A renewal (SCEP `RenewalReq`, or `PKCSReq` signed by a valid certificate; Windows enrollment) obtains only the extended key usages its certificate already carries. One that asks for none of them is refused. Its names have to be those of the certificate, the type of an `otherName` (a UPN, for instance) included; EST re-enrollment follows the same rule. When the template of the SCEP profile, or the Windows template, sets extended key usages, the renewal gets those, as before: to give devices another usage, put it in the template. A certificate without extended key usages, or with `anyExtendedKeyUsage`, limits nothing. A first enrollment does not change.

### Intermediate CAs and cross-certificates follow the approval policies

An intermediate CA created in UCM and a cross-certificate are issuances of the CA that signs them. When an active policy that requires approval covers the issuances of that CA, `POST /api/v2/cas` with a parent and `POST /api/v2/cas/{id}/cross-sign` now answer `403` to everyone but an administrator, API keys included (a key is judged as the account it belongs to). The message names the policy. UCM 2.254 cannot hold these two operations for approval: have an administrator perform them. Signing the CSR of an intermediate CA still waits for approval as before.

The scope of the policy is the one it has for certificates: its CA, its name pattern (read on the common name of the new CA, and on the names of the CA to cross-sign) and whether it governs issuance. A policy limited to a template does not cover them, and a policy limited to a CA does not cover the CAs below it. Creating a root CA or a CA signed outside UCM, and importing a CA or a cross-certificate, are not held by these policies.

### Votes and requests of accounts that are no longer entitled

An approval counts for what its author may do when the request is decided. It no longer counts once the account is disabled, deleted, or has lost `write:approvals` or the approver group of the policy; this includes the votes given before the upgrade. Neither enabling the account again nor restoring a backup made before brings its earlier votes back: it votes again. An account that gets the right or the group back finds its approval counted again, unless a restore was made meanwhile. A waiting request may therefore need one more approval than it seemed to.

A request made by an account now disabled cannot be approved (`409`) until the account is enabled; it can be rejected. Requests already decided do not change.

### A policy whose operations cannot be read governs everything

Such a policy, left by a damaged row or a change made outside UCM, governed no operation. It now governs issuance, renewal and revocation, and may hold requests that went through before. The first time it is read after a start, UCM writes a warning with its name and number in its log. To repair it, open it under **Policies**, choose its operations and save it, or send `{"operations": ["issuance"]}`, for instance, to `PUT /api/v2/policies/{id}`.

### HSM: the key of a CA signs through that CA only

`POST /api/v2/hsm/keys/{id}/sign` answers `409` with the name of the CA when the key backs one, revoked or not; it signed any data before. Another entry for the same key of the token, listed by a second provider for instance, is refused too: UCM compares the public keys. Such an entry can no longer be given to a second CA either (`400`). Keys that back no CA sign as before, with one exception: once a CA uses a key of the HSM, an entry whose public key UCM never read and the module does not give cannot be told from the key of that CA, and no longer signs. A script that signed with the key of a CA needs a key of its own.

### HSM: a refused PIN suspends the provider

The PIN is tried once for each provider: two providers on the same token each try it once. After the first refusal of its PIN or password, a PKCS#11 or AWS CloudHSM provider is no longer used: no certificate, CRL or OCSP response is signed with its keys, and restarting UCM does not change that. Issuing a certificate or creating a CA with such a key answers `503` (it was `500`) and gives the reason; an approval says it too and the request stays pending. Revoking a certificate or a CA still works; generate the CRL once the module signs again, so that it lists the revocation. The last CRL stays published, and OCSP answers `internalError` as it already did for an HSM key it cannot use.

- If the PIN was changed on the module, enter the new one in the provider. Saving the same PIN again does not end the suspension.
- If the module was put right and the PIN in UCM is the good one, choose **Test** on the HSM page. Each **Test** is one login attempt that the module counts.
- A module that is unreachable or in error does not suspend its provider: UCM tries again at the next use, as before. Azure Key Vault, Google Cloud KMS and OpenBao providers are not concerned.

### Final revocations stay after a restore and after an uploaded CRL

A restore that replaces the instance no longer makes valid again a certificate or a CA revoked for good since the backup: the revocation is kept, on the CRL and in OCSP too, and the report counts those the backup does not carry and names up to five. A cross-certificate revoked since is no longer served again. A suspension still follows the backup. The revocations of a CA the restore removes go with it, unless the backup carries the same CA (subject and key) under another record: they move to that one. If you restored an older backup over an instance before this version, compare the revocations made since that backup with the current CRL and revoke again what is missing.

A CA whose CRL was uploaded, then whose key was imported or which was brought back online, lists the final revocations of its last uploaded CRL from its next CRL on, even when an earlier version had already signed one without them. UCM does not know when these certificates expire, so their entries stay on the CRL. A CA whose uploaded CRL cannot be read signs no CRL over it, and the regeneration answers `409` with the reason: take the CA offline and upload a newer CRL, with a higher number. The same CRL uploaded again is refused with `409`.

A suspension lifted in UCM while the uploaded CRL still lists it comes back with the first CRL UCM signs. Lift it again after that CRL, or upload a CRL without it before you import the key or bring the CA back online.

A certificate that the CRL uploaded for its CA revokes or suspends can no longer sign in by mTLS, be enrolled on an account or authenticate to EST, SCEP and WSTEP. The same holds for the certificates of an intermediate CA that the CRL uploaded for its issuer names, and that CA no longer issues. A cross-certificate that CRL names is no longer served. Upload a newer CRL to lift a suspension. Check, before the upgrade, that no administrator's certificate and no CA in use is on such a CRL.

### Approval policies judge every name of a request

Each name of a request (every common name and DNS name, wildcards included) now falls under the first policy, by priority, that covers it, and the approval that asks for at least as many votes from the same group as every other governs. Where none does (two approval groups, for instance), a new request, from the form or a CSR, is refused with `409` and the message lists the names to request separately. To accept such requests, give the policies the same approval group, or widen a pattern: `*.example.com` does not cover `example.com`, `example.com` covers both.

Nothing changes for what already exists: the renewal of a valid certificate and a revocation are never refused for their names, they wait under the policy that asks for the most votes. Requests already waiting stay approvable, and now show all their names. One whose stored content cannot be read can only be rejected, and so can a CSR request stored with a `template_id` that is not a number: reject it and make it again.

A revocation or a renewal can also concern two certificates issued as a pair. The revocation of a pair whose certificates are under two different policies now waits for approval (it was refused with `409`), and so does a revocation whose policies could not be evaluated (it was a `500`). The renewal of such a pair is still refused with `409`.

A DNS pattern written with non-ASCII letters, which covered nothing before, now applies: check the policies that have one.

Scripts: a `template_id` that names no template answers `400` (it was `404` on the issue form, and ignored when signing a CSR), and so does a policy created or changed with a `ca_id` or a `template_id` that does not exist. On the issue form, a `validity_days` that is not a whole number from 1 to 3650 answers `400` before the request waits for approval.

### The approver reads everything that will be issued

The details and the decision window of a request now give the certificate as its issuance would build it: an intermediate CA, its limits, the usages, `ocsp-nocheck`, the policies, the addresses and every other extension, whether the CSR, the type, the template or the requester brings them. Look again at the requests already waiting before you approve them: they show it too.

When a template, a policy or the replacement of a CA changes these terms while a request waits, the request says what changed. The approvals given from 2.254.11 on, before the change, no longer count, and their authors approve again; those given before the upgrade still count. An approved request keeps the terms of its approval, a rejected one those it was made with.

Scripts: `POST /api/v2/approvals/{id}/approve` answers `409` with the type `urn:ucm:problem:approval-terms-changed` when the request would no longer issue what it did when it was made. Read the request and send `request_summary.terms.digest` as `terms_digest`. On SQLite, approving or rejecting while another write holds the database answers `503` with `Retry-After`: send it again.

The SCEP requests waiting for manual approval show the same terms. `POST /api/v2/scep/{id}/approve` works without `terms_digest` as before, and answers `409` with the same type when what it would sign changed since it was read.

### The maximum validity of a policy binds mTLS certificates

The mTLS certificates made for sign-in, by a user or by an administrator for a user, are now issued for no longer than the `max_validity_days` of the policies in scope. The answer says so under `meta.notices`. Certificates already issued are unchanged.

The certificate an administrator generates for a user carries the name given as its common name. A name longer than 64 characters answers `400`.

### PostgreSQL outside UTC: stored dates are put right at the first start

UCM now works in UTC on every PostgreSQL connection, whatever the time zone of the server, the database or the role. The first start compares the stored validity dates of CAs, certificates, mTLS enrollments, trust store entries, discovered certificates and SSH certificates with the certificates themselves and corrects those that differ; the log gives the count under `Stored dates`. It takes under a minute for 250,000 certificates and runs once. A restored backup and a migration to another database are corrected the same way.

If your PostgreSQL server is or was not in UTC:

- **CRL.** West of UTC, a revoked certificate could leave the CRL hours before it expired. One that has not expired yet is listed again by the next CRL UCM generates, not by the one already published: generate the CRLs once after the upgrade rather than wait for their schedule.
- **Revocations of CAs and cross-certificates.** Their CRL entries are compared with the certificate of the CA and corrected like the others.
- **Revocations whose certificate is no longer in UCM** (deleted, or replaced by a renewal). Nothing is left to compare their date with, so the first start on PostgreSQL keeps them on the CRL 12 hours longer. An entry kept too long is harmless. A backup made before 2.254.11 and restored later brings such records back with their old date, and they are not prolonged.
- **`certificate.expired` webhook.** East of UTC, it may be missing for a certificate that expired in the hours before the upgrade.
- **Returning to 2.254.10 or earlier** stores shifted dates again, and a later upgrade does not compare them by itself. Before that upgrade, with UCM stopped, delete the setting that records the comparison: `DELETE FROM system_config WHERE key = 'certificate_dates_corrected';`. The next start compares every date again.

### Testing, switching and migrating the database need a session and the password

`POST /api/v2/database/test`, `/api/v2/database/switch` and `/api/v2/database/migrate` now answer `403` to any API key, whatever its scopes. Switching and migrating also need the caller's `password` in the JSON body, or `code`, the authenticator code, for an account that signs in through its identity provider only (`403` with `details.reauth` set to `password`, `code` or `none` otherwise); the dialog of Settings > Database asks for it. An account with neither a local password nor an authenticator app can no longer switch or migrate: set up the app first. A script that switched the backend with a key must sign in (`POST /api/v2/auth/login`) and send the password.

### The SMTP target, the Base URL and the email templates need an administrator's session

`PATCH /api/v2/settings/email` refuses (`403`, naming the fields, nothing saved) a change of the SMTP host, port, transport security (`smtp_security` or the older `smtp_tls` and `smtp_ssl`), authentication method, user name, sender address, or, under OAuth2, provider, tenant, client ID and endpoints, unless it comes from a signed-in session holding `admin:settings`. An operator or a custom role with `write:settings` only still saves the other fields and the password of the same account. `POST /api/v2/settings/email/oauth/authorize-url` and its callback, `PATCH /api/v2/settings/email/template` and `POST /api/v2/settings/email/template/reset` now need `admin:settings` in a signed-in session. `PATCH /api/v2/settings/general` answers `403` to an API key that changes `base_url`, whatever its scopes. Any API key may still send these fields with their stored values.

### API keys reach the account routes with a scope or not at all

An API key, whatever its scopes, now gets `403` on `GET /api/v2/account/profile`, `GET` and `PUT /api/v2/account/preferences`, `GET /api/v2/account/sessions`, `GET /api/v2/webauthn/credentials`, `GET /api/v2/mtls/certificates`, `GET /api/v2/mtls/available-certificates`, `GET /api/v2/websocket/status`, `GET /api/v2/system/updates/whatsnew` and `POST /api/v2/auth/logout`. A key now needs `read:audit` for `GET /api/v2/account/activity` and `GET /api/v2/dashboard/activity`; `read:certificates` or `read:cas` for `GET /api/v2/stats/overview` and the dashboard's `stats`, `certificate-trend` and `system-status`; `read:policies`, `write:certificates` or `write:csrs` for `GET /api/v2/policies/effective`; and a certificate or CSR scope for the tools (`convert`, `decode-csr`, `decode-cert`, `match-keys`, `check-ssl`). `GET /api/v2/search` returns to a key the certificates only with `read:certificates`, the CAs with `read:cas`, the templates with `read:templates` and the users with `read:users`, the other lists empty. `GET /api/v2/auth/verify` called with a key returns the key (`id`, `name`, `expires_at`), its owner's id, name and role, and its permissions, without the e-mail, the preferences or a CSRF token. Sessions are unchanged.

A call made with an API key creates no key (`POST /api/v2/account/apikeys`) and regenerates no other key of its account, whatever its scopes (`403`): an automation that created keys with a key must sign in (`POST /api/v2/auth/login`) and create them from that session. Renaming or revoking another key needs `write:apikeys` and every scope of that key, which its owner must still hold too (`403` otherwise; a signed-in session manages it); listing the keys or reading another one needs `read:apikeys` (`403` naming the scope). A key still reads, renames, regenerates and revokes itself. To rotate a key from a script, regenerate it with itself (`POST /api/v2/account/apikeys/{its id}/regenerate`): the key keeps its id, name, permissions and expiry, the response carries the new secret, and the old secret stops working at once. Regenerating from a session is unchanged: a new key replaces the old one, which is revoked. Deleting a revoked or expired key (the second `DELETE`, on the account or on `/api/v2/users/{id}/apikeys/{key_id}`) now needs a signed-in session. The built-in roles `operator`, `auditor` and `viewer` hold both scopes, administrators through `*`, and keys holding `read:*`, `write:*` or `*` include them; give them to a custom role or group whose members need such keys. Keys already in place are kept as they are, whoever created them: review the keys of each account (`GET /api/v2/users/{id}/apikeys`) and revoke the unknown ones.

### Custom Command DNS providers are written by administrators only

Creating a DNS provider of type `custom_command`, or changing one (`PATCH /api/v2/dns-providers/{id}`), now requires the `write:deploy` permission, which only administrators hold. An operator, a custom role or an API key holding `write:acme` without it receives `403`; such keys must be replaced by an administrator's key that carries `write:deploy`. Existing providers keep working for domain tests, provider tests, orders and renewals, and every other provider type keeps its permissions. Review the Custom Command providers already in place, and the `dns_provider_create` and `dns_provider_update` audit entries made by non-administrators: one created before the upgrade by an operator or an API key still runs.

### Package updates are checked again by root

The `ucm-watcher` unit that installs an update from Settings > Updates now accepts only a release package of `/opt/ucm/data/updates/` matching the `.sha256` of its release, fetched by root directly from GitHub over HTTPS, without the proxy configured for UCM, declaring the package `ucm` at the target version, above the installed one; it no longer forces an RPM install (`rpm -U --force`). A refused update installs nothing, leaves UCM running and is reported as failed at step `precheck` at the next hourly update check. A host whose root cannot reach github.com sees every update refused: install the package by hand there. The watcher's output, the package manager's included, is now in `journalctl -u ucm-watcher` only, no longer in `/var/log/ucm/ucm.log`; it also appears in the Journal source of the system logs page and in the diagnostic bundle.

### An SSH CA description is one line of text

`POST /api/v2/ssh/cas`, `PUT /api/v2/ssh/cas/{ca_id}` and `POST /api/v2/ssh/cas/import` now answer `400` for a `descr` holding a control character or a line break inside it (one at either end is trimmed, as before). A description stored before keeps working: the setup scripts print it on one line, and saving it again from the CA's panel needs those characters removed.

### Export requests with a password in the wrong place are refused

The routes that can return a private key (certificate, CA, CSR, user-certificate and mTLS exports, key recovery) now answer `400` instead of a key in clear for a request whose password they would not read: a form or plain-text body, a `GET` or `HEAD` carrying a body, a JSON body that is not an object, a `password` that is neither a string nor `null`, a name given twice in the JSON body, or a name containing `password` or `passphrase` placed anywhere but the top-level `password` string of the JSON body (including the query string, whatever the method, and a `password` nested inside another value). A script that sent `curl -d '{"password":"..."}'` without `Content-Type: application/json`, or `password=...` as a form, must send a `POST` with a JSON object body and that content type. Requests that were well formed, and unrelated extra parameters, are answered as before.

### A password given with a PEM export encrypts the private key

A PEM export that carries the private key (`format: pem` with `include_key`, and a user certificate's PEM, which includes its key by default) ignored a `password` and returned the key in clear; with a password it now returns the key as an encrypted PKCS#8 block (`BEGIN ENCRYPTED PRIVATE KEY`), and without one nothing changes. The CA export now reads `include_key` as a JSON boolean (`true` or `false`, or `true`/`false` in the query string): a string such as `"false"` answered with the CA key and now answers 400. In the query string of a `GET`, any value other than `true` or `false` (`0`, `1`, `no`, an empty value) answers 400 as well. A user certificate's PEM export now applies the export password rule: a password outside 8 to 256 characters answers 400. The key of an offline CA kept under its offline password is exported as stored: a password given with its `pem` or `key` export answers 409 (the `key` export answered 500), so export it without one.

### ACME: a DNS name in the CN alone counts against a policy

A policy's maximum number of DNS names now counts, over ACME, a DNS name the CSR carries in its CN but not in its SAN. An ACME client whose CSR carried in its CN a DNS name absent from its SAN, beyond a policy's limit, was issued and is now refused at finalize (`badCSR`, the order becomes `invalid`): raise the policy's limit, or have the client request fewer names per order.

### A restore keeps SSO accounts with their IdP

An archived SSO provider is matched to the provider of the same name here. When the two sign in through different IdPs (another OIDC issuer, SAML entity ID, or LDAP server and base DN; a trailing slash of an OIDC issuer and the case of its scheme and host do not count), the provider here is no longer rewritten in place with its accounts still bound to it. A replacing restore removes it and creates the archive's provider: the accounts it opened here that the archive does not bind itself are left without provider, as orphans of its IdP, and its SSO sessions are closed. A merge keeps the provider here unchanged and does not restore the archive's: the accounts the archive binds to it come back as orphans of the archive's IdP. Each case adds a warning starting with `sso_providers:` and naming the provider to the restore report and the log, and a sign-in refused on such an account describes it in the audit log as having `no provider (orphan of '<IdP>')`. A provider created later for that same IdP takes these accounts back at their next sign-in; otherwise use **Link to SSO** on each account, with a provider of the IdP the person signs in through. A provider of the same IdP written otherwise is updated in place, as before.

### Trust store: private keys removed, certificates only

An entry of the trust store whose file held a private key next to its certificate kept that key in the database, and every account allowed to read the trust store could read it through the API, the exports and the backups. At the first start after the upgrade, the key is removed from each such entry; the entry keeps its identifier and its certificates, and the log and the audit log name every entry cleaned (identifier and name, never the key). Treat each key named there as compromised: revoke the certificate it belongs to and replace it. Backup archives made before the upgrade are not rewritten and may still carry such a key: restoring one removes it again, but protect or delete the old archives. A trust store import or `POST /api/v2/truststore` that carries a private key is now refused with `400`, and `certificate_pem` in the API, the exports and the backups holds certificates only. Two answers change with it: an entry whose first certificate reads but which also holds a block that is not a certificate, or one left open, is refused with `400` instead of being stored with its first certificate; and the PEM export answers `400` (`No valid certificates to export`) instead of `200` when no selected entry holds a certificate.

### Deleting a CA a setting names

As for the default SCEP CA, deleting a CA chosen as the default ACME issuing, EST, TSA, WSTEP, XCEP or trusted mTLS CA, or reached through an EST label, is now refused with `409` and a message naming the setting, in a single and a bulk deletion: choose another CA in that setting, or clear it, then delete. An ACME issuing CA setting that already names a deleted CA refuses the orders it would sign (`serverInternal`, the order stays `ready`) instead of signing them with the first CA: choose the CA again in the ACME settings.

### An ACME issuing CA that cannot sign refuses its orders

An order for an ACME domain whose chosen issuing CA has no private key or is offline was signed by the default ACME issuing CA, and an order for a default CA without a private key by the first CA able to sign. Such an order is now refused (`serverInternal`, the order stays `ready` and the client may retry), and the log and the audit name the CA: choose a CA able to sign for the domain in the ACME domain settings, or as the default in the ACME settings, or bring the CA back online. Only when no CA is chosen at all does the first CA able to sign issue the certificate, as before.

### SSO role mapping reads more groups

OIDC role mapping rules now also match the `groups` and `roles` of the ID token validated for the login, and a `roles` claim no longer hides `groups`; SAML matching is unchanged, except that an assertion repeating an attribute name is now accepted with all its values, and the LDAP changes are in the next note. A user no rule matched before may now be admitted, or, with *Sync role on each login*, get a higher role at the next sign-in: review the mapping rules of OIDC providers before upgrading.

### LDAP role mapping compares group names as the directory does

Rule keys and required groups now compare with the directory's group names ignoring case, edge spaces and the length of inner space runs, and groups are read whenever a provider has rules or required groups, even without a group filter: a rule can match a group it missed before, so review the rules of an LDAP provider and check a few users with *Test Mapping*. A provider saved with two keys equal in that sense keeps signing in (both rules apply, the highest-privilege role wins), and saving it with that mapping is refused until one key is removed.

### SSO: Link to SSO moves accounts, a shared email is refused

`POST /api/v2/users/{id}/link-sso` now accepts an account already linked to a provider or left without one (it answered `400` before): it moves the account, or clears its SSO identity when the provider is the same, and closes the account's sessions. A sign-in whose email belongs to an account of another provider or left without provider by another or an unknown IdP (after a restore, for instance), or to an account an administrator linked to this provider while the OIDC IdP marks that email unverified, is now refused (`sso_email_conflict`) instead of receiving a second account with the default role: use Link to SSO on that account if it is the same person, or create an account under the name the provider sends and link it with its local password removed. An email shared with a local account still gives the SSO identity an account of its own. A provider with no role mapping rule and no default role now refuses with `sso_no_default_role` (it was `sso_unmapped`). Forgot password no longer sends a reset link to an account linked to an SSO provider that has no local password (the answer is unchanged), and a reset link such an account holds is refused: its provider alone opens it. An SSO account that kept a local password keeps the reset.

### A restore signs out every session, the restoring one included

After a successful restore, every session opened before it is refused, whatever the session store, including the session of the operator who ran the restore: sign in again once the restore has completed. A script that restores through the API with a session cookie needs a new sign-in before its next call; an API key is not a session and is kept or replaced as the archive says. A failed restore, or an archive that carried no data, signs nobody out.

### `-fips` Docker image: the FIPS module is checked against the build

With `UCM_FIPS=1`, the `-fips` image now refuses to start when its `fips.so` differs from the one installed when the image was built, or when the record of that build (`/usr/share/ucm/fips-module.mac`) is missing or malformed. An image derived from the `-fips` image that replaces or modifies `fips.so` no longer starts in FIPS mode: build it from the UCM sources instead, or use the published `-fips` image unchanged. FIPS mode also refuses to start when `OPENSSL_MODULES` is set to anything but the absolute path of the directory of the checked module. The standard image is not affected.

### Upgrading to v2.243

Several fixes change what an existing installation does once upgraded. The CHANGELOG lists them under **Upgrade notes**; before upgrading:

- Back up `audit-chain.keys` with `master.key` from now on (same directory), and on Docker Compose follow the `ucm-config` volume steps below.
- Review custom roles and their assignments, and the members of the default Certificate Operators and Auditors groups: they now grant their permissions.
- SAML: set the admin Base URL and check that the IdP matches `/api/v2/sso/saml/metadata` and that its clock is within five minutes.
- Check policies (notification e-mails, 50-name maximum now applied to ACME and the other protocols), ACME "Allow wildcard" per domain, discovery profile notifications and Reports > Schedule.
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

**No breaking changes for typical deployments** — safe to upgrade directly.

**ACME proxy — loopback upstreams now rejected.** The ACME proxy's upstream calls (directory, nonce, signed POST) now go through the same SSRF-hardened HTTP path as the ACME client: cloud-metadata and **loopback** targets are rejected. If your proxy upstream directory URL points at `localhost` / `127.0.0.1` (e.g. a self-referencing test setup), the proxy directory endpoint will return an error after upgrade. Point it at a routable address instead (a LAN IP or hostname — RFC1918 and `.lan`/`.local` remain fully supported). Regular upstreams (Let's Encrypt, internal CAs on LAN addresses) are unaffected.

**SoftHSM provider config normalized automatically.** Migration 057 rewrites legacy `library_path`/`pin` config keys to `module_path`/`user_pin` on all PKCS#11 providers; the `SoftHSM-Default` provider's *Test connection* works again after upgrade with no manual action.

### Upgrading to v2.56 from v2.5x

**No breaking changes** — safe to upgrade directly.

**Fixed in v2.55–v2.56:**
- Certificate subject/issuer fields now use standard RFC 4514 format (CN=, C=, O= instead of verbose names)
- Existing certificates with wrong format are auto-corrected by migration on startup
- ACME/CSR-signed certificates now include Extended Key Usage (`serverAuth`) — fixes Edge/Chrome rejecting certs
- CSRs with empty subject (common from ACME clients) now get CN populated from SAN

**Note:** Existing ACME certificates need to be re-issued to benefit from the EKU fix.

### Upgrading to v2.52 from v2.48–v2.51

**No breaking changes** — safe to upgrade directly.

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

**No breaking changes** — safe to upgrade directly.

> **Note:** UCM switched from Semantic Versioning (2.1.x) to Major.Build versioning (2.48) starting with this release. The version jump from 2.1.x to 2.48 is intentional and expected.

**New in v2.48:**
- Comprehensive backend test suite (1364 tests, ~95% route coverage)
- ucm-watcher system for safe service restarts and auto-updates
- Experimental badges for untested features (mTLS, HSM, SSO)
- TOTP 2FA login flow with QR code setup
- Auto-update mechanism via GitHub releases

**Auto-update (DEB/RPM):**
UCM can now check for and install updates automatically. The ucm-watcher systemd service monitors signal files:
- `/opt/ucm/data/.restart_requested` — triggers a service restart
- `/opt/ucm/data/.update_pending` — triggers package installation + restart

No manual action required — updates are triggered from the Settings > System page.

### Upgrading to v2.1.0 from v2.0.x

**No breaking changes** — safe to upgrade directly.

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

No action required — all migration happens automatically.

### Upgrading from v1.8.x to v2.0.x

**Major version upgrade** -- data is automatically migrated.

- Database path moved from `/var/lib/ucm/` to `/opt/ucm/data/`
- Frontend replaced: HTMX -> React 18
- Authentication: JWT -> session cookies
- A backup is created automatically during upgrade

Steps:
1. Standard upgrade procedure (install new package)
2. No configuration changes required
3. Check logs: `journalctl -u ucm -n 50`

---

## Troubleshooting

### Upgrade Failed - Service Won't Start

```bash
# Check logs
sudo journalctl -u ucm -n 100 --no-pager

# Common fixes:

# 1. Permission issues
sudo chown -R ucm:ucm /opt/ucm/data
sudo chown -R ucm:ucm /var/log/ucm

# 2. Missing dependencies
sudo apt-get install -f     # Debian/Ubuntu
sudo dnf install -y ucm     # RHEL

# 3. Database corruption
sudo systemctl stop ucm
sudo cp /opt/ucm/data/backups/ucm-pre-upgrade-*.db /opt/ucm/data/ucm.db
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
4. Ensure enough disk space for backup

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
