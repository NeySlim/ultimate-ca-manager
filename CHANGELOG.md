# Changelog

All notable changes to Ultimate Certificate Manager will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Starting with v2.48, UCM uses Major.Build versioning (e.g., 2.48, 2.49). Earlier releases used Semantic Versioning.

---

## [Unreleased]

### Added

- ACME server, client and proxy: account keys can be post-quantum, ML-DSA-44, ML-DSA-65 or ML-DSA-87 (RFC 9964); see [UPGRADE](UPGRADE.md#upgrading-to-v317) before using one (#539).
- Code signing: a CI signs Windows programs (EXE, DLL, MSI) with a key bound to a signing profile, set up in **Enrollment > Code Signing**; the private key stays in UCM and every signature is recorded; see the [admin guide](docs/ADMIN_GUIDE.md#code-signing) (#537).
- ACME client: **Change the key** replaces the key of an account at its CA, with the key type you choose, and the account stays (RFC 8555 §7.3.5); see the [admin guide](docs/ADMIN_GUIDE.md#changing-the-key-of-an-account-at-a-ca).
- ACME client: an order with manual DNS copies all its TXT records at once, as BIND zone lines to import into your DNS (#538).

### Changed

- Backup: merging an archive keeps the key an ACME CA account has here, since an archived key may have been replaced.
- SQLite: the SQL dump leaves out the private keys that never leave UCM, a SCEP RA's included; an encrypted backup carries them (#537).

### Fixed

- Reports and exports: large reports, exports and mailed attachments no longer stall the server (over 20 seconds for a 100,000-certificate PDF); an export cut by a restore now fails.
- ACME server and proxy: a request signed with an algorithm UCM does not accept is answered `badSignatureAlgorithm` with the accepted ones (RFC 8555 §6.2), no longer `malformed` (#539).
- ACME server and proxy: a key sent with any private member is refused, `badPublicKey` (an account UCM already has keeps working by its URL), and a key change with an invalid inner payload is `malformed`; some were accepted or got a server error (#539).
- ACME client and proxy: a 404 or a page from a firewall or a maintenance no longer closes an order, nor lets the cleanup delete the key of a certificate the CA may have issued; only an ACME answer does.
- ACME client: registering an account fails, and changes nothing, without the address of the account or with one that is not valid; a web page in its place erased the address and was announced as a success.
- ACME client: a certificate of two days or less is renewed 15 hours before its end, no longer in its last third: a 24-hour one could have a single try.
- ACME client: automatic renewal no longer waits for an unfinished order past a third of the certificate's remaining life, nor in its last 9 hours: a 24-hour or 6-day certificate could expire first.
- ACME proxy: when UCM cannot use the key of the CA account, clients get `serverInternal` without that account's name; the reason is in the log (#539).
- Interface: on a slow session check, the page asked for loads first, no longer after the code of the whole menu.
- Work queue: reading it, as every page does, holds the server about half as long; with 100,000 certificates on PostgreSQL it could take 25 seconds and now takes under one.
- Work queue: a CA in CA/Browser Forum mode no longer adds four database queries to each reading, on every page.
- PostgreSQL: UCM turns the JIT off on its connections; with 100,000 certificates, the expirations chart and the list of certificates to renew took 2 to 4 seconds, now under 0.3 (see the [admin guide](docs/ADMIN_GUIDE.md#postgresql-backend)).

## [3.16] - 2027-01-01

### Security

- Availability: one crafted request could keep UCM busy for a minute or more, in some cases without signing in. What a request makes UCM compute is now limited before the work starts; see [UPGRADE](UPGRADE.md#upgrading-to-v316).
- Import and tools: limits on private keys, password derivations, PKCS#12 entries and CAs of the same name; a key is checked once, when it is stored.
- ACME, OCSP, SCEP, SAML sign-in, Windows enrollment and the SSH host agent: limits on the size of a request and on what it lists.
- Signatures: RSA keys with a public exponent over 256 bits (FIPS 186-5) and DSA keys over 3072 bits (FIPS 186-4) no longer verify one; stored CAs with such a key keep their chain.
- Passwords: the strength check refuses more than 4,096 characters, and a reset checks the link before it reads the new password.

### Added

- ACME client: an issued order shows its certificate to copy, and **Copy Key** puts its private key on the clipboard, never on screen, with the right and audit entry of the download (#534).

### Fixed

- Interface: a PEM line is no longer cut in two, on ACME orders, certificates, CAs, signing requests, approvals and SCEP requests: the detail panel opens wider for it unless you set its width, and a narrow frame scrolls sideways, from the keyboard too (#534).
- ACME client and account: **Download with key** (was **With Key**) and the key of a client certificate are no longer offered when UCM does not hold the key; the file came without it (#534).
- Interface: the checkbox column of an empty list no longer widens (discovered certificates, trust store).
- Interface: **Copy the common name** of a certificate and the copy of system log lines now also work over plain HTTP (#534).

## [3.15] - 2026-12-31

### Security

- HSM: deleting a key no longer destroys the key of a CA, whether seen through another provider, another version or the same identifier; the deletion is refused.
- HSM: signing by API with a CA key, or with one UCM cannot tell from it, is refused; a key a CA already holds is no longer offered or attached again.
- HSM: a key is no longer deleted on a public key the module stopped giving; signatures of keys recorded by earlier versions, and Google Cloud KMS answers, are now verified.
- ACME server: an authorization granted by auto-approval stops being used once the domain is no longer auto-approved; it lasted up to 7 days and could revoke others' certificates.
- Sign-in: an unfinished sign-in (SSO return or second factor) now expires after 30 minutes instead of 24 hours.
- Screen lock: after the password, the second factor must follow within 30 minutes; it could follow at any time.
- Import: a PEM file built to be slow to read can no longer block UCM for a minute; it is read in one pass, 5 MB at most.

### Added

- Discovery: a run shows what happened to each host, with filter, search and CSV or JSON export (#531).
- Discovery: a found certificate shows problems, TLS details, chain and PEM, and can be saved or imported, alone or in bulk (#531).
- ACME client: after the CA refuses a key, **Choose another key** finishes the same order or renewal; **Send the same request again** keeps it (#534).
- Export: an incomplete chain is named before download and in the headers `X-Chain-Incomplete` and `X-Chain-Missing-Issuer`; `require_chain` refuses it (`409`).
- Deployments and HTTPS settings: a missing CA of the chain is named, in the push result, the audit log or when choosing UCM's certificate.
- Certificate import (API): the answer lists the CAs of the file (`file_cas`) and `import_chain=true` adds them with the certificate (needs `write:cas`).
- ACME: client, proxy and server orders show their key and CSR, to copy or download; the request form warns about Brainpool and ML-DSA keys (#534).
- API: CRL metadata carries `crl_number_text` and `base_crl_number_text` as decimal strings.

### Changed

- Interface: help texts, warnings and confirmations are shorter, with the consequence first, and steps are drawn as lists.
- API: `help` is absent from 17 DNS provider credential fields, where it only repeated the label.
- ACME client: after `badCSR` the order waits for another key; after `malformed` or `badPublicKey`, renewal retries once a day at most (#534).
- ACME client: the first refused renewal request is e-mailed to the failure recipients, and deleting an order with a sent key is audited (#534).
- Tools: the SSL Checker checks 4 hosts at once, and retries a busy name resolver instead of showing the host as failed (#531, reported by @Justman100, by @Hemsby).
- Discovery: results are written during the scan, and certificates entering UCM read "In inventory" sooner (#531).
- Approvals: ACME certificate requests list the names not proven because their domain is auto-approved.
- HSM: creating a CA checks the key signs first, and a missing public key is reported as `409` (`public_key_missing`).

### Fixed

- API keys: non-administrators can create Full Access, Read Only and Read & Write keys again; keys can hold `export:audit` (#536).
- Certificate import: the certificate with the private key, or the one that issued no other, is kept, whatever the file order.
- Import over a stored certificate now keeps the replaced one, with its key, among the previous versions.
- Webhooks, deployments and approvals: events are no longer lost when the database cannot be written; they wait on disk.
- Webhooks and deployments: a delivery is no longer sent twice on a busy SQLite, and **Deploy now** no longer holds the database.
- Deployments: a push or SSH test now has 150 seconds, a webhook 30 seconds; other addresses are not tried after that.
- Deployments: testing an SSH target without SFTP says what to enable instead of a bare `500`.
- Errors: refusals in dialogs and long messages are always visible, on phones too.
- ACME client: a finalization with an unclear answer or a `404` no longer loses the key while the CA may have issued the certificate (#534).
- ACME client: a refused or stuck order no longer blocks renewal, and slow validations keep their order and DNS or HTTP records (#534).
- ACME client: **Finalize** refusals are recorded on the order, and **Download Cert** and **With Key** include the chain and key (#534).
- HTTPS and exports: chains are completed from the trust store, including UCM's own certificate, CA files and recovered keys.
- HSM: Google Cloud KMS keys can create a CA and sign, listed by version; tested against the published API, not a real account.
- HSM: Google Cloud KMS syncs and new keys no longer block the database, deleting a key destroys its version only (every version for a symmetric key), and orphaned keys are audited.
- HSM: syncing no longer replaces a key pair by a secret key of the same identifier, or lists symmetric keys as pairs.
- HSM: a disabled Azure key (`409`, `key_disabled`) or a missing OpenBao mount or namespace is now reported, not read as an empty one.
- HSM: in FIPS mode, unapproved OpenBao or Vault key types are no longer listed.
- Discovery: unanswered or malformed names no longer stall other name lookups or fail a scan; the SSL Checker answers `503` beyond 6 pending lookups (#531).
- Discovery: **All** counts endpoints in error, and "In inventory" no longer stays on a replaced certificate (#531).
- Restore: a running scheduled task no longer fails or resends, and a malformed reference is refused by field name before any change.
- Approvals: the approver's account and rights are read again when the vote is recorded.
- Tools and reports: on a phone, SSL Checker results and report previews show again (by @Hemsby).
- HTTPS: UCM never writes a certificate or chain its own TLS listener refuses, which left it without HTTPS; a CA too weak is left out and named, and a refused renewal raises an alert.
- Export: a chain takes the issuer still valid before an expired one with the same key.
- Import: an older certificate no longer replaces a newer one (`409`, `newer_certificate_held`); Smart Import stores it apart.
- Revocation: a previous version is announced revoked only once its CRL lists it, or OCSP answers when its CA has no CRL; the others are in `previous_unpublished`.
- Forms: a key algorithm the policies or FIPS mode withdraw is no longer sent while another one is shown.
- Backups: the percentage beside the free disk space is the free share; it was the used one.
- CRL: an uploaded CRL without a number shows "—" instead of a number it does not carry.
- Interface: the authority hierarchy shows three levels at 1440 px, long deployment buttons stay on screen and large CRL numbers are exact.
- Scheduler: one busy SQLite pass logs a warning, not an error.
- Startup: SQLite no longer logs a harmless `KeyError` traceback (#532, by @Hemsby).

## [3.14] - 2026-12-29

### Security

- Compromised keys: a key revoked for key compromise, or the key of a CA revoked for CA compromise, is never certified again, on any path: issuance, CSR signing, renewal, approvals, ACME server, client and proxy, EST, SCEP, Windows enrollment, Microsoft CA requests, SSH and CAs. A certificate that carries such a key is no longer renewed: issue another one with a new key, deploy it, then revoke it.
- Compromised keys: a revocation for key compromise names the other certificates still valid on the key.
- EST, SCEP and Windows enrollment: a certificate whose key was revoked as compromised, through another certificate, can no longer renew, nor sign in to EST. A renewal already approved is closed before its delivery.
- SCEP and Windows enrollment: the renewal of a certificate no longer gives an extended key usage it lacks, unless the template sets the usages. A device could turn a client certificate into a server or a code signing one.
- CAs: revoking a CA for a key compromise also revokes the other certificates of its key that UCM can revoke, those it had before and its cross-certificates, which stayed valid until now. For the other reasons, UCM names them and lets you choose.
- CAs: a CA whose key is recorded as compromised no longer takes another certificate of that key, whatever the import or installation used, and no renewal request is made for it. One still valid from a CA whose key UCM holds is attached beside the CA so that you can revoke it, and never served. An external CA is no longer created on an HSM key recorded as compromised.
- CAs: deleting a CA no longer loses the revocations it made. They are kept until each certificate expires, the window says how many, and a CA imported again with the same name and key lists them on its next CRL.
- CAs: UCM no longer presents a cross-certificate of a revoked CA or of a compromised key, in chains, protocols, deployments and AIA addresses.
- CRL: every entry of an uploaded CRL is kept as a revocation, even when UCM does not hold the certificate. A listed certificate shows as revoked, OCSP answers revoked and an mTLS sign-in with it is refused; a cross-certificate or a replaced CA certificate it lists is revoked too.
- CRL: the first CRL UCM signs once a CA gets its key lists every revocation of the CRLs uploaded before, under a higher number. These entries were lost.
- CRL: an uploaded CRL that misses a revocation UCM knows is installed only once confirmed. UCM names what is missing.
- Restore: a backup no longer makes a certificate, a CA, a cross-certificate or an SSH certificate revoked since valid again. The report counts and names the revocations the backup does not carry.
- Restore: a CSR or a CA restored as it was before a renewal or a signature no longer comes back revoked by the revocation of the certificate received since, which stays on the CRL.
- Restore: a hold made by an uploaded CRL ends when the CRL served no longer lists it, even when a backup brought it back. A hold decided in UCM is never lifted by a CRL.
- Backup: the uploaded CRL each CA serves is in the backup, so a new server distributes it at once. A restore never brings back a CRL older than the last one published here.
- CRL: when an uploaded CRL cannot be read, UCM says that this is why it signs none, and accepts a newer one, with a warning that the revocations the unreadable one alone listed are unknown. An entry it cannot read, or a serial number of more than 100 digits, no longer stops the others.
- EST: a device that authenticates with a certificate obtains only names its own certificate carries, and no key usage it lacks. The new setting **Names a certificate may request** restores the previous behavior.
- EST: the sign-in certificate of a disabled account, one disabled for sign-in, and a certificate its renewal replaced are refused.
- Approvals: the creation of an intermediate CA and a cross-signing wait for approval when a policy of the CA that signs requires one. Both were signed at once.
- Approvals: an approval no longer counts once its author is disabled, deleted, or has lost the right or the approver group, and an open request of a disabled account waits while it is disabled.
- Approvals: the approver was not told of an intermediate CA, nor of usages and extensions a CSR or a template brings, such as OCSP response signing. The details and the decision window now describe the certificate as its issuance builds it, for every kind of request, renewals included, and UCM signs nothing else than what was read; the e-mail names a CA and the usages that act for others.
- Approvals: a template or a policy changed, or a CA replaced, while a request waited changed what was issued without a word. The request now says what changed, the approvals given before no longer count, and an approved request keeps the terms of its decision.
- SCEP: a request waiting for manual approval that no policy holds showed its names only. It now shows everything its certificate will carry, usages for code signing included, and approving it signs nothing else.
- HSM: a refused PIN is tried once, so UCM can no longer lock a module by asking again: the provider is then suspended on every node and across restarts, until the PIN is changed or **Retry** succeeds. A cloud key service is suspended only when it names the credentials as wrong or expired, not for a missing right or an outage.
- HSM: a certificate, a CRL, an OCSP answer, a timestamp or an SSH certificate is issued only when the public key of the CA verifies what the module signed.
- SSO: a switch of a provider sent as the text `"false"` through the API turned it on, the second factor and the sign-in started by the identity provider included. It takes `true` or `false` only.
- API: API keys, policies, webhooks, users, roles, groups, SSO providers and the settings of the enrollment protocols refuse a field they do not know or a value of another type. A misspelled source address list, rule or switch is no longer saved without effect.
- ACME server: turning on **Revoke old certificate after renewal** with the certificates already replaced no longer goes round an approval policy. For anyone but an administrator, those a policy holds stay valid, and are counted.
- API keys: a key whose stored source addresses cannot be read is refused from every address, and the system log says why.
- API: `expires_days` of an API key and `expires_in_days` of an ACME EAB credential refuse a value that is not a whole number of days; some gave a key or a credential that never expires.
- Webhooks: a webhook limited to a CA receives the events of that CA only. Events tied to no CA were sent to it as well.
- Import: analyzing a file needs the right to write certificates, as the import does.
- CAs: importing a CA certificate with the name of a CA already held but another key replaced that CA, and its private key was lost. The import is now refused; `replace_key=true` replaces the key on purpose, with the right to delete CAs when that CA has its key here or issued certificates.
- PostgreSQL whose time zone was not UTC: the revocation of a CA or of a cross-certificate could still leave the CRL hours before it expired. The upgrade puts these records right too.

### Fixed

- Revocation: UCM no longer says only that a revocation succeeded when clients cannot learn of it. The message, the certificate, the CA, the CRL page and the audit log say that it is not published, why, and what to do.
- CRL: the scheduled task reported a success when a CRL could not be signed. The run is now failed and names the CAs, and the CRLs of the others are still published.
- CRL: a revoked certificate stays on the CRL until a CRL issued after its expiry has listed it (RFC 5280 section 3.3), on delta CRLs too.
- CRL: a cross-certificate revoked under a CA deleted then imported again was missing from the first CRL signed.
- CRL: the lists of CAs with revocations not published are read much faster with many CAs.
- CRL: an uploaded CRL numbered by date and time, such as 20261229101500, is now accepted, backed up and restored on PostgreSQL as on SQLite. A number above 9223372036854775807 is refused with the reason instead of an internal error.
- CRL: an offline CA given its key back signs its CRL at once when revocations were made meanwhile, and the interface accepts a CRL up to 10 MB, as the server does.
- CAs: the certificate a CA had before a renewal, an import or a new installation is kept. The OCSP responder of its issuer answers for it until it expires, where it answered `unknown`, and the CRL lists it once revoked.
- CAs: a new certificate installed on a revoked CA was shown as revoked and listed on the CRL of its issuer, though nobody had revoked it. Every import and installation now follows one rule: the new certificate is valid, the old one stays revoked.
- CAs: a CA whose files could not be written, a full disk for example, was reported as failed though it was created. The next file check writes them.
- CAs: **Take Offline** shows when the CRL of the CA ends, or that it has none, and can publish a long one first. UCM cannot sign one while the CA is offline.
- CAs: deleting a CA whose key is in an HSM says that the key stays there and can still sign, where the window said that nothing could.
- Renewals: the start and the end of a renewed certificate were read from the clock on either side of the generation of its key, so it could last seconds less than asked. It now lasts exactly what was granted.
- Renewals: a certificate a device already renewed through SCEP, EST or WSTEP no longer raises expiry alerts, and renewing a certificate of a Microsoft CA no longer overwrites the key UCM holds for it.
- Key recovery: a request opens the key it was made for, even when the certificate is renewed between the approval and the download.
- Certificates: the automatic deletion of expired revoked certificates no longer deletes a certificate whose key recovery is under way.
- Certificates: a server certificate for a one-word name such as `nas` carries it as a DNS name when no alternative name is given, and the form shows it before the issuance.
- Certificates: the search of the certificates and signing requests, and the global search, find an alternative name: DNS, IP, email, URI or UPN. The URI of a certificate issued over EST or Windows enrollment is recorded from now on.
- Certificates: exporting more than 100 certificates in PEM works, up to 10,000 in one file.
- CAs, trust store and discovered certificates: the details showed a wrong serial number when its hexadecimal form holds digits only, `0A` for `10`; the certificate itself was right.
- Public certificates: an order with manual DNS shows the TXT record and waits for **I have added the record**, as long as the CA keeps it open and across a restart. It was sent after two minutes, ready or not, and lost.
- ACME proxy: a certificate says that its client renews it, and which one replaced it. It no longer stays in **To handle** as a manual renewal.
- Approvals: deleting an account, a policy or a certificate, or restoring a backup that removes one, no longer deletes the decided requests and their votes: they stay readable, under the names of the time.
- Approvals: on SQLite, the number of a deleted request or policy is no longer given to a new one.
- Approvals: a certificate issued after an approval is written to the audit log as `certificate_created`, like one issued directly.
- Approvals: the review step of the issue form no longer tells an administrator that an approval will be asked.
- Approvals: the list reads each policy, account and template once, instead of once per request, and a duration stored as no number no longer makes its answer invalid JSON.
- EST, SCEP and Windows enrollment: a renewal tells apart two alternative names of type otherName that hold the same value under different types.
- SCEP: a device that sends its request again while the certificate is being signed receives that certificate instead of a failure.
- SCEP: a certificate the database could not record is no longer reported to Intune as a refusal, and the text of the database error is no longer sent to Intune nor written to the audit log.
- EST: a request held for approval is checked again when it is approved, and closed when its client certificate can no longer be used.
- HSM: a slow module no longer stops the whole of UCM. Each call has a time limit, requests wait their turn, most of them without holding a database connection (an approval, and a renewal on PostgreSQL, keep theirs), and pages, sign-in and the CAs with a software key go on meanwhile.
- HSM: a failure gives its cause (refused PIN, no answer in time, unreachable module, missing key, wrong key) instead of a generic error, and the page shows the new state of a provider after a failed test or sync.
- HSM: editing a provider created by the API without `tls_skip_verify`, `mount_path`, `location` or `use_managed_identity` asked for its secret again though nothing had changed. A default value sent or left out is now the same.
- HSM: on a phone, a long error of a provider widened its panel and cut the text on the right.
- Import: a large file no longer stops UCM from answering. Each private key is read once, the other requests are served meanwhile, and the certificates are written together at the end.
- Import: a cross-certificate a CA already has is reported as held, with that CA, instead of refused: `ca_held` for an OPNsense import, `cross_certificate_held` for a file.
- Sessions kept in files (SQLite without Redis): past 500 sessions, UCM closed some that were still valid. Only expired sessions are removed now.
- Restore: in a merge, a certificate or a CA renewed, signed or completed since the backup keeps its certificate, and a key the backup does not hold is kept. The backup overwrote or emptied them without a word.
- SSH: the setup script of a user CA adds its key to the ones the server already trusts instead of replacing them. Every setup script writes its lines outside any `Match` block, checks what sshd reads, and puts the previous files back with an error when a check fails.
- SSH: the command shown at the end of the host setup script runs once pasted. Its line endings held one backslash too many.
- Messages: a warning, such as a revocation that is not published, stays on screen for its whole time. A success or the event of the same action replaced it at once, and only the last of several warnings was seen.
- E-mail: alerts that are on without a mail server can be switched off from the page.
- API: what `GET /api/v2/system/security/rate-limit` answers can be sent back with `PUT`.
- Alerts: an address the mail server refuses is recorded as a failure and told again at the next pass, and **Check Now** names it. It used to be recorded as sent.
- Alerts: an expiry threshold set further ahead than the retention of the history could be announced again after 30 days.
- Settings: a session timeout of 0 or below no longer locks everybody out, and a setting that is not a number no longer breaks the settings page. Such values are refused when saved, and read as the default when already stored.
- Settings: turning a service off with the text `"false"` through the API no longer turns it on. A switch takes `true` or `false` only.
- Backup: the window said that an archive holds all data. It now says that the keys held in an HSM and the audit log are not in it, and the page says that the archives are lost with the server until you download them.
- Upgrade: for two certificates that share a serial number, UCM asked to revoke one, which revoked the one in service too. The message and the guide now ask to renew it first.
- Upgrade guide: going back to 2.254 loses the revocations made since. The guide says so, keeps the newer database aside instead of overwriting it, and lists what to revoke again.

### Changed

- Renewals: renewing a certificate no longer revokes the one it replaces nor deletes its key. It is kept as a **previous version**, and by default revoked only once every deployment uses the new one and has reloaded its service. Without a deployment that can prove it, it stays valid until its end, and the window says so.
- Renewals: Renew, the renewal of a selection, the automatic renewal settings and the deployment assistant let you choose what becomes of the previous version: revoke it once the new one is deployed, after a number of days, or now, or keep it until its end. A request for approval shows the choice to the approver.
- Approvals: a request to revoke a renewed certificate shows its previous versions still valid, and the approval revokes those only. Where a policy submits revocations to approval, a renewal by an operator keeps the previous version, that of a public certificate included.
- Public certificates: **Revoke old certificate after renewal** waits for the deployments that can prove the new certificate is in use. Without one, the previous version is revoked at once, as before.
- Revocation: revoking a certificate also revokes its previous versions still valid, unless you say otherwise.
- CAs: the revocation of a CA waits for approval when a policy of any CA whose CRL will list it requires one, and the request lists the certificates it revokes and those left valid.
- CAs: detaching a cross-certificate still valid says that clients keep accepting it, and offers to revoke it instead. Asking an export for a chain through a revoked one is refused with `400`.
- Approvals: an account with open requests can be deleted, which cancels them with the reason. A group that approves the requests of a policy cannot be deleted while the policy names it.
- Audit log: a line for each approval request, vote, refused vote, rejection, expiry and cancellation, and the value before and after for the changes of a policy, of the role or state of an account, and of the rights and members of a group or a role.
- Audit log: EST enrollments name the certificate the device presented, and the requests refused to a client certificate are recorded with the name and the cause.
- HSM: a request a module cannot serve answers `503` or `409` with the cause in `details.cause`, instead of `500`, and OCSP answers `tryLater`. PKCS#11 calls to the same library take turns.
- HSM: an approval that an HSM made fail names the cause too.
- Settings: a refused setting answers 400 with the field, the value received and what is expected, and nothing of the request is saved. This covers the protocols, CRL, e-mail, notifications, backup schedule, automatic renewal, audit, syslog, alerts, updates, rate limits, mTLS and reports.
- Alerts: the e-mail about failed automatic renewals is sent once per failure instead of at every pass, to the recipients of the expiry alerts when it has no address of its own.
- History: UCM keeps the last delivery of each deployment, and the record of the alerts sent for a certificate or a CA still valid, whatever the retention.
- Webhooks: the CA of a webhook is chosen in a list.
- Lock screen: the lock screen, its help, the API messages and the audit log say security key, as the sign-in page does, where they said passkey (#528, #529).

### Added

- Certificates: the details list the previous versions with their serial, dates, state and planned revocation, which can be cancelled. Each one can be opened, downloaded, revoked, and its key exported or recovered with the usual rights.
- Certificates: the expiry alert follows the previous version while nothing proves its replacement, and discovery recognizes a server that still serves it.
- Certificates: the **Authority Key Identifier** shows the issuer and the serial number it names, when it carries them, in the details of certificates, CAs and discovered certificates and in the certificate decoder, which did not show the extension at all (#527).
- CAs: the details have a **Revoke** button for each cross-certificate, and list the replaced certificates with their state, a download and a **Revoke** button.
- CAs: reissuing a root with the same key links to the certificates that keep its old serial number, the first 100, instead of only counting them (#527).
- CAs: the guide explains how to have the root trusted on Windows, Firefox, macOS, iOS, Android and Linux, linked from the details of a root and from the end of **Set up a PKI**.
- **To handle** and the bell show what UCM gave up on, with its cause, until it is settled: an automatic renewal, a deployment, an order to a public CA, a revocation not published, an HSM suspended or unreachable. A failed deployment can be retried from the row.
- **To handle** says when the alerts reach nobody: no recipient, no mail server, or an address the mail server refuses.
- Alerts: CAs have their own expiry alerts by e-mail, 365, 180, 90, 30, 14, 7 and 1 days before their end, set in **Settings** > **E-mail and alerts**.
- Alerts: one e-mail when a deployment fails its last attempt, and one when the renewal of a public certificate has failed five times.
- Webhooks: events `ca.expiring`, `ca.expired`, `certificate.auto_renewal_failed` and `deployment.failed`.
- CRL: the revocations to make where the key of a CA is kept can be downloaded as CSV from the CRL page.
- HSM: a time limit per call for each provider, 15 seconds by default, and the audit events `hsm_provider_suspended`, `hsm_provider_unavailable`, `hsm_provider_recovered` and `hsm_provider_retried`.
- API: `old_certificate` and `old_certificate_days` on renewals, `GET /api/v2/certificates/{id}/versions`, `DELETE /api/v2/certificates/{id}/planned-revocation` and `revoke_previous` on a revocation, whose answer gives `previous_revoked`, `previous_not_revoked` and `same_key_certificates`.
- API: `GET /api/v2/cas/{id}/key-certificates`, `POST /api/v2/cas/{id}/key-certificates/revoke`, `GET /api/v2/cas/{id}/crl/missing`, and `certificates` on the revocation of a CA. Certificate, CA and CRL answers say whether a revocation is published (`revocation_publication`, `unlisted_revocations`, `signing_block`).
- API: `POST /api/v2/hsm/providers/{id}/retry`, `certificate_names` in the EST settings, `ca_alert_days` in `/api/v2/system/alerts/expiry`, and the cause of a failure on the rows of the overview queue.

## [3.13] - 2026-12-27

### Added

- Webhooks: a payload template per webhook (**Custom payload**, `payload_template` in the API) sends the JSON body the receiver expects, with the event, a readable summary and any field of `data`. Without one the body is unchanged (#526).

### Changed

- Navigation: a side menu in groups replaces the Modules menu, the pinned pages and the status bar. It folds to its icons, opens over the page on a phone, and counts the approvals you may decide and the certificates to renew by hand.
- Navigation: pages that go together are tabs under one title: users, groups and roles; approvals and key recovery; certificates and user certificates; the audit log and the system logs; the three SSH pages. Former addresses still work.
- Navigation: a page, its browser tab, its help and its chapter of the guide bear the name of its menu entry, where **Timestamping** opened "TSA" and **Import and export** opened "Operations". The search of the pages and that of the guide still find the former names, and the messages that send to a page give its new one.
- Details open beside the list, or over the page when there is no room, one object at a time; **Keep open** keeps several certificates. The main action sits beside the name of the object, for a CA in a bar that stays in view, and the rest is in one ⋯ menu, the same everywhere, dangerous actions last. The interface and its help call it the detail panel, no longer the inspector.
- Readability: text is 14 px and help 13 px, the contrast of texts, field borders and disabled controls is higher in every theme, and one icon has one meaning.
- Overview: it opens on what waits for you, names each approval by its object and requester, lists the services only when they need attention and folds the statistics.
- ACME: the server and the client have a page each, **ACME server** and **Public certificates** (orders, CA accounts, DNS providers, domains, proxy, settings).
- Protocols: each page opens on a line that says whether the service works or what it lacks, its CA, the address to copy, the last operation and the last failure. EST and time-stamping show their service at once instead of a list of one row.
- SCEP: the challenge password of the address without a profile is in **Default profile**, and **SCEP setup** warns when the address of UCM cannot be reached from the network.
- Windows enrollment and Deployment, with automatic renewal, have their own pages in the **Enrollment** group; their former addresses in the Settings lead there. The deployment history names the certificate and the target.
- Settings: one section at a time, with a search by name. Leaving with changes pending, by Back or Forward too, asks whether to keep editing, discard or save; so do the settings of ACME, SCEP, EST and time-stamping, and a role whose permissions were changed, where the changes used to be lost without a word.
- Backup: the section says when the last backup was made, or that there is none, and asks for the password twice. The restore report starts with what is left to do.
- Certificates: a renewal fits in one window with the end date before and after. Issuing shows the key usages applied, offers **Download** and **Deploy**, and leads to **Set up a PKI** when there is no CA.
- Revocation and deletion: the confirmation names the object and says who will refuse it (CRL, OCSP or UCM alone) and whether it is permanent. Deleting a valid certificate offers to revoke it first.
- Assistants: the button of each step says what it creates or saves.
- Sign-in: the security key button names the account it signs in, and a refusal is explained under the button, in the same words whatever the reason.
- Reports: the list of reports is unfolded while none is scheduled.
- API: `stats` of ACME, SCEP, EST and the TSA give the last operation and the last failure; the overview queue names an approval (`request`) and says whether a CRL can be signed (`can_publish`); `GET /api/v2/approvals/stats` counts the requests the caller may approve (`decidable`), as the overview queue does; `GET /api/v2/dashboard/expirations` counts the certificates to renew by hand now (`to_renew`). The `pins` preference is dropped.

### Security
- Policies: a DNS pattern read only the first common name of a subject, so that `CN=bob.sandbox.test, CN=db.prod.test` escaped a policy on `*.prod.test`, and a name under a laxer policy could replace the approval another name needed. Every name is judged apart now, the strictest approval governs, and a new request whose DNS names need approvals that do not combine is refused with the names to separate; a renewal without a new name is not, nor any revocation, which waits under the policy asking for the most votes.
- Policies: a wildcard name escaped a policy on a name it can stand for (`*.prod.test` under the pattern `db.prod.test`). It now falls under it, approval and limits included.
- Policies: a `template_id` sent as a text escaped the policies of that template, approval and limits included. Ids are compared by value now, and one that names no template is refused with a `400`.
- Policies: a DNS pattern outside ASCII covered no DNS name. It is kept in its A-label form and covers the names written either way.
- Approvals: a request whose details could not be read was shown without them and could still be approved. It now shows the names it holds and can only be rejected.
- Approvals: an approved Windows request is issued only if the organization, the unit and the SID the directory gives are those it was held with, as for its names.
- Approvals: an EST or WSTEP renewal whose request had no alternative name was issued with those of the renewed certificate without the approval they needed, and an approved Windows request was issued under the name the directory gave at that moment. Policies judge the names issued, and a request whose names changed since is closed.
- Approvals: the approver did not see the alternative names of a request, and a body sent to the API could make it show other names, another protocol or another requester. Every name asked for is listed, the one that brought the policy marked, and nothing is shown but what UCM will issue.

### Fixed

- Approvals: approving a Windows, EST or SCEP request no longer keeps the database locked while the directory answers; every write waited for it on SQLite.
- Approvals: a long identifier, such as a SCEP transaction, no longer runs under the date and the buttons of the list beside the open details.
- SCEP: the list of requests reads only the approvals of the page shown.
- PostgreSQL whose time zone is not UTC: the validity dates of CAs, certificates, mTLS enrollments and trust store entries could be stored shifted by the server's offset. East of UTC, a CA or certificate without expiry then made its list answer `500`; west of UTC, a revoked certificate left the CRL hours before it expired. Every date is now stored in UTC whatever the zone, and the upgrade puts the stored ones right.
- Lists: a certificate that expires within days, or whose CA is revoked, no longer pushes the list past its edge beside the open details. Once no column is left to fold, the state and the date go on several lines, and the paging under the list on a line of its own.
- Overview: a type chosen in the queue shows its own rows on an instance with more than a hundred items to handle, where it said there were none.
- Certificates and CSRs: the list shows its rows while certificates are issued without a pause, where each new one restarted the read before its answer.
- Dialogs: a message that arrives while a long form is open shows above its buttons, no longer over them.
- EST, TSA and ACME: the CA field stays editable while the service is off and a CA is saved, so that the CA can be released and deleted; on TSA, an expired or revoked dedicated signer no longer refuses that save, and stays listed (#522, by @Hemsby).
- mTLS: the trusted CA can be cleared (**None** in the Security settings, or `null` in `PUT /api/v2/mtls/settings`), so the CA can be deleted, and the refusal says where. A non-boolean `enabled` or `required`, or a body that is not a JSON object, answers `400` (#522, reported by @ByteAfterlife, by @Hemsby).
- mTLS: turned on without a trusted CA, the section says that UCM asks for no client certificate and that nobody signs in with one, except behind a proxy that checks them.
- ACME proxy: its upstream CA account can no longer be deleted or deactivated while the proxy is set to use it (`409`), a setting left on a deleted account is emptied by the upgrade, and under SQLite the id of a deleted account is never given to a new one (#524, reported by @Hemsby).
- Settings, ACME, EST, SCEP and TSA: the save bar stands in the page head, where it no longer covers the field being typed in (#525, reported by @Hemsby).
- Settings, SCEP, EST and TSA: a save sent the whole form and could undo what another administrator, or another tab, had changed meanwhile. It now sends only what was changed, and a save asked while another is running waits for its answer.
- Settings, protocols, roles and account: a field changed while a slow save was running could be lost when the answer came, or when the page was left with **Save**. It now stays, and leaving waits until it is written too; what was saved counts as saved even when the page cannot be read again.
- Settings: a section whose values could not be read showed its defaults, which a save would have stored. It now says so and offers **Retry**, with nothing to edit; so do the ACME settings, the EAB rule and the EAB credentials.
- E-mail: a mail server saved for the first time took another sender name than the one the API gave. `GET /api/v2/settings/email` now gives the name in use, empty once cleared, and `null` for a missing port, which `PATCH` takes back; there, an `smtp_port` that is not a whole number from 1 to 65535 answers `400`, where text failed with `500`.
- Automatic renewal: its e-mails, on success and on failure, were never sent. They now reach the notification recipients.
- E-mail: without a saved port, mail still left on port 25, or 465 with implicit TLS; nothing is sent until a port and a sender address are saved, and the section says which is missing.
- E-mail: saving any setting of the section turned sending back on after the API had turned it off. Only the first mail server saved turns it on; while it is off, the section says so with a **Turn on** button.
- ACME: `/acme/terms` was empty while the settings showed the default terms. Both now give the same text, and terms saved empty stay empty: the directories then leave out `termsOfService`.
- Audit: `PUT /api/v2/system/audit/syslog` put back to its default every key the request left out; it now keeps the stored value. A value of another type answers `400`, and so does `null` except for `host` and `categories`: a `port` of `null` failed with `500` and a `tls_verify` of `null` turned the certificate check off.
- SSH hosts and metrics: revoking an enrollment token and turning the metrics endpoint off took effect at once; both now ask first and say what stops working.
- ACME: the details of a domain or a DNS provider closed before the deletion was confirmed; they close once it is done.
- Overview: the approvals to handle no longer count those the account may not decide, such as its own requests, and a short-lived certificate counts as to renew only once it is due.
- Overview: the words after the change beside a figure were off its line, or a space too far; they read as one sentence.
- Overview, queues and reports: a day begun counts, as in the lists: the same date read "in 8 d" in the queue and "9 d" in the list. The expiry horizon counts from its first certificate, its date on one line.
- Discovery: on the certificates found, the search showed its words cut and the states took two lines; the states have their own line, and **Delete All** is in the list's menu.
- SSH: a host certificate named by its CA goes by its host in the list and its panel, not by `host@CA`, which stays under **Key ID**. A key ID someone chose is shown whole.
- Certificates: a certificate just issued with a description went by it in the overview and the sort by name until the next hourly task; it goes by its common name at once.
- Certificates: one whose subject has several common names, such as `CN=Users, CN=Alice`, went by the last in the lists and by the first in the overview, the sorts, the ACME history and the approvals. It goes by the last, the most specific, everywhere, and the upgrade corrects those already stored.
- ACME: with no issuing CA chosen, orders were signed by the first CA able to, often the root. They are now signed by the first intermediate able to sign, not hidden from the issuance pickers and free of limits (CA/Browser Forum mode, name constraints, an extended key usage without server authentication, extensions that cannot be read); a root signs only when there is none.
- Overview: a SCEP request waiting for approval goes by its common name, as in the list of the requests, not by its whole subject.
- Certificate Authorities: a click on **Set up a PKI** was lost when the list was being read again at that moment.
- CRL and OCSP: **Download** could give the previous CRL when a new one had been published since the panel was opened. It says so when there is no CRL any more.
- Lists: on a window 1200 to 1299 px wide a filter could cut the choice it shows, such as the French "Toutes les opérations" of the activity log.
- Phone: a link touched just after the menu was closed, while the page was busy, opened nothing and left the address on the former page.
- Phone: a message covered **Save** and **Undo changes** at the foot of a form for about five seconds; it shows above them.
- Keyboard: on the settings, the row of a box that takes the focus could stay cut at the edge of the screen.
- Keyboard: **Skip to content** did not move the focus into the page.
- Reports: `PUT /api/v2/reports/schedule` and `POST /api/v2/reports/send-test` took a format the report cannot be sent in and sent CSV without a word. They now answer `400` with the formats it takes, and nothing of a refused body is saved.
- Issuance on SQLite: signing a CSR, or an issuance by EST or Windows enrollment, could answer `503` "database is busy" at once when another process wrote during the signature. It no longer does.
- Issuance: a CA taken offline, or revoked (it or a CA above it), a unique subject option turned on, or a renewed certificate revoked while the certificate was being signed is now applied: the certificate is not stored, and the request is refused with the reason (`409` in the API). A renewed certificate revoked meanwhile is refused as revoked by EST, SCEP and Windows enrollment too.
- Issuance on SQLite: signing a CSR whose key UCM generated no longer blocks the other writes during the whole signature, the Certificate Transparency logs included.
- Signing a CSR deleted during the signature answers `409` instead of `500`.
- Approvals on SQLite: a request approved and rejected at the same moment could take both decisions, its certificate issued after the rejection. The first decision stands and the other one is refused, in the SCEP queue too (on PostgreSQL as well).
- Approvals: a request approved just as it expired could be written back as expired, its certificate issued. The approval stands.
- EST on SQLite: two simultaneous retries of an approved server key generation could each be issued a certificate and a key; only one is.
- EST: `GET /api/v2/est/stats` counted each enrollment twice and left out the refusals of `serverkeygen`.
- States: an offline CA, a TSA without a signing certificate, an HSM never read and a certificate found by discovery now show what they really are, and the bell says e-mail alerts are on only when a mail server can send them.
- A page the account may not open names the missing permission and leads back to the overview, and the sign-in page says in the user's language that a session is locked.
- Detached windows: a window could stay without its layout until the page was reloaded, when the browser failed to load their style sheet; that sheet now comes with the main one. A window whose code cannot be loaded says so and offers to retry, instead of replacing the whole console.
- Pages: when the code of a page could not be loaded, the console reloaded in a loop. It now asks again, reloads once, then shows the error.
- Approvals: a certificate asked with a SAN field left `null` was queued and could never be issued. It is issued now, those already waiting included, and a blank SAN field or a key type the form refuses is refused before anything is queued.
- Approvals: the stored names of an approved certificate leave none out, its CN and subject e-mail address included, and its start date is that of the certificate.
- SCEP and approvals: the details of a SCEP request list all its names and the policy that holds it; those of an approval request also show the template, the key type, the organization, the extensions and the exemption asked for.

## [3.12] - 2026-12-24

### Added

- Policies: **Don't require approval for ACME renewals** lets a policy that holds issuance for approval pass an ACME order renewing a certificate near its end: same account, names, CA and profile, same subject apart from the CN, no added key usage, no dates asked for, previous certificate valid and not revoked. It is off by default, and each order let through is audited with the policy and the previous certificate (#514).
- ACME: **Devices** issues certificates to listed Apple devices by device attestation (`device-attest-01`, an IETF draft): Apple's attestation proves which device holds the hardware-bound key, and the certificate carries that key and the names of the list, nothing else of the request. Off by default, with its own directory (`/acme/device/directory`), a CSV import and `GET|POST /api/v2/acme/devices` (#515).
- Account: **Regenerate** creates new 2FA backup codes against an authenticator code; the former ones stop working, and the row shows how many are left (#518, reported by @ByteAfterlife, by @Hemsby).
- Certificate Authorities: each CA takes a free **Tag** (client, site, production, test), which its untagged sub-CAs inherit; the CA and certificate lists filter by it, in the interface and with `ca_tag` in the API. It only sorts: no right and no certificate depends on it (#499).
- Smart Import takes a ZIP, TAR or TAR.GZ: each certificate, key, CSR, PKCS#7 or PKCS#12 file it holds is read as if attached on its own, and `POST /api/v2/import/analyze` and `/execute` take it as an `archive` part. An encrypted archive, or one inside another, is refused by name; a document that is a ZIP (`.docx`, `.jar`) is only left out (#502).
- Enabling an authenticator app shows the TOTP key under its QR code, with a **Copy** link, for the apps that cannot scan it; so does the enrolment asked at sign-in (#517).
- ACME: when a policy exempts renewals from approval and an order is held all the same, the log says why, with the date a renewal that comes too early is exempt from. The administrator guide gives the Traefik setting for certificates that do not last 90 days (#514).
- Access Control: a custom role can inherit from the built-in **Operator**, **Auditor** or **Viewer**, and holds what that role gives in the running version of UCM. The roles already placed under a built-in role keep exactly their rights, now their own (#516).

### Security

- Key Recovery: an approval not used within seven days expires and hands no key out, not even to an administrator. **Approval valid for (hours)**, in the Security settings, takes 1 to 720 hours, and the list shows each deadline and filters by `status=expired` (#520).

### Fixed

- Key Recovery: two administrators deciding the same request at the same moment could reopen it after its key was downloaded, and the key could be downloaded a second time. Only the first decision counts, the other answers `409`.
- API: an action that works without a body, sent one that was not a readable JSON object, went ahead on default values with the reason or options lost, such as approving a request, renewing a certificate or installing an update; it now answers `400` and does nothing. A key recovery `reason` or `note`, or an approval `comment`, that is not text answers `400` too.
- Login: the second-factor step and session unlock refused every 2FA backup code, since their field kept digits only; **Use a backup code** now switches it. **Disable 2FA** takes one too, case, spaces and dashes no longer matter, and the audit log says when one was used (#518, reported by @ByteAfterlife, by @Hemsby).

---

## [3.11] - 2026-12-21

### Added

- ACME: **Set up the proxy** sets up the ACME proxy in one four-step dialog (DNS provider, domains, upstream CA account from a preset such as Let's Encrypt, ZeroSSL, Google Trust Services or HARICA, clients) and ends with the proxy directory URL and certbot, acme.sh and Traefik configurations to copy.
- Certificate Authorities: **Set up a PKI** creates a root and an issuing CA in one four-step dialog, turns on CRL, OCSP and AIA on the root before the issuing CA is signed, and shows the pointers its certificate actually carries.
- SCEP: **SCEP setup** connects Microsoft Intune (Windows, iOS/iPadOS), another MDM or a network device in one dialog (Entra app registration, profile with its CA, template and challenge password) and ends with the values to report, the Windows URL without `/pkiclient.exe`, the Root Certificate with its SHA-1 thumbprint and the trusted certificates to download; each profile's **Values to report** shows them again.
- Deployment: **Deploy to a server** links a certificate to an SSH or HTTP target in one four-step dialog (target, access with the key to authorize and a test, files, first delivery) and says whether automatic renewal will renew and redeploy it, with an option to turn it on.
- SSO: **Configure** connects an OIDC, SAML or LDAP provider in five steps: presets, the values exchanged with the provider, a real trial on the saved provider while it is still disabled, role rules from the groups the trial received, and the activation last; **Resume setup** takes a disabled provider back where it stood.
- Windows enrollment: **Add a forest** sets up one Active Directory forest in five steps (shared settings, AD connector, profile, keytab, stations), gives the domain controller commands composed from the service name, the realm and the account, and describes the GPO.
- SSO: the sign-in test on the provider page says when the last active administrator keeps the role the rule would have changed, and names that role.
- HTTPS: choosing a certificate checks its names against the address of the interface, the Base URL, `UCM_FQDN` and `FQDN`; a name not covered is named under the selector and the apply asks a second confirmation, which warns when HSTS is on. `GET /api/v2/system/https/name-check` gives the same answer and `POST /api/v2/system/https/apply` returns it as `name_check`.
- Command palette: **Set up a PKI** opens the PKI assistant, listed before **Create New CA** for whoever holds `write:cas` and `read:settings`.
- Dashboard: the health card counts, for holders of `read:settings`, the stored certificates and CAs that strict X.509 readers refuse (non-ASCII e-mail address or domainComponent, empty or non-ASCII subjectAltName); `GET /api/v2/dashboard/health` lists them and the start of the service logs their count and refids once.
- Windows enrollment: **Withdraw Windows enrollment**, once no profile remains, turns off XCEP, WSTEP and Kerberos, clears the SPN and clears the flags of the templates left ticked (with a common name pattern that needs **Build subject from Active Directory**), saying how many templates keep one; a refused connector deletion links each profile that uses it (#511).

### Fixed

- Windows enrollment: the default profile could not be deleted even as the last one, so the profile and its connector stayed for good; the last profile is now deleted when no valid certificate depends on it (#511).
- ACME: DNS provider credential labels and help texts are translated; the server keeps the English text for API clients.
- Searched lists: user certificates, discovered certificates, the bulk actions list, the command palette and the backup list could show a slower earlier answer over the latest one (the bulk list could show another resource type's rows); only the latest request now applies its data, loading state and error, as do the SSH certificate and host lists.
- Certificate picker: on a large database the list asked on opening could arrive after the search results and replace them, so the certificate searched for never showed; only the latest answer is shown now.
- Windows enrollment: with the `gssapi` module but without `krb5` (both come with `pyspnego[kerberos]`), or with a `gssapi` build lacking a function pyspnego uses, the Kerberos library read as present while every Kerberos request was refused with 401; it now reads as missing, and the settings and the forest wizard say so.
- Windows enrollment: a Kerberos ticket under a key version the keytab lacks (keytab made before the last password reset of the account) was logged as an unexpected error; it is now a warning that names both key versions and says the keytab is older than the key of the KDC; a ticket for a principal the keytab lacks, or of an older key held by the client, gets its own warning.
- Auto-renewal: a certificate without a stored source, shown as `manual`, was never renewed automatically; it now renews as a manual one, and the dashboard follows.
- Auto-renewal: a certificate issued by an approved request could never renew automatically, since the settings dropped its source `approval`; **Approved requests** can now be selected as a renewal source (#510).
- Backup: scheduled backups could be turned on, or their password cleared, with no backup password, and every run then failed; both are now refused, and **Clear** turns the schedule off with the password.
- E-mail: certificate expiry alerts could be on without a recipient, and **Check now** said 0 alerts sent; turning them on without a recipient is now refused, and the screen and the check say no e-mail is sent.
- EST: a username, or the empty username allowed, could be saved without a password, which leaves HTTP Basic off; the configuration now refuses it, and a username with a colon, and shows a configuration saved so before.
- SCEP: auto-approval could be saved without a challenge password on a profile or on the default endpoint, so that every enrollment was refused; it is now refused at save, and a profile or configuration saved so before is shown as refusing enrollments.
- Policies: the API accepted any `min_approvers` (0, 500, text), an unknown approval group, and a policy needing more approvals than users can give, whose requests then waited until they expired; these are now refused with a `400`, a policy needing every approver it has is saved with a warning, and the list marks **Cannot be approved** on a stored policy no request can pass.
- ACME: with **Allow loopback ACME CA** on, a CA on this machine was still refused by the connection test, the creation and registration of its account and the directory and proxy upstream URLs of the settings; they now follow the setting, and a refusal says which setting lifts it.
- Connection tests: the ACME proxy setup and SSO setup dialogs and the ACME page showed a failed test as a raw code in parentheses or the server's English text; they now say the reason in the reader's language, with the server's or provider's own answer after it, and the domain test names a record the provider refused to create or delete.
- Certificate Authorities and SSH CAs: an HSM provider never tested since its creation or last change, or whose last test failed, was left out of the creation form and of **Use a key from the HSM**, which then said no provider was connected; every provider is now listed with its state, and one not connected says why and can be tested from the form.
- ACME: a redirect from https to http on a request to an upstream CA is now refused (RFC 8555 section 6.1); the proxy connection test names `acme_account_id` in `details.field` when the refused URL is an account's, and no field when it comes from the settings.
- Phone: the Ko-fi card floated over the bottom of every page, covering the settings save bar, the selection bar and the pagination; at 800 px and less it now shows only in the overview's flow.
- Dialogs: the sticky actions at the foot of a long dialog left the scrolled content visible in the side margins and could hide the field just focused; they now span the dialog's width and a focused field stops above them.
- Issuance: a non-ASCII subject e-mail address or domainComponent, and a serialNumber off the PrintableString alphabet, were written into certificates that Go and newer cryptography releases refuse to read; they are now refused on every issuance path (a protocol renewal keeps a serialNumber stored as a readable UTF8String), a request already waiting for approval included: a `400` from the API, the protocol's own error from ACME, EST, SCEP and WSTEP.
- CSR signing (Sign CSR, ACME, EST, SCEP, WSTEP): an empty subjectAltName, a non-ASCII e-mail address, URI or DNS name in it, an extension that cannot be read or is requested twice, and an x400Address or ediPartyName were signed as sent or failed with a server error; they are now refused with the protocol's own error and a readable reason.
- Renewal: a certificate with an empty subjectAltName is renewed without it; one carrying a non-ASCII value in its subjectAltName or subject is refused with the reason, also by auto-renewal, which reports it, instead of being reproduced or answered with a misleading `409`. Such a subject copied from a stored CA or responder (CA CSR renewal, serial reissue, SCEP RA and EST key generator certificates, OCSP responder renewal) is refused the same way.
- Windows enrollment: the directory mail is trimmed before use and a non-ASCII one is logged and left out on renewal too; a non-ASCII domainComponent read from the directory refuses the enrollment and is logged.
- ACME proxy: an order, authorization or certificate URL is matched to the upstream on its full origin, port included, and a redirect within one origin written with and without the default port keeps its credentials.
- Build: the frontend builds on Windows and macOS again; the helper of the list save was named `sslBatchSave.js` beside the component `SslBatchSave.jsx`, and on a case-insensitive filesystem the import of the component read the helper (`MISSING_EXPORT`). The helper is now `sslBatchZip.js`, and a test fails when two source files differ only by case, by @Hemsby.

### Security

- SSO: the role sync at sign-in could demote the last active administrator and leave the installation without one; it now keeps that account's admin role, lets the sign-in through and records `role_change_skipped` in the audit log.
- Users: two administrators demoting, deactivating or deleting each other at the same moment could leave no active administrator; these changes now run one at a time and one of the two is refused.
- Outbound requests: a URL whose host two URL parsers read differently passed the SSRF guard on one host and connected to another, so webhooks, SSO, ACME and the other configured URLs could reach cloud metadata or this machine; the guard now judges the host the request joins, refuses such URLs, and no connection goes to a host it did not check.

## [3.10] - 2026-12-18

### Added

- API: `GET /api/v2/audit/logs` and the audit export take a `resource_id` filter, served by a new index (#503).
- API: audit entries carry `foreign_resource`, and `include_foreign=true` keeps the marked entries under a `resource_id` filter; the CSV export ends with a `foreign_resource` column (#503).

### Changed

- RBAC: `write:cas`, which is always held on every CA, now includes `read:cas` on every CA, for roles, groups and API keys; a `read:cas` limited to some CAs beside it is stored as held on every CA (migration 201, saves and restores), and the role and group editors show it included in `write:cas` (#504).

### Fixed

- ACME: orders of the ACME client and of the ACME proxy on a CA other than Let's Encrypt showed their environment as Staging or Production; they now read Custom CA everywhere, existing proxy orders and restored archives included (#507, reported by @gjarassier, thanks @Hemsby).
- Certificates: the History tab lost a certificate's audit entries once 100 operations on other certificates had followed them, and under SQLite a new certificate could show the history of a deleted one that had the same id; the tab now reads this certificate's own entries from its creation on, and certificate ids are never reused (#503).
- Activity: **Inspect the certificate** on an entry older than the certificate now holding its id warns that the certificate it names was deleted instead of opening the later one (#503).
- Database: a switch between SQLite and PostgreSQL no longer hands out again the id of a deleted certificate, CA or template (#503).
- SSH: under SQLite a new SSH CA, SSH certificate or enrolled SSH host could take the id of a deleted one and show its audit history; these ids are never reused, on upgrade and across a switch between SQLite and PostgreSQL (#503).
- Backup: a replacement whose audit log comes from the archive, or that restores the same database, gives certificates and CAs back their archived ids, so their history stays theirs; restored audit entries naming an id that is not their object's here are marked, left out of that object's history and no longer inspectable (#503).
- Backup: after a restore, a new user, certificate, CA, template, SSH CA, SSH certificate or SSH host no longer takes an id the restored audit entries name (#503).
- Interface: a user whose read rights hold on some CAs only can open, from the lists, palette and approvals, the certificates and CAs of those CAs in the inspector (#504).
- API reference: `POST /api/v2/cas/{ca_id}/certificate` on an offline CA answers `400` only for a malformed request, `200` for the certificate it holds and `409` for any other certificate; the order is now documented and tested (#504).
- Smart Import: a CA waiting here completed before its parent listed in the same bundle is now linked under that parent, without the stale "Issuing CA not found" warning, and its audit entry says it is chained; in both the Smart Import and the OPNsense import, a parent proposed by the batch replaces that warning with one notice (#504).
- CAs: the details of a CA whose signature cannot be checked here no longer name, in `parent_candidate`, the parent proposed for it to a reader whose `read:cas` scope leaves that parent out; imports need `write:cas`, which reads every CA, so their warnings still name it (#504).
- Smart Import: the certificate signed elsewhere for a CA waiting here (key stored or in an HSM) completes that CA, found by its key, instead of creating a keyless copy beside it; CA import and certificate import also find the CA in waiting by its key when the signer changed the subject, instead of re-keying an active CA of that name; completing a CA now warns about such a copy left by an earlier import (#504).
- CAs: importing or uploading a certificate of a CA's key older than the one it holds, or of the same date under another serial number, rolled the CA back and consumed its renewal request; it is now refused with `409` `later_certificate_held`, and the same certificate sent again keeps the request and no longer replaces the CA's key, software or HSM, with a key carried in the file; `/cas/import` now announces `ca.updated` when it replaces a CA's certificate, as `/certificates/import` does (#504).
- CAs: two requests installing a certificate on one CA at once could leave it with one's certificate and the other's key, install the same certificate twice (a second audit entry and `ca.updated`), or answer `200` on a CA taken offline meanwhile; each decision is now made under the CA row lock: `409` `ca_key_changed`, `409` `ca_offline`, or `200` `CA certificate already installed` with nothing written, and the imports and Smart Import no longer install a certificate or a key on an offline CA (#504).
- CAs: taking a CA offline, restoring it, renewing its CSR and `convert-to-cross` decide on the locked CA rows and answer `409` when the CA changed meanwhile, so a certificate installed during a conversion is no longer lost; a database deadlock answers `409` to try again instead of `500` (#504).
- OPNsense import: a CA UCM already held, or one waiting here for its certificate, was stored again as a keyless copy, with the certificates under it; the CA in waiting is now completed (counted in `cas_completed`), a CA or certificate already held is skipped, and a certificate issued for a request pending here completes it (#504, #341). The connection test marks the CAs the import would complete or skip, and the closing message, or the report dialog when the import returns messages, counts the CAs completed and lists every message; the response lists each message typed in `messages`.
- OPNsense import: an intermediate CA whose key UCM cannot load (GOST, for instance) was refused with "The key algorithm is not supported" even when it cross-certified no CA held here; it is now imported like any CA, and only a cross-certificate of a held CA is refused for its key (#504).
- Smart Import and OPNsense import: a cross-certificate carrying a held root's key in another encoding (compressed EC point, RSA parameters left out) is attached to that root instead of being refused or stored as a second CA (#504).

## [3.9] - 2026-12-13

### Added

- Certificates and CAs without expiry: a root, an intermediate under a CA without expiry, a certificate, a signed CSR or a template can be issued with notAfter 99991231235959Z (RFC 5280), refused under an issuing CA that has an end, in the CA/Browser Forum mode and for a protocol profile's template; renewing one keeps it without expiry (#497).
- SSH: under a CA whose maximum TTL is 0, a certificate can be signed without expiry (valid_before all ones); it reads "No expiry" and only the KRL withdraws it; deleted once revoked, its KRL entry stays: it revokes its key ID for a serial 0 certificate, else its serial, so a certificate bearing that key ID is refused at issuance and import, and one holding that serial at import (issuance never reuses a serial) (#497).
- SSL Checker: the certificates of a checked host list can be downloaded as one ZIP (a PEM per host) or imported at once, after a confirmation that lists every CA bound for the trust store with its SHA-256 fingerprint; each certificate is sent once, and one already stored is no failure (#480).
- SSL Checker: **Keep the current results** adds the next check to the list shown instead of replacing it, a host already listed being checked again in its own row (#480).

### Changed

- Validity: the ten-year ceiling of certificates and SSH certificates and the fifty-year ceiling of CAs are gone; a duration lasts at least 60 seconds and ends before 9999-12-31T23:59:59Z, and a value out of range is a 400 (#497).
- SSH: the CA's maximum TTL is the policy: an explicit duration beyond it, an enrollment token's included, is refused instead of capped, as a range already was, and a default TTL above the maximum is refused when saved; a CA created with only a maximum takes the default of its type brought within it (#497).
- Display: an expiry of 9999-12-31T23:59:59Z reads "No expiry" in the interface and CSV reports; the API and webhooks answer `no_expiry` true, and a certificate `days_remaining` null (#497).
- mTLS client certificate authentication is no longer experimental: its "Experimental" badge is gone from Settings and My Account.

### Fixed

- System: an HTTPS certificate validity that is not a whole number is a 400 instead of a server error, and the ACME renewal window of a very long certificate no longer fails (#497).
- Policies: a policy allowing only RSA-4096, EC-P521, a Brainpool curve or ML-DSA refused every request that named no key; the default key is now the first key the policies allow, the four historical defaults first, then RSA-4096, EC-P521 and the other keys UCM issues, and a refusal names the policies in conflict (up to four), each once (#500).
- Command palette: opened while the session was still being checked, a chosen certificate or CA opened nothing without a word; the palette now waits for the check, then opens.
- mTLS: a CA that became revoked or on hold (in UCM, through an approved request, by its issuer's uploaded CRL, or brought into a revoked or held chain by an import or a parent link) left signed in the sessions its client certificates and those of the CAs below it had opened; they are now closed and audited (`session_revoke`).

## [3.8] - 2026-12-11

### Added

- Discovery and SSL Checker: certificates behind STARTTLS (SMTP, IMAP, POP3, LDAP, FTP) are read, chosen by port (25, 587, 143, 110, 389, 21) or per analysis and check; a found certificate shows its protocol, and the CSV export of discovered certificates ends with a `protocol` column (#496).
- ACME: the DNS provider of an existing client order can be changed, from its detail or on several ticked orders at once (Change DNS provider), so a manual DNS-01 order can move to an automatic provider; the next renewal uses it (#495).
- CAs: the deletion of a CA that issued sub-CAs or certificates offers to delete them with it, once its name is typed: the whole tree goes in one transaction or nothing does, a binding on any CA of the tree still refuses it, and each deletion is audited (#490).
- CAs: deleting a tree that holds a CA in CA/Browser Forum mode first revokes the certificates of that CA still valid, for the reason chosen in the dialog (Cessation of operation by default); those revocations stay if the deletion then fails (#490).
- CAs: those revocations are made in the caller's name: write:certificates on each CA, and a revocation policy requiring approval refuses the deletion for anyone but an administrator; a suspended certificate is revoked for good and a pending revocation request is closed with the deletion (#490).
- CAs: deleting a CA, alone or with its tree, is refused while another record of the same subject and key publishes its revocations, and the refusal names the way out (#490).
- CAs: one deletion of a CA with what it issued takes at most 2,000 certificates; a larger tree is deleted sub-CA by sub-CA (#490).
- ACME: an EAB credential can restrict its accounts to validation types (DV, OV, IV, EV or none) and ACME profiles, and limit the certificates issued over sliding windows from 1 second to 10 years; newOrder answers `unauthorized`, or `rateLimited` with Retry-After, and the EAB list shows each limit with its use (#491) (#477).
- ACME: those EAB limits are checked again at finalize and at approval, and an order without a profile is refused once the credential lists profiles; the ACME proxy applies only the domain restrictions (#491).

### Changed

- CA pickers: the CA selectors of certificate and CSR issuance and signing, cross-signing, parent CA, ACME, EST, SCEP, Windows, TSA, policy and mTLS settings, and the CA filters of the certificate, operations and Windows profiles pages show Root or Intermediate with its level, and the parent's name when two listed CAs share a name; CAs that still read the same get their end date, then their id (#492).
- WebSocket: `discovery.scan_complete` is also sent when a scan fails or is lost to a restart; its `summary.status` says `completed` or `failed` (#496).
- Tools: the SSL Checker takes any number of hosts instead of 10, checked one after the other. It says how long the list can take at most (15 seconds per silent host) and waits out the request limit (#480).
- SSO, HSM, certificate policies and the Microsoft AD CS connector are documented as stable, and the Microsoft AD CS settings no longer show an Experimental badge; mTLS client certificate sign-in stays experimental.

### Fixed

- Restore (SQLite): once the restore holds the database, a request no longer waits on it before its answer when the admin IP allowlist is read again; it answers at once.
- Certificates: a file read by Prefill from a file before the page had listed its CAs left the Authority empty; the CA named by the file is now chosen once the list arrives (#474).
- Dashboard: the work queue and the CA chain checks run the same number of database queries however many CAs there are, also outside a web request, instead of a few per CA since the uploaded CRL check (#494).
- ACME: saving the default issuing CA in the ACME settings failed with HTTP 500 since 3.7; it is saved again (#493).
- CAs: a sub-CA whose certificate the uploaded CRL of its offline parent lists stayed active and kept issuing; it is now revoked with the date and reason of the entry, or, while the CRL lists it on hold, refused issuance, the EST and mTLS client certificates under it being refused with a message that names the hold; in an indirect CRL, entries of another issuer touch neither its CAs nor its OCSP answers (#494).
- CAs: a sub-CA created, imported, signed from a request or completed under a parent CA deleted at the same moment is refused with 409 instead of an error or an orphan CA (#490).
- mTLS: signing in with a client certificate is refused while mTLS is turned off.
- mTLS: turning mTLS off now signs out every session a client certificate opened or unlocked, and such a session is refused while mTLS stays off.
- mTLS: deleting a CA now withdraws the mTLS enrolments of the certificates it issued and closes their sessions; the dialog that deletes a CA with what it issued says how many (#490).
- mTLS: an enrolled certificate whose issuer is no longer in UCM no longer signs anyone in, its revocation status being unknown.
- mTLS: a request authenticated by an API key that also presented a client certificate opened a session for the certificate's holder and wrote a `login_success` each time; the key alone now authenticates it.
- mTLS: `auth_method` read `certificate` after the automatic sign-in by certificate but `mtls` after `/auth/login/mtls` or an unlock; every session a client certificate opens now reads `mtls`.
- mTLS: turning on the Required mode was accepted when any admin had an enrolled certificate, even of another CA, expired or revoked, which could lock the administrator out; it is now accepted only when the admin asking holds a valid certificate issued by the mTLS CA or by a CA under it, none of its chain revoked.
- mTLS: a session opened with a client certificate stayed open after the certificate was revoked, until it expired; revoking it (user certificates, Account, Certificates, a hold included) or removing its enrolment now closes its sessions on every node, audited as `session_revoke`.
- mTLS: a revoked certificate read **Disabled** in Account; it now reads **Revoked**. A refused certificate is logged as a warning once per sign-in request instead of once per API call of a page load, and a revoked one presented on the API once per enrolment and per 15 minutes.
- mTLS: the Settings note asked for a service restart, though the TLS listener reloads on its own; it now says so, and the Required mode warning names every client it refuses without a certificate: ACME, SCEP and EST clients, the TSA, Windows enrollment (CEP/CES), the SSH KRL and setup scripts, and API keys.

## [3.7] - 2026-12-08

### Fixed

- ACME: the environment menu of the Let's Encrypt settings no longer appends an English (Test)/(Live) to the translated name ("Test (Test)" in French); each language has its own label (#488).
- CAs: the Chain Repair strip showed 0 CAs and 100 % whatever the installation held, because the counts stayed in the scheduler process; the last run's counts are now stored and read by every worker and node, a first run still to come, a run still going or a run that failed says so, and the share is written in the reader's language on one line (#475).
- SCEP: an automatic issuance or renewal left no entry in the audit log, unlike WSTEP; it now writes `certificate.issued` or `certificate.renewed` with the profile and whether the request was encrypted to the RA or to the CA, and a renewal of a certificate stored here, refused once the request is authenticated, a failed `certificate.renewed` with the reason (#481).
- API: the description served at `/api/docs` listed a single route and gave a placeholder contact; it now lists every `/api/v2` route with its methods, path parameters and summary, generated from the route table, and names the project repository.
- CRL: when the CRL could not be regenerated right after a revocation, the next one waited for the publication cadence (up to 4 days); the scheduler now regenerates it at its next pass, a revocation recorded under another record of the CA's key included, and the work queue shows the CA as **CRL due** meanwhile, as a warning only for a CA without its key, which no pass can sign for (#483).
- Smart Import: a PEM file that did not start with its `-----BEGIN` line (byte order mark, blank line, text before it as OpenSSL writes) was sent as binary and dropped without a word, so only its key showed. A PEM is now found anywhere in a file, a file neither PEM, DER nor PKCS#12 is refused by name, and a block or file that gives nothing is an error of the analysis naming the file or the block. `X509 CERTIFICATE` and `X.509 CERTIFICATE` blocks (with a warning, as the backwards-compatibility exception of RFC 7468 allows), `TRUSTED CERTIFICATE` blocks (the certificate alone, with a warning when trust settings are left behind), keys encrypted under PEM headers, DER CSRs and DER files followed by blanks are read too; a certificate that is not DER, such as a multi-valued RDN whose attributes are not in DER order, is refused with that reason here and by the certificate, CA and trust store imports and the external CA certificate installation (#482).
- Certificates: the EST key generator certificate could be renewed in place, under the key UCM replaces on its own; renewing it now answers `409` (refused per item in bulk), as for an RA certificate, and UCM keeps issuing a new one with a new key when needed (#481).
- ACME: a newOrder whose `notAfter` left less than 60 seconds was accepted; it is now `malformed`. The ARI window of a certificate shorter than 18 hours started before it was issued, so a client renewed it at once; the window now falls inside the certificate's life (#477).
- mTLS: a policy's validity cap was ignored by the mTLS certificates (Account and Users), issued for the duration asked; they are now capped, with a notice (#477).
- CAs: an intermediate CA created with exactly the DN of its parent was shown as a root, outside its parent in the list, the tabs and the tree; a CA is now a root only when its own key signed its certificate (when the cryptographic module, FIPS or HSM provider, cannot check its signature, its key identifiers and recorded parent decide), in searches, reports and imports too (#475).
- Certificates: a certificate issued under a revoked intermediate or root CA still read **Valid** with nothing to say its chain no longer validates; the list and the inspector now mark it **CA revoked** with the CA and its date, the Chain tab warns and marks that CA, and a **Revoked chain** tab and the `chain_revoked=true` filter select it, out of the valid and expiring counters and of the overview's manual renewals, which renewal refuses; a certificate auto-renewal picks up under a CA whose ancestor is revoked or whose chain is broken now shows as a blocked auto-renewal in the overview, as under a CA revoked itself; mTLS user certificates are marked and counted the same way, and the `ucm_certificates_chain_revoked` metric counts them (#479).
- Windows autoenrollment: the AD group required by a template or profile ignored the requester's primary group, which Active Directory leaves out of `memberOf`, so Domain Users, Domain Computers and the groups that contain them refused every member; the primary group now counts, and an account name that several accounts share is refused instead of passing on a namesake's membership (#478).

### Added

- Certificates and CAs: the selection bar of the certificates list renews, revokes and deletes the ticked rows for whoever holds those rights on a CA, and the list view of the CAs ticks authorities to export or delete them, sub-CAs first. Operations and these lists now report each refused item by name with the server's reason (#486).
- Certificates and CAs: the issue form and Create CA can be prefilled from a certificate file, chosen or pasted (PEM or DER), under the rules of Duplicate; nothing is stored, and `POST /api/v2/certificates/prefill` and `POST /api/v2/cas/prefill` read the file in the shape of a stored certificate's or CA's detail (#474).
- Tools: the Certificate Decoder reads every certificate of a fullchain, a PKCS#7 or a PKCS#12 (at most 32), decodes the one that issues none of the others and lists the rest under it, its issuance path first; it downloads and imports as the SSL Checker does, saying before the import whether the certificate goes to the CAs (with `write:cas`) or to Certificates. The SSL Checker takes up to 10 hosts, one per line, checked one after the other with a stop button and summed up in a table whose rows open onto each result (#480).
- Interface: five more theme families, Sunset, Métal, Verre, Encre and Phosphore, each in dark and light; an Orange Sunset choice kept from 2.x opens in Sunset again. Verre turns opaque where the browser cannot blur or the system asks for less transparency (#485).
- Interface: an instance theme (Settings, Appearance & Language), the family and mode of every account that chose none and of the sign-in page, so a lab server is told from production at a glance; read without a session from `GET /api/v2/instance-theme`, set with `write:settings` and audited. The theme menu's **Instance theme** follows it again (#485).
- CAs: a CA/Browser Forum mode (`cabfMode`): every certificate the CA's key signs, on every issuance path, is checked against the TLS Baseline Requirements 2.3.2 and linted with pkilint first, and one that breaks a requirement is refused with that requirement and its section (`urn:ucm:problem:cabf-refused`), nothing signed; turning it on runs a preflight (`GET /api/v2/cas/{id}/cabf-preflight`) and is refused while an older node runs or automatic CRL regeneration is off, which then stays on while the mode is (#483).
- CAs in CA/Browser Forum mode: ACME, EST, SCEP, renewals, approvals, cross-certificates and OCSP responders now issue the profile the mode requires (reserved policy, no subscriber SKI, durations capped), and the key refuses compromised keys, keys UCM generated, wherever it generates them (kept in `generated_keys`, so a re-keyed or deleted row does not forget them; a key imported or uploaded is not refused, except one held before 3.7, presumed generated), CAA that does not name the CA (a failed lookup included; the CA's names are `acme_caa_identifiers` or `acme_public_vhost`, never the request's host, and the mode cannot be turned on without one) and a root signing from anything but an operator's session; ACME refuses at newOrder with `rejectedIdentifier`; a CA certificate revoked under a CA in the mode carries its reason, on the CRL and over OCSP; OCSP never answers a certificate suspended, and a CRL the mode refuses for a hold is listed in the work queue (#483).
- CAs: the CA/Browser Forum mode refuses weak keys, in the CSR, the certificate and as the CA's own key: an even RSA exponent or one below 3, a modulus with a small factor or a perfect power, the Debian weak keys the CA/Browser Forum publishes, ROCA keys and primes Fermat's method factors within 100 rounds; an RSA subscriber key of another size than 2048, 3072, 4096 or 8192 bits, up to 8192, is refused since those lists cannot clear it (#483).
- CAs: a CA created in the CA/Browser Forum mode (a root with `cabfMode`, a TLS subordinate of a CA in it) needs a protocol base URL in http, checked before its key is generated, and a CAA issuer domain name of its own, publishes its CRL from the start and passes the blockers of the mode's preflight, else it is refused with `400` and nothing is stored; in the mode a CRL is published every 94 hours at most, roots included, a longer root cadence being refused, never capped, and neither the ACME directory's `caaIdentities` nor the dns-persist-01 issuer names ever take the request's host (#483).
- CAs: the Debian weak key lists are not shipped (their source declares no licence): UCM downloads them at a pinned commit into the data directory when a CA enters the CA/Browser Forum mode, checks their SHA-256 and converts them, or reads the files an administrator dropped there; without them the activation is refused and nothing is signed (#483).
- CAs: the CA panel has a CA/Browser Forum mode section (state, default validation type, date) whose Turn on shows the preflight first, each finding with its BR section and a link to the setting to correct, and confirms only without blockers; the CA list and panel mark a CA in the mode **CA/B**, and Create CA offers the mode for a root and names the one a TLS subordinate inherits (#483).
- Certificates: a refusal of the CA/Browser Forum mode lists each violation (section, text, code) in the issue form, CSR signing, renewals, approvals and CA creation instead of one line; an approval and a SCEP approval it refuses now carry those violations in their answer (#483).
- CAs in CA/Browser Forum mode: refusals and preflight findings read in the interface's language, a finding of pkilint marked **pkilint check**, and each violation and finding carries an optional `params` with the values of its wording; revocation, cross-signing, the CRL page and the bell list the violations too (#483).
- CAs in CA/Browser Forum mode: an import (CA, certificate, Smart Import, OPNsense, a certificate installed on a pending CA) puts a TLS subordinate of a CA in the mode into it, and a Smart Import or OPNsense batch is refused whole when one CA cannot enter it; a key given to a keyless CA in the mode is refused when the CA cannot publish its CRL, its CDP otherwise taking the protocol base URL unless the operator set one in http (#483).
- CAs in CA/Browser Forum mode: the revoke dialog offers only the reasons BR 7.2.2 allows (a CA certificate needs one, cACompromise from a root), the issue form turns to a CSR and says a renewal goes through a new CSR, and ACME refuses privilegeWithdrawn from a subscriber (#483).
- SCEP: a profile can have its own RA certificate, issued by its CA with digitalSignature, keyEncipherment and the Certificate Request Agent EKU (RSA-3072, 365 days) and replaced with a new key 30 days before its end, when the CA certificate changes or when it is revoked, the replaced one kept for decryption until it expires and revoked by a second replacement; it is revoked when its profile is deleted, carried by backups and sends no expiry alert (#481).
- SCEP: a profile with an RA certificate serves it in GetCACert with its CA and the chain up to the root, decrypts each request with the key its recipient names (current RA, previous RA or the CA) and signs the reply with it; GetNextCACert stays signed by the CA, and with no RA available the endpoint answers `503` (#481).
- SCEP: the profile form turns the RA certificate on (`ra_enabled`), issued at once and refused with `409` while a node older than 3.7 runs in high availability; the profile's detail shows the current and previous RA with **Renew RA certificate** (`POST /api/v2/scep/profiles/{id}/ra/rotate`), and its private key never leaves UCM nor serves another role: export, key recovery, deployment, HTTPS, the ACME public vhost, the SAML SP, mTLS, ACME client key reuse and an RFC 9763 relatedCertRequest refuse it (`403`), and renewing it in place or replacing it by an import with `update_existing` answers `409` (#481).
- Certificates: **Duplicate** opens the issue form prefilled from a certificate (subject, names, key type and size, validity, key usage, EKUs, extensions, CA and template); a new key is always generated, and a notice lists what was not carried over (#474).
- Certificates: **Create template from certificate** opens the template editor seeded from a certificate; nothing is saved before Create (#474).
- CAs: **Duplicate** opens Create CA prefilled from a root or intermediate CA, with the common name left empty to enter a new one; a new key is always generated, and a notice lists what was not carried over (#474).
- Issuance: `POST /api/v2/certificates` and the issue form's **Key usage** setting request the key usage bits; they win over the template's, are fitted to the key, and keyCertSign or cRLSign answer `400`; an approval request shows them in `request_summary.key_usage` and in its detail (#474).
- API: each entry of `extensions.other_extensions` carries `reserved`, true for an extension UCM sets itself or the X.509 parser models (#474).
- Templates: a Validation type (CA/Browser Forum) choice, None, DV, OV, IV or EV, sets the reserved CA/Browser Forum policy OID among the template's policy OIDs, with the subject each type expects; UCM adds the OID without checking it, and the template API refuses two of them, or anyPolicy beside one, with `400` (#477).
- Certificates: the detail answers `validation_type` (`dv`, `ov`, `iv`, `ev` or null), read from the certificate's own reserved policy OID, shown as Validation type in the inspector; the Certificate Policies list in the inspector, the CA panel, the comparison and Discovery reads each policy as its name and OID, a validation type translated, and ACME profiles show the type of their template (#477).
- Windows enrollment: certificates WSTEP issues or renews under a matched template carry that template's policy OIDs and qcStatements (#477).
- SSL Checker: the result lists the chain the server presented, in issuance order (`chain` in the answer, each certificate with its PEM); the certificate can be downloaded (PEM or DER, the chain without its root in PEM) or imported, the chain's CA certificates into the trust store, through the usual import routes and permissions (#480).
- Certificates: the list marks each certificate's validation type (DV, OV, IV, EV) after its name and filters on it, `validation_type` on each item and as a filter of `GET /api/v2/certificates` (a type or `none`); every validity entered in days shows its duration and the end it would have if issued now (#477).
- API: issuing, signing a CSR (alone or in bulk), renewing, enrolling an mTLS certificate and templates take `validity_seconds` beside `validity_days`, from 60 seconds to ten years, issued to the second; the two given together must agree, and a policy can cap validity with `rules.max_validity_seconds` (#477).
- Issuance: an end-entity certificate valid for 7 days or less (604 800 seconds from notBefore to notAfter, CA/Browser Forum BR 1.6.1) carries noRevAvail (RFC 9608) instead of CRL Distribution Points and an OCSP pointer, on every issuance path, unless it signs durably (timeStamping, codeSigning, documentSigning, emailProtection, contentCommitment, qcStatements); a CA keeps both with `shortLivedRevocation` (#477).
- Certificates: `no_rev_avail` on each certificate, read from the certificate (imports included); the detail names the noRevAvail extension, and a custom extension cannot set it (#477).
- Protocols: ACME profiles, the EST settings and Windows enrollment profiles (an hour at least) take `validity_seconds`; ACME, EST and SCEP issue the exact duration of their profile or template; WSTEP issues it and XCEP announces it raised to an hour at least, a raised template being named in the notices of its Windows profile and in the issuance audit entry, and a policy cap or the CA's expiry may still shorten what WSTEP issues (#477).
- Interface: every certificate validity field (issue form, CSR signing alone or in bulk, templates, policies, mTLS, ACME profiles, EST, Windows enrollment profiles) takes seconds, minutes, hours, days or years, days by default, and sends `validity_seconds` for any unit but days; CAs, cross-certificates and the TSA signer stay in days (#477).
- Certificates: under two days the list and the inspector show what is left in hours and minutes, a certificate of 7 days or less counts as expiring in the last third of its life only (filters, counters, overview, mTLS user certificates, `ucm_certificates_expiring` metric), sends no expiry e-mail and keeps its whole validity score, and one without revocation information is marked No revocation (#477).

### Changed

- Subject fields are named by their X.520 attribute and token in every form, the pinned fields of a template included (#468).
- Interface: an explanation longer than one line (forms, settings, section introductions) now opens from a « ? » beside its label, on hover, focus or click, instead of filling the form; short hints, warnings and errors stay in view.
- CSRs: **Re-key** is renamed **Duplicate**; it works as before (#474).
- Issuance: an RSA certificate no longer carries keyAgreement, encipherOnly or decipherOnly, which an RSA key cannot honour (RFC 3279 §2.3.1); a notice names the bits removed (see UPGRADE.md) (#474).
- Certificate policies: a template's reserved CA/Browser Forum OID is issued first, and when the CA's own policy is anyPolicy (the default) the CPS URI moves onto it and anyPolicy is no longer issued (BR 7.1.2.7.9); a template without such an OID issues the same extension as before, except that anyPolicy is also left out when the CA's own policy OID is one of these (see UPGRADE.md); a renewal that leaves the original's OID out says so in a notice (#477).
- Windows enrollment: a template bound to a Windows enrollment profile that lists policy OIDs or qcStatements now adds them to WSTEP certificates, which left them out; EST and mTLS still issue without a template (see UPGRADE.md) (#477).
- Renewal: a certificate shorter than a day renewed without a duration keeps its own, instead of one year; an issuing CA that expires in less than a minute refuses the certificate rather than issuing it already dead (#477).
- Revocation: a certificate carrying noRevAvail is never listed on a CRL or its delta and OCSP still answers revoked if asked; its revocation may be lifted, and the revoked certificate deleted before it expires, only under a CA UCM does not sign for. OCSP Must-Staple on such a certificate is refused with `400` (see UPGRADE.md) (#477).
- SCEP: certificates are now backdated 15 minutes like those of every other path (#477).
- CAs: revoking again a CA revoked without a reason its parent's CRL would publish under the CA/Browser Forum mode now gives it that reason, its revocation date kept, instead of `409` (#483).
- Cross-certificates: one revoked without a reason its issuer's CRL would publish under the CA/Browser Forum mode is given it by revoking it again, its date kept; the preflight names it and that route (#483).
- HSM: `POST /api/v2/hsm/keys/{key_id}/sign` answers `409` for a key that backs an X.509 or SSH CA, which signs through its CA only (#483).
- CAs: turning the CA/Browser Forum mode on now signs a new CRL and drops the cached OCSP answers of the CA; the activation and a switch-off of CRL regeneration are judged after their write, so neither passes beside the other, and a CA restored into the mode is refused while a node older than 3.7 runs (#483).
- ACME: under a CA in the CA/Browser Forum mode, an order whose `notAfter` only fits from now was accepted and then refused at every finalize; newOrder now counts from the backdated start, and dates the mode refuses at finalize make the order `invalid` with `malformed` (#483).
- Auto-renewal: the 12-hour pass no longer renews certificates shorter than 36 hours, which it could miss; they renew through their protocol and a run counts them as `too_short` (#477).

## [3.6] - 2026-12-05

### Changed

- Chinese interface: fourteen texts rewritten to read like Chinese rather than the English sentence, and translation conventions written down in `docs/TRANSLATIONS.md` (#467, #472).
- API: every connection test answers `200` only when it passed; a failed test answers `400` typed `urn:ucm:problem:connection-test-failed`, with `data.success` false and `details.reason` (see UPGRADE.md). The ACME domain test no longer reports a pass when the provider refused the TXT record, and an unknown webhook or Microsoft CA connection answers `404`. An unreadable saved secret is named `secret_unreadable` on the tests listed in UPGRADE.md, an OPNsense answer that is not its API's JSON and a host the DNS does not resolve are failed tests rather than `500` or a loopback refusal, and an LDAP search the directory refuses fails the SSO tests.

### Fixed

- Overview: the Test button of an HSM tile reported a passed test when the module failed it; it now shows an error naming the module and the server's message (#469).
- Overview: when the authorities cannot be read, the hierarchy card counted each authority's issuances over 30 days under a 7-day label; it now counts 7 days and lists the most active first (#470).
- Overview: the failures figure, which adds ACME, SCEP and EST, opened the To handle card filtered on ACME, or the whole queue when ACME had no row; it now shows the Automation health card, one row per protocol, and a To handle type asked for without rows stays chosen and says it is empty (#471).

## [3.5] - 2026-12-03

### Added

- Windows enrollment: a policy URL authenticated by the TLS client certificate, `/ADPolicyProvider_CEP_Certificate/service.svc`, serves the policy of the profile the certificate records, so a computer that holds a valid certificate renews without Kerberos, FIPS mode included. It needs mTLS or a proxy that forwards the verified certificate, and the settings show the URL with a warning while mTLS is off; the admin guide and the help say when Windows autoenrollment renews over it and when it asks for a new certificate instead (#465).
- Access control: a custom role or a group can limit the certificate, CSR, CA, private key, approval and key recovery permissions it grants to chosen CAs (Scope: CA), and the built-in role No access (`none`) lets an account hold only what its custom role and groups grant (#464). Lists, counts, searches, exports, the overview, reports, approvals, key recovery, API keys and live updates then hold only that account's CAs, and the console offers each certificate the actions its CA allows.

### Changed

- Global search: a pending signing request is found only by a reader of the CSR list, an account limited to some CAs finding its own requests only, as the CSR list shows them (#464).
- Reports that list or count certificates require `read:certificates` besides the audit permissions, the overview counts only what the account may read, and the ACME and SCEP items of the work queue and the ACME, SCEP and EST health series need their protocol's read permission (see UPGRADE.md) (#464).
- System status and `/stats/overview`: the OCSP and CDP counts hold the CAs the account reads, the ACME and SCEP counts need `read:acme` and `read:scep`, and `active_users` needs `read:users` and counts the active accounts instead of always reading 1 (#464).
- Approvals and counts: a request whose requester lost `write:certificates` on its CA is closed as rejected at the first approve vote, and the certificate counts of CAs and templates count only what the caller reads. `GET /api/v2/cas?for=` lists the CAs of that permission without `read:cas`, which then issues, signs and imports on them, and `decision_rights` reads `no_permission` without `write:approvals` (see UPGRADE.md) (#464).
- FIPS mode, Kerberos: the Kerberos library is accepted only when its OpenSSL is in FIPS mode and derives the AES-SHA1 keys of Active Directory (see UPGRADE.md) (#465). The readiness check warns when KRB5KDF runs outside the FIPS module, as on RHEL with `FIPS:AD-SUPPORT` (`kerberos.krb5kdf_default_provider`), when the module serves it unapproved (`kerberos.krb5kdf_not_approved`), and before the switch that it is judged only in FIPS mode (`kerberos.krb5kdf_unjudged`) (#465).
- Windows enrollment: a renewal on the CES Certificate binding under a revoked issuing CA answers `503` naming that CA, and is audited, instead of `500` `Certificate renewal failed` (#465).
- Windows enrollment: the UsernamePassword and Kerberos policy URLs answer `503` naming the issuing CA of the profile when it is revoked, itself or up its chain, and audit the refusal, instead of serving its policy (see UPGRADE.md) (#465).
- Bulk CSR signing on a CA without its key or certificate answers `400` `CA is not valid for signing`, as signing one request does, instead of `404` (#464).
- Certificate lists, the CSR lists, a CSR's detail and the answers of the certificate and CSR actions name the other member of a hybrid pair (`related_certificate_id`) only to an account that reads it, as the certificate detail does; the WebSocket room of a CA names no certificate of another CA (#464).
- Access Control: a custom role returns `inherited_permissions` and `inherited_scopes`, what its parent chain grants as authorization reads it; the permission grid draws the first as inherited, a permission the role also grants itself included, and names the CAs of the second (#464).
- SSO provider form: an empty default role reads **None: refused, or Viewer for a new account under a rule without base role**, and a rule's empty base role reads **Default role**, which is what sign-in does with them (#464).

### Security

- API keys: a key now stops working with the key that created or regenerated it, and creating, listing or managing another key with an API key needs `write:apikeys` (`read:apikeys` to list or read them) (see UPGRADE.md).
- API keys: the routes of the owner's account (profile, preferences, sessions, mTLS certificate and security key lists, sign-out) answer only a signed-in session, and the dashboard, activity, effective policy and certificate tools ask a key for the scope they serve. `GET /api/v2/auth/verify` tells a key what it is and holds, without the account's e-mail, factors, preferences or CSRF token (see UPGRADE.md).
- Updates: an API key with `write:updates` installs what the instance's update channel offers; a prerelease or development option, or a major upgrade, needs `admin:system` (`403`), and a non-boolean option answers `400`. `whatsnew` no longer accepts an API key.
- Background jobs: cancelling a running job needs the permission of its type (`admin:system` for a backup); `write:backups` reads the job (403 otherwise, see UPGRADE.md).
- Helm chart: with HA, `redis.url` is kept in the chart Secret and referenced by the Deployment instead of being written in the pod spec; `redis.existingSecret` and `redis.existingSecretKey` use a Secret of your own.
- Two-factor authentication: authenticator app secrets are stored encrypted with the database key (`UCM_DB_ENCRYPTION_KEY`). Secrets stored before are encrypted by a task of the elected node, every 15 minutes once no node older than 3.5 runs, or at their next accepted code (see UPGRADE.md).
- Database backend: testing, switching and migrating the database now need a signed-in session, and switching or migrating asks the password again (or the authenticator code of an account without one); an API key is refused (see UPGRADE.md).
- Email settings and Base URL: the SMTP target, the OAuth2 consent of its mailbox, the email templates and `base_url` now change only in a signed-in session; an API key is refused with 403, whatever its scopes (see UPGRADE.md).
- ACME client: an order reusing a stored key (`key_source` `reuse`) took the private key of any certificate with `write:acme` alone; it now requires `read:certificates` and `read:private_keys` on that certificate's CA (see UPGRADE.md) (#464).

### Fixed

- Detached windows: a window no longer shows for a moment without its styles while they load, with a row's action covering its value.
- API keys: regenerating a key appended "(regenerated)" to its name until PostgreSQL refused it, leaving the old key in place, and a name longer than 100 characters answered 500. A regenerated key keeps its name, its row and its id, and a name is checked (1 to 100 characters).
- Spanish and Portuguese interfaces: Smart Import read "Smart Importar"; it is now "Importación inteligente" and "Importação inteligente".
- Certificate and CA panels and windows, and the Authorities page: a row's action (Add a comment, Edit, Enforce) no longer covers its value, on one column or two, a comment no longer shows one letter per line, and a label no longer breaks inside a word.
- CA panel and window: a display name with no break point (joined by underscores) folds in its column instead of running under the button or past the panel's edge. In browsers without `calc-size()`, the action of every row that has one (such as Edit, Enforce) sits under its value.
- ACME account and SCEP panels: a long contact address or a revealed challenge wraps inside the panel instead of running past its edge; in a column wider than 380 px it reads under its label, its actions beside the label.
- Certificate panel and window: in a column wider than 380 px, a comment reads on the column's full width under its label, Edit comment beside the label, instead of in a narrow strip beside the button.
- CA panel and window: the two actions of the missing key notice (Import private key, Use a key from the HSM) sit on their own line, apart from each other, and no longer read as one link.
- Certificate details: a UUID reference in Metadata (Reference ID, CA reference) wraps inside its chip instead of running under its Copy button and scrolling the panel sideways.
- CA panel and window: a sub-CA name on two lines starts at the left like the others, and the counts of Still chaining to this CA no longer touch the list under them.
- Detached windows: an authority's window scrolls again, so what lies below its height (revocation, actions, cross certificates, folded sections) can be reached.
- Detached windows: the heading of a certificate or request wraps in a narrow window, the name on its own line with its badges and actions under it, instead of squeezing the name to one letter per line over the badges.
- Detached windows: a low window keeps its section tabs in view and scrolls only the section's content; its heading tightens and More details no longer covers the panel.
- Detached windows and inspector: the name in a detail's heading also shows in its tooltip, which gives it in full when a low window cuts it short.
- Detached windows: an authority's window follows its own width rather than the browser's, in one column when narrow and in two from 760 px, its action buttons at their width.
- CA panel and window: in two columns (a window from 760 px wide, the Authorities page above 800 and up to 1000 px) the facts fill both, identity and key on the left, issuance and revocation on the right, instead of leaving the right half empty.
- Comparison window: in a low window the table keeps a useful height (240 px, or the window's height when lower) and the summary scrolls away above it.
- Comparison: two certificates fit side by side without a sideways scroll, in a window or on a phone, as long as each column keeps 130 px (100 px under 400 px wide).
- Comparison: a long property name breaks at a syllable with a hyphen, in the interface's language, instead of anywhere in a word.
- Export dialog: the radio button of a format with a long description keeps its size instead of shrinking to a dot.
- French interface and built-in help: guillemets stay with the text they quote at a line break.
- Detached windows: a smaller browser window, or a click on a window's title bar in one, no longer overwrites the place and size chosen for it, which come back once the browser grows again; a window moved there keeps the size chosen, and a reload in a smaller browser no longer draws a window off screen; a window no longer slides over the masthead when it is dragged, resized or squeezed.
- Interface: the list of windows in the status bar, the notifications, the account menu and the modules menu opened behind the detached windows, and the Ko-fi card covered them; they now open in front of both, and the Ko-fi card stays behind the windows.
- Interface: just above phone width, the status bar could wrap inside its single line and push the list of windows out of reach; it now keeps one line and shortens the shortcuts, then the service state and the HA node's name, then the activity's labels, with the live connection indicator and the list of windows kept in view.
- Lists: the inspector docked at the bottom could cover the whole list on a laptop screen (1280x720, 1000x700); it now shrinks to leave the list's header and three rows in view, down to the height of its own title and tabs, without changing the height you saved or moving the page under it.
- Lists with views: with the inspector docked at the right, the last view tabs ran under it and could not be clicked; the row of views now wraps and scrolls inside the list's column.
- Top bar: in German from 1000 to about 1024 px wide, the Modules button ran under the search field; the bar now fits its links again as soon as they change, and drops their icons when tighter spacing is not enough.
- Interface: at a width between 800 and 801 px, as a browser zoom can give, the language choice showed in both the top bar and the account menu and the bar, the CA tree and wide dialogs lost their desktop layout; that width now gets the desktop layout throughout.
- Phone: a page title made of one long word (such as the German "Zertifikatsanforderungen") ran under the page's buttons; it now breaks with a hyphen.
- Phone: the module picker cut a long module name short without any mark; it now ends it with an ellipsis and names it in full in its tooltip.
- Smart Import, Conformance lint and Trust store > Add from managed CAs: the dialog could scroll sideways (hidden file field, profile buttons, CA type badges); it now keeps to its width.
- Search (Ctrl K): in a low window the whole dialog scrolled and its search field left the view; only the results scroll now.

## [3.4] - 2026-12-02

### Added

- Overview: a Revocations per day card charts the certificates revoked per UTC day over 7, 30 or 90 days, with the period's total and a link to the revoked certificates; it comes last on an existing layout.
- Overview: under the four figures, a line counts the pending signing requests, the revoked certificates and the SSH certificates again, each opening its list for an account that may read it.
- Search (Ctrl K): a revoked or expired certificate found carries its state badge, as in the certificate list.
- Discovery: the found certificates have two more views, Expiring within 30 days and Expired, counted and filtered by the server for the list and the export (`expiry` parameter of `GET /api/v2/discovery` and of its export).
- `POST /api/v2/csrs/preview-sans` returns the alternative names a certificate signed from a CSR will carry, by the signature's own rule; the Sign CSR review shows them.

### Security

- SQLite: a CA or template created after the last one was deleted took its id, so a pending approval request naming the deleted CA was issued by the new one; CA and template ids are no longer handed out again, on new and upgraded databases. Deleting a CA now closes the approval requests waiting on it, and an approved request is issued only by the CA it names (see UPGRADE.md).

### Changed

- `GET /api/v2/dashboard/certificate-trend` answers `500` when its counts cannot be read, instead of an empty trend that the Revocations per day card would show as a window without revocation.
- Discovery: the certificates found show the name of their host (SNI name, else reverse DNS name) above its address, the detail panel has a "Reverse DNS name" row, and the search also matches both names, in the list and the export (#461).
- Discovery: resolving the reverse DNS names now runs in the background on the list's profile, or on everything found, eight lookups at a time with two seconds each, and writes the names as it goes; the button shows the progress, a host can be resolved from its detail panel, and `POST /api/v2/discovery/bulk-resolve-dns` answers `202` (see UPGRADE.md). A stale name is cleared only when the DNS servers confirm the host has no PTR record; a time-out keeps it (#461).
- Settings, Account, Certificate Tools, Operations and the protocols' configuration: every card now takes the whole width of its column, as the scheduler's table did, instead of stopping at 960 px on a column narrower than 1280 px; a field keeps its own cap at every width above a phone's (640 px long, 220 px short).
- Webhooks: the `timestamp` of every delivery and the `test_timestamp` of the test event were UTC without zone (`2026-12-01T10:00:00`); they now end in `Z`, deliveries already queued included (see UPGRADE.md).
- `POST /api/v2/tools/decode-cert`, `/tools/decode-csr` and `/tools/check-ssl` write each name of `extensions.subject_alt_names` as `TYPE:value` (`DNS:www.example.com`, `IP:192.0.2.1`), the form of a certificate's `san_combined`, instead of a Python object such as `<DNSName(value='www.example.com')>` (see UPGRADE.md).

### Fixed

- Discovery: the DNS query that confirms a host has no reverse DNS name kept the DNS servers read when the service started; a change of `/etc/resolv.conf` is now used by the next lookup, without a restart.
- Interface: a server time sent without zone was read in the browser's time zone, so dates, times and countdowns were off by its offset; such a time is now read as UTC, as the server writes it.
- Lock screen and sign-in greeting: an account holding a custom role was shown with its built-in role (for example "Viewer"), and the lock screen changed role after a reload; both now name the custom role, as the sign-in and `/api/v2/auth/verify` answers carry `custom_role_name`.
- Users > Groups > Manage members: the dialog ticked the account whose id was that of a membership, not the members, and saving added or removed the wrong accounts; it now ticks, adds and removes the group's members.
- Users > Groups > Manage members: opened before the group's members had loaded, the dialog ticked none of them and saving removed them all; the button now waits for the members.
- Discovery: a scan with the profile's "resolve reverse DNS" option could take several seconds per host on a slow DNS server, for that name and for the SNI fallback by PTR name; each lookup now stops after two seconds, and the scan clears a stored name the DNS servers confirm is gone (#461).
- Settings: the sections menu (and the section list of a phone) stayed on the last section clicked while the page scrolled; it now marks the section being read, whatever scrolls the page or resizes it, and the last one at the foot of the page.
- Certificates > Issue with a provided CSR: reviewing any CSR failed with "The CSR cannot be read: e.match is not a function"; the review now names the request after its CN, or, without subject, after the name its signature takes, and the CSR is signed. Decoding a CSR (API and Certificate Tools) now lists its requested SANs (#462).
- Certificates > Issue with a provided CSR: the review said "None" for the alternative names of a CSR that has some, and left out those the signature adds; it now lists the names the server will sign: the CSR's, those its CN or emailAddress give, and those added in the dialog, once each (#462).
- Certificate Signing Requests: the PEM tab of a pending request said "No PEM for this certificate."; it now shows the request, in the panel and in its detached window.
- Certificate Signing Requests: the panel listed only the DNS names of a request; it now lists every alternative name (IP, email, URI, UPN), as its detached window does.
- Certificate Tools: the SSL Checker and the certificate and CSR decoders showed the alternative names as Python objects (`<DNSName(value='www.example.com')>`); they now show the names, a DNS name bare and another type before its value.
- Certificates and Certificate Signing Requests: a post-quantum key was named without its NIST level and without the post-quantum chip; the panel and its detached window now show "ML-DSA-65 (level 3)" and the chip, as an authority's do.
- SSH CAs > Edit: the key algorithm read Ed25519 whatever the CA's key, and after saving the panel's key type showed Ed25519 until the CA was opened again; the form now shows the CA's own key type, with the size of an RSA key read from it (an HSM or imported key may have fewer than 4096 bits), and the panel what the server saved.
- SSH Certificates: the panel's CA section never showed the fingerprint of the issuing CA; the certificate API (`GET /api/v2/ssh/certificates` and `/<id>`) now sends it as `ca_fingerprint`.
- HSM: the Config tab of a provider opened from the list showed empty fields, slot "Auto" and mount path "transit" whatever its configuration, until a connection test; the panel now reads the provider's own configuration when it opens and after its configuration is saved.
- Key recovery: the times a request was made, decided and recovered were shown shifted by the browser's offset from UTC (an hour early in Paris, a request just made "1 h ago"); the API now sends them in UTC with their "Z".
- Approvals > Log: the time of each vote was shifted the same way, and a vote cast within that offset of the request was listed before it; votes are now sent in UTC with their "Z", the ones stored before included.
- API: a few dates and times were still sent without their zone, which a browser reads as local time: Windows enrollment profiles, ACME client accounts, audit retention and cleanup, TSA signer candidates and the configured signer, Microsoft CA health, the rolling update campaign, a certificate issued on approval, the overview's recent activity on SQLite, and the challenge states of an ACME proxy order, three of which were in the server's local time. They now end in "Z" (see UPGRADE.md).
- Smart Import: the analysis never said which key went with which certificate, nor where each certificate stood in its chain, so the "Has matching key", "Root" and "Intermediate" marks never showed; `POST /api/v2/import/analyze` now fills `matched_key_index`, `matched_cert_index` and `chain_position` of its objects.

## [3.3] - 2026-11-30

### Changed

- The Docker image applies the Debian updates published at the time it is built, instead of keeping the packages of its base image.
- Chinese interface: about a thousand strings reviewed, with one term per concept, X.509 terms from GB/T 20518-2018 and four sentences whose meaning was lost restored (#460, thanks @sdjnmxd).

### Fixed

- Opened from an address outside the local network, the 3.2 interface could use up the rate limit and leave its pages loading (429). The interface's own files (scripts, styles, fonts) no longer count against either limiter; the API and the protocols keep theirs.
- Settings > Updates: release notes with long command lines no longer widen their group past its column and under the automatic updates beside it; a long line now scrolls inside its own block.
- The "What's new" window shown after an update: a long command line in the notes scrolls inside its block instead of scrolling the whole text sideways.
- Account menu, requests and templates: a long email address was cut in the middle of a word; it now wraps after its @, dots or hyphens.
- Certificate Tools > SSL Converter: a download button that names a long file now wraps inside its group instead of running past it and widening the page on a narrow screen.
- Overview and `GET /api/v2/dashboard/certificate-trend` on SQLite: an expiration, issuance, revocation or health event in the last half millisecond of the 29th, 30th or 31st of a month was counted on the next day, unlike the filtered list. Each now counts on its own UTC day.

## [3.2] - 2026-11-29

### Added

- A root CA whose certificate serial is zero or negative (RFC 5280 §4.1.2.2) can be reissued with the same key from its detail: same subject, key and extensions under a positive serial, signed with the hash its policies and compliance profile take, read as for a root creation (a SHA-1 root comes back in SHA-256), the old certificate kept beside it.

### Fixed

- A security key registration whose public key uses an algorithm UCM did not offer (ES256 or RS256), such as Ed25519, is now refused, as WebAuthn requires.
- DEB: `apt purge ucm` moved a kept `ucm.env`, `master.key` or `audit-chain.keys` that the service account had made a hard link to another file, then made it root only, which changed that other file too; such a file is now archived as a copy of its own.
- The built-in help for the session key now says the rotation is refused in Docker (409) and where the key comes from, in the five help languages.
- A CA certificate with a serial that is not positive no longer floods the journal with a cryptography warning on every read (at most one line per CA and process, when the CA is read); its detail, the CA list and the compliance check flag it, and a certificate the library refuses leaves the CA listed instead of failing.
- A language file that fails to load or never answers no longer holds the first render: after five seconds at most the interface shows English and keeps the chosen language, which it shows as soon as a late file arrives, and tries again at the next switch.
- Duplicate requests when a screen opens: the ACME history, the work queue (shell and Overview cards), the service status, the CA list and the general settings are each asked once instead of two or three times.
- Settings no longer loads up to 500 certificates when it opens: the ACME public TLS certificate selector fetches its list the first time it is used, and the saved choice is named by a single certificate read.
- The first Reports schedule or PDF templates request after a restart no longer waits for the PDF library to load (about 750 ms on a Raspberry Pi); it loads when a PDF is first rendered.
- A native installation without a Base URL, `FQDN` or `UCM_FQDN` ran `hostname -f` three times per API request (60 to 75 ms per request on a Raspberry Pi); the name is now read once at startup, so a host name change takes effect after a service restart.
- The interface's static files (build assets, favicon, fonts), which any cache may keep, no longer carry the session cookie nor `Vary: Cookie`, and serving them no longer reads or writes the session store; index.html, the guide and the API refresh the session as before.
- SAN entries: the interface checks an `xn--` label itself, by the rules the server applies (RFC 5891 and 5892), instead of through the browser's URL parser, so every browser accepts and refuses the same names.
- A merge restore no longer writes one approval request twice and leaves another untouched when a request approved here since the archive shares its creation instant with one approved before it.
- The dashboard compliance card scores each group of certificates sharing a key, signature hash, SAN, lifetime and expiry band once instead of each certificate (about 220 ms to 40 ms at 10,000 certificates), and the dashboard and certificate statistics and the CA list run a fixed number of queries instead of one per figure or per intermediate CA.

### Changed

- Building the interface from source needs Node.js 22.22 or later instead of 20.19, and the release builds use Node.js 24.
- The interface runs on React 19 and react-router 8 instead of React 18 and react-router 7, with the same pages, addresses and Back button behavior.
- The server runs on gunicorn 27, gevent 26, SQLAlchemy 2.1, webauthn 3 and python-dateutil 4.
- The interface is built with Tailwind CSS 4 instead of 3.4 and looks the same; it now needs Chrome or Edge 117, Safari 16.6 or Firefox 128 or later.
- The code of the pages in the menu is fetched ahead, at idle once the current page is shown and when a menu entry is hovered or focused (only pages the account can see, nothing on a data-saving connection, no API call), so opening a page no longer waits for its download.
- Most dashboard cards and the first page of the certificate and CA lists open at once on what the tab last showed, then update from the server, which is always asked again; nothing is shown from memory after a change made in the tab, a sign-out or a lock, while the live connection is down, or once 5 minutes old.
- Swagger UI's files (`/flasgger_static/`) no longer carry the session cookie nor `Vary: Cookie` either; the API documentation page keeps its session.
- An API key sent with a session cookie was checked twice per request and its last use written twice; it is now checked and recorded once.
- The encryption status counted a value whose base64 starts like that of `ENC:` (`ENC8`, `ENC9`, `ENC;`) as encrypted; only values marked `ENC:` count now.
- Each request reads the settings every request needs (HSTS, session limits, public host names) in one query, checks its session or API key once and no longer loads the account's SSO identities: the fixed cost of an authenticated API call falls from 15 queries to 3, the epoch a restore advances still read at every request.
- The general settings and the report schedules are read with one query instead of one per setting (41 and 12 queries before, 2 and 1 now), and the encryption status counts its values in three queries instead of one per row.
- The interface loads only English and the language in use; the other languages are fetched when selected, which cuts the main script from 5.5 MB to 1.2 MB (370 kB compressed).
- The update check serves the last answer from GitHub up to 6 hours old, with its age (`checked_at`, shown as "Last checked"), and remembers a failed check for 15 minutes, so opening Settings no longer waits for GitHub; "Check now" (`force=true`) always asks it. Install takes the version the operator confirmed and answers 409 when GitHub now gives another one.
- Settings reads a section's data when the section comes into view (first the one a `?tab=` link names), then the sections beside it while the browser is idle: opening the page from another one sends 7 requests instead of 33.

## [3.1] - 2026-11-27

### Added

- CAs: the display name and a free-text description can be changed from the CA's panel, set at import (CA import, certificate import of a CA and smart import) and come back from a backup, without touching the certificate (#459). A re-import keeps the name given since, and every change, from the panel or a re-import, is audited with the old and new values.
- Instance state for a console that watches several instances: `GET /api/v2/system/instance` gives the version and channel, mode and nodes, database engine, health, CAs, update, last backup, FIPS and a stable instance identifier, without any secret, to a key holding the new `read:instance` scope (#403).
- API keys: `write:backups` starts a backup and `write:updates` installs an update, so a console's key no longer needs `admin:system`; the account page offers an "Instance management" preset with them, `read:instance` and `read:settings` (#403).
- API keys: a key can be limited to source addresses (IP addresses or CIDR networks), set at creation on the account page or with `allowed_networks`; from any other address it is refused with 403 (#403). In HA such a key is refused (409) while a node older than 3.1, which would accept it from anywhere, is still running.
- Documentation: [Managing several instances](docs/MANAGING_INSTANCES.md) describes what a console watching several instances can rely on: the state route, the scopes and source networks of its key, and the instance identity across restarts, HA nodes and restores (#403).
- CAs: a CA imported without its private key can be attached to the key an HSM provider still holds (Use a key from the HSM in its details): only the provider's keys whose public key is the certificate's are offered, and the key must sign for the certificate before the CA takes it (#458).
- SSH CAs publish their KRL at `/ssh/krl/<refid>`, without authentication: the version changes only when a certificate is revoked, which publishes it at once, and a client that sends the ETag back gets `304` while nothing changed (#451).
- SSH agent: `curl -fsSL https://<ucm>/ssh/setup/<refid>/agent | sudo sh` makes sshd read the KRL of a user CA and installs a timer that pulls it every 15 minutes, checks it and reloads sshd only when it changed; `--uninstall` removes it (#451).
- SSH host enrollment: an administrator creates a single-use enrollment token for a host CA and the host names it allows, and the agent installed with it exchanges the token, signed with the server's host key to prove it holds that key, for a host certificate of that key, which sshd then presents (#451).
- SSH host renewal: once a host certificate has 30 % of its lifetime left, the agent signs a UCM challenge with the host key the certificate certifies and installs the new certificate; revoking the host, or its certificate, ends its renewals (#451).
- SSH Hosts page (Modules > Administration): the enrolled servers with the state of their host certificate, automatic renewal and last KRL pull, the Revoke host and Pause renewal actions, and the enrollment tokens, created there, shown once and revocable (#451).

### Changed

- Settings and Account on a wide screen: once the form column reaches 1280 px (a window of 1552 px) a card takes the whole column and lays its groups of fields in two columns, with tables, notices and test lines across the card. Narrower windows keep the 960 px cards; no field or text grows (long fields stop at 640 px, help texts at 62 characters, notice texts at 78).
- Certificate Tools, Operations and the configuration of ACME (server and client), SCEP, EST and TSA follow the same rule: on a wide screen the card takes the column and a group of fields alone in it takes the whole card, its fields at the left with the same limits; an editor, a list or a result uses that width. A notice of these pages runs across its card, its text held to 78 characters.
- Lists: above the phone width the search field of a toolbar stops at 540 px instead of taking the whole line; the filters follow it and the tools (columns, density, export, refresh) sit at the right edge.
- Dialogs: the help texts of a form dialog (Create Template, the policies, the CAs and the others) wrap at 78 characters like the notices, instead of running the whole width of a wide dialog.
- Certificate inspector, Extensions tab: in a wide inspector (1100 px or more) the value of an extension sits beside its name, the names of a column on one width, instead of at the far right of its column.
- Reports: from a 1550 px window the reports that are not scheduled are listed two abreast, so the Download and Schedule buttons of a report stay near its name.

### Security

- Docker: the code, the venv and the start scripts of the image belong to root, as in the DEB and RPM packages, so code running as the `ucm` account can no longer change what the container runs at its next start; that account keeps only `/opt/ucm/data`, `/var/log/ucm` and `/etc/ucm`.
- Key recovery: two simultaneous downloads of one approved request both received the private key, and a later account reusing a deleted requester's name could collect it; the first download now claims the request and the others get 409, and the requester is recognised by account id.
- API keys: a key could rename, revoke and then delete any other key of its owner, a wider one included; it now manages only itself and the keys whose every scope it and its owner still hold (403 otherwise), as regenerating already required.
- SSH CAs: a description holding `$(...)`, backquotes or a line break ran as a command on every server that installed the setup script (sh or PowerShell); the scripts now print it as a quoted literal, ASCII only in PowerShell (Windows PowerShell reads the script in the ANSI code page), and a description with a control character or a line break is refused with 400.
- ACME server: a CAA record with `validationmethods` did not stop issuance for an auto-approved domain, which used no listed method (RFC 8657 §4); the order is now refused, and an auto-approved authorization, from an order or newAuthz, lists no challenge instead of claiming them valid; an authorization validated by several challenges passes only when every method is listed.
- ACME server: the HTTP-01 check, and the ACME client's own self-check, read the whole challenge response, so an endless body exhausted the server's memory; the body is now refused past 1 KiB or when compressed, and the fetch, redirects included, is cut off at a fixed deadline once connected, however slowly the server answers.
- ACME server: a TLS-ALPN-01 validation of a name resolving to many addresses that never answer held a worker ten seconds per address; the connections and the handshake now share one 30-second deadline.
- Backup restore: a merge no longer lifts a revocation made here after the archive was taken on SSH certificates, which went back off the KRL, SSH hosts, cross-certificates, API keys, authentication certificates, ACME accounts, EAB credentials or DNS UPDATE keys, and it no longer makes a single-use EAB credential consumed here usable again. An archive can still revoke them.
- Backup restore: a merge no longer puts a key recovery request recovered, rejected or cancelled here back to its archived state, so a recovered key is no longer handed out a second time. The same holds for approval requests approved, rejected, expired or cancelled here and SCEP requests approved or rejected here, which no longer become pending again, so an approval no longer issues a second certificate.
- Backup restore: an EAB credential from an older archive of another installation (one without reference identities) no longer names whichever account holds the source's user number here as its creator or revoker.
- Backup restore: a merge no longer puts back the archived key of an ACME account whose key was changed here (RFC 8555 §7.3.5): the account keeps its current key.
- Settings, SMTP OAuth: the console accepted an authorization result posted by any window, the provider's page included; it now takes it only from its own popup on the console's origin.
- Operations, OPNsense import: the API key and secret were kept in clear in the browser's session storage after a connection test and survived a sign-out; only the host, port and TLS check stay there now, the credentials are held in memory until sign-out.
- Email settings: `write:settings` (the operator role) could point the SMTP server, and with it every password-reset link, at a host of its choosing; the SMTP target (host, port, security, authentication, account, sender, OAuth2 client, endpoints and consent) now changes only with `admin:settings`, like `base_url`, and so do the email templates, which wrap those links.
- Email: STARTTLS and implicit TLS accepted any certificate, so an attacker on the path to the relay received the SMTP password and every message; the relay's certificate and name are now checked against the system trust store.
- Account: an open session alone could register a passkey or enrol an mTLS certificate, either of which then signed in without the password or second factor; both now ask the password again, or the authenticator code of an account without one.
- Account: an open session alone could create or regenerate an API key, which keeps working after a password change; both now ask the password again, or the authenticator code of an account without one.
- Account: an open session could change the profile email, where password-reset links go, without the password and without a trace; the change now asks the current password, is audited and is announced to the old address, also through the user administration routes on one's own account, which ask it as well to enrol one's own mTLS certificate.
- ACME proxy: the connection test, which fetches a URL given in the request, needed only `read:acme`, so the read-only auditor could probe internal addresses; it now needs `write:acme`, like the other connection tests.
- Certificate Tools, SSL Checker: any account or API key could open TLS connections to any host and port, and the name was resolved again after its check; it now needs `admin:system`, as network discovery, refuses loopback and cloud metadata addresses and connects to the addresses it checked.
- Global search: certificates, CAs and templates were listed to any account or API key, whatever its scopes; each group now needs `read:certificates`, `read:cas` or `read:templates`, like the lists they come from.
- ACME Custom Command DNS provider: holding `write:acme` was enough to run any program as the service account; the provider now runs only root-owned hooks of `/etc/ucm/dns-hooks`, named without a path (see UPGRADE.md to move an existing script).
- WebAuthn: a passwordless login or a passkey unlock accepted an assertion without user verification, so a key without a PIN opened a session alone; both now require it (W3C WebAuthn, section 7.2 step 17), the second step after a password still accepting a key without it.
- Package updates: the root watcher installed whatever package path the service account wrote; it now installs only a release package of the updates directory, copied out of that account's reach and checked against the release's `.sha256` fetched by root, declaring a version above the installed one, and no longer runs `rpm -U --force`.
- Package updates: the root watcher appended to `/var/log/ucm/ucm.log`, wrote its result and read its trigger through links the service account could lay there, which let that account write a line of its choice into any root file; it now logs to the journal only (`journalctl -u ucm-watcher`, also in the system logs page and the diagnostic bundle), refuses links, and makes control characters visible.
- Packages with `UCM_FIPS_BUILD=1`: root wrote `/var/log/ucm/fips-build.log` and its failure marker through a link the service account could lay there; a link there is now replaced, never written through.
- Packages: generating the HTTPS certificate wrote the key and chowned `https_*.pem` through links the service account could lay in `/opt/ucm/data`, so a configure could overwrite a root file and give it to that account; the pair is now generated in root's own directory and put in place without following a link.
- Packages: the install wrote `/etc/ucm/ucm.env` (secrets, `DATA_DIR`, `UCM_FIPS`), its temporary copy and their modes through links the service account could put in their place, corrupting any root file or giving it that account's mode; a `ucm.env` that is a symbolic or hard link or not a regular file now stops the install before the Python environment is built, and the file is read, written and restricted only through descriptors, never through a link.
- Packages: the step that gives `/opt/ucm`, its data, `/etc/ucm` and `/var/log/ucm` to the service account walked them by path, so a directory swapped for a link during the walk could hand a root file to that account; the walk now goes through directory descriptors and never enters a link inside them (a linked data directory itself is still followed); a directory or file is changed only through its descriptor, and an entry changed during the walk is named and passed by instead of stopping the install.
- Packages: the install gave all of `/opt/ucm` to the service account, the venv and the update watcher script that root runs included; `/opt/ucm` is now root's and writable by root alone, the account keeping only `/opt/ucm/data` and `/opt/ucm/backend/data`, which its unit writes.
- Packages: a hard link the service account laid in its directories to a root file could be read into `ucm.env`, or have its mode or owner changed by the install; a regular file with a second name is now refused by those steps and left as it is, except one of that account's under `/opt/ucm`, which goes to root.
- DEB: `apt purge ucm` removed the files around a kept `.ucm-archive-*` by path, so a directory of `/etc/ucm` or `/var/log/ucm` swapped for a link during the purge had a root directory emptied; the purge now walks them by descriptor, never enters a link, and goes through directories nested however deep.
- Packages: archiving what a removed UCM left appended `/var/log/ucm/leftover-archive.log` through a link left at that path; such a link is now never written through.
- Packages: logrotate rotated the gunicorn logs as root in `/var/log/ucm`, a directory the service account owns; it now rotates them as that account (`su ucm ucm`).
- `init_db.py` printed the database URL with its PostgreSQL password; it now prints the engine and database name only.
- ACME server: a `%` or `_` in a challenge URL acted as a wildcard and found another account's challenge, whose URL the error then named; the challenge URL is now matched literally.
- ACME server: an ES256, ES384 or ES512 JWS signed in DER instead of R||S was accepted; only R||S of the curve's exact length, on the curve the algorithm names, is now accepted (RFC 7518 section 3.4).
- Access log: a double quote in a parameter's name (`my"password=`) left its value in the log, and one in a secret value left the rest of it; both are now masked.

### Fixed

- Packages: on a host whose name is longer than 64 characters, generating the HTTPS certificate failed without a message (the DEB install stopped, the RPM install went on without it); the common name is now the first label, cut at 64, the whole name stays in the subject alternative name, and a failure prints the OpenSSL error.
- Docker: when the first start stopped before UCM registered the SoftHSM token it had just created (database not ready, `docker stop`), the token's PIN was lost and `SoftHSM-Default` was never created; the PIN is now kept in the data volume until the provider holds it, and removed once the token is gone or `SoftHSM-Default` opens another token; FIPS mode (unless `UCM_FIPS_ALLOW_SOFTHSM=1`) no longer creates the token.
- Helm chart: an HA render without cluster access (`helm template`, GitOps) drew a new `UCM_SECRET_KEY` at each render without restarting the pods, so pods started from two renders had different session keys; it now refuses to render until `secrets.secretKey` is set.
- ACME server: a key-change refused because the new key belongs to another account now names that account in a `Location` header (RFC 8555 §7.3.5).
- ACME server: the CAA search stopped below the top-level label, so a record at the apex of a single-label zone (`internal`, `corp`) was ignored; every ancestor short of the root is now searched (RFC 8659 §3).
- Docker: without encryption, a rotation of the session key answered success without applying the new key (500 only on a read-only root) and the Session key card still offered it; the API now answers 409 naming where the key lives (`UCM_SECRET_KEY` or `/etc/ucm/secret.key`), and the card disables the button and says so.
- Docker: without `UCM_SECRET_KEY` the image generated a new session key at each start, so a restart signed every session out and broke what was signed with the key; the key generated at the first start is now kept in `/etc/ucm/secret.key` and used again (#457).
- Dialogs: a message raised while a dialog was open was drawn under its blurred backdrop, unreadable and its buttons out of reach; the error or warning that answers a form dialog now shows in the dialog above its buttons, and any other message is drawn above the dialog; on a phone a message takes the screen's width instead of half of it (#456).
- Web interface: after a restart of the service that changed `SECRET_KEY` (before 3.1, a container without `UCM_SECRET_KEY` generated one at each start), a page left open stayed signed in but every save failed with `403 CSRF validation failed`; a token now stays valid for the session that received it, and a refused token is renewed and the request sent once more, with a "reload the page" message if that fails too (#457).
- Overview: a figure that leads to the queue, clicked while the queue card was hidden or still loading, neither scrolled to the card nor focused its title; the request now waits for the card to load.
- Settings > Security: the encryption text gave /etc/ucm/master.key as the master key's place; it now names the master.key file of the configuration directory or KEY_ENCRYPTION_KEY, the Key source row shows that variable rather than the file when the key comes from it, and the help says the configuration directory follows UCM_CONFIG_DIR.
- Phone cards: the OCSP state of a CRL, the approval of a policy and the last success of a deployment target showed a bare value ("Inactive" read as the CA's state); each now follows its column name.
- Phone: tapping an authority in the tree, or the To handle figure of the overview, scrolled the panel or the queue with its title under the sticky header; whatever a scroll brings into view now lands below it.
- Aurore palette: the sticky action bar of a long dialog (Create CA, Create Template, policies, issuance) stood out as a solid band over the translucent dialog; dialogs are now opaque, the bar on the same ground.
- Password reset page: the minimum length was fixed at 8 characters; it now follows the password policy, as the other password forms do.
- Operations, bulk actions: the result message named the action by its internal code ("revoke: 3 succeeded", in every language); it now uses the translated action name.
- ACME EAB credentials and API keys: a double click on Generate or Create key created two, the first one live but its secret never shown; the button is now disabled until the creation returns.
- ACME client: a second click or Enter on Request certificate while the first request ran created a second order at the external CA; the button is now disabled until the request returns.
- ACME proxy: a dns-01 challenge whose automation died with its process (a restart, a turn of a rolling update, a lost node) stayed marked as started, so the client got `processing` forever and the name could not be issued through the proxy; past the propagation timeout and delay plus 10 minutes, measured on the PostgreSQL server clock in HA, the next authorization read or challenge response starts it again.
- HA: the lock around the read, merge and write of a DNS-01 TXT record was a file on each node, so two nodes publishing values on one name (`example.com` and `*.example.com`) could each erase the other's and fail an order; in HA on PostgreSQL it is now an advisory lock shared by the nodes.
- ACME server: a response to the challenge of a pending authorization past its expiry, or of an expired order, ran the validation and could turn the authorization valid; the authorization and its order now become invalid first and the challenge is returned invalid (RFC 8555 section 7.1.6).
- OCSP: with two records of one CA (same subject and key), a revocation, a lifted hold or an external CRL cleared the cached answers of only one of them, so the responder could answer `good` for a revoked certificate until nextUpdate; the cache of every twin record is now cleared.
- HA: a node whose clock differed from the leader's by more than two passes showed the scheduler state as stale for good, or never; the state the leader publishes is now judged on the PostgreSQL server clock.
- HA: the scheduler leader wrote its heartbeat only between two tasks, so one task longer than three passes (an ACME renewal waiting on DNS) showed the cluster without a leader and let a restore or a rolling restart pass it over; the leader now beats while a task runs, as long as it holds the lock. During such a task a restore now waits for the maintenance acknowledgment and answers 409 `maintenance_not_acknowledged` after 30 seconds instead of passing the leader over.
- HA: a node whose clock ran more than 10 minutes ahead purged the WebSocket events the other nodes had just relayed; the relay now stamps and purges its rows on the PostgreSQL server clock.
- Docker guide: `UCM_FQDN` was documented with the default `ucm.example.com`; the image uses `ucm.local`, which the guide now gives.
- Packages: the firewall script promised a prompt that could never appear, and `UCM_FIREWALL=ask` opened the port without asking; it now never prompts and changes the firewall only on `UCM_FIREWALL=yes`.
- DEB: removing the package left `ucm-watcher.path` enabled and watching the data directory without its unit files; it is now stopped and disabled with the service.
- Docker: each start copied the SQLite database into `backups`, so a container restarting in a loop filled its volume; the copies are now capped at `UCM_BACKUP_KEEP` (default 5), pruned at each start before any copy, and a start on a database unchanged since its newest copy makes none.
- Helm chart: the cleartext protocol Ingress (`ingress.protocolHttp`) copied `ingress.annotations`, so the documented `backend-protocol: "HTTPS"` made CDP, OCSP and HTTP-01 fail on port 8080; it now takes only the new `ingress.protocolHttp.annotations` (default empty).
- DEB: `apt purge ucm` deleted `/etc/ucm/master.key` while keeping the database it encrypts, leaving its private keys unreadable; while data is kept, the key and `ucm.env` now move to a root-only `/opt/ucm-archive/<date>-purge/` named in the output.
- CA export: the `pkcs12`, `pfx` and `jks` exports of an offline CA kept under its offline password, and its `pem` (with `include_key`) or `key` export with a password, answered 500 (400 for a bundle sent without a password); they now answer 409 once the password has passed the rule, and the export without a password still returns the key encrypted under the offline password, audited as `password-protected`.
- ACME: a finalize or an approved issuance whose refusal or failure named a domain such as `caa.example.com` was answered as a CAA denial carrying that message; only the CAA check now answers `caa`, a refused CSR answers `badCSR` (on finalize, the order left `ready`) and a failure on the server `serverInternal`, its cause kept for the log and the audit.
- ACME: an issuing CA taken offline while keeping its key, or revoked, made a finalize or an approved issuance answer `badCSR`; it now answers `serverInternal` with the order invalid, a CA chosen for a domain or as the default being refused before signing.
- Trust store: an entry stored by 2.254.4 or earlier with a certificate block carrying RFC 1421 headers beside plain blocks lost that certificate at the upgrade and in every read; it is now kept, re-serialized.
- Settings and Account: the floating save bar no longer covers the form (#455). On wide screens the save state and its Undo changes and Save buttons sit in the page head, centered above the form; a phone keeps the bar at the bottom of the page.
- Webhooks: with Basic authentication the form crashed as soon as a password was typed; the preview now shows a masked value and the revealed one is encoded in UTF-8.
- Settings: revoking or authorizing SMTP OAuth, or clearing the backup password, reloaded the page's settings and silently dropped the changes not yet saved in the other sections; they are now kept.
- Account: turning a second factor or the security key on or off reset a name or e-mail change not yet saved; the change is now kept.
- Interface: a few texts showed their raw key instead of a sentence (the Create button while a CA is created, the Microsoft CA connection toasts, some SSH CA, Discovery and CRL errors); they now read in every language.
- Import: a binary file larger than about 125 KB (a DER root store, a large PKCS#12) was silently left out of the list; it is now read, and a file that cannot be read is named in an error.
- Settings: a double click on Create in the webhook or Microsoft CA form, or on Delete for an SSO provider, a webhook or a Microsoft CA connection, sent the request twice; the button is now disabled until the answer.
- Interface: the network error, the messages for an HTTP status the server sent without text (a proxy's 502 or 504, a 413), the result of a database migration and a few labels ("Not found", "Popular", "Other") were always in English; they now follow the interface language.
- Dates: the short and long formats of lists, inspectors and notices followed the browser's language instead of the interface's (English months on a French page in an English browser); they now follow the interface language, as the date format preview already did.
- Status bar: the shortcut "Esc Close inspector" showed on every page; it now shows only while an inspector is open.
- Settings and Account on a phone: a section reached by its link or by the section menu started under the sticky header, its title hidden; it now starts below the header.
- Lists on a phone: a long labelled value (a long issuer name) ran past the edge of its card, cut mid-word; it now folds onto the next line.
- Dialogs: only Create Template kept its buttons in view at the foot of a long form; every form dialog (Issue a certificate, Create a CA, the policies and the others) now does, so its main button is never cut by the dialog's edge.
- SSH Hosts: the New enrollment token dialog could be closed, or submitted a second time, while its token was being created, which lost the token shown only once; it now stays open until the token is shown.
- Certificates: exporting every result as PEM stopped at 10,000 certificates without a word; it now says that the export was cut, as the CSV and JSON exports do, in one warning that also counts the unreadable certificates left out.
- Settings: a refused deletion or switch of an SSO provider or a webhook showed only a generic "Failed to delete" or "Failed to toggle" message; it now gives the server's reason, such as a busy database to retry or a missing permission.
- Dialogs on a phone: a value shown once (an SSH enrollment token and its command, an EAB key, a DNS UPDATE key) widened its dialog past the screen and pushed its copy button out of view; the value now scrolls in its box and the button stays on screen.
- Dialogs: in a wide dialog the close button of a message shown above the buttons sat after its text, mid-bar; it now sits at the right edge of the message (#456).

## [3.0] - 2026-11-25

### Added

- **Lift a revocation UCM never published (#450).** Each revocation record now says whether UCM published it; an administrator lifts a local one, made under a CA held without its key, from the certificate's actions (`POST /api/v2/certificates/{id}/lift-local-revocation`, `admin:system`, audited `certificate_local_revocation_lifted`), a new import or the hourly repair no longer revokes it again, and a key revoked as compromised stays refused. A revocation that was published (a key held then or since, an offline CA, a delegated responder, a CRL UCM signed since, or up to five minutes before, an external CRL that lists it, a Microsoft or ACME CA told of it) or that has no record is refused with `409`, a hold still lifts through Unhold.
- **A comment on each certificate.** A writer of certificates adds, edits or removes a plain-text comment of up to 4,000 characters, line breaks kept, in the certificate's overview (`comment` on `PATCH /api/v2/certificates/{id}`, audited by its length only); the certificate list and the global search find it, and the list shows it in an optional Comment column and exports it in CSV and JSON (#454). A comment of blanks only is removed, one holding a text direction control is refused with `400`, and webhook events carry it with their certificate.
- **An overview home page.** The home page is a strip of four figures, each with its trend or split, and nine cards (work queue with its row actions, automation health, issuances by source, expiry horizon, compliance, revocation coverage, hierarchy, latest operations, authorities and HSM), shown, hidden and reordered in a Cards dialog, the layout and its presets saved per user; the cards reload on their own when certificates or CAs change, and a Refresh button reloads them all. A counter, a renewal kind or a chart's day or week opens the certificate list filtered to exactly what it counts, as removable chips, every chart reads from the keyboard and shows its figures as a table with a CSV download, and while no CA nor certificate exists an Initial setup assistant, also offered by the empty lists, opens the screens of its steps.
- **Detached windows and a comparison of up to four certificates.** *Detach into a window*, in the detail of a certificate, an authority or a request, opens it in a window over the page that moves, resizes and stays across pages, several at once, its detail laid out in one, two or three columns by its own width; *Compare* takes two to four ticked certificates into a wide window, one column each, the differing lines marked and a filter on them. A window maximizes between the top bar and the status bar by its button or a double-click on its title, then restores to its place and size; the move button at the start of the title bar moves and resizes it with the arrow keys.
- **The whole guide in a tab of its own.** *Open in a new tab*, at the top of the help dialog, or *Guide* in the search, opens `/guide/<chapter>` beside the console: the chapters grouped as the modules, the sections followed while reading, printing of a chapter or of the whole guide (`/guide?print=all`), and a search over every chapter in the reading language that ignores case and accents. The server sends the chapter already drawn, in the account's language (else the browser's), so it reads before the scripts load and in the browsers' reader view.
- **Windows renewal after a change of CA.** A profile lists its former issuing CAs (fed when the CA changes, audited, removable by the operator): their certificates renew on the Certificate binding as over Kerberos, the TLS listener trusting a listed CA for renewal only, and a removed or revoked CA renews nothing at once. A save that changes the CAs the listener trusts reloads the listener, or restarts the service where it cannot be reloaded (a rolling restart in HA), and needs `admin:system`.
- **Microsoft Entra multi-tenant sign-in.** An OIDC provider of the `organizations` or `common` authority accepts the tenants listed under *Accepted tenants*, each token checked against the issuer of its own `tid`, and an identity belongs to its tenant. An attachment not bound yet is bound by username or e-mail only from its expected tenant, and when the role mapping has rules, a user of a tenant not listed under *Tenants whose roles are honoured* is refused at sign-in.
- **A sign-in refused for want of a role says what was read.** The audit entry and the warning of a `sso_unmapped` or `sso_no_default_role` refusal give the group values read (at most 20) and their source (ID token, UserInfo, SAML attributes, LDAP search base) and, when none was read, the names of the claims or attributes that may carry them; the LDAP mapping test returns the same text, and the person refused is told no more than before.
- **SAML group attribute shortcuts.** Buttons under a SAML provider's attribute mapping add a `→ groups` row for `Role`, `member` (Keycloak), `memberOf` or `urn:oid:1.3.6.1.4.1.5923.1.5.1.1` (isMemberOf, Shibboleth); nothing new is read until such a row is saved. The mapping editor of a SAML or OIDC provider names the attributes of older `groups → attribute` rows that no row reads any more once such a row exists.
- **Test an OIDC or SAML sign-in before enabling a provider.** *Test sign-in* on the provider screen signs in at the IdP in a new window and shows the identity, groups, verdict, role and account a sign-in would give, through the login's own checks, without signing anyone in or changing any account; the test is recorded as `sso_sign_in_test`, never as a login.
- **An account may be opened by several SSO providers.** An administrator attaches providers to an account one by one (`/api/v2/users/{id}/sso-identities`, the account panel of Users), each with its own stable identity, resets the identity of one or detaches one; a sign-in never attaches a provider to an existing account by itself.
- **SSH CAs on an HSM key.** An SSH user or host CA can be created on an RSA or NIST ECDSA key of an HSM provider (`hsm_key_id`, with `read:hsm`), its private key never leaving the token. An HSM key backs one authority, X.509 or SSH: the screens offer only unused keys and show the server's refusals (#445).
- **Sync keys on the HSM page.** The button reads a provider's keys again from the token, one sync at a time, and its message counts the keys the token could not read and the missing keys it kept; a slot re-keyed with another algorithm no longer keeps the old public key (#444).
- **OpenSC in the Docker images.** The standard and FIPS images ship OpenSC and the PC/SC client library, so a smart card reader shared from the host can serve as a PKCS#11 provider (see docs/HSM_DOCKER.md).
- **A restore never gives one HSM key to two authorities.** A restore that would leave one HSM key backing two authorities, X.509 or SSH (an archive that holds them so, or a merge onto a key already held here), is refused with both names and changes nothing (see UPGRADE.md).
- **Major version image tags.** Each stable release that is the highest of its major version is also tagged `3` and `3-fips`, so pinning `3` receives every 3.x and never a later major version; a release candidate gets only its own tag.
- **The Docker image asks before moving to 3.x.** Started on a database last started by 2.254, the 3.x image stops before writing anything (exit code 78) until `UCM_ACCEPT_MAJOR_UPGRADE=3` is set; the Helm chart sets it, the DEB and RPM packages do not ask (see UPGRADE.md).
- **Lock the session by hand.** *Lock* in the account menu, or Alt+Shift+L outside a text field, locks the session at once (`POST /api/v2/auth/lock`, audited as `session_locked`) and every tab of the browser, a tab that missed the news at its next request or when it comes back to the foreground; the lock screen says the session was locked, not that it expired. A lock asked while a page still checks its session is held and applied as soon as the check answers, with no console shown in between.
- **A locked session stays locked on the server.** Every route answers 401 `urn:ucm:problem:session-locked` and no client certificate, SSO return or other sign-in reopens it until its own account unlocks it with its password (and second factor), its client certificate or a passkey, offered together on the lock screen (`/api/v2/auth/unlock/*`, audited and limited as the sign-in). Its open WebSocket connections are closed at once, on every node within seconds, and a locked session opens no new one. A request still under way when the lock lands cannot lift it, on any session store, not even one that moves the session to a new identifier (a password, second factor or passkey change, closing the other sessions). A lock the store did not take answers 409 `urn:ucm:problem:session-lock-not-stored` and is sent again, then the session is signed out, never one opened since in another tab; a reload sends it again before any console shows.
- **The account menu shows the real session.** Even after a reload it names the sign-in method and its SSO or LDAP provider, the second factors and when the session ends, read from `GET /api/v2/auth/verify` (`auth_method`, `auth_provider`, `mfa`, `session`, `user.full_name`).
- Russian interface language, the tenth.
- **The Helm chart is published.** Each stable release pushes the chart to `oci://ghcr.io/neyslim/charts/ucm`, versioned as the release in semver form (UCM 3.0 is chart `3.0.0`, where the chart in the source tree said `0.5.0`), its `appVersion` the image tag of that release.
- **An SBOM for every deliverable.** Each release publishes a CycloneDX 1.6 SBOM per package file and per image platform (standard and FIPS, amd64 and arm64), bound to its file hash or image digest and listed in `sbom-index.json`; no image is tagged and no release is created without all of them (see docs/SBOM.md). The fonts of the web interface now ship with their SIL Open Font License texts, named in `NOTICE`.
- **A pending Microsoft CA request completes from UCM.** A request approved on the Windows CA console is finished by Check status in the CSR details or by the inventory sync (`completed` and `denied` in its answer), instead of staying Pending until approved from the CA Control Panel, and `GET /api/v2/microsoft-cas/{id}/requests/{request}` requires `write:certificates` instead of `read:certificates`. A request whose CSR receives a certificate from another source (a local CA, an import) is closed as `superseded`, a direct signing beaten by one answers 409, and a certificate the Microsoft CA still issues for it enters as a separate certificate only through a CA Control Panel approval or a full inventory sync (`full: true`).
- **Restore from the screen, any size, with a report.** The restore picker accepts archives up to the server's ceilings instead of 10 MB and shows the upload progress; after a restore with warnings, a report with a per-element To do list stays open until closed, and an archive without data says that nothing was restored (`data.todo` in the restore answer, `restore_limits` in the backup listing). An archive written before 3.0 above `BACKUP_MAX_UPLOAD_MB` is refused before the upload, and a 413 from a proxy no longer reads as a network error.
- **Unique subject per CA.** A CA option, off by default, refuses a certificate whose subject a certificate of another entity already carries under that CA, expired or revoked included (RFC 5280 §4.1.2.6), on every issuance path; the same key, a renewal, the ACME account or the Windows SID make the same entity, and manual issuance and CSR signing let an operator attest, audited, that a new certificate is for the entity already carrying the subject.
- **Size ceiling for the backup archives.** Settings > Backup shows the space the stored archives take and sets a ceiling in MiB (`max_total_mb` on `PATCH /api/v2/settings/backup/schedule`, 0 for none, `backup_max_total_mb` in General settings); retention removes the oldest archives over it, audits each removal by name, and reports a total it cannot bring under it without removing a protected archive; a manual backup removes nothing and its response carries the same `warning`.
- **3.0 upgrades a database last started by 2.254.** Install 2.254 and start it once before installing 3.0: a database whose registry lacks a migration of 2.254, or has no registry, is refused at startup with the number of missing migrations, and nothing in it is changed (see UPGRADE.md). A registry naming a migration that neither 2.254 nor this release knows, recorded by a later release or by hand, is refused the same way.
- **The DEB and RPM packages refuse to install over a UCM older than 2.254.** The pre-installation script stops before any file is written, names the installed version and says to install 2.254, start it once, then install the package; the installed version keeps running. The packages no longer run the 1.x to 2.0 upgrade, which goes through 2.254.
- **A new package install archives what a removed older UCM left.** When 3.0 cannot start on the SQLite database a removed UCM left, the DEB and RPM move that installation's data and configuration, unchanged, into `/opt/ucm-archive/<date>/` (root only, with restore steps; what cannot be renamed out of its filesystem goes into a root-only `.ucm-archive-<date>/` beside it) and start a new, empty UCM; a DEB removed but not purged is no longer refused.
- **A copy of the SQLite database before the upgrade from 2.254.** The first 3.0 start copies a 2.254 SQLite database to `ucm.db.2.254-before-3.0` next to it, checks the copy, and does not start the upgrade without it; a start after an upgrade cut short keeps that copy, never copies the half-upgraded database in its place, and resumes without a copy, saying so, when that copy is gone. PostgreSQL gets no copy, take a `pg_dump` first (see UPGRADE.md).
- **A parent whose signature cannot be verified is confirmed by hand.** A CA left without a parent because UCM cannot verify the parent's signature (SLH-DSA, GOST) now names its probable parent in every import response and in its details, and `POST /api/v2/cas/{id}/parent-confirmation` (`write:cas`, `"confirm": true`) links it after checking everything again, audited with who and when; `DELETE` on the same route withdraws it.
- **Common name pattern for Windows enrollment (#442).** A template whose subject UCM builds can set the CN from fixed text and directory variables (`{hostname}-WiFi`, `{username}`, `{displayName}`), alone or followed by the directory path; the SAN and the SID extension are unchanged, and a request whose directory object leaves a variable empty or gives a CN over 64 characters is refused. A subject the pattern builds is refused at issuance, renewal and approval when a certificate of the same CA, whatever its status, carries it (compared per RFC 5280, case and extra spaces ignored) without the requester's SID: a second `John Smith` under `{displayName}` is refused, the first one renews.
- **Several Active Directory connectors.** `/api/v2/ad-connectors` manages one connector per forest or domain, listed with its health and domain SID in the Active Directory tab of Settings, and each lookup, renewal check and health probe uses the connector of the domain concerned; a SID the directory returns outside its connector's domain is refused at issuance. Changing a connector's domain moves the realm of its keytab-less profiles that held the old domain, leaves a profile with no realm or already on the new domain alone and refuses the save (409) naming any other, and a profile whose realm differs from its connector's domain is flagged (`connector_domain_mismatch`).
- **Windows enrollment profiles.** `/api/v2/windows-profiles` lists (paginated, searchable), creates, changes, disables and deletes the profiles, which the Windows Autoenrollment tab of Settings lists with an editor and a checklist per profile; the default profile and a profile with valid issued certificates cannot be deleted, while no profile is the default, one is designated in the editor or with `is_default: true` (409 naming it once one exists), and `xcep_username`, `xcep_password`, `wstep_username` and `wstep_password` are accepted on the default profile only. The certificate list and detail name the profile (`windows_profile_id`, `windows_profile_name`), and the single-row routes `/api/v2/xcep/config`, `/wstep/config`, `/kerberos/config`, `/kerberos/keytab` and `/ad-connector` are removed (see UPGRADE.md).
- **WSTEP says why it cannot build a user subject.** A user missing from the directory and an account without `userPrincipalName` are refused with their own message (and audit reason for Kerberos) instead of "could not resolve the requester"; who is served is unchanged.
- **No default admin password.** The first administrator's password is provided (`INITIAL_ADMIN_PASSWORD_FILE` or `INITIAL_ADMIN_PASSWORD`) or generated into `DATA_DIR/initial-admin-password` (0600, never logged), which must be changed at first login and is deleted by that change; packages, image and chart no longer carry `changeme123`.
- RPM for RHEL, AlmaLinux and Rocky Linux 10 (`ucm-el10-VERSION-1.el10.noarch.rpm`); the updater picks it on an EL10 host, and an EL host with no matching build is still offered the Fedora RPM, which needs a system `python3` of 3.12 or later.
- **Inspector.** A list's objects open in a tabbed dock under the list or on its right (full screen, as a modal dialog, on a phone), many at a time, resized with the mouse or the keyboard, folded or enlarged, its position and size one preference of the account for every page (an invalid value is refused with a 400). Open objects stay open across pages, and the object shown, the others open and the section are in the address (`?item=`, `open`, `?section=`), so a reload or a shared link reopens them and Back closes the dock; `/certificates/<id>`, `/truststore/<id>` and `/ssh/certificates/<id>` become `?item=<id>`, and an object opened from another page or the search opens in the dock of its own page.
- Inspector: a certificate shows its name, state, Export and Renew in the heading with the other actions in a ⋯ menu, then Overview (validity, identity and key, chain of trust as a tree with each node's role), Chain, Extensions with their OIDs, History (with `read:audit`, its audit entries) and PEM, its deployments under *More details*, and the last failure of UCM's ACME client for it when there is one.
- SSO: an OAuth2/OIDC or SAML sign-in also returns to the page that asked for it; the server keeps that page with the login (never sent to the IdP), uses it once and checks it again.
- Sessions: on PostgreSQL without Redis, server-side sessions are stored in the database so a session opened on one node is valid on the others; expired rows are purged by the scheduler and every row is deleted after a restore.
- Session key: with encryption enabled (in HA, the KEK every node holds), Settings > Security rotates `SECRET_KEY` into the database under the data key; every node loads it without a restart and the previous key stays accepted for 24 hours, so nobody is logged out. Without encryption the rotation still writes `ucm.env` and restarts, and is refused in HA.
- Dashboard: `GET /api/v2/dashboard/queue`, `/health`, `/compliance`, `/issuance`, `/expirations` and `/revocation` (scope `read:dashboard`, now held by every built-in role and grantable to groups) return the work queue, per-protocol health, compliance counters, issuances and in-place renewals per CA and per day and source, the certificates expiring per UTC day (1 to 365 days) and the CRL state of the active CAs, computed in SQL without parsing certificates. Certificates gain `key_bits` and `sig_hash` columns, backfilled at the upgrade, and the certificate list filters on expiry and creation intervals (`expires_from`, `expires_to`, `created_from`, `created_to`), refusing an invalid filter value with 400.
- Encryption: private keys are encrypted under a data key stored in the database and wrapped by `master.key` or `KEY_ENCRYPTION_KEY`, which stays the only secret to back up; the data key can be rotated from Settings > Security without changing it, and the key is changed by hand with the previous one beside it.
- SSO: an LDAP provider takes an optional group search base (`ldap_group_base_dn`), the only base of the `member` or `uniqueMember` group search when set.
- SSO: an LDAP provider on Active Directory can read nested groups at any depth, under the group search base, and the primary group wherever it lies (`ldap_nested_groups`, off by default), so parent groups give their roles. When that read fails and role mapping rules or required groups exist, the login is refused.
- Encryption: after a data key rotation or a disable, the old data keys stay readable for seven days and are dropped only once a daily sweep finds nothing left under them, so a value committed late under one cannot become unreadable; the next rotation waits only until every node has reloaded, then two minutes (ten at most).
- Renewal: a deploy binding or the HTTPS binding that an EST, SCEP or WSTEP renewal leaves on the previous certificate (no key in UCM) is now flagged in the API (`needs_attention`), the bell, the overview queue and a `certificate.binding_left_behind` event; it can be reattached once UCM holds the key, and importing that key moves it.

### High availability

- **One database key for the cluster.** A node with `UCM_HA=1` requires `UCM_DB_ENCRYPTION_KEY` and never uses the key derived from its machine, so integration secrets saved on one node work on every other; the chart and the Compose recipe provide it, and `python -m scripts.rewrap_db_key` re-encrypts a single instance's secrets under it.
- **HA mode.** `UCM_HA=1` runs UCM on several nodes sharing one PostgreSQL database: a node requires `SECRET_KEY` and `KEY_ENCRYPTION_KEY`, refuses operations that only change the local host, and reports `ha`, `node_id` and `leader` in `/health`. The Helm chart probes readiness on `/health/ready`, where safe mode answers 503 only with `UCM_HA=1`, and liveness on `/health/live`.
- **One scheduler, elected.** One node runs the scheduled tasks, elected by a PostgreSQL advisory lock and replaced within seconds when its connection drops, or about a minute after its host vanishes. Nodes heartbeat in `cluster_nodes`, "run now" works from any node, and startup migrations run on one node at a time.
- **Real-time events reach every node.** Without Redis, an event raised on any node reaches the browsers connected to every node, once each. On any PostgreSQL install without Redis, a `LISTEN`/`NOTIFY` wake-up delivers events within a second.
- **Rolling package update.** On DEB/RPM, an update installed from the web interface or by the automatic install updates the nodes one at a time, each from a SHA-256 verified download of its own package family, and stops at a node not back on the new version until an admin resumes it; each node, leader or not, reports the result of the update it installed. Docker and Kubernetes refuse it: the orchestrator updates the image.
- **Settings reach every node.** Rate limits, syslog forwarding and the admin allowlist changed on one node take effect on every node within seconds, and a service restart restarts the nodes one at a time, containers included. `GET /api/v2/system/service/status` lists every node.
- **Encryption from any node.** Enabling, disabling and rotating encryption work from any node and reach the others within seconds. A node whose key-encryption key fingerprint differs from a live peer's refuses to start unless the database names its key.
- **HTTPS certificate and keytab on every node.** The HTTPS certificate can be applied or regenerated on any node, and every node writes it from the database before its TLS socket opens. An uploaded Kerberos keytab is stored in the database and written on every node.
- **Scheduled work runs once.** Expiry e-mails and webhooks, the scheduled CRL of a CA, Microsoft CA CRL revocation announcements, scheduled reports and scheduled backups go out or are written once when two nodes run them during a leader change, and two nodes serving orders that share one upstream ACME proxy challenge start its dns-01 automation once. `GET /api/v2/settings/backup/schedule` reports `in_progress` while a scheduled backup is being written, and a restore keeps the target's own last run and reservation.
- **Restored files on every node.** After a restore on one node, every node writes and removes its own certificate and key files to match the database at its turn of the rolling restart, and serves the HTTPS certificate of the archive from then on, as it does a regenerated one.
- **Backup restore in HA.** A restore runs from any node: every node first acknowledges a cluster maintenance, during which it refuses writes with 503 and `Retry-After` and leaves `/health/ready`, then the restore commits or rolls back as on a single node and each node serves the restored state after its turn of the rolling restart (see docs/HA.md). `/api/v2/system/maintenance` sets, shows and lifts the same maintenance by hand around a restore with PostgreSQL's own tools.
- **HA backups are shared.** In HA, scheduled and manual backup archives are stored in PostgreSQL: every node lists the same ones with the node that wrote them, downloads any of them byte for byte even once that node is gone, and retention runs once, on the leader. Settings > Backup says that these archives are lost with the database and are to be downloaded out of the cluster (see docs/HA.md).
- **No SoftHSM token in HA mode.** With `UCM_HA` the image no longer creates its default token, and creating a SoftHSM provider, pointing one at SoftHSM, generating or syncing its keys, or creating a CA on a SoftHSM or local smart card reader key (OpenSC, YubiKey PIV) answers `409` `ha_mode`. A SoftHSM provider already in the database is kept, named in a warning at start, and keeps signing on the node that holds its token.
- **Two nodes cannot share a node identifier.** A node started with the `UCM_NODE_ID` of a live node (two cloned VMs keep the same host name) refuses to start with a message naming it, and a running node whose identifier another process took fails `/health/ready` and stops leading instead of overwriting its row; a node restarted after a crash waits at most three minutes for its previous heartbeat to expire. The Helm chart in HA mode has a startup probe covering that wait, so the liveness probe does not restart such a container before it serves.
- **A rolling update refuses a release that requires every node stopped.** A migration that removes or narrows what the release before uses now carries a full-stop mark, published with the release: the rolling update refuses it before installing anything, and in HA a node refuses to apply it while a node of another version still runs.
- **A node whose clock runs ahead no longer repeats another node's work.** ACME order leases, the scheduled backup reservation, webhook and deployment delivery claims, notification deduplication and discovery schedules are written and compared on the PostgreSQL server's clock, so a renewal, backup, delivery, mail or scan is not run twice when node clocks drift apart.
- **The application reconnects after a PostgreSQL restart.** Every connection taken from the pool is checked first, so the first request after the database comes back no longer fails, and TCP keepalives with a 10 second connect timeout, and a 30 second TCP user timeout, make a partition fail requests instead of leaving them hanging.
- **HA packaging.** The Helm chart takes `ha.enabled` (rolling update, PodDisruptionBudget, shared `KEY_ENCRYPTION_KEY`), `docker-compose.ha.yml` starts two nodes behind a balancer, the image entrypoint skips SQLite in HA mode, and `docs/HA.md` documents the deployments. A render without cluster access (`helm template`, GitOps) refuses `ha.enabled` until both keys are set, rather than write new ones at each sync.

### Changed

- **A valid certificate of a CA held without its key is deleted without revocation (#450).** UCM signs no CRL or OCSP answer for such a CA, or for a certificate linked to none, so the deletion no longer asks to revoke first; under a CA whose key UCM holds, offline, with a delegated OCSP responder or an external CRL, and for a certificate from a Microsoft or ACME CA, it still does, and a copy revoked only by its serial's record now counts as revoked there.
- **A new console.** The sidebar gives way to a top bar (Modules menu in four groups, three pinnable modules kept in your preferences, search, notification bell, help and account menu) and a status bar fed by `/health` that names the version and the HA node, holds the live connection indicator and links what is pending or running (approvals, a backup, restore or audit check, the overview's interventions, detached windows); a phone gets a module picker. The pre-3.0 interface (sidebar, grid dashboard, floating detail windows) is removed.
- **Two themes, Atelier and Aurore, each dark, light or following the system.** The theme and the mode are chosen apart in the theme menu; Purple Night and Orange Sunset are removed, and an account or browser set to a theme 3.0 does not offer opens in Atelier with its mode kept (see UPGRADE.md). Body text is IBM Plex Sans at 13 px, and Atelier keeps it at 7:1 contrast and secondary text at 4.5:1 on every surface.
- **Every module is a list with the inspector.** ACME, SCEP, EST, TSA, CRL / OCSP, SSH, CSRs, Templates, Trust Store, User Certificates, HSM, Users, Access Control, Policies and Discovery list their objects with state chips or tabs and open them in the dock, a click anywhere on a row opening it except on its checkbox, buttons or a text selection. Lists sort from their headers with a default per list kept in the address, are paged, share one row density, resize their columns with the separator handle and fold columns rather than scroll sideways; a page's views are tabs under its head (`?tab=` addresses unchanged), with a More menu for those that do not fit, and a phone shows cards.
- **Details read as typed rows.** States show as pills and missing values in grey, fingerprints, serials, key identifiers and URLs sit in chips that copy them whole, and signatures are named by their hash (*SHA-256*); permissions read as a named grid instead of raw `action:resource` strings; the certificate comparison merges identical lines into one cell and marks the differing ones. `GET /api/v2/system/https/cert-info` returns the whole SHA-256 fingerprint instead of its first 16 bytes.
- **Texts in the interface language.** Counted texts take real plural forms in every language, and the Activity journal's operations, the seeded roles, the system templates and the scheduler's tasks and intervals read in the interface language.
- **Dialogs and messages.** Forms and confirmations open as one kind of dialog, on their first field (a confirmation on Cancel), and give the focus back to the control that opened them. A passing message shows at the bottom centre of the window, above the status bar, pauses under the pointer or while focused, is reached with F8 and closes with a swipe down.
- **Offline, in an HA maintenance or with a silent node, the console says so.** A banner says what still works, the write buttons of every page, the inspector and the dialogs are disabled with that reason until the network or the cluster comes back, and a banner says when an HA node stops sending heartbeats.
- **The search lists pages, actions and objects.** It lists every page of the menu the account may open, under the menu's names, runs Issue New Certificate, Create New CA and Upload CSR, finds certificates, authorities, users, templates, ACME accounts and SCEP profiles, and opens a result in the dock of its page.
- **Settings on one page.** A table of contents by group and one save bar store the changed sections through their usual routes, name the changed fields and a section whose save failed, check every bound the page knows before sending and keep the pending changes for the tab when the page is left; `/settings?tab=<section>` opens a section. Growing lists are tables with a search, a sort and pages, a scheduler task opens in the inspector with *Run now*, and the SMTP, syslog and auto-renewal tests show their result beside their button. My account, Certificate tools and Operations take the same layout, each form keeping its own action.
- **Sign-in and session lock.** The sign-in page asks for the username and password at once, offers SSO, LDAP, client certificate and security key as other ways in, and says a refused attempt and a rate limit (counted down) in the interface language; the lock screen, password reset, forced password change, 2FA enrolment and SSO test windows share its card. After sign-in you return to the page that asked for it, and at the end of the inactivity timeout the screen locks instead of signing out.
- **The Certificates page.** State tabs with counts, a Columns dialog, one action per row with the others in the inspector, Compare and a PEM export from the ticked rows, the export of the list in PEM, CSV or JSON, and saved filters behind a toolbar button; its search, sort, page and filters are read from the address only (`q`, `sort`, `order`, `page`, `ca`, `source`, `template`), so a bare `/certificates` shows the whole list.
- **A certificate is issued in two steps, Configure then Review.** The column beside the form says what the template and the CA policies impose, Review shows the exact request and alone issues it, the dialog ends on the certificate issued or the request held for approval, and a form closed unsent keeps its draft (in memory, never a key or a password). Renewal opens the same form with the validity alone to change, and a renewal left at its original duration goes through whatever its length.
- **The Authorities page opens on the trust hierarchy.** A tree folded beyond the first level and driven from the keyboard shows each CA with its state, certificates and sub-authorities, joins a cross-certified CA to its issuer and sits beside the panel of the selected authority; state tabs replace the stat tiles, the list view stays and the columns view is gone, and the chain repair strip shows only when there is something to repair.
- **Approvals, Key recovery and Reports are work queues.** Open requests and scheduled reports are grouped by deadline or next run, with per-row and bulk actions (a bulk decision without a bulk route runs request by request and lists each outcome) and the closed items folded below. An approval past its deadline shows as expired and can no longer be decided, a rejection asks for a reason of at least five characters, and a report's hour is shown and typed in the user's timezone (in UTC, said, where converting would move a weekly or monthly run to another day).
- **The Activity page is a journal.** The audit log shows a toolbar, a summary, rows and an entry detail, with the operation type as a filter, dates, user, result, action codes and saved filters under Filters, a CSV or JSON export, and the integrity check and clean-up in its ⋯ menu; System Logs reads as the same journal.
- **Signing out closes the session's WebSocket connections at once.** `POST /api/v2/auth/logout` and a SAML Single Logout close them on every node, as a lock does, where they stayed open until their next check.
- **SQLite runs in WAL, and a request waiting for another writer no longer stops the others.** The database switches to write-ahead logging at its first start, so reads never wait for a write; a write that meets another one waits up to 5 seconds without holding the web worker, then answers 503 with `Retry-After`.
- **The compliance score covers the active certificates.** `GET /api/v2/certificates/compliance` scores, in SQL, the certificates `/dashboard/compliance` counts (issued, not revoked, not archived, not expired; expired ones were included), and both name that `population`; `/dashboard/compliance` adds the average score, the grade distribution and `compliant`, the certificates under no counter.
- **One sort contract for the server-paged lists.** The server-paged lists that take `sort_by` and `sort_order` compare text alike on SQLite and PostgreSQL, put absent values last and settle ties by `id`, and an unknown key now answers `400` with the keys allowed instead of falling back in silence; the audit log, local ACME orders, SCEP requests, discovered certificates and Windows profiles gain the sort (see docs/API_REFERENCE.md, Sorting).
- **ACME accounts, EAB credentials and key recovery requests are paged.** The three lists, capped at 100, 200 and 500 rows without saying so, take `page`, `per_page` and `sort_by` and give their `total` in `meta`; their default page is the former cap.
- **The overview's cards take their width from their neighbours.** From 1001 to 1399 px the health card and the issuances or hierarchy card beside it share their line in halves. From 1400 px the expiry horizon, the authorities and a short queue share their line with a compliance, health, revocation or latest operations card beside them instead of leaving it alone on a full line, and keep the full line for more than half a year of weeks or more than four rows to handle.
- **A regenerated SCEP challenge is shown once, and a CRL says when it falls due.** Regenerating a profile's challenge asks first, then shows the new value in a dialog to copy, whatever the clipboard does; the CRL list reads each CRL's next update as Up to date, Under 24 h, Expired or No CRL.
- **Disabling an account asks first, and the HSM list reads the last test.** Disable… opens a confirmation, and your own account offers neither disable nor delete; the HSM page shows the date and error of a provider's last connection test, which it read from fields the server never sent.
- **List filters and searches.** User certificates sort and filter on the server (`sort_by`, `sort_order`, absent values last on SQLite and PostgreSQL) and `status=valid` no longer includes `expiring`, ask for both to get both; `GET /api/v2/scep/requests?status=` answers 400 for a value other than `pending`, `approved` or `rejected`; the user certificate, trusted certificate, group, template, user and global searches match `_` and `%` literally on SQLite, and the audit log search and user filter no longer take them as wildcards.
- **The trust store export follows the expiry filter on screen.** `GET /api/v2/truststore/export` takes `expiry` (`expired`, `expiring`, `valid`), and the page sends the states it lists, so the bundle holds what the table shows.
- **The bulk export says how many items it exported.** Both `POST .../bulk/export` routes return `X-Exported-Count` (CORS-exposed), and the Operations page announces that number instead of the number selected.
- **A failed ACME finalize follows RFC 8555.** A failure on the server once the order is `processing` leaves it `invalid` with a generic `serverInternal` error instead of putting it back to `ready`, and a refused CSR answers `badCSR` with the order left `ready` for an amended CSR instead of `invalid` (see UPGRADE.md).
- **SQLite planner statistics.** A scheduled task refreshes them every hour, and Optimize Database now reads a bounded sample of each index (`PRAGMA analysis_limit = 1000`) instead of every row.
- **Backups, restores and the audit chain verification run in the background.** None holds the web worker any more: past 25 seconds their routes answer `202` with a job to follow (`/api/v2/system/jobs`), a shorter one answering as before, and the screen shows the progress and can cancel it, a restore until it commits; a backup offers its archive once ready, a reload picks a job up again, `POST /api/v2/audit/verify` starts a verification explicitly, and the sign-in page waits out a restore's 503 and shows its report after signing in. During an HA cluster maintenance no job starts (`503` with `Retry-After`), and the verification reads the journal as plain rows, about a quarter faster on SQLite and twice as fast on PostgreSQL with a million entries.
- **Writes are refused during a restore on a single node too.** While a restore runs, every write answers `503` with `Retry-After` and scheduled tasks wait; reads, OCSP, CRLs and health checks are served, as in HA.
- **`UCM_WORKER_TIMEOUT`.** The gunicorn worker timeout, 120 seconds until now, is set by this variable from 30 to 3600 seconds; a value outside these bounds stops the start with a message naming it and exit code 78, which systemd does not restart.
- **PostgreSQL databases must be UTF8.** A database in another encoding (`SQL_ASCII`) is refused at startup with a message naming its encoding, where it failed with `TypeError: cannot use a string pattern on a bytes-like object`.
- **One systemd unit for both packages; a refused database or a failed upgrade is not restarted.** Either one stops the service with exit code 78, which the unit leaves failed until you act: the DEB unit restarted it three times, the RPM unit every 10 seconds without end. A failure while it runs restarts it, at most 5 times in 5 minutes; a restart asked from the interface, an update or a package install is not counted.
- **The Docker image checks the disk before a SQLite start.** Before its copy of the database it refuses to start, with the space needed and available, when the backups directory lacks the database's size for that copy (`UCM_BACKUP_ENABLED=false` skips it) or, on a start that upgrades the database, its filesystem lacks that size again; a start on a database already up to date only needs room for the copy.
- **The Helm chart holds its liveness probe until UCM answers.** A startup probe on `/health/live` (`startupProbe`, 360 s by default) now comes by default, with or without HA, so a long first start that upgrades the database is no longer restarted after about 100 seconds.
- **The start log times each migration.** Each migration and each step of the 3.0 upgrade logs its start, its end and its duration, and a step that reads certificates in batches logs its progress at most every 30 seconds.
- **TSA requires a dedicated signer by default.** Without a dedicated signing certificate, `/tsa` no longer signs with the CA certificate (RFC 3161 §2.3) unless `require_dedicated_cert` is turned off, which an upgrade from 2.x does for a TSA that signed with its CA, flagged as a warning on the overview. In that default mode the signing CA only issues the dedicated signer, so a CA whose key cannot sign tokens (EdDSA, or ML-DSA in FIPS mode when the module does not approve it) can be chosen.
- Docker images: the `latest` and `latest-fips` tags now go to the highest stable version published, so a maintenance release of an older line no longer moves them.
- **A Windows profile keeps its policy identity.** The MS-XCEP policy identifier and template OIDs belong to the profile, not to its CA: changing the policy or issuing CA no longer changes the identifier and OIDs registered clients cached (such a change made them fail with `0x8007000d`), two profiles on one CA no longer share an identifier, and the default profile upgraded from 2.254 keeps the values 2.254 served.
- **FIPS mode allows what the loaded FIPS module approves.** The `-fips` image moves to the OpenSSL FIPS Provider 3.5.9 (CMVP certificate #5586), and ML-DSA, Ed25519 and Ed448 are allowed in FIPS mode when the module answers that it approves them, refused as before otherwise (RHEL 9, Ubuntu 24.04, 3.1.2), and the readiness check reports `module_known`, false when it ran without a FIPS module; Ed25519 deployment keys and ML-DSA keys on an HSM or OpenBao stay refused, as they are signed outside the module.
- **FIPS mode: one RSA rule.** An RSA key is approved when its length is even and from 2048 to 16384 bits (FIPS 186-5), at issuance, for HSM signatures, for EST server-side key transport and in the readiness check alike: a CSR with an RSA-8192 key is now signed in FIPS mode, and an odd length or one over 16384 bits is refused everywhere.
- **FIPS image: hybrid post-quantum TLS.** In FIPS mode the image's TLS offers X25519MLKEM768, SecP256r1MLKEM768 and SecP384r1MLKEM1024, the three hybrids the 3.5.9 module approves; X25519 and X448 alone stay refused.
- **FIPS mode: blockers at startup.** In FIPS mode each blocker of the readiness check is logged as an error with its remedy at every start and reported by the service status under `crypto.blockers`, with the time of that check; UCM still starts and refuses the affected operations when used.
- **FIPS mode refuses HMAC secrets under 14 bytes.** A webhook secret or TSIG key shorter than 112 bits is refused when saved (SP 800-131A), and a webhook secret, DNS provider secret, external EAB key or `SECRET_KEY` that short fails when used with the FIPS reason instead of a raw module error; the readiness check lists them, a short `SECRET_KEY` as a blocker.
- **FIPS mode: Kerberos to a Microsoft CA only on a Kerberos library built on OpenSSL.** In FIPS mode a Kerberos sign-in to a Microsoft CA (certsrv and the WinRM channel) is refused with 400 unless the loaded `libk5crypto` hands its cryptography to the system OpenSSL, as on RHEL; the Docker images' does its own, and the readiness check lists such connections under the blocker `msca.kerberos_outside_fips`. The library is judged once per process, so an update of the Kerberos packages that deletes the loaded files no longer refuses Kerberos until a restart, once it was judged before the update.
- **FIPS mode: the Kerberos binding of XCEP and WSTEP on the same terms.** In FIPS mode both Kerberos endpoints answer 503 and stop being advertised unless the `libk5crypto` that python-gssapi reaches through `libgssapi_krb5` hands its cryptography to the system OpenSSL, and the readiness check lists the profiles the binding serves (enabled, with a realm and a key for it, in their own keytab or the served file) under the blocker `kerberos.acceptor_outside_fips`.
- **The database switch refuses a target this release cannot start.** A target holding accounts from a release older than 2.254, or a 2.254 database without accounts, is refused (409) before `ucm.env` is written, where 2.254 switched to it, and so is a SQLite file older than 2.254 when switching back. Retrying a switch cut short on the same target resumes it, where 2.254 asked for a reset (still required after a failed verification of the copy), and a target already started by this release that holds accounts gets its id counters moved up to the current database's.
- **WSTEP Kerberos: a renewal is the requester's own certificate, a request without template is refused.** A request is audited `certificate.renewed`, and emits the `cert.renewed` webhook, only when the certificate that signs it is valid, of the same profile and template, and the requester's; otherwise it is an enrollment (`certificate.issued`), and one that names no template and whose EKUs match none of the profile, issued until now as a server certificate, is refused and audited (`windows_enrollment.refused`), as AD CS does, except the renewal of the requester's own valid certificate issued without template by Windows enrollment; UsernamePassword is unchanged.
- **A WSTEP Kerberos renewal replaces the renewed certificate.** The old certificate stayed valid beside its successor; it is now marked superseded as on the Certificate binding, a second renewal of it is refused, and after a change of the profile's CA a certificate of the former CA renews as such (audited `certificate.renewed` with the old serial and CA).
- **WSTEP names the directory's reason for a naked request.** An autoenrollment request with an empty subject from an account without `userPrincipalName`, or that the directory does not find, was refused with `CSR subject must include a non-empty CN or a SubjectAltName`; it now gets the directory's reason, in the fault and the audit.
- SCEP: a PKCSReq signed by a valid certificate this endpoint issued is now a renewal, as clients that renew with PKCSReq expect: the challenge is still compared but may have expired, and the old certificate is replaced; a CSR subject other than the certificate's is refused (see UPGRADE.md).
- EST re-enrolment and SCEP renewal refuse a certificate of a Windows enrollment profile and audit the refusal (`windows_enrollment.refused`); it renews over WSTEP only.
- Kerberos: each Windows enrollment profile holds its own keytab (`POST /api/v2/windows-profiles/{id}/keytab`, entries `HTTP/<SPN host>@<realm of the profile>`), and UCM composes the file the acceptor reads from the keytabs of every profile, disabled ones included.
- XCEP and WSTEP Kerberos: a request is served by the enabled profile of its principal's realm (exact match), with that profile's CA, templates, connector and group, never by the default profile for another realm. A realm without a profile is refused with a SOAP fault and an audit entry.
- WSTEP: every certificate records the profile that issued it, and the Certificate binding renews it under that profile alone, only for certificates issued through Windows enrollment (see UPGRADE.md). Renewal with the TLS client certificate is limited to profiles whose issuing CA is the mTLS CA or under it.
- **Help in five languages, in a dialog.** The in-app help and the guide are maintained in English, French, Spanish, Russian and Chinese, the other interface languages showing the English help with a notice; the help of the current page (Quick help and Guide) opens in a wide dialog instead of a floating window, and the reading settings of the old panel (text size, sepia, high contrast) are gone.
- Dashboard: `GET /api/v2/dashboard/activity` answers 500 on a database error instead of an empty list, so the activity card tells an outage from no activity.
- Encryption: disabling it while `KEY_ENCRYPTION_KEY` is set now succeeds and leaves the variable configured but unused, where it answered 409.
- Configuration: the new `UCM_CONFIG_DIR` variable (default `/etc/ucm`) moves the directory from which `ucm.env` and `master.key` are read and where the master key is created.
- Backup: archives are written as format v4, a stream of independently authenticated chunks, so creating one, decrypting it and the checks before the restore plan no longer hold it whole in memory (the plan and the writes still hold every section it carries); `BACKUP_MAX_UPLOAD_MB` now bounds only archives written before 3.0 (v1 to v3), which are still restored, and the new `BACKUP_MAX_ARCHIVE_MB` (0, no limit, by default) can bound v4 archives.
- Breaking: the SCEP CertRep is signed with the digest of the client's request (SHA-256, SHA-384 or SHA-512, never below the key's own), where it was always SHA-256; SCEP still serves only a software RSA CA; #397.
- Requests that name no key or hash follow one default on every issuance path: without a profile or policy it stays RSA-2048 with SHA-256, a profile or policy that refuses it moves to the first accepted type (RSA-3072, EC-P256, EC-P384) or answers 400 when none is. The hash follows the signing key, and a new intermediate CA never takes a hash below its parent's key or its own; #397.
- Templates: a fresh installation seeds the same system template list an upgrade completes (eight templates, Client Authentication and VPN Client among them) instead of an older seven-entry list.
- Breaking: a policy that requires approval now holds ACME, EST, SCEP and WSTEP requests in the approval queue, so a protocol request can stay pending until an approver decides; each client is told so in its protocol's terms (ACME `processing`, EST 202 with Retry-After, SCEP PENDING, WSTEP pending RSTR and QueryTokenStatus), even on an auto-approving SCEP profile.

### Fixed

- **An approved revocation that meets a deadlock keeps its approval.** On PostgreSQL, a revocation staged again after a deadlock no longer undoes the approval that triggered it: the request is closed as approved with its vote, where it was left cancelled.
- **Deleting a CA no longer fails when a revocation under its key is in progress.** On PostgreSQL the deletion and the revocation could deadlock and the deletion answered `500`; it is now staged once more and goes through.
- **A write refused because the database is busy says so.** When another write holds SQLite, the interface now says the server is busy and to try again in a few seconds, in the page's language, instead of the server's English text; in a bulk CSR signing, the request that met it is listed as busy rather than `Signing failed`, and the requests after it are still signed.
- Certificates: `PATCH /api/v2/certificates/{id}` answered `500` for a display name holding a lone UTF-16 surrogate, now `400`, and its answer ignored a revocation the CA records for the serial; it now answers the certificate as `GET` does.
- **A sign-out sent during a session renewal ends the renewed session.** A sign-out or SAML Single Logout carrying the old cookie while a password or factor change moved the session to a new identifier ended only the old one; it now ends the session under its new identifier too, on every session store.
- **Every end of a session closes its WebSockets at once.** A sign-out, a lock, a new sign-in, and any change that closes an account's sessions (other sessions closed, password, factor or SSO identity changed, reset, deactivation or deletion by an administrator, restore) now close their sockets on every node as the end is saved, instead of at the socket's next message; a socket that only listened kept receiving events until then. A session kept under a new identifier keeps none of its old sockets once the answer that sets its new cookie is sent: its tabs open them again with that cookie, which a stolen copy of the old one does not hold, retrying a few times, then at the next API answer or when the tab is shown again.
- **A WebSocket that only listens is checked by the server.** Each node checks every socket against its session about once a minute, one that sends nothing included: a withdrawn permission, a deactivated account, an ended, expired or locked session or a restore closes it, and a granted permission opens its events. A check that cannot reach the database or the session store keeps the socket for at least twice the revalidation delay instead of closing every socket of the node at once; any other error of the check closes it at once.
- **A WebSocket handshake during a session store outage is answered.** A store that could not be read or written at the handshake left the tab without live updates until it was reloaded; the server now refuses it as `session check unavailable`, which the browser tries again, and the browser gives up a handshake left unanswered for 20 s.
- **A change saved before its session renewal failed says so and stays audited.** When the session store fails to move the caller's session to its new identifier after a password, factor or sign-in change is committed, the change is audited and the answer is a 500 saying it is saved and to sign in again, instead of "Failed to reset password" with no audit entry; a 2FA confirmation or a recovery code renewal returns its new codes with that answer, even when the request met a busy SQLite database, and the 2FA confirmation screens keep them shown until they are acknowledged, then open the sign-in page.
- **An Active Directory realm and a protocol URL wrap after their dots.** In the connector form and the settings' URL lists, a long name or address goes to the next line after a dot or a slash instead of being cut mid-word.
- **The overview gives the authorities 62 % beside compliance.** With the authorities first and compliance after them but not before revocation, the two cards share their line at 62 and 38 % as intended; the rule was ignored by the browser.
- **A failed Kerberos sign-in to a Microsoft CA says why.** A wrong key in the keytab, a principal missing from it or an unreachable KDC made signing answer 500 and the connection test 400 without the cause; signing, renewal, the poll of a pending request, the template list and both tests now answer 400 with the Kerberos reason, which adds that the CA may hold the request when its answer to a signing fails mutual authentication.
- **Kerberos to a Microsoft CA works in the Docker images.** Connections and their WinRM channel sign in through python-gssapi from `pyspnego[kerberos]`, which the images ship, instead of `requests-kerberos` and `pykerberos`, which they lacked; a DEB or RPM upgrade installs it where `requests-kerberos` or `pykerberos` was (see UPGRADE.md).
- **A Microsoft CA request held for approval says so.** Its `disposition_message` is `Pending approval on the CA` instead of the `An unknown error occured` that the certsrv library gives for a page it cannot read, and the signing answer says the same; it is cleared once the request is issued, denied or superseded.
- **Accents from a Microsoft CA over WinRM.** Template names and `certutil` output of a localized CA, a French one for instance, came back garbled through the WinRM channel, and pywinrm logged a warning at every command; the channel now asks PowerShell for UTF-8 and falls back to the Windows code page, without that warning.
- **A PowerShell error on the WinRM channel of a Microsoft CA is no longer an empty message.** A parse error or an exception, which only PowerShell's CLIXML stream carries, now gives the text of its error record in the answer instead of a bare `certutil failed (rc=1):`, with its accents read in the console's OEM code page.
- **Live updates behind a reverse proxy on port 443.** The WebSocket accepts the origin of the admin base URL as soon as it is saved, on every node, a default port making no difference (`https://host:443` is `https://host`), and refuses any other origin, as any address outside the admin allowlist, with 403 before the upgrade and a warning in the log, instead of a 101 closed at once (#453).
- **The base URL hostname check says what to do.** Its refusal explains that the name is checked from inside the server or container, and how to make it resolve there (DNS, hosts entry, network alias) or apply it with `"force": true` (#453).
- **The audit clean-up never deletes logs the operator kept.** The dialog lowered a retention above 365 days to 365 without saying so; it now sends the number typed, from 30 to 3650 days, and `POST /api/v2/audit/cleanup` refuses a retention above 3650 days instead of lowering it.
- **"View certificate" opens the certificate.** The buttons of the CSRs, ACME orders and user certificates opened the Certificates list without the certificate; former `/certificates?id=N` links open it too.
- **The approval inspector offers only the decisions the server accepts.** Approve is not offered on one's own request, and neither decision after one's vote or outside the policy's approver group, the reason shown instead; requests carry these refusals in `decision_rights`.
- **A renewed or applied HTTPS certificate is served without restarting the container (#452).** Outside HA the TLS listener now reloads through a SIGHUP to the gunicorn master (also for mTLS and WSTEP changes), and Settings > HTTPS and `served` in `cert-info` say when the certificate on disk is not served yet.
- **The Activity page's end date includes its last day.** A date range stopped at midnight at the start of its end date; it now covers that whole UTC day.
- **Trust Store: adding from the managed CAs names each CA Root CA or Intermediate CA** in the interface language, read as the CA page reads it, where it showed the untranslated "Root" or "Inter".
- **A restored audit log verifies.** A replacing restore wrote every archived entry under a new id, which its seal covers, so the restored history no longer verified; the archive now carries the ids, a replacement writes each entry back under its own, and the report counts the entries that cannot verify here (a merge, an older archive, another master key).
- **A local ACME account is refused only for an e-mail another account already uses.** The check refused any address found inside another one (`b@example.com` when `ab@example.com` existed, `_` and `%` read as wildcards) and ignored case on SQLite only; it now compares whole addresses, ignoring case on both databases.
- **A generated CSR keeps the State, Locality and Email entered.** `POST /api/v2/csrs` dropped them without an error, so the request carried only C, O, OU and CN; the form now also has an Email field, and re-keying a CSR as a new CSR keeps its email (#449). The email is trimmed and must be an ASCII address, else `400` (RFC 2985 §5.2.1).
- **A SQLite lock no longer answers 500.** A request that meets the database locked by another write, longer than it may wait, and would have answered 500 (a sign-in that cannot count its attempt included) answers 503 with `Retry-After` and the problem type `urn:ucm:problem:database-busy` instead; a route that turns the error into another status keeps it.
- **HSTS is not sent when its settings cannot be read.** A response served while the database could not answer (locked by a restore, unavailable) carried the default HSTS header even with HSTS switched off or a shorter duration saved; it now carries none, unless the `UCM_HSTS_*` environment variables set each setting the database could not give.
- **The converter asks for the password of an encrypted key.** A separate private key or a pasted encrypted PEM had no password field (only `.p12` and `.pfx` files did), so the conversion could not open it; the field now shows as soon as one is given.
- **Uploading a certificate file in the shared certificate field works.** The file upload of the Microsoft CA client certificate field always answered 400 and its password prompt never opened; the file is now analysed and its certificate and key fill the fields.
- **A discovery profile's next scan follows its new schedule.** Changing the interval, or switching the schedule off and on again, kept the old date: the profile ran at once on a stale one or waited out the old interval; it now restarts the wait.
- **The audit log export follows the filters of the list.** It exported every row of the period whatever search, user, action or status filter was set; it now holds only the filtered rows.
- **Changing your own password from the Users page.** The page never asked for the current password the server requires, so editing your own account with a new password, or resetting it, always answered 400; it now asks for it.
- **Fetching SAML metadata uses the TLS settings typed in the form.** Editing a SAML provider, the *skip verification* and CA bundle values typed were ignored in favour of the saved ones, so a test before saving failed with a message advising an option already ticked.
- **The ACME preflight checks the key type.** A certificate key type that the request refuses (unknown, or not allowed in FIPS mode) passed the preflight and failed only at the real request; the preflight now answers 400 for it.
- **A CA account no longer accepts what it cannot apply.** Unticking *default* on the default ACME CA account, or changing the key algorithm of an account that already has a key, answered success and changed nothing; both now answer 400, and the edit form disables them.
- **DNS providers: Alwaysdata and Cloudflare forms match the server.** Alwaysdata no longer demands an account name it never used (it is sent with the token when given), and Cloudflare creation accepts the legacy key with its email, as the form and an update already did.
- **Testing a Microsoft CA connection being edited uses the values on the form.** The test ran on the saved configuration; it now tests the typed values, keeps secrets not retyped from the saved connection, saves nothing, and asks for the saved password or client key again when the server, TLS settings, account or authentication method changes. Testing a Kerberos configuration other than as saved (another target, keytab or principal, or a switch to Kerberos) needs `admin:system`.
- **The SSH certificate list follows the column sort.** Clicking a column header changed the arrow but not the order, because the route ignored `sort_by` and `sort_order`; it now sorts on the server by every column but the principals.
- **The default and maximum validity of an SSH CA can be emptied.** Clearing either field in the edit form sent nothing and the old value stayed; it now sends `null` and the server clears it; a host CA without a default signs for 365 days, as at creation, not 24 hours.
- **The validity range typed for an SSH certificate is applied.** `valid_from` and `valid_to` were ignored and the default duration used; they are now read on signing and on key generation, and a range past the CA's maximum validity answers `400`.
- **An intermediate CA needs a parent.** `POST /api/v2/cas` with `type: intermediate` and no `parentCAId` created a self-signed root; it now answers `400`, the creation form keeps its button off until a parent is chosen, and `required` on a select now blocks a form until a value is chosen.
- **A binary `.cer` or `.crt` can be imported as an mTLS certificate.** The account page sent it as `BASE64:` plus the DER bytes and the route refused it; the route now reads it, and an unreadable file answers `400`.
- **Exports return the format asked.** Exporting a user certificate as DER, P7B or the key alone answered PEM under the chosen name; it now serves all three with the audit and password rule of a certificate export (the key of another user still needing `read:private_keys`) and refuses an unknown format with `400`, and an option the format cannot carry (the key with DER or P7B, the chain with DER) answers `400` naming it instead of returning a file without it; the export dialog no longer offers those boxes.
- **Long lists no longer stop at the first rows.** The SSH CA list (20), the ACME history (50), the SCEP requests (50) and a webhook's deliveries (25) showed their first rows with no way to reach the rest; each now pages (the SSH CA list returns every CA unless a page is asked), and the filters of each list are applied by the server over the whole set, the sort too for the ACME history, whose sortable columns are the common name, expiry, creation date and source (issuer, status, challenge, DNS provider and environment come from other tables and are not sortable).
- **The table export holds the whole filtered list.** On a list paged by the server, the CSV and JSON export wrote only the page on screen; it now walks every page of the filtered and sorted list, up to 10 000 rows, and says when the file is cut.
- **The trust store bundle export follows the purpose filter.** The button always exported every entry; it now exports the purposes selected in the table (`purpose` may be repeated).
- **The discovery export follows the filters on screen.** It ignored the search, and the page sent none of its filters, so the file held every discovered certificate; it now holds what the table filters to.
- **User certificates: the status filter pages correctly.** Filtering by status cut the page first and dropped rows after, so matching certificates on later pages were unreachable and the total counted every row; the filter now runs before the page is cut.
- **Backup schedule fields locked without `admin:settings`.** An account with `write:settings` only saw "saved" while the server dropped the schedule it typed; the fields are now locked for it and a save that dropped keys names them (`data.ignored_keys`).
- **Microsoft CA connection fields sent as `null`.** A connection save with `null` or a number in a text field such as `name` or `server` answered 500; it now answers 400 naming the field, and a field of another authentication method than the request's is ignored as before.
- **Microsoft CA form fields that did nothing.** The custom CA bundle is offered while TLS verification is on, where it is used (it was shown only when verification was off), the Kerberos principal now selects the identity Kerberos authenticates as instead of acting as a switch, and the "Use HTTPS" box is gone because enrollment always uses HTTPS.
- **A PEM download of an mTLS certificate honours `include_chain` and `include_root`.** Sent explicitly, they add the issuing chain (and the root); without them the download is the certificate alone, as before.
- **Export passwords are checked on every key export.** A CSR key export (`format=key`) accepted a password under 8 or over 256 characters, and `0`, `false`, `[]` or `{}` was read as no password, so a CSR or certificate private key came back unencrypted; the CSR, certificate and converter routes and key recovery now answer `400`.
- **The converter's output password.** `output_password` (the older `pkcs12_password` still works) now encrypts a private key written as PEM, and a DER output that would carry a key refuses it with `400`.
- **A CA export reads `include_key` and `include_chain` strictly.** A string such as `"false"` in a JSON body was read as true and `include_chain=1` in the query string as false, and `include_key` with `der`, `p7b` or `pkcs7` returned no key in silence; each now answers `400`, as the other exports do (see UPGRADE.md).
- **SMTP "No authentication" after OAuth2.** Choosing it now resets the stored method, erases the saved OAuth2 client secret, client ID and refresh token, and the sender no longer authenticates, so mail and the test email stop failing with "OAuth2 requires smtp_user".
- **An administrator's mTLS certificate for a user carries its name as CN.** The generated certificate had no common name; a subject field UCM does not know is now an error instead of being dropped.
- **Rate limit settings survive a restart without HA.** `PUT /api/v2/system/security/rate-limit` is stored in the database on every deployment and read again at start; it was kept in memory outside HA.
- **Testing an SSO provider with unsaved edits.** The connection test runs on the saved settings, so its button is disabled, with a hint, while the form has unsaved changes.
- **Downloads named after an object with non-ASCII characters no longer fail.** An export of a certificate, CA, CSR, template or SSH CA named in Japanese, Cyrillic or any other script answered 500 on the real server; the response now carries an ASCII `filename` plus an RFC 6266 `filename*` holding the original name, and any file saved from the web interface keeps those characters instead of underscores (#448).
- **A burst of forged ID tokens no longer reaches the IdP on each attempt.** A token whose signature or key did not match read the provider's JWKS again every time; that early reading now happens at most once a minute per provider.
- **CORS follows a changed Base URL without a restart.** The allowed origins were read once at start, so the interface served under a Base URL saved later was refused by browsers until the next restart; they are now read on each request, and an extra origin written as a wildcard or a pattern is ignored.
- **Two revocations of one SSH certificate at once.** The later one rewrote the date and reason of the earlier; it is now refused as for a certificate already revoked.
- **The scheduler no longer queues a renewal no approval could honour.** Under a renewal approval policy, a certificate revoked since the listing or holding a key FIPS mode refuses opened an approval request; the scheduled pass now records it as failed with the same reason as the renewal routes and goes on.
- **OAuth2 presets that sign in, and more ID token algorithms.** The Entra ID and Google presets now set the issuer and the GitHub preset turns off ID token verification (GitHub issues none) and binds the account to its numeric id, where each sign-in was refused; ID tokens signed with RS384, RS512, PS256 to PS512, ES384, ES512 or EdDSA are verified, not only RS256 and ES256.
- **A large restore on PostgreSQL no longer slows down row after row.** Each lookup of the restore reused a plan made while its table was still empty and scanned the whole table, so 255,000 certificates had not finished restoring after 80 minutes; the same restore now ends in about 11 minutes.
- **The ACME order purge no longer holds a large SQLite database.** It scanned the authorization and challenge tables once per expired order, holding the write lock for about 20 seconds with 66,000 orders, so a backup or a page read at that time failed with `database is locked`; both lookups now use an index.
- **Renewing a certificate whose stored copy is unreadable.** A certificate renewed alone whose stored certificate cannot be decoded answered `500`; it now answers `409` naming the certificate, writes nothing, and a scheduled pass records one failure and goes on.
- **ACME: a DNS name in the CN alone counts against a policy.** The maximum number of DNS names of a policy counted only the SAN, so an order whose extra name was carried by the CN alone was issued past the limit; that name now counts, and the order is refused (`rejectedIdentifier`).
- **One SSO provider per type, held everywhere.** A restore could leave two providers of one type, after which the sign-in and its return each took one in no set order, possibly not the same one; the database now refuses a second provider of a type, a restore keeps one per type and says so in its report, and an OIDC or SAML return is answered by the provider its sign-in started with, or refused.
- **Cross-certificate conversion and duplicate merge keep the right SCEP challenge.** Converting a CA into a cross-certificate, or merging a duplicate record, kept the root's SCEP challenge instead of the default SCEP CA's when the SCEP setting named it by a padded number (`07`).
- **A deleted CA no longer passes its settings to another CA.** Deleting a CA named by the default ACME issuing, EST, TSA or mTLS CA setting, or by an EST label, is refused (409), as for the default SCEP CA: on SQLite the next CA created took its number and became the ACME issuing CA. An ACME issuing CA setting that names a CA already gone refuses the order instead of signing with the first CA.
- **An ACME issuing CA without a private key is never replaced.** A CA chosen for an ACME domain or as the default ACME issuing CA that had no private key was skipped in silence, and the default CA or the first CA able to sign issued the certificate; the order is now refused as a server error and nothing is issued.
- **Health probes and a database that does not answer.** `/health/live` read settings from the database through its request hooks and hung with it, so an orchestrator restarted healthy nodes; it now reads nothing from the database, and `/health/ready` answers 503 within 5 seconds.
- **Start summary on PostgreSQL.** The Docker image announced the unused SQLite path as its database on a single instance with `DATABASE_URL`; it now names the engine and the database name.
- **OIDC groups for role mapping.** Rules now compare their keys with the `groups` and `roles` read together from the ID token validated for the login and the UserInfo response, which Entra ID never fills, so a provider with rules no longer refuses every user and a `roles` claim no longer hides `groups`; an attribute mapping row to `groups`, which was ignored, makes the mapped claim (exact name or dotted path such as `realm_access.roles`) the source of the groups in their place (see UPGRADE.md). The "Role resolution" log line no longer writes the whole role mapping and every group value.
- **A replacing restore leaves no ACME server state behind.** The authorizations and challenges of an ACME account the archive does not hold were kept without an owner, the valid ones for good; they now go with the account, and the legacy CRL rows of a removed CA go with it.
- **A replacing restore keeps the names of the archive.** A webhook or ACME CA account that matched a row here under another name was restored under the name here; it now takes the archive's name.
- **Bulk exports survive an unreadable row.** The certificate and CA exports answered 500 in P7B and carried the damaged data in PEM, the trust store dropped it silently in P7B and answered 400 when none was left, and the AIA `.p7c` bundle answered 500; each now skips the row and logs it, the bulk exports listing its id in `X-Skipped-Certificates` or `X-Skipped-CAs` (first 100, with `-Count`), and answers 404 when none is readable.
- **Renewal during a CA record merge.** An in-place renewal already stored answered with an error when the SKI/AKI repair merged the record of its CA right after; it now reports the renewal and regenerates the CRL of the record that remains.
- **SAML logins from Keycloak.** An assertion that repeats an attribute name, as Keycloak's role list does with one attribute per role, was refused as invalid; their values are now merged in assertion order, role mapping reads them all and a repeated username or email attribute gives its first value.
- **LDAP groups with a base DN at the domain root or without a group filter.** With `member` or `uniqueMember`, groups were searched under the parent of the base DN, so `dc=example,dc=com` found none, and an empty group filter read no group, so a provider with role mapping rules or required groups refused the users. Groups are now searched under that parent when the directory holds it, else under the base DN, a search the directory does not answer with success is tried once more under the base DN, never read as "no group", and an empty filter reads them (`memberOf` needs none, `member` and `uniqueMember` default to `(objectClass=*)`).
- **LDAP role mapping ignores case.** A rule `pki-admins` did not match the Active Directory group `PKI-Admins`, which the required groups accepted; LDAP rules and groups now compare as caseIgnoreMatch does (case, edge spaces and inner space runs ignored), OIDC and SAML stay exact, and a rule key is saved without edge spaces (two keys the provider compares equal are refused).
- **A failed LDAP group read says so.** When the groups could not be read (service account rights, timeout, referral, missing base) the login was refused as "no role mapping rule matches", or as not a member of the required groups; it is now refused with "your groups could not be read from the directory", in the response, the log and the audit, and like a missing required group it never locks the account by itself.
- **The LDAP mapping test gives the login's verdict.** It read the groups by its own code, cut a group or base DN with an escaped comma (`CN=Ops\, Paris,...`) and never read the value of `userAccountControl`, so it could show a role for a user the login refuses; it now reads them as the login does, reports an Active Directory account disabled, shows the access line and the reason of a refusal (rule, required groups, unreadable groups, account disabled) with no role, and says what it does not check (`refusal`, `groups_readable`, `note` in its response). A login the directory binds despite the disabled flag is refused.
- **Audit statistics read the period only.** On SQLite, `GET /api/v2/audit/stats` read every entry of the journal to rank the users (about 1.3 s with a million entries, under 0.1 s now), and the whole table after "Optimize database" had run on a nearly empty database; users with the same count are listed by name.
- **Files after a restore.** A restore no longer writes certificate, CSR or key files: once it has committed, the service rewrites from the database the files that are missing or differ and removes those of the rows the restore removed, and it refuses the restore with `409` when it cannot write to these directories.
- **Backups of large installations.** A backup held each section of the archive whole in memory and ran an RSA consistency check on every private key, which took most of its time; it now reads each table a page at a time, so its memory no longer grows with the number of certificates, and compares each key with its certificate by their public keys alone.
- **Half an HTTPS pair in an archive.** An archive whose HTTPS certificate or key file was missing at backup replaced only half of the pair served; the restore now keeps the HTTPS certificate in place and says so in its report.
- **An SSO provider can no longer be named blank.** Creating one named with spaces only was accepted, and renaming one to an empty, blank or non-text name was accepted or answered 500; both now answer 400. The upgrade from 2.254 and a restore give a provider named blank its type as its name (`ldap`, or `ldap (2)` when that name is taken), and the restore report says so.
- **A hand-edited archive with a damaged PEM or key is refused.** A certificate, CSR or encrypted key of the wrong type, a key that does not decrypt, or an encrypted key whose salt, nonce or ciphertext is empty or of a length no backup writes, answered 500; the restore now refuses it with 400 naming the section and the field before writing anything. An SSH CA key is read only from its encrypted field, never from a plaintext one an archive might carry.
- **A NUL character in an archived text.** Restoring onto PostgreSQL an archive whose text held a NUL character, which SQLite stores, answered 500; the restore onto PostgreSQL now writes each NUL as the two characters `\0` and names each field rewritten in its report, while a restore onto SQLite keeps the text as it was.
- **A restore never runs without its lock.** On a filesystem where the backup lock cannot be taken, a restore was run anyway; it is now refused with `409`.
- **Interrupted backups leave no temporary file.** A backup whose process was killed left a `.ucm_backup_*.tmp` in the backup directory; the next backup and each start remove those of backups no longer running.
- **No settings warnings at the first start on an empty database.** Before the schema was built, the start logged `relation "system_config" does not exist` for WSTEP, HTTPS and mTLS (`no such table` on a SQLite file cut short); a database without that table now reads as one without settings, and mTLS keeps the mode of the previous start.
- **Packages: no bytecode of the previous version after an upgrade.** The DEB and RPM post-installation remove the `__pycache__` the service wrote under `/opt/ucm`, and the RPM keeps the dates of its sources: on Fedora 43 and EL10 every version carried the same file dates, so a source of unchanged size could run the previous version's bytecode.
- SSH certificates: two workers or nodes signing under one SSH CA at once, or a CA whose counter trailed its certificates (after a restore, an import or a change of database), could issue a serial twice, so revoking one certificate in the KRL revoked the other too. Each signature now takes its own serial from the database, which holds each serial once per CA, every such path moves the counter past it, and certificates already sharing one are marked, shown and revoked together (see UPGRADE.md).
- Renewal: a renewal overtaken by another renewal of the same certificate, manual, bulk or scheduled, was refused as if the certificate were revoked; it is now refused as renewed by another request, and an automatic renewal overtaken by another request (the certificate or its pair changed meanwhile) is counted as skipped instead of audited and mailed as a failure, the next pass retrying it.
- Web interface: a request the browser cancelled could cut another download served at the same time, so the main script arrived truncated and the page stayed blank until reloaded. The server now empties the TLS error state before each read and write, so one dropped connection no longer breaks the others.
- Related certificates (RFC 9763): a renewal, revocation or deletion racing another request on the same pair could renew a member alone, name a partner its original did not, or write back or clear a link another request had just set. The rows are now locked and read as the database holds them, a renewed certificate names only the certificate its original named (none once that one is replaced, revoked, archived or expired, leaving the pair and saying why, see UPGRADE.md), a link changed during the renewal answers 409 so the retry takes the right partner, and an unreadable related certificate or RelatedCertificate extension answers 409 instead of a server error.
- Policies: editing a policy in the form dropped the rules the form does not show, such as `allowed_signature_schemes` set through the API. They are now sent back unchanged.
- HSM: syncing the keys of a provider whose secret this node cannot decrypt answered 500 without naming it. It now answers 400 and names the field.
- CA deduplication: merging duplicate records of one CA dropped the HSM key of a removed duplicate when the record kept had no key. The kept record now takes over that HSM key.
- Two-factor login: a TOTP secret under 112 bits or not base32 (restored or set outside UCM, never generated by it) made the code check fail with an error, recovery codes included. Its codes are now refused like wrong ones, recovery codes still sign in, and the log says the secret is unusable without showing it.
- **French uses "AC" everywhere.** The interface and the French help wrote "CA" and "la CA" for the autorité de certification; they now say "AC" with the right articles, and a test keeps the English acronym out.
- **A renewed session identifier no longer signs the console out.** A request the page sent before a password change, a TOTP confirmation or the closing of the other sessions got 401 with the replaced identifier and sent the user to the sign-in page; the console now checks its current session first and sends a refused request again once. A request still being served when the identifier is renewed no longer writes back the record of the replaced identifier, which stays refused, nor sends that identifier or a cookie deletion to the browser.
- **A restore signs out every session begun before it, its own included.** With sessions on disk (on SQLite without Redis), the restore request and any request served during it wrote their session back once the restore had removed it, and with Redis no session was revoked at all; each restore now advances an epoch every session carries, so none begun before it is accepted afterwards, whatever the store and on every node.
- **A start no longer loads every certificate into memory.** While the HTTPS certificate is not a managed one, each start looked for it among the managed certificates by loading all of them with their keys; it now reads them in batches of 500, and the start of a 255,000 certificate database peaks at 250 MB instead of 1.8 GB (2.7 GB on PostgreSQL).
- **A killed start no longer holds PostgreSQL locks.** The migration session now asks the server to check its client every 10 seconds (PostgreSQL 14 and later) and uses the keepalives of the application's connections, so a start killed during a long migration releases its locks within seconds instead of when the server finishes the statement.
- **ACME, SCEP and CSR imports name the weak hash of a refused CSR.** A CSR signed with SHA-1 or MD5 is refused with "CSR signed with an unsupported hash algorithm", as EST and WSTEP say, instead of a failed proof of possession, also on CSR upload and import, smart import and Microsoft CA signing (same HTTP codes); ACME keeps `badCSR` and SCEP now answers `badAlg`, and in FIPS mode SCEP names a refused SHA-1 CMS signature.
- **`RATE_LIMIT_ENABLED=1`, `yes` or `on` no longer drops the route limits (sign-in, password reset and the default of 200 per minute and 2000 per hour).** Only `true` turned on the route limits while the tiered limiter also took `1`, `yes` and `on`; both now read the variable the same way (any case), and an empty value keeps the default, on.
- **WebSocket events through Redis on a Unix socket.** With a `unix://` `REDIS_URL`, the event relay passed TCP keepalive options that a Unix socket connection refuses, so every WebSocket connection failed and no browser received real-time events; they now go through Redis as with a TCP address.
- **A first start cut short completes its schema at the next one.** On SQLite, a fresh install stopped while its tables were being created kept, at every later start, the tables and indexes it had not reached; the start now creates whatever the model holds that the database lacks.
- **A certificate whose extensions cannot be read is refused at import.** A certificate that repeats an extension or carries a malformed one was stored as a CA, or answered 500; every import path (file, paste, smart import, OPNsense, CA certificate install, cross-certificate attach, restore-primary, trust store, converter, mTLS certificate import) now refuses it with a 400 or a per-item error that names the extension.
- **Form labels and page language for assistive technologies.** Text fields, text areas and selects are tied to their label, so a screen reader announces the field and a click on the label focuses it, and the page's `lang` attribute follows the interface language.
- **Recovery codes are shown when TOTP is enabled.** The enrolment dialog closed on confirmation and the codes the server returned were never shown; the dialog now lists them until they are marked as saved.
- **A new CA appears unfolded in the hierarchy.** An intermediate created under a collapsed root was hidden until the root was opened by hand; every newly seen CA is now expanded.
- FIPS on Ubuntu 24.04: the package and the release notes now tell to enable Ubuntu Pro's `fips` stream, which ships the binaries certified under CMVP #5115, instead of `fips-updates`, whose patched versions are not the certified binary.
- Automatic update install: a release whose package was published before its `.sha256` file got a failed `settings_update` audit entry and was never installed automatically; it now waits, audited once per version, and the next check after the file appears installs it.
- Scheduled CRL: whether a CRL is due is judged on the CRL served, the one with the highest number, instead of the one stored last.
- **A database switch retried after a failure.** A target holding accounts copied by an earlier switch whose verification failed or was cut short is now emptied, copied again and verified, where the second attempt took its accounts as they were, and one left by a data migration that did not pass its verification is refused until it is reset. A switch stopped by a lost connection, a deadlock or a locked database answers 503 and says retrying resumes it; any other failure of the copy answers 500 and asks for its cause to be corrected first.
- **A CA certificate from another issuer no longer keeps the old parent.** Replacing or renewing a CA certificate links the CA to the stored CA whose name and key both match the issuer of the new certificate, else keeps the old parent only while neither the issuer name nor the key the certificate names disproves it (a dropped link is audited as `ca_parent_unlinked`), the rule the hourly chain repair applies to links left by an earlier version; a revoked CA keeps its parent, and an installed renewal no longer refuses a parent whose name differs only by case.
- CA hierarchy: a stored CA certificate that repeats an extension no longer stops the hourly chain repair, nor fails the display or re-import of the CAs under it; their links to it are left as they are.
- **A comma in a common name is kept.** A CN such as `Doe, John` was cut to `Doe\` in the certificate and CA lists and details (subject, issuer and the other name fields), the smart import, the search results, the enrolled user certificates, the system trust store sync and discovery events; it is now read whole, and a CA so named still counts the certificates that name it as issuer.
- Revocation: while lifting a hold on a CA with delta CRLs, OCSP answered `revoked` with reason `unspecified` and a complete CRL listed the certificate without a reason. Until the hold is lifted, both now answer `certificateHold` with the date of the hold, a final revocation recorded for the serial still prevails, and only the delta CRL says `removeFromCRL`.
- Docker: stopping the container now stops UCM cleanly. The server never received the stop signal and was killed when the grace period ran out, so a node in HA kept its row until its heartbeat expired.
- FIPS mode: a CA on an HSM key other than RSA 2048+ or ECDSA P-256/P-384/P-521 (RSA under 2048 bits, Brainpool, secp256k1) kept signing after the switch; its certificates and CRLs are now refused, OCSP answers `unauthorized`, `POST /api/v2/hsm/keys/<id>/sign` answers the 400 FIPS problem instead of 500, creating a CA on such a key gets the same refusal, and the readiness check lists every HSM signing key FIPS mode refuses, judged as the signature is.
- INWX DNS provider: a two-factor shared secret whose length is a multiple of 8 characters, such as the usual 32, sent a wrong code and the login failed; it is now decoded as base32.
- FIPS mode: a CA or certificate imported with an ML-DSA key was accepted where generating one was refused; it now gets the same FIPS refusal unless the loaded module approves ML-DSA (upload, CA import, smart import).
- Restore: a request or task that committed on the same node while a restore ran had its commit silently turned into a flush and lost; only the restore's own session is now held to one transaction.
- Settings: `max_login_attempts` under 3, the settings screen's minimum, is refused (400) instead of locking every login at its first failure, and a lower value already stored is applied as 3.
- CA import: a CA whose RSA key is under 2048 bits is refused when it arrives with its private key (upload, PKCS#12, the key of a pending request, adding a key to an existing CA with `POST /api/v2/cas/<id>/key`, smart import, OPNsense import), with a message giving the size and the minimum, and so is a CA key that cannot be read; the same CA without a key is still imported. In a batch only that CA is skipped and named.
- OPNsense import and smart import chain a CA under the stored CA whose key signed it, whatever the order of the batch, instead of leaving it unlinked or taking a CA of the same name. A CA whose parent signature cannot be verified here (a parent key type the server does not handle, such as SLH-DSA or GOST) is imported without a parent, where smart import used to attach it by name.
- CA import: a CA or certificate whose issuer is stored both as a root and as a cross or link certificate of the same key is now chained under the self-signed root, on SQLite and PostgreSQL alike, including a certificate installed on a pending CA and certificates linked by Smart Import, OPNsense import and the hourly chain repair. The chain status of a CA with no recorded parent and the chain added to an export follow the same rule.
- Behind a trusted reverse proxy, the pending Kerberos handshakes of XCEP and WSTEP are keyed by the client address instead of the proxy's, so two clients no longer share one. The keytab composed from the Windows profiles is refused above 1 MiB with a readable message.
- Kerberos: a Microsoft CA connection with a keytab but no principal ignored its keytab, the WinRM channel authenticated without the connection's principal, and one connection's keytab stayed set for the next. Each connection now acquires its credential from its own keytab into an in-memory ticket cache of its own, on certsrv and on the WinRM channel: no process-wide ticket cache, `KRB5_CLIENT_KTNAME` or lock, and a keytab replaced or removed takes effect at the next request.
- Kerberos: a Kerberos Microsoft CA connection pointed `KRB5_KTNAME` at its own keytab for the whole process, so XCEP and WSTEP could accept with the wrong keys; the acceptor now names its keytab itself. A ticket for a realm without key is logged as a warning instead of an unrelated GSSAPI error.
- SCEP with Intune: the Entra token and the discovered service endpoint are kept between enrolments (one client per app registration), and a 401 or 403 from Graph or the validation service makes the next request ask for a new token.
- SCEP: a `PKIOperation` sent by GET with an unencoded `+` in its `message` is read correctly instead of failing.
- Expiry webhooks: after an outage, `certificate.expired` is announced for what expired since the last pass, at most 30 days back, on a single node as in HA (a single node used to cover the last 24 hours only); the log gives the number of older expiries left aside.
- Certificates: lifting a hold now emits `certificate.unheld` (webhooks, WebSocket) and lifts the hold of the other member of a related pair too, unless `unhold_related` is `false`, reporting it as `related_unheld`; a body that is not a JSON object is refused (400 or 415), and a pair on one CA gets a single delta CRL.
- Events: an imported CA announces `ca.created` and `ca.updated`, uploaded, imported and submitted CSRs emit `csr.submitted` with the acting user, and a CA signed from a CSR emits `ca.created`. A certificate issued by approving a request, signed by AD CS, obtained from an upstream ACME CA or through the proxy, or renewed for an OCSP responder or EST key generator fires `certificate.issued` or `certificate.renewed`, and a new certificate imported, or one completing a pending CSR, fires `certificate.imported` from the import page, the mTLS and OPNsense imports as from Smart Import. Approving a pending Microsoft CA request announces the certificate it imports and writes it into the request's own row, and the proxy no longer stores a second row when a client downloads the same certificate again.
- ACME: a certificate obtained over ACME is also revoked at its CA when it is revoked as a user certificate, with its mTLS enrolment or user, as the related member of a pair or by its key at UCM's own ACME server. A revocation is announced as sent again only once that retry is recorded, a database error no longer leaks its SQL into the answer, and a bulk or approved hold no longer warns to revoke at the CA.
- WebSocket: without Redis, certificate and CA events born in the scheduler process, such as automatic renewals, now reach the browsers, relayed to the web workers through the database.
- Import: replacing a certificate through `POST /api/v2/certificates/import` with a new serial now fires the renewal event, so its deploy bindings, webhooks and HTTPS binding follow as after an internal renewal (discussion #440); re-importing the same serial stays silent.
- Renewal: when EST, SCEP or WSTEP renews a certificate into a new row, its deploy bindings move to the new row in the same commit and the renewal is deployed, except a binding that pushes the private key and the HTTPS listener binding, which stay on the old row (UCM holds no key for the new one) with a logged warning. An approved SCEP renewal fires `certificate.renewed` instead of `certificate.issued`.
- AD CS: when the status check of a pending request imports a certificate that replaces an existing one, its deploy bindings, webhooks and HTTPS binding now follow as after a renewal.
- Syslog: a change or a deactivation of the remote syslog target now reaches the scheduled tasks within seconds; their audit entries kept going to the previous target until the service restarted.
- Backup: a restore now signs a fresh CRL (and delta CRL) for every CA that publishes one and whose key matches its certificate, instead of serving the previous one until its renewal threshold. A CA that cannot sign (HSM missing, mismatched key) or whose delta failed is named in the restore result.
- CRL: no CRL is signed any more with a key that is not the CA certificate's, whether by the scheduler or a manual full or delta regeneration, which answers 409 and says why.
- Settings: changing the HTTP protocol port now asks for the service restart it needs (a rolling restart in HA), and when `HTTP_PROTOCOL_PORT` in the service environment pins the port, as the DEB and RPM packages do, the field is read-only, shows the port really bound and a save says the stored value is not used.
- Issuance: a certificate created with `POST /api/v2/certificates` (the certificate form), issued from the form once its approval was granted, enrolled through SCEP or renewed in place, a cross-certificate, and the certificates UCM issues to its own TSA signer, EST key generator and renewed OCSP responder were never counted in their CA's issued certificates; they now are.
- Renewal: an EST, WSTEP or SCEP renewal that waited behind an in-place renewal of the same certificate archived the certificate just renewed; it is now refused, and the OCSP responder renewal task leaves such a certificate as it is; an in-place renewal of a certificate archived meanwhile answers 409, an issuance linked (RFC 9763) to a certificate renewed meanwhile answers 400.
- Issue form: the preselected key now comes from the server default for the chosen CA and template (new `default_key_type` in `GET /api/v2/policies/effective`) instead of a fixed RSA-2048, and a key you picked yourself is kept.
- Discovery: certificate validity dates are stored as UTC whatever offset the probe reports, and the expired and expiring counts compare in UTC, so PostgreSQL with a non-UTC session time zone no longer shifts them.
- Concurrency: two workers or nodes issuing under one CA no longer lose counts of the CA's issued certificates, and the database refuses a second certificate stored with the same serial under one CA (the upgrade lists existing duplicates and reports them in `/health` instead of creating the index). A discovery scan, a delegated OCSP responder renewal and an ACME proxy challenge now behave the same whichever worker or node handles them.
- Certificates: a certificate could be stored twice under one CA, with a decimal and a hexadecimal serial, past the unique serial index; every path now stores the decimal serial, the upgrade converts existing rows (rows of one CA that would then share a serial are listed, not converted) and search finds a serial typed in hex.
- Backup: a manual backup or a restore that failed left nothing in the audit log; it now records `system_backup` or `system_restore` with `success` false and a reason, as the scheduled backup does.
- SSO: Link to SSO refused every account already linked or left without provider, the remedy sign-in refusals named, and Unlink then Link made an account without password set one at its next SSO session. Attaching a provider now works on any account, keeps a password it has, asks none of an account without, closes the account's sessions, can remove its local password, and its audit entry names the providers the account had.
- SSO: a sign-in whose email belonged to an account of another provider or left without provider by another or an unknown IdP (after a restore, for instance), or to an account an administrator linked while the OIDC IdP marked that email unverified, received a second account with the default role. It is now refused (`sso_email_conflict`) with an audit entry naming the account.
- SSO: a sign-in refused over a name gave the same reason for every account; the log and audit entry now say whether the account is local, linked to another provider, bound to another identity or without provider, and what repairs it. A provider with no rule and no default role now says so on the login page (`sso_no_default_role`).
- Users: a CSV import refused a local account whose e-mail an SSO account used, which a single creation accepts, and answered `500` when another request took one of its e-mails or usernames first; it now accepts that e-mail and answers `409` naming the e-mail or username taken.
- SSO: a second attribute mapping row with the same attribute name silently replaced the first one on save; the row is now marked and the provider is not saved until one of them is changed or removed.
- SSH: the KRL of a CA failed to generate once a certificate of serial 0 (an imported one) was revoked; such a certificate is now listed as OpenSSH lists it, by its key ID under that CA, and the CA's other certificates with that key ID are revoked with it.
- **An AD connector's CA bundle that is not text answers 400.** A `ca_bundle` sent as a number, list or object to the connector save or test answered 500; it is now refused with `400` naming the field.
- **Smart import finds an issuer held in the trust store on every installation.** It looked it up in a fixed SQLite file, so on PostgreSQL or with another database path a chain whose issuer is in the trust store was reported incomplete; it now reads the application's database.
- **A reload of the service no longer logs a traceback.** After `systemctl reload` or a SIGHUP to the gunicorn master, the new worker wrote a `KeyError` traceback from the thread that stopped the scheduler process; the process is now stopped by its watcher, and still restarts.
- **An expired mTLS certificate no longer shows as Active.** *My account › Security* marks a client certificate past its end *Expired*, in red, whatever its switch.
- **The inactivity timeout runs out while the console refreshes itself.** Background refreshes kept the session active, so it never ran out; the timeout now counts only key presses, clicks, scrolls and touches, in any tab of the browser.
- ACME proxy: the help and the proxy hints point to the "Certificate Authorities (CA)" section by the title the screen shows, instead of "External CA Accounts".

### Security

- CSV exports: a cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return, such as a comment or a scanned subject, ran as a formula in a spreadsheet; the list exports, the audit and discovery exports and the reports now write it with a leading `'` (OWASP CSV Injection).
- SCEP: opening the CA challenges read the secret of every CA, one audited read each; the list now shows each challenge's state and age without it (`GET /api/v2/scep/challenges`), and a secret is read only by *Show* or *Copy*, one audited read per action.
- Export: a PEM export with the private key and a password returned the key unencrypted: a certificate or CA export validated the password first, a user certificate export accepted and ignored it. The key is now written as PKCS#8 encrypted with that password, a password too short is refused with `400`, and the audit entry says `password-protected` for the PEM and the hybrid bundle.
- Microsoft CA: a Kerberos connection could name a file of the UCM data folder, the keytab XCEP and WSTEP accept with among them, as its client keytab, and authenticate under its service principals toward any host. Such a path is now refused with `400` on save and on test, and a connection saved with one fails its Kerberos authentication.
- Microsoft CA: a user with `write:settings` could make the server sign in with Kerberos toward a host of their choice, under any keytab it can read or, without one, under the tickets the process already holds, by saving or testing a connection. Creating a Kerberos connection, switching one to Kerberos or turning on a Kerberos WinRM channel, moving it, changing its keytab or principal, and testing it against another target now need `admin:system`; a disabled WinRM channel does not count. A save that moved a client certificate connection to another server kept its saved key; the key must now be entered again.
- Trust store: a file imported with its private key (a `server.pem`) was stored whole, and the key came back to every account allowed to read the trust store, in the PEM bundle and in backups. An entry holding a private key is now refused, entries keep only their certificates, the upgrade and the restore remove a key already stored (audited, see UPGRADE.md), and no export hands out anything but certificate blocks.
- Account: the password reset by e-mail set a local password on an account created by an SSO provider, which then opened without the provider. Such an account gets no reset link any more, and a reset token sets no password on it.
- Account: passwords sent at the same time to the password or LDAP login, on one node or several, were all checked before the lockout, and a success could leave another node's lock in place. Each attempt is now counted before its password is checked, at LDAP on the account the directory entry opens whatever name was typed, so at most `max_login_attempts` are checked before the account locks, alerted once, and a success clears the stored count.
- Account: a login by client certificate or passkey reset the password's failed attempt count, giving whoever guesses the password a fresh set of tries. The count and the lock now belong to the password and the LDAP bind alone.
- Account: an LDAP sign-in whose password is right but which opens no session (account disabled, not in the required groups, no role mapped) now counts toward `max_login_attempts` alongside wrong passwords, though such sign-ins alone never lock the account. A password set by an administrator or changed in a session now clears the count and the lock, as a reset by link does.
- Integrations: a stored secret the database key cannot decrypt (saved under another key) now stops its integration with an error naming it: a webhook was sent unsigned or without its auth token, a mail without SMTP login, an SSO token request, a Microsoft CA or an HSM provider connection without its secret (a Google Cloud KMS provider fell back to the node's default credentials).
- Integrations: a saved secret this node cannot decrypt, sent back masked or blank, now holds its target like a readable one, so moving an HSM provider, AD connector, SSO provider, Microsoft CA or SMTP server without typing it again is refused, and a DNS provider's credentials change only when entered again in full, every required field, and a secret when the provider has one, in one request (an optional secret left out is then dropped). The AD connector's test, health probe and domain SID read, the Intune app tests, the approval of an Intune SCEP request and a DNS provider's challenges, cleanups and tests (except a manual provider, which reads none) name such a secret instead of reporting it missing or a generic failure; an enabled AD connector holding one saves only with its bind password typed again or switched off.
- FIPS image: in FIPS mode the container refuses to start when its FIPS module differs from the one the image was built with, when the image's integrity value for it is missing or malformed, or when `OPENSSL_MODULES` is not the absolute path of that module's directory; 2.x before 2.254.3 ran `openssl fipsinstall` on whatever module it found and so accepted a replaced one (see UPGRADE.md). The checked directory then holds for the whole process: an `OPENSSL_MODULES` in `ucm.env` does not move it.
- Account: a password checked again in an open session (password change, `PUT /api/v2/users/{id}` and `POST /api/v2/users/{id}/reset-password` on one's own account, turning off the security key as second factor) now counts its failures per account, apart from the login's; past `max_login_attempts` it answers 429 with `Retry-After`, the right password included, until `lockout_duration` has passed.
- Account: confirming or disabling TOTP, regenerating recovery codes, adding, removing, enabling or disabling a security key (an administrator's change included) and turning the security key as second factor on or off now close the account's other sessions, as a password change does; the audit entry gives how many. Under enforced 2FA without TOTP, turning off the security key as second factor is refused (403, `last_second_factor`), as removing the last key is.
- Login: failed second-factor (TOTP, recovery code, security key) and passkey attempts are counted in the database, so the lockout applies on every node, survives a restart, and parallel attempts never get more tries than `max_login_attempts`. An attempt counts when it is made rather than when it fails, and a count left idle for `lockout_duration` is forgotten.
- Backup: a restore whose SSO provider had the name and type of the one here but another IdP (OIDC issuer, SAML entity ID or LDAP directory) rewrote it in place, so the accounts it had bound answered to the archive's IdP. It is now treated as another provider: a replacement keeps those accounts as orphans of their IdP unless a 2.254 archive carries them, a merge leaves the archive's provider out, and the report says so.
- Backup: a merge restore no longer lowers a revocation made here, final or a hold, of a certificate or a CA, nor turns its revocation record into a hold; only a graver revocation in the archive replaces it.
- Revocation: the upgrade deletes once the suspension records that lifting a hold used to leave behind, unless a 2.x upgrade already did.
- Revocation: a hold its CA recorded but the certificate does not show yet can be lifted, also as the related partner of a lifted certificate, and the certificate details and list show the revocation the CA recorded.
- Users: deleting a user, alone or in bulk, left the certificates they had enrolled for mTLS valid on the CRL and at the OCSP responder; they are now revoked (cessationOfOperation) and deleted as when an enrolment is removed; a certificate that cannot be revoked does not block the deletion but is named in the answer (`unrevoked_certificates`, or `unrevoked` per user in bulk), the warning and the audit log.
- Users: on SQLite, a new account took the id of a deleted account when it held the highest id, with the rows that still named it; ids are no longer reused, a backend switch included.
- Dashboard: `GET /api/v2/dashboard/system-status` returned the mail (with its host), webhook and auto-renewal status to any authenticated caller; these entries now need `read:settings`, like the same witnesses on `/dashboard/health`.
- ACME client: revoking a certificate obtained from an ACME CA (single, bulk or approved request) only revoked it in UCM while the CA still answered "good"; the CA is now told (RFC 8555 §7.6) with reasons 1, 3, 4, 5 and 9 (privilegeWithdrawn included) and retried by the scheduler until it confirms, and the answer says when the revocation stayed local (`acme_local_only`), a hold included.
- Dependencies: cbor2 6.1.2 → 6.3.0 (GHSA-6rgc-8hxm-rj7p, GHSA-55vx-2phh-7grr, GHSA-p6xp-9h6j-r278). A passkey sign-in response carrying crafted extension data crashed the worker before any signature was checked; it is now refused like any failed sign-in.
- Export: the certificate, user certificate and CSR exports ignored a password sent anywhere but under `password` in a JSON body (a form, `curl -d`, a GET body, another name, a second `password` set to `null` later in the body, the query string beside a JSON body) and returned the private key in clear. `/certificates/{id}/export`, `/cas/{id}/export`, `/user-certificates/{id}/export`, `/csrs/{id}/export`, `/mtls/certificates/{id}/download` and `/key-recovery/{id}/recover` now read only the options they list, from the query string of a GET or the JSON object body of a POST, and answer `400` to anything else, a name given twice included.
- Dependencies: i18next is updated to 26.7.2 (GHSA-6jcc-5g8w-32mx); UCM never called the affected function.
- Access log: a `password` or `passphrase` sent in a URL, which these exports refuse, was written in clear to the access log; a query parameter whose name, once decoded, holds either word is now masked.

### Upgrade notes

- SQLite: `ucm.db-wal` and `ucm.db-shm` now sit beside `ucm.db`, and the last writes may be only in `ucm.db-wal`: a copy by hand takes `ucm.db` and `ucm.db-wal` together, and neither is ever deleted (see UPGRADE.md).
- Exports that can return a private key answer `400` to an option they do not list, to an option outside the query string of a GET or the JSON object body of a POST, and to a GET asking for a certificate's key; send a POST with a JSON body. A GET of a user certificate no longer includes its key (see UPGRADE.md).
- Microsoft CA: a Kerberos connection whose keytab path lies inside the UCM data folder stops authenticating; move that keytab elsewhere and save the new path (see UPGRADE.md).
- FIPS image: the module becomes the OpenSSL FIPS Provider 3.5.9 (certificate #5586) without any step; TLS 1.2 peers without Extended Master Secret are refused in both directions (see UPGRADE.md).
- CA import: a CA with an RSA key under 2048 bits is no longer accepted together with its private key; import it without the key (read-only, for chains) or replace it.
- Kerberos: a keytab merged for several realms is refused on upload; upload each realm's keytab on its own profile.
- First access: scripts that logged in as `admin` / `changeme123` after a fresh install must provide the password or read the generated file; the DEB and RPM upgrade removes the `INITIAL_ADMIN_PASSWORD=changeme123` line 2.x wrote, and an existing administrator is left as it is.
- Discovery: on PostgreSQL with a server time zone other than UTC, discovery dates stored before this release are in local time; run a scan of the discovery targets after upgrading to rewrite them.
- Windows enrollment: the XCEP, WSTEP and Kerberos settings become the profile `default` with an explicit realm (connector base DN, else SPN, else a single-realm keytab), migrated with the same policy ID and template OIDs; without a realm to take, Kerberos alone is refused until one is set, see UPGRADE.md.
- Windows enrollment: a Kerberos request naming no template whose EKUs match none of the profile is refused instead of issued as a server certificate; name the template or ask for its EKUs.
- HSM: creating an X.509 CA on an HSM key (`hsm_key_id`, or `hsm_provider_id` for a new key) now requires `read:hsm` besides `write:cas`, as for an SSH CA; add it to custom roles and API keys that do this (see UPGRADE.md).
- HSM: a 2.254 database where two X.509 CAs share an HSM key is refused at upgrade, nothing written, naming the CAs and the key; keep one CA per key in 2.254 first (see UPGRADE.md).
- SSO: a 2.254 database holding two SSO providers of one type is refused at upgrade, nothing written, naming them; keep one provider per type in 2.254 first (see UPGRADE.md).
- Dashboard: an API key without `read:settings` no longer receives `smtp`, `webhooks` and `auto_renewal` from `GET /api/v2/dashboard/system-status`; add the scope to keys that read them (see UPGRADE.md).
- Certificates: `serial_number` of certificates issued from the form, renewed in place, issued on policy approval, issued by a Microsoft CA or used as TSA signer is now returned in decimal like the others; the UI still shows colon hex.
- SSO: a sign-in whose email belongs to an account of another provider is refused instead of receiving a second account; if it is the same person, attach this provider to the existing account, otherwise create an account under the name the provider sends and attach the provider to it, removing its local password.

## [2.254.1] - 2026-11-14

### Security

- Account: disabling 2FA or regenerating recovery codes now counts its TOTP or recovery code against the login's second-factor lockout, so a stolen session can no longer guess the code without limit; past `max_login_attempts` both answer 429 and the account's next login waits for the lock to expire. `POST /api/v2/account/2fa/confirm` answers 409 once TOTP is enabled, instead of checking a code and issuing new recovery codes.
- Dependencies: dnspython 2.9.2, which bounds the services of a WKS record (CVE-2026-128089). UCM parses record text only for TXT values it computes, so no UCM path was exposed.

## [2.254] - 2026-11-13

### Fixed

- CA import: an imported CA is linked at once to the stored CA whose key signed it (CA import, certificate import, OPNsense and smart import, whatever the order of a batch), so SCEP `GetCACert` in chain mode serves the chain without waiting for the hourly repair. Smart import prefers that CA over a same-name one, and still links by name when no stored CA verifies the signature.
- Kerberos: a Kerberos Microsoft CA connection pointed `KRB5_KTNAME` at its own keytab for the whole process, so XCEP and WSTEP could then accept with the wrong keys; it now sets its client keytab only.
- ACME: `revoke-cert` with reason 8 (removeFromCRL, a delta CRL entry only) is refused with `badRevocationReason`, on the server and the proxy, which also answered `malformed` for any invalid reason.
- Backup: a revocation record archived under a hexadecimal spelling of its serial (`0x`, colons) is restored in a spelling the CRL reads, and two spellings of one serial in an archive both stay, the gravest reason answering.
- WSTEP, EST and SCEP: a renewed certificate keeps the SID security extension (KB5014754 strong mapping) of the certificate it renews when the CA signed that certificate, never one from the CSR, so it still maps to its account on a domain controller enforcing strong mapping; with the AD Connector enabled, a SID that names no account is refused.
- Packages: the DEB installation no longer fails on a host without sudo; the unused sudoers file is no longer written and is removed from both the DEB and the RPM.

### Security

- Backup: a merge restore no longer turns a certificate or a CA revoked for good here back into a hold or a valid one, nor its revocation record into a hold.
- Certificates: an imported certificate is now linked to a CA only when that CA's signature on it verifies, and renewal, re-enrolment and status checks only treat as issued by a CA a stored certificate it signed.
- OCSP: a serial the CA revoked answers `revoked`, as on its CRL, even when a non-revoked record of that serial is stored again.
- Certificates: a certificate imported again after its revocation and deletion comes back revoked, and a certificate its CA's revocation record names is no longer renewed in place.
- Revocation: a certificate its CA recorded as revoked is now shown and treated as revoked everywhere, and an hourly pass marks such certificates revoked, with an audit entry.
- Revocation: when a final revocation is recorded, on the certificate or on its CA's record, lifting a hold is refused with one code (409) and one message; otherwise it removes the hold's record in each unambiguous spelling of its serial and under every record of the CA key.
- Revocation: revoking or suspending a certificate its CA already recorded as revoked for good answers that it is already revoked; a recorded hold can still be made final.
- Revocation: the upgrade deletes once the suspension records that lifting a hold used to leave behind.
- Revocation: a hold its CA recorded but the certificate does not show yet can be lifted, and the certificate details and list show the revocation the CA recorded.
- Backup: restored certificates take the revocation their CA recorded at once, with an audit entry, and an archive from a release before 2.254 no longer brings back as holds the records a lifted hold left behind (the restore result counts them).
- mTLS: an administrator importing a certificate for a user can no longer enrol a revoked certificate.
- Renewal: a certificate whose signature no longer verifies with its CA's current key (CA re-keyed or replaced under the same name) is refused with a message asking for a new certificate.

## [2.253] - 2026-11-11

### Fixed

- Certificate Transparency: `POST /api/v2/certificates/<id>/submit-ct` always failed with a server error, as it read an attribute the certificate model does not have, and the chain it built stopped at the direct issuer; the submission now sends the leaf with its full issuer chain up to the root, or the chain stored inline with the certificate, one element per certificate (RFC 6962 §4.1). Reported by Chris by e-mail.
- Users: deleting a user, alone or in bulk, dropped its mTLS enrolments without revoking their certificates, which stayed valid for anything else trusting the CA; each is now revoked (cessationOfOperation) and deleted as when removing the enrolment, and a certificate that cannot be revoked no longer blocks the deletion but is named in the answer and the audit log.
- mTLS: the self-service routes that list, assign and enrol a user's own certificates relied on the username alone; a certificate recorded before the current account was created is no longer treated as its own, and an administrator can still assign it.
- Sessions: a session is now bound to the account it was opened for, not only to its id, so it no longer outlives that account on SQLite; sessions opened before the update stay open, but a login waiting on its second factor at the update has to enter the password again.
- Import: re-importing a certificate under a new serial updated the stored one but left its deploy bindings idle; it now counts as a renewal and queues them, while re-importing the same serial stays silent (discussion #440).

## [2.252] - 2026-11-08

### Added

- LDAP: a StartTLS option switches a plain LDAP connection to TLS before the service and user binds, with the existing certificate verification; it was documented but never sent, so passwords crossed in clear (RFC 4513 §3, migration 137).
- SAML: the Single Logout endpoint announced in the SP metadata ignored LogoutRequests. A LogoutRequest signed by the IdP, naming its Destination, issued within the clock window and not seen before, now closes the session of its NameID in that browser and gets a LogoutResponse signed with the SP RSA key, unsigned with a warning when the SP key is not RSA (SAML Profiles §4.4).
- Deployment: a deploy target can be an HTTP API instead of an SSH host, with a URL, a method, encrypted request headers and a body template rendered from the certificate (`{{cert_pem|json}}`, `{{fullchain_pem}}`, `{{cn}}`, `{{serial}}`...), through the same delivery queue; the private key is sent only with an explicit opt-in over verified HTTPS, with an optional pasted trust anchor for a self-signed appliance (discussion #428, requested by @gjarassier, migration 131).
- EST: the encrypted `serverkeygen` key can now go to an EC client certificate by key agreement (ephemeral-static ECDH, RFC 5753), and the key transport or key agreement and the content cipher follow the CSR's SMIMECapabilities in the client's order of preference, with AES-CBC when no listed content cipher is available. A list naming only key transport or agreement algorithms UCM lacks is refused with the supported ones named, as is an RSA client key under 2048 bits (RFC 7030 section 4.4.2).
- EST: with the `allow_empty_username` setting of `PATCH /api/v2/est/config`, Basic authentication accepts an empty username and the password alone (RFC 7030 §3.2.3).
- SCEP: a "Serve on plain HTTP" setting, off by default, also answers SCEP on the HTTP protocol port (8080 by default) for clients such as sscep that cannot use HTTPS; RFC 8894 §7.10 needs no TLS, as the CMS envelope protects the messages.

### Changed

- AD Connector: saving a base DN without DC components, which names no domain, is refused with 400; saving or testing a Global Catalog port (3268, 3269) or a server written with a port or an `ldap://` scheme is refused too, and a Kerberos realm must match the base DN's in capitals exactly (RFC 4120 §6.1).
- SSO providers: an unknown `default_role` is refused instead of being stored as viewer, and an empty one, "None" in the form, gives no implicit role; an existing provider whose default role is empty or unknown keeps viewer (migration 137).
- LDAP: a new provider without SSL/TLS uses StartTLS by default, so passwords do not cross in clear (RFC 4513 §6.3.3); existing providers keep their setting.
- ACME server: revokeCert refused an account other than the one that ordered the certificate even when it held valid authorizations for all its identifiers. Such an account may now revoke a certificate this ACME server issued, as RFC 8555 §7.6 requires; an authorization granted by auto-approval does not count.
- ACME server: the `notBefore` and `notAfter` of a newOrder were echoed, then ignored, so the certificate got the profile's 90 days. They are now issued exactly: a window longer than the profile allows, outside the issuing CA's, already past or unreadable is refused as `malformed`, one a policy forbids as `badCSR` at finalize (RFC 8555 §7.4).
- WSTEP: a certificate issued under a template carries that template's EKUs instead of the ones the request asks for, as on renewal and in AD CS.
- WSTEP: a request without Key Usage gets the one its template configures, else the one of its template's kind, at issuance and renewal: digitalSignature, keyEncipherment and nonRepudiation for an emailProtection or EFS template, digitalSignature and keyEncipherment for Smartcard Logon, digitalSignature alone for clientAuth, instead of the server pair for all.
- XCEP: the Username/Password policy endpoint announces a client-supplied subject for every template, machine templates included, since that binding carries no directory identity to build one from.
- PostgreSQL: UCM connects with psycopg 3, which sends values apart from the statement, so a database error that quotes the statement no longer carries them. psycopg2 is no longer shipped, and a `postgresql+psycopg2://` URL now uses psycopg 3.
- Dependencies: SQLAlchemy 2.1 is accepted, now that every PostgreSQL URL reaches psycopg 3.
- EST, SCEP and TSA share one CMS SignedData builder; no wire change.
- EST: `/csrattrs` lists keyUsage, subjectAltName and extKeyUsage as bare OIDs instead of inside an extensionRequest, a form RFC 9908 §5.2 declares incorrect; the `csrattrs_legacy_encoding` setting of `PATCH /api/v2/est/config` restores the former shape.
- EST: enrollment refusals are sent as `text/plain` with the reason, such as a body that is not base64 or not a PKCS#10 CSR, a CA name constraint or the rate limit, instead of an HTML page saying "Enrollment failed" or JSON (RFC 8951 §5).
- EST: `simplereenroll` without a client certificate answers 403 instead of a 401 offering Basic authentication, which that route refuses (RFC 7030 §3.2.3), and `/fullcmc` answers 501 instead of 405 (RFC 7030 §3.2.2).
- EST: a CSR whose `challengePassword` is not the `tls-unique` value of its TLS 1.2 connection to UCM, or that arrives over TLS 1.3 or through a proxy where none can be checked, is refused with 400 on `simpleenroll`, `simplereenroll` and `serverkeygen` instead of being certified unchecked (RFC 7030 §3.5).
- SCEP: a RenewalReq signed by a certificate issued through the same endpoint is authenticated by that certificate, so its challenge password is no longer compared and a rotated secret no longer blocks renewal; a certificate from another profile or protocol still needs the endpoint's challenge.
- SCEP: every FAILURE reply now carries a failInfoText attribute giving the reason (RFC 8894 §3.2.1.4).
- ACME proxy: the directory no longer advertises `keyChange`, which the proxy refuses, and a challenge none of the requesting account's orders lists is now answered 404 instead of 403.
- ACME proxy: a client's `profile`, `notBefore` and `notAfter` are now passed to the upstream CA, so a CA that does not accept them refuses the order with its own error instead of silently applying its defaults.
- SSH: certificates are valid from 5 minutes before issuance, so a server whose clock lags accepts them at once, and the KRL version now grows with each generation instead of staying 0 (PROTOCOL.krl).
- mTLS: the trusted CA is now the only trust anchor of the HTTPS port. A client certificate from its parent or from a sibling intermediate passed the TLS handshake, and with it EST enrollment; it is now refused (RFC 5280 §6.1).
- Dashboard: the Recent Activity feed shows the whole audit trail only with `read:audit`, as the Audit Logs page does; without it, a user sees their own events.
- TOTP: the account actions that ask for a code (confirm, disable, regenerate recovery codes) accept one time step of clock drift either way, as the login does.
- Access Control: the API no longer lets a custom role inherit from a built-in role, which the page never offered; a role that already does keeps its parent.
- TSA: a request carrying any extension, critical or not, is now refused with unacceptedExtension, and a malformed one, trailing bytes included, with badDataFormat instead of systemFailure (RFC 3161 §2.4.1).
- TSA: tokens carry genTime in whole seconds with a declared accuracy of one second, and `/tsa` matches `application/timestamp-query` or `application/octet-stream` exactly, ignoring case, instead of any type containing `timestamp-query`.
- CRL: with delta CRLs enabled, each complete CRL is now followed by a delta on it, so the shared CRL number advances by two per regeneration.
- Approvals: a revocation request approved while its certificate is on hold now revokes it for good with the requested reason, instead of waiting for the hold to be lifted.
- Sign CSR, EST, SCEP, WSTEP and ACME: a subject beyond the RFC 5280 bounds (CN over 64 characters, a country that is not two letters in a PrintableString) was signed as received; it is now refused with the reason, as on the issue form. An EST, SCEP, WSTEP or in-place renewal that keeps its certificate's subject is not affected; an ACME renewal is.
- Sign CSR (single, bulk and approval): a request without Key Usage signed as client, code signing or S/MIME got none, so the key was unrestricted; it now gets its type's Key Usage, as on the issue form.
- Certificates: on the issue form, Sign CSR, EST and WSTEP, a valid emailAddress in the subject is now also an rfc822Name in the SAN for every certificate type, not only email and combined (RFC 5280 §4.1.2.6); SCEP keeps the request's SAN as sent.
- Certificates and ACME: a DNS name holding an underscore (`my_host.example`, `_sip._tcp.example.com`, also as the CN of a server or device certificate without SAN whose template allows DNS names) or in IP-address form is now refused, as RFC 5280 §4.2.1.6 requires. An EST, SCEP, WSTEP or in-place renewal keeps the names its certificate already carries; an ACME order does not.
- EST, WSTEP and SCEP: every certificate was recorded as a server certificate, so an S/MIME or client one showed as "Server" in its details and in the API of a renewal approval request. Each now records the type it is signed as (EST: device; SCEP and WSTEP: from its EKUs, by one rule); certificates issued earlier keep their recorded type.

### Fixed
- Account: a wrong current password on the password change form answered 401, which logged the user out; it now answers 403 and the form shows the error.

- AD Connector: an LDAP search that the domain controller answered with an error (busy, unavailable, time limit, a base DN it does not hold, missing read rights) read as "account not found", so WSTEP refused the requester with 400. It now counts as a directory failure, answered 500 like an unreachable DC.
- mTLS: a static file request sent without the session cookie, as browsers fetch the favicon, opened a new certificate session and wrote a `login_success` audit event, several per page refresh. Static files no longer open a session, so a page load logs in once.
- mTLS: once a session expired, opened by password or by certificate, each of the parallel calls still carrying its cookie logged in again with the client certificate, opening one session and one `login_success` event per call. They now share a single new session, and the web interface redirects to the login page once for a burst of 401 answers.
- ACME proxy: every upstream CA error reached the client as a 500 `serverInternal`, so a rate limit, a refused name or a refused CSR looked like a proxy failure. The upstream type, status, subproblems and Retry-After now reach the client, revocation included (RFC 8555 §6.6, §6.7).
- ACME proxy: when the DNS provider refused the TXT record, the challenge was still submitted and failed on the shared upstream account. The order now turns invalid without any upstream request, its other challenges are not submitted either, a retried order on the same authorizations is validated, and the TXT records of invalid or deactivated orders are removed.
- ACME proxy: an upstream error on a certificate download reached the client as a 200 carrying the error body. It is now relayed as an ACME problem with its status.
- ACME proxy: when the upstream CA refused or did not take the challenge response, the order stayed pending with its TXT records published and no later order could validate the name. The order now turns invalid for good with the upstream error, its records are removed, a retried order is validated, and a refused nonce is retried up to three times by the proxy and the ACME client (RFC 8555 §6.5, §7.1.6).
- ACME proxy: a CSR that did not name exactly the order's identifiers reached the client as a 500 `serverInternal` when the upstream CA refused it as `unauthorized`. It is now refused with `badCSR` before reaching the upstream CA (RFC 8555 §7.4).
- ACME server and proxy: proxy responses other than newNonce and revocation carried no `Link: rel="index"`, and a successful revocation answered with an empty `text/html` body. Every proxy response but the directory now links it, and a revocation answers 200 with no body and no media type (RFC 8555 §7.1, §7.6).
- ACME proxy: the directory listed the upstream profiles but `profile` and `notAfter` were never passed upstream, so a client got the default profile and validity. Both are now passed, a retried request reuses a pending order only if it carries the requested dates and the same `replaces`, and a profile the upstream CA does not offer is refused with `invalidProfile`.
- ACME proxy: the challenge was read upstream with a POST-as-GET before the TXT record was published, which starts the validation on some CAs. It is now read through its authorization (RFC 8555 §7.5.1, erratum 5729).
- ACME proxy: the upstream Retry-After of an order, authorization or finalization was dropped, and upstream requests carried the HTTP library's User-Agent. Both are now relayed and set (RFC 8555 §6.1, §7.1.3).
- RFC 2136 DNS provider: a server given by host name always failed with an empty message, and a filled-in zone was overridden by the zone the system resolver saw. The name is now resolved and each of its addresses tried, the configured zone is used for the names inside it, and otherwise the zone is read from the configured server's SOA.
- ACME client: with ARI, a certificate renewed at the very start of the suggested window, an expired certificate was still checked and any Retry-After was taken as is. It now renews at a random moment drawn once inside the window, skips expired certificates and keeps the checking interval between one minute and one day (RFC 9773 §4.2, §4.3).
- ACME client: an HTML error page from the CA was reported as a JSON parse error, an RSA account key with an exponent other than 65537 got a padded JWK exponent, and an unquoted `rel=alternate` link was ignored. The status and Retry-After are now reported, the exponent is minimal (RFC 7518 §6.3.1.2) and every RFC 8288 form is read.
- DNS providers: Cloudflare, OVH, Bunny, DNS Made Easy, IONOS, NS1, Rackspace, Scaleway, Tencent Cloud, Dynu, Porkbun, Netcup, ClouDNS and INWX followed redirects with their credentials, and a Cloudflare delete the API refused was reported as a success. Redirects are no longer followed and the refusal is reported.
- Approval e-mails: without a Base URL or server FQDN, the link to the request followed the Host header the requester sent; the e-mail now goes without a link.
- Password reset: the e-mailed link pointed at `https://localhost:8443`. It now uses the Base URL, else the server FQDN, never the request's Host; when neither is set, Forgot password is hidden and the reset is refused with a warning in the log.
- OIDC: an ID token whose `azp` named another client was accepted when it had a single audience; it is now refused (OpenID Connect Core §3.1.3.7).
- LDAP: a second factor the user had enrolled, even one Enforce 2FA required, was never asked at sign-in. LDAP sign-ins now ask for it, as local ones do.
- Certificates: a DNS name with a space, a trailing dot, a wildcard past the first label, a lone `*`, an all-digit last label or an `xn--` label that is no A-label was issued by the form, the API, Sign CSR, EST and SCEP. Such names are now refused with the reason, a 400 or a SCEP failure naming them (RFC 5280 §4.2.1.6), and an internationalized name is issued as its A-label instead of answering 500 (RFC 9549).
- Sign CSR, EST and WSTEP: a request without SAN got its CN as a DNS name whatever it held (`DNS:John Doe`, and on a sub-CA too), and a non-ASCII CN answered 500. Only a CN in DNS name syntax now gives one, a single label only on a server or device certificate and never on S/MIME or a sub-CA, with a notice when a host-like server CN gives none.
- WSTEP: a template without serverAuth signed its certificates as server ones, so a user CN (`jdoe`) became `DNS:jdoe`. A template with emailProtection or EFS now issues S/MIME certificates, one with clientAuth or Smartcard Logon (VPN Client included) client ones and one with code signing alone code-signing ones, which take no DNS name from a one-label CN.
- Sign CSR: a refusal for a parent CA with pathLen 0, a name outside the CA name constraints or an unacceptable key answered 500 "Failed to sign CSR". It now answers 400 with the reason; an empty subject takes as CN the first SAN name that fits in 64 characters.
- CAs: the error for a DNS name constraint with a leading dot suggested `.example.com`, the form it refuses.
- Rate limiting: a 429 from a login route's own limit carried the general limit in `X-RateLimit-Limit` (30 instead of 5) and no `Retry-After`. It now names the limit that refused the request and when to retry.
- ACME server: a body that was not JSON, a payload that was not an object or an unreadable date answered 500 `serverInternal`. They now answer 400 `malformed` (RFC 8555 §6.2, §7).
- ACME server: a missing nonce answered `malformed` and a nonce outside base64url `badNonce`, the reverse of RFC 8555 §6.5; HEAD on newNonce answered 204 without a link to the directory. Both errors now carry the right type, and newNonce, on the server and the ACME proxy, answers 200 to HEAD and 204 to GET with `Link: rel="index"` (§7.2).
- ACME server: every response stored a nonce that was never deleted, so the nonce table only grew. The 6-hourly ACME purge now also deletes expired and consumed nonces.
- ACME server: a CSR whose common name is one of the order's IP addresses, as lego v4 and the UCM ACME client send for an IP order, was refused as `badCSR`. Such a CN is now matched against the IP identifiers (RFC 8738).
- ACME server: the directory advertised the public host as `caaIdentities` even when CAA identifiers were configured, while finalize checked CAA against the configured ones. Both now use the same list (RFC 8555 §7.1.1).
- ACME server: an order past its expiry, or one whose valid authorization had expired, could still be finalized. Finalize now answers 403 `orderNotReady` and the order becomes invalid, and an expired valid authorization reads `expired` (RFC 8555 §7.1.6, §7.4).
- ACME server: an account created with External Account Binding was returned without its `externalAccountBinding` field. The new account object, on the server and the ACME proxy, now carries it with the value of the request (RFC 8555 §7.3.4).
- ACME server: a POST-as-GET on a challenge started its validation, so a client reading the challenge before preparing its response, the ACME proxy included, lost the order. An empty payload now only reads the challenge, and only a response object such as `{}` starts the validation (RFC 8555 §6.3, §7.5.1).
- ACME server: an order accepted with `replaces` did not show it in the order object, and the finalize response lacked the profile. Every order object (newOrder, read, finalize) now carries `replaces`, `profile` and the requested dates (RFC 9773 §5).
- ACME server: tls-alpn-01 accepted a validation certificate whatever its subjectAltName. The SAN must now hold exactly the identifier being validated, one dNSName or one iPAddress (RFC 8737 §3, RFC 8738 §6).
- WSTEP: a request with no `wst:RequestType` or another one than Issue was served as an issuance, a message whose `wsu:Timestamp` had expired was accepted, and the fault for an unreadable request did not relate to its message. Such requests now get a SOAP fault (`wsse:MessageExpired` past a 5 minute skew), which carries `RelatesTo`.
- WSTEP: a PKCS#10 request sent under the `#PKCS7` ValueType, as in the MS-WSTEP example, was refused as a malformed CMS envelope. The request format is now read from its content, whatever the ValueType says.
- WSTEP: a plain PKCS#10 request got no CMC Full PKI Response in its answer, which MS-WSTEP requires for every request, and the one a CMC request got carried its status under a wrong OID. Every request now gets one, with CMCStatusInfoV2 under `id-cmc-statusInfoV2` (RFC 5272 §6.1.1).
- WSTEP: the template a request named (szOID_CERTIFICATE_TEMPLATE by OID, szOID_ENROLL_CERTTYPE by name) was ignored and the template chosen by EKU, so of two templates with the same EKUs the oldest always won, and a template the CA does not offer was issued anyway. The named template is now issued, an unknown, inactive or conflicting one is refused, and a request naming none is still matched by its EKUs.
- XCEP: the policy announced no certificate template extension, so Windows CertEnroll named no template in its request and of two templates with the same EKUs the oldest was issued. Each template now announces its `szOID_CERTIFICATE_TEMPLATE` extension, which Windows copies into the request, and its revision is the one the issued certificate carries.
- WSTEP and XCEP: a fault caused by the request (unknown template, EKUs the template does not issue, failed authentication, malformed message) carried the `s:Receiver` code, and a failure on the CA side (signing error, unreachable directory, no template configured to issue under) went out as HTTP 400. Faults now follow SOAP 1.2: `s:Sender` with HTTP 400 for the request's (a Kerberos requester missing from Active Directory included), `s:Receiver` with HTTP 500 for the server's.
- WSTEP: a request without Extended Key Usage, such as `openssl req -new` with a CN alone, was issued under the built-in OCSP Signing template, and one asking for OCSP Signing got serverAuth instead. A template whose EKUs are all never issued to an enrollee is now left out of the XCEP policy, and a request or renewal under it is refused.
- WSTEP: an AD Connector enabled without a server or base DN answered a Kerberos request with HTTP 400 "The requester was not found in the directory". It now answers `s:Receiver` with HTTP 500, and an account whose objectSid is missing or malformed gets its own reason.
- WSTEP: with XCEP and WSTEP set to two different CAs, the certificate carried a template OID derived from the WSTEP CA rather than the one XCEP announced, so Windows autoenrollment did not recognize it and enrolled again at every pulse. The certificate now carries the OID XCEP announced and still renews under its template once the XCEP CA setting changes; an OID derived by another UCM instance names no template.
- Access Control: the built-in roles showed the permissions seeded at installation (12 for Operator, which is granted 41) and Administrator's `*` as ignored. They now show what UCM applies to them.
- ACME DNS-01 on DuckDNS, Hurricane Electric and FreeDNS: these providers hold one TXT value per name, so the cleanup of one order cleared the value another order was still validating. The name is now left alone while another order in progress uses it.
- ACME DNS-01 on DuckDNS, Hurricane Electric and FreeDNS: an order for a domain and its wildcard could not hold both values and failed at validation, and the ACME proxy replaced the CA's value with its clients' own. Such an order, or on DuckDNS one naming two hosts under the same subdomain, is now refused at the request before the CA is asked, and the proxy publishes only the CA's value there.
- ACME client: a CA refusal of `replaces` whose message merely contained "rateLimited" was taken for a rate limit and not retried. A rate limit is now recognised by its problem type or a 429 only (RFC 8555 §6.7).
- WSTEP: a certificate issued or renewed under a template did not record it, so the template's usage count left it out, the template could be deleted while in use, and its policies did not apply. The matched template is now recorded at issuance, so its approval policies cover revocation and renewal and an in-place renewal applies its SAN types, policy OIDs and custom extensions; certificates issued before are left as they are.
- EST: the encrypted `serverkeygen` key came in a SignedData of type `data`, signed by the generated key itself and without signed attributes. It now comes in an RFC 5958 key package (`id-ct-KP-aKeyPackage`) with content-type and message-digest attributes, signed by an `EST key generator` certificate that the issuing CA issues on first use, HSM CAs included (RFC 7030 section 4.4.2, RFC 5652 section 5.3).
- EST: without a requested encryption key, `serverkeygen` returned a PKCS#8 encrypted with the Basic password, or a CMS over mTLS. The key now comes as unencrypted `application/pkcs8` under TLS, and a request naming a key UCM does not hold, or a client certificate that does not allow key transport, is refused (RFC 7030 section 4.4.1).
- Uploads were spooled to the system temp directory, so a restore larger than a small `/tmp` tmpfs (100 MB in the production compose file) failed while the form was read, and a memory-backed `/tmp` held the archive in RAM. Uploads are now spooled under `DATA_DIR/tmp`, falling back to the system temp directory only when that is not writable.
- EST `simplereenroll` and WSTEP renewal: a CSR without SubjectAltName got the renewed certificate a name built from the CN, so the device lost the names it served. The renewed certificate now keeps the SubjectAltName of the one being renewed, or none when it had none (RFC 7030 §4.2.2).
- EST: a CA label named after an operation (`simpleenroll`, `cacerts`...) was accepted and served. Such a label is now refused when saved, and ignored and left out of `GET /api/v2/est/config` when already stored (RFC 7030 §3.2.2).
- SCEP: a RenewalReq signed by a certificate the CA issued was refused unless it carried the current challenge password, so a client that omitted it, as RFC 8894 §2.4 recommends, or sent the original one after a rotation could not renew. A certificate issued through the same endpoint now authenticates the renewal without the challenge.
- SCEP: a challenge password sent in the CSR as a BMPString or UniversalString was read as UTF-8 and refused. Every DirectoryString type is now decoded by its type (RFC 2985 §5.4.1).
- SCEP: GetNextCACert served as the rollover certificate any CA sharing the current CA's display name, even one with another subject and key, or a revoked or offline one. It now serves only a CA with the same parent and subject DN that SCEP can use (software RSA key) and expires later, and answers 404 otherwise.
- In-app help: the SCEP URL was given as `/scep`, which serves the web interface, and HTTPS was said to protect the challenge password. The help now gives `/scep/pkiclient.exe` and the profile URLs, and says the CMS envelope protects the challenge.
- SCEP: a request enveloped with single DES or an unknown cipher or key transport failed as badMessageCheck, and no failure said why. It now fails as badAlg, and every failure carries its reason in failInfoText, the administrator's rejection reason included (RFC 8894 §3.2.1.4, §3.3.2.2).
- SCEP: a request refused by a policy or for its subject or names got that answer before its challenge password, Intune validation or renewal signer was checked, so a wrong password got badRequest instead of badMessageCheck and Intune never heard of the refusal. These checks now come after authentication, and Intune is notified of the failure.
- Certificates: an S/MIME certificate whose CN is dotted like a person's name (`john.doe`) was checked as a DNS name against the CA's name constraints, so a CA limited to its domain refused it on the issue form, Sign CSR, WSTEP, SCEP and approval. Its CN is no longer checked as a DNS name unless the certificate also carries serverAuth.
- ACME client: an order or preflight for a name with an all-digit last label (`host.123`) or an `xn--` label that is no A-label went to the CA, which refuses it. Such names are now refused upfront, by the rule issued certificates follow (RFC 5280 §4.2.1.6).
- SCEP: a POST without `operation` was answered with the capabilities. It is now processed as the PKIOperation it must be (RFC 8894 §4.3).
- SSH: deleting a revoked certificate removed it from the CA's KRL, so servers checking the KRL accepted it again. A revoked certificate now stays, and its deletion is refused with 409, until it expires.
- SSH: any critical option was signed, on host certificates too, so a typo or unknown option produced a certificate sshd rejects. Only force-command, source-address (checked as addresses or CIDR networks), verify-required and `name@domain` options are signed, on user certificates only (PROTOCOL.certkeys).
- TSA: a CA certificate expired or not yet valid still signed timestamps no verifier accepts, and the dashboard showed the TSA online. `/tsa` now answers 503 and the dashboard shows it offline.
- TSA: the token's messageImprint was rebuilt with NULL hash parameters, so a request sent without them got another imprint back. It is now copied from the request as sent (RFC 3161 §2.4.2).
- TSA: rejected requests were never counted, so the failed statistic stayed at 0, and the page header showed no total. Rejections are now audited as `tsa.timestamp_rejected` and counted, and the header shows the total.
- TSA: the README and in-app help promised `openssl ts -verify` and jarsigner with the default CA-certificate signer, which both refuse. The help now says these verifiers need a dedicated signer, and the TSA page warns while the CA certificate signs or the policy OID is still the `1.2.3.4.1` example.
- CRL: two generations running at once, such as a revocation and the scheduler, could sign two different CRLs under the same number, and installations not upgraded through migration 004 lacked the unique index. The number is now allocated under a lock taken before the revocations are read, so a higher number always lists what a lower one did, and the index exists everywhere; migration 134 removes the older duplicates (RFC 5280 §5.2.3).
- CRL: a CA restored on another server, or deleted and imported again, restarted its CRL numbers at 1 below those already published. The highest number of each CA name and key is now kept apart from the CA, carried by backups and never lowered by a restore, and an uploaded external CRL must carry a number above it.
- CRL: after each revocation the delta CRL served still referred to the previous complete CRL until the next scheduled delta, hours later. A delta on the new base is now generated right after every complete CRL.
- CRL: a revocation dated before the complete CRL but recorded after it was on neither that CRL nor its deltas. A delta now lists what its base lacks or lists under another reason (RFC 5280 §5.2.4).
- Certificates: a certificate on hold could not be revoked for good, only released and then revoked, which made it valid in between. It can now be revoked with another reason from the Revoke button, the bulk action, ACME or an approved revocation request, its related certificate with it, the invalidity date defaulting to the start of the hold (RFC 5280 §5.2.4).
- OCSP: the statistics gave the number of cached responses as both the requests and the cache hits, so the hit rate always read 100 %. They now count the requests answered since the service started and those served from the cache.
- OCSP: an answer to a request with a nonce was sent with `Cache-Control: no-cache, no-store`, and the others with a fixed one-hour `Expires` that could outlive nextUpdate. Answers now follow RFC 5019 §6.2: no `no-cache` or `no-store`, `Expires` at nextUpdate, `max-age` never past it, `Last-Modified` and `ETag`.
- OCSP: a POST whose Content-Type was `application/ocsp-request` in another case was answered malformedRequest. Media types are now compared without case (RFC 9110 §8.3.1).
- ACME proxy: an order whose authorization the client deactivated was served valid, with its certificate, once another account's order completed the shared upstream order. It now stays invalid without a certificate, and that certificate is served only to an order that may issue (RFC 8555 §7.5.2).
- ACME server and proxy: a URL or method no ACME route serves, a GET on a POST-only resource included, got a generic 404 without the directory link. It now gets a `malformed` problem document linking the directory, as 405 with `Allow` when another method is served (RFC 8555 §6.3, §7.1).
- ACME proxy: a TXT record whose deferred deletion a restart interrupted stayed published for good when no client read its failed order again. The 15-minute order housekeeping task now deletes it, unless another pending order still needs the value.
- ACME proxy: renewalInfo was computed locally, so a revocation or an incident at the upstream CA never brought renewals forward. The window of the upstream CA is now relayed with its Retry-After when its directory announces renewalInfo, the local one served otherwise (RFC 9773).
- ACME server: renewalInfo read the revocation of one stored row of a certificate, so a revoked imported copy still got the normal window. A revocation recorded on any of its rows now gives a window in the past (RFC 9773).

### Security

- Database: on a PostgreSQL server whose messages are not in English, an error still carried the refused row of a NOT NULL or CHECK violation, or the refused input of a data error, private keys included. The message is now rebuilt from the error's fields whatever the server language, and a data error keeps only its SQLSTATE.
- SSO: with role mapping rules set, a user no rule matched still signed in with the default role, viewer unless changed. Such a user is now refused at every SSO sign-in, with an audit entry; without rules the default role still applies.
- SSO: an OIDC, SAML or LDAP identity whose username, or e-mail local part, matched an existing account signed into it, the local administrator included, and rebound that account to itself. A name or e-mail now matches only an account of the same provider not yet bound to an identity, never by an e-mail the OIDC IdP marks unverified; a local account or one bound to another identity is refused at sign-in, with an audit entry (OpenID Connect Core §5.7).
- SSO: an identity that older releases bound to a local account of the same name kept that binding through Link to SSO, so it opened the account and the real user was refused. Link to SSO and migration 137 now drop it, and the next sign-in binds the account.
- Remote syslog: only seven resource types were forwarded, so audit purges, API keys, roles, settings, policies and SSO login failures never reached the collector, and the ACME box matched almost no ACME event. Every audit event is now forwarded unless its category is unchecked, ACME covers every ACME event, and entries written inside a transaction, the audit purge included, leave once committed.
- Remote syslog: narrowing the forwarded categories or turning forwarding off was recorded under System once the change applied, so the collector never heard of it, and unchecking Users also muted role, password and MFA changes. The change now reaches both the previous and the new collector, and account changes and the System events that touch keys, encryption, restores, the database or update settings are always forwarded.
- Audit log on PostgreSQL: an entry whose User-Agent, resource id list, resource name or username was longer than its column, or held a NUL character, was dropped while the action went through, so a client could hide its own actions behind a long User-Agent. These columns are now TEXT, every field is cut to a bounded length and its NUL characters escaped before it is sealed, and an entry that still cannot be written is logged as an error and sent to syslog.
- Certificate policies: a DNS pattern written `*.company.com`, as the form suggests, covered only that literal name, so approval and the policy's rules skipped `www.company.com`, while `company.com` also caught `evilcompany.com`. Patterns now match by DNS label, ignoring case and a final dot: `*.company.com` covers the names under company.com, `company.com` the domain as well (RFC 4343).
- WSTEP: on the Kerberos binding, a machine template, a "Build subject from Active Directory" template or a request matching no template kept the subject and SAN the request named, and a template keeping them issued the EKUs the request asked for, so any domain account could obtain a server certificate for any name. The subject and SAN now come from Active Directory unless the matched template lets the client supply them, that template issues only its own EKUs, and a machine template refuses user accounts and an AD-derived template refuses computers.
- WSTEP: on the Kerberos binding with the AD Connector enabled, a principal of another realm, one naming no account, or a base DN naming no realm, such as one written with spaces (`DC=corp, DC=example`), skipped the SID lookup, so the certificate was issued without the SID extension (KB5014754). Such a request is now refused, 400 for the principal and 500 for the connector setting, and a spaced base DN is read as written.
- AD Connector: an account name found twice, as on a Global Catalog that also searches child domains, or an Enroll ACL group name shared by several groups, resolved to the first entry, so a computer account named after a child-domain controller got that controller's SID and DNS name. Both are now refused with 500.
- TOTP: a code already accepted was accepted again within its window, at a second login or to disable 2FA. Each code is now accepted once and an older one after it is refused (RFC 6238 §5.2, migration 135).
- Sessions: a login kept the session identifier presented before it, so an identifier planted in a browser became the victim's session. Every login, SSO and LDAP included, now issues a new identifier and drops the old one (RFC 6265 §8.4).
- Sessions: changing or resetting a password, an admin 2FA reset and "revoke all sessions" left the account's other sessions signed in. They now end them; the session the user acted from stays, under a new identifier.
- API keys: a key could create a key that never expires, and regenerating a revoked or expired key brought it back for a year. A key created or regenerated with an API key now expires no later than that key, regenerating keeps the original lifetime, and a dead key answers 409.
- Access log: a password reset token and an OAuth `code` or `state` were written in clear with the request line and the Referer. Their values are now replaced by `[REDACTED]`.
- Login: a locked account answered 429 before its password was checked, an unknown name 401, so the status told which accounts exist. A locked account now gets the same 401 "Invalid credentials" at the password and LDAP doors, and the refusal is audited.
- Dashboard: the Recent Activity feed returned the latest audit entries, other accounts' actions and names typed at a failed login included, to any signed-in account.
- mTLS behind a proxy: a certificate presented by its serial number alone, without `X-SSL-Client-I-DN` or `X-SSL-Client-Cert`, opened the enrolment bearing that serial, even one of another CA. Such a serial now opens only an enrolment that recorded no issuer, and enrolling a presented certificate requires its issuer (RFC 5280 §4.1.2.2).
- EST: a client certificate that another CA of this server had revoked, even as compromised, still authenticated `/simpleenroll` and `/serverkeygen` and obtained certificates for any name. It is now refused once it, or a CA above it, is revoked, or once it has expired, whichever CA of the server issued it, and `/api/v2/mtls/enroll` no longer enrols such a certificate (RFC 7030 §3.3.2, RFC 5280 §6.1.3).
- EST: a CSR whose key was revoked as compromised was certified again. It is now refused with 400, as on the ACME client.
- mTLS: a certificate issued under a sub-CA whose parent was revoked still opened a session and could be enrolled through `/api/v2/mtls/enroll-import`. Both are now refused, as on `/api/v2/mtls/enroll` (RFC 5280 §6.1.3).
- Private keys: no installation method created a master key, so CA, certificate and SSH CA private keys and stored secrets sat unencrypted in the database until encryption was enabled by hand. UCM now creates `/etc/ucm/master.key` (0600) at its first start and encrypts what is already stored, and the Dashboard warns while no key is loaded.
- Private keys: in a container whose `/etc/ucm` is not a volume of its own (anonymous, tmpfs or emptyDir), Settings › Security now refuses to enable encryption (409) rather than write a key the next recreation would lose. Once a master key is created at start, the plaintext key copies under `data/private` are removed.

### Upgrade notes

- SSO: a provider with role mapping rules now refuses the users none of them matches; add a rule for a group every allowed user is in, or remove the rules to fall back to the default role.
- SSO: a local account is no longer merged into an SSO identity of the same name at sign-in; an administrator links it with Link to SSO first. An account also belongs to one provider: a user who signed in through two providers under the same name (LDAP and OIDC, for example) is refused on the second one.
- SSO: an identity whose stable identifier changes is refused instead of being linked again, for example an LDAP entry that moves in a directory without entryUUID or objectGUID, a change of the LDAP unique ID attribute, or a SAML NameID in emailAddress or unspecified format that changes; use Unlink then Link to SSO on the account.
- SSO: an SSO account that a same-named identity of another provider signed into before this release stays bound to that identity, since nothing records the original one; look for sign-ins that rebound a provider in the audit log and use Unlink SSO then Link to SSO on each such account. Local accounts are unbound by migration 137.
- SSO: the users of a provider deleted before this release are not taken back by a new provider; use Unlink then Link to SSO on each account. After this release, a provider created again for the same IdP takes them back.
- Remote syslog: the collector now receives every audit event type, so expect more volume; unchecking a category still stops its own events. Migration 133 turns four `audit_logs` columns into TEXT on PostgreSQL without rewriting the table.
- Remote syslog: the Users box now mutes sign-ins and logouts only, the System box no longer mutes key, encryption, restore, database and update settings changes, and `syslog_config_updated` is recorded with resource type `settings` and the previous configuration in its details; leaving every box unchecked is saved as every box.
- Certificate policies: a `*.x` DNS pattern now applies to the names under x, so requests issued directly until now may wait for approval or meet the policy's rules; an `x` pattern no longer applies to names such as `evilx` or `x.other.org`. A pattern holding a comma or a space, which matched nothing, is now refused when the policy is saved: create one policy per domain.
- WSTEP Kerberos binding: a request naming its own subject under a machine or "Build subject from Active Directory" template, or under no template, now gets the subject from Active Directory, and is refused when the AD Connector cannot resolve the requester. A script that chooses the subject must use a template whose subject the client supplies, which must configure its EKUs, or the Username/Password binding. A user account requesting a Web Server, VPN or OCSP Signing template over Kerberos (certreq from a user session) is now refused, and must use such a template or that binding.
- WSTEP: a certificate 2.251 issued to a request without Extended Key Usage carries the OCSP Signing and serverAuth EKUs of the built-in OCSP Signing template; its renewal is now refused and autoenrollment leaves it in place, so enroll such clients again under another template rather than renewing it.
- Sessions: migration 135 adds `users.totp_last_step` and `users.session_version`; sessions open at the upgrade stay valid. A script that signs in with a TOTP code must not reuse a code within its 30 s step.
- Private keys: an installation that never enabled encryption creates `/etc/ucm/master.key` at its next start (in a container, only when `/etc/ucm` is a named volume or a host directory) and removes the plaintext copies under `data/private`, so back that file up and give any service that reads a copy a deployment target; a container without such a volume gets no key, and enabling encryption there is refused until `/etc/ucm` is mounted; `UCM_AUTO_MASTER_KEY=false`, or disabling encryption in Settings › Security, keeps the previous behaviour. Every start with a key now encrypts the values still stored unencrypted, and a key that does not decrypt the stored ones enters safe mode.
- mTLS behind a proxy: a proxy that forwards the serial number without `X-SSL-Client-I-DN` (nginx `$ssl_client_i_dn`, Apache `SSL_CLIENT_I_DN`) or `X-SSL-Client-Cert` must now forward one of them, or certificate login fails with a warning in the log; the I-DN is read in RFC 4514, RFC 1779, OpenSSL one-line and legacy forms.
- EST: a client that reads the encrypted `serverkeygen` answer must take the key from the RFC 5958 package and verify it with the `EST key generator` certificate the SignedData carries, which chains to the issuing CA from `/cacerts` and is listed, and revoked when needed, with the CA's certificates like a delegated OCSP responder; the next encrypted request then gets a new one. Migration 132 adds the `est_signer_certs` table that names the current one; backups carry the certificate but not that table, so a restored installation issues a new one on first use.
- mTLS: a client whose certificate comes from another CA of the trusted CA's hierarchy, an EST client re-enrolling with a certificate from a sibling CA included, is now refused at the TLS handshake; choose their common parent as trusted CA to keep accepting it.
- EST: `serverkeygen` without `AsymmetricDecryptKeyIdentifier` now returns the key unencrypted, without the Basic password, and over mTLS the key type is chosen as over Basic, ML-DSA under an ML-DSA CA included.
- PostgreSQL: on DEB and RPM the upgrade's pip install pulls psycopg 3, compiled against the system libpq under `UCM_FIPS_BUILD=1` with the build tools it already requires; Docker images need nothing. A `postgresql+psycopg2://` URL keeps working unchanged. psycopg 3 prepares a statement after five executions on a connection, so behind a transaction-mode pooler without prepared statements (older PgBouncer, some managed poolers) set `UCM_PG_PREPARE_THRESHOLD=0`.
- EST: a FortiGate or other client that stops enrolling after the `/csrattrs` change gets the former answer back with `{"csrattrs_legacy_encoding": true}` on `PATCH /api/v2/est/config`.
- EST and mTLS: a device or user that authenticates with a certificate revoked or expired on this server, or issued under a revoked CA, must be given a valid one.
- EST: a client that puts a password in the CSR `challengePassword` keeps enrolling with `{"ignore_challenge_password": true}`.
- EST: a CA label named after an operation no longer shows on the EST page and is dropped on its next save; give its clients a label under another name.
- Certificates and ACME: rename the hosts whose DNS name holds an underscore and shorten any CN over 64 characters before their next renewal, since ACME orders (cert-manager, certbot, lego), initial EST and WSTEP enrollments, Sign CSR requests and server certificates from the issue form carrying them are now refused.
- SCEP and Intune: a profile whose SAN DNS is built from a device name holding spaces, apostrophes or underscores (such as `{{DeviceName}}` on iOS) must use a DNS-safe value before the upgrade, since each enrollment carrying it, Intune renewals included, is now refused with the reason.
- WSTEP: with the AD Connector enabled, users and computers of a trusted realm other than the connector's domain are now refused on the Kerberos binding instead of getting a certificate without SID; they can use the Username/Password binding, or a UCM whose connector points at their own domain.
- AD Connector: name an Enroll ACL group whose cn other groups share by its DN, and move a connector saved on a Global Catalog port (3268, 3269), or with a port in a server name, to 389 or 636 of a domain controller.

## [2.251] - 2026-11-06

### Added

- CAs: Ed25519 and Ed448 keys can be generated for a root, intermediate or external CA, and an EdDSA CA key imported with or after its certificate (`POST /cas/import`, certificate import with its key, `POST /cas/<id>/key`) is accepted instead of a 400 (#436, reported by @Faraphel).
- Certificates: templates and the issue form can add custom X.509 extensions, each an OID, a critical flag and its DER value in hex, and the certificate and CA details list the extensions UCM has no section for, with their raw value (#437, requested by @Faraphel).

### Security

- Database: on PostgreSQL, an error carried the values bound to its statement, private keys included, into the logs despite hidden parameters: in the quoted statement, in the refused row of a NOT NULL or CHECK violation, and in the input a data error quotes. These are now removed from the message; its first line, the other DETAIL lines, HINT and SQLSTATE are kept.
- Revocation: a key revoked as compromised was kept only for a certificate of a CA held here, so a Let's Encrypt certificate revoked as compromised then deleted let the ACME client certify the same key again. Such keys are now kept whatever CA issued the certificate, and refused at the request, the renewal and the finalization (migration 129).
- Key recovery: a request named its certificate by number, and SQLite gives a deleted certificate's number to the next one created, so an approved request could export another certificate's private key, after a replacing restore in particular. Approval and recovery now answer 410 unless the number still names the certificate the request was opened on, and a replacing restore cancels the open requests on the certificates it removes.

### Fixed

- XCEP: an ECDSA template was announced without its key algorithm, so Windows generated an RSA key of the curve's size and the enrolment failed. The template now names its curve (`ECDSA_P256`, `ECDSA_P384`, `ECDSA_P521`) as a signature key.
- WSTEP: two templates sharing an EKU were told apart by their id alone, so a P-384 request was issued under the P-256 template and stamped with its OID. The request key must now fit the template: same curve or ML-DSA set, an RSA key at least as long.
- WSTEP: the CMC envelope Windows signs with an ECDSA key was refused, because CertEnroll names the key type (`id-ecPublicKey`) as its signature algorithm. It is now verified with the digest the envelope declares.
- Database: on PostgreSQL in a schema other than `public`, the integrity check reported 0 tables. It now counts the tables of the schema in use.
- Database migration: to PostgreSQL in a schema other than `public` (a `search_path` in the URL), the sequences of the copied tables were never found, so the migration was refused at its verification. The sequences of the schema in use are now realigned, and the reset the failure message asks for names that schema.
- Database: on PostgreSQL, the database reset waited forever for the transaction of its own request. It now closes that transaction before dropping the tables.
- Renewals: a renewed OCSP responder certificate was signed with the policies' default digest instead of the original's, and a renewal that changed the digest said nothing. Both keep the original's while it is at least the CA key's and the policies allow it, else follow the issuance rule, and log the change (#397).
- XCEP: an ECDSA template outside FIPS mode announced no request hash, and a P-384 or P-521 template asked for its template digest, SHA-256 by default. ECDSA templates are now schema 3 and announce the stronger of the template digest and the one matching their key; RSA templates outside FIPS mode stay schema 2, whose hash MS-XCEP requires to be nil (#397).
- EST and mTLS: server-generated keys were always RSA-2048, so a policy refusing it (CNSA, strict FIPS profile) refused EST `serverkeygen` and user mTLS certificates. The key now takes the issuing CA's strength, in the family of the `serverkeygen` request's key when RSA or EC, else the CA's (a browser-usable type for mTLS), and moves to the closest type the policies allow (#397).
- Issuance: EST, SCEP, WSTEP, Sign CSR, TSA signer and unconfigured ACME orders signed with SHA-256 whatever the CA key, and a P-384 CA's CRLs too. Every path now signs with the bound template's digest, raised to the one matching the CA key (SHA-384 for P-384, SHA-512 for P-521), as a preference that yields to the closest stronger digest the policies allow, or the strongest allowed (#397).
- Docker: the images lacked pyspnego's Kerberos backend, which the DEB and RPM installs can add, so the Kerberos binding of Windows autoenrollment could not work in a container. Both images now ship it, at the pyspnego version the requirements resolve (#435, thanks @JPromi).
- Restore: two DNS providers, ACME CA accounts or webhooks of the same name were merged into one row, and one credential was lost. A clashing row is now restored as `name (2)`, and the restore result lists it; an account is matched by its account URL and a webhook by its URL first.
- DNS providers, ACME CA accounts and webhooks: the API accepted a name already in use. It now answers 409, on creation and on rename.
- ACME client: a renewal imported its certificate into a new row, so the HTTPS binding, deployment bindings and webhooks stayed on the old one, which `revoke_on_renewal` then revoked. The certificate is now renewed in place, keeping its id, and `certificate.renewed` is emitted.
- ACME client: the key of a finalization lived only in memory, so a restart or a failed import after the CA had issued lost the certificate. The key is now stored encrypted on the order before the request, and a status check, a finalization or the next renewal imports the certificate the CA already issued (migration 123).
- ACME client: a manual and a scheduled renewal of one order could run at once and obtain two certificates. Each renewal or finalization now holds a lease on its order, which a stopped process leaves for 10 minutes: a second one gets a 409, and the scheduler skips the order.
- ACME client: after 5 failed scheduled renewals an order was never renewed again, silently. It is now retried once a day, each failure emits the `acme_order.renewal_failed` webhook event, the order list shows the failure count and last error, and the scheduler task reports a warning.
- ACME client: an order whose CA account had been deleted renewed under another account, possibly at another CA. The renewal and the order's other actions now stop with a message saying what to do, and deleting or deactivating an account is refused (409) while issued orders renew through it; each order's automatic renewal can now be turned off from the order list (`PATCH /api/v2/acme/client/orders/<id>`).
- ACME client: a CSR whose key was revoked as compromised was refused only at finalization, after the CA had opened an order and checked the challenges at each renewal. It is now refused with a 409 by the request and before a renewal opens any order.
- ACME client: a failed manual renewal answered a bare 500 and was neither counted nor audited. It now answers 409 or 422 with the reason, counts towards the order's failures and emits `acme_order.renewal_failed`.
- ACME client: an order the CA answered 404 or 410 for was polled until the timeout, up to several minutes per scheduler pass. Polling now stops at once and the order turns invalid with the reason.
- ACME client: a restart during the automatic validation left the order `processing` for good. Such an order now goes back to `pending` with a message, ready for Verify, within about 15 minutes of its last activity (at startup, then by a scheduler task every 15 minutes), so the orders another instance on the same database is validating are left alone.
- ACME client and proxy: removing a DNS-01 TXT record deleted every value of its name, so cleaning up one order could erase the challenge of another order, or of the wildcard and apex sharing the name, still validating. DNS providers now remove only the value of that order; DuckDNS and Hurricane Electric, which hold one value per name, and FreeDNS, whose record list truncates TXT values, keep clearing the name and log a warning, and FreeDNS no longer removes the `_acme-challenge` record of another domain of the account.
- DNS providers: Namecheap found no host in its API's answers, which carry an XML namespace, so publishing a TXT record replaced every record of the zone with it. The hosts and the mail setting (`EmailType`) are now read and written back, and nothing is written when the read fails.
- ACME client: the order list loaded all its pages at once, so a rate limit answering 429 to one of them left the page empty. Pages now load four at a time, one answered 429 is retried after its `Retry-After`, and a page still missing leaves the orders obtained with a notice saying the list is partial.
- FIPS mode: Smart Import and the converter accepted a file holding an Ed25519 or Ed448 key, which the other imports refuse, and every import let through an EdDSA X.509 certificate. They now answer the same FIPS refusal before parsing; an encrypted PKCS#8 key can only be refused once decrypted.
- ACME client: the order list stopped at the 100 newest orders, so an older issued order disappeared from the page. The API now pages (`page`, `per_page`) and the page loads every order.
- ACME client: the TXT records of a DNS-01 order whose automatic validation failed stayed in the zone. They are now removed once the order is invalid or its finalization failed; an order left pending keeps them for Verify.
- ACME client: deleting a certificate after revoking it did not stop its order, and the next pass issued a new one. The order's automatic renewal is now turned off, with a message saying so.
- ACME client: a renewal used a DNS provider that had been disabled, and an order reusing the key of a deleted certificate silently got a new key. Both now stop before the CA with a message.
- ACME client: the help of the renewal threshold did not say that a certificate whose life is shorter than 1.5 times the threshold renews in its last third. It now does.
- ACME client: with `revoke_on_renewal`, a revocation the CA refused or never received was only logged, and a certificate revoked here as compromised was revoked at the CA as superseded. The CA now gets the local reason when it is keyCompromise, affiliationChanged, superseded or cessationOfOperation and none otherwise, and a failed revocation is retried by the renewal task until the certificate expires, emitting `acme_order.revocation_failed`.
- Revocation: a key revoked as compromised was forgotten once its certificate was deleted, so the ACME client could certify it again. The revocation record, written when the issuing CA is held here, now keeps the key's SHA-256 (migration 128).
- Restore: a membership, deployment binding, CRL binding, template pin or role permission was matched by the source's row numbers first, and could overwrite another row here. Rows are now matched by what they name; an archive records the database it comes from, and its numbers count only there and only when they still name the same rows.
- Restore: a replacing restore failed on PostgreSQL as soon as a CRL, a cached OCSP response, a session or an ACME client order pointed at a row it removed, and left such rows pointing at nothing on SQLite. Both engines now clear regenerable rows and queues, detach or drop history as deleting the row does, empty the optional links the schema does not enforce, and refuse any other link with the row named.
- Restore: a replacing restore wrote the archive before removing what it does not carry, so a SCEP slug or a name still held by a removed row failed with a bare 500. Removals now come first, a homonym replacing the row here keeps its name unless a kept row still points at that row, in which case it is restored as `name (2)`, and a remaining database conflict names the table and the row.
- Restore: an archive over 50 MB was refused with a 413 although it had been created without a word. The restore upload now accepts and reads up to `BACKUP_MAX_UPLOAD_MB` (512 by default), refusals name the setting, and creating an archive a restore would not read warns.
- Restore: an archive older than 2.230 holding an API key or an ACME domain was refused whole, its nested group members went to whichever account held the source's number, and its nested WebAuthn keys were ignored. A row whose required link is a bare number, nested members included, is now left out and listed, and the WebAuthn keys come back.
- Restore: a hybrid certificate pair came back with the source's number for its partner, which on another installation named another certificate or none. The partner, and a SCEP request's profile, are now found by name; for any link an older archive carries as a bare number, a row here keeps its own link unless the archive records none or the restore removes the target, and a new row is restored without it, with a warning in the result.
- Restore: an HSM field an older archive holds under another installation's key was dropped with a log line that did not name the provider. The log and the restore result now name the provider and the field.
- Backups: ACME client orders, approval requests and key recovery requests were in no archive, so a restore lost the renewal schedule and every pending request. They are now carried, an order with its pending key and its renewal link, and a recovery request follows its certificate's refid and is cancelled when that certificate is not there.
- Restore: settings naming a row by its number (the SCEP and ACME issuing CAs, the ACME public TLS certificate and proxy account, OCSP responders, SCEP challenges, SCTs, cross-certificate URLs) kept the source's number, so SCEP or ACME could sign with another CA. The archive now names those rows, the restore renumbers the settings, and one whose row is not there is emptied or left out with a warning. A replacing restore also drops the settings of the rows it removes, which SQLite would have handed to the archived row taking their number.
- Restore: a failed restore left on disk the certificate and plaintext key files of the authorities and certificates it had rolled back, and a replacement left those of the rows it removed. Files are now written, and those of removed rows deleted, only with the commit.
- Restore: a client certificate was found again by its serial number, unique only per issuer, so the same certificate could come back twice and another one with that serial be overwritten. It is now found by its fingerprint, as the archive identifies it.
- Restore: ACME accounts and EAB credentials came back dated from the restore, and webhooks without their authentication token. Both now come back as archived.
- Restore: a value longer than its column failed on PostgreSQL with a bare 500. It is now refused with a 400 naming the table, the row and the column.
- Backups: a manual backup could read the database while a restore was committing and archive half of each. Backups and restores now share one lock: a restore is refused (409) while a backup runs, and a manual backup waits for a restore.
- Restore: an archive older than migrations 101 to 105 put back what they had cleaned (legacy EAB keys, dead and `ldap_*` settings, SAML providers signing requests, group permissions stored as text). Those repairs are now replayed on the rows the restore writes.
- CAs and certificates: deleting a CA left its SCEP challenge and OCSP responder settings, and deleting a certificate its SCTs, which SQLite could hand to the next row given that number. They now go with the row.
- Database migration: a role inheriting from a role created after it made the copy to PostgreSQL fail when the database role cannot disable foreign keys. A link to a row of the same table is now written once the whole table is in.
- mTLS: a client certificate could not be enrolled, imported or assigned when an enrolled certificate of another CA had the same serial number, legitimate in X.509. An enrolment is now identified by its issuer and serial, at login and by a restore too (migration 130).
- Backups: a webhook's authentication token was archived twice, in the clear and encrypted under the source's key, which no other installation can read. The archive now carries it in the clear only, and a restore ignores the encrypted copy of an older archive.
- Restore: rows sharing an identity the database does not keep unique, such as two revocation records of one serial, were matched to the archive at random, and a replacing restore silently kept the extra ones. Archived rows now go to them by rank, oldest first, a row without a complete identity is matched to none (the dedicated restorers still match one with any part of it set), a replacement removes those the archive does not carry and lists them in the result's warnings, and client certificates, discovered certificates and SCEP requests are identified by issuer and serial, endpoint, and transaction and CA.
- DNS providers: Constellix called v1 record paths on the v4 API and added a second record for a name already holding a TXT value. It now uses the documented v4 records endpoint, reads every page, waits for an accepted creation to be listed, and adds or removes a value inside the name's single record, keeping disabled values disabled.
- DNS providers: Checkdomain deleted TXT records through an endpoint the API does not have, by a record id it does not return, and read only the first page of domains and records. A value is now removed by replacing the zone's records without it, as the API documents, after reading every page; only the SOA, the apex NS and the generated `www` copies are left out.
- DNS providers: Core Networks called zone and deletion endpoints the API does not have, logged in with a form instead of JSON and ignored a failed commit, so cleanup reported success with the record still published. It now uses the documented `/dnszones` endpoints, deletes one value through `records/delete` and fails when the commit fails.
- DNS providers: Hostinger called an API host and record endpoints that do not exist. It now uses the documented `/api/dns/v1/zones` endpoints, appending a value on creation and rewriting the name's other TXT values, disabled ones included, on deletion.
- DNS providers: Epik sent records in a shape the API rejects, read the listing with field names it does not use and deleted through a path it does not have, so no TXT record was ever removed. It now follows the documented v2 host-records calls and sends the key in the `Authorization` header instead of the deprecated `SIGNATURE` query parameter.
- DNS providers: Mythic Beasts reported a TXT value deleted when the API had removed nothing, as when the zone stores it in another form. It now deletes the value as the API lists it and fails when no record was removed.
- DNS providers: RcodeZero used the deprecated v1 API with upper-case change types and plain-string records, sent `ADD` on a name already holding a TXT value, and took a refusal answered with HTTP 200 for success. It now follows the v2 API, writes the whole rrset when adding a second value, and fails on `status: failed`.
- DNS providers: Vultr read only the first page of domains and records, so a zone or a TXT value past it was never found. It now follows the `meta.links.next` cursor through every page.
- DNS providers: Vercel read the first page of a zone's records only and reported success when a deletion failed. It now reads every page of the documented v5 listing, fails when the API refuses the deletion, and takes an optional team ID for domains owned by a team.
- DNS providers: Google Cloud DNS took a failed read of the TXT records for an absent record, so a cleanup reported success with the value still published, and it read only the first page of managed zones. A failed read now fails, and every page of zones is read.
- DNS providers: Porkbun reported a TXT record deleted when the listing or the deletion failed, and sent the TTL as text where the API takes an integer. Both failures now fail the cleanup, and the API's warnings, such as a domain not delegated to Porkbun, are logged.
- DNS providers: Hurricane Electric reported a TXT record cleared whatever the update endpoint answered, `badauth` included. A clear the endpoint does not confirm now fails.
- DNS providers: FreeDNS reported a TXT record created or deleted without checking the outcome, and took an unreadable record list for an absent record. A record missing after creation, still listed after deletion, or a list it cannot read now fails.
- ACME client, renewals and proxy: a DNS-01 TXT cleanup the provider refused left nothing in the logs. It is now logged as a warning with the provider's answer, as is a failed record listing.
- Database: a gunicorn worker dropped the inherited connections of the default database engine only. It now drops those of every engine.
- Scheduler: under gunicorn the scheduled tasks ran in the master, so a worker forked while a task held a database connection shared it with the master. They now run in a dedicated scheduler process that the master starts, restarts within seconds after a crash or a reload, and stops with it, so a long task delays neither requests nor workers.
- Syslog: the TCP connection opened by the gunicorn master was inherited by its workers, so the frames of several processes could interleave on one stream. Each worker now opens its own connection, leaving the master's open.
- PKCS#11: a gunicorn worker went on using the library its master had initialized, a state Cryptoki leaves undefined after fork: a module that resets itself in the child, such as SoftHSM with `library.reset_on_fork`, refused every operation. Each process now initializes the library itself, and keeps the inherited state only when the module refuses a second initialization.

### Upgrade notes

- Algorithms (#397): EST `serverkeygen` and mTLS no longer give RSA-2048 under an EC, RSA-3072 or ML-DSA CA; ACME orders without a digest, EST, SCEP, WSTEP, Sign CSR, the issue form and CRLs sign with SHA-384 or SHA-512 under a P-384 or P-521 CA, and renewals raise SHA-256 originals there; CRLs already issued are unchanged, only the next one follows the new default. A template whose digest a policy forbids no longer fails issuance or approval with a 400: the signature yields to the policy, with a notice. Under an RSA CA, an EC `serverkeygen` request now gets P-256, not RSA-2048.
- XCEP: ECDSA templates are announced as schema 3 with a request hash.
- Revocation: migration 129 adds the `compromised_keys` table and fills it from the certificates revoked as compromised and from the revocation records holding such a key's digest. A replacing restore adds the archived keys and never removes one known here.
- Revocation records written before migration 128 carry no key digest: they learn it when their certificate is deleted, and until then the certificate row itself answers.
- ACME client: the renewal task now removes the orders left `pending` for more than 7 days whose order at the CA has expired or whose expiry is unknown, with their TXT records, and audits each removal.
- DNS providers, ACME CA accounts and webhooks: the upgrade renames duplicate names to `name (2)`, `name (3)`, oldest first, then makes the name unique (migration 124).
- ACME client: a renewal now keeps the certificate's id and refid, and `/renew` and the renewal logs no longer announce a new certificate id. Certificates that past renewals imported as new rows stay in the inventory: archive or delete them by hand.
- Backups: archives now carry ACME client orders, approval requests and key recovery requests, and the duplicate orders migration 121 removes are removed again from the orders a restore writes. An archive written before this version leaves the rows here as they are.
- Restore: an order renewed or being finalized here since the archive was taken is kept by a merge, with its certificate, pending key and owed revocations. A replacement puts the archived order and certificate back, and its result names the serial of the certificate given up, still valid at the CA, and warns that the restored one may have been revoked there.
- Restore: an archive written before this version carries those settings as bare numbers. Restored on another installation they are emptied or left out, and must be chosen again; on the installation that wrote it, a number is kept while it still names one of the archived rows.
- ACME client: orders stopped by the old limit of 5 failed renewals resume at one attempt a day, and orders with no failure count recorded, which were skipped, are renewed again. Turn off the automatic renewal of an order you no longer want renewed, or delete it.
- Restore: a replacing restore now removes the CRLs, cached OCSP responses, sessions, in-flight ACME server orders, approval requests (from an archive without them), Microsoft CA requests, SAML replay entries and webhook or deployment deliveries (history included) that point at a removed row, detaches ACME client orders, SCEP requests, discovery results and revocation records from it, and cancels the key recovery requests still open on a removed certificate. The restore message and its audit entry list them.
- Restore: `BACKUP_MAX_UPLOAD_MB` (default 512) is the restore upload's own ceiling, the decompressed content may be four times that, and the archive may hold one JSON object per 100 bytes of it; a reverse proxy in front of UCM keeps its own body limit. A restore holds the archive in memory, with a peak of several times its size.
- Templates: the upgrade adds the `custom_extensions` column, empty for every existing template (migration 127).
- mTLS: migration 130 makes client certificate enrolments unique per issuer and serial instead of serial alone, first filling a missing issuer from the stored certificate.
- Scheduler: the scheduled tasks now run in a process of their own (`scheduler_main`), which adds about 150 MB of memory (proportional set size at rest); the 1 GiB limit of the Helm chart and the 2 GiB of `docker-compose.yml` leave room for it, and the chart's memory request rises from 256Mi to 512Mi. A reload restarts that process, and its tasks run again from the next pass after the usual 30-second grace, as after a service restart. "Run now" asks that process and waits up to 30 seconds for the result.

## [2.249] - 2026-11-05

### Security

- SSH: a requester could set any key ID, which sshd logs as the certificate holder's identity. Each SSH CA now names its certificates `principals@CA name` and refuses another key ID unless **Let requesters set the key ID** (`allow_custom_key_id`) is ticked (#432, reported by @danielrona). A principal can no longer contain a comma, which would read as two in that name.

### Fixed

- ACME client: the ARI identifier of a certificate dropped the leading zero of a serial whose first bit is set (RFC 9773 §4.1), so renewal windows and `replaces` went wrong for such serials. It now follows the RFC, and `replaces` is dropped on any refusal but a rate limit.
- ACME client: a first name over 64 characters failed at finalization, once the challenges had passed. The name now goes in the SAN alone, marked critical.
- ACME client: a renewal waited a fixed 20 seconds for validation and finalization gave up after 30. Both now poll to the CA's configured timeout and honour `Retry-After`.
- ACME client: a renewal with `key_source=reuse` certified again a key revoked as compromised, on its own certificate or an earlier one holding it. It now generates a new key, and an order with an external CSR holding such a key is refused.
- ACME client: a threshold above two thirds of the certificate's life renewed it far too often. It now renews in the last third, and a renewal no longer asks for an email an existing account does not need.
- Backups: an HSM provider's PIN or token left in the archive under the source's database key, and read back empty on another installation. The archive now holds it in clear, under its password; a value only another key opens is dropped on restore, with a log entry asking to enter it again.
- HSM: generating a key under a name OpenBao or Azure Key Vault already held adopted that name, whatever the requested algorithm, and deleting it then destroyed the key of a live CA. The API now answers 409; bring an existing key in with a sync.
- HSM: two generations at once under one name could both find it free, and a key whose row could not be stored stayed in the HSM. Generations now take turns per provider (409 after 60 s), and such a key is removed unless a row holds its name.
- Database errors quoted bound values in logs and API messages, an unencrypted private key included. They are now hidden, except what PostgreSQL itself quotes in a DETAIL line: a duplicate key in full, or each column of a refused row up to 64 bytes.
- ACME client: every successful renewal left a second order on the schedule, so the orders doubled at each cycle. The renewed order now absorbs the one that fetched its certificate, and the upgrade removes the existing leftovers.
- ACME client: a failed renewal left the order it had opened behind, one row per attempt, and an order the CA had declared invalid still went to finalization, which hid the CA's reason. The order is now removed unless the CA may still complete it, and a scheduled renewal records the reason on the renewed order.
- ACME client: a status check replaced `issued` with the CA's `valid`, which took the order out of automatic renewal. An issued order now stays issued, and the upgrade puts back those still holding a valid certificate that no newer order replaced, proxy orders excepted.
- ACME client: a finalization that failed on a database error, a refused import or a download the CA refused did not record the error on the order. It now does, without the SQL text and keeping a status the CA reported as valid, so the order can still be renewed.
- HSM: a CA whose creation failed after its key was generated left that key in the HSM and in the key list. It is now removed, where the provider allows it.
- HSM: `extractable` sent as text, such as `"false"`, generated an exportable key. The API now answers 400.
- XCEP: a CA with no template to announce sent empty policy and OID collections, which Windows clients refuse with `WS_E_INVALID_FORMAT`. Both are now nil, and the client sees a policy server with no templates.
- Templates: a switch sent as text, such as `"autoenroll_enabled": "false"`, was stored as on, and a bad `is_active` failed a whole import. The API now answers 400, and an import skips only that template, with the reason.
- Restore: text in a boolean column, such as `"is_active": "false"`, turned the setting on. The archive is now refused.
- ACME profiles: renaming a profile bound to a disabled template was refused as a new binding. A rename now keeps the binding, and a second profile on that template is still refused.
- Public endpoints: with the HTTP protocol port set to 0 and a Protocol Base URL without a port, CRL, OCSP and AIA URLs were issued as `http://host:0/...`. They now use port 80, the preflight check probes it, and the upgrade corrects the URLs stored on each CA (discussion #433, reported by @avdpas, thanks @Hemsby).
- Google Cloud KMS: the notice for ML-DSA keys now says that KMS signs at most 64 KiB, which rules out a larger CRL.

### Changed

- Certificates: `serial_number` and `caref` are indexed, so renewal, revocation and protocol lookups no longer scan the table (migration 120).

### Upgrade notes

- ACME client: the upgrade removes each order a past renewal left behind, recognised by holding the certificate and order URL of an older order. It also puts orders back on the renewal schedule if a status check had taken them off, so a certificate you had stopped relying on can renew: delete its order if you do not want that.
- ACME client: two orders for the same names that have already renewed apart cannot be told from two wanted orders, so both keep renewing: delete the one you do not want.
- Templates: the API and import accept only true or false for `is_active`, `enforce_san_types`, `ad_derived_subject` and `autoenroll_enabled`; 0 and 1 are refused.
- Public endpoints: certificates issued before this update keep a `:0` in their CRL, OCSP and AIA URLs: reissue them.
- SSH: the option is off for every CA, existing ones included. A client that sends `key_id` gets a 400 until the option is ticked on its CA; sending the CA's own `principals@CA name` is still accepted.

## [2.248] - 2026-11-01

### Added

- Keys: ML-DSA-44, ML-DSA-65 and ML-DSA-87 (FIPS 204) are recognised by policies, CSR parsing and key labels when the linked OpenSSL provides them (3.5 or later). They are refused in FIPS mode.

- ML-DSA keys can be generated for CAs, certificates, CSRs and templates, and a renewed ML-DSA key keeps its level. Their certificates carry signature-only key usage (RFC 9881): a bit a template or CSR asked for is removed with a notice, and a digest asked for an ML-DSA signer is ignored with a notice.

- ML-DSA authorities sign their CRLs and OCSP responses without a digest, under the OID of their own level, and OpenSSL 3.5 verifies them, delegated responders across RSA and ML-DSA included.

- Policies, compliance profiles and both preflights recognise an ML-DSA signer as the `ml_dsa` scheme, so `allowed_signature_schemes` and `pq_standalone` apply to what an ML-DSA authority signs. An ML-DSA key scores like the classical curve of its NIST category.

- Post-quantum certificates, CAs and CSRs (ML-DSA, SLH-DSA) are shown under their own name with their security level and a Post-quantum badge, in the API, the trust store, the mTLS list and compliance grading. A key the API does not name is no longer displayed as RSA.

- Certificate chains, issuer lookups, smart import and delegated OCSP responders verify ML-DSA signatures. An unverifiable self-issued certificate whose key identifiers point at another key is no longer taken for a root.

- ML-DSA private keys written by OpenSSL in its default seed-and-expanded layout import, read from their seed after a consistency check. A key without its seed, or one whose two halves disagree, is refused with a message that says what to do.

- PKCS#12, PFX and JKS exports of an ML-DSA key answer 400 with the reason `unsupported_for_key_algorithm` instead of a 500, and the export dialog greys these formats out. P7B bundles are built in-process instead of by the openssl command.

- The Create CA, Issue Certificate, Generate CSR and template forms offer ML-DSA-44, ML-DSA-65 and ML-DSA-87, and Create CA hides the signature hash when the key that signs takes none. These keys are not offered in FIPS mode or on an HSM.

- Hybrid certificate pairs (RFC 9763): the Issue Certificate form and `POST /api/v2/certificates` with `hybrid: {classical, pq}` issue a classical certificate and an ML-DSA one whose relatedCertificate extension names it. The pair is shown linked, revokes together and renews together when the server holds both keys, unless the operator unticks the box, and exports as one `hybrid-bundle` ZIP.

- A CSR carrying a relatedCertRequest (RFC 9763) signed by the key of a certificate held here is checked before signing on Sign CSR, ACME, EST and WSTEP, and the new certificate is linked to it; `POST /api/v2/csrs` builds one with `related_to`, which needs `read:private_keys` and is audited. A request is bound to the first key it is presented with, and A's chain is checked as RFC 5280 asks. A newer certificate naming the same A takes over the pair, and ACME revocation revokes only the certificate presented. Such a pair satisfies the `pq_standalone` rule of compliance profiles.

- ACME: the local server finalizes ML-DSA CSRs, and the ACME client orders ML-DSA-44, ML-DSA-65 and ML-DSA-87 certificate keys outside FIPS mode. A default key type the client cannot generate now fails the order instead of falling back to RSA-2048.

- EST, SCEP and WSTEP enrol ML-DSA keys: SCEP verifies ML-DSA CMS signers as RFC 9882 sets out, and XCEP announces ML-DSA templates in policy schema 3 with the software KSP and a SHA-512 request hash, which Windows Server 2025 follows to enrol them. EST /serverkeygen still generates RSA-2048 and ignores the request key, ML-DSA included (RFC 7030).

- TSA: a timestamp signer can be ML-DSA-65 or ML-DSA-87 (RFC 9882), issued from the TSA page or as an ML-DSA CA signing directly.

- HSM: ML-DSA-44, ML-DSA-65 and ML-DSA-87 keys can be generated on PKCS#11 3.2 tokens, OpenBao Transit and Google Cloud KMS, and a CA on such a key signs certificates, CRLs and OCSP responses. Google Cloud KMS support follows the KMS API but is not yet tested against the service, and the forms say so; Azure Key Vault and AWS CloudHSM refuse ML-DSA with the reason.

- Compliance profiles: ANSSI, BSI and EU ACM accept ML-DSA-65 and ML-DSA-87 as the post-quantum member of a hybrid pair, never alone.

- The effective policy endpoint reports `ml_dsa`, and key type forms, the ACME client's included, offer ML-DSA only on a build that has it and outside FIPS mode. The FIPS preflight reports ML-DSA CAs under a new `ca.unapproved_algorithm` check and lists ACME client orders whose CSR key FIPS does not approve.

- The "Certificates Only" API key scope now covers SSH certificates (`read:ssh`, `write:ssh`) and reads SSH CAs (thanks @danielrona).

- CAs: "Hide from issuance" in the CA details keeps a CA, a root typically, out of the CA lists of Issue Certificate, Sign CSR, bulk CSR signing, user mTLS certificates and the TSA signing certificate; a link under those lists shows it again (#430).

- Templates: a template, a system one included, can be deactivated from its details; the Issue Certificate form and Windows autoenrollment no longer offer it, and a CA left with no active template, its pinned ones all deactivated included, offers none. A system template still cannot be edited: duplicate it to change it.

### Changed

- CRL settings: the CRL digest of an Ed25519, Ed448 or ML-DSA authority is reported as empty and setting one answers 400; the CRL page only offers to clear one saved before.

- Issuance: an unknown `keyAlgo` on `POST /api/v2/cas`, or an unknown key type on a certificate, CSR or template, now answers 400 instead of falling back to RSA-2048. SLH-DSA CSRs are refused as not signable by this instance.

- SSH CA routes now require the new `read:ssh_cas`, `write:ssh_cas` and `delete:ssh_cas` scopes, so `write:ssh` no longer creates or edits SSH CAs. Upgrade note: roles, groups and API keys holding an SSH scope receive the matching `ssh_cas` scope on upgrade and when an older backup is restored.

- FIPS mode: the ACME client, EST, SCEP and WSTEP refuse a CSR key FIPS does not approve (RSA under 2048 bits, Brainpool, EdDSA, ML-DSA, SLH-DSA) with a message that names FIPS, before checking the CSR signature.

### Fixed

- OCSP: a CA whose certificate carries a compressed EC point is found by its issuerKeyHash instead of answering unauthorized, and the responder ID hashes the key as the certificate encodes it. A multi-certificate request signed by an ML-DSA responder no longer fails.

- CSRs: re-keying or cloning a CSR turned an EC P-384 or ML-DSA request into RSA-2048 or P-256; the request now keeps its key type.

- ACME accounts: the account detail named every key RSA-2048; the list and detail now return the key the account's JWK holds.

- Generated CSRs: an Ed25519 or Ed448 key was signed with the requested SHA-2 digest and failed; keys whose scheme takes no digest are now signed without one.

- CA details and renewal with a new key: an algorithm without a size or curve no longer falls back to the first algorithm of its family.

- Smart import: an encrypted private key was kept in its encrypted form and silently dropped on import; the decrypted key is now matched and stored. A wrong key password now stops the import with its reason instead of importing the certificate alone, and a key given with a password it does not need is read.

- Key uploads, the key matcher and the converter: a malformed key now answers 400 with its reason instead of a generic error, or of a 200 that returned the certificate alone.

- Generate CSR now offers RSA-3072, and re-keying an RSA-3072 request keeps that size. Create CA's "Use existing key" lists only the HSM keys the policies, the compliance profile and FIPS mode allow.

- ACME client settings now flag a saved certificate key type this server no longer offers, instead of showing an empty field.

- Template preview: an RSA-2048 template was shown as "RSA-2048 256-bit"; it now shows the key's name.

- ACME DNS-01 with GoDaddy: TXT records were written with a PATCH the API does not offer, and removed with an empty PUT it refuses. The values of a name are now read, merged and written back with PUT, and cleanup uses DELETE.

- ACME DNS-01 with deSEC: a new TXT record used a 300 s TTL, below the 3600 s minimum deSEC sets on each domain, and was refused. The domain's minimum TTL is now applied, and apex records are cleaned up.

- ACME DNS-01: the ACME client, renewals and every cleanup now take the per-name lock the proxy uses, so two writers of one `_acme-challenge` name no longer drop each other's value.

- ACME DNS-01 with PowerDNS: a value already present but disabled was added a second time, which PowerDNS refuses; it is now re-enabled. With Route 53, an alias or routing-policy TXT record is no longer overwritten or deleted, and the existing set is found whatever the case of the name.

- CAs: when the hourly check merged two records of one CA, the SCEP, EST, XCEP, WSTEP, TSA, mTLS and ACME settings that named the removed record kept pointing at it. They now follow the kept record, with the SCEP challenge and the CRL and OCSP publication flags, and the removed record's URLs resolve to it; EST labels also follow a duplicate converted into a cross-certificate.

- SCEP: an EC or other non-RSA CA was accepted as the default CA and on a profile, although SCEP clients encrypt their request to an RSA key, so every enrolment failed. It is now refused and left out of the pickers; one already saved is reported as not usable on the dashboard, and the SCEP endpoint says why.

- Settings: the mTLS trusted CA picker hid CAs without a key, although the trusted CA is the anchor of client certificates; it now lists every CA whose certificate is not revoked, keyless or offline included, and keeps the saved one. The ACME domain form no longer puts a space between two Japanese or Chinese sentences.

- API: an HTTP error without a dedicated handler, such as the login attempt limit or a request whose body is not JSON, answered 500 with a stack trace in the log; it now keeps its own status (429, 415...) and headers. A POST to `/api/v2/auth/methods` answers like the GET, whatever its body.
- Behind a reverse proxy that sent `Connection: upgrade` on every request, a request with a body, such as the login, hung until the proxy timed out: the server took it for a WebSocket handshake. Only a request with `Upgrade: websocket` is now treated as one.

- ACME server: revoking a certificate with its own key, when that key cannot sign a request (EdDSA, Brainpool, ML-DSA), answered a bare 403; the answer now says to revoke with the ordering account.

- Certificates issued through ACME, SCEP, EST, WSTEP and Microsoft CA connections, or renewed, were stored without their key identifiers, or in lower case, so ACME renewalInfo answered 404 and the issuing CA was not found by them; they are now recorded with the certificate.

- Import: a certificate or CA with an encrypted private key and a wrong or missing password, or with a key that could not be read, was imported without its key; the import now answers 400 with the reason. Key uploads say whether a password is missing or wrong, and smart import tries every per-file password the form sends instead of ignoring them. Smart import also ignored the objects left unselected and the Import keys option, and now offers Import CSRs.

- WSTEP: renewing a certificate from Windows (`certreq ... Renew`) was refused for lack of a WS-Security header; Windows authenticates with the certificate being renewed as TLS client certificate, which is now accepted when it signed the request, is current and was issued by the WSTEP CA. It needs mTLS enabled with that CA, or one of its ancestors, trusted.

- WSTEP: a renewal could move to another template and add its Extended Key Usages; it now keeps the template of the certificate it renews with that template's EKUs, and a renewal wrapped in PKCS#7 with a new key has to prove possession of it.

- EST, SCEP and WSTEP: two renewals of one certificate sent at the same time, or two pending SCEP renewals approved in turn, could both be issued; the second is now refused as superseded, and a SCEP renewal approved after the certificate was revoked is refused. WSTEP renewals of a certificate the CA issued, refused ones included, are audited with the old and new serial numbers.

- WSTEP: a request matched to a template by its EKUs could be issued with a key of another kind than the template's; it is now refused with the template's key type.

- HSM: AWS CloudHSM providers accepted Brainpool keys the module cannot generate and failed with a 500; they now answer 400 with the reason. OpenBao no longer signs with a key type it cannot name, and a Google Cloud KMS key version without a digest is refused instead of signed with SHA-256.

- CSRs: re-keying a Brainpool or ML-DSA CSR in FIPS mode sent a key type the server refuses; the form now falls back to the first key type it offers.

- Certificates: a direct `/certificates/{id}` link closed its detail window at once when "Close on navigate" was on.

- Certificates: the row actions of the certificate list (export, rename, renew, revoke, delete) had disappeared, which left renaming unreachable; they are back with the detail view's permissions and revocation dialog, and renaming is also offered in the detail views.

- WebSocket: SSH certificate events reached every holder of `read:certificates`; they now reach holders of `read:ssh` only.

### Security

- dnspython 2.9.1 (CVE-2026-114605): a DNS message with a long chain of compression pointers, sent to the RFC 2136 listener or returned by a resolver, could hold a CPU. The listener reads compressed names the same way under the new version.

- ACME server: `revoke-cert` signed with a certificate's own key found the stored certificate by serial only, so a self-signed certificate forged with the serial of an issued one revoked it. Revocation now acts only on the stored certificate, byte for byte.

- Smart import and the format converter: an encrypted key or PKCS#12 file, including a key sealed in an inner encrypted layer, could ask for any number of key-derivation iterations. Costs above 2 million PBKDF2 or PKCS#12 MAC iterations, or scrypt above N=2^20, are now refused without being run, and a request makes at most 64 password attempts. Certificate and CA import, key uploads, the decoder, the key matcher and offline CA restore apply the same limits.

## [2.247] - 2026-10-30

### Added

- HSM: a connection test records what a PKCS#11 module reports (library, manufacturer, library and firmware versions), shown on the provider's page. In FIPS mode a new SoftHSM provider is refused, since SoftHSM is not a validated module; `UCM_FIPS_ALLOW_SOFTHSM=1` allows one for tests.

- Users: an administrator lists another user's API keys in their details and revokes a leaked or unused one, which stops working at once; a revoked or expired key can then be deleted. Each action is audited.

- CAs: a CA can carry cross-certificates (same subject and key, another issuer) beside its own certificate: attach one, serve it in the default chain, export it, or cross-sign a held CA's key with another from the CA details; revoking one at its issuer is done through the API. Its expiry raises the usual alerts and its revocation follows the approval policies (#400).

- Chains: exports, deployments, TLS, PKCS#12, ACME, WSTEP and TSA use one chain builder that follows the served cross-certificate; `chain_variant` (`auto`, `primary`, `cross:<id>`) picks another chain on CA and certificate exports and on a deploy binding, and EST `/cacerts` adds the served cross-certificates (#400).

- ACME: the server offers the other chains of an order as RFC 8555 §7.4.2 alternates for `certbot --preferred-chain`. AIA serves `/ca/{ref}.p7c` and `/ca/{ref}/cross/{id}.cer`, and `.cer` and `.pem` follow the served cross-certificate (#400).

- Import: a certificate that re-certifies a held CA's key is attached as a cross-certificate on a self-signed root, and on an intermediate after the **Attach as cross certificate** choice (`cross_mode`). Smart Import attaches one next to a held root and reports `cross_certificate_attached` (#400).

- CAs: a CA's details list the certificates and deploy bindings that still chain to it, directly or through a cross-certificate, to show when an old root can be retired; `GET /api/v2/cas/{id}/chain-usage` (#400).

- CAs: the chain repair bar lists records damaged before cross-certificates were modelled, with **Convert to cross-certificate** and **Restore as primary**; nothing is changed without a click (#400).

### Fixed

- Import: a CA certificate re-issued by another CA over the same key overwrote the self-signed root and re-parented it. An intermediate in that case now answers 409 `cross_certificate_detected`, and so does installing it after **Renew via CSR**, with **Attach as cross certificate** and **Replace** offered; a root rollover under the same issuer name still replaces the certificate (#400).
- Smart Import: a cross-certificate in a bundle replaced the self-signed root or was dropped under a generic duplicate warning depending on file order. The root is kept and the result reports `cross_certificate_attached` or `cross_certificate_skipped` (#400).
- CAs: the hourly chain repair deleted a self-signed root when a second record shared its key. It now merges only identical certificates and reports the rest (#400).
- ACME client: `preferred_chain` matched the subject or issuer of the last certificate and preferred an alternate, so a cross-certificate could win a request for the other root. It now follows certbot: the issuer CN of the topmost certificate, default chain first (#400).
- OCSP, mTLS and renewal resolved a CA through whichever record shared its key, so a cross-certificate could stand in for the self-signed root. They now prefer the self-signed record (#400).
- DEB and RPM: an upgrade stopped UCM while it rebuilt the Python environment, about five minutes with `UCM_FIPS_BUILD=1`. The new environment is now built next to the running one, and the service stops only to switch to it.
- UI: 17 badges asked for a size that does not exist and rendered without padding, and a few for a colour that does not exist (About, SSO tests, Smart Import, failed webhook deliveries, ACME order status). They now use defined ones, and a test refuses an unknown size or colour.
- UI: a stat card clicked to filter a list (Certificates, SSH and user certificates, Policies, Discovery, Approvals) showed no active state on desktop, so nothing said which filters were on. Active cards are outlined again.
- CSRs: the Pending and History tabs showed at most 20 requests and every count stopped at 20; both lists now page, search and sort on the server, and History also searches by signing CA (#424, thanks @clinde04).
- ACME client: an order for a domain and its wildcard kept only one of its two authorizations, which both name the base domain, so it never completed. Each now gets its own TXT value and challenge.
- ACME DNS-01: the Route 53, Azure, Gandi, deSEC, PowerDNS and NS1 providers replaced the TXT record with the new value, or refused it, so a domain and its wildcard could not both validate; they now add it to the existing values (Route 53 now needs `route53:ListResourceRecordSets`, which cleanup already used). DuckDNS, Hurricane Electric and the FreeDNS provider still keep one TXT value per name.
- ACME DNS-01: the Hetzner provider added a TXT value to an existing record with a PATCH the Hetzner Cloud API does not offer, so a domain with its wildcard, or a retry after a leftover value, failed. It now uses `add_records` and keeps the record's TTL.
- CAs: a root imported without its private key showed as active but was silently left out of every CA picker. It is now marked **No private key** with an **Import private key** action, and the pickers (issuing, signing, cross-signing, ACME, SCEP, EST, TSA, Windows enrollment, mTLS enrollment) say how many CAs they leave out; the API refuses a CA that cannot sign as SCEP default (an HSM-backed one too, which SCEP cannot use) or EST label, the default SCEP CA can be cleared and can no longer be deleted while set, and a policy can target any CA again (#426).

## [2.246] - 2026-10-27

### Added

- ACME proxy: optional DNS UPDATE (RFC 2136) listener, off by default, so standard rfc2136 solvers can answer DNS-01 through the proxy with per-account TSIG keys (#416).

### Fixed

- PostgreSQL: the web worker reused the database connections that the main process opened at startup and kept using for scheduled tasks, so the replies of both could interleave (intermittent `PGRES_TUPLES_OK` errors, rows of another query, an unhealthy container). Each worker now opens its own.
- The HTTP protocol server (CDP, OCSP, AIA, HTTP-01) stopped after `systemctl reload ucm` until the next restart, because the new worker could not take the port from the old one; it now waits for the port to be released.
- ACME proxy: a challenge response now carries `Link: rel="up"` even when the upstream CA omits it (Pebble), which certbot and lego require (#420, reported by @WMP).
- ACME: deactivating an authorization (RFC 8555 §7.5.2), as lego does after a failed validation, got `malformed` from the native server and the proxy. Both now accept it; the proxy deactivates the upstream authorization only when no other pending order shares it (#422, reported by @WMP).
- ACME: `newAccount` with an already registered key got `externalAccountRequired`, or a refusal of its used EAB, when EAB is required. The native server and the proxy now return the existing account, as RFC 8555 §7.3.1 requires (reported by @WMP).
- UI: the `danger-soft` and `warning-soft` buttons, the red icon tiles, the outline button hover and a few tinted panels (CA details, login, reports) referred to colour tokens that were never defined and rendered without their colour. A test now fails the suite when the source uses an undeclared token.

### Documentation

- New guide `docs/integrations/acme-proxy-clients.md`: how to use the ACME proxy from hosts without DNS API access, with a no-op DNS-01 step for certbot, acme.sh, lego, cert-manager (stub acme-dns example in `examples/kubernetes/cert-manager/`), win-acme and Posh-ACME, and the DNS resolver limits of each client (#416).

## [2.245] - 2026-10-23

### Security

- The forced password change now holds on the server: until the first-boot `admin`, or any account asked for a new password, sets one, its session gets `403` for everything but the change, logout and a 2FA enrolment that is itself required, API and WebSocket included. Before, only the web UI asked, so the documented default password gave full API access to a fresh install (reported privately by @EQSTLab).
- Certificate Transparency submission now goes through the pinned SSRF guard: a log URL could be redirected, or its name rebound, to loopback or a cloud metadata address after it was checked (reported privately by @fredlubrano). A log URL aimed at loopback or a cloud metadata address is now also refused when saved.
- ACME HTTP-01 and TLS-ALPN-01 validation now pins its connection under the default policy too, where private addresses are allowed: a name could answer one address to the metadata check and the cloud metadata service to the fetch (reported privately by @heidrickla).
- The PowerDNS and Plesk DNS providers now reach their server through the pinned SSRF guard: their API key, sent in a header of its own, followed a redirect to another host. A server on the same host stays reachable.
- SSH: a CA with no allowed principals signed for any name, `root` included. It now signs nothing unless **Allow any principal** is ticked (reported privately by @heidrickla).
- Pillow 13.0.0 is now the minimum: 12.x carries 39 published advisories, mostly in image decoders.
- GitHub Actions are pinned to commit SHAs, kept up to date by Dependabot, and a test refuses an unpinned one.

### Changed

- The forced password prompt no longer offers **Skip for now** or a close button: it offers a logout, and the pages load only once the password is changed, so they no longer fill the screen with refused requests behind it.
- A first-boot admin password set through `INITIAL_ADMIN_PASSWORD` (Docker `UCM_INITIAL_ADMIN_PASSWORD`, Helm `initialAdminPassword`) no longer has to be changed at first login: only the public default `changeme123` does, so automated deployments keep API access.
- The packages and the Docker image no longer install pytest, black and flake8: development tools moved to `backend/requirements-dev.txt`.

### Fixed

- ACME proxy: with External Account Binding on, an `onlyReturnExisting` lookup was refused with `externalAccountRequired`, so cert-manager got no account URL and its orders failed; the lookup is now answered before the EAB check and never creates an account (#409, by @WMP).
- ACME proxy: the account URL it returns now answers reads, contact updates and deactivation, along with its orders list, and `new-account` refuses an unknown or disabled endpoint path instead of handing out an account URL under it (#410, #411, reported by @WMP).
- ACME server and proxy: `new-account` refuses a payload that is not an object, a non-boolean `termsOfServiceAgreed` or `onlyReturnExisting`, and a malformed contact with `malformed` or `invalidContact` instead of a 500 or a stored value; a deactivated or revoked account gets `unauthorized` instead of its URL (#412, #413, reported by @WMP).
- ACME server and proxy: every request signed by a deactivated or revoked account now gets `unauthorized` (401) instead of `malformed`, and the proxy removes the new account when another registration consumed its EAB credential first, as the server already did.
- ACME proxy: a stale nonce or an unusable account key now gets `badNonce` or `badPublicKey` instead of `malformed`, so clients retry a stale nonce; on both servers a kid that names no account gets `accountDoesNotExist`.

### Upgrade notes

- SSH: existing CAs without allowed principals get **Allow any principal** ticked, so they keep signing; untick it once their principals are listed. A CA created through the API without a list now signs nothing unless `allow_any_principal` is `true`.

## [2.244] - 2026-10-23

### Added

- SSO: a role mapping entry can grant a custom role, alone or next to a base role, for LDAP, OAuth2 and SAML providers; with "Sync role on every login" the custom role follows the groups, and is removed only when the mapping gave it (#408).
- CAs: an RSA CA can sign with RSA-PSS (salt as long as the hash) instead of PKCS#1 v1.5, chosen at creation or switched later from its details; certificates, CRLs, OCSP responses and SCEP replies follow it, on a local key or a PKCS#11 or OpenBao HSM key; timestamp tokens stay PKCS#1 v1.5 so that `openssl ts -verify` still checks them.
- Compliance profiles: a CA can follow a profile aligned with ANSSI (PG-083 3.00), BSI (TR-02102-1) or the EU agreed cryptographic mechanisms (ECCG ACM 2.0), which refuses what the text requires and advises against what it only recommends (keys, digests, RSA scheme, key horizons, HSM-held CA key, timestamping signer). A preflight in Settings, the API and the command line lists what a profile would refuse before it is attached to a CA, and an instance default applies to new CAs.
- Keys: Brainpool P256r1, P384r1 and P512r1 (`EC-BP256`, `EC-BP384`, `EC-BP512`) can be used for CA and certificate keys outside FIPS mode, across issuance, enrollment protocols, CRL, OCSP, timestamping and PKCS#11 HSMs, with SHA-384 and SHA-512 by default for the larger curves; the key type lists group them with a TLS compatibility warning, and the compliance profiles accept them. A Brainpool template is not offered to Windows autoenrollment (XCEP).
- Certificates: a certificate using SM2, GOST or FRP256v1 can be imported and is shown by its algorithm name or OID, its chain marked as not verifiable, where it used to raise an error.
- Templates: a template can add the qcStatements extension of ETSI EN 319 412-5 (QcCompliance or QcCClegislation, QcType, QcSSCD, QcPDS, retention period, limit value, semantics identifier) and certificate policy OIDs such as QCP-n, carried by certificates issued from the UI, Sign CSR, ACME, SCEP and approvals and kept on renewal. Certificate details decode the extension and the linter gains an ETSI profile.
- HSM: a provider records the certification its operator declares (Common Criteria EAL 4+, EUCC, FIPS 140-3 or 140-2 level 3), and the `eu-acm` profile refuses a CA key held on an HSM without an accepted one, FIPS 140-3 level 3 being accepted until the end of 2030.

### Upgrade notes

- SSO: saving a provider whose role mapping names an unknown role is refused, where the role silently became Viewer; a custom role named by a mapping can no longer be deleted or renamed until the mapping changes.
- SAML: role mappings now take effect, so review Role Mapping on SAML providers before upgrading, especially with "Sync role on every login" on (see Fixed).
- Helm chart: `podSecurityContext` and `securityContext` now default to the non-root user 1000 with `fsGroup` 1000; values that set them keep theirs.
- Signature hashes: SHA-224 is no longer accepted, and an unknown hash name is refused where it used to be signed in SHA-256 without a word; UCM signs with SHA-256, SHA-384 or SHA-512.
- API keys: the password, e-mail, 2FA, passkey, mTLS certificate and session routes of the account now refuse API keys, even `*` ones, and so do the user administration routes when they target the key's own owner; scripts that used them must sign in with a session (see Security).
- Enrollment: a CSR with a Brainpool key, refused until now, is accepted outside FIPS mode by Sign CSR, ACME, EST, SCEP and WSTEP; restrict it with a policy's allowed key types if needed.
- Policies: a policy whose allowed key types are all unknown to UCM (an old or imported row) used to check nothing; it now refuses issuance until its key types are fixed. The compliance preflight lists such policies.

### Changed

- Dependencies: the minimum versions of Pillow (12.3), lxml (6.1), azure-identity (1.25) and SQLAlchemy (2.0.45) are raised past their known vulnerabilities; fresh installs already picked newer releases.
- CAs: the Create CA dialog defaults to RSA-3072 and warns when an RSA-2048 CA would outlive 2030; the default signature hash of a CA follows the curve size for Brainpool keys as it does for NIST curves.

### Security

- Release workflows: dispatch inputs and the triggering tag reach the shell through environment variables and are validated, instead of being interpolated into the script.
- Helm chart: pods run as the image's non-root user (UID 1000) with seccomp `RuntimeDefault`, no privilege escalation and every capability dropped, where the chart left the security context empty.
- Accounts: an API key, whatever its scopes, can no longer change its owner's password or e-mail, enable or reset 2FA, link an SSO identity, register a passkey or enrol an mTLS certificate, through the account or the user administration routes, which let a key take over the account it belongs to; enabling 2FA no longer replaces a confirmed secret.
- API keys: a key can no longer create or regenerate a key with scopes it does not hold itself; a narrow key belonging to an administrator could mint a `*` key.

### Fixed

- SSO: the Attribute Mapping of OAuth2 and SAML providers was read backwards, so a row such as `user.userprincipalname` → `username` was ignored; it is now read as the form shows it, and mappings saved the other way round, such as `username` → `email`, keep working (#408).
- SAML: logins now apply the provider's role mapping, which never received the assertion's groups, so every SAML user got the default role; groups are read from `groups` and the Entra ID / AD FS group and role claims, or from the attributes mapped to `groups` (#408, thanks @clinde04).
- EST: `/csrattrs` no longer asks for a challengePassword, which UCM never checked; the FortiOS EST client took it as a request for proof-of-possession and hung on `/simpleenroll`.
- EST: re-enrolment over native mTLS failed for every client with "Invalid client certificate": the TLS worker hands the client certificate over as DER and `/simplereenroll` read it as PEM; it is now converted, and `/serverkeygen` with a client certificate is fixed the same way.
- EST: responses carried their base64 on one unbroken line, which RFC 2045 (the transfer encoding RFC 7030 uses) limits to 76 characters; clients decoding with OpenSSL's base64 BIO, the FortiOS EST client among them, failed on `/cacerts` with "Failed to decode base64 msg". Responses are now wrapped at 64 characters.
- Reports: the Expiry Report tile showed Disabled whatever the Expiring Certificates schedule; it now follows that schedule.
- Certificates: an RSA-PSS signature is shown with its hash and salt length ("RSASSA-PSS SHA-256 (salt 32)") and scored by its hash, and a Brainpool key is scored like the NIST curve of the same size, where both counted as unrated.
- Signing: an unknown signature hash is refused instead of being replaced by SHA-256, and an EdDSA certificate is no longer offered or accepted as the TSA signer, which failed every timestamp request.
- Imports and SCEP: chains signed in RSA-PSS are rebuilt by the smart import, which checked them as PKCS#1 v1.5, and SCEP accepts RSA-PSS signed requests.
- HSM: a signature the provider cannot produce (RSA-PSS, a digest other than SHA-256/384/512) is refused instead of yielding a certificate or CRL whose signature does not verify.
- CAs: a cross-certificate of a self-signed root no longer replaces the root's own certificate, through an import or a certificate installed after a renewal CSR: it is refused until cross-certificates can be attached; the hourly chain repair no longer deletes a self-signed root stored next to its cross-certificate, and merges only records holding the same certificate (#400).
- Docker and RPM: `COMMERCIAL-LICENSE.md`, which `NOTICE` refers to, now ships in the image and is installed with the RPM licence files, so a system installed without documentation keeps it.

## [2.243] - 2026-10-21

### Upgrade notes

- SAML: responses are now validated strictly; check the IdP clock and that its SP entity ID, ACS URL and issuer match the SP metadata (set the Base URL). Existing providers keep IdP-initiated logins and have request signing turned off; new providers start with IdP-initiated login off (see Security).
- Policies: "Notify on policy violation" is on by default, so existing policies start e-mailing their addresses, approval group or approvers (see Added).
- Policies: the maximum validity and maximum number of DNS names now also bind ACME, SCEP, EST and WSTEP; the default 50-name maximum makes larger ACME orders fail (see Fixed).
- ACME: "Allow wildcard" is now enforced by the server and the proxy; check it is on for every domain that issues wildcards (see Fixed).
- ACME client: turning "Auto-renewal" off now stops every scheduled renewal; if it was off, check the Let's Encrypt tab before upgrading (see Fixed).
- Discovery: existing scan profiles start sending notifications; set the address or clear the switches to stop them (see Fixed).
- Reports: the legacy expiry and compliance switches become schedules at 08:00 UTC; check Reports > Schedule (see Removed).
- Integrations: a saved secret no longer follows a new server, URL, port, TLS setting, tenant or account, so such a change asks for the secret again; moving the SMTP server also drops the OAuth refresh token, which needs a new consent (see Security).
- API keys: a key that fails is refused even with a session cookie, and a bearer token counts as a key only with the `ucm_ak_` prefix (see Added).
- CA private keys: exporting one or taking a CA offline with its key now needs `read:private_keys` as well as `write:cas` (see Security).
- Passwords: the `admin_bypass_password_policy` setting is deleted and administrators follow the password policy (see Removed).
- Templates: allowed SAN types are enforced only once "Enforce the allowed SAN types" is on; existing templates keep it off, new ones have it on (see Fixed).
- Custom roles: assigned roles now grant their permissions, the administrator-only ones excepted; review roles and assignments before upgrading (see Security).
- Groups: the default Certificate Operators and Auditors groups now grant their permissions to their members; review their members before upgrading (see Fixed).
- Audit log: back up `audit-chain.keys` with `master.key`, beside which it is written (see Security and docs/SECURITY.md).
- Docker Compose: `/etc/ucm` is now the named volume `ucm-config`; copy `master.key` out before switching (see Fixed and UPGRADE.md).

### Added

- Settings > Security can restrict the web interface and the management API to a list of IP addresses and networks (or `UCM_ADMIN_ALLOWED_NETWORKS`), while PKI protocol endpoints and health checks stay reachable from anywhere; a list that would lock out the current admin is refused, and `UCM_ADMIN_ALLOWLIST_DISABLE=1` lifts it after a lock-out (#402, requested by @Stryker-88).
- A policy can now govern revocations and renewals as well as issuance: revoking a certificate (alone, in bulk, a user certificate) or an intermediate CA, and renewals by an operator or the scheduler, are queued for approval and performed with the requested parameters once approved; ACME revocations it covers are refused, and so is removing an mTLS enrolment (409) until its certificate is revoked. Existing policies keep governing what they did.
- The policy setting "Notify on policy violation", on by default, now sends its e-mail: existing policies start mailing on upgrade when the policy refuses an operation or holds one for approval, to the policy's new notification addresses, else its approval group, else every user with `write:approvals` (untick the setting to stop it). A repeated refusal is reported once per hour.
- A registered security key (WebAuthn) can now complete a password login as the second factor, next to the TOTP code and recovery codes. It also satisfies enforced 2FA: it can be registered instead of TOTP at forced enrolment, TOTP can be turned off while a key remains, and the last key cannot be removed while TOTP is absent.
- A security key can also be turned on as second factor without enforced 2FA (My Account, once a key is registered): password logins then ask for it, the last factor cannot be removed, and a key that became the second factor stays when an administrator lifts enforcement.
- Administrators can list, disable and remove another user's security keys from the user's details (Users), so a lost key stops signing in without a password; removing the last factor of required 2FA asks for a second confirmation.
- Reports: a Revoked Certificates report (period, optional reason filter) can be generated, downloaded and scheduled.
- API keys are also accepted as `Authorization: Bearer ucm_ak_...`, with the same scopes and CSRF exemption as `X-API-Key`; a key that fails is now refused instead of falling back to the browser session. A bearer token without the `ucm_ak_` prefix, such as an IdP token relayed by an authenticating proxy, is ignored and the session applies as before.
- SAML providers have a NameID format setting (unspecified, persistent, email address or transient), sent in each AuthnRequest and published in the SP metadata; the format used to be read from a setting that could not be saved, so UCM always asked for "unspecified".
- Settings > Security: the OCSP responder certificate auto-renewal switch and its window (days before expiry), which the daily task already read but nothing could set.
- ACME DNS providers: Plesk, through its XML API; TLS verification can be turned off for a self-signed panel and a propagation delay added (#401, by @ziller-hqs).

### Changed

- Licence: UCM is now released under AGPL-3.0-only, with a commercial licence for those who modify it and cannot publish their changes (see COMMERCIAL-LICENSE.md). Versions up to 2.242 remain under BSD 3-Clause with the Commons Clause.
- Backups: deleting archives while another backup operation holds the lock answers 409 instead of 500.
- ACME EAB: an allowed-domains entry of `*.` and a PATCH that sets the list to `null` are refused with a 400 instead of being read as "every domain" and "block everything".
- mTLS: a client certificate presented on a PKI protocol or health endpoint no longer signs its holder in to the web interface; certificate login goes through the interface as before (#402).
- Packaging: the DEB ucm.env offered `SESSION_TIMEOUT` and `RATE_LIMIT_PER_MINUTE`/`RATE_LIMIT_PER_HOUR`, which nothing applied; it now offers the `RATE_LIMIT_*_RPM` and `*_BURST` limits UCM reads. Session lifetime is set in Settings > Security.

### Removed

- ACME: EAB keys still kept in the pre-2.139 `acme_eab_keys` setting registered accounts without appearing anywhere; the upgrade moves them to ACME > EAB as active credentials, where they can be seen and revoked, and the old setting is no longer read; an entry that is not a key pair stays in that setting rather than being deleted. Nothing to do.
- The undocumented `admin_bypass_password_policy` setting, which let administrators skip the password policy when set in the database, is gone and the upgrade deletes it; administrators now follow the policy like everyone else. Nothing to do.
- Settings > Audit: the "Enable audit logging" switch and the "Events to log" checkboxes were stored nowhere and changed nothing; they are gone. The audit log always records every event; use the remote syslog categories to forward a subset.
- Groups: the per-member `role` (`member`/`admin`) of the API was stored but never applied, since managing a group always takes the global admin role; it is no longer accepted or returned. Nothing to do: API clients that still send it are not refused.
- ACME: the global "Enable ACME proxy" switch of the Let's Encrypt tab is gone, since turning it off never stopped the proxy, and the upgrade deletes the setting. To stop a proxy endpoint, turn off "Expose via ACME proxy" on its CA account, or clear the CA account selected for the default proxy path.
- ACME proxy: the copies of the upstream account URL and EAB credentials kept in settings beside the proxy's CA account are gone and the upgrade deletes them; `proxy_eab_kid` and `proxy_eab_hmac_key` of the client settings API now write the selected CA account and are refused when none is selected. Nothing to do from the UI, which edits EAB on the CA account.
- ACME DNS providers: the `zones` list of the API was stored but never used, since ACME > Domains decides which provider answers for a domain; it is no longer accepted or returned. Map each domain in ACME > Domains instead.
- Policies: the `required_extensions` and `san_restrictions.require_approval_for_external` rules were saved but never enforced; they are dropped on save and the upgrade removes them from existing policies. Nothing to do: approval is set per policy with "Requires approval".
- Reports: the legacy expiry and compliance report switches made the Reports page show a daily expiry report that never ran. The upgrade turns one switched on with recipients into a real schedule and removes the rest; check Reports > Schedule after upgrading.
- HSM: the "Enable provider" switch of the provider form was never sent; it is gone. Nothing to do: a provider shows as enabled once its connection test succeeds.
- SSH CAs: the RSA key size selector was ignored and every RSA SSH CA was 4096-bit; the selector is gone and the algorithm reads "RSA 4096". Nothing to do.
- API: `owner_group_id` on SSH CAs and SSH certificates was stored, and returned for CAs and certificates, but no access control read it; it is no longer accepted or returned. Use roles to restrict access.
- API: `PATCH /api/v2/cas/<id>` accepted `is_active` and logged it as a change, but CAs have no such flag and nothing was stored; the field is now ignored. Take a CA offline to stop it signing.
- SCEP: the "CA Identifier" and SCEP URL settings were never read by any SCEP exchange; they are gone and the upgrade deletes them. Nothing to do: use a profile URL to target a specific CA.
- Settings: `site_name` was only shown in place of an empty "System Name", which is in fact the syslog HOSTNAME; the field is now labelled "Syslog hostname" and the upgrade carries `site_name` into it when it was empty, then deletes it.
- Settings: the internal `app.initialized` and `https.enabled` keys were seeded at startup and never read; they are no longer created and the upgrade deletes them. Nothing to do.
- Notifications: the `subject_template` field of a notification setting was never read or written; it is no longer exposed. Nothing to do.
- Packaging: the DEB and RPM packages, the native setup, the Docker image and the Helm chart no longer generate a JWT secret (`JWT_SECRET_KEY`, `UCM_JWT_SECRET`, `secrets.jwtSecret`), which nothing used. An existing value is ignored and can be deleted.
- Configuration: the `SCEP_*` environment variables were loaded at startup and never used, and the DEB `ucm.env` still offered them; in particular `SCEP_ENABLED=false` never turned SCEP off. They are removed from ucm.env and existing lines are ignored: SCEP is enabled or disabled in Protocols > SCEP only.
- Docker: `.env.docker.example` offered data directories, PostgreSQL credentials and resource limits that no compose file uses, and the dev compose set `SQL_DEBUG`, which nothing read; they are gone. Nothing to do: data lives in the `ucm-data` volume.

### Fixed

- Backup restore: an ACME EAB credential limited to some domains came back unrestricted and without its notes, because neither column was restored.
- Policy notifications: a mail that failed to send blocked the next attempt for an hour; a refusal now tries again after five minutes, while a sent or in-flight mail still holds back repeats for the hour, and nothing is attempted while SMTP is off.
- Policy notifications: on SQLite, a new approval request or policy that reused the id of one deleted within the hour was not reported; the notification key now also carries its creation time.
- `POST /api/v2/audit/cleanup` deleted every entry older than the retention, even one behind a newer entry, which broke the chain; it now purges the oldest entries as the scheduled retention does.
- Scheduled reports were emailed without the report attached and always announced as CSV; the file is now attached in the schedule's format (CSV, JSON or PDF), and a test send that fails says so.
- Scheduled PDF reports saved from the Reports page were silently dropped by the API; each PDF template can now be scheduled.
- Reports: a schedule or test send with a malformed body or a non-text format answered 500; the body is refused with 400 and an unknown format falls back to CSV.
- Locking an account after too many failed password or LDAP logins never sent the security alert e-mail; it is now sent when the account is locked, at most once per lockout and within the security alert's cooldown for that account.
- Exporting a certificate or CA private key (PEM, PKCS#12, PFX, JKS or bare key) left no audit entry; each export is now recorded with the user, the format and whether it was password-protected.
- Docker: the bundled compose files left `/etc/ucm` (master.key) on an anonymous volume, so `docker compose down` then `up` lost the key to every encrypted private key; they now mount the named volume `ucm-config` (see UPGRADE.md before switching).
- Without `UCM_DB_ENCRYPTION_KEY`, an empty `/etc/machine-id` (common in containers) made UCM derive a new key at every start, so stored integration secrets (SMTP, LDAP, DNS, SSO, webhooks) became unreadable after a restart; the persisted `.machine-key` is now used, created once (mode 0600) even when several workers start together.
- Certificate Transparency: the built-in log list named Google's retired Argon 2026h1 shard; it now lists Google Argon and Cloudflare Nimbus shards accepted today. Embed SCTs and Require SCTs applied even with CT disabled; they now apply only while CT is enabled, and the settings page hides them otherwise.
- Certificate Transparency settings could not be saved while no log list was set (the page sent back the `null` it had read and got a 400); `null` now keeps the built-in logs.
- mTLS and EST behind a reverse proxy: a client certificate forwarded URL-encoded in `X-SSL-Client-Cert` (nginx `$ssl_client_escaped_cert`) could not be read; raw, URL-encoded and space-folded (Apache) PEM are accepted, and EST also takes bare base64 DER, still only from trusted proxies.
- Settings > Security showed an "API Rate Limit" field that was never saved nor applied; it is removed. Rate limits are set with the `RATE_LIMIT_*` environment variables.
- HSM: an AWS CloudHSM provider created from the form could not connect, since neither its token label nor its crypto user reached the PKCS#11 login. The form now asks for the token label and logs in as `<crypto user>:<password>`; the unused Region and AWS access key fields are gone.
- SCEP: the challenge password validity field stopped at 168 hours while the API accepted up to 720; the form now takes its bounds (1 to 720 hours) from the API.
- The in-app help no longer lists Buypass, which stopped issuing certificates on 15 October 2025.
- docs/HSM_DOCKER.md said a key sync against an empty SoftHSM token removes every key record; since 2.240 it keeps the keys a CA uses, and the page now says so.
- Helm: `initialAdminPassword` had no effect and every install started with the default `changeme123`; the chart now passes it under the name the image reads, and the image also honours `INITIAL_ADMIN_PASSWORD`.
- A change to the password policy (minimum length, character classes) only applied after a restart; it now applies at once in every worker.
- ACME: "Allow wildcard" on a domain had no effect; the ACME server and the ACME proxy now refuse `*.` identifiers for a domain where it is off (`rejectedIdentifier`). Upgrade note: the switch is on by default; check it is on for every ACME domain that should keep issuing wildcards, on the ACME server as on the proxy.
- HSM: Azure Key Vault ignored the tenant, client ID and secret typed in the form and signed in with the host's ambient identity; it now uses them, and falls back to the managed identity only when all three are empty.
- ACME server: whether HTTP-01 and TLS-ALPN-01 may reach private addresses could only be changed in the database, and the in-app help pointed at a page that does not exist; the switch is now under ACME > Local ACME > Challenge targets.
- Users: the user detail showed "Enable 2FA" and "TOTP" as off for every user, and never offered "Reset 2FA", because it read fields the API does not set; it now shows the real two-factor state, a security key used as second factor included, and the unused `mfa_enabled` field is no longer returned.
- Certificate Transparency: "Auto-submit new certificates to CT logs" only applied to mTLS enrolment certificates; with embedding off, every issuance path (form, CSR, renewal, approval, ACME, SCEP, EST) now submits the certificate in the background once it is issued, so a slow log never delays the issuance.
- ACME client: turning off "Auto-renewal" in the Let's Encrypt tab did not stop scheduled renewals; it now does, and the per-order switch still applies when it is on.
- ACME client: the renewal threshold (`renewal_days`, accepted by the API) was ignored and renewals always started 30 days before expiry; it is now applied when the CA gives no ARI window, and set in the Let's Encrypt tab (1 to 60 days).
- Policies: the maximum validity and maximum number of DNS names only applied to the issue form, CSR signing, renewals and approvals; ACME, SCEP, EST and WSTEP now cap the validity and refuse a request with too many DNS names as well. Upgrade note: a policy saved from the Policies page carries a 50-name maximum by default, so an ACME order with more names now fails at finalize (`badCSR`); raise it on active policies that cover larger requests.
- Templates: a disabled template was still used by the issue form, CSR signing, approvals and new SCEP and ACME profile bindings; these now refuse it, as Windows enrollment already did.
- WSTEP: certificates were issued for the global WSTEP validity even when the request matched a template whose own validity XCEP advertises; the matched template's validity now applies, the global value only when no template matches.
- Discovery: scan notifications were never sent and the profile's Notification Email was not saved; the digest now goes to that address, or to the SMTP sender address when it is empty, and reports an expiring or expired certificate once rather than at every scan. Upgrade note: existing profiles start sending (new, changed and expiring certificates are on by default); set the address or clear the switches on each profile to stop them.
- HSM: a Google Cloud KMS provider could only use the server's ambient credentials, the form having no field for a service account key; it now takes one, kept encrypted and masked like the other secrets, and can be removed again to return to the default credentials.
- Docs: the admin guide gave native installs the Docker-only `UCM_*` variable names (`UCM_SECRET_KEY`, `UCM_DATA_DIR`...), which ucm.env does not read; it now lists both names.
- Templates: the "Subject Alternative Names" types of a template were never enforced. A new "Enforce the allowed SAN types" switch makes the issue form, Sign CSR, ACME profiles, SCEP, WSTEP, renewals and approvals refuse a request carrying another name type, naming it. Upgrade note: existing and built-in templates keep accepting every type until the switch is turned on (the built-in client, VPN client and smartcard lists now include the names those certificates carry); new templates have it on.
- OCSP: on PostgreSQL, the response for a certificate revoked with a reason was never cached, its reason name going into an integer column, and a SQLite database holding such rows could not be migrated to PostgreSQL. The cache stores the CRLReason code, and existing rows are converted at upgrade.
- CSRs: a Windows or Intune request (CA:FALSE with a path length) failed to upload with an error 500 and could not be signed or approved; it now goes through like any other, and so do an ACME order finalized with such a request, EST re-enrolment and server key generation, and the import of such a CSR.
- ACME client: an order invalidated by a failed challenge said "Order became invalid: Unknown"; it now gives the error the CA reported for the challenge (#401, by @ziller-hqs).
- WSTEP in FIPS mode: Windows CertEnroll signed its request with SHA-1, refused and reported as a proof-of-possession failure. XCEP now announces a SHA-2 request hash (schema 3, KSP) in FIPS mode, and the refusal is named (#404, by @clinde04).
- Users: opening a default group crashed the page and those groups granted nothing, their permissions having been stored as text; they are now lists, and the Administrators group, which a group cannot be, is no longer created (#399).
- RBAC: the built-in roles showed 0 users; they now count the users holding them (#399).

### Security

- Settings: a migration deletes the `ldap_*` keys left over from the legacy LDAP configuration, bind password included; SSO providers are untouched.
- An Operator, or any account or API key holding `write:cas`, could export the private key of any CA (PKCS#12, PFX, JKS, key file, PEM with key) or take it as a file by taking the CA offline. Both now also require `read:private_keys`, as a certificate key export does: an account or API key that exports CA keys now needs that scope, held by administrators or granted by a custom role.
- A custom role assigned to a user granted none of its permissions, while the effective-permissions view listed them. Assigned custom roles now add their permissions to the built-in role, inherited ones included, except those kept for administrators (full access, wildcards, `admin:*`, account management, SSO, deployments, AD connector and HSM provider changes, system events, audit deletion), which stay stored but ignored: review existing roles and their assignments before upgrading.
- Testing the AD connector, a Microsoft CA admin channel or an Intune app registration with the secret left blank reused the saved secret with the server, port, TLS settings, tenant or client typed in the request, so it could be sent to a server of the caller's choosing. The saved secret now goes only to the saved target; any other target needs it typed in.
- Saving the SMTP, webhook, DNS provider, SSO, Microsoft CA, AD connector, HSM provider or Intune settings with a new server, URL, port, TLS setting, tenant or account kept the saved secret, which then went to the new target. Such a save is now refused until the secret is typed again (the forms ask for it), and a Microsoft CA connection password is no longer reused for a WinRM host other than the CA's own.
- Moving the SMTP server, port, security or account now drops the saved secret the chosen authentication method does not use and the OAuth refresh token, so OAuth needs a new consent.
- Audit log: the hash chain was plain SHA-256, so anyone able to write the database could edit an entry and recompute the chain behind it. With a master key, entries are now sealed with HMAC-SHA256 under a key derived from it (existing entries still verify), the integrity check reports intact, broken at entry N or not protected, and a purge leaves a sealed record so the chain still verifies after it.
- SAML responses were accepted on their signature alone (no audience, Destination, validity window or InResponseTo check, replays possible); they are now validated strictly, tied to the login started in the same browser (a refused POST does not cancel it) and accepted once. Check that the IdP clock is within five minutes and that its SP entity ID, ACS URL and issuer match `/api/v2/sso/saml/metadata` (they come from the admin Base URL, else `FQDN`, else the request's address, so set the Base URL); existing providers keep accepting IdP-initiated logins, while new ones have "Allow IdP-initiated login" off: turn it on when users start from the IdP portal.
- SAML "Sign authentication requests" was saved but never applied, and the SP metadata always announced unsigned requests. Requests are now signed with the key of the chosen SP certificate (RSA only) when the option is on; it has been turned off on existing providers, matching what UCM actually sent.

## [2.242] - 2026-10-18

### Added

- Administrators see a small dismissible card suggesting support on Ko-fi, once per UCM version after an install or update, and Settings > About links to it.

### Fixed

- A preference change (language, theme, a dismissed window) made before the user's saved preferences had loaded (just after signing in, or after a failed load) replaced them all on the server; it is now saved together with them once they load.
- DEB and RPM: an upgrade rebuilt the Python environment while UCM was still running on it, which logged errors such as a missing CA bundle for the update check (up to five minutes with `UCM_FIPS_BUILD=1`). The service is now stopped during the rebuild and started again on the previous environment when the build fails or is interrupted, and the update screen waits up to ten minutes for it.
- DEB: the install banner listed softhsm2 as missing when apt installed it in the same run.
- FIPS mode (Docker): the module was installed without `-pedantic`, which left the Extended Master Secret check and the DRBG digest restriction of its approved mode off. Both are now on and UCM refuses to start when a required setting is off (the service status lists them); TLS 1.2 peers without Extended Master Secret are refused.
- FIPS mode (Docker): the HTTPS server and UCM's TLS clients negotiated X25519, which the module's security policy does not allow. TLS now uses only the NIST curves and FFDHE groups, and UCM refuses to start in FIPS mode when TLS still accepts X25519 or X448.
- FIPS mode: SSH deployments checked Ed25519 host keys with libsodium and could fall back to a Diffie-Hellman key exchange computed outside the module. They now negotiate only ECDSA or RSA host keys, ECDH on NIST curves, AES and HMAC-SHA-1/SHA-2, and a target pinned to an Ed25519 host key asks for a pin reset.
- FIPS mode: with a Kerberos ticket present, libpq could encrypt the PostgreSQL connection with GSSAPI, which runs in the Kerberos library outside the module, instead of TLS. UCM now turns GSSAPI encryption off for itself and its backup tools, and refuses to start when `gssencmode` or `PGGSSENCMODE` asks for it.
- The PostgreSQL snapshot taken before a database migration ran `pg_dump` without the service's libpq settings (`PGSSLMODE`, `PGSSLROOTCERT`, `PGGSSENCMODE`…) when the URL did not repeat them. It now keeps them, as the live connection does, and FIPS mode turns GSSAPI encryption off for it.
- FIPS readiness report: it advised switching NTLM WinRM channels to Kerberos, which the Docker image cannot run; it now advises turning the channel off unless Kerberos is installed. It also reports deploy targets pinned to an Ed25519 host key, PostgreSQL set to GSSAPI encryption and private keys stored without a master key.

## [2.241] - 2026-10-18

### Added

- FIPS mode (preview): with `UCM_FIPS=1`, UCM refuses to start unless its crypto libraries run on an active OpenSSL FIPS provider and pass their self-tests and PostgreSQL is reached over TLS, generates keys through the provider, and refuses what it does not approve (Ed25519 and Ed448, MD5, 3DES, scrypt and Argon2id, legacy PKCS#12 and JKS exports, PKCS#12 import, SCEP key transport in PKCS#1 v1.5, NTLM to a Microsoft CA). UCM is not FIPS validated itself. This is a first release of FIPS mode: feedback is welcome on #399 (requested by @Stryker-88).
- Docker: building with `UCM_FIPS_BUILD=1` adds the OpenSSL 3.1.2 FIPS provider (CMVP certificate #4985) and links cryptography, psycopg2 and xmlsec to the system OpenSSL; the image runs in standard mode without `UCM_FIPS`, and the Helm chart has `fips.enabled` (#399).
- Service status shows the OpenSSL library and FIPS provider in use, and `/api/v2/health` reports `fips_active` (#399).
- Backups: `"kdf": "pbkdf2"` at creation writes an archive that a FIPS-mode instance can restore (#399).
- DEB and RPM: with `UCM_FIPS_BUILD=1` in `/etc/ucm/ucm.env` before the install, RHEL 9 and Ubuntu 24.04 hosts build cryptography, psycopg2, lxml and xmlsec against the system OpenSSL, and a host in FIPS mode gets `UCM_FIPS=1` and the readiness report (#399). Upgrades rebuild a package only when its version changed (pip's wheel cache otherwise), and the updater refuses the update when a build tool is missing.
- RPM for RHEL, AlmaLinux and Rocky Linux 9 (`ucm-el9-VERSION-1.el9.noarch.rpm`), running on python3.12; the Fedora RPM is unchanged and the updater picks the build matching the host.
- FIPS readiness check: `python -m scripts.fips_preflight`, `GET /api/v2/system/fips-preflight` and a button under Settings > About list, on a standard instance, what FIPS mode would refuse (scrypt passwords, Ed25519 authorities, hmac-md5 TSIG, Argon2id backups, PostgreSQL without TLS...) with a remedy for each; scheduled backups gain a KDF setting (#399).

### Changed

- Upgrade note: SAML responses and assertions signed or digested with SHA-1 are refused; an identity provider still using SHA-1 (an older ADFS relying party trust, for instance) must switch to SHA-256 (#399).
- Upgrade note: WSTEP requests whose WS-Security signature does not use RSA or ECDSA with SHA-256, SHA-384 or SHA-512 are refused (#399).
- python-jose, which nothing used, is no longer installed (#399).

### Fixed

- DEB and RPM: an `/etc/ucm/ucm.env` written before the install was kept as is, without secrets, and the service did not start. Missing secrets and defaults are now added, without changing any value already there.

## [2.240] - 2026-10-17

### Added

- Policies: allowed signature hashes join allowed key types, and both now bind every issuance (CSR signing, ACME, SCEP, EST, WSTEP, CA creation, renewals, mTLS, TSA and OCSP responder certificates). A hash nobody chose yields to the weakest allowed one, and the issue and CA forms only offer what the policies allow (#397, requested by @Stryker-88).

### Changed

- Upgrade note: an active policy with allowed key types or hashes now also refuses ACME, SCEP, EST and WSTEP requests outside them, and CAs created under them; review active policies before upgrading (#397).
- Passwords, 2FA backup codes and the EST, WSTEP and XCEP secrets are hashed with PBKDF2-HMAC-SHA256 (600,000 iterations) instead of scrypt, which a FIPS-mode host refuses and which stopped UCM from starting there. Outside FIPS mode, existing scrypt hashes keep working and are replaced at the next login; on a FIPS host they must be reset (#399).
- Docker image on Debian 13 (trixie) instead of 12: system OpenSSL 3.5 and PostgreSQL client 17. Existing volumes upgrade in place. cryptography is pinned to 50.0.2.

### Fixed

- TSA: generating a signing certificate with an EC key but no curve reported an invalid curve; it now says a curve is required.
- CAs: creating a CA with keyAlgo `EC`, a lowercase name or an unsupported algorithm silently produced an RSA-2048 key. Valid spellings are honoured, anything else is refused, and the CA detail view reports the real key algorithm and size.
- Renewal: a certificate whose key family cannot be regenerated (DSA) was renewed with an RSA-2048 key, and a Microsoft CA rekey of an EC certificate produced an RSA-2048 request. The first is now refused and the second keeps its curve.
- ACME client: new orders ignored the configured key type and always used RSA-2048. They now take it, an unknown type fails at finalize instead of falling back to RSA-2048, and Ed25519 or P-521 CSRs are signed with the right hash.
- Key labels: Ed25519 and Ed448 CAs showed "Unknown", and the compliance grade presented secp256k1 or brainpool keys as NIST P-256 or P-384.
- HSM: syncing a PKCS#11 or Google Cloud KMS provider deleted every key row and unbound the CAs using them, because the key listing could not read any key and came back empty. The listing reads keys and their real curve again, and a sync never removes a key a CA uses nor anything when the listing reports errors.
- Templates: a key type saved in a legacy spelling (`ec:p384`) was advertised to Windows clients as RSA 2048 over XCEP, and issuing from it failed with "Unsupported key type". Key types are now stored under their canonical label, existing templates at upgrade.
- Certificates: only imports and renewals recorded the key algorithm (imports as "EdDSA" for Ed25519), so sorting by key algorithm or compliance grade lumped most certificates together. Every certificate now records it, existing ones at upgrade.
- HSM: a CA on a PKCS#11 RSA key failed with "Could not deserialize key data", because its public key was stored in PKCS#1 form under a SubjectPublicKeyInfo label. Keys already stored are repaired at their next use.
- Policies: an Ed25519 or Ed448 request was signed whatever the allowed key types said, and the policy form ticked key types on its own, so a new or edited policy restricted them unasked (#397).
- ACME DNS-01: UCM submitted the challenge as soon as one authoritative nameserver served the TXT record, so Let's Encrypt often got NXDOMAIN from another one. Every authoritative nameserver must now serve it, CNAME delegations included, followed by a configurable settle delay (10 s by default) (#395, reported by @ziller-hqs).

## [2.239] - 2026-10-14

### Added

- Let's Encrypt HTTP-01: UCM now serves the challenge file itself at `/.well-known/acme-challenge/` (HTTP protocol port and HTTPS), so forwarding that path from port 80 of the domain is enough, and HTTP-01 orders renew automatically (#392).
- ACME DNS-01 resolvers: the TXT checks can be limited to the system resolver or to listed resolvers, for networks where public resolvers are unreachable; listed resolvers each keep their own port (#394, reported by @lengqing5977).

### Fixed

- Let's Encrypt HTTP-01: the order showed nothing to publish, so the challenge could not be answered. A pending order now shows the challenge URL and file content, with the file to download (#392, reported by @ziller-hqs).
- Let's Encrypt HTTP-01: Verify no longer submits a challenge whose file UCM cannot fetch, which made the CA invalidate the order; Force verification still submits (#392).
- ACME client: renewing an HTTP-01 or TLS-ALPN-01 order failed with "DNS provider not found"; only DNS-01 orders need a provider now, and one using the manual provider stops with an explicit message instead of invalidating a new order on every cycle (#392).
- ACME DNS-01: each propagation poll queried the public resolvers twice, adding up to 30 seconds per poll on a network that blocks them (#394).
- Installation guide: running from source or building the Docker image now includes the frontend build step (#393, reported by @ziller-hqs).

## [2.238] - 2026-10-12

### Added

- Trust store: certificates can be selected and removed together, for instance the system CAs filtered as expired; only the rows the current filters show are removed (#388, reported by @lengqing5977).
- Email expiry alerts can skip the certificates issued by the ACME server, since their clients renew them; off by default (#386, reported by @lengqing5977).
- Sign CSR: names (email, DNS, IP, URI) can be added to those of the request, for instance the email address of an S/MIME certificate requested from a smart card. A signed request can also be put back in the pending list to be signed again, since such a device cannot always produce it twice (#389, reported by @lengqing5977).

### Changed

- Auto-renewal: "Run now" also reports the expiring certificates it left alone and why (not yet in the last third of their lifetime, private key not held by the server, source not selected), and the renewal window field states the last-third rule (#387, reported by @lengqing5977).

### Fixed

- Dashboard: on Windows at 150% display scaling, a scrollbar could appear and disappear in a loop, making the page flicker (#390, reported and fixed by @lengqing5977).
- Audit log retention: the daily purge failed whenever it had something to delete, and the Settings › Audit field was disabled and its value ignored. The retention is now stored and nothing is purged until an administrator sets one; `archive_before_delete`, which was never implemented, is refused by the API.
- CSRs › History: "Download certificate" downloaded the signing request instead of the certificate. It now downloads the certificate, and the request has its own button (#389, reported by @lengqing5977).
- Settings › Email: saving cleared the test recipient, which defaulted to the sender address. It now stays filled in and defaults to the signed-in user's email (#386, reported by @lengqing5977).
- Docker: a bind-mounted data directory the container cannot write to stopped startup with "check volume permissions". The message now names its owner and the fix (`chown -R 1000:1000`), and the installation guide documents it (#386).

## [2.237] - 2026-10-09

### Fixed
- Remote syslog could not be switched to TCP in Settings › Audit, nor its framing changed, so TLS and octet framing were out of reach too: both selectors threw on every choice and now save it (#380, reported by @arthur-2sheds-jackson, by @heidrickla).
- The login page lost its SSO buttons until a full reload when the provider list failed to load, typically after a session expired while the network was briefly down (a laptop waking from sleep). It now retries the list, reselects the LDAP provider last used, and a failed sign-in method check no longer hides providers that loaded (#384, reported and fixed by @mripkens-reuter).
- A tab whose inactivity timeout ran out while the server was unreachable signed the user out locally without reaching the server; it now asks again every 30 seconds, "Stay logged in" no longer signs out either, and the tab locks locally only after 5 minutes without an answer (#384).

## [2.236] - 2026-10-08

### Added
- A new CA can last 1, 2 or 3 years, or any number of days up to 50 years, where the form offered only 5, 10, 15 or 20 years. The API takes `validityDays` alongside `validityYears` (#378).
- The ACME server takes a default certificate profile, applied to orders whose client requests none, which is what most clients do. Those orders were always issued for 90 days whatever the profiles said (#378).
- Renewing a certificate asks for the validity of the new one, prefilled with the current duration, where it could only repeat the original duration. Issuance policies and the CA's expiry still cap it, and a renewal queued for approval keeps the chosen duration (#378).

### Changed
- Upgrade note: an installation that set `REDIS_URL` or `UCM_REDIS_URL` now really uses Redis, so its sessions move there and users sign in again; check that the URL points to a running Redis, as sign-in fails otherwise, or remove the variable.
- When a Redis URL is set, WebSocket events also go through Redis, in preparation for a high-availability mode; installations sharing a Redis server stay apart by database number.
- The DEB and RPM packages and the Docker image now include the `redis` Python package, which a Redis URL needs to take effect.

### Fixed
- An ACME order whose profile was withdrawn before finalize is refused with `invalidProfile` instead of being issued with the historical defaults.
- The certificate picker filtered keyless certificates out of each page in the browser, so pages came up short and the count was wrong.
- Ukrainian counts of 2 or more showed an English label or a wrong form in about twenty places.
- Signing a CSR under an approval policy, alone or in bulk, now reports a duration shortened by policy to the requester and the approver.
- An SMTP server on port 465 (implicit TLS) timed out, because the interface could only turn on STARTTLS. Settings › Email now offers None, STARTTLS or SSL/TLS (#377, reported by @lengqing5977).
- The route applying a certificate to HTTPS accepted a revoked or expired one, which only the picker kept out; it now refuses them.
- Applying or regenerating the HTTPS certificate failed with a server error when the key file existed without the certificate file, and a renewal rebinding it did not back that key up.
- Settings › HTTPS did not offer certificates with less than 30 days left, which excluded every short-lived certificate; they are now listed (#378, reported by @lengqing5977).
- With auto-renewal on, a certificate about as long as the renewal window (27 or 30 days against the default 30) was re-signed on every pass from the day it was issued. Renewal now never starts before the last third of a certificate's lifetime (#378).
- `UCM_REDIS_URL`, the variable the Redis guide and the Docker Compose overlay set, was never read, so Redis stayed unused. It is now read along with `REDIS_URL`.
- The readiness probe answered 503 when a Redis URL was set without the `redis` Python package installed; the Redis check is now reported as skipped.
- The Docker image health check and the example compose files assumed port 8443, so a container with another `UCM_HTTPS_PORT` was reported unhealthy or unreachable. Both now follow `UCM_HTTPS_PORT` (#377).

### Removed
- The Maximum validity field of certificate templates: nothing stored it, so it read 3650 again after every save. A maximum is set on an issuance policy, which caps both issuance and renewal (#378).
- Upgrade note: the Docker variables `UCM_SMTP_*`, `UCM_ACME_*`, `UCM_CACHE_*`, `UCM_MTLS_*`, `UCM_DEFAULT_*`, `UCM_SESSION_TIMEOUT` and `UCM_JWT_EXPIRATION` had no effect and are gone from the documentation and compose files; these settings live in the web interface (#377, reported by @lengqing5977).
- The `docker-compose.redis.yml` overlay: UCM runs as a single instance, where Redis brings nothing. The Redis guide now says what Redis is kept for.
- WebSocket connections authenticated by an API key in the handshake, and the `reauth` event that renewed them: no client used them, and the browser connects with its session.
- The `/api/v2/settings/ldap` routes, which the interface never called: they returned fixed values, saved settings nothing read, and tested a connection to any server given. LDAP is configured and tested on SSO providers.

## [2.235] - 2026-09-26

### Fixed
- Creating a SCEP profile with a static challenge and Intune validation off failed with "requires an app registration"; it now saves (#374, reported by @CrazyManLabs, by @Hemsby).

## [2.234] - 2026-09-25

### Added
- The certificate list has a sortable Created column, the date the entry was added to UCM (#368).
- Whatever is created from the interface opens straight away instead of being left to find in a list: an issued, signed or approved certificate, a new CA, a CSR, a trust store entry, an SSH CA or certificate, and the single object of a Smart Import (#368).
- Settings › Security offers Encrypt remaining keys while private key encryption is enabled and some keys are still stored unencrypted, where the only way from the screen before was to disable encryption and enable it again (#367, by @stefanelul2000).
- Certificate templates take a subject Email, which Issue Certificate fills in when the template is chosen; like an Email typed in the form, it also becomes a SAN on email and combined certificates (#373, by @seanpdiaz).

### Fixed
- Certificates stored by the ACME client kept their private key unencrypted while private key encryption was enabled. The key is now encrypted like every other, and keys stored before are encrypted with Encrypt remaining keys (#367, by @stefanelul2000).
- Disabling private key encryption decrypted only CA and certificate keys before removing the master key, which left SSH CA keys, deployment target keys, ACME account and EAB keys, SCEP challenges and LDAP bind passwords unreadable. Every secret under the master key is now decrypted first, with nothing changed if one fails, and the encryption status, Encrypt remaining keys and the startup check for a missing master key cover them all.
- ACME EAB HMAC keys and ACME account keys stored in settings travelled in a backup as the source installation's ciphertext, which the target cannot read. They are now exported in the clear, protected by the archive, and restored under the master key.
- Disabling private key encryption while the `KEY_ENCRYPTION_KEY` environment variable is set decrypted the keys and reported success, then reloaded the variable's key and left encryption on. It is now refused, and Settings › Security no longer offers it when the key comes from that variable.
- A PostgreSQL installation stopped starting once pip installed SQLAlchemy 2.1, which resolves a `postgresql://` URL to the psycopg 3 driver UCM does not ship. A PostgreSQL URL without a driver now uses psycopg2, and SQLAlchemy is held below 2.1.
- Saving any settings section erased the automatic backup password, which the screen never gets back and sent empty. A blank password now keeps the stored one, Settings › Backup shows whether one is set, and an API client clears it with `"clear_backup_password": true` (#367, by @stefanelul2000).
- Importing a template lost its subject fields, key usage and extended key usage, and a round-trip dropped the AD-derived subject, autoenrollment, allowed AD group and pinned subject fields. All of them now survive export and import, and Templates › Import also takes a file holding several templates (#369, #371, by @seanpdiaz).

## [2.233] - 2026-09-23

### Added
- The Active Directory Connector takes several domain controllers, one per row, and lookups fail over between them, so one DC being down no longer stops certificate enrollment. Naming each DC by its own hostname is also what makes `Verify SSL Certificate` usable on a multi-DC domain, where a domain controller certificate carries only its own host in the SAN (#363, by @stefanelul2000).
- A scheduled health check binds to each of the connector's domain controllers on a configurable interval, so an unreachable one is skipped at enrollment time instead of being rediscovered by a request that waits out its connect timeout. The verdict shows on the settings row and against each DC in the dialog; it expires, and it can never rule out every DC (#363, by @stefanelul2000).
- Intune app registrations are defined once, under SCEP › Intune app registrations, and picked per SCEP profile: one tenant, client ID and secret shared by the profiles that validate with it, tested and rotated in one place. (#358)
- CRLs can be deployed over SSH/SFTP whenever they change, with durable per-target delivery, PEM parent-CRL bundles or a single DER CRL, on-demand deployment, and editable certificate and CRL bindings. Reload commands now belong to each binding so one SSH target can safely serve different services. Pending retries show their last error and a live countdown to the next attempt, refresh automatically while waiting, and bindings can be enabled or disabled from their edit dialog.

### Changed
- The Active Directory Connector requires a bind DN and a bind password while it is enabled, in the settings form as well as in the API, and will not bind without both anywhere it binds: lookups, the scheduled health probe and either connection test. On upgrade, an enabled connector saved without a password stops answering lookups until credentials are entered in the settings dialog, and an API client must send both when it enables one (#363, by @stefanelul2000).
- A SCEP profile names its Intune app registration instead of carrying the credentials; migration 092 gives every existing Intune profile a registration named after it, shared by the profiles that used the same tenant, client ID and secret. A different secret for the same tenant keeps a registration of its own, reported in the log for a merge by hand; two registrations for one tenant and client ID cannot be created through the API. The pre-092 profile fields stay accepted for one release.
- Deployment target settings now contain only the reusable SSH/SFTP connection. Destination paths, file options and reload commands are configured on each certificate or CRL binding; migration 091 copies existing target reload commands to existing bindings.

### Fixed
- The Certificates table and the certificate pickers named a certificate by its description, which hid its Common Name. The Common Name now comes first with the description alongside, in the list, its CSV export, the certificate pickers and the bound HTTPS certificate (#365, by @B0F1B0).
- The TLS certificate selector of the public ACME endpoint offered only the first 20 certificates, and the certificate picker never showed how many SANs a certificate carries. The selector now lists every certificate, and the picker counts the SANs of a certificate that has several.
- In the Docker image, SoftHSM kept its tokens outside the data volume unless a separate volume was mounted, so recreating the container lost every SoftHSM key. Tokens now live in the data volume, and those of a volume at `/var/lib/softhsm/tokens` are carried over at the first start (see `docs/HSM_DOCKER.md`).
- Saving an HSM provider without retyping its PIN, password, client secret or token replaced the stored secret with an empty one. The stored secret is now kept unless a new one is typed.
- On DEB and RPM installs, the service could not write to the SoftHSM token directory, so creating a SoftHSM key failed with a read-only file system error. The unit now opens that directory to the service.
- A CSR, certificate or CRL signed by an EC key held in a PKCS#11 or Azure Key Vault HSM carried the raw `r || s` signature the HSM returns, so OpenSSL and every external signer rejected it. The signature is now DER-encoded as X.509 requires on every path, the generic key signing endpoint included, and a CA created or renewed on an HSM key keeps the digest matching its curve (#366).
- The templates list called a template Certificate or CA from the letters "ca" in its name, so the seeded Email Certificate (S/MIME), Client Authentication and Smartcard Logon were each shown as a certificate authority. The column reads the `is_system` flag the API already returns and says System or Custom (#364, by @stefanelul2000).
- The detail pane of a system template offered an Edit and a Delete the server answers 403 to. Both are greyed with the reason now, Duplicate and Export stay available, and a Show system toggle hides the built-in templates, remembered across visits and forced on while no custom template exists (#364, by @stefanelul2000).

---

## [2.232] - 2026-09-21

### Added
- The server's own application log can be read from the interface, under System Logs: the source (application log, gunicorn access and error streams, the systemd journal where it exists), a subsystem, a level floor, a time window, a search and an exclusion, all applied on the server, with secrets redacted before anything leaves the process and a traceback kept as one entry. Reading is restricted to administrators and deliberately not audited, since the audit trail is written to that same log and the page polls (#361, by @stefanelul2000).
- A guide to enrolling devices through Microsoft Intune's SCEP challenge validation, from the Entra app registration to the per-platform Intune profile, in `docs/integrations/intune-scep.md` (#360, by @stefanelul2000).

### Changed
- The CLA check counts a commit whose email is linked to no GitHub account as the pull request author's, who ticks the attestation line the new pull request template carries instead of signing under the commit's name.
- The service runs with the `systemd-journal` supplementary group, granted in the unit file on DEB and RPM, so the diagnostic bundle and the log viewer can read the unit's journal (#361, by @stefanelul2000).
- The Attach target dialog names the certificate it is attaching, so two certificates opened one after the other no longer look alike (#359, by @B0F1B0).
- Attaching a deployment target now offers the Include Root CA box of the export dialog for the full chain file. New bindings ship the leaf and the intermediates only, which is what a TLS server should send; bindings created before this release keep the root as they always did, and the binding row says so (#357, by @B0F1B0).

### Fixed
- Redacting a private key from the logs could take tens of seconds on a log seeded with unclosed `BEGIN` markers, which anyone could plant through the SCEP User-Agent. The block is now found in one pass and the User-Agent is logged bounded.
- Restoring a backup written before 2.232 gave every deployment binding the new default and dropped the root from its full chain. A column the archive does not name takes the value its version implied, so those bindings keep the root as they did.
- In the log viewer, an end bound given to the minute excluded that minute but for its first second, and a copied line of the access, error or journal source was rewritten in the application log's shape. The end bound now closes its minute or day, and a copy is the line as the log wrote it.
- In the log viewer, a slow answer could land over the filters chosen since it was asked, and ticked rows kept their tick across a change of data. Only the newest request fills the page now, and the tick is cleared with the data.
- The CLA check failed on any pull request without a co-author trailer, accepted a signature line added by someone other than its signatory, and let an existing line be reworded; the v1.1 agreement also called itself v1.0 and pointed at the v1 signature file. All four corrected before the check runs for the first time.
- The application log was written to a file nothing could read back: a container logged to standard output only, and a native install whose `/var/log/ucm` could not be opened fell back to stderr, so the diagnostic bundle shipped without it. One file is now chosen at startup, `/var/log/ucm/ucm.log` where it opens and `DATA_DIR/ucm.log` otherwise, with `UCM_LOG_MAX_BYTES` and `UCM_LOG_BACKUPS` for its rotation (#361, by @stefanelul2000).
- Most of UCM's own secrets were not redacted from the diagnostic bundle: the pattern wanted a word boundary, which an underscore does not give, so `client_secret=`, `challenge_password=` and their kind went out in full, as did JSON passwords, cookies and the password in a URL. The names UCM's settings and provider credentials actually use are covered now, in query-string, JSON and quoted forms, and the log viewer shares the pass (#361, by @stefanelul2000).
- A Windows device enrolling through Intune was refused at the certificate build once its request decrypted: the NDES client writes a BasicConstraints of CA:FALSE with a path length, a shape the parser rejects as a whole. The extensions of such a request are now read with that constraint taken as a plain end-entity one, which UCM never copied anyway; the same reading serves WSTEP and renewals (#228, reported by @stefanelul2000).
- Deleting a CA that had served SCEP enrollments failed on PostgreSQL with a foreign-key error after its files were already removed, and left orphaned rows on SQLite. The enrollment history now goes with the authority, a CA still named by a SCEP profile, an ACME domain or an issuance policy is refused with 409 like one with certificates, and the files are removed only once the deletion is committed.
- An iPhone enrolling over SCEP refused every certificate from a CA whose own certificate is shorter than the leaf: the reply carried the CA certificate next to the issued one, DER ordering put the CA first, and Apple's client pairs the first certificate with its key. The reply now carries the issued certificate only, which is all RFC 8894 requires (#228, reported by @stefanelul2000).
- A certificate issued over SCEP through a profile's template was not counted against that template (#228).
- The SCEP endpoint kept advertising its capabilities with SCEP switched off, and a switched-off or unconfigured endpoint answered 500 as if the server had crashed. Every operation now honours the switch, and a refusal comes back as 503 with its reason, or 404 for an unknown profile.
- A Windows device enrolling through Intune was refused at the very last step with `badMessageCheck`: the Windows SCEP client wraps the session key with RSAES-OAEP, and UCM only unwrapped PKCS#1 v1.5. Both are accepted now, and the reply is wrapped the way the request was (#228, reported by @stefanelul2000).
- A SCEP request reusing an already-issued transactionID with a different key was answered with the certificate of the first key, which the device cannot pair with its own. It is refused with `badRequest` now, and the log names the transaction (#228).
- The Create CA wizard pre-ticked the serverAuth Extended Key Usage on every intermediate CA, so a CA created from the interface still restricted every chain beneath it to TLS servers and FreeRADIUS rejected the client certificates issued under it; v2.196 had removed that default on the API path only. The box now starts unticked (#228, reported by @stefanelul2000).
- Three counters sat on zero whatever the data said: the number of users on the audit page, the certificates of each SSH CA, and the orders of each ACME account on the dashboard. Each tile read a field the API never sent, and each now reads a field it answers.
- The buttons on an ACME domain row were cut off on anything but a very wide window, and on a tablet they were not drawn at all. They were an ordinary column, so the table sized them from a guess made on the name of the key and hid what did not fit, while the card view drops plain columns entirely. They are row actions now: a column of their own, sized by the buttons it holds, and a menu on the card. The card shows the approval state too, which it used to leave out (#355, reported by @dogarethebest).
- That column was one pixel wide on every list, not just this one, because the data columns shared the whole width and left nothing for it. The buttons were drawn over the last column. Lists now reserve it, and the ACME domain columns, sized by the same guesswork, no longer cut their status badges either.
- A list sits flush against the edges and a card view keeps its margin, rather than each tab deciding for itself.
- The packages declared a licence the project does not have: the RPM named only BSD-3-Clause without the Commons Clause that goes with it, and the frontend package declared ISC, which it never was. The LICENSE file also called the result "open source", which a clause restricting sale is not.

---

## [2.231] - 2026-09-15

### Changed
- A request the server honours on other terms than the ones asked for now says so. Shortening a validity was the silent case: a policy ceiling or the issuing CA's own expiry cut the requested duration, the answer was still a success, and the only trace was an expiry date nobody reads until it matters. Issuance, CSR signing and renewal return what was granted, what was asked for and which policy or which CA expiry decided, and the interface shows it next to the result.
- Deleting a certificate that is still valid explains, before anything is deleted, that it has to be revoked first so the CRL and the OCSP responder carry the withdrawal, and offers to revoke and delete in one step. The refusal used to arrive after the fact, as a failure message, from both the list page and the detail window.

### Fixed
- Delivery history grew without end. Every webhook delivery, deployment delivery and notification log entry was written once and deleted by nothing: no retention rule, no scheduled task, and not even deleting the webhook it belonged to, which left its whole history behind pointing at an identifier that no longer named anything. On one instance three months of ordinary use had left 47 MiB of webhook payloads, about two thirds of the database, because a payload carries the certificate it describes. Finished rows are now removed past a window that an administrator can change, thirty days for the ones that were delivered and ninety for the ones that failed, since a failure is what gets opened when someone asks why a notification never arrived. A delivery still owed is never removed, whatever its age, and a window set to zero keeps that kind for ever.
- An upgrade logged `Found 1 pending migration(s)` and then went quiet, and the lines naming the migration and confirming it appeared only at the next shutdown, attributed to the process that had already finished. The migration had run; the progress line carries no newline of its own, so an unflushed stream left the journal holding it. The runner now writes each line through (#350, reported by @JoseGoncalves).
- A certificate asked for three years came back valid for ninety days. Five example issuance policies were seeded active and without a scope on installations upgraded from an older release, and their ceilings contradict each other, so once the rules started being applied at issuance the lowest of them capped every request. The examples an administrator never adapted are switched off; anything renamed, given a scope, rewritten or created by hand is left as it is.

---

## [2.230] - 2026-09-15

### Added
- Certificate exports in PEM, PKCS#7, PKCS#12/PFX and JKS now omit the self-signed Root CA by default while retaining intermediate certificates, with an explicit **Include Root CA** option for packaging and import use cases. The option is also honored by account and user-certificate exports; deployment fullchains retain their previous complete-chain behavior. Issuer reconstruction now normalizes AKI/SKI identifiers and verifies signatures, so homonymous CAs and self-issued rollover certificates cannot produce the wrong chain

### Security
- A bundle protected by a one-character password was accepted. The export dialog has required eight since it was written, so the rule only held for someone using the screen; the authority route next to it required four, and was the only one with an upper bound at all. One rule now applies to all six routes and is published so the screen reads it rather than repeating it.
- Filtering a certificate listing by a status spelled with a capital letter returned every certificate, revoked and valid alike: no branch matched, the condition list stayed empty and the filter was skipped. The same parameter on the user certificate listing returned nothing while reporting an unfiltered total. A status that is not recognised is now refused rather than answered with something else.
- Importing users from a file silently rewrote an unknown role to the least privileged one, so accounts created for people whose job is to read the audit trail could not read it. The single-user route refuses an unknown role; the import now does too.
- The machine-readable API description the server serves returned an error, and a second description checked in beside it had frozen two years of releases ago: it named 43 routes of about 370, seven of which no longer exist, and contradicted the code on roles, key algorithms and revocation reasons. The served one works again and is versioned from the release; the frozen one is removed rather than left to be handed to a client generator.
- A button showing its loading state was not actually disabled: the property that blocks it was set and then overwritten by the caller's own properties, so it only looked blocked. It was still reachable by keyboard and by pressing Enter in the form, which meant a second import, a second deployment binding or a second key export on a double press.
- Copying a value announced success whether or not anything was copied. The browser's clipboard is unavailable over plain HTTP, which an on-premises installation commonly uses, so the confirmation appeared over an empty clipboard; in one place the opposite happened and a freshly rotated secret, shown once, was reported as failed after it had been saved.
- A certificate's name was used verbatim to name the file an export is downloaded as, including exports that carry a private key. It is now sanitised.
- A warning about expiring certificates could appear over the login screen after signing out, and an error from a closed window after it had closed.
- Two certificate authorities naming each other as parent made the server walk between them for ever. The parent link is a plain text column with nothing to forbid a loop, and ten places followed it, eight of them with no guard at all: exporting such an authority filled the disk with a temporary file, and the worker configuration read at startup could not finish, so the service would not come up. One bounded walk is used everywhere now.
- A Common Name was treated as a host name whenever it contained a dot, so `Example, Inc.` was issued as a DNS name and an accented name answered a server error. The rule that decides whether a Common Name grants a DNS identity now requires it to look like a host name.
- Six listings capped the number of rows from above and not from below, so a negative limit returned everything on SQLite and an error on PostgreSQL. One of them exports the audit trail.
- A validity of `true` was accepted as one day rather than refused, since a boolean counts as a number. The enrolment paths already refused it.
- The legacy OPNsense importer wrote private keys to the database unencrypted where the live route encrypts them.
- A DNS provider's credentials came back in the response to a connection test, and in the application log. Some providers put their key and token in the URL, and a network error carries that URL into its message, which the test route returned verbatim; only 5 providers of 50 masked anything, and none masked it on the error-response path. Every provider now redacts and bounds what it reports, including tokens obtained at runtime.
- Creating an ACME account accepted any key type without checking it. Asking for EC-P521 quietly produced a P-256 key, an unknown label produced RSA-2048, and an absurd RSA size was generated for real, which is a way to hang the server. The label is now refused unless it is one the installation supports, as the neighbouring settings route already did, and an RSA key above 8192 bits is refused everywhere.
- A certificate signing request rejected for a weak hash said only that its signature was invalid on the ACME paths, while the enrolment protocols named the hash. The diagnosis is shared now, and what is parsed is bounded.
- Exporting a user certificate handed over its private key to anyone allowed to see the certificate: the route asked for no private-key permission and included the key by default, so the operator role could take any user's key and skip the approval-gated key recovery flow. Taking somebody else's key now needs that permission; taking your own is unchanged.
- Audit entries written outside the audit service were never sealed, and the integrity check stepped over an unsealed entry and restarted its chain there, so it reported a valid ledger across every gap. All eight writers now go through one place that seals the entry, and the check reports what it cannot attest.
- An audit entry commits the session it is written on, so an entry written before the change it describes decided whether that change survived. Twenty-three places had it that way, in deployment, CRL generation, certificate and authority deletion, ACME, webhooks, single sign-on, Microsoft CA and the database reset; a test now holds the order. Three refusals of the same family remain open where the change is staged inside a called function, one of them reachable by a certificate client.
- A single sign-on login for a disabled account no longer writes to that account on its way to being refused. The stable external identifier is bound once and decides whose account it is, and binding it while the account was off would have handed that account to whoever held the identifier when it was switched back on.
- Cloud metadata endpoints were reachable through the guard every outbound request goes through: Oracle Cloud's and Scaleway's were missing from the deny-list, and five of the six ways to write an IPv4 address as IPv6 were not read at all. All six forms are now read, including every layout the NAT64 local-use prefix allows, and a reserved byte an attacker controls no longer switches the check off.
- The two OPNsense import routes checked one address and connected to another. The port came from the request body unexamined, so `443@169.254.169.254` turned the checked host into a user name; the routes also followed redirects and resolved the name a second time at connection. They now check the address they will request, refuse a redirect, and hold the connection to the addresses that were checked.
- Restoring a backup behaved differently depending on which page asked. The settings page skipped the migration lock and the pending backend switch, accepted a `mode` it did not honour, and answered an empty archive as a restore. Everything after the archive is read is now shared between the two pages: recording it, asking for the restart, and what is handed back.
- Deleting a local ACME account left its authorizations and challenges behind on SQLite and failed outright on PostgreSQL: two of the three deletions compared a protocol identifier, which is text, to a numeric key. All three now match on the identifier, and an authorization is found whether it names the account or only its order.
- A zone served by the built-in ACME server could be bound to an authority that cannot sign: the locally served mapping checked two of the six reasons an authority is unusable. Issuance then refused the order without failing it, so the client retried for ever. Both mapping tables now ask the same question.
- Testing whether an OAuth2 authorization endpoint is reachable followed redirects and resolved the address a second time at connection, so the cloud-metadata check saw only the address that was typed. The test now connects to the addresses it checked and does not follow redirects; the status reported is the first answer rather than the end of a chain.
- An administrator who was not the requester could not collect a recovered key, although the rule is "the requester or an administrator". Two functions of the same name take their arguments in opposite orders and this route called one the way the other expects, so the administrator half answered no to everyone.
- Seven listing routes did not bound the page size they were asked for. Three had no ceiling, so one request for a million rows loaded the whole table; four had a ceiling and no floor, and a negative row limit means no limit at all on SQLite while PostgreSQL refuses the statement. All seven now clamp at both ends, and a test refuses the next route that does not.
- Deleting a certificate could leave the row behind with its files already gone: the audit entry was written between detaching the references and committing the deletion, and its own rollback put them back after the disk had changed. The deletion is recorded once it has committed.
- Changing a certificate authority's CRL schedule was announced as done when the audit entry describing it could not be written, because that entry is what committed the change. The same inversion is corrected in CRL generation, delta CRL generation, installing an externally signed CRL, two ACME paths, single sign-on role synchronisation, and a webhook refusal that persisted the address and signing secret it was refusing.
- Creating or changing a deployment target was announced as done when the audit entry describing it could not be written, and the answer carried an identifier for a target that is not there. Every route of that page now writes the row first; deleting a target, deleting a binding and running a connection test had the same inversion.
- The two routes that delete a signing request would delete an issued certificate just as readily: same table, same identifier counter, no check that the row was a request. They also ask for a permission the operator role holds while it does not hold the right to delete certificates, so a valid certificate could leave the instance unrevoked. Both now act only on requests.
- Applying a managed certificate to HTTPS wrote the stored private key to disk without decrypting it, so on an installation with a key-encryption key the server received ciphertext over a backup of its working key and HTTPS did not come back after the restart. Both paths now read the key the same way, and a key that cannot be read refuses the change.
- Eight routes announced a success for a write the database had refused: `safe_commit` answers a pair and these tested the pair itself, which is always true, so the error branch could never run. One of them returned a 201 with the one-time HMAC key of a credential that does not exist. A test now refuses the next call site written that way.
- A restore could hand back an installation's own secrets in the clear. Five columns keep a secret without a property over them, so nothing re-encrypted what the archive carries: the key of an account at an external certificate authority, the SSH key a deployment authenticates with, a SCEP challenge password, an Intune client secret and a webhook signing secret each went into the database readable, on a server that had them encrypted the minute before it restored its own archive. The manifest now records, for every secret that is a plain column, whether the application reads it as it stands or keeps it encrypted and under which key, and the restore puts each one back the way its column holds it. A secret added later that says neither fails the test suite rather than picking a side on its own
- The private key of the certificate UCM presents to a Microsoft certificate authority was archived as the source had encrypted it, so a restored connection held a key no key of the target could open and the authority could never be reached again. It travels like the two passwords beside it now, decrypted into the archive and encrypted again with the key of the server restoring it
- Restoring an SSO provider, an SMTP configuration or a DNS provider wrote its credentials to the column underneath the property that encrypts them: the OAuth2 client secret, the LDAP bind password, the mail account password and the DNS API credentials landed in the database readable, so restoring an archive quietly removed the at-rest protection of the very installation that had taken it, and nothing said so. Every secret now goes back through the property the model declares, which re-encrypts it with the key of the server restoring it
- Several secrets left an installation as the ciphertext of the installation that wrote them. The export decrypted the layer that holds most of them and not the one that holds the rest, so the upstream ACME account key, its EAB credentials, the SCEP challenge password and the deployment SSH key travelled as values only the source could ever open: the archive looked complete, and the restored integration had no usable credential. Both layers are read when the archive is written, and a secret that does not open at the source stops the backup instead of being carried as if it were the secret
- A backup archive's header was not covered by its authentication tag: only the four magic bytes were, so the announced format version, the backup type, the UCM version, the creation date and the whole key-derivation profile could be rewritten in place without the archive being refused. Archives are now written in a new container version whose entire canonical header is the authenticated data, and any edit to it is reported as a wrong password or an invalid file. Archives in the previous format are still restored, under every bound described below
- The key-derivation parameters were read from that unauthenticated header and handed to Argon2id or PBKDF2 unchecked, before anything had been authenticated: a file of a few hundred bytes could ask for terabytes of memory or billions of iterations, and take the worker down with it. A restore now accepts only the profiles UCM emits, each within a fixed range (memory, parallelism, time cost, iterations, output length), and refuses a salt or a nonce of the wrong size, before deriving any key
- Reading a valid archive could still exhaust the server: its compressed payload was expanded in one go with no ceiling, and its JSON parsed with no limit on nesting or object count, so a hundred kilobytes could become tens of gigabytes. Decompression now runs in bounded chunks, capped both absolutely and relative to the compressed size, and the payload's nesting depth and object count are checked before it is parsed
- Listing the encrypted backups, downloading one and reading the backup history required only `read:settings`, a permission the operator role holds, while creating and restoring an archive required `admin:system`. An archive carries every private key and every secret of the installation, and its password protects the file, not the right to obtain it: the three routes now require `admin:system` on both the system and the settings API, and the backup tab is hidden from the roles that no longer hold it. The automatic backup switch, its frequency and its retention were missing from the administrator-only settings as well, so an operator could shorten retention through the general settings and let the daily task delete the archives the dedicated route protects
- A data migration checked whether the target database was empty by counting rows in three tables, one of which has not existed under that name for years, so a target holding certificates, templates, HSM keys or anything else was accepted and written over. Every table of the target is now inspected before anything is created: a single row anywhere, a table belonging to another application, or a UCM table missing columns refuses the migration and names what it found
- The full database URI, password included, was recorded in the audit trail, in the application log and in the syslog stream on every backend switch and data migration, where every role holding `read:audit` could read it. The URI is now redacted wherever it is recorded or returned, in the authority as well as in a `password=` query parameter, and so are the driver errors that quote the URI they failed on
- Client certificate authentication never engaged on a PostgreSQL installation: the worker read the setting straight from a SQLite file that does not exist there, so the listening socket asked for no client certificate whatever the interface showed. The same read decides the TLS cap Windows enrolment clients need, and both are now read on either backend
- Turning the ACME server off in the settings turned nothing off: the key was written by the settings page, read back by that page and by the dashboard tile, and consulted by no endpoint under `/acme`. Every ACME endpoint now answers 503 while it is off, as EST and XCEP already did
- Deleting a user certificate removed two rows and nothing else: its certificate and key files stayed on disk, and the approval requests, deployment bindings, ACME orders and revocation records kept pointing at a row that was gone, which PostgreSQL refuses outright. It now takes the same path as every other certificate deletion
- Two bulk delete routes read their list of identifiers without checking it, so a JSON string was iterated character by character and a list of any length became that many transactions and audit entries. Both now use the cap of 100 the other three have always published

### Fixed
- Eight relations were restored as the number they had on the installation the archive came from. The authority that signs a locally served ACME zone, the group owning an SSH certificate, the certificate an ACME order renews and the one it reuses a key from, the role a custom role inherits, the certificate and the request behind a Microsoft CA record, and the account that created an HSM provider each landed on whichever row happened to hold that number on the target: a zone signed by another authority, a certificate owned by another team. Where the column is required, PostgreSQL refused the row and the whole restore with it. All eight carry the identity of the row they name now, and a numeric foreign key that the manifest neither resolves nor explains fails the test suite
- A required relation the target cannot place ended the restore on a constraint violation naming a table and nothing else. It is now refused before anything is written, naming the section, the column and the row the archive points at but does not carry
- Two accounts at the same certificate authority under the same mailbox, which UCM allows on purpose, were one row to a restore: they were told apart by nothing but the address and the authority, so the second overwrote the first and any order pointing at the one that disappeared was attached to the one that remained. The name the operator gave each account is part of what identifies it now
- Restoring as a replacement removed the ACME accounts before the orders that point at them, which PostgreSQL refuses outright. The order the rows are removed in is read from the tables themselves rather than from the relations the archive resolves, which are fewer on purpose
- The seven notification settings were declared as though the table held a single row, so a restore through the generic path would have applied all seven onto one of them and left the six others as the target had them. They are identified by the kind of notification they configure, which is what the table already requires to be unique
- Any value identifying a row was read back as a date if it could pass for one, so a template named `20260914` and one named `2026-09-14` were the same row to a restore, as were two spellings of the same serial number: one of the two was lost and the archive's row was applied over the other. Only columns that hold a moment in time are read that way now
- Nine sections of an archive were put back by hand-written restorers that set a chosen few columns, and only onto rows they were creating. An SSH authority, a Microsoft connector, an HSM provider or key, a scan profile, an issuance policy, an ACME domain or an SSO provider this installation already held was counted as restored and left exactly as it was: it took the archive's name and rules while keeping the authority, the template, the approval group or the DNS provider the target happened to point at, and the WinRM password of a Microsoft connection was on no list at all and was lost at every restore. What those lists did write into a new row, they wrote with the source's own numeric keys, leaving the repair at the end of the restore to correct them: SQLite enforces no foreign key so the repair arrived in time and nobody was any the wiser, while PostgreSQL refused the insert as it happened and took the whole restore with it. All of them now go through the manifest, applied to a row already here exactly as to a new one, with each reference resolved against the rows the same restore has just created
- An order placed with an external certificate authority came back pointing at the wrong account. The link to the account at that authority is a number, and it was restored as the number the source held, so it landed on whichever account happened to carry it here, or on nothing: the renewal was then attempted against another provider entirely. It travels with the identity of the account it names, like every other relation
- A configuration an installation holds one of, such as the Active Directory connector, was added beside the one already there instead of replacing it. Its identity is its primary key, which means nothing outside the installation that issued it, so the restore found no row to update; an instance restored twice ended up with two connectors and used whichever the query returned first. The single row is now recognised for what it is
- The Intune client secret of a SCEP profile read back as no secret at all whenever it was not stored encrypted, which is the case on an installation running without at-rest encryption and on every profile a restore puts back, since the archive carries secrets in the clear so they survive a change of database key. Enrolment through Intune stopped working without a word. The value is now read for what it is, encrypted or not, as the challenge password beside it already was
- A restore put back six columns of an account and dropped the rest. The manifest declares far more and the export has carried them since the archive became manifest-driven, so an account came back without its MFA secret, without its backup codes, without the SSO identity that binds it to its provider and without the custom role that grants it anything beyond its base rights: the operator signed in again, if they could, to an installation that had quietly forgotten how to verify them. Every column the archive carries is now applied, and a secret goes back where the application reads it from, which for the MFA secret is the column itself
- Restoring onto an installation that did not already hold the rows an archive points at was impossible. References were resolved against an index of the target taken before the first write, which is the point of building the plan first, but a section can point at a row the same restore creates a few sections earlier: six of them (role permissions, group memberships, WebAuthn credentials, deployment bindings, template pins, key recovery requests) resolved to nothing, and since those columns are required the whole restore died after having written everything before it. The index of the sections a section points at is now rebuilt just before its rows are applied
- The pass that makes a restore a replacement deleted the rows the restore had just created. It compared the identity the archive carries with the identity the rows have here, and for a section identified by what it points at (a template pin is the pair authority/template, a deployment binding the pair target/certificate, an approval request the pair certificate/date) those are the source's numbers on one side and this installation's on the other: the row was written and removed again, and the section came out of a restore empty without a word. The archived identity is translated through the plan before being compared
- A section identified partly by a timestamp was restored twice and then emptied: the archive carries a timestamp as an ISO string with a `T` in it and the database hands back a value whose text form uses a space, so the two never matched, no existing row was ever found to update, and the duplicate was then pruned as a row the archive did not hold
- Five sections were named as restored and nothing wrote them: the audit log, the discovery results, the Microsoft CA request history, the scan runs and the SCEP request history were exported, counted among the sections applied and never put back. An operator who asks for the history in their archive is asking to get it back
- The mirror of a private key was written in place, truncating the file before writing it, so a failure partway (a full disk, a read-only mount) destroyed the key that was there while the caller reported a success. It is now written to a temporary file in the same directory, fsynced, and renamed over the mirror. The certificate and CSR files a restore materialises are staged with the rest and published once the transaction has committed, instead of being written in place where a later failure left them holding the archive's content while the rows had gone back
- A scheduled backup that succeeded could be recorded and audited as a failure. Writing down what the run did was guarded around its commit alone, so a failure in the read or the insert before it escaped to the caller, which reported a backup that is on disk and readable as a failed one, and then recorded that second failure in place of the first. The report is a report: losing it no longer changes what the run actually did
- A malformed archive was answered differently depending on which restore endpoint it reached, and neither answer said what was wrong with it. The service names the section it refused, the route replaced that with "Invalid restore parameters", and the same file came back as 400 on the system API and as 500 "Restore failed" on the settings API. Both now answer with the refusal the service wrote, and a file too small to be an archive, an archive carrying a number no column can hold, or one whose section is not the shape it should be, are each named for what they are instead of arriving as a server error
- A row whose identity the archive did not carry was announced as restorable and then broke the insert it could never have satisfied, so the transaction died on a constraint violation with nothing naming the row that did it. Where the column requires a value, such a row is now refused while the plan is being built, before the first write, naming the section and the position; where the column tolerates one, the row is still restored as a new row with the warning it always had, so an installation carrying rows older than the column that identifies them stays restorable
- A value the column could not hold was restored anyway on SQLite and refused by PostgreSQL, so the same archive succeeded or failed depending on the backend underneath. Integer and numeric columns are now coerced and range-checked like dates and booleans, and a value outside what any backend stores is named with its column
- An archive carrying nothing but its own metadata was announced as "restored successfully", and the restore then revoked every session and asked for a restart over a file that changed not one row. The answer now says the archive carried no data, and nothing is revoked
- A restore said nothing about the records it knew could not sign. A private key that is not its certificate's is recorded when the archive is written, deliberately rather than refused, because the state an administrator needs to repair has to be saveable; the restore had that list and reported a clean success anyway, leaving an authority that signs certificates nobody can verify. The list now travels into the result, the log and the answer the operator reads, and archives written before it was carried in the metadata are read from the rows instead
- Registering both spellings of a zone was refused for locally served domains and accepted for the ones mapped to a DNS provider, where only one of the two could ever be reached and the screen showed both. The DNS-mapped table is guarded the same way now, and a domain the format check would refuse comes back as a bad request rather than as a conflict (#352, reported by @gb-123-git)
- A domain registered with its wildcard spelling matched nothing at all. Both mapping tables accept `*.custom` on the way in, and neither could find it again: the lookup removed the wildcard from the domain it was asked about, then compared the result to the stored text, so the entry never matched, not even itself. Orders for that zone were signed by the default CA, validated against the default DNS provider, and challenged despite an auto-approval, while the mapping on screen said otherwise. Both spellings now name the same zone at every level of the hierarchy, the most specific entry decides, and registering the second spelling of a zone that already has one is refused instead of creating an entry nothing would ever reach (#352, reported by @gb-123-git)
- A data migration between SQLite and PostgreSQL could report success while losing data. A table or a column the target did not have was logged and skipped, and the migration still finished as a success; whole tables were read into memory before a single row was written; the tables were read one after another while the instance kept serving requests, so a certificate issued between two of them arrived without its issuer; the snapshot of the source reported "the dump failed" and "there was nothing to dump" the same way, and the caller checked neither. The migration is now a sequence where every step can stop it: the target must be empty, the source must satisfy the foreign keys the models declare, a snapshot must be taken and read back, the schema must be created and checked, every table and column must be copied, and six checks must pass on the result. Anything that cannot be copied refuses the migration instead of being skipped
- Nothing verified a migration once it was done. Row counts are now compared table by table against what was read under the snapshot, foreign keys are checked with an anti-join on both backends (the bulk load runs with enforcement off, so nothing was checked as the rows arrived), unique constraints and indexes are checked for values they would have refused, PostgreSQL sequences must not be left behind the data they were reset for, the schema must hold every table and column of the models, and a bounded sample of every encrypted column must still decrypt. Any one of them refuses the switch, and what could not be checked, such as a partial unique index, is named rather than counted as verified
- The source was read table by table from a live database. It is now read through a single consistent view: a verified snapshot on SQLite, a REPEATABLE READ transaction on PostgreSQL, with rows streamed and inserted in batches so memory does not grow with the size of the installation. Rows written to the instance after that view was fixed cannot be on the target, so the migration counts them and says so instead of reporting a clean success
- A migration ran with nothing to fall back on. A snapshot of the source is now required and read back before the target is touched: a SQLite copy is taken through SQLite's own backup API and reopened read only, a PostgreSQL dump is listed back with pg_restore, and a snapshot that fails either check is removed rather than left looking like a restore point. Snapshot names carry a UUID and are created exclusively, so two migrations starting in the same second cannot overwrite each other's, and the refusal now carries the reason, a full disk or a pg_dump older than the server it is dumping, instead of a line in a log nobody had reason to read
- Auth, RBAC, SSO and MFA were copied to a new backend one table per transaction, and the switch was reported as a success as long as the users table alone had made it: an administrator could land on a backend holding their account but none of their group memberships, their custom role or their SSO provider. The copy is now one transaction whose tables are ordered by the target's own foreign keys, so a PostgreSQL role that cannot disable constraints no longer fails on the first child row, and any table that cannot be copied aborts the switch
- Nothing serialised two backend switches. They now take one lock for the whole operation, and a switch that has written the configuration but whose restart has not happened yet refuses the next one until the service comes back. The lock also covers a restore, which rewrites the entire database a migration would be reading through
- The configuration file was rewritten in place with a truncating write, so an interruption destroyed the variables the change had nothing to do with, the encryption key among them. It is now written to a temporary file in the same directory, fsynced, given the original mode and owner, renamed into place and read back, with every other line keeping its text and its position; a re-read that does not match, or a restart that cannot be requested, puts the previous content back and refuses the switch. Rotating the session secret goes through the same writer and takes the same lock, since it edits the same file. A database URL containing a character the configuration reader would expand is refused before it is written rather than after the service fails to start with it
- Under Docker the migration copied the data and returned an instruction. It now returns the same proof the native path acts on before restarting itself: the snapshot, the row counts, the six checks, the columns knowingly left behind with how many values each one held, and the rows that reached the source after the snapshot was taken
- Backup retention pruned by age alone, which fails in both directions: a fortnight of failed backups with a seven-day retention left nothing to restore from, and daily backups of a growing instance filled the filesystem without ever tripping a date. Three limits now bound it: the most recent archive that still matches what was recorded when it was written is always kept, a minimum number of archives is kept whatever their age (two by default), and an optional ceiling on the room they may take removes the oldest first. None of them protects an archive proven to differ from what was written, and none is enforced to the point of removing the last restore point
- The backup schedule reported when the task last ran, which said nothing about whether an archive came out of it: a schedule could look healthy with no backup anywhere. It now also reports the outcome of the last unattended run with its reason, and the age of the most recent archive that can be proven whole, both kept across restarts so any worker gives the same answer. The cadence is stated for what it is, an interval since the last run rather than a time of day, in the API and next to the setting
- A restore wrote as it read: entities were committed before the sections depending on them had even been parsed, files were written halfway through, and a failure in a late section left the instance neither in its previous state nor in the archive's. A restore is now one transaction, decided before it writes: the archive is validated whole, each archived row is matched to the row it is here by a stable identity (a username, a reference, a fingerprint) rather than by the source's numeric id, and only then is anything applied. Files are staged while the transaction runs and published atomically once it has committed, restoring their previous contents if a publication fails partway
- A restore is a replacement again, as the documentation has always described it: the rows a section held on the source are what it holds afterwards, so restoring after a compromise removes the account, the API key or the client certificate added after the snapshot. Only the sections the archive says it describes are replaced, so an archive of the authorities alone leaves the users and the settings untouched, and an archive carrying no users is refused rather than emptying the account table. A merge mode is available under that name for adding one archive's rows to a live instance
- Settings kept encrypted at rest, the scheduled-backup password among them, were either skipped by the export or carried as ciphertext bound to the source's database key: a restored installation lost its unattended backups without a word. They now travel in the clear inside the archive, like every other secret, and are re-encrypted with the key of the server restoring them
- The sections the export learned to carry are now restored too: webhook endpoints, deployment targets and bindings, SCEP profiles, the Active Directory connector, ACME client accounts, role permissions, group memberships, WebAuthn credentials, template pins and key-recovery requests. Their secrets are re-encrypted with the key of the server restoring them, so an archive from another installation arrives usable. An archive from a newer UCM carrying a section this version does not know is reported rather than passed over
- A restore left the sessions opened before it valid, and the caches holding the certificate authorities, the OCSP responses and the SSO discovery it had just replaced: the previous state kept answering under identities that no longer existed. Restoring now revokes every session, in the database and on disk, clears ten caches that hold identity or PKI state, and asks for the restart the workers need
- An offline authority's revocation list is signed next to its key and uploaded. The distribution point regenerated it locally on every request instead, taking the generation lock and logging a failure each time; it now serves the list it holds
- Three pages offered actions the API refuses. Discovery scans and scan profiles require an administrator scope no role carries outside the wildcard, and pinning a template to an authority requires two permissions where the page checked one, so an operator saw buttons that could only answer 403. Re-keying a request as a certificate was offered to principals who cannot write certificates, and led to a page where nothing happened
- A restore listing the sections an archive holds that this version does not apply joined every one of them into its message, and wrote "sections" for a single one. The list is bounded like the one beside it now
- One confirmation on the groups page was written in English whatever the interface language
- Four places still computed "days until expiry" with their own rounding, one day short of the value the rest of the application publishes. The expiry pass was one of them, and it gates its webhook on a positive count, so the last day before a certificate expired emitted nothing at all
- The browser recomputed the same count in thirteen places, and its shared helper rounded the opposite way from the server, which moved a certificate between the 7-day and 30-day bands depending on which screen showed it
- Tables did not refresh when somebody else made the change: the toast arrived over a list that still showed the old state until a manual reload. A server event now refreshes the pages that display it, and a socket that reconnects after an outage reloads them rather than staying on what it held
- Twenty loads that failed were swallowed whole: the panel stayed empty and the console said nothing, so the only way to find out was the network tab. They now leave a trace, without a wall of toasts on a page that fires fourteen loads at once
- Timestamping, certificate download, SSH host setup and the Windows enrolment endpoints shared one rate-limit bucket with the whole admin API, so a machine client and the interface spent the same quota. Each now has its own, at the rate the other protocol endpoints use
- Four more pages reload when the change was made elsewhere: signing requests, revocation lists, users and groups. They showed the state they had loaded until somebody pressed refresh
- A redirect was where a validated outbound request stopped being one: the first host was resolved, checked against the cloud-metadata deny-list and pinned, then the upstream answered 302 and the redirect was followed to an address nobody had looked at. Every hop now goes through the same check, a loop is cut, and the OAuth2 token exchange of a custom mail provider takes that path
- Following a redirect handed the operator's credentials to whoever answered it: a webhook's bearer token, a mail provider's OAuth2 secret in the body, an integration's key under whatever name it uses. A hop that changes origin is now a bare GET: body, query and every header but a small harmless set are left behind
- Client certificate authentication also stayed off when the database was briefly unreachable at startup. The last working configuration is kept instead, and the read no longer waits forever on a server that does not answer
- Reports and exports still counted the days their own way, so a certificate expiring within the day was missing from the PDF and from the expiry pass. Six more places now publish the same number as the rest of the application
- Revoking, renewing, exporting and signing in bulk had no ceiling on the list of identifiers, where deleting did. All of them cap at a hundred per request, and the screens split a larger selection instead of having it refused
- Deleting a user certificate withdrew its access to UCM and nothing more: it stayed valid for every other service trusting the same authority, with nothing on the revocation list to say otherwise. It is now revoked on the way out, and a certificate that cannot be revoked is not deleted
- A backup was written by twenty-seven hand-written exporters, so whatever nobody remembered to add was simply absent from every archive: webhook endpoints, deployment targets and their bindings, SCEP profiles and their Intune settings, the Active Directory connector, ACME client accounts with their upstream key and EAB credentials, the permissions of custom roles, the pins between an authority and its templates, WebAuthn credentials, and, inside sections that were exported, a user's MFA secret, backup codes and SSO identity, an authority's name constraints, policy constraints, path length, CRL cadence, SIA and HSM link, a certificate's subject key and authority key identifiers, UPN name and renewal history, and every OAuth2 credential of the SMTP configuration. What a backup carries is now declared in one manifest, every column of every model is exported unless the manifest records why it is not, and the test suite fails when a model gains a table or a column nobody decided about. On a working installation this recovered seventy-seven webhook endpoints, sixty-one template pins and three ACME client accounts that no previous archive contained. The export is ahead of the restore for the sections that are new, so a restore now names what it carries but does not apply, in its answer and in the log, instead of reporting a complete success
- Secrets left an installation as ciphertext bound to its database key, so an archive restored elsewhere produced integrations with credentials nobody could read. Each secret is now decrypted as the archive is written, protected by the archive's own encryption, and a secret that cannot be decrypted at the source stops the backup instead of travelling as an unusable value. Relations are exported with the identity of the row they point at (a username, a name, a reference) beside the numeric key that only means something on the source
- A backup now describes what it holds: the schema version it was written with, the database dialect the source was actually running (the metadata claimed SQLite whatever the server used), the sections it carries with their row counts and a digest each, the sections excluded on purpose, and any record whose stored private key is not its certificate's (recorded rather than refused: a backup has to stay possible precisely when something is wrong). A restore refuses an archive whose schema is newer than the one this server reads, and one whose sections are short of the counts the archive announces, in both cases before writing anything, and says which of the two it was: a refusal used to come back as `Invalid restore parameters`, which left no way to tell an archive from a newer UCM from a corrupted one. A corrupted archive is now named as such too
- A backup could be announced as successful while missing what it was meant to hold: any exporter failure, a table that could not be read, an unexpected column or a private key that could not be decrypted, was logged and replaced with an empty section, so the archive silently lost users, certificate authorities or secrets and only said so on the day it was restored. Such a failure now aborts the backup and names the section that failed. A private key that cannot be decrypted is no longer archived in place of the key, where the restore treated it as the key itself and produced an authority that could no longer sign
- A scheduled backup reported success whatever happened. A creation error, a missing password and a schedule timestamp that could not be saved were all recorded as a completed run, leaving the scheduler view green with no archive anywhere, and a backup password that no longer decrypted was used as the password itself, producing archives that the configured password cannot open. Each run now reports what it did, the scheduler view separates a failed run from one skipped on purpose, and a backup whose timestamp cannot be saved fails instead of repeating every minute until the disk fills
- Backup retention could delete the last usable archive: it ran on a timer of its own and pruned by age alone, so a long export outage, a lost encryption key or an unset password, ended with no restore point left. Every archive is now read back after it is written and recorded with its size and digest, and retention keeps the most recent archive whose bytes still match that record, whatever its age; archives written before these records existed are kept in the two most recent, since nothing proves them either way. A backup that does not read back as it was written is reported as a failed backup instead of being listed as one more restore point. All backup creation endpoints now honor the configured backup directory rather than forcing the default location
- The gunicorn access and error logs were never rotated on a Debian or RPM install and grew until the filesystem filled, the access log first on a server answering ACME and SCEP polling. Both packages now install a rotation configuration at `/etc/logrotate.d/ucm`, daily over fourteen generations, all compressed but the most recent, which asks gunicorn to reopen its files rather than reload it: a reload restarts the worker and drops every open WebSocket. The application log keeps rotating itself as before, on every kind of install, and a container is unaffected since it writes to standard output. The documentation described this file, a retention policy and a database optimiser log that no package had ever shipped (#350, reported by @JoseGoncalves)

## [2.229] - 2026-09-12

### Fixed
- The service logged two errors at every start, `Control server error: [Errno 30] Read-only file system` then `Control server error: no running event loop`, without any other effect. The bundled gunicorn opens a control socket in the working directory by default, and the unit keeps that directory read-only. UCM never uses that interface, so it is now disabled in the gunicorn configuration shared by the Debian package, the RPM and the container image (#349, reported by @JoseGoncalves)
- The container image carried the whole frontend source tree, its build-time dependencies included, close to 340 MB the server never reads: it serves the built interface only, which is what the image now holds. The image also created its data directories from a brace pattern the shell of its base image does not expand, leaving one oddly named directory that the entrypoint worked around at every start. A package or an image built from a working copy no longer carries what that copy holds outside version control either, the database, the sessions and the private keys under the backend data directory among them

## [2.228] - 2026-09-11

### Security
- A certificate request signed through ACME, EST, WSTEP or the Sign CSR action could carry extensions only the issuer may set: its own CRL Distribution Points, Authority Information Access and Certificate Policies replaced the CA's, and a Microsoft SID security extension chosen by the requester was copied onto the certificate (the strong certificate mapping bypass KB5014754 closes). The shared signing path now takes only Subject Alternative Name, Key Usage, Extended Key Usage, Basic Constraints, TLS Feature and OCSP No Check from a leaf request and sets everything else itself, as the SCEP path already did with a stricter list; sub-CA requests signed by an operator are unchanged. A request that already carries the Microsoft template extension or a Must-Staple flag no longer fails with a duplicate extension; Key Usage on a leaf is always critical and Subject Alternative Name is critical when the subject is empty (RFC 5280)
- Any authenticated user, the read-only viewer included, could download another record's private key through the mTLS PKCS#12 export: the export resolved the certificate by serial number alone, and enrolling a PEM never checked whose certificate it was. Every route that joins an enrolment to a certificate (the mTLS account export, and the user certificate detail, export, revoke and delete routes) now resolves the certificate that was enrolled (byte-identical certificate, else its fingerprint, SHA-1 or SHA-256, else serial and issuer together, the serial read from the certificate itself). Enrolling a certificate that no CA of this server issued is refused, so a serial number cannot be squatted, and the certificate login refuses a certificate whose fingerprint differs from the enrolled one. Importing a user certificate whose key UCM holds is refused unless the caller created that record or is an administrator; assigning an existing certificate, and the list of certificates available for assignment, are limited to one's own records for non-administrators as documented; the mTLS routes validate the validity period strictly, fall back to the configured mTLS CA as intended, and look the CA up by id or reference without a type error on PostgreSQL
- The approval workflow could be skipped: an error while evaluating the issuance policies (a malformed `san` value in the request was enough) was logged as non-blocking and the certificate was issued without approval. Policy evaluation now fails closed, and a `san` value that is not a list of names is refused
- Every issuance path now refuses to sign outside the issuing CA certificate's own validity window and never issues a certificate expiring after the CA's. Signing a request through EST, WSTEP, ACME or the Sign CSR action did not refuse an expired CA certificate and could issue a certificate outliving it; the user mTLS certificate path ignored a CA taken offline and turned an expired CA into the issuer of a one-day certificate; and no path refused a CA certificate that is not yet valid. The same rule now applies to the issue form (checked before a request could be queued for approval), the approval workflow, SCEP, renewal, sub-CA creation, the timestamp signer and the OCSP responder renewal, with the reason reported instead of a server error
- The Authority Key Identifier of certificates issued by the issue form, the approval workflow, SCEP, in-place renewal, the timestamp signer and the OCSP responder renewal is now the issuing CA's own Subject Key Identifier, as on the other paths (RFC 5280). It was recomputed from the CA key, so for a CA whose identifier is not the standard hash of its key (an imported CA, an HSM or AD CS generated identifier) the certificate did not chain to its CA for strict validators; a renewal no longer drops the identifier silently on error
- Protocol renewals now authenticate with the certificate being renewed under one rule shared by EST, SCEP and WSTEP: it must be a certificate this CA issued and still holds, byte for byte, neither revoked (including a certificate revoked and then deleted) nor expired. EST re-enrolment accepted any certificate the TLS layer presented, so a revoked certificate, or one issued by another CA with the same names, was re-enrolled and even kept its extended key usages; SCEP renewal looked the signer up by decimal serial only, so a revoked certificate stored in hexadecimal, or revoked then deleted, could renew. A SCEP renewal must also keep the certificate's Subject Alternative Names, as EST and WSTEP already required. The renewed certificate's record is archived when the new one is issued, so it is no longer picked up again by automatic renewal, a renewal webhook is sent instead of an issuance one, and an EST commit failure is reported instead of being ignored
- In-place renewal (manual, in bulk and scheduled) now produces what issuance would. It copied every extension of the previous certificate: a Key Usage the key type cannot honour (keyEncipherment on an EC key, corrected at issuance since v2.222) survived renewal, CRL Distribution Points, Authority Information Access and the CPS policy stayed frozen after the CA's URLs changed or its CRL was disabled, and embedded Certificate Transparency timestamps signed for the old certificate were carried over. These are now rebuilt from the CA's configuration, the Key Usage is constrained to the key type, the key must meet the same floor as issuance (a re-signed RSA-1024 was accepted), the Certificate Transparency policy applies, and the certificate starts with the same clock-skew allowance as issuance
- A certificate whose private key the server does not hold (SCEP, EST, WSTEP and ACME enrolments, imports without a key) is no longer renewed in place: the renewed certificate could never reach the device, and superseding the serial the device still presents got that device refused by OCSP and the CRL. Manual and bulk renewal refuse with the reason, and the scheduler no longer selects such certificates
- The issuing CA of a certificate whose record does not name it is resolved by verifying the signature, no longer by name: a homonymous CA after a rotation, or a local CA merely sharing the Common Name of an external issuer, could re-sign the certificate. The record is then linked to that CA and the superseded serial is recorded under it, so the previous certificate appears on the right CRL
- Two concurrent renewals of the same certificate no longer leave a signed certificate that is neither stored nor revocable: the second is refused and asked to reload
- SCEP issuance applies the same defaults and template rules as the other enrollment paths: a request carrying neither Key Usage nor Extended Key Usage received a certificate with neither, usable for anything; it now gets the TLS defaults. A template bound to a SCEP profile can no longer grant an EKU that hands the enrollee authority over the PKI or a logon identity of its choosing (OCSP signing, timestamping, any purpose, Smartcard Logon), the same rule ACME profiles already enforced: the binding is refused, and a binding saved before this rule never issues such an EKU. The Subject Alternative Name is marked critical when the request has an empty subject (RFC 5280)
- Issuance paths made consistent with each other: restoring a CA key from an exported file refuses a key that is not the CA certificate's own, as the key import does; a request already holding a certificate is not re-signed in place through the AD CS connector, as the local Sign CSR action refuses it; the CA of an issue or Sign CSR request may be named by id or reference without a type error on PostgreSQL; the CA-only key usages of a template (keyCertSign, cRLSign) are dropped from templates, which describe end-entity certificates, and never land on a certificate issued from an older one; the Certificate Transparency policy (embedded SCTs, ct_required) now applies to the issue form, the approval workflow and SCEP as it did to the other paths
- ACME: the certificate.issued webhook is sent once per issuance instead of twice; a signing failure the request is not responsible for (CA offline or outside its validity window, signing key unavailable) leaves the order retryable and is reported as serverInternal instead of invalidating it as badCSR; the fallback used when no issuing CA is configured is a CA able to sign, chosen deterministically; an order naming a certificate that a previous order already replaced is refused with alreadyReplaced (RFC 9773)
- Two requests racing on the same object no longer both issue: signing the same CSR twice, finalizing the same ACME order twice or approving the same request twice from two workers now leaves exactly one certificate, the other request being told to reload
- Every spelling of an extended key usage in use (the templates page writes msSmartcardLogin, the seeded template and the XCEP policy smartcardLogon) resolves to the same purpose everywhere: a Smartcard Logon template created from the templates page issued no Smartcard Logon over WSTEP, and one written for WSTEP was refused by the issue form; the WSTEP template match and the XCEP policy use the same resolver as issuance, and an unknown name in a template is ignored instead of discarding the others
- Name constraints now cover every Common Name of a subject (only the first was checked), URI names (by host), directory names (the subject itself, as RFC 5280 prescribes) and UPN names (by domain); a constraint of one of these types used to be ignored when excluding and to refuse everything when permitting
- Issuance policy rules (allowed key types, maximum number of DNS names, maximum validity) now bind the Sign CSR action, the bulk signing and renewal as they bind the issue form and the approval workflow
- A certificate issued through the approval workflow now carries everything the request asked for: the subject e-mail address, URI and UPN Subject Alternative Names and OCSP Must-Staple were dropped, and it starts with the same clock-skew allowance as the issue form
- The certificate presented over mTLS to EST `/simpleenroll` and `/serverkeygen`, when the EST CA signed it, must be one the CA still holds, as for re-enrolment: a revoked, superseded or deleted certificate could enrol a new one for any subject (a certificate from another authority the TLS layer trusts is still accepted, RFC 7030). The mTLS login refuses a revoked certificate, whatever the proxy checked, even after the certificate record was deleted. Approving a queued SCEP request from the API now issues its certificate, which the client was polling for indefinitely (with the CA defaults: the profile's template is not applied to a manually approved request), and notifies webhooks of it. A SCEP renewal announces itself as a renewal to webhooks, and a certificate presented before its validity start is refused as such
- Enrolling a certificate for mTLS login is limited, for non-administrators, to certificates of records they created, whether or not the server holds the key: enrolling another holder's certificate mapped that holder's logins onto the enrolling account and blocked the real holder. A revoked certificate is refused, the same certificate is one enrolment whatever form its serial was stored in, and a certificate forwarded by the proxy is kept with the enrolment
- SCEP renewal no longer carries over the purposes no enrollee may hold (OCSP signing, timestamping, any purpose, Smartcard Logon) from the previous certificate; a template bound to a SCEP profile validated by Intune may still issue Smartcard Logon, Intune vouching for the requester's identity; WSTEP templates are capped the same way, Smartcard Logon excepted
- Auto-renewal covers the certificates the server can renew: the default sources now include certificates issued from the form and signed requests, and the settings page offers that source. The CA that really signed a renewed certificate gets the CRL carrying the superseded serial, and among several CA records for one key the one the certificate names is chosen
- Smaller consistency fixes from the review: the renewed OCSP responder record carries the identifier of its new certificate; an expired CA is skipped by the responder renewal job instead of being counted as a failure at every run; the timestamp signer refuses a CA outside its validity window before loading its key; a TLS Feature copied from a request is never marked critical (RFC 7633); the sub-CA creation names the parent in its refusal
- An issuance policy that requires approval now binds signing a stored request (alone or in bulk) and renewing a certificate: they are queued for approval like the issue form, and approving them performs the signing or the renewal. Administrators bypass as before; a renewal no renewal could honour is refused at once rather than queued; the bulk operations report the requests they queued; the Approvals page shows what a request is about (type, target, validity, extra key usages). A queued request whose target is signed or renewed directly meanwhile is closed as approved by that action and linked to the certificate; one whose target is deleted or revoked is closed as rejected; approving a request already satisfied closes it on the existing certificate, and approving one of several requests for the same target closes the others as approved by that approver. A request completed by a certificate issued elsewhere, or signed through the Microsoft CA connector, is closed the same way. An intermediate CA signed from a stored request records its signer as creator instead of "system". A hold keeps the renewal request waiting for the unhold; a request past its expiry is closed as expired, never as approved, and stale requests are expired hourly and never listed as pending; the renewal scheduler leaves a certificate whose renewal awaits approval to that decision, as long as it can come before the certificate expires; an expired request no longer counts as pending anywhere (badge, user deletion), approving a request whose target is gone closes it, and a request closed that way or by the deletion or revocation of its target notifies webhooks as for a rejection, a request restored without an expiry gets the standard seven-day lifetime, and a renewal reads the certificate again before deciding, so a revocation committed meanwhile is honoured and a certificate renewed meanwhile is not renewed a second time; a certificate deleted during the renewal batch is skipped instead of ending the batch
- A SCEP request records the profile it came through: approving it by hand now issues with that profile's template (validity, key usages), as auto-approval does, instead of the CA defaults; the approval is refused when the profile or its template no longer exists, a profile cannot be deleted while requests that came through it are pending, nor a template while a SCEP profile binds it, and a renewal request approved by hand archives the certificate it renews, as auto-approval does. Certificates superseded by a renewal or re-enrolment that kept the old record (SCEP, EST, WSTEP, ACME, OCSP responder) show an "Archived" badge and can be listed with the status filter
- Development dependency vitest updated to 4.1.11: its mocker could read arbitrary files through a redirect mock (GHSA-82fw-gwwq-j7x9, test tooling only, not shipped in the application)

### Changed
- Upgrade note: auto-renewal no longer renews certificates whose private key the server does not hold (SCEP, EST, WSTEP and ACME enrolments); those devices renew through their protocol. Review the auto-renewal sources after upgrading: the new default adds certificates issued by the server, which is what the scheduler can renew
- Upgrade note: operators signing stored requests or renewing certificates under a CA covered by an approval policy now see their action queued for approval instead of performed at once
- Upgrade note: a template bound to a SCEP profile without Intune validation no longer issues OCSP signing, timestamping, any-purpose or Smartcard Logon key usages; such bindings are refused when saved and ignored at issuance

### Fixed
- An approval whose certificate issuance failed (CA offline, HSM unreachable, policy rule violated) was still marked approved, with no certificate and no way to approve it again. The request now stays pending with the reason reported to the approver, who can approve again once the cause is dealt with; a failure to record the issued certificate is reported as such instead of corrupting the response

## [2.227] - 2026-09-10

### Added
- A CA that holds only its certificate, as one created by signing an external CA request (a Windows sub-CA signed by a UCM root), is flagged as such in the list and its details, and its private key can be imported afterwards (`POST /api/v2/cas/<id>/key`, key checked against the certificate) so it can sign; taking it offline is refused until then (#348, reported by @j2r2k2)

### Fixed
- CA revocation, reviewed after v2.226: a CA under a revoked ancestor is shown as revoked upstream, with signing actions withheld, and the pickers that name a signing CA (issue form, CSR signing, sub-CA parent, ACME, SCEP, EST, XCEP/WSTEP, TSA, policies) offer only CAs that can sign, the corresponding settings refusing any other; `certificateHold` is refused for a CA, since a CA revocation is permanent; a revoked CA is not taken offline; a CA whose row lost its revoked flag (older backup, import before its parent) still reads as revoked from the parent's record, a second revocation keeps the original date, and the parent's CRL lists a revoked child CA even without that record; a CA under a revoked ancestor can still install a certificate from a healthy issuer or renew its request; the SCEP dashboard tile follows the chain; the status badge is translated and a Revoked counter appears on the CA page; the certificate list stays on an existing page after the last row of the last page goes away and ignores a reload that a later filter change overtook; revocation warnings are translated (follow-up to #343)
- Delegated OCSP responders now sign the responses. No issuance path emitted `id-pkix-ocsp-nocheck`, so the configured responder was refused at answer time and the CA signed with its own identity; every path now emits it, renewals included (#347, reported by @j2r2k2)
- One rule for a delegated responder, shared by assignment, the eligibility list and the responder: issued and signed by the CA, valid, not revoked, OCSPSigning EKU, Key Usage with digitalSignature, nocheck, and a readable private key that is the certificate's own. A refusal names the reason, also in the responder settings (#347)
- Responder changes take effect at once: assigning, removing, revoking, renewing or deleting a responder drops the CA's cached answers, and an answer never claims to be current beyond the responder's own expiry (#347)
- Responders with Ed25519, Ed448 or DSA keys sign on both response paths; Ed25519 and Ed448 keys can be imported or uploaded (stored as PKCS#8); an Ed25519 or Ed448 certificate keeps its key type when renewed (#347)
- Imports refuse a private key that is not the certificate's. Re-importing an existing certificate or CA without a key drops a stored key that is not the new certificate's and says so; an unreadable stored key, or an HSM key that cannot be reached, refuses the update and leaves the record untouched (#347)
- Re-import targets the right record among homonyms: the one holding the certificate's key, told apart by the issuer's key identifier or signature when a CA is cross-signed; a certificate that matches none of several homonyms is refused. A CA waiting for its certificate, or holding a renewal request, is completed through the certificate upload path (#347)
- A renewed certificate imported onto a revoked record is no longer published as revoked: the revoked serial stays on the list and the record follows its new certificate. Both import routes now keep a CA's serial, subject key identifier, issuing CA and path length in step with the certificate, and apply a revocation the parent still holds (#347)
- A CA certificate answering an intermediate request pending in the certificate list is created with that request's key; a foreign CA that merely shares the subject of a pending CA becomes a new CA. CAs with Ed25519 or Ed448 keys are refused at import with the reason, since they could sign neither certificates nor CRLs (#347)
- Signatures made with HSM-resident RSA-3072, RSA-4096, P-384 and P-521 keys verify again: the providers hashed with a digest chosen from the key size while the signature named SHA-256. The signature now names the digest the provider signs with, on every signing path (certificates, CRLs, OCSP, timestamps) (#347)
- An HSM-backed CA without a delegated responder answered every single-certificate OCSP request with an internal error; a sub-CA whose record no longer points at its real issuer is still found by signature, so its OCSP status is `good` rather than `unknown`; a serial lookup is verified against the stored certificate, the serial column mixing decimal and hexadecimal forms (#347)
- A request issued through the approval workflow yields the same certificate as the same request issued directly, extra extended key usages included, and the approval is linked to the certificate it produced (#347)
- Backups: restoring a backup written before the CA revocation fields existed no longer un-revokes a CA; a CA's offline state, validity dates, origin and CRL, OCSP, AIA and CPS settings are restored; a certificate's invalidity date is exported and restored; a revocation record for an unknown CA is skipped instead of aborting the restore on PostgreSQL; a wrong restore password is reported as such (#347)
- A backup no longer loses revocations: CA revocation state and the persistent revocation list are exported and restored, and a restore reports how many records it brought back (follow-up to #343)
- Restoring a backup that contains a CA still awaiting its externally signed certificate no longer aborts the whole restore; its pending request travels with the backup (follow-up to #343)
- Revoking a CA publishes the certificate it currently holds, under the CA that really signed it, after a renewal or a cross-signature as well; DSA-signed CAs, self-issued sub-CAs and looping or over-deep chains no longer bypass the signing block on a revoked chain (follow-up to #343)
- The certificate list, its counters, the dashboard and the Prometheus metrics count the same records: a pending request is not a certificate, a record with an empty certificate or request is read the same way everywhere, a certificate without validity dates counts as valid, and the Orphan filter is computed by the server over every certificate (follow-up to #345)
- The certificate list filters form the same buckets as the counters, valid, expiring, expired and revoked never overlapping, and the list shows what the server selected (follow-up to #345)
- An on-demand backup password is refused with the exact reason, the dialog applies the same rule (at least 12 characters, 8 distinct, 6 distinct from 16) and counts characters the way the server does; the same rule applies to the settings backup route and the scheduled backup password, and a failed scheduled backup is recorded in the audit trail (#346, reported by @kiar1404-de)

### Security
- Private keys created by the certificate issue form and by the Smart Import are now encrypted at rest like every other path; the HSM public key lookup no longer commits the caller's transaction (#347)

## [2.226] - 2026-09-09

### Added
- Intermediate CA revocation: **Revoke CA** on an intermediate (`POST /api/v2/cas/<id>/revoke`, `write:cas`) with the RFC 5280 reasons and optional invalidity date. The serial goes on the parent's persistent revocation list, the parent's CRL is regenerated and its OCSP responder answers `revoked`. The revoked CA and everything below it can no longer sign (issue form, CSRs, renewals, sub-CAs, ACME, EST, SCEP, WSTEP, TSA, OCSP responders); its own CRL keeps being served. The record belongs to the parent and outlives the CA row, so a deleted and re-imported CA comes back revoked. Roots and CAs with an external issuer are not revocable here. When the parent cannot regenerate its CRL, the response says so. New Revoked status and filter, audit action `ca_revoked` (#343, reported by @j2r2k2)

### Fixed
- An active filter survives an action performed from a certificate's detail window, on the certificates and SSH certificates pages; the Orphan filter works on the first load (#345, reported by @kiar1404-de)
- The OCSP responder answered `unknown` for the certificate of an intermediate CA: it now recognises the certificates of the CAs signed by the requested issuer and answers `good` or `revoked` (#344, reported by @j2r2k2)

## [2.225] - 2026-09-09

### Added
- A CSR generated in UCM can be completed by a certificate issued elsewhere. The workflow for a public or third-party CA (generate the CSR in UCM, download it, have it signed, import the certificate) ended with a certificate record that had no private key: the import matched existing records on subject and issuer, which a CSR record never has, so the certificate was stored as a separate keyless entry and could not be exported with its key. The import (Certificates page and Smart Import) now recognises a certificate whose public key is that of a pending CSR, completes that CSR record and keeps its private key, so the certificate exports with the key like any other; the match is made on the key pair, so it holds when the CA rewrites the subject. A key that arrives alongside the certificate is attached when the CSR was uploaded without one. The CSR page also gained **Download Private Key** on a pending CSR that holds its key (`GET /api/v2/csrs/<id>/export?format=key`, or POST with a `password` for encrypted PKCS#8), gated like every direct key export by the admin-only `read:private_keys` permission and recorded in the audit log (#341, reported by @kiar1404-de)

### Fixed
- A certificate issued from a CSR generated in UCM no longer appears as "CSR for <name>" in the certificates list. The generator described the request that way and signing kept the description, which the list shows as the certificate's name. A generated CSR is now described by its CN, and signing or completing a CSR created before this release drops the old prefix (#342, reported by @kiar1404-de)

## [2.224] - 2026-09-08

### Added
- `UCM_TRUSTED_PROXIES` accepts CIDR networks, not only exact IP addresses. Behind an ingress controller or another proxy whose source address is not fixed, every allowed peer had to be listed individually; an entry such as `10.42.0.0/16` now trusts any peer inside that range, and a peer that arrives as an IPv4-mapped IPv6 address (`::ffff:10.42.0.5`, as a dual-stack listener reports IPv4 clients) is matched against IPv4 entries and networks as well. An entry that is neither a valid address nor a valid network is ignored with a warning in the log instead of being kept as a literal string that can never match, so a typo cannot silently narrow the trusted set. The Helm chart gained `proxy.behindProxy` (sets `UCM_BEHIND_PROXY`) and `proxy.trustedProxies` (sets `UCM_TRUSTED_PROXIES`), neither of which it templated before, so a chart deployment behind an Ingress can honour `X-Forwarded-*` and proxy-injected client-certificate headers without a hand-written `extraEnv` entry (discussion #337, requested by @szechyjs, contributed by @Hemsby)
- The certificate template editor can build a Windows smartcard logon template. The Extended Key Usage list gained `msSmartcardLogin` (Microsoft Smartcard Logon, 1.3.6.1.4.1.311.20.2.2) and the SAN types gained `upn`, both of which the template API and the issuance path already accepted but which the editor's fixed checkbox lists did not offer, so a reusable Smartcard Logon profile could not be clicked together even though the Issue Certificate form could produce one. A built-in Smartcard Logon system template ships alongside the others (`clientAuth` + `msSmartcardLogin`, UPN SAN). The SAN type checkboxes now use the same localized labels as the issue form rather than a bare upper-cased token (discussion #336, requested by @szechyjs, contributed by @Hemsby)

### Fixed
- With `UCM_BEHIND_PROXY=1`, `X-Forwarded-*` and `X-Real-IP` headers are now honoured only when the request's immediate peer is in `UCM_TRUSTED_PROXIES`; from any other peer they are dropped before the proxy handling runs, with a warning in the log naming the peer. Previously enabling proxy support trusted those headers from every peer, so a client able to reach the backend directly, such as another pod in the same cluster, could choose its apparent IP, rotate past the per-IP rate limits and pollute the audit trail. Upgrade note: a reverse proxy running on another host must be listed in `UCM_TRUSTED_PROXIES` (IP or CIDR network), as the documentation already required; unset, the variable trusts loopback only, and a proxy that is not listed now sees its own address logged and rate-limited instead of its clients' (discussion #337, follow-up to #339)
- Helm chart: `appVersion` now tracks the release the chart ships with. It had stayed at 2.170 while the image tag defaults to `appVersion`, so a chart install without an explicit `image.tag` deployed that old version
- The public port of the admin and protocol URLs can now differ from the port UCM listens on. Settings > General accepted `http://pki.example.com:80` as Protocol Base URL but dropped the `:80` as a default port when saving, then applied the HTTP protocol port (8080 by default, and the field refuses a port below 1024) to every CDP, OCSP and AIA URL it advertised, so a reverse proxy publishing those endpoints on port 80 could not be described; the same happened to `https://admin.example.com:443` and the HTTPS listen port for the admin canonical URL. An explicitly typed port is now kept as typed and honoured in the advertised URLs, while a URL without a port keeps taking the listen port as before (discussion #337, reported by @szechyjs)
- ACME: a reused authorization now records the challenge that was performed, at the time it was performed. When an order reused a valid authorization of the same account, the built-in server created the new authorization with all three challenge types (`dns-01`, `http-01`, `tls-alpn-01`) marked valid and dated to the reuse, so a renewal appeared validated by methods that were never attempted, on an instance with no DNS provider. The reused authorization now carries only the challenge(s) the client completed, with their original `validated` timestamp; its expiry stays that of the original validation, since reuse does not extend a proof of control. The Orders tab of an ACME account derived an order's method from the first challenge row, which is always `dns-01`, and so reported DNS-01 for the renewal and for a rejected order alike; it now names the validated challenge(s), the challenge the client attempted when validation failed, and N/A for an order whose challenges were never answered; on a multi-identifier order the choice is made per identifier and merged, so a name proved by dns-01 next to one that failed http-01 lists both. Authorizations reused before this fix keep the three validated rows they were given and are listed with all three methods (#338, reported by @JoseGoncalves)

## [2.223] - 2026-09-06

### Fixed
- Automatic updates on the rc channel refused every release candidate with "Release checksum does not cover this package". The checksum file published with a release candidate names the package as built (`ucm_2.223~rc1_all.deb`) while GitHub publishes the asset with a dot (`ucm_2.223.rc1_all.deb`), and the updater compared the two names literally. The updater now matches the names with that transform applied, and the release build writes the published asset name into the checksum file so earlier versions can update to a release candidate too
- Startup no longer depends on the HTTPS certificate binding being readable. The one-time backfill that binds a certificate applied before bindings existed runs under its own application context and treats a database error while reading the binding as "no binding" with a warning, instead of aborting application start; a failed read on the first boot after an update, with the database not yet available, could otherwise keep the service down
- Certificate policy Rules are now enforced at issuance. The policy editor's Allowed Key Types and Max SANs were stored but never checked, and Max Validity only applied to requests routed through approval, so a policy shown as active could be ignored entirely. On the issue form and when an approved request is issued, a request whose key type is not in the policy's allowed list or which carries more DNS names than its maximum is refused with the rule named, and the validity is capped by the policy. Rules apply to every role, including administrators, who keep bypassing only the approval workflow; the DNS pattern keeps its role of scoping which requests a policy covers. Requests over ACME, SCEP, EST and WSTEP are not covered by policies, as before (#335, reported by @Hemsby)
- Revoking a certificate from the web UI now asks for the revocation reason. The confirm dialog had no reason field, so every manual revocation was recorded and published on the CRL as `unspecified`, with no way to correct it afterwards since revocation is one-way; only automated paths such as ACME renewal recorded a reason. The revoke dialog (certificates page, detail windows, user portal and bulk operations) now offers the RFC 5280 reason codes with a short explanation of each, defaulting to unspecified, and the certificate details show the chosen reason by name. The API rejects an unknown `reason` with 400 instead of storing it, accepts the snake_case spellings older clients used, and the CRL builder now maps the RFC spelling `cACompromise` that ACME revocations store (#334, reported by @JoseGoncalves)

## [2.222] - 2026-09-06

### Added
- PKCS#12 exports gained a compatibility mode. UCM's PKCS#12 archives use the OpenSSL 3 profile (PBES2 with AES-256-CBC, PBKDF2-SHA256 and an HMAC-SHA256 integrity check), which Android 15 and earlier, macOS 14 and earlier, Windows Server 2016 and earlier and Java before 8u301 / 11.0.1 cannot read and report as a wrong password. A Compatibility mode checkbox on the export dialogs (certificates, CAs, the user portal, mTLS downloads and key recovery) switches that archive to the 3DES/SHA-1 profile these importers accept, the same LegacyDES profile cert-manager and go-pkcs12 offer. The API takes it as `legacy: true` alongside `password`. AES-256 stays the default and the checkbox is a per-export choice, since the legacy profile protects the archive less well (#331, requested by @MakosHD)

### Fixed
- The certificate template API no longer accepts `ED25519` as a key type. It was allowed at save time but the issuance path cannot generate an Edwards key, so every certificate request from such a template failed with a 400. `POST` and `PUT /api/v2/templates` now reject it up front, and template import skips an `ED25519` entry with a reason string instead of storing a template that can never issue. An existing `ED25519` template must be switched to an RSA or EC key type before it can be edited again (#321 follow-up, contributed by @Hemsby)

## [2.221] - 2026-09-05

### Added
- ACME certificate profiles can bind a certificate template. An ACME order carries no template, so the built-in server could only ever issue the server certificate defaults; a profile (draft-ietf-acme-profiles) now has a Template field, and the bound template's key usage and extended key usage govern every certificate issued under that profile, on top of the key-algorithm rule. Validity and digest stay those of the profile. The issued certificate keeps the template link and records its divergences from the template defaults, as certificates from the issue form do. CA templates and templates carrying OCSP signing, timestamping, any-purpose or smartcard logon EKUs are refused at save time with a 400, and a template bound to a profile cannot be deleted until the profile is unbound, so a reused template id can never put a foreign template's key usage on ACME certificates; a template edited into an all-refused EKU set yields the server certificate default, never the CSR's own request. Backups carry a profile's template binding by template name and re-resolve it against the restored templates, since template ids are not portable between instances. `PATCH /api/v2/acme/settings` accepts `template_id` per profile and `GET` returns it (#327)

### Fixed
- Dashboard: the SCEP service tile now reflects the SCEP configuration instead of always reporting the endpoint as available. It reads Disabled when SCEP is turned off, Enabled with no CA assigned or Enabled with CA not usable when neither the global CA nor an enabled SCEP profile can serve an enrollment (a CA the endpoint refuses, offline, without key or certificate, or HSM-backed, does not count), and Configured (with the usable profile count) otherwise (#328, reported by @JoseGoncalves)
- Dashboard: the SMTP service tile read configuration keys the Email settings page never writes, so a configured and working SMTP setup was reported as Not configured. It now reads the stored SMTP configuration with the sender's own readiness rule: Not configured without a host, Configured but disabled when the host is set but email is off, a warning when the port or From address is missing, and the host name when ready. The forgot-password endpoint used the same stale key and refused every reset request with "email not configured"; it now checks the same configuration (#329, reported by @JoseGoncalves)
- Certificate key usage now follows the key algorithm on every issuance path. An ECDSA leaf carried `keyEncipherment`, which is RSA key transport and cannot be performed with an EC key (RFC 5480 §3), unless it was issued from a template with the bit deselected; an ACME order has no template to select, so an ACME client got the bit regardless of key algorithm, and certificate linters flagged the result. A non-RSA key now never receives `keyEncipherment` or `dataEncipherment`, whether the built-in profile, the template or the CSR asked for them: a TLS server or client certificate on an EC key gets `digitalSignature` only, on the issue form, the approval workflow, Sign CSR, ACME, EST, SCEP and WSTEP alike, and an S/MIME certificate on an EC key keeps its encryption intent as `keyAgreement`, the bit ECDH-based S/MIME clients require on an EC recipient certificate. RSA certificates are unchanged (#327, reported by @JoseGoncalves)

## [2.220] - 2026-09-04

### Added
- Name constraints can now be set when creating a CA. The Create CA wizard's Advanced Constraints section gained permitted and excluded subtree fields (DNS, IP range, email), and `POST /api/v2/cas` accepts `nameConstraintsPermitted` / `nameConstraintsExcluded` as `{type, value}` lists and emits them as the critical NameConstraints extension. The request validation previously required plain strings while the extension builder expected objects, so no payload actually produced a constrained CA; malformed entries are now rejected with 400 at the API boundary instead of being silently dropped or producing an unusable CA: unknown type, IP network with host bits set, empty value, a DNS value that is not a plain domain (URL, path, wildcard, underscore, or an RFC-5280-invalid leading dot), an e-mail value that is not a mailbox, host or `.domain` form with a valid local part, and non-ASCII values. rfc822Name constraints are also now enforced against the subject DN `emailAddress` attribute, not only SAN e-mail addresses, on every issuance path, and the three e-mail constraint forms are matched per RFC 5280 (`example.com` = that host only, `.example.com` = its subdomains only, `user@example.com` = that mailbox) so a constrained CA no longer issues certificates that fail OpenSSL chain validation. Constraints entered for an external-CSR CA are refused, since the signing CA applies them there. They still cannot be changed after creation, as the extension is part of the signed certificate (#316, reported by @JoseGoncalves, contributed by @Hemsby)
- The certificate template editor's Key Type dropdown now offers `RSA-3072` and `EC-P521`. Both were already accepted by the template API and produced working certificates at issuance; only the dropdown was missing them (#318 follow-up)

### Fixed
- ACME proxy: a domain the upstream CA has already validated (a pre-validated or onboarded domain, typically on an EAB-bound account) no longer fails with "Upstream CA does not offer dns-01 challenge". An authorization the upstream reports as valid is now passed through untouched, so the client goes straight to finalize; a pending authorization without a dns-01 challenge is still refused, since the proxy can only automate dns-01 (#325, reported by @spijker)
- Certificate expiry alerts: every selected alert day is now stored and used. Saving 14, 7, 3 and 1 kept only 14 because the configuration row had a single threshold column, and the daily job then sent a reminder every day once a certificate entered that single window. Each selected threshold now fires once per validity period (and again after a renewal), the Include revoked certificates toggle is persisted and honoured, invalid selections are rejected with 400, and the in-memory alert settings module the scheduler never read has been removed. Upgrade note: existing installs keep their current single threshold until a new selection is saved, and alerts that used to repeat daily inside the window now go out once per threshold (#323, #324, reported by @JoseGoncalves)
- Email settings: choosing the None authentication method no longer shows Password after a reload. The API reported the stored default method even when SMTP authentication was off and dropped `none` on save; it now reports `none` whenever authentication is disabled, accepts it, and the form derives the highlighted method from that field (#322, reported by @JoseGoncalves)
- Certificate issue form: picking an EC certificate template (or switching Key Type from RSA to ECDSA) filled Key Type but left Key Size blank, so issuance failed with "EC curve must be P-256, P-384, or P-521". The Key Size dropdown swaps its options when the key type changes, and the shared Select wrapper was forwarding the reset event the list swap triggers as a real selection, wiping the value; it now ignores a change to a value that is not one of its current options. The same latent problem in the Create CA wizard's key size field is fixed by the same change. The issue API also fills the key size from the template when the request sends a key type but no size, on both the direct and the approval-workflow issuance paths, so an approved request for an EC template no longer drops to a P-256 key; a non-string key type in the payload now returns 400 instead of 500 (#318, reported by @JoseGoncalves, contributed by @Hemsby)

### Security
- Private-key encryption now stops creating plaintext key mirrors and removes existing mirrors when enabled and at startup; Settings reports the on-disk count, disabling encryption recreates the mirrors, and Deployment adds a same-host SFTP preset for services that need key files. Upgrade note: on the first start with key encryption enabled, plaintext key files under the private directory are removed; anything that read them directly must move to deploy hooks (same-host SFTP target) or the API export. Certificate files are untouched (#320, reported by @kzshantonu)

## [2.219] - 2026-09-01

### Fixed
- Local ACME accounts created from the admin UI now store their contact e-mail in the RFC 8555 format, so the address shows up in the accounts list and detail panel instead of a bare "Account #N"; accounts created before this fix keep displaying their address through a legacy-format fallback, and editing the e-mail also normalizes the stored value
- The 2.218 ACME and HTTPS quality-of-life additions are now actually discoverable: the account e-mail edit is a labeled button spanning the detail grid (it rendered as a cryptic icon squeezed against the address), the client orders got their own "Let's Encrypt orders" sidebar tab mirroring Local orders (the in-section list was easy to miss), and Settings > HTTPS states explicitly when no certificate is bound instead of showing nothing (#303, reported by @gb-123-git)

## [2.218] - 2026-08-31

### Added
- Local ACME accounts: the contact e-mail can now be edited from the account detail (the piece of #303 that had been accepted but not shipped in 2.217). Per RFC 8555 the contact belongs to the ACME client and its next account update may overwrite the value; the edit form says so (#303, reported by @gb-123-git)
- Settings > HTTPS now shows which certificate is bound to the web UI (renewals applied automatically) with a button to stop following renewals; the Let's Encrypt orders list gains the same status filter and naming as the Local orders view (#303, reported by @gb-123-git)
- One-click TSA signing certificate: Settings > TSA > Signing certificate now has a "Generate a signing certificate" action that issues an end-entity certificate purpose-built as an RFC 3161 timestamp signer: `BasicConstraints` CA:FALSE, `KeyUsage` `digitalSignature` only (critical), and a critical, exclusive `timeStamping` EKU. The generic issue path cannot produce this (it always emits the EKU non-critical and merges the base profile with `extra_ekus`), so before this an operator had to hand-craft the certificate outside UCM. The private key is stored encrypted at rest. The certificate is issued and committed first; when no usable dedicated signer is configured yet it is then selected as `tsa_signer_cert_refid` (a second write), and if that selection write fails the certificate stays issued but unselected with a log line. An already-healthy signer is never swapped without an explicit request. Issued through `POST /api/v2/tsa/signer-certificate` (needs both `write:settings` and `write:certificates`), defaulting to the configured TSA CA, `RSA 3072`, and a 397-day validity clamped to the issuing CA's own expiry. The certificate is an ordinary UCM certificate: in-place renewal keeps the critical exclusive EKU and expiry alerts apply, but the auto-renewal scheduler only covers it if `manual` is added to `auto_renewal_sources` (default `scep`, `acme`, `est`); the generate form says so. The TSA page also now shows whether the active signer's `timeStamping` EKU is critical/exclusive (`eku_critical_exclusive`), on both the candidate list and the status box (#312, contributed by @Hemsby)
- Dashboard surfacing for a near-expiry TSA signer: the System Health widget now has a TSA badge (disabled / signing with the CA certificate / dedicated signer, turning amber within 30 days of the signer's expiry and grey when the signer is expired, revoked or undecryptable and `/tsa` is therefore returning 503), and the Next Expirations widget tags the configured dedicated signer with a "TSA signer" chip so its expiry reads as an infrastructure event rather than one certificate among many. Service badges now render a distinct `warning` state and show their status message on hover. A dedicated signer is an ordinary certificate, so the existing email expiry alerts already cover it; this adds the at-a-glance view (#312, contributed by @Hemsby)

### Fixed
- ACME account detail: challenge status badges show valid in green and pending in yellow again (the API capitalizes statuses, the badge mapping compared lowercase, so everything rendered red); the scheduled purge and the purge button now also remove the leftover pending sibling challenges of authorizations validated before 2.217 (#303, reported by @gb-123-git)
- Dashboard: the Webhooks badge queried a column that does not exist, so it always showed "Not configured" no matter how many endpoints were configured; on PostgreSQL the failed query also aborted the transaction, dragging the badges probed after it (TSA included) into their fallback state. The query is fixed and every status probe now resets the session on failure so one broken probe cannot poison the next

## [2.217] - 2026-08-31

### Fixed
- ACME proxy: the dns-01 TXT values computed with the CLIENT account keys are now published next to the upstream CA's value (the proxy knows every client thumbprint), so the propagation pre-checks of lego, Traefik and Caddy find the value they expect and no longer need to be disabled; the extra records are cleaned up with the others (#306, #307)
- ACME proxy: a client retrying new-order for the same identifiers now gets its still-pending order back (checked against the upstream CA) instead of opening a new upstream order on every attempt, mirroring upstream behavior and stopping order accumulation under retry-happy clients (#303, reported by @gb-123-git)
- Email notifications skip recipients that are not valid mailbox addresses at send time (one log line names them) instead of handing them to SMTP and bouncing; nothing changes at input time, so "tag only" account contacts keep working (#303, reported by @gb-123-git)
- Local ACME server: once an authorization is validated, the unused sibling challenges are deprovisioned and no longer listed (RFC 8555 section 7.1.6, matching Let's Encrypt), so clients like Caddy stop seeing leftover pending http-01/tls-alpn-01 challenges next to the validated one; authorizations validated before this change also stop listing their leftover siblings (#303, reported by @gb-123-git)
- Certificate issue form: the "No template" choice is back in the template selector, so a selected template can be deselected to return to manual mode. The select component silently dropped every empty-value option (a library constraint workaround); those options are now rendered through an internal sentinel, which also restores the "No template" choice in SCEP profiles and the "None (base role only)" choice in user role assignment (#303, reported by @gb-123-git)
- ACME proxy: several downstream accounts can now order the same domain. The upstream CA reuses one authorization across them (the proxy signs upstream with a single account), and the proxy resolved it to the first account's order, so every other account was refused with 403 "Authorization does not belong to this account". Shared authorizations now resolve to the requesting account's order, the dns-01 automation for a shared challenge fires once instead of once per account, and the cross-account protections are unchanged (#307, contributed by @Hemsby)
- TSA: timestamp requests no longer fail with 503 "TSA certificate does not include the timeStamping EKU" when the signing CA is a constrained sub-CA whose certificate carries an EKU without timeStamping. It is accepted with a warning like a CA certificate without any EKU; a dedicated end-entity signer lacking the EKU is still refused, and `tsa_require_dedicated_cert` still enforces the strict mode (#309, contributed by @Hemsby)

### Added
- Guardrails for the admin Base URL: saving a base URL that does not resolve or answer is refused with an explicit error (resend with "force": true to apply anyway), the canonical redirect steps aside whenever the configured host stops resolving instead of redirecting the whole UI into a wall, and starting the service with UCM_DISABLE_CANONICAL_REDIRECT=1 disables the redirect entirely to recover a locked-out instance (#303, reported by @gb-123-git)
- The certificate applied to the web UI (Settings > HTTPS) is now remembered: when that certificate is renewed (including by the auto-renewal scheduler), the HTTPS files are re-materialized and the service restarts by itself, so the UI never keeps serving the pre-renewal certificate. Regenerating a self-signed certificate clears the binding; on Docker a log line asks for a container restart instead (#303, reported by @gb-123-git)
- Local ACME server: orders now have a dedicated view (ACME > Local orders) with status filter, per-order deletion and a purge action, and a scheduled task removes expired non-issued orders with their authorizations and challenges every 6 hours, so they stop accumulating forever; issued orders are kept as history (#303, reported by @gb-123-git)
- Local ACME server: the signing digest for orders that select no certificate profile is now configurable (ACME > Local ACME > Certificate profiles, sha256/sha384/sha512, default unchanged at sha256); profiles that omit their own digest inherit it (#303, reported by @gb-123-git)
- Optional what's new window after an update: enable "Show release notes after an update" in Settings > Updates (off by default) and every user gets a one-time popup with the installed version, the install date and the release notes the next time a new version is running. Dismissal is per user and follows the account across browsers (#308)
- The listen address is now configurable: `HOST` in `ucm.env` (or the container environment) is honored by the HTTPS server and the HTTP protocol port, not only by the development server. `HOST=::` listens on IPv6 and IPv4 at once (dual-stack); the default stays `0.0.0.0`. IPv4 clients reaching a dual-stack listener are normalized from `::ffff:a.b.c.d` to plain IPv4 before trusted-proxy, rate-limit and audit handling, so existing `UCM_TRUSTED_PROXIES` values keep matching
- **Dedicated TSA signing certificate**: Settings > TSA now has a "Signing certificate" section to point the RFC 3161 timestamp signer at an already-issued end-entity certificate instead of the CA's own certificate. Only certificates whose private key UCM holds and can decrypt and that carry the timeStamping EKU are offered; protocol-enrolled (client-key) and AD CS-proxied certificates are excluded. The signer is resolved by refid at signing time so an in-place renewal is followed automatically, and it is re-checked on every request: an expired, revoked or undecryptable signer fails the request with 503 and an explicit log line and never falls back to the CA certificate. The token embeds the signer's issuer chain (leaf plus its issuing CA chain) when the client asks for certificates, and the ESSCertIDv2 / SigningCertificate signed attribute follows the selected signer. The `tsa_require_dedicated_cert` toggle is only operable once a usable dedicated signer is saved. With no signer configured (`tsa_signer_cert_refid` unset) the token is byte-for-byte what it was: existing deployments see no change. No schema change (new `tsa_signer_cert_refid` SystemConfig key). One-click issuance of a TSA signing certificate is a planned follow-up (#312, contributed by @Hemsby)

## [2.216] - 2026-08-29

### Fixed
- **Translation cleanup across the 8 non-English locales** (about 1,100 strings): a February locale sync had left whole sections in English (template pinning, public endpoints, webhooks, remote syslog, expiry alerts, trust store, service restart, audit integrity, SSH CA messages), 15 strings garbled by a broken word substitution in six locales ("Trusted for issuing certificatees", "Password must be at theast 12 characters", "Dandhande backup", "resand the database"), and roughly a hundred half-translated Spanish strings ("Error to eliminar CA", "Waiting for seguridad clave"). Every affected string was retranslated from the English reference; placeholders and technical terms are unchanged
- The "Create CA" quick action was labelled in French in the German UI (now "CA erstellen", contributed by @gladiac, #304); the same untranslated label is also fixed in Spanish, Italian, Japanese, Portuguese and Ukrainian
- ACME proxy orders in the Let's Encrypt view no longer offer Verify / Finalize / Renew: those orders are driven by the external ACME client (it answers the challenges, finalizes with its own key and downloads the certificate), so finalizing from UCM could only fail, previously with a misleading "ACME outbound URL blocked: URL has no hostname". The API now answers 409 with an explanation and the UI shows a hint instead of the buttons (#306)
- Migrating to PostgreSQL with a role that is not a superuser no longer fails with "Can't operate on closed transaction inside context manager" and 0 rows copied: the FK-check bypass (`session_replication_role`) is now attempted inside a savepoint, so a refused SET falls back to the topological insert order as intended instead of aborting the whole copy. The switch-without-migration bootstrap (which copies users to the new backend) had the same failure class and is fixed by the same change (#305)

## [2.215] - 2026-08-28

### Added
- **Automatic updates**: a daily background check on your chosen channel surfaces new versions in the UI and through the notification pipeline (new `system.update_available` / `system.update_initiated` / `system.update_installed` / `system.update_failed` webhook events), and an opt-in unattended install (off by default) downloads, verifies and installs the update at a configurable hour, with a full audit trail. Channels are strict: `stable` takes final releases only and `rc` additionally takes rcN prereleases only: alpha/beta/dev tags never qualify for either. The install outcome is truthful end-to-end: `system.update_initiated` fires when the checksum-verified trigger is written, then the privileged update watcher installs the package, verifies the installed version against the target and records a durable result; `system.update_installed` or `system.update_failed` (with the failing step) is emitted from that result after the restart: never before the install actually happened. The unattended install refuses to run when its anti-repeat marker cannot be persisted, and the settings PATCH is transactional (an error is reported instead of a partially saved config). DEB/RPM installs only: Docker deployments get the check and notification with a pointer to pull the new image (#301)
- Update downloads are now verified against the release's published SHA256 checksum: a manual install refuses to proceed when the published checksum can't be retrieved or doesn't cover the package, and an unattended install additionally requires a checksum to exist; RPM releases now publish a `.sha256` next to the package like DEB releases already did (#301)
- Webhook event names shown in the webhook form and list are now localized in all 9 languages
- External-CSR CAs: installing a renewal certificate now reports the superseded certificate's serial and expiry (API response, notice in the upload dialog, audit log) as a reminder to revoke it at the external root: UCM cannot publish that revocation itself, since the issuer's key is not held here (follow-up to #298)
- **Deploy hooks**: push issued and renewed certificates to remote hosts over SSH. Admin-only deploy targets (Settings › Deployment) hold key-based SSH credentials (encrypted at rest, ed25519 key generated by UCM or imported, host key pinned on first connect with a UI action to reset the pin after a legitimate host reinstall) and one fixed reload command; certificates are attached to targets from the certificate detail view with per-file destination paths (certificate / private key / full chain: distinct paths enforced: written atomically over SFTP with restrictive key permissions). Attaching a target queues the first deployment immediately; renewals redeploy automatically. Pushes run asynchronously through a durable delivery queue with retry/backoff (per-delivery status, manual deploy-now and retry, full audit trail). Deleting targets/bindings requires the `delete:deploy` scope. Use a dedicated low-privilege SSH account on each target (migration 081, new dependency paramiko) (#299)
- **Externally-signed CRLs for offline / key-less CAs**: a CRL generated next to an offline root (file-exported offline CA, certificate-only import, external-CSR parent) can now be uploaded (`POST /api/v2/cas/<id>/crl`, PEM or DER, also from the CA detail view) and served at that CA's existing CDP endpoint. The upload is validated before being accepted: the signature must verify against the CA certificate, the issuer must match, and the CRL must be newer than the currently served one (CRL number / thisUpdate monotonicity). OCSP consults the uploaded CRL for that issuer's serials on every request shape (single and multi-CertID), the upload invalidates the CA's cached OCSP responses so a pre-generated `good` never outlives the CRL that revokes it, and the CA detail view shows thisUpdate / nextUpdate / entry count with a stale warning once nextUpdate has passed (migration 080) (#302)
- OCSP for key-less CAs: the signing identity is now resolved delegated-responder-first, so a certificate-only import or an offline file-exported CA answers signed OCSP through a delegated responder kept online; without any usable key the responder answers `unauthorized` (RFC 6960) instead of `internalError` (#302)

### Fixed
- TSA: selecting the signing CA on the TSA settings page now persists: the page echoed the read-only `ca_id` field back to the API, which silently overrode the just-saved `ca_refid` (selection wiped on first save, reverted to the previous CA when switching) while the UI still reported "saved" (#300)

## [2.214] - 2026-08-25

### Added
- **CA signed by an external CA (CSR)**: a new CA creation mode for the canonical offline-root / online-issuing-CA pattern: UCM generates the key pair (local or HSM-backed) and a CA-flavored CSR (`basicConstraints CA:TRUE` and `keyCertSign`/`cRLSign`, both critical), and the CA waits in an "awaiting certificate" state with the CSR downloadable: the private key never leaves UCM. Uploading the certificate signed by the external root (PEM or DER) activates the CA after strict checks: the certificate's public key must match the stored private key, CA BasicConstraints/KeyUsage are enforced, the effective pathLen comes from the signed certificate, and the chain links automatically when the external root was imported (certificate only; AKI→SKI match with issuer-DN fallback, signature verified). Renewal re-issues a CSR from the same key so the SKI stays stable across renewals, and a pending CA is excluded from every signing, CRL, OCSP and protocol path until activated (migration 079). Smoke-tested end-to-end on SQLite and PostgreSQL. Requested in #298
- Optional auto-purge of stale revoked-serial records (expired ones only) during CRL generation: default off, so records are kept as renewal-chain history unless an admin enables it (#297, contributed by @gb-123-git & PMGA Tech LLP)

### Changed
- **Certificate renewal is now in-place**: manual, bulk and automatic renewal share a single implementation that updates the existing certificate record: `id` and `refid` never change (API consumers and integrations keep their stored references), `created_at` preserves the original issuance date, and new `renewed_at` / `renewed_times` fields track the renewal history. The superseded serial is published on the CRL (reason `superseded`) and over OCSP until the old expiry. Certificates whose key UCM holds are re-keyed on renewal; protocol-enrolled certificates (SCEP/EST/ACME) are re-signed with their existing public key, since the private key lives on the client (#297, contributed by @gb-123-git & PMGA Tech LLP)

### Fixed
- Auto-renewal notification settings are now honored: the notify toggles were never read back (notifications always sent) and boolean values did not survive a settings round-trip; malformed JSON in the auto-renewal configuration no longer crashes the scheduler (#297, contributed by @gb-123-git & PMGA Tech LLP)

### Security
- Certificates: a valid, non-revoked X.509 certificate can no longer be deleted: deletion removed the record while the certificate stayed trusted until expiry, with no CRL/OCSP trace; revoke it first so relying parties see the change (single delete returns 409, bulk delete reports the item as failed). Expired or revoked certificates, and CSR-only records, are unaffected (#296, contributed by @gb-123-git & PMGA Tech LLP)
- **Revocations now survive certificate deletion**: a new persistent `revoked_serials` store keeps every revoked or superseded serial on the CRL and answering `revoked` over OCSP until the original certificate's notAfter, even after the certificate record itself is deleted. A revocation and its persistent record are written in one transaction, and removing a certificate hold deletes both atomically, so relying parties can never observe a half-applied state (migration 078) (#297, contributed by @gb-123-git & PMGA Tech LLP)
- Renewing a revoked certificate is refused (409) instead of silently clearing its revocation state: issue a new certificate instead (#297, contributed by @gb-123-git & PMGA Tech LLP)
- Renewed private keys are encrypted at rest exactly as at issuance: bulk renewal previously stored them unencrypted, silently downgrading deployments with a master key configured (#297, contributed by @gb-123-git & PMGA Tech LLP)

## [2.213] - 2026-08-19

### Security
- **Upgrade note**: pending ACME proxy orders created before this release by a jwk-signed `new-order` can no longer be read or finalized, because their stored owner thumbprint predates the RFC 7638 format. Clients recover by placing a new order on their next run; issued certificates are unaffected.
- **ACME proxy `new-order` requires a kid**: a jwk-signed JWS is verified against its own inline key with no account lookup, so accepting one skipped the account existence/status check *and* the per-EAB identifier restrictions whenever EAB was not mandatory, and left the resulting order with no owner recorded: which the ownership check then served to every other client of that proxy. Identifier and challenge-type validation still runs first, so a client with an unsupported identifier keeps getting `unsupportedIdentifier` rather than an authentication error (#260)
- **Deactivated *and* revoked accounts are refused on `new-order`**: the status check only covered `deactivated`, so a revoked account could keep ordering certificates
- **Proxy resources require a positive owner match**: authz, challenge, order and certificate access previously allowed any verified requester when an order's owner binding was half-populated (an account id without a stored thumbprint, or a thumbprint that resolved to no account): the absence of a contradiction was treated as authorization. A match is now required on one of the two fields, and a half-populated binding is reconciled through the owning `AcmeAccount` row rather than waved through (#260)
- **Owner thumbprints follow RFC 7638**: the thumbprint was computed over the raw JWK dict, so a client sending optional members (`alg`, `kid`, `use`) turned a legitimate owner into a mismatch; only the required members are hashed now, by a single implementation shared with the value stored on the account
- **Upstream authorizations are matched exactly**: the candidate lookup is a `LIKE '%url%'` prefilter, which also matches a *prefix* of a stored URL (`.../authz-v3/99` inside `.../authz-v3/999`); a client could bind a foreign authorization to an order it does own and pass the ownership check with it. Prefilter hits are now re-checked against the decoded URL list
- **Challenge-to-order resolution has no approximate fallback**: the owning order is resolved from the recorded authz mapping, from the challenge's parent authz path, or from the upstream `Link rel="up"` header only. There is no host-only match and no "most recent pending order" guess, either of which could run DNS-01 automation against a foreign domain; `rel="up"` is also selected explicitly rather than taking the first link, since `rel="index"` is commonly listed first
- **The certificate-download fallback scan is owner-scoped**: resolving an untracked certificate URL scanned every pending proxy order and signed one upstream POST per candidate, letting any caller drive the proxy's upstream account (cross-tenant probing, rate-limit burn). The scan is now restricted to rows the requester could own and capped
- **Ownership is verified before any upstream call**: a denial no longer costs a signed request to the CA
- **A challenge whose identifier cannot be determined fails closed**: on a multi-SAN order the first domain is not necessarily the one being validated; publishing the DNS-01 TXT record under that name was wrong. The request now fails with a problem document naming the cause
- SSH certificates: a valid, non-revoked certificate can no longer be deleted: deletion silently dropped the record while the certificate stayed trusted by servers until expiry; revoke it first (the API returns 409 otherwise) (#292, contributed by @gb-123-git)

### Fixed
- Azure Key Vault HSM provider: key generation passed an invalid `hsm` argument to `create_rsa_key`/`create_ec_key` and failed with a `TypeError`: the SDK keyword is `hardware_protected` (#295, contributed by @jeancarlor)
- Discovery: large scheduled scans no longer exhaust memory and crash-loop the service: probes are submitted through a bounded window with connection-level failures discarded immediately, a scan is capped at 65,536 host×port probes (rejected with a clear error beyond), a profile's next-run timestamp advances when a scan starts (not when it completes), scans orphaned by a restart are marked failed at startup, and reverse-DNS lookups are now lazy (#293)
- Bulk Actions: pagination, search and status/CA filters for certificates and CSRs now run server-side against the complete inventory: the page-size selector is respected, selections survive page changes, resource count chips show real totals, and the CSR list endpoint gained server-side search (#294)
- **Background DNS-01 threads no longer share ORM state with the request that started them**: the worker rebound the request's account object to its own session, racing the request thread and the sibling threads a multi-domain order starts; each worker now signs through its own service instance

### Changed
- **Proxied ACME requests reuse the upstream directory, finalize URL and challenge mapping, and pool `Replay-Nonce` values**: every proxied call previously paid an extra `GET /directory` plus `HEAD /new-nonce` upstream. All caches are advisory: a miss falls back to the upstream round-trip, so a restart or a second worker costs performance, never correctness

## [2.212] - 2026-08-17

### Added
- API keys: proper revoke/delete lifecycle: revoke an active key, permanently delete a revoked or expired one; expired keys no longer count against the per-user limit; "Last used" now shown in the account page (#291, contributed by @Hemsby)
- ACME local domains: bare private TLDs (e.g. `local`, `internal`) can now be registered, covering all their subdomains through the existing parent matching (#290, contributed by @gb-123-git)

### Fixed
- ACME server: http-01 validation now follows HTTP redirects (RFC 8555 §8.3): a site-wide http→https 301 on the challenge path no longer fails with "Key authorization mismatch". Up to 5 hops, http/https on default ports only, TLS not verified on https hops (the target usually serves the certificate being renewed), and every hop re-vetted by the SSRF policy (cloud metadata always refused; targets resolved, vetted and pinned when private IPs are disallowed)
- Deleting a certificate (single or bulk) or a CA now removes its cert/key/csr files on disk instead of leaving them orphaned (#289, contributed by @Hemsby)
- `app.config['DATA_DIR']` is now set, so the session cleanup task no longer silently falls back to the default data directory on custom layouts (#290, contributed by @gb-123-git)

## [2.211] - 2026-08-15

### Added
- Certificates: mutable display name independent from the CN: rename from the certificates list, defaults to CN or first SAN DNS name for CN-less certificates (CA/B Forum profiles, Let's Encrypt tlsserver/shortlived), shown in lists and selectors with the key type to distinguish otherwise identical certificates (#286)

### Fixed
- Packaging: DEB/RPM upgrades no longer silently drop manually installed Kerberos extras (`requests-kerberos`, `pyspnego[kerberos]`) when rebuilding the virtualenv: they are detected before the rebuild and reinstalled after (#287, contributed by @Hemsby)

## [2.210] - 2026-08-14

### Added
- ACME client accounts: multiple accounts can share the same CA directory URL: administrative separation for dns-persist-01 and multi-domain setups (#276)
- DNS providers: Tencent Cloud DNSPod (#284, contributed by @wxtewx)

### Fixed
- ACME CA account form: the directory URL field is no longer marked required, and an empty URL defaults to Let's Encrypt Production: the helper text and the form now agree (#276)
- ACME account key import now documents the accepted legacy PEM envelopes: SEC1/X9.62 (BEGIN EC PRIVATE KEY) and PKCS#1 (BEGIN RSA PRIVATE KEY) already worked but the UI/helper only mentioned PKCS#8 (#285)

## [2.209] - 2026-08-14

### Added
- SCEP profiles: Microsoft Intune challenge validation: live per-device challenge validation against Intune's `ScepActions` API with Entra app registration, forced auto-approve, and success/failure notification before issuance (#228, contributed by @Hemsby)
- ACME client accounts: import the private key of an existing account at creation (algorithm derived from the key) (#277)
- ACME client accounts: deactivate an account upstream (RFC 8555 §7.3.6): permanent and removes the local record (#278)

### Fixed
- Certificate, SSH certificate, user certificate, and discovered-certificate lists now search the entire inventory (server-side) instead of only the current page (#280)

## [2.208] - 2026-08-12

### Added
- WSTEP: per-template pinned subject fields (C/ST/L/O/OU): CSR/AD-supplied values overridden, CN/SAN stay dynamic (#274, contributed by @Hemsby)
- WSTEP: AD SID security extension (szOID_NTDS_CA_SECURITY_EXT) on Kerberos-bound issuance for KB5014754 strong certificate mapping (#275, contributed by @Hemsby)

### Fixed
- Kerberos availability check now requires the gssapi backend, not just importable spnego (which ships transitively): XCEP no longer advertises/attempts a broken Kerberos binding (#273, contributed by @Hemsby)

## [2.207] - 2026-08-11

### Added
- **Native Windows autoenrollment (MS-XCEP + MS-WSTEP)** (#229, contributed by @Hemsby): UCM now serves the Active Directory Certificate Services enrollment protocols: MS-XCEP policy discovery (`/ADPolicyProvider_CEP_*` GetPolicies, advertising key usage, EKUs and enrollment URIs to Windows clients) and MS-WSTEP issuance/renewal (`/ADCertificateService_CES_*` RequestSecurityToken: RequestSecurityTokenResponseCollection). Three authentication bindings, mirroring real ADCS CES endpoints: WS-Security UsernameToken (with HTTP Basic fallback), client-certificate renewal (the RST must be XML-DSig-signed with the private key of a certificate UCM itself issued: byte-for-byte matched against the stored certificate), and Kerberos/SPNEGO over HTTP `Negotiate` (pyspnego + keytab, optional dependency). A new **AD Connector** (Settings) lets UCM query Active Directory over LDAP(S): bind password encrypted at rest: to derive the subject of the deliberately-empty CSRs Windows GPO machine autoenrollment submits (machine: `CN=<dNSHostName>`; user, opt-in per template: the AD directory DN as subject plus a UPN `OtherName` SAN, with the AD `mail` attribute opportunistically added). Templates gain three opt-in flags: `autoenroll_enabled` (advertise `autoEnroll=true` in XCEP policy: the Enroll/Autoenroll split real ADCS enforces), `ad_derived_subject`, and `allowed_ad_group` for per-template Enroll ACL via AD group membership (nested groups included). Windows-specific interop details were verified against a live AD lab, including the TLS 1.2 cap required by some schannel clients (applied only while WSTEP is enabled), CMC full-PKCS#7 request unwrapping and response building, the Microsoft Certificate Template extension on issued certs (absence breaks `CX509Enrollment`), UPN SANs, and proof-of-possession enforced on PKCS#7/CMC-wrapped requests.
- **SSH certificate issuance UI**: the certificate type selector now auto-syncs to the selected SSH CA (contributed by @gb-123-git).

### Security
- **Community audit round-up** (contributed by @gb-123-git, #263): path traversal in the update-download helper (unsanitized `package_name` reached a file path), path verification on backup download/delete (filenames are now resolved and confined to the backup directory), SQL-injection hardening of the PostgreSQL sequence-reset helper (compiler-rendered identifiers and bound names, per-column savepoints), missing ownership checks on ACME-proxy resources: account status enforced at new-order, DNS automation only triggers for the order's owner, challenge-to-order attribution fails closed when the upstream CA omits the `Link rel="up"` header (legacy orders recorded before ownership tracking intentionally keep read access): IDOR fixes on user-certificate revoke/delete, SSO provider secrets no longer returned to non-admins requesting `include_secrets`, CA export password removed from the URL query string (out of access logs), LDAP bind passwords encrypted at rest, and security-sensitive settings (session/lockout/HSTS/public-URL/password-policy keys) now require `admin:settings`, with the settings UI locking those fields for operators instead of failing the whole card save.
- **WebSocket security overhaul** (contributed by @gb-123-git, #263): socket handshakes previously skipped authentication entirely, so any connection received every certificate/CA broadcast, and authenticated clients could subscribe to arbitrary rooms. Connections now authenticate through the Flask session (or an API key scoped to its owner's current permissions, with mandatory periodic re-authentication) and fail closed on error, events are emitted to server-managed permission-scoped rooms only, clients cannot leave mandatory rooms or join privileged ones without the underlying permissions, subscriptions are rate-limited, sessions are periodically re-validated against the auth manager, and API-key authentication in the URL query string is deliberately unsupported.
- **WSTEP certificate-bound renewal requires the exact issued certificate**: renewal originally recognized the signing certificate by serial number alone; serial and subject are public, so a forged self-signed lookalike bearing a victim's serial/subject could renew a victim's identity onto an attacker's key. The presented certificate must now match the stored certificate byte-for-byte for the configured CA, and the DB lookup tolerates all serial storage formats (`serial_variants()`; ARI reuses the same helper).

### Fixed
- **Empty-subject CSRs with an IP-only SAN now populate the CN from that IP**: the populate-CN-from-SAN fallback only looked at DNS names, so `certbot`-style CSRs whose single SAN is an IP address produced certificates with a genuinely empty subject (some clients, notably Safari on iOS, reject those) (#271, contributed by @Hemsby).
- **SSH CA download/copy public-key buttons** and the missing `openssh-client` package in the Docker image for KRL generation (contributed by @gb-123-git).
- Kerberos keytab-validation tests now skip when the optional `gssapi` extra is not installed (CI environments without the Kerberos libraries), rather than failing.

## [2.206] - 2026-08-08

### Added
- **Optional purge of replaced ACME-proxy certificates** (#240): new opt-in ACME setting `acme.proxy.prune_replaced_certificates` (UI toggle under ACME → Let's Encrypt proxy): when a proxy order finalizes, certificates previously imported by proxy orders for the exact same domain set are deleted instead of piling up in the inventory. Revoked certificates are always kept, and certificates not issued through the proxy are never touched. Off by default. (Note: the proxy never stores the client's private key in the first place: keys stay client-side by design of ACME CSRs.)
- **CRL validity window extended to 5 years for offline CAs** (#236): `validity_days` now accepts 1–1825 (was 1–365) and the CRL/OCSP page offers 90d/180d/1y/3y/5y options, with a warning past one year since relying parties may keep stale revocation data for the full window. Intended for offline root CAs that cannot re-sign CRLs on schedule; online CAs should stay at short validity.

### Fixed
- **Duplicate CA/certificate creation on double-submit** (#269): the Create CA modal and Issue Certificate form never disabled their submit button, so a double-click (or Enter+click) during a slow RSA keygen created two identical objects. Both forms now ignore re-entrant submissions and disable the button while one is in flight.

## [2.205] - 2026-08-07

### Security
- **ACME proxy endpoints now verify resource ownership**: the proxy's authorization, challenge, order-status and certificate-download endpoints verified the JWS signature but never checked that the requesting account owned the resource: any account registered on the proxy could read any other account's authorization status and challenge details, poll their orders, and download their certificates by enumerating the base64-encoded upstream identifiers (the native ACME server was not affected: it has enforced this binding all along). Every order-scoped proxy endpoint now enforces the owner binding recorded at new-order (account id and/or client JWK thumbprint), the same check finalize already performed: a foreign account gets `unauthorized` (403), and an owner-bound resource whose requester identity cannot be derived fails closed. Because challenge and authorization URLs live in disjoint namespaces on most CAs, a challenge is attributed to its order through the authorization URL the upstream CA itself returns in the `Link rel="up"` header, never by guessing from the URL shape. Resources no longer tracked by any proxy order (e.g. the order row was deleted) now return 404 instead of being fetched upstream; orders created before ownership tracking existed carry no binding and are served as before. Reported by @gb-123-git (#260).
- **Trusted-proxy gate vs ProxyFix `REMOTE_ADDR` rewrite**: with `UCM_BEHIND_PROXY=1` (or `UCM_TRUSTED_PROXY_HOPS>0`), Werkzeug's ProxyFix rewrites `REMOTE_ADDR` from `X-Forwarded-For` before the trusted-proxy gate ran. Two consequences: requests arriving through a configured reverse proxy failed the check (every nginx-proxied Web UI request was 403'd with "Untrusted X-Forwarded-Host from non-proxy client", and mTLS / EST client-cert headers from the proxy were ignored); and a direct attacker who could reach the backend could *pass* the gate by sending `X-Forwarded-For: 127.0.0.1`, unlocking `SSL_CLIENT_*` / `X-SSL-Client-*` header handling used for client-certificate authentication. Trust decisions now key on the real TCP peer preserved in `werkzeug.proxy_fix.orig` (`utils.trusted_proxy.immediate_peer_addr()`), `client_ip()` trusts ProxyFix's hop-aware result when it rewrote `REMOTE_ADDR` instead of re-parsing client-supplied XFF entries (the legacy `X-Real-IP` fallback is kept when ProxyFix found nothing to apply), spoof-attempt warning logs report the real peer, and the mTLS middleware reuses the shared gate instead of its own duplicated (equally affected) check.


### Fixed
- **Navigation highlight now derives the active item from the URL path**: the active page was derived from the first URL segment under a "segment === nav item id" naming convention, so every route that breaks the convention never highlighted and its sidebar group never auto-expanded: `/key-recovery` (nav id `keyRecovery`) and the SSH pages `/ssh/cas` and `/ssh/certificates` (nav ids `ssh-cas`/`ssh-certificates`) were permanently unhighlighted, while `scep-config`, `est-config` and `tsa-config` only worked through a hand-maintained exception map. The active item is now resolved by matching each nav item's `path` (exact match first, then longest prefix so detail pages like `/cas/123` still highlight their section), which keeps the highlight correct by construction for any future nav item. The Key Recovery contextual help panel, gated on the same broken id, now opens as well.
- **EST settings no longer reject a fresh CA selection when the previously configured CA was deleted**: deleting a CA leaves its `est_ca_refid` value behind, and `GET /api/v2/est/config` keeps returning that stale refid (reporting `ca_id: null`); the settings page PATCHes the whole object back, so the stale refid arrived alongside the fresh `ca_id` and the update handler, which validated `ca_refid` first, answered `CA not found` before ever looking at the valid selection. When both fields are sent, `ca_id` is now authoritative; a `ca_refid`-only request is validated exactly as before.
- **SSH CA TTL fields accept the duration format the UI advertises**: the create/edit placeholders say "e.g. 24h, 7d, 365d", but `default_ttl`/`max_ttl` were cast with a bare `int()`, so `365d` was rejected with `invalid literal for int()` (and the import path stored the raw string, crashing later at issuance). All three entry points (create, update, import) now normalize through `utils.duration.parse_duration_seconds()`: plain numbers stay valid as seconds, `s/m/h/d/w/y` suffixes are accepted, and malformed values fail with a clear 400 naming the accepted formats.
- **Approved issuance (policy workflow) now honors the certificate template**: when a deferred certificate request finalized after approval, the legacy approval issuance path ignored the template's Key Usage / Extended Key Usage, used hardcoded cert-type profiles, always signed with SHA-256 (ignoring the template digest), fell back to its own request defaults instead of the template's key type/validity, stored the resulting private key unencrypted, dropped the `template_id` linkage, and skipped the CA-expiration sanity check. The approval path now applies the template's extensions template / digest / defaults like the direct issuance path (#226), encrypts the issued private key via `encrypt_private_key`, preserves the template link with `template_overrides` (#258), and refuses validity beyond the CA's own end-of-life.

### Added
- **Custom Command DNS provider for ACME DNS-01**: a new DNS provider type (`custom_command`) running admin-configured local commands for TXT record create/delete, with record details passed through environment variables (`DOMAIN`, `RECORD_NAME`, `RECORD_VALUE`, `TTL`, `ACTION`). This is the escape hatch for DNS providers not natively supported (#249: e.g. nicmanager or any of lego's 220 drivers reached through a small wrapper script); lego itself ships no record-level CLI, so a direct binary call was not possible. Hardened: absolute binary path required, no shell (argv-split, no pipes), hard timeout (5–300 s, default 60), output truncated in error reports. The command binaries must exist and be executable or the provider test reports it.
- **dns-persist-01 ACME challenge support** (draft-ietf-acme-dns-persist-01): the built-in ACME server can now authorize DNS identifiers via a persistent TXT record at `_validation-persist.<fqdn>` bound to the requester's ACME account (`accounturi`) and an issuer-domain-name, so clients renew without writing DNS records. Opt-in under ACME settings, off by default: persistent validation ties issuance capability to the account key for the record's lifetime (draft §7.2), and the UI states this on toggle. `policy=wildcard` is honored for wildcard/subdomain scope (draft §5/§6), `persistUntil` rejects new validations past its timestamp, malformed records produce ACME `malformed` errors, account mismatches `unauthorized`. Issuer-domain-names come from the configured CAA identifiers, falling back to the ACME public hostname. Challenges still expire per the normal ACME authorization lifecycle.
- **`acme.dns01_nameservers` accepts `host:port` entries**: the optional authoritative-resolver override (used by DNS-01 and dns-persist-01 validation) can now point at resolvers not listening on port 53 (e.g. a loopback-only BIND or a dnsmasq instance on an alternate port). Comma-separated as before; plain IPs still work.
- **Certificates issued from a template now record how they diverged from it**: key type, validity and digest are template defaults that a request may legitimately override (issue #226 shipped that behavior); the issued certificate keeps its template link and now records which of those values were explicitly overridden (#258, option 2 debated there). The certificate detail shows the template name with a "modified from template" indicator listing the divergent fields, and the certificate list gains a Template filter to find diverged certificates. The record is written at issuance and frozen: editing the template later does not rewrite history. The value is exposed as `template_overrides` (list of field names) in the certificate API responses; renewals at par keep it.

### Fixed
- **mTLS reverse-proxy certificate headers never honored**: the mTLS middleware, `login_mtls()`, `/api/v2/auth/methods`, and `/api/v2/mtls/enroll` all matched `X-SSL-Client-*` names against `dict(request.headers)`, whose keys WSGI reconstructs title-cased (`X-Ssl-Client-Verify`), so the exact-case `in` checks never matched and client-certificate authentication through nginx/apache proxy headers silently never fired (the designed spoof-attempt warnings were equally dead). All four sites now use `request.headers` directly, which is case-insensitive.

## [2.204] - 2026-08-01

### Security
- **Direct private-key export now requires an admin-only scope**: exporting a certificate's private key (`include_key`, or a `pkcs12`/`pfx`/`key`/`jks` format) required only `write:certificates`, which the `operator` role holds by default: the very role that would otherwise go through the approval-gated Key Recovery flow. That made the four-eyes approval pointless: an operator could simply export the key directly, unapproved. Private-key export is now gated behind the admin-only `read:private_keys` scope; roles without it must use Key Recovery. CA private-key export was already restricted (`write:cas`) and is unchanged. **Upgrade note:** operators can no longer export certificate private keys directly: grant `read:private_keys` to a role (or use an admin account / admin-scoped API key) where direct export is required, otherwise route it through Key Recovery. Reported in #232.
- **ACME finalize rejects certificate requests carrying identities the order never validated**: only DNS and IP subject alternative names were compared against the order's identifiers, and the CSR's SAN extension was copied verbatim onto the issued certificate: a client that legitimately passed a challenge for its own domain could also smuggle an email address (rfc822Name) or a Windows UPN (otherName) into the certificate: S/MIME impersonation, or AD logon as another user against a CA trusted for smartcard logon. Every SAN entry must now match a validated order identifier; any other general-name type is refused with a `badCSR` error. Contributed by @heidrickla (#242).
- **Key strength is enforced on every issuance path**: the RSA ≥ 2048 / P-256+ floor documented for enrollment was only applied by SCEP and EST; a weak-key CSR (e.g. RSA-1024) was signed without complaint through the admin Sign-CSR endpoint and ACME finalize. The floor now lives in the signing service itself, so all paths inherit it. **Upgrade note:** weak-key CSRs now fail everywhere with an explicit message; there is no opt-out: re-key the requesting system. Contributed by @heidrickla (#243).
- **CSR-supplied Extended Key Usages are capped to the certificate type's profile**: whatever EKUs a CSR carried were copied onto the certificate (minus only OCSPSigning/timeStamping), so a protocol enrollee could mint itself a code-signing certificate through ACME. Protocol paths now honor only the EKUs the resolved certificate type permits; `anyExtendedKeyUsage` and Smartcard Logon are never honored from a CSR. Operators keep full control through the explicit extra-EKUs option when signing. A follow-up closes the resulting corner cases: a CSR whose EKUs are all disallowed no longer yields a certificate with the EKU extension omitted entirely (which would be unrestricted) on any issuance path, SCEP included, and renewals preserve the certificate's existing EKUs at par instead of narrowing them to the default profile (#254). Contributed by @heidrickla (#243).
- **Sub-CA creation through Sign-CSR is gated and pathLen-clamped**: signing a CSR as `intermediate_ca` only required certificate-signing permissions and copied the CSR's BasicConstraints (pathLen included) unchecked. It now additionally requires `write:cas`, and the sub-CA's pathLen is clamped below the parent's (refused outright under a pathLen-0 parent), per RFC 5280 §4.2.1.9. A follow-up extends the same clamp to sub-CAs created via `POST /cas` (previously left unbounded under a constrained parent) and to the default CSR shape that carries no BasicConstraints (#254). Contributed by @heidrickla (#243).
- **The private-address guard applies to ACME IP-address orders**: both challenge validators skipped the SSRF check for RFC 8738 `ip` identifiers (it was gated on the identifier being a DNS name), so a deployment that had explicitly disabled `allow_private_ips` still fetched challenges from private and link-local addresses, including cloud metadata endpoints. Deployments using the default (private IPs allowed: the on-prem use case) are unaffected. A follow-up additionally refuses cloud-metadata and link-local targets unconditionally: even when private IPs are allowed: and rejects malformed DNS identifiers before validation (#256). Contributed by @heidrickla (#244).
- **Missing encryption keys are loud, and can be made fatal**: without a configured database encryption key, integration secrets are protected by a key derived from the machine id (world-readable, routinely captured in backups and images), and without private-key encryption enabled, CA and certificate keys are stored unencrypted: both silently. Both conditions are now logged at startup, and two opt-in environment variables (`UCM_REQUIRE_DB_ENCRYPTION_KEY`, `UCM_REQUIRE_KEY_ENCRYPTION`) refuse to run without explicit keys. **Upgrade note:** startup behavior is unchanged for existing deployments and existing data stays readable; the new startup error on installs that never enabled private-key encryption is informational: enable it under Settings → Security. A follow-up makes the require-flags refuse at startup (rather than on first secret use), treats an invalid key as fatal instead of silently falling back to plaintext, refuses the disable-encryption path up front, and accepts `1`/`yes`/`on` like every other toggle (#252). Contributed by @heidrickla (#245).
- **mTLS, API-key, TSA, CSRF, SSH and OCSP hardening**: issuing an mTLS client certificate now requires `write:user_certificates` (it accepted any authenticated role, and fell back to an arbitrary CA when none was configured); API keys are capped at auth time to their owner's *current* effective permissions, so a key minted by a since-demoted operator no longer keeps its old scopes (**upgrade note:** keys whose owner lost roles or groups lose those scopes immediately: re-mint under an appropriate owner if an integration breaks); the mTLS enrollment endpoints lost their CSRF exemption; SSH certificate extension requests are validated against the CA's configured extension list; OCSP nonces are bounded per RFC 8954; a new opt-in TSA setting can require a dedicated timestamping certificate (the endpoint itself remains public, as RFC 3161 requires); and 2FA recovery codes work again: login compared a truncated prefix, so account recovery by code always failed. A follow-up expands a stored `read:*`/`write:*` API-key scope to the owner's current permissions instead of dropping it on demotion, preserves an explicitly empty SSH extension policy (it was collapsing back to the full default set), and requires `write:cas` on the explicit-CA mTLS path (#253). Contributed by @heidrickla (#246).
- **Deployment and CI defaults hardened**: the standalone database initializer now flags the seeded admin for a forced password change like every other bootstrap path; the Docker environment example no longer ships a working database password; the development compose file binds the debugger to loopback; the Trivy CI action is pinned to a release SHA; OPNsense imports verify TLS by default (**upgrade note:** API callers that relied on the old default must pass `verify_ssl: false` explicitly: the UI checkbox is unchanged); and EST behind a TLS-terminating reverse proxy requires an explicit verification-success header instead of treating its absence as success (**upgrade note:** proxies must forward `ssl_client_verify`; clients fall back to HTTP Basic authentication otherwise). A follow-up completes the compose fix (the base file still published the application ports on 0.0.0.0), aligns the OPNsense verify-TLS default in the UI, and repairs a destructive database-reset path that dropped the schema without reseeding an admin (#255). Contributed by @heidrickla (#248).
- **The ACME Terms-of-Service text no longer interpolates HTML: in the admin preview or on the public terms page**: the preview was built by a hand-rolled regex sanitizer whose output went to `dangerouslySetInnerHTML`; it did not escape double quotes and never validated link schemes, so admin-supplied ToS text was stored XSS against any operator viewing the ACME settings page. The public, unauthenticated `/acme/terms` page rendered the same stored text server-side with the identical missing-quote escape, so a quote in a ToS URL could inject attributes there too. The preview now renders through ReactMarkdown with an http/https/mailto scheme allowlist (bare-URL autolinking, single-newline line breaks and list styling are preserved), and the server-side renderer escapes quotes before autolinking. Both are defence in depth: the CSP already blocked inline script execution on modern browsers. Contributed by @heidrickla (#247).
- **ACME finalize now validates the CSR subject, not just its SANs**: the SAN-type check added in #242 was bypassable through the certificate subject. A CSR with no SAN extension still had a SAN synthesized from its subject when signed, so an order that only proved a DNS name could finalize with `emailAddress=ceo@victim.com` in the subject and receive a certificate asserting that address: an identity the account never proved, which email-based client-certificate identity mapping (mTLS, EAP-TLS, VPN) trusts. Separately, only the first commonName was ever compared to the order, so a second `CN=admin.victim.com` rode onto the certificate unvalidated: and because the name UCM stores and displays is read from the reversed RFC 4514 subject, that smuggled name even became the identity shown for the certificate. Finalize now requires every commonName to be a validated order identifier and refuses any emailAddress in the subject, with the same `badCSR` error. Contributed by @heidrickla (#251).

### Fixed
- **User groups can be given permissions from the UI, and the help text is accurate**: group permissions have been enforced since 2.201 (a member's effective permissions are their role's unioned with those of their groups), but the group form only exposed name and description, so there was no way to actually set them: and the Users/Groups and RBAC help described a non-existent "assign a role to a group" model. The group form now has a permission picker (limited to the grantable set, never `admin:*`/`*`), the group detail panel lists a group's permissions, and the help now describes how group permissions actually work. Reported in #233.
- **A certificate with more than one commonName is recorded under the right one**: the stored and displayed `subject_cn` was taken by splitting the subject's RFC 4514 string on `,` and keeping the first `CN=` token, but that format emits RDNs in *reverse* order, so the token found was the **last** commonName. A certificate whose subject was `CN=web.example.com, CN=admin.example.com` was listed, searched and exported as `admin.example.com`. The same split also ignored RFC 4514's `\,` escape, so a comma inside another attribute (`O=Example, Inc.`) could truncate the name. Both recorders: the admin signing path and SCEP: now read the commonName from the subject itself, which is also how ACME validates it, so the name checked and the name recorded can no longer disagree. Existing rows are unchanged; re-issuing a certificate corrects its recorded name. Contributed by @heidrickla (#257).
- **Backend error messages reach the UI again**: RFC 7807 `application/problem+json` error bodies were read as plain text by the frontend's content-type check, so the backend's specific message (e.g. which password rule failed at user creation) was discarded in favor of a generic per-status string. Reported in #234, contributed by @Hemsby (#237).
- **Settings save buttons only submit their own section**: every Save button on the General, Security, Backup and Audit tabs sent the entire settings object, so an invalid field in one card silently blocked saving an unrelated one, and the Password Policy and 2FA cards had no Save button of their own at all. Each button now owns exactly its card's fields, and both cards got their own button. Contributed by @Hemsby (#238).
- **The Microsoft CA connection Save button carries its icon again**, matching the other buttons in the row. Contributed by @Hemsby (#239).
- **CRL scheduler no longer errors on offline CAs**: a CA taken offline in password-protected mode keeps its (passphrase-encrypted) key in the database, so the scheduler still selected it for CRL regeneration and raised "Password was not given but private key is encrypted" on every cycle. Offline CAs are now skipped (with a debug log), for both base and delta CRLs, consistent with every other signing path.

### Added
- **Per-EAB domain restrictions**: an EAB credential can be limited to the domains it may request certificates for: `*` (any), `*.example.com` (all sub-domains), or an explicit list; an empty list blocks issuance entirely. Enforced on ACME new-order and new-authz, on both the built-in ACME server and the proxy. Existing credentials stay unrestricted (`*`) after upgrade and new credentials default to unrestricted, so nothing breaks. Restrictions are only meaningful when EAB is required (`acme_eab_required`), since otherwise clients can register without an EAB credential (migration 069). Implements #241, contributed by @gb-123-git (#259).
- **SCEP profiles: multiple enrollment endpoints**: named profiles served at `/scep/<profile>/pkiclient.exe`, each bound to its own CA, optional certificate template (whose key usage, extended key usage and validity govern issuance), challenge password (encrypted at rest, with the same expiry window as the global challenge) and approval policy. Device certs, user certs or per-tenant enrollments each get a dedicated URL instead of sharing one global endpoint; the existing `/scep/pkiclient.exe` endpoints keep serving the global configuration unchanged. Managed from a new Profiles tab on the SCEP page (migration 068). Requested in #228, and groundwork for Intune dynamic challenge validation.
- **Delegated OCSP responder certificates renew automatically**: a daily task re-issues a responder certificate before it expires (same key pair and extensions, renewed at par) and rebinds the CA's responder configuration to the new certificate, so a short-lived OCSP signing certificate (e.g. the 90-day system template) rotates without manual action. Enabled by default; can be disabled and the renewal window tuned via configuration. Requested in #226.
- **Template key type and validity are honored at issuance via the API**: an issuance request carrying a `template_id` but no `key_type`/`validity_days` now inherits them from the template (the UI already prefilled them); explicit request values still win. Requested in #226.

## [2.203] - 2026-07-23

### Fixed
- **TSA works again for existing installations**: 2.200 required the timestamp signer to carry a critical, exclusive `timeStamping` EKU, but the signer is the configured CA's own certificate, which carries no EKU at all: every deployment that timestamped before the upgrade got a 503 on all requests, and the product offered no way to mint a compliant signer. A CA certificate is accepted again (with a recommendation to use a dedicated TSA certificate), the new `tsa_enabled` gate no longer refuses installs that configured a TSA CA before the flag existed, and a client-pinned `reqPolicy` is honored by issuing under that policy (RFC 3161 §2.4.1) instead of rejecting.
- **ACME issuance no longer fails closed on CAA DNS errors**: 2.200 turned any CAA lookup failure (SERVFAIL, timeout, unreachable resolver) into a denial and terminally invalidated the order, which broke every renewal on air-gapped and split-horizon networks. DNS errors are non-blocking again by default (a warning is logged); strict fail-closed behaviour is available with the new "fail issuance on DNS lookup errors" toggle, and a transient DNS error never invalidates the order anymore. An RFC 8657 `validationmethods` parameter is no longer enforced when the validation method is indeterminable (reused or auto-approved authorizations).
- **Renewals are no longer blocked by CA name constraints**: 2.200 started validating renewals against the chain's NameConstraints, so certificates legitimately issued before enforcement (or before constraints were tightened) became un-renewable and fleets stranded at expiry; scheduled auto-renewal even swallowed the failure silently. Renewal-at-par now graces the names a certificate already carries (single, bulk, scheduled, SCEP and EST renewals): only names *new* to the request are enforced: and auto-renewal failures are recorded in the audit trail. A CN that is not hostname-shaped (e.g. a person's name) is no longer treated as a DNS identity, and an unparseable NameConstraints extension no longer blocks all issuance from that CA.
- **SCEP accepts legacy clients again**: 2.200 required a 16-byte senderNonce and an in-window signingTime, and matched the RecipientInfo byte-for-byte against the CA certificate, which rejected fleets of already-enrolled devices (pre-RFC clients, devices without NTP, embedded stacks that re-encode the issuer). All three checks are tolerant again by default (warnings are logged); signingTime enforcement and its clock-skew window are configurable. GetCACert on an intermediate CA returns the single CA certificate again: the `application/x-x509-ca-ra-cert` chain response broke Apple/MDM enrollment (error -67731): with the full-chain response available as an option. A renewal no longer silently strips EKUs the device's current certificate already carries.
- **EST accepts legacy integrations again**: 2.200 returned 415 unless the request carried `Content-Type: application/pkcs10` (breaking plain curl scripts) and refused PEM-encoded CSR bodies; both are accepted again with a deprecation warning. Re-enrollment no longer rejects a CSR whose SubjectAltName entries are reordered or differ only in criticality, and a CSR without SAN is issued as before. Clients that need the CA chain in the enroll response (instead of `/cacerts`) can opt in.
- **Syslog forwarding keeps line framing on upgrade**: 2.200 silently switched TCP+TLS syslog to RFC 6587 octet-counting, corrupting the stream for collectors that only speak newline framing, with no way back from the UI. Existing configurations are pinned to line framing on upgrade (migration 066) and the framing is now an explicit setting.
- **Revoked certificates can no longer answer `good` from the OCSP cache after upgrade**: cache entries written before 2.200 (whose revocation-invalidation was broken) are purged once at upgrade (migration 066).
- **Wildcard ACME authorizations created before 2.200 are reusable again**: they were stored in a format the new reuse lookup never matched, forcing a dns-01 re-validation on the first renewal (fatal with certbot --manual). Existing rows are normalized at upgrade (migration 067).
- **UCM-managed ACME renewals recover when the upstream rejects `replaces`**: the RFC 9773 renewal hint is retried without the field on rejection instead of failing every renewal cycle until expiry.
- **A failed MS CA rekey submission no longer leaves the certificate paired with the wrong key**: the freshly generated key/CSR are rolled back when the submission errors or is denied, so a PKCS#12 export cannot bundle a key that never got signed.
- **Admin Sign-CSR can issue delegated OCSP responder and TSA certificates again**: 2.200 silently stripped the `OCSPSigning`/`timeStamping` EKUs on every path, including the operator explicitly signing a responder's CSR; the strip now applies only to protocol enrollees (ACME/EST), is logged, and can no longer be smuggled back in through the extra-EKUs merge.
- **OIDC provider settings are fully configurable in the UI**: 2.200 enabled ID-token verification by default but the issuer, JWKS URI and verification toggle it relies on were never exposed, so existing OIDC providers failed closed with no way to fix them without manual API calls (#227).

### Added
- **Settings previously configurable only by direct database edits now have UI and API coverage**: Certificate Transparency SCT embedding and the require-SCTs policy (with an updated default log list), OCSP response validity window, CAA issuer identifiers and enforcement mode, SCEP signingTime enforcement/clock skew/GetCACert chain, EST chain-in-response, syslog TLS verification and TCP framing, and the ACME client's TLS-ALPN-01 port. TLS-ALPN-01 (RFC 8737) is selectable when requesting certificates through the ACME client.
- **Templates now govern the issued certificate's Key Usage and Extended Key Usage**: issuing from a template previously ignored its configured KU/EKU entirely: the certificate type's built-in profile was applied instead and its EKUs were always merged in, so a template restricted to `OCSPSigning` still produced a certificate carrying `serverAuth`. When a template is selected its `extensions_template` is now the source of truth (extra EKUs are still added on top), and the certificate type selector in the issue form is disabled since the template defines it. Reported in #226.
- **Changing a template's type now updates its Key Usage / Extended Key Usage checkboxes**: the type selector previously changed nothing in the form, so every new template started from the web-server defaults regardless of the chosen type. Reported in #226.

### Added
- **`custom` certificate type at issuance**: imposes no Extended Key Usage: only the EKUs you pick end up in the certificate, and with none selected the EKU extension is omitted entirely. This makes single-purpose certificates (e.g. an OCSP responder with only `OCSPSigning`) possible from the issue form. Requested in #226.
- **OCSP Signing system template** (`ocsp_signing` type): delegated OCSP responder profile (RFC 6960): `digitalSignature` + `OCSPSigning` only, 90-day validity. Existing installations receive it automatically on upgrade. `OCSPSigning` is also selectable in the template editor's EKU checkboxes. Requested in #226.

## [2.202] - 2026-07-22

### Fixed
- **Security keys stopped working after upgrading to 2.200**: signature-counter clone detection began being enforced against a stored value that earlier releases had incremented on every login, including for the many authenticators (platform passkeys, and most FIDO2 keys) that always report a counter of zero. Those users could never present a value high enough and were locked out of their own key with `Authentication failed`. Clone detection is now only applied when the authenticator actually maintains a counter, and the inflated stored values are reset once on upgrade (migration 065); a genuine counter that fails to increase is still refused.
- **Test runs no longer write to the production log**: the suite inherited the native logging configuration and appended to `/var/log/ucm/ucm.log`. On a host that also runs UCM this polluted real logs and, when the suite ran as a different user, took ownership of the file at rotation: after which the service could no longer write its own log at all.
- **Access log was never written**: the WebSocket-capable Gunicorn worker bypassed Gunicorn's access logger entirely, so `/var/log/ucm/access.log` stayed empty on every native install no matter how many requests were served. This made it impossible to tell whether a protocol client (SCEP/EST/ACME) had even reached the server when troubleshooting. Requests are logged again.
- **EST and TSA configuration refusals are now logged**: same gap as SCEP: an unknown EST label, an unconfigured EST CA, a disabled TSA, and a TSA CA that is missing or has no certificate/key all returned an error to the client without recording anything. Contributed by @Hemsby (#224).
- **SCEP configuration refusals are now logged**: a request that reached the server and was turned away by a configuration check (CA offline, no private key, HSM-backed CA, no CA assigned) returned a 500 without recording anything, which was indistinguishable in the log from a request that never arrived. Each refusal now names its reason and the CA involved. Reported by @Hemsby.
- **Inbound SCEP requests are now logged**: only failures were recorded, so a silent log was ambiguous between "the device never reached us" and "it reached us and succeeded". Each request now logs its operation, HTTP method, source address and client User-Agent.

## [2.201] - 2026-07-22

### Security
- **Group permissions are now enforced**: `Group.permissions` was stored and editable but never consulted by authorization, so every grant made through a group was silently inert. A user's effective permissions are now their role's unioned with those of their groups, and the login response advertises the same set the API enforces. Groups can only grant permissions that are actually enforced (the previous list offered `read:certs` while endpoints require `read:certificates`) and can **never** grant `admin:*` or the `*` wildcard, so group membership is not a path to administrator. Permissions outside that set are ignored on read as well as on write, so a value introduced by an old backup or direct SQL stays inert.
- **SCEP challenge passwords now expire**: `scep_challenge_validity` was validated and stored but never applied, leaving a leaked challenge usable indefinitely. The challenge generation time is recorded and enrollment is refused once the configured window has passed. An expired challenge is an explicit refusal rather than a fall-through to the weaker no-challenge path, and renewals keep working since they authenticate with the existing certificate. Challenges created before this release are adopted on first use rather than expired on the spot, so upgrading does not lock out a deployed fleet. The challenge API now reports `expired` and `expires_at`.

### Added
- **EST CA labels** (RFC 7030 §3.2.2): EST operations are now also served under `/.well-known/est/<label>/…`, letting one deployment expose several CAs. Opt-in: map labels to CAs in the `est_labels` system setting (JSON, label → CA reference); with none configured only the existing unlabelled endpoints exist and behaviour is unchanged. An unknown label returns 404 and never falls back to the default CA, so a client is never enrolled against an authority it did not address.
- **RFC 7807 problem details on API errors**: error responses now carry the standard `type`, `title`, `status`, `detail` and `instance` members and are served as `application/problem+json`. **Not a breaking change:** the historical `error`, `message` and `code` keys are still present alongside them, so existing API clients and integrations keep working unchanged. Authentication, permission and unrouted-path errors follow the same shape as handler errors.
- **ACME certificate profiles** (draft-ietf-acme-profiles): the directory can advertise named issuance profiles under `meta.profiles`, and clients select one with the `profile` field in newOrder; the selected profile drives the issued certificate's validity and signature digest, and is echoed on the order. Opt-in: configure the `acme_profiles` system setting (a JSON map of name → `description`/`validity_days`/`digest`); with none configured the directory advertises no profiles and behaviour is unchanged. An unknown or malformed profile is rejected with `invalidProfile` (migration 064).

## [2.200] - 2026-07-21

### Added
- **ACME client protocol coverage**: upstream certificate revocation through the proxy (previously answered 501), ARI consumption (RFC 9773: suggested renewal windows and the `replaces` field on renewal orders), TLS-ALPN-01 challenge support (RFC 8737) and IP identifiers (RFC 8738).
- **ACME server conformance (RFC 8555)**: registered error types (`badNonce`, `badRevocationReason`, `caa`…), full order/authorization state machine (`processing`, `expired`, authorization failures propagate to the order), subproblem documents (§6.7.1), contact validation (`unsupportedContact`/`invalidContact`), `error` field exposed on orders, EAB `protected.url` verification, `application/jose+json` content type, ARI `replaces` tracking (migration 063).
- **SCEP (RFC 8894)**: GetCert and GetCRL operations, mandatory 16-byte senderNonce, intermediate chain in GetCACert (degenerate PKCS#7), signingTime validation, signed GetNextCACert, AES-128-CBC encryption, PasswordRecipientInfo with PBKDF2 for non-RSA clients, strict SignerInfo/RecipientInfo/eContentType validation.
- **OCSP (RFC 6960)**: multi-certificate requests (§4.1.1), unknown critical request extensions answered with `malformedRequest`, delegated responder validation (issued by the CA, within validity, OCSPSigning EKU), configurable response validity window.
- **CAA (RFC 8657/8659)**: `accounturi` and `validationmethods` parameters enforced during ACME issuance, fail-closed on critical flags and on DNS failures (SERVFAIL/timeout), `iodef` reports logged.
- **EST (RFC 7030)**: strict `application/pkcs10` content type, certs-only responses (`smime-type=certs-only`), subject+SAN comparison on re-enroll, unauthenticated `/csrattrs`, spec-conformant server-side key generation (CMS EnvelopedData §4.4).
- **TSA (RFC 3161)**: `reqPolicy` validation (`unacceptedPolicy` on mismatch), signer EKU `timeStamping` verification, hash algorithm aligned with the message imprint, per-token audit.
- **Certificate Transparency (RFC 6962)**: pre-certificate submission flow (`add-pre-chain`) with the SCT list embedded as an X.509 extension in the issued certificate (opt-in `ct_embed_sct`, with `ct_required` enforcement).
- **Misc protocol hardening**: syslog RFC 6587 octet-counting framing with TLS verify option, WebAuthn authenticator clone detection (signature counter), SSH CA allowed-principals patterns (fnmatch) with CA/cert type checks, Kerberos PKINIT EKU in the EKU catalog, RFC 4514 LDAP DN parsing.

### Security
- **OCSP cache invalidated on revocation**: revoking a certificate now purges every cached OCSP response for it (per-algorithm cache entries were missed), so revoked certificates stop being reported `good` immediately (RFC 6960 §2.2). Nonced responses are no longer cached, and lookups are scoped to the issuing CA to prevent cross-CA serial collisions.
- **ACME POST-as-GET enforced**: orders, authorizations and certificates now require a signed JWS request; they were previously readable without authentication (`renewalInfo` stays public per RFC 9773).
- **OIDC SSO id_token verification**: signature, issuer, audience, expiry and nonce are now validated against the provider's JWKS (discovery with key caching, fail-closed; migration 062). **Upgrade note:** verification defaults to on; existing OIDC providers must have their **issuer** (and JWKS URI, or a discoverable issuer) configured in Settings → SSO, otherwise OIDC logins fail closed with "OIDC issuer is not configured" until set. Verification can be turned off per provider if needed.
- **Name constraints enforced on every issuance path**: the subject and SANs are validated against the NameConstraints of the whole CA chain (not just the direct issuer) on web, ACME, EST, SCEP, renewal and approval-policy issuance; unauthorized CSR extensions are filtered from issued certificates.
- **Delegated-authority EKUs restricted for protocol enrollees**: certificates issued from a CSR via ACME/EST/SCEP can no longer carry `id-kp-OCSPSigning` or `id-kp-timeStamping`, which would otherwise let a domain-validated client mint an OCSP delegated responder for the whole CA.
- **SCEP GetNextCACert response is now signed** as required by RFC 8894.
- **Certificate Transparency policy applied on all issuance paths**: SCT embedding and the `ct_required` gate now apply to ACME- and EST-issued certificates, not only the web issuance path.

### Fixed
- **ACME pre-authorization** (RFC 8555 §7.4.1) crashed when validating a challenge on an authorization not bound to an order.
- **ACME wildcard orders** kept the `*.` prefix in the authorization identifier and omitted the `wildcard: true` flag.
- **CRL scheduler** used delta CRL metadata to decide full-CRL regeneration timing.
- **Microsoft AD CS: admin channel test now uses the form's unsaved values**: changing e.g. the WinRM transport no longer requires saving before testing, and a test never persists anything.
- **Microsoft AD CS: inventory sync no longer duplicates certificates signed through UCM**: deduplication matches the CA's RequestId and compares serial numbers under both byte orders (`certutil` reports serials with reversed byte pairs).
- **Microsoft AD CS: imported certificates can now be renewed**: when the original CSR/key is not in UCM, renewal generates a fresh key pair and a CSR with the same subject and SANs (rekey) and submits it to the issuing connection; a "No Key" badge on the certificate detail makes key-less imports explicit.
- **SSH host CA setup script** printed an API signing example with a nonexistent endpoint and the CA name where its id belongs.

## [2.199] - 2026-07-20

### Added
- **ACME proxy advertises Renewal Information (ARI, RFC 9773)**: the proxy directory now exposes a `renewalInfo` endpoint served locally from the stored certificate, so ACME clients can schedule renewals of proxy-issued certificates. Imported certificates now populate AKI/SKI and serial number so their ARI `certID` resolves.
- **Configurable trust store sync limit**: the maximum number of certificates fetched per sync is now adjustable from the Trust Store page instead of being hardcoded.

### Changed
- **Generic external-CA metadata for ACME proxy certificates**: certificates issued through the ACME proxy are stored with source `acme_client` and labelled with the external account name (e.g. Actalis, ZeroSSL) instead of the hardcoded "Let's Encrypt" identity. Proxy orders are pinned to their external CA account, and the ACME history view shows the account label with a new `acme_client` source filter.

### Security
- **ACME EAB HMAC keys encrypted at rest**: external account EAB secrets (`acme_client_accounts.eab_hmac_key` and the legacy `acme.client`/`acme.proxy` SystemConfig values) are now encrypted with the master key on write, transparently decrypted on read, and rewritten by migration 061 where encryption is enabled. Legacy plaintext values remain readable.

## [2.198] - 2026-07-20

### Changed
- **SSO role mapping multi-match resolution is now formalized**: when several of a user's external groups match mapping entries, the highest-privilege role wins (admin > operator > auditor > viewer). Previously the result silently depended on the storage order of the mapping entries. Documented in the role mapping help text. (#221)

### Security
- **ACME proxy no longer echoes upstream failure details**: directory, nonce, order, authorization and challenge errors now return a generic message to the ACME client, with the diagnostic kept in the server log. A URL slug matching no enabled proxy endpoint returns 404 instead of a 500.
- **ACME proxy finalize fails closed**: an order bound to an owner is refused (403) when no requester identity can be derived from the verified JWS, instead of proceeding unbound.

### Fixed
- **SSO mapping editor row shuffling**: editing the external-group name of any row no longer reorders the list on every keystroke, and transiently typing a name that collides with another entry no longer destroys that entry. Rows now keep a stable identity while editing. (#222)
- **mTLS certificate PKCS12 export with encryption at rest enabled**: the export read the stored private key without decrypting it, so it failed whenever key encryption was active. An unusable stored key now returns a clear error instead of a generic server error.
- **dns-01 challenge TXT name for wildcard domains**: the wildcard prefix strip removed any leading run of `*` and `.` characters, producing a wrong `_acme-challenge` owner name for domains whose label started with a dot-adjacent wildcard form.
- **Certificate requests with an invalid CSR signature are now rejected** (400) instead of being accepted for issuance.
- **Revocation with a future `invalidity_date` is now rejected** (400): RFC 5280 §5.3.2 defines it as a past compromise time (5 minutes of clock skew allowed).
- **Removing a certificate hold no longer leaves the certificate mis-staged** when the delta CRL `removeFromCRL` entry cannot be written; the failure is reported instead of silently continuing, and a failed delta emission no longer aborts the unhold.
- **EC curve names containing hyphens** (`ECDSA-P384`, `NIST P-521`) are now accepted wherever a curve can be specified.

## [2.197] - 2026-07-19

### Added
- **Named protocol URLs can be enabled on existing CAs**: the opt-in previously available only at CA creation can now be enabled afterwards from the CRL & OCSP page (or `PATCH /api/v2/cas/<id>` with `namedUrls`). Auto-generated CDP/AIA URLs are rewritten to the slug form and newly issued certificates embed it; already-issued certificates keep their refid URLs, which continue to resolve. Enabling remains irreversible. (#207)

### Fixed
- **ACME proxy `Link: rel="up"` header**: the authorization link returned on challenge responses doubled the `/acme/proxy` path segment, sending clients that re-poll their authorization (Traefik/lego) to a nonexistent URL. (#217)
- **ACME proxy certificate download latency**: DNS-01 TXT cleanup now runs in a background thread instead of blocking the certificate response on live DNS-provider API calls. (#218)
- **ACME proxy order lookup on certificate download**: the upstream certificate URL is now persisted on the proxy order when it first appears (finalize or order poll), so the download resolves its order with one indexed query instead of a live upstream round-trip per accumulated pending order. (#219)
- **ACME proxy no longer forwards the upstream `Link` header**: its `rel="alternate"` entries point directly at the real CA and cannot be authenticated by proxy clients; the preferred chain is already resolved server-side and served in the body. (#220)
- **CRL & OCSP details panel layout**: the "Full CRL Schedule" and "Delta CRL" blocks now render as framed sections, consistent with the rest of the panel.

## [2.196] - 2026-07-18

### Added
- **ACME loopback upstream opt-in**: a new toggle (Let's Encrypt settings / `acme.client.allow_loopback_upstream`, default off) allows the ACME client and proxy to reach an upstream CA on a loopback address (a colocated Pebble/step-ca on 127.0.0.1). Cloud-metadata targets remain blocked unconditionally.

### Fixed
- **Security-key (WebAuthn) login restored**: after the per-user credential count was removed from `/auth/methods` (username-enumeration hardening), the login page stopped offering the security-key option and auto-attempt. The UI no longer depends on that count: it auto-attempts based on the device's saved method and always offers the security-key button when the browser supports it.
- **WebAuthn username-enumeration oracle closed**: `POST /auth/login/webauthn/start` returned a challenge only for users with a registered key (200) versus a 401 otherwise, and `/verify` used distinguishable errors. Both now return identical, well-formed responses for unknown, credential-less, and real users (a deterministic per-username decoy credential), removing the account-existence oracle.
- **No default `serverAuth` EKU on issuing CAs**: intermediate CAs created via the API without an explicit `extendedKeyUsage` were given a `serverAuth` EKU, which (via EKU chaining) invalidated clientAuth / emailProtection / OCSPSigning leafs issued beneath them, including delegated OCSP responders. Issuing CAs now have no EKU by default; constrain them explicitly via `extendedKeyUsage`.
- **ACME proxy serves the preferred certificate chain**: the per-account preferred chain was computed and stored but the upstream default chain was returned to the client; the selected chain is now the one delivered.
- **ACME proxy order ownership binding**: new-order and finalize now bind an order to the account resolved from the request `kid`, so a different account can no longer finalize someone else's order. The previous binding only took effect for JWK-signed requests, which RFC 8555 new-order/finalize never are.
- **ACME DNS-01 self-check is advisory**: a local resolver that cannot see the challenge TXT record (split-horizon or filtered egress DNS) no longer aborts renewal or proxy issuance before the challenge is submitted; the CA remains the authority. Set the propagation timeout to 0 to skip the pre-check entirely.
- **SAN URI validation**: the issuance/CSR forms now accept authority-less URIs (`urn:`, `mailto:`, `did:`), matching what the API already allowed.
- **Account page PKCS#12 labels**: two missing translation keys rendered as raw identifiers on the mTLS certificate export controls.
- **Signed CSR history panel**: clicking "View certificate" no longer throws a runtime error.
- **ACME auto-renewal toggle persistence**: the Let's Encrypt auto-renewal switch sent a field the API did not read, so the setting never saved; it now uses `renewal_enabled`.

### Translations
- Completed the ACME "verbose logs" label and description across all locales.

## [2.195] - 2026-07-18

### Added
- **Named protocol URLs per CA (opt-in)**: a CA created with `namedUrls` gets an immutable unique slug derived from its name, used instead of the random id in CDP/AIA URL paths (`/cdp/my-issuing-ca.crl`); both slug and refid forms always resolve. Easier manual configuration of CRL/OCSP paths in relying products; refid stays the default. Migration 060. (#207)
- **Full CRL schedule per CA**: CRL validity (`nextUpdate` window) decoupled from the publish cadence, with `next_publish` exposed in CRL metadata and the scheduler republishing on the configured interval; configurable CRL signature digest (SHA-256/384/512). New `GET|POST /api/v2/crl/<ca_id>/config`, CRL & OCSP page UI, migration 059. (#207)
- **Readable CRL download filename**: CDP downloads suggest `{ca-slug}-{refid8}.crl` via `Content-Disposition`; URLs are unchanged (they are embedded in issued certificates). (#207)
- **Clock-skew tolerance on issuance**: issued certificates backdate `notBefore` by a fixed 15 minutes so relying parties with slightly slow clocks accept fresh certificates; `notAfter` stays anchored on the requested validity. (#207)
- **Port 80 for protocol endpoints**: documented the supported ways to serve CDP/OCSP/AIA on port 80 (systemd `CAP_NET_BIND_SERVICE`, reverse proxy, Docker port mapping). (#207)

### Fixed
- **Template digest honored at issuance**: certificates issued from the certificate menu were always signed SHA-256 regardless of the template's configured digest; the template link (`template_id`) is now persisted on the issued row. (#207)
- **Template usage counter**: the templates list/detail now return a live `usage_count` computed from issued certificates (the UI previously displayed a field the API never provided). (#207)

## [2.194] - 2026-07-17

### Fixed
- **CSR SKI/AKI injection**: Subject Key Identifier and Authority Key Identifier from a client CSR are no longer copied into the issued certificate. SKI is always derived from the subject public key; AKI always from the issuing CA's SKI (public-key fallback). Prevents enrollee-controlled key-identifier spoofing (RFC 5280 §4.2.1.1 / §4.2.1.2).
- **EE and intermediate AKI**: end-entity and intermediate certificates set AKI from the issuer certificate's SKI when present, matching CRL AKI behaviour.
- **CA AIA caIssuers**: intermediate CA certificates now include AIA `caIssuers` (and OCSP) from the parent CA when configured, mirroring the end-entity path (RFC 5280 §4.2.2.1).
- **CRL invalidityDate**: optional `invalidity_at` / API `invalidity_date` on revoke is emitted as CRL entry extension §5.3.2 (migration **058**).
- **Unhold + delta CRL**: lifting `certificateHold` emits a delta CRL entry with reason `removeFromCRL` when delta CRL is enabled, then regenerates the full CRL (§5.3.1).
- **CRL Authority Key Identifier (RFC 5280 §5.2.1)**: full and delta CRLs now set AKI from the issuing CA's Subject Key Identifier (with public-key fallback if SKI is absent), instead of copying the CA certificate's AKI (which points at the parent for intermediates). Clients that match CRL AKI to the signing CA SKI no longer reject intermediate CRLs. (#202)
- **CRL RFC 5280 profile follow-up**: omit `IssuingDistributionPoint` on delta CRLs so base+delta both omit IDP (§5.2.4); guard `FreshestCRL` so missing CDP no longer raises (§5.2.6); omit `unspecified` reasonCode and restrict `removeFromCRL` to delta CRLs (§5.3.1); shared AKI helper; accurate `revoked_count`.

### Tests
- Regression coverage for #202: intermediate full/delta CRL AKI≠parent, root CRL, SKI-missing fallback, and unauthenticated regenerate gates.
- RFC 5280 CRL profile suite: IDP parity, FreshestCRL, reasonCode, AKI smoke, auth gates, openssl lab text dump.
- Cert/CRL profile gaps suite: CSR SKI/AKI overwrite, CA AIA caIssuers, invalidityDate, unhold removeFromCRL, auth gates, openssl lab.
- Lab scripts: `scripts/lab_crl_openssl_verify.py`, `scripts/lab_rfc5280_cert_crl_profile.py`.

### Docs
- ADMIN_GUIDE / SECURITY / TESTING / API_REFERENCE updated for CRL profile, CSR SKI/AKI policy, and optional `invalidity_date`.

## [2.193] - 2026-07-17

### Changed
- **WinRM admin channel dependencies bundled**: `pywinrm` and `requests-ntlm` are now part of the default requirements (pure-python wheels), so the Microsoft CA admin channel (revoke/unrevoke, CRL publish, inventory sync) works out of the box on Docker, DEB and RPM without a manual `pip install`: previously impossible in policy-restricted or air-gapped deployments. `requests-kerberos` stays optional (C-extension dependencies). (#159)

### Added
- **ACME preferred certificate chain**: per-account `preferred_chain` (trust-anchor CN, e.g. `ISRG Root X1`) selects an RFC 8555 `Link: rel="alternate"` chain during certificate download in the ACME client and proxy; matches last cert subject or issuer CN; alternate issuer chains are rebuilt with the primary leaf when intermediates differ; UI field on the multi-CA account manager. (#197)

### Fixed
- **SoftHSM token persistence in Docker Compose**: `docker-compose.yml` and `docker-compose.simple.yml` now mount `ucm-hsm-tokens:/var/lib/softhsm/tokens` like `docker-compose.hsm.yml` already did. Without it, the token auto-initialized by the entrypoint was lost on container re-creation, orphaning the `SoftHSM-Default` provider row and any keys stored under it. (#195)
- **PKCS#11 config key normalization (#198)**: migration **057** rewrites legacy `library_path`/`pin` rows to `module_path`/`user_pin`; startup repair for existing SoftHSM-Default; runtime alias acceptance in `PKCS11Provider`. Extends #194.

### Security
- **ACME proxy post-directory SSRF**: upstream directory, nonce, and signed POST-as-GET calls now use DNS-pinned `safe_request_get` / `safe_request_head` / `safe_request_post` with `validate_url_not_cloud_metadata()`, matching the hardened ACME client path.

## [2.192] - 2026-07-11

### Security
- **`/api/v2/auth/methods` trusted-proxy gate**: the unauthenticated auth-method discovery endpoint re-parsed reverse-proxy `X-SSL-Client-*` headers without checking `is_request_from_trusted_proxy()`, so a remote caller who knew an enrolled certificate serial could learn the mapped UCM username (`mtls_user`) without a session. The endpoint now applies the same trusted-proxy gate as `login_mtls()`. (GHSA-p4hj-mmxv-xh65)
- **Legacy settings webhook test DNS rebinding**: `POST /api/v2/settings/webhooks/<id>/test` validated the URL once then called bare `requests.post()`, which re-resolved DNS and could reach cloud metadata or loopback despite the check. The test path now uses DNS-pinned `safe_request_post()`, matching the hardened `/api/v2/webhooks` delivery path. (GHSA-q7j8-h9jm-qxw8)
- **ACME multi-CA account directory SSRF**: creating or registering an external ACME CA account accepted any `https://` `directory_url` and fetched it with an unpinned HTTP client, allowing loopback/cloud-metadata targets despite the narrow SSRF guard used elsewhere. Account create/register now validates with `validate_url_not_cloud_metadata()` (RFC1918 internal CAs remain allowed) and directory fetch uses DNS-pinned `safe_request_get()` with the configured `acme.client.verify_ssl` setting preserved. (GHSA-5p92-5vpr-2x5w)
- **Smart import / OPNsense CA import permission gate**: CA (and private-key) ingestion now requires `write:cas`, matching `POST /api/v2/cas/import`. Smart import gates on parsed CA presence in the content (cert-only imports still work with `write:certificates` alone). (GHSA-rgcp-9wxj-6896)
- **Smart import CA gate bypass for legacy CA certs without BasicConstraints**: the `write:cas` gate classified CA material by `BasicConstraints CA:true` alone, so a legacy root that asserts `keyCertSign` in Key Usage but omits BasicConstraints was treated as a leaf and could be imported (and routed into the CA store) with `write:certificates` only. Import now treats a certificate as CA material when it has either `BasicConstraints CA:true` or `keyCertSign`, both for the permission gate and for CA-vs-leaf routing.
- **SAML IdP metadata fetch DNS rebinding**: `POST /api/v2/sso/saml/metadata/fetch` now uses DNS-pinned `safe_request_get()` instead of a bare `requests.get()` after one-shot SSRF validation. (GHSA-9crx-4487-wvxc)
- **Global search user PII scope**: `GET /api/v2/search` returns user email/role only when the caller holds `read:users`, aligning with `/api/v2/users`. (GHSA-4v84-cxgw-8g4g)
- **`/api/v2/auth/methods` username enumeration**: pre-authentication responses no longer expose per-user `mtls_certificates` counts that leak valid usernames (distinct from GHSA-p4hj header-forgery). (GHSA-xxhm-683g-fjj5)
- **ACME proxy EAB gate on new-order**: when `acme_eab_required` was enabled, `POST /acme/proxy/new-order` required both `jwk` and `kid` in the protected header, but RFC 8555 §6.2 makes them mutually exclusive, so every request was rejected (kid-authenticated orders failed with "Missing JWK"). The gate now requires `kid` (registered account) only.
- **ACME proxy concurrent cert/order mis-binding**: `get_certificate()` picked the newest pending proxy order instead of matching the upstream `certificate` URL, so concurrent orders could return the wrong certificate. Certificate download now resolves the order via upstream `certificate` URL; finalize also binds the requester JWK thumbprint when stored on the order.
- **ACME client post-directory SSRF**: after the initial directory fetch was pinned (GHSA-5p92), `_get_nonce()` and `_post()` still used unpinned `session.head()` / `session.post()` for URLs embedded in directory JSON, allowing DNS rebinding to loopback or cloud metadata. All ACME client outbound calls now validate with `validate_url_not_cloud_metadata()` and use DNS-pinned `safe_request_head()` / `safe_request_post()`.

### Added
- **Certificate list: filter by source**: the Certificates page has a new **Source** filter (multi-select) alongside status and issuer, to narrow the list by issuance origin: Manual, Import, Local ACME, Let's Encrypt, SCEP, EST, and Microsoft AD CS. Backed by `GET /api/v2/certificates?source=<...>` (repeatable for multi-select); legacy rows with no recorded source are matched under "Manual".
- **Public endpoints GUI: admin, protocol HTTP, and ACME vhost**: Settings → General → **Endpoints publics** to configure canonical admin URL (`base_url`), protocol HTTP base (`protocol_base_url`), and ACME public vhost with effective ports from `HTTPS_PORT` / `HTTP_PROTOCOL_PORT`. Includes dynamic CORS origins, **Utiliser l'URL du navigateur**, and **Vérifier DNS et TLS** preflight (local, corporate/internal via `UCM_CORPORATE_DNS_SERVERS`, and public resolvers) plus TCP/TLS reachability checks. Host middleware soft-redirects IP/alias hosts to the canonical admin origin, serves ACME paths on the split vhost only, and rejects untrusted `X-Forwarded-Host` when ProxyFix is enabled. API: `GET/PATCH/POST /api/v2/settings/public-endpoints`. Docs: `docs/testing/PUBLIC-ENDPOINTS.md`. (#186)
- **Microsoft AD CS: CA control panel: approve/deny pending requests and CA health (admin channel)**: the connection now surfaces a control panel (over the WinRM admin channel) to manage requests that are awaiting CA manager approval: list pending requests, approve them (`certutil -resubmit`, with the issued certificate imported into UCM automatically), or deny them (`certutil -deny`). It also shows a CA health snapshot: CA service status, CA certificate expiry, CRL next-update, and pending-request count: assembled from locale-neutral sources so it works regardless of the CA's display language. Pending listing and health need `read:certificates`; approve/deny need `admin:system`. Completes the CA management surface for #185; verified end-to-end against a Windows Server 2025 AD CS (approve → issued → imported, deny → request marked denied on the CA). (#185)
- **Microsoft AD CS: CA inventory sync: import certificates issued directly on the CA (opt-in)**: building on the WinRM admin channel, UCM can now import certificates that were issued on the Windows CA outside UCM (native tools, autoenrollment, or before UCM was deployed), so it can track the whole certificate lifecycle rather than only what it issued itself. The sync reads the CA database with `certutil -view`, imports certificates UCM doesn't already have (deduplicated by serial), and is incremental by request id (with a full-rescan option). A reconciliation view lists certificates present on the CA but not in UCM, and UCM certificates for that connection absent from the CA. Runs every 6 hours for opted-in connections plus an on-demand "Import from CA" action; import needs `admin:system`, reconciliation needs `read:certificates`. Completes the CA inventory sync requested in #185; verified end-to-end against a Windows Server 2025 AD CS. (#185)
- **Microsoft AD CS: WinRM admin channel: revoke, unrevoke and publish CRL on the CA (opt-in)**: a Microsoft CA connection can now carry an optional WinRM administration channel so UCM performs real management operations on the Windows CA (which AD CS Web Enrollment cannot do). Revoking an MS-CA-issued certificate in UCM now propagates the revocation to the CA (`certutil -revoke` + CRL publish); lifting a certificateHold propagates the unrevoke; and a "Publish CRL" action forces the CA to issue a fresh CRL. Auth is NTLM or Kerberos over HTTP/HTTPS (Kerberos+HTTPS recommended); credentials default to the connection's own, with optional override fields for a dedicated least-privilege "Issue and Manage Certificates" account (required for mTLS-enrolled connections, which have no reusable WinRM credential). Serial numbers are validated as hex and no user-supplied string reaches the remote shell. `pywinrm` is an optional dependency (lazy-imported; the rest of UCM and installs without AD CS never require it). Management operations require `admin:system`. Verified end-to-end against a Windows Server 2025 AD CS (revocation in UCM confirmed as disposition "Revoked" in the CA database). (#185)
- **Microsoft AD CS: CRL-based revocation sync (opt-in)**: a Microsoft CA connection can now periodically fetch the CA's CRL and mark certificates revoked on the CA as revoked in UCM (strictly one-way, CA → UCM; certificates revoked locally in UCM are never un-revoked). The CRL URL is taken from the connection settings or auto-detected from the CRL Distribution Point of certificates issued by that CA, the CRL signature is verified against the CA certificate before anything is applied, and the revocation date/reason are taken from the CRL entry. Runs hourly for opted-in connections, plus a "Sync CRL now" button and `POST /api/v2/microsoft-cas/<id>/sync-crl`. First step of the CA inventory sync discussed in #185; verified end-to-end against a Windows Server 2025 AD CS (revocation done with `certutil -revoke` on the CA propagated to UCM by the scheduled sync). (#185)

### Fixed
- **Microsoft AD CS: pending requests are now recognized on non-English CAs**: the `certsrv` client only matches the English "Certificate Pending" enrollment page, so against a localized AD CS (e.g. a French-language CA) a genuinely pending request was misreported as denied: signing returned a 400: and polling a still-pending request failed with a 500. UCM now classifies the AD CS response using the locale-independent HTML markers certsrv itself emits (the `locInfoReqID` element id, and the numeric request disposition code where 5 = under submission and 2 = denied) instead of the translated text, so submit returns a proper "pending" status and polling keeps returning "pending" until the CA manager acts. Verified end-to-end against a French Windows Server 2025 AD CS. (#159)
- **Renewing a certificate issued by a Microsoft AD CS connection now goes through the connector**: renewal previously used the local re-sign path, which failed with "Issuing CA not found" (or "CA private key not available") because the issuing CA's key lives on the Windows CA. UCM now resubmits the certificate's original CSR (same key, subject and SANs) to the AD CS connection and template that issued it, and updates the certificate in place; if the CA holds the request for manager approval, the renewal is tracked like any pending MS CA request. EOBO-issued certificates require the same elevated permission to renew as to issue. Reported in #159. Verified end-to-end against a Windows Server 2025 AD CS.

### Changed
- **Revoking a Microsoft-CA-issued certificate now states that the revocation is local to UCM**: AD CS Web Enrollment has no revocation endpoint, so UCM cannot propagate the revocation to the Windows CA. The API response and the revoke confirmation dialog now say so explicitly (`meta.msca_local_only` for API consumers) and remind you to revoke the certificate on the CA itself. Reported in #159.


## [2.191] - 2026-07-10

> ⚠️ **Upgrade note. LDAP/SSO certificate verification is now enforced.** Before this
> release, an LDAP/SSO provider with **"verify SSL" enabled but no CA bundle uploaded**
> silently performed **no** certificate validation. It now validates the LDAP server
> certificate against the system trust store. **Action required:** if your LDAP server
> uses a private or self-signed certificate that is not in the host's system trust store,
> upload its CA as the provider's CA bundle before upgrading, or those logins will start
> failing with a TLS validation error. Providers with "verify SSL = off" are unaffected.
> See #181.

### Security
- **LDAP TLS was not validated when "verify SSL" was on but no CA bundle was set**: with SSL verification enabled but no CA bundle uploaded, the LDAP/SSO TLS builder fell back to ldap3's default TLS, which does not validate the server certificate, so a "verify SSL = on" provider silently performed no verification (MITM exposure on LDAP auth). It now validates against the system trust store (`CERT_REQUIRED`). **Note:** verification is on by default: an LDAP server using a private/self-signed certificate that is not in the system trust store must now have its CA uploaded as the provider CA bundle (previously such setups connected without validation). Explicit "verify SSL = off" is unchanged. Contributed by @heidrickla (#181).
- **SSRF guard could be bypassed via unspecified and IPv4-mapped IPv6 addresses**: the outbound-URL guard (webhooks, SSO discovery, ACME proxy) checked loopback but not the unspecified address (`0.0.0.0` / `::`, which route to loopback on most systems), and matched the cloud-metadata deny-list by string, so an IPv4-mapped IPv6 encoding (e.g. `::ffff:169.254.169.254`) slipped past. The guard now collapses IPv4-mapped IPv6 to IPv4, compares against a parsed-IP deny-set, and treats unspecified addresses as forbidden. Contributed by @heidrickla (#182).
- **Outbound request hardening: default timeout + DNS-rebinding fix**: the SSRF-pinned request helpers sent no default `timeout`, so a stuck upstream could hang a worker indefinitely; they now default to 30s (overridable). The ACME proxy connection test validated the host and then fetched via `urllib.urlopen`, which re-resolved the hostname independently (DNS-rebinding window); it now fetches through the pinned SSRF-safe helper so resolution, deny-list re-validation, and the pinned connection all use the same IP. Contributed by @heidrickla (#183).

### Changed
- **SCEP crypto migrated off the unmaintained pyCrypto to pyca/cryptography**: the SCEP crypto helpers and message parser now use `cryptography`'s ciphers (AES-256-CBC, 3DES-CBC) instead of `pycryptodome`, which is dropped as a dependency. The algorithms are standard so ciphertext is byte-identical and existing SCEP clients' messages keep decrypting unchanged. Contributed by @heidrickla (#184).

### Fixed
- **SCEP auto-approve enrollment crashed on a naive/aware datetime comparison**: when clamping an issued certificate's validity to the CA's expiry, the code compared `utc_now()` (naive-UTC) against the CA certificate's timezone-aware expiry, raising `can't compare offset-naive and offset-aware datetimes`. The SCEP handler masked it as a generic failure, so every auto-approved enrollment failed with "Internal SCEP processing error" (the renewal validity-window check had the same flaw). Both comparisons are now done consistently, with a regression test that issues against an online CA. Verified end-to-end with a real SCEP client (enrollment now returns SUCCESS).
- **`api.v2` failed to import on non-POSIX platforms**: `api/v2/system/https.py` did an unconditional top-level `import pwd` (a Unix-only stdlib module), and since `api/v2/__init__.py` imports every submodule eagerly, the whole `api.v2` package (and the test suite) failed to import on Windows with `ModuleNotFoundError: No module named 'pwd'`. `pwd` is now imported lazily inside the two `chown` sites and skipped gracefully off POSIX; Linux behaviour is unchanged. Contributed by @heidrickla (#179).
- **Removed unreachable dead code in the backup service**: `BackupService._encrypt_private_key` had a `return` after its real `return`, dead code that would have leaked the plaintext key if ever reached. Contributed by @heidrickla (#180).


## [2.190] - 2026-07-10

### Fixed
- **API-key creation rejected valid permission resources**: the permission validator in `POST /api/v2/account/apikeys` used a hardcoded resource list that had drifted from the scopes actually enforced by the API: keys could not be scoped to `csrs`, `user_certificates`, `templates`, `truststore`, `est`, `hsm`, `ssh`, `policies`, `approvals`, `key_recovery`, `audit`, `groups` or `sso` (e.g. `write:csrs`, required to sign a CSR, was rejected: leaving CSR signing reachable only with a full-access `*` key). The valid set is now derived from `ROLE_PERMISSIONS` plus the admin-only resources (`users`, `system`, `sso`), with a regression test that scans every `@require_auth` scope so the validator can no longer drift. Contributed by @heidrickla (#178).


## [2.189] - 2026-07-09

### Added
- **ACME LOT A: shared DNS self-check for proxy and renewal**: the ACME proxy and auto-renewal paths no longer use a blind fixed 30s sleep after publishing the DNS-01 TXT record. Both now poll actively via `services/acme/dns_selfcheck.py`, honouring `acme.client.dns_propagation_timeout` (same setting as the ACME client auto-poll). If the TXT is still missing when the timeout elapses, the proxy skips upstream challenge submission and marks the challenge `dns_not_ready` instead of burning the token on the upstream CA. Renewal cleans up DNS TXT records on propagation or finalization failure.
- **ACME renewal partial TXT cleanup**: multi-domain renewals now mark DNS TXT records for cleanup as soon as the first `create_txt_record` succeeds, so a failure on a later domain no longer leaves earlier TXT records behind.
- **GUI toggle: verbose ACME/DNS diagnostics**: **ACME → Let's Encrypt → Verbose ACME/DNS logs** (`acme.client.debug_logging`) promotes DNS resolver diagnostics (poll ticks, per-resolver failures, lookup source) from DEBUG to INFO for troubleshooting propagation issues without raising the global log level. The flag is memoized per app context, so hot poll loops do not query the database per log line. Default off.

### Changed
- **ACME client DNS self-check refactor**: `_dns_selfcheck` / timeout reading in `orders.py` now delegate to the shared `dns_selfcheck` module used by proxy and renewal, keeping one implementation for poll interval, logging, and timeout semantics.

### Fixed
- **AD CS Kerberos authentication crashed on a missing unused dependency**: the kerberos auth mode built the certsrv client in NTLM mode before attaching the Kerberos handler, which made the certsrv library import `requests_ntlm` even though it was never used. Every Test Connection / sign in kerberos mode failed with "No module named 'requests_ntlm'". The client is now built with a neutral placeholder auth and the Kerberos handler attached directly; all three auth modes (basic, certificate/mTLS, kerberos) smoke-tested end-to-end against a Windows Server 2025 AD CS.

## [2.188] - 2026-07-08

### Security
- **DNS provider credentials encrypted at rest (GHSA-38cv-3c4g-w55w)**: DNS-01 provider API keys/tokens (Cloudflare, Route53, …) were stored as plaintext JSON in `dns_providers.credentials` despite the column being labelled encrypted, so anyone with database read access (or a raw export of the field) obtained domain-control credentials. The field is now encrypted at rest via a model property (utils.encryption Fernet, mirroring the EAB HMAC key), read paths transparently decrypt (legacy plaintext rows still read), and migration `052` encrypts any pre-existing rows. Backup export/restore round-trips the decrypted value so cross-machine restore keeps working; regression tested (round-trip, at-rest ciphertext, constructor/restore path, migration idempotency). Reported externally by Ralph.
- **Dev-dependency advisories**: bumped transitive build/lint tooling out of vulnerable ranges via npm overrides: `js-yaml` → 4.3.0 (GHSA-h67p-54hq-rp68, quadratic-complexity DoS in merge-key handling; pulled in by eslint) and `@babel/core` → 7.29.7 (GHSA-4x5r-pxfx-6jf8, arbitrary file read via `sourceMappingURL`; pulled in by @vitejs/plugin-react). Both are build-time only and never shipped in the runtime bundle.


## [2.187] - 2026-07-08

### Added
- **Configurable public vhost for ACME directory URLs**: a dedicated public hostname/port (`acme_public_vhost`, `acme_public_port` in Settings → General) can now be advertised in the local ACME server and ACME proxy directory URLs (`/acme/*`, `/acme/proxy/*`), independent of the admin UI URL: the split admin/ACME reverse-proxy topology (e.g. `admin.ucm.example.com` vs `acme.ucm.example.com` behind one wildcard certificate). JWS verification accepts both the advertised public origin and the inbound URL; without a configured vhost, behavior is unchanged (request host). Wildcard hostnames are rejected for the vhost value (TLS SAN concept, not an advertised URL), and an optional `acme_public_tls_cert_id` records which managed certificate to deploy on the ACME vhost (metadata only). Settings APIs expose `acme_public_base_url` / `acme_proxy_public_base_url` and the UI directory URLs follow the configured origin (#173, thanks @fredlubrano).

### Changed
- **SQLAlchemy 2.0 `Session.get`**: all 353 `Model.query.get()` / `query.get_or_404()` call sites migrated to `db.session.get()` / `db.get_or_404()`, eliminating ~4500 `LegacyAPIWarning` per test run ahead of a future SQLAlchemy major bump.

### Security
- **CSR extension policy on certificate issuance**: the shared CSR signer copied every requested extension into the issued certificate verbatim, so a crafted CSR carrying `BasicConstraints CA:true` (and `keyCertSign`) submitted through EST, SCEP or ACME enrollment could obtain a working subordinate CA: a trust escalation from an enrollment endpoint. Leaf certificate types now force `BasicConstraints(ca=False)` and strip the CA-only key-usage bits; only the explicit intermediate-CA signing flow may assert CA powers. Regression tested.
- **SCEP unauthenticated auto-enrollment when no challenge is set**: per RFC 8894 §2.4 an omitted `challengePassword` allows unauthenticated authorisation, so with auto-approve enabled and no challenge configured any anonymous client on the public SCEP endpoint received a CA-signed certificate. Initial `PKCSReq` auto-issuance is now refused unless a challenge is configured (manual-approval mode and renewals are unaffected); `UCM_SCEP_ALLOW_NO_CHALLENGE=1` opts back in for isolated deployments.
- **Key-strength floor on EST and SCEP enrollment**: both protocols now reject CSRs whose public key is below policy (RSA < 2048, non-NIST EC curves) instead of signing weak/exotic keys, matching the UI/API issuance floor (EST RFC 7030 §3.7 and SCEP defer key policy to the local CA).
- **EST request-body cap bypass via chunked encoding**: the body-size limit only inspected `Content-Length`, so a `Transfer-Encoding: chunked` request could stream an unbounded body into memory. The body is now read with a hard cap on the request stream regardless of framing.

### Fixed
- **Broken settings restore endpoint**: `POST /api/v2/settings/backup/restore` passed a temp-file path where the service expects raw bytes, so it returned 500 on every call and left the uploaded (encrypted) backup in `/tmp` on each attempt. It now reads the upload as size-capped bytes in memory (no temp file) and restores correctly.
- **mTLS certificate import always failed**: `POST /api/v2/mtls/enroll-import` crashed on every valid PEM (undefined variable, then a str stored into the binary `cert_pem` column). The endpoint now imports and enrolls correctly; covered by a regression test.
- **Public ACME vhost hardening (post-#173 review)**: the local ACME server now accepts the JWS `url` on both the advertised public origin and the inbound request origin (the tolerance moved into `verify_jws` itself, shared with the proxy, so in-flight orders survive an `acme_public_vhost` change on `/acme/*` too); CAA enforcement and `caaIdentities` follow the configured public hostname instead of the inbound `Host`; the vhost is validated as a real FQDN (rejects `..`, leading/trailing hyphens, single labels); non-string vhost values and out-of-band garbage port rows return 400/defaults instead of 500; the public origin is memoized per request (one combined SystemConfig read instead of up to 10 per proxy request); the TLS certificate is picked from a dropdown of key-bearing certificates instead of a raw database id, and clearing it removes the config row; the CA Accounts panel shows the same public directory URLs as the other tabs.


## [2.186] - 2026-07-06

### Fixed
- **ACME proxy `/directory` on fresh install**: the legacy `/acme/proxy/directory` and `/new-nonce` endpoints returned a 500 (`No external ACME CA account configured for the proxy`) on a brand-new instance before any external CA account was added, because the proxy service resolved the upstream `AcmeClientAccount` eagerly in its constructor. Resolution is now lazy: only the upstream directory URL (config-derived, defaults to Let's Encrypt staging) is needed for `/directory` and `/new-nonce`, and the account row is looked up on the first key-bearing operation (`new-account`, `new-order`, signing), preserving the helpful configuration error for actual signing paths. This had broken the release smoke gate on a fresh Docker container.
- **ACME manual verify DNS wait and authorization poll cadence**: the synchronous manual-verify endpoint ran the DNS self-check up to the full configured `dns_propagation_timeout` (max 3600 s), risking client/proxy timeouts; it is now capped at 30 s (background auto-poll still honors the full timeout). The auto-poll loop also queried per-domain authorization status on every iteration, doubling CA traffic; it is now checked every `max(poll_interval × 5, 15)` s, with the order-status poll still catching terminal `invalid` states each interval.
- **Contact-less upstream account registration**: `AcmeClientService.register_account` now accepts `email=None` and omits the `contact` field (RFC 8555 makes it optional; Let's Encrypt accepts contact-less registrations), so the proxy no longer blocks issuance when the only available email has a non-public TLD (`.lan`/`.local`).
- **ACME preflight staging order cleanup on failure**: an ephemeral staging order created during a `full` preflight is now removed from the database even when a later stage of the preflight raises, instead of leaking an orphan row.
- **Key-reuse renewal fallback**: `key_source=reuse` now falls back to the original `source_certificate_id` when the order's own `certificate_id` is missing (e.g. an order whose import failed), so the key-reuse chain survives across renewals.


## [2.185] - 2026-07-06

### Added
- **ACME proxy multi-CA with per-account slug endpoints**: the ACME proxy upstream is now selected per external CA account (`AcmeClientAccount`), so several CAs (Let's Encrypt staging, production, ZeroSSL, …) can be exposed in parallel. Each account can opt in to the proxy with a unique slug, served at `/acme/proxy/<slug>/directory` alongside the legacy `/acme/proxy/directory` (backward compatible). Reserved slugs (`directory`, `new-order`, `acct`, `challenge`, …) prevent collisions with existing routes. Migrations `050` (`acme.proxy.acme_account_id`) and `051` (`proxy_enabled`, `proxy_slug`) backfill the account already linked in proxy settings. The UI surfaces a toggle and slug field on external CA accounts and lists all enabled endpoints with a Certbot example (#170).
- **Typed SAN validation for certificate issuance**: the Issue Certificate form (`POST /api/v2/certificates`) now validates SAN entries per type (DNS, IP, Email, URI, UPN) on both backend and frontend, with cross-type errors (e.g. an FQDN entered in the IP field is rejected with a hint to use DNS) and ECDSA curve mapping (256/384/521 → `prime256v1`/`secp384r1`/`secp521r1`). The CN auto-SAN no longer adds an email CN as a DNS SAN on server certs; email SAN is added only for Email/Combined types. New RSA 3072 size and P-384/P-521 curve options appear in the Issue Certificate selector (#169).
- **CI: block bot Co-authored-by trailers**: a new `no-bot-attribution.yml` workflow rejects PRs whose commits carry `Co-authored-by` trailers from known AI agent identities (Cursor, Copilot, Claude, …), so commits attributed to bots can no longer reach `dev`.

### Fixed
- **ACME DNS-01 propagation diagnostics and `dns_propagation_timeout=0`**: the DNS-01 self-check succeeds as soon as the authoritative (or configured) resolver confirms the TXT record, but the per-public-resolver diagnostic log was emitted even on success and a flaky resolver (e.g. SERVFAIL from Quad9) was indistinguishable from a real propagation gap. Each failing public resolver is now logged at DEBUG with its exception type (`NXDOMAIN` / `Timeout` / `ConnectionError` / …) and the public-propagation line is explicitly marked `(diagnostic, does not block issuance)`. `dns_propagation_timeout=0` now skips the pre-check entirely on both the auto-poll background path and the manual Verify path (was a single-pass probe), matching the "submit immediately" help text (#171).
- **TXT RDATA multi-string concatenation**: long ACME authorization tokens published as a single TXT RR carrying several `<character-string>` elements (RFC 1035 §3.3.14; Quad9 splits them across quoted strings) are now joined before matching against the expected value. A correctly published record no longer renders as `value_mismatch` / `pending` on such a resolver (#171).
- **Migration 050 NotNullViolation on PostgreSQL**: the proxy account backfill inserted legacy credentials into `acme_client_accounts` without `created_at`/`updated_at`; on instances where those columns are `NOT NULL` without a server `DEFAULT`, the raw INSERT failed at boot (`null value in column "created_at"`). The migration now provides both timestamps explicitly on the SQLite and PostgreSQL paths.
- **Flaky OCSP/CDP auto-URL tests**: CA OCSP/CDP/AIA auto-URL generation relied on `hostname -f` via `_get_fqdn()`, which on CI runners can return a short hostname without a domain and resolve to `None`, flaking the update-CA tests. The shared test app fixture now pins `FQDN = 'ucm.test'` so URL generation is deterministic.


## [2.184] - 2026-07-05

### Added
- **Configurable RFC 5280 CA profile**: the Create CA wizard exposes signature digest (Auto aligns P-384 to SHA-384 and P-521 to SHA-512, or explicit SHA-256/384/512) and an expandable Certificate Profile section with Key Usage and Extended Key Usage. Roots default to `keyCertSign` + `cRLSign` (no `digitalSignature`) and no EKU; issuing CAs add `digitalSignature` and optional `serverAuth`, matching common enterprise root/intermediate profiles (Let's Encrypt Root-YR / issuing CA style). Intermediate CA `notAfter` is clamped to the parent CA expiry, and `GET /api/v2/cas/:id` now returns the X.509 serial number (colon-separated hex) and SHA-1/SHA-256 thumbprints. The obsolete Create CA help step about optional template selection (templates removed in migration 017) has been removed (#160).
- **ACME external CSR and renewal key reuse**: the ACME request form now offers a Key Source selector: Generate new key (default), Reuse key on renewal (preserves the same private key across renewals for DANE/TLSA and key pinning; first issuance generates a key, renewals reload it), or Provide external CSR (paste a PEM CSR; UCM submits it at ACME finalize, the private key never enters UCM). CSR domains are validated against the order identifiers (case-insensitive, RFC 4343). Auto-renewal honours the selected key source. Migration `049` adds `key_source`, `csr_pem` and `source_certificate_id` on `acme_client_orders` (#161).
- **ACME staging preflight dry-run**: a Run Preflight action on the ACME request form validates domains, contact email, ACME account/EAB, CA connectivity and DNS-01 challenge setup against the Let's Encrypt staging directory without consuming production rate limits or changing the global environment. Two modes: Full (staging order + required DNS TXT records preview) and Validate only (config + connectivity). For manual DNS providers it displays the exact `_acme-challenge` TXT records to add, with optional DNS propagation verification. Emits an `acme.preflight` webhook event and an `acme_preflight` audit entry (#162).
- **Typed SAN validation for CSR creation**: SAN entries are now validated per type (DNS, IP, Email, URI, UPN) on both backend and frontend, with clear cross-type errors (e.g. an FQDN entered in the IP field is rejected with a hint to use DNS). The frontend validation mirrors the backend rules so the client and server stay consistent (#167).
- **NIST P-521 EC curve option and normalized EC key labels**: Generate CSR and Create CA now accept NIST P-256, P-384 and P-521 (ECDSA) key types through normalized labels (`EC P-256`, `NIST P-384`, `secp256r1`, `prime256v1`, …) that map to the OpenSSL curve names used internally. Previously `EC P-256` failed because the UI label was stripped to `P-256` and validated against OpenSSL curve names. The `secp256k1` (Koblitz) curve remains intentionally unsupported (#167).
- **Hex serial number in certificate technical details**: the certificate details view shows the serial as colon-separated uppercase hex (browser/OpenSSL display style) alongside the decimal form, copyable. Conversion handles decimal, `0x`-prefixed and compact/colon hex inputs and supports serials larger than 159 bits via arbitrary-precision integer math.

### Fixed
- **API key permission escalation**: a non-admin user with permission to create API keys (`POST /api/v2/account/apikeys`) could mint a key carrying permissions their own role did not hold (e.g. a viewer granting `admin:system`). The create path now rejects any permission the creator does not have, with the same wildcard semantics as the auth checker. Sharing a wildcard key (`*`) requires the creator to be an admin (#163).
- **Forged mTLS enrollment via spoofed proxy headers**: `POST /api/v2/mtls/enroll` honored `X-SSL-Client-Verify`, `X-SSL-Client-S-DN` and `X-SSL-Client-Cert` headers from any peer, so a caller who could reach gunicorn directly could forge a client certificate and enroll it as another user. The endpoint now gates on `is_request_from_trusted_proxy()` for those headers, matching the existing protection on the `login_mtls()` path (#163).


## [2.183] - 2026-07-03

### Added
- **Operator-configurable HSTS (Strict-Transport-Security) header**: the HSTS policy was previously hardcoded to `max-age=31536000; includeSubDomains` on every HTTPS response. Instances serving self-signed certificates during initial setup can now opt out entirely, drop the `includeSubDomains` directive, or shorten `max-age` from Settings → Security. The setting can also be forced via `UCM_HSTS_ENABLED`, `UCM_HSTS_INCLUDE_SUBDOMAINS` and `UCM_HSTS_MAX_AGE` environment variables in `/etc/ucm/ucm.env` (takes precedence over the database); when set, the corresponding toggle in the UI is locked with a badge (#154).
- **mTLS PKCS#12 export from Account**: after generating an mTLS certificate from the Account page, both PEM and PKCS#12 (.p12) download are now offered client-side, with password-protected PKCS#12 for browser or OS keychain import. The download endpoint enforces POST with a JSON body for PKCS#12 (password never sent via query string, avoiding leakage in proxy logs), minimum 8-character password, and returns the `AuthCertificate` id usable by list/download/export (#156).

### Fixed
- **WebSocket handshake fails when if HTTPS_PORT was set to 443** - `CORS_ORIGINS` always appended `:{HTTPS_PORT}` to every allowed origin, so on port 443 the list contained entries such as `https://ucm.example.com:443`. Browsers omit the port number from the `Origin` header when it is the scheme default so it would never match. As Socket.IO performs server-side checks on `Origin`, WebSocket connections would be silently rejected. `CORS_ORIGINS` now omits the port suffix when `HTTPS_PORT` is 443 (#155).
- **SSH setup script command injection via hostname**: the public `GET /ssh/setup/<refid>` endpoint accepted arbitrary `hostname` query values that were embedded into generated shell/PowerShell scripts without validation. A payload such as `$(id)` or `";id;"` would execute when an operator piped the script to bash. Hostnames are now validated against `^[a-zA-Z0-9._-]+$` via a shared helper on both the public and authenticated setup routes, and the Windows script generator escapes single quotes (#157).


## [2.182] - 2026-07-02

### Added
- **Per-CA ACME timing settings and robust DNS-01 TXT verification**: each external ACME CA account now carries its own order poll timeout, poll interval and HTTP timeout (migration `048` adds `acme_client_accounts.order_poll_timeout_sec`, `order_poll_interval_sec`, `http_timeout_sec`), so a slow authority no longer inherits the global hardcoded values. The DNS-01 challenge self-check now resolves the expected TXT record through the authoritative nameservers first, then public resolvers, with per-resolver diagnostic logging, and invalid ACME authorizations are detected during polling instead of stalling until timeout. The Gandi DNS provider was also hardened (URL-encoding of record values, post-create verification, missing `Any` import) (#150).

### Fixed
- **ACME auto-renewal no longer crashes when refreshing the order expiry**: the renewal service read `new_cert.not_after` to copy the new certificate's expiry onto the order's `expires_at`, but the `Certificate` model exposes that date as `valid_to`. The `AttributeError` aborted the renewal right after the new certificate had been issued and imported, so `expires_at` was never updated and the scheduler re-requested the same certificate on every tick. The renewal path now reads `valid_to`, and `expires_at` is updated correctly so a renewed certificate is not renewed again until its next due window.

### Added
- **Multi-CA management for the ACME client**: UCM can now issue certificates from several external ACME authorities (Let's Encrypt, Actalis, ZeroSSL, Google Trust Services, HARICA…) instead of a single one. ACME CA accounts are managed from the UI (CRUD, per-account External Account Binding, default selection, registration status), each certificate request picks its issuing CA, and the order is pinned to that account so renewals stay on the same authority. The `AcmeClientOrder.acme_client_account_id` foreign key (migration `047`) links each order to its external CA account; `AcmeClientService.for_issuance(environment, account_id=)` resolves explicit account > configured custom directory > Let's Encrypt environment, and `for_order(order)` reuses the pinned account on verify/finalize/status/renewal (#149).


## [2.180] - 2026-06-30

### Fixed
- **Custom ACME CA directory and EAB are now honored for issuance and renewal**: when a custom ACME directory URL was configured in Settings → ACME client (e.g. Actalis, ZeroSSL, Google Trust Services) together with External Account Binding credentials, certificate issuance and renewal still went to Let's Encrypt instead of the configured CA. The custom directory and the EAB persisted in `SystemConfig` were never used by the issuance/renewal path; `acme.client.directory_url` was effectively dead for issuance. A new `AcmeClientService.for_issuance()` factory reads the configured custom directory (over the Let's Encrypt staging/production mapping) and backfills legacy EAB from `SystemConfig` onto the `AcmeClientAccount` row, and `for_order()` resolves the issuing account from the order's recorded `account_url` so an order keeps its CA across changes to the directory setting. All issuance, verify, finalize, status, auto-poll and renewal entry points now route through these factories (#147).


## [2.179] - 2026-06-27

### Fixed
- **Dashboard could not be scrolled on smaller desktop viewports**: on laptops where the sidebar narrowed the grid below the large breakpoint, the dashboard rendered a non-scrollable multi-row grid clipped inside a fixed-height container, so the lower widgets (Recent Activity, System Health, ACME Accounts, Trust Store) were unreachable. The grid container now scrolls vertically when the layout overflows instead of being clipped (#144).
- **Certificate linting no longer spawns a cascade of error toasts**: the conformance-lint modal (`CertificateLintModal`) retriggered its own fetch in a loop whenever a lint call failed, because the toast-dispatch callbacks it depended on were recreated on every render. Toast / notification callbacks are now stable, and the modal guards against concurrent lint calls, so a failed lint surfaces a single error instead of an unbounded stack (#145).

### Added
- **Downloadable diagnostic log bundle**: Settings → About → Diagnostic exposes an admin-only button that downloads a ZIP of the most relevant logs (`ucm.log`, `error.log`, `access.log`, the last lines of the systemd journal when available) plus a short secret-free system diagnostic (version, DB backend, migration number, services status). Sensitive tokens (Bearer credentials, passwords, API tokens, JWTs, PEM private-key blocks) are redacted before packaging, and each log file is capped so the bundle stays lightweight.


## [2.178] - 2026-06-23

### Fixed
- **OCSP responder now echoes the request CertID hash algorithm**: the OCSP responder previously always built the `SingleResponse` CertID with SHA-256, regardless of the hash algorithm used in the request. Strict RFC 6960 clients (notably Cisco ASA) send a SHA-1 CertID and reject a response whose CertID they cannot match back to their request, causing OCSP validation to fail despite a valid `good` status. The responder now uses the request's hash algorithm (SHA-1, SHA-256, SHA-384, SHA-512) and recomputes the issuer name/key hashes accordingly, and the response cache is keyed per hash algorithm to avoid cross-algorithm cache collisions (#143).


## [2.177] - 2026-06-21

### Fixed
- **HSM-backed CA certificate issuance**: issuing, renewing, bulk-reissuing, or approval-flow issuing a certificate against an HSM-backed CA (Vault Transit / OpenBao / PKCS#11 / Azure Key Vault / GCP KMS) no longer fails with `CA private key not available`. Every certificate-issuance path now goes through the HSM-aware `get_ca_signing_key` loader instead of reading the local `ca.prv` column (which is empty for HSM CAs), and gates on `has_private_key` rather than on `ca.prv` (#142).
- **EST and auto-renewal signing**: `sign_csr_from_crypto` (the EST enrollment and automatic-renewal signing path) was loading the CA key directly from `ca.prv` and crashed on HSM-backed CAs; it now routes through the same HSM key loader as the rest of the codebase (#142).
- **SCEP with HSM-backed CAs**: the SCEP factory no longer crashes when the configured CA is HSM-backed. SCEP requires RSA envelope decryption (RFC 8894 §3.4), which is not available for HSM-resident keys, so the service now returns a clear `SCEP is not supported for HSM-backed CAs` error at configuration time instead of failing opaquely at runtime (#142).

### Changed
- **Dead code removed**: the unused `CAOperationsMixin.generate_crl` implementation (all callers use `CRLService.generate_crl`, which is already HSM-aware) and the orphaned `get_ca_private_key_pem` helper have been removed.


## [2.176] - 2026-06-18

### Added
- **Forced 2FA enrolment**: local and SSO logins can be required to enrol a TOTP authenticator before the session is fully usable. A restricted session is established until enrolment is complete (only the 2FA enrolment and logout endpoints are reachable). Global enforcement is a single *Enforce Two-Factor Authentication* toggle for local accounts; each SSO provider has its own `enforce_2fa` switch, independent of the global one. Individual users can be exempted (e.g., a break-glass admin). mTLS and WebAuthn logins are never additionally forced, since they are already a strong second factor (#141).


## [2.175] - 2026-06-17

### Fixed
- **Manual DNS-01 is usable again**: the ACME client no longer waits a fixed 10s then auto-submits. For a **Manual** DNS provider the order stays pending so you can add the TXT record and click **Verify Challenge** (which self-checks DNS before submitting, so it never burns the token; a force option bypasses the check). For **automated** providers the client self-checks propagation (configurable *DNS propagation timeout* in ACME → Let's Encrypt settings) and runs validation in the background so the request never blocks (#140).

### Fixed
- **Duplicate webhook notifications**: `certificate.expiring` (and other events) could be delivered twice with an identical payload while the delivery log showed a single event. Webhook deliveries are now claimed atomically (exactly-once) and the background scheduler runs in a single process, so each delivery is sent once even under concurrent workers (#139).

### Security
- Updated `cryptography` to 48.0.1 (GHSA-537c-gmf6-5ccf, vulnerable OpenSSL in wheels) and forced `ws` to 8.21.0 (CVE-2026-48779, WebSocket DoS).


## [2.173] - 2026-06-17

### Changed
- **SSO identity is now the directory's stable identifier**, never the email: OIDC `sub`, SAML persistent `NameID`, or LDAP `entryUUID`/`objectGUID` (configurable per provider, auto-detected by default). Accounts are recognised across username/email changes, and the email is never an authentication key (removes account-takeover risk). An SSO login whose email matches a local account now provisions a separate SSO account instead of erroring; an administrator can still merge them via *Link to SSO*, which no longer renames the local username (#136, #138).
- **Backups**: the backup list is paginated, searchable and sortable, with multi-select bulk delete, a usage summary (count, total size, free disk) and a *Clean up now* action. Retention is always visible (no longer hidden behind the automatic-backup toggle) and is enforced daily even when automatic backups are off.

### Fixed
- **Backups could fill the disk**: pre-migration database snapshots are now capped to the most recent few, and backup retention runs as its own scheduled task (previously it only ran after a scheduled backup, so manual backups accumulated indefinitely).


## [2.172] - 2026-06-16

### Fixed
- **SSO login with an email that already exists**: an SSO (LDAP/OAuth2/SAML) login whose email matches an existing account no longer returns an Internal Server Error. Instead of silently merging on email (an account-takeover risk) or creating a duplicate, the login is refused with a clear message, and an administrator can deliberately link the two from Users › *Link to SSO* (new `link-sso`/`unlink-sso` actions). One account per email is preserved (#136).
- **Key-recovery dual control is now configurable**: a Settings › Security toggle enables/disables four-eyes control for private-key recovery, and `KEY_RECOVERY_DUAL_CONTROL` in the service environment overrides it (an explicit `false`/`0`/`no` disables it, and the toggle is shown read-only). Previously the setting could not be changed from the UI and the environment value was ignored (#137).


## [2.171] - 2026-06-15

### Added
- **Key archival & recovery**: a dual-control workflow to recover an archived private key: request (with reason) → admin approve (four-eyes; the approver must differ from the requester, configurable) → download as PKCS#12, once, fully audited. New Governance → Key Recovery page and a per-certificate "Recover key" action. Migration 042 (`key_recovery_requests`).
- **Code-signing EKUs**: the Extra-EKU picker now ships the well-known code-signing key purposes (Authenticode individual/commercial, lifetime signing, Windows kernel-mode, macOS code signing / Developer ID Application) on top of the base `codeSigning` EKU, for issuing Windows/JAR/macOS code-signing certificates. New [Code Signing](https://github.com/NeySlim/ultimate-ca-manager/wiki/Code-Signing) wiki guide.
- **Helm chart**: `charts/ucm/` packages UCM for in-cluster deployment (Deployment, Service, Ingress, PVCs, generated/persisted secrets). Single-instance by design; persistent `/etc/ucm` master.key volume (retained on uninstall); SQLite by default or an external PostgreSQL via `database.databaseUrl`.

## [2.170] - 2026-06-13

### Added
- **Certificate conformance linting**: a per-certificate "Lint" action runs the certificate through standards linters (pkilint, plus zlint when available) and shows structured findings, with selectable RFC 5280 and CA/Browser Forum profiles. Informative only; pkilint is an optional dependency and the feature degrades gracefully when it is absent.
- **ACME Renewal Information (ARI)**: the ACME server now advertises and serves a `renewalInfo` resource (RFC 9773), returning a per-certificate suggested renewal window so clients can spread renewals and react immediately to revocation.
- **Prometheus metrics**: opt-in, bearer-gated `/metrics` endpoint exposing certificate, CA, scheduler, webhook and ACME counters in Prometheus exposition format, configurable from Settings › General (generate/rotate/disable the token).
- **Webhook delivery history**: per-endpoint delivery log with status, attempts and manual retry, backed by a durable async delivery queue with exponential backoff.
- **Scheduler admin view**: Settings › System now lists background tasks with their status, last run and a run-now action.
- **Scheduled backups**: automatic encrypted backups on a configurable cadence with retention.
- **In-app help**: contextual help panels and guides now cover the new features (linting, ARI, metrics, webhook delivery history, scheduler, scheduled backups) in every supported language.

### Fixed
- **Pagination**: list pages that paginated client-side (Users, Templates, SCEP, SSH CAs, CRL/OCSP, CSRs, ACME accounts, Discovery) now correctly page through their rows instead of rendering the full list on one page.
- **Layout**: list tables and toolbars no longer overflow into a horizontal scrollbar in split view, modals no longer show a double scrollbar, and the CA "columns" view wraps to fill the width instead of scrolling sideways.
- **Lifecycle events**: issuing, renewing or revoking a certificate (or creating/updating a CA) no longer risks an intermittent error when a webhook endpoint is configured, which could previously surface as a 500.

### Changed
- **Notifications**: email and WebSocket notifications are now fanned out through an in-process event bus, removing duplicated call-sites.

## [2.169] - 2026-06-12

### Added
- **Syslog source field**: remote syslog messages now populate the RFC 5424 HOSTNAME field from the configured System Name (falling back to the machine hostname), so audit events are attributable in log aggregators (#135).

### Fixed
- **LDAP required groups**: the required-groups restriction now saves correctly and is enforced at login; group matching is case-insensitive and previously stored values are repaired automatically (#133).
- **ACME IP certificates**: IP-only orders now honor the configured default issuing CA instead of falling back to the first available CA (#134).

### Security
- **ACME server**: settled challenges (valid/invalid) are no longer re-validated when re-submitted, and key rollover now rejects a key already bound to another account (keyConflict, RFC 8555).
- **Syslog**: structured-data values and message text are escaped/sanitized (RFC 5424), preventing log injection via certificate or user fields.
- **Email**: subjects and recipients are stripped of CR/LF to prevent SMTP header injection.
- **DNS providers**: provider error logs no longer leak API tokens that are transmitted as URL parameters.
- **Filesystem**: private-key and database-backup directories are tightened to owner-only permissions at startup.
- **Audit**: security-alert and audit events now record the real client IP when behind a trusted reverse proxy.

### Changed
- **Outbound services**: webhook, email, and Microsoft CA connectors hardened against partial failures, socket leaks, and logging errors.

## [2.168] - 2026-06-11

### Fixed
- **User deletion**: the delete endpoint now permanently removes the account (with full FK cleanup: sessions, WebAuthn, mTLS certs, SSO sessions, API keys, group memberships) instead of only disabling it. Blocks deletion when pending approval requests exist; audit history is preserved (#132).

## [2.167] - 2026-06-10

### Added
- **ACME IP address certificates (RFC 8738)**: the local ACME server can issue certificates for IPv4 and IPv6 identifiers. Only HTTP-01 and TLS-ALPN-01 are offered (DNS-01 is excluded per spec); TLS-ALPN-01 uses the reverse-DNS form as SNI; the issued certificate carries an `iPAddress` SAN; mixed DNS + IP orders are supported (#131).
- **LDAP required groups & disabled-account handling**: restrict SSO/LDAP login to members of configured required groups, reject disabled accounts, plus login hardening (#129).

### Fixed
- **ACME HTTP-01 for IPv6**: bracket IPv6 literals in challenge URLs per RFC 3986 (previously `InvalidURL`).
- **Rate limiter**: exempt RFC1918/loopback/link-local peers from the per-endpoint login limits, matching the global LAN-trust bypass; brute-force protection remains enforced via account lockout.
- **In-app help**: corrected ACME help section ordering across all locales and documented IP-certificate support.

### Changed
- **CI**: GitHub Actions bumped to Node 24 runtimes.

## [2.166] - 2026-06-10

### Fixed
- **ACME ToS XSS**: HTML-escape terms of service content before rendering in React (#125).
- **Password policy bypass**: removed hardcoded `len < 8` check that could be bypassed with custom policy; policy enforcement now uses the full `validate_password()` result.
- **Migration transaction**: explicit `rollback()` after FK disable failure prevents `InFailedSqlTransaction` poison in psycopg2 connections.
- **Netcup DNS**: multi-part TLD support in `_split_domain_and_host` (e.g. `co.uk`).
- **Policy config cache**: `@lru_cache` on policy config to avoid repeated DB reads; removed dead code from legacy password checks.
- **ACME EAB**: proper notes field on EAB credentials, persisted in DB.
- **Auto-renewal**: fixed source validation (whitelist check) preventing valid sources from being rejected.
- **ExportDropdown**: hardcoded English strings replaced with `t()` interpolation (all 9 locales synced).

## [2.165] - 2026-06-09

### Added
- **ACME DNS-01 auto-poll**: after TXT record creation, automatically wait for DNS propagation (30s), submit challenges, poll ACME status every 5s, and auto-finalize when order is ready (#127).

### Fixed
- **Database migration**: rollback connection after FK disable failure to prevent `InFailedSqlTransaction` when non-superuser runs SQLite → PostgreSQL migration (#126).
- **SSH CA setup script**: remove backslash-quotes from `CA_PUB_KEY` template that caused bash to execute the key as a command (`not found`) (#125).
- **Password complexity error**: `validate_password()` returns `List[dict]` but callers were passing the raw dict to `error_response()`, displaying `[object Object]` in the UI (#128).
- **SSH CA setup**: strip newlines from public key before embedding in shell script.
- **ACME DNS**: Netcup read-modify-write + nested subdomain resolution; Cloudflare scoped token `test_connection` fix.

## [2.164] - 2026-06-08

### Fixed
- **Netcup DNS**: read-modify-write on `create_txt_record` (no more zone overwrite), nested subdomain resolution (`_split_domain_and_host`), deletion uses internal record IDs.
- **Cloudflare DNS**: `test_connection()` uses zone-scoped `/zones?per_page=1` instead of `/user/tokens/verify` (fixes false-positive with scoped API tokens).

## [2.163] - 2026-06-07

### Added
- **ACME Terms of Service** (#120 point 4): `GET /acme/terms` public endpoint returns HTML-rendered ToS (RFC 8555 §7.1.1). Settings API (`GET/PATCH /api/v2/acme/settings`) manages title + body JSON. Frontend ConfigTab has scrollable preview card + edit modal with live preview. Migration 039 seeds default ToS on fresh installs.

### Fixed
- **ACME /acme/terms endpoint**: returns raw `text/html` instead of JSON wrapper. No more escaped characters in HTML.
- **ACME directory**: `meta.termsOfService` URL points to `/acme/terms` for ACME clients.

## [2.162] - 2026-06-06

### Fixed
- ACME domain form (#123): Radix Select fields (DNS provider, issuing CA) now display correctly instead of appearing blank. Values kept as strings in state (Radix requirement), converted to integers only on submit.
- ACME domain form: initial state for `dns_provider_id` now safely handles undefined values via optional chaining.
- Policies form: Radix Select values for CA and approval group now display correctly (strings for Radix compat).
- Duplicate CHANGELOG entries in 2.161 cleaned up.

## [2.161] - 2026-06-05

### Added
- **CI semver normalization**: RC tags (`2.161-rc1`) are auto-normalized to valid semver (`2.161.0-rc1`) for `npm ci` in build workflows.
- **EAB credential notes** (#120): free-form notes column on `acme_eab_credentials` table (migration 038), editable in ACME EAB tab.

### Changed
- **CI pipeline hardened**: `npm ci` now works reliably on RC tags; lockfile integrity preserved (no more blanket `sed` corruption).

### Fixed
- Password policy centralization (#121): all validation moved to `security/password_policy.py`, enforced across login, password change, account creation, and force-change flows. Admin bypass retained.
- Discovery profiles (#122): corrected field name mismatches (`schedule_enabled`, `schedule_interval_minutes`) in `DiscoveryPage.jsx` and `ProfileDetailPanel.jsx`; profile list now refreshes after create/update.
- All `db.session.commit()` calls wrapped in `safe_commit()`: prevents 500 crashes from IntegrityError.
- GitHub code scanning alerts: `react-router` → `6.30.4`, batch-updated Python dependencies.
- Frontend quality check: removed React 18 false-positive hook provider tests (479 tests clean).

## [2.160] - 2026-06-04

### Fixed
- ACME challenge responses no longer fail with an internal error when auditing an authorization identifier stored as JSON.
- Hardened ACME authorization identifier handling across challenge validation, authorization responses, wildcard detection, and ACME admin views.

## [2.159] - 2026-06-03

### Added
- **CA-template pinning** (#118): pin templates to specific CAs for quick access in certificate issuance form. Pinned templates appear with pushpin icon at top of dropdown, with option to show all templates. Backend API endpoints for pin/unpin operations, migration 037 adds `ca_template_pins` table.
- Manage Pins button in CA floating window action bar for quick access to template pinning modal.

### Fixed
- Template pinning UI: replaced emoji with PushPin icon from phosphor-icons for consistency.
- i18n interpolation in "Show all X templates" button now correctly displays template count.
- FloatingDetailWindow: fixed canWrite/canDelete props passing to CADetails component, preventing ReferenceError.
- CA details floating window now properly displays action buttons (Export, Manage Pins, Take Offline, Delete).

### Security
- Updated frontend dependencies to fix security vulnerabilities: engine.io-client (moderate), picomatch (high), brace-expansion (moderate), @vitest/coverage-v8 (critical).

## [2.158] - 2026-06-03

### Fixed
- SSH certificate issuance: cast TTL values to int to prevent str/int comparison error (#119)
- SSH setup script: fix import path after module reorganization (#119)
- mTLS certificate generation: use correct CertificateService method signature (#119)

## [2.157] - 2026-05-13

### Fixed
- Webhook form: empty `auth_username` and `auth_header_name` fields now sent as `null` instead of `""`, preventing 400 validation errors when the field is optional for the selected auth type (#117).

## [2.156] - 2026-05-12

### Added
- **Webhook custom authentication** (#116): five auth types per webhook: `none`, `bearer`, `basic`, `api_key`, `custom`. Tokens encrypted at rest, never returned in API responses (only `auth_token_set` boolean). PUT semantics: omitted token preserves existing, null clears, empty string is rejected.
- Migration 036 adds `auth_type`, `auth_token` (encrypted), `auth_username`, `auth_header_name` columns to `webhooks` (dual-backend SQLite + PostgreSQL).
- Webhook form UI: auth type selector with conditional fields (token, username, header name), live request-preview pane with token masking, explicit clear-token control.
- Audit events: `webhook.auth_configured`, `webhook.auth_disabled`, `webhook.auth_token_rotated`, `webhook.auth_token_invalid`.
- 18 backend integration tests + 20 frontend tests covering all 5 auth types, PUT semantics, validation errors, and token masking.
- Webhook auth documentation in settings help page (all 9 languages).

### Security
- `Authorization` header value blocked when `auth_type=api_key` (forces operator to use bearer/basic for that scheme).
- Token capped at 8192 bytes.
- Tokens stored using the same encrypted-property pattern as other secrets (master key in `/etc/ucm/master.key`).

### Fixed
- `DELETE /api/v2/webhooks/<id>` now returns 204 No Content (was 200 with body), aligning with the project DELETE convention.

## [2.155] - 2026-05-10

Auto-renewal UI, PostgreSQL migration recovery (closes [#115](https://github.com/NeySlim/ultimate-ca-manager/issues/115)), LAN-friendly rate limiting, and master-key backup safeguards.
Validated 6/6 across SQLite and PostgreSQL on Debian, RHEL/Fedora, and Docker.

### Added
- **Auto-renewal settings UI**: dedicated section in Settings to configure global renewal threshold, retry policy, scheduler interval, and per-CA overrides. Backend endpoints `GET/PUT /api/v2/settings/auto-renewal` with full validation.
- **Master-key backup UX**: new `GET /api/v2/system/security/master-key/download` endpoint (admin-only, audited). `enable-encryption` now returns the master key inline (one-time) with `backup_required: true`. Settings → Security shows a "Back Up Master Key" action when the key is file-sourced. A confirm-gated modal forces the operator to download and acknowledge before dismissal. The endpoint returns 409 when the key is supplied via environment variable (operator must back it up out-of-band).
- Dockerfile now declares `VOLUME ["/etc/ucm", "/opt/ucm/data"]` so master.key survives container recreation when no explicit bind mount is provided.

### Fixed
- **PostgreSQL migrations** ([#115](https://github.com/NeySlim/ultimate-ca-manager/issues/115)): migrations 029, 031, 032, 033, 034 are now dual-backend (SQLite + PostgreSQL). Adds reconcile migration `035_reconcile_pg_schema.py` to repair PG instances that booted on a SQLite-only release. The migration runner now refuses to start in strict mode if SQLite-only migrations would be skipped on PostgreSQL past the 020 boundary.

### Changed
- **Rate limiter**: LAN clients (RFC1918 + loopback) bypass rate limits by default (`RATE_LIMIT_TRUST_LAN=true`). Standard tier raised from 300/min to 600/min and from 60 burst to 100, removing false positives on busy on-prem deployments.

## [2.154] - 2026-05-10

Fixes OPNsense 26.1.x certificate import (closes [#114](https://github.com/NeySlim/ultimate-ca-manager/issues/114)).
Validated 6/6 across SQLite and PostgreSQL on Debian, RHEL/Fedora, and Docker.

### Fixed
- **OPNsense import**: three bugs prevented the API-based import path from working against OPNsense 26.1.x:
  - Frontend service did not unwrap `success_response.data`, so the items list was empty after `Connect` and the `Import Selected` button never rendered.
  - Backend stored OPNsense `uuid` as UCM `refid`, breaking the `caref` linkage between certificates and their CA (OPNsense uses the 13-char `refid` as cross-reference, not the 36-char `uuid`).
  - Imported private keys were stored raw instead of going through `store_pem_bytes()`, bypassing encryption-at-rest.
- Importer now performs a 2-pass import (CAs before certificates), resolves `caref` against in-flight CAs, extracts SAN/SKI/AKI/serial, falls back to `crt_payload`/`prv_payload` when `crt`/`prv` are absent, and treats an empty selection as "import all".
- Added regression test `test_opnsense_import.py` covering refid storage, caref linkage, and encrypted private-key round-trip.

## [2.153] - 2026-05-10

Adds CA offline mode (closes [#106](https://github.com/NeySlim/ultimate-ca-manager/issues/106)).
Validated 6/6 across SQLite and PostgreSQL on Debian, RHEL/Fedora, and Docker.

### Added
- **CA offline mode**: take any CA offline to block signing while keeping the public certificate usable for chain validation, CDP and OCSP. Two modes:
  - **Password-protected**: private key re-wrapped with a user-supplied password (PKCS#8) on top of the existing master-key wrap, restore requires the password.
  - **File-exported**: private key returned as a password-encrypted PKCS#8 PEM and removed from the database, restore requires re-uploading the file plus the password.
- Sign/issue/CRL paths gate on `ca.offline` (`csrs.py`, `services/cert/mixins/csr.py`, `services/ca/ca_signing.py`, `crl.py`). The legacy `update_ca` backdoor is closed: only the dedicated take-offline / restore endpoints can flip the flag.
- Frontend: `TakeOfflineModal`, `RestoreModal`, offline-aware `StatusBadge` + dedicated `OfflineBadge` across all 4 CA list views, action buttons in `CADetailsPanel` and the floating detail window.
- Audit actions: `ca.offline.password_protected`, `ca.offline.file_exported`, `ca.restore.password_protected`, `ca.restore.file_exported`.
- In-app help, GitHub wiki page (`CA-Offline-Mode`), and documentation in `USER_GUIDE.md` + `SECURITY.md` threat model.
- Migration `034_add_ca_offline.py` adds `offline`, `offline_reason`, `offline_mode` columns.

## [2.152] - 2026-05-08

Security and RFC-compliance hardening pass across all PKI protocols and resource APIs.
Smoke-tested across SQLite and PostgreSQL on Debian, RHEL/Fedora, and Docker (33 migrations from-scratch on PG verified).

### Security
- **Certificate authorities**: whitelist key params, cap validity at 3650 days, lock HSM-bound key, validate URLs (CRL DP / AIA / OCSP / IDP), cap bulk and list operations, harden create/update/export. CSR signing now verifies `is_signature_valid` (proof of possession). EC curve restricted to a whitelist.
- **Certificates**: whitelist key params, cap validity, fix unhold bugs.
- **CSRs**: cap validity, validate keys, verify CSR pubkey ↔ submitted match, cap PEM size 64 KB.
- **Templates**: cap validity_days, whitelist key_type/digest, fix import NULL.
- **Policies / approvals**: enforce group gate, expiry and validity reclamp.
- **Users**: require current password for self-change, protect last admin (≥1 active admin invariant).
- **RBAC**: validate role payload, reject reserved names (`admin`/`operator`/`viewer`), permission whitelist with wildcard.
- **SSO**: add PKCE (S256) and nonce to OIDC auth flow.
- **HSM**: encrypt provider secrets at rest, cap sign payload at 1 MiB, FK-guard deletes; runtime `pip install` disabled by default (opt-in via `UCM_ALLOW_RUNTIME_PIP=1`).
- **Microsoft CA**: fail-closed encryption, EOBO admin gate, audit, size caps.
- **Webhooks**: encrypt secret at rest, validate event names against allowlist, lock reserved headers, cap events per webhook.
- **Discovery**: validate ports, IPv6 subnet cap (≤1024), gate `update_profile`.
- **Audit**: trusted-proxy XFF (only honour `X-Forwarded-For` from configured proxies), fix invalid kwargs in ACME audit, post-cleanup integrity check.
- **Reports**: cap generate params dict size (DoS guard).
- **SSH**: validate sign/generate payload (caps on principals ≤64, extensions/options ≤32, validity 60 s – 10 y).
- **Trust store**: whitelist purpose, cap PEM size 256 KB, sync limit 1–1000.
- **ACME (server)**: close 6 RFC 8555 auth bypasses (account binding, order ownership, authz state machine, finalize URL, key change, deactivation).
- **ACME (proxy)**: block SSRF via forged proxy IDs; finalize ownership check.
- **ACME (client)**: validate domain syntax, cap inputs, harden commits.
- **EAB**: encrypt HMAC keys at rest.
- **EST**: proof of possession, serialize bug fixes, config bound validation.
- **SCEP**: tighten challenge auth, audit reads, validate config bounds.

### Fixed (RFC compliance)
- **OCSP (RFC 6960)**: handle mixed-format serials in DB lookup (decimal / lower hex / upper hex), invalidate cache on revoke, correct `keyHash` calculation, honour `nonce` extension (skip cache when present), refuse delegated responder cert without `id-pkix-ocsp-nocheck`.
- **CRL (RFC 5280)**: handle mixed-format serials, drop silent truncation of serials >159 bits, auto-regen expired CRL on CDP fetch.
- **Certificate profile (RFC 5280)**: 5 issues fixed in CA/CSR signing paths (SKI/AKI format, BasicConstraints encoding, EKU consistency, KU bit ordering, validity bounds).
- **ACME (RFC 8555 / 8737)**: EAB JWK match via thumbprint, JWS algorithm allowlist (asymmetric only), wildcard domain restricted to DNS-01, ALPN extension marked critical, case-insensitive domain handling. Pre-authorisation flow (§7.4.1): `acme_authorizations.order_id` now nullable (migration 033).
- **TSA (RFC 3161 / 5035)**: `signing-certificate-v2` ESS attribute now mandatory, request body capped at 64 KiB, correct `PKIStatus` separation from `PKIFailureInfo`.
- **EST (RFC 7030)**: `serverkeygen` encrypts the server-generated key under the **client mTLS pubkey**, not under the newly issued cert.
- **SCEP (RFC 8894)**: reject renewal when signer cert is expired or not yet valid.

### Fixed (other)
- **Imports**: CA and certificate import endpoints now encrypt private keys via `encrypt_private_key` instead of storing base64-plain (silent regression introduced when import paths bypassed the lifecycle mixin).

### Added
- **`tools/decode-csr` and `tools/decode-cert`**: input capped at 256 KiB → `413` (DoS guard).

### Tests
- 1676 backend tests + 461 frontend tests pass.
- 2 encryption-related tests made hermetic to host `master.key` (monkeypatch `MASTER_KEY_PATH` and use `is_string_encrypted()`).

## [2.151] - 2026-05-07

### Fixed
- **ACME proxy did not enforce External Account Binding (#112)**: when `acme_eab_required` was enabled, the proxy directory at `/acme/proxy/directory` advertised upstream Let's Encrypt's `meta` as-is (which does not require EAB), so clients like win-acme reported "server does not indicate that this is required" and proceeded to register an account without an `externalAccountBinding`. The proxy `POST /acme/proxy/new-account` likewise never inspected the payload for an EAB field and accepted any registration. The proxy now (1) overrides `meta.externalAccountRequired` with the local UCM policy in its directory, and (2) validates the `externalAccountBinding` JWS in `/new-account` exactly like the local server, rejecting registrations without a valid HMAC binding when EAB is required.
- **Local `/acme/new-account` returned 500 on empty body**: `request.get_json()` raised on requests with `Content-Type: application/jose+json` and an empty body instead of producing a clean `400 malformed`. Now uses `force=True, silent=True` so empty/invalid payloads return the documented ACME error.
- **ACME admin UI 404 on account detail (#113)**: the admin routes `GET/DELETE /api/v2/acme/accounts/<id>`, `POST .../deactivate`, `GET .../orders`, `GET .../challenges` only resolved by numeric primary key, but the UI passes the public `account_id` string. New `resolve_acme_account()` helper accepts either form and is used by all five admin routes; protocol routes (RFC 8555) are unchanged.
- **`refactor(acme): bind directory_url to account key via AcmeClientAccount table`**: landed in this release: the on-disk account key file is now selected by joining `AcmeAccount.directory_url` to the matching `AcmeClientAccount` row, removing the previous heuristic that looked up the key by directory URL string match alone.

### Tests
- **`tests/conftest.py::create_user`**: made the factory idempotent on session-DB collisions, so a test that re-uses a user hint (or a sharded CI re-run) no longer fails with HTTP 500 on the second create. The full backend suite (1676 + 209 ACME + frontend 461) is green on all three distros.

## [2.150] - 2026-05-07

### Fixed
- **ACME default environment ignored when payload omits it (#26)**: `POST /api/v2/acme/client/accounts` and `POST /api/v2/acme/client/orders` always defaulted to staging (`environment='staging'`) when the request body did not specify one, even though Settings → ACME → Let's Encrypt let operators pin a default environment via `acme.client.environment`. New ACME accounts and on-demand orders created from the frontend (which never sends `environment` in the body) silently went to staging instead of production. Both endpoints now read `SystemConfig['acme.client.environment']` when the field is omitted, falling back to `'staging'` only if no default is configured. The frontend `ACMEPage` modal now also waits for `clientSettings` to load before opening, eliminating a race that briefly defaulted the dropdown to staging at mount.
- **DELETE on templates and certificates failed on FK violation**: `DELETE /api/v2/templates/<id>` did not check if the template was referenced by certificates or policies before issuing the delete, raising `IntegrityError` (HTTP 500) when the template was in use. Now blocks with `409 Conflict` and a "used by N certificate(s) / N policy/policies" message; operators must remove the dependents first. `delete_certificate` in `services/cert/mixins/lifecycle.py` did not clean up `ApprovalRequest` rows pointing to the certificate, hitting the same FK class of failure on certs that had ever been the subject of an approval workflow. Cleanup is now wrapped in a try/except with explicit rollback.
- **Unprotected `db.session.commit()` in 39 service-layer call sites**: bare commits across 20 service modules (acme_renewal, audit/query, auto_renewal, backup/restore_core, ca/{ca_creation,ca_crud,ca_operations,ca_signing}, cert/mixins/{csr,import_export,lifecycle}, crl/generation, discovery/{profiles,query,scanner}, hsm/hsm_service, opnsense/config, policy_service, ski_aki_backfill, template_service) had no surrounding `try/except`. On any commit failure (constraint violation, disconnected DB, deadlock) SQLAlchemy left the session in a broken-transaction state, causing every subsequent request handled by the same worker to fail with `PendingRollbackError` until the worker recycled. All 39 sites are now wrapped: `try: db.session.commit(); except Exception as e: db.session.rollback(); logger.error(..., exc_info=True); raise`: same caller-side behavior, just a guaranteed rollback.
- **PostgreSQL upgrades crashed at boot on migration 030 (#111)**: `030_add_certificate_san_upn._upgrade_pg(engine)` opened `with engine.begin() as conn:` but the migration runner already passes the live, transactional `Connection` to `mod.upgrade(conn)` (fixed in #103/#104). Calling `.begin()` on an already-bound `Connection` raises `sqlalchemy.exc.InvalidRequestError: a transaction is already begun on this connection`, killing the boot of every PostgreSQL install upgrading to v2.149. Reported by @Hemsby. Migration 030 now uses the runner-supplied `Connection` directly. The same latent bug existed in eight earlier `pg_compatible` migrations (020, 021, 022, 023, 024, 025, 026, 027 EAB, 027 backfill SAN email): they were invisible because previously applied installs never re-ran them, but a fresh PostgreSQL install would have hit the same crash on first migration. All nine are converted to the `_upgrade_pg(conn)` shape and use the supplied connection directly.
- **Test guard against future regressions**: added `test_pg_migrations_do_not_open_nested_transactions` in `tests/test_migration_runner_pg.py` that AST-scans every `pg_compatible` migration and rejects any call to `engine.begin()` / `conn.begin()`. The pre-commit hook will catch any new migration that re-introduces the pattern. End-to-end check `test_pg_migration_runs_against_real_postgres` was rerun against a real PostgreSQL 15 container and passes.

## [2.149] - 2026-05-06

### Added
- **Microsoft UPN SAN support (1.3.6.1.4.1.311.20.2.3)**: CSRs and certificates can now carry User Principal Names in the Subject Alternative Name extension, the format Microsoft Active Directory expects for smart-card / certificate-based logon. UPN values are validated (`user@domain` form, no whitespace), DER-encoded as `OtherName(UPN_OID, UTF8String)` via `asn1crypto`, persisted in a new `certificates.san_upn` column (JSON array, migration `030_add_certificate_san_upn.py`, multi-backend SQLite + PostgreSQL), and surfaced in the UI through a new `UPN` option in the SAN editor on both the CSR creation page and the issue-certificate form. Internal CA issuance, ACME, EST, SCEP, and the `POST /api/v2/csrs` and `POST /api/v2/certificates` endpoints all accept UPN entries via the `UPN:` prefix in the unified `san` array. The detail panel renders them in `san_combined` as `UPN:user@corp.local`. Read-side parser already supports them via `utils/cert_extensions.py`.
- **EOBO auto-fill prefers UPN SAN**: when enabling Enroll-On-Behalf-Of in the Microsoft CA submission flow, the enrollee UPN field now auto-populates from the CSR's UPN SAN first, then falls back to SAN email, then to the subject `emailAddress`. Operators no longer have to retype the UPN that was already encoded in the CSR.

### Fixed
- **Microsoft CA issuance created a duplicate Certificate row**: `_import_signed_cert` in `api/v2/msca.py` issued an `INSERT` for a brand-new `Certificate` (with `source='msca'`) AND an in-place `UPDATE` of the originating CSR row, leaving two records for the same certificate (the CSR-derived one without `source`, so it was missing the `ADCS` tag in the UI). Now the CSR row is upgraded in-place into a full certificate (subject, issuer, serial, AKI/SKI, validity, SANs refreshed from the issued cert, `source='msca'`) and `MSCARequest.cert_id` points to it. The fallback `INSERT` path is kept for the (currently unused) case where there is no originating CSR.
- **ACME default environment Select didn't persist**: the Select on Settings → ACME → Let's Encrypt always reverted to Staging after reload. Frontend was reading/writing `default_environment` and `contact_email`, but `GET/PATCH /api/v2/acme/client/settings` uses the keys `environment` and `email`. The PATCH was silently dropped (unknown key) and the GET response was never read on the UI side, so the dropdown could never reflect a saved value. Aligned `LetsEncryptTab` and `ACMEPage` on the actual backend keys (#110).

## [2.148] - 2026-05-06

### Fixed
- **SSO connection test endpoint crash**: `POST /api/v2/sso/providers/<id>/test` raised `NameError: name '_test_saml_connection' is not defined` (and the OAuth2/LDAP variants), making the "Test connection" button unusable for every SSO provider type. Discovered while smoke-testing v2.147 in production. Audit of the whole `api/v2/sso/` package surfaced six more files missing imports after the modular refactor: `connection_tests` (`http_requests`, `utc_isoformat`, `validate_url_not_cloud_metadata`), `ldap_routes` (`session`, `urllib`, `_ldap_authenticate_user`), `login_routes` (`http_requests`, `json`, `_get_ssl_verify`, `_cleanup_ssl_verify`, `_parse_json_field`, `_get_or_create_sso_user`, `_get_saml_auth`), `mapping_tests` (`_decrypt_ldap_password`, `_build_ldap_tls`), `saml_routes` (`safe_fromstring`, `utc_now`, `utc_isoformat`), plus `providers` itself. None of these endpoints were exercised by unit tests, so the regressions only surfaced on real production traffic.
- **Project-wide static audit**: added `backend/scripts/audit_undefined_names.py` (AST-based detection of names referenced but never defined or imported, taking nested-tuple destructuring into account) and `backend/scripts/audit_imports.py` (smoke-imports every backend module to catch `NameError` / `ImportError` at load time before any HTTP request hits the route). Both checks are now wired into the pre-commit hook (`scripts/pre-commit`), so a refactor that drops an import is rejected at commit time instead of being discovered in production.
- **`services/opnsense/parser.py` import crash**: the module imported `defusedxml.ElementTree as ET` then referenced `ET.Element` in type annotations, but `defusedxml.ElementTree` does not expose an `Element` class (`AttributeError` at import time). Now imports `Element` from the stdlib `xml.etree.ElementTree` for typing while keeping `defusedxml` for parsing. Caught by the new import-smoke audit.
- **`api/v2/certificates/bulk.py` missing imports**: used `os`, `subprocess` and `tempfile` (PKCS#7 export via OpenSSL CLI fallback) without importing them. Caught by the new audit.

## [2.147] - 2026-05-06

### Fixed
- **ACME account detail tabs**: Orders and Challenges counts always rendered as 0 and the Orders/Challenges tabs were empty. Frontend was reading `res.data.orders` / `res.data.challenges` but the API returns the array directly under `res.data`; backend endpoints `GET /api/v2/acme/accounts/<account_id>/{orders,challenges,deactivate}` and `GET|DELETE /api/v2/acme/accounts/<account_id>` were also using `Query.get(account_id)` against an integer primary key when `account_id` is the public string identifier, so every lookup returned 404 (#109).
- **Local ACME history challenge type**: entries from the local ACME server always reported `challenge_type=http-01`. Now resolved from the first validated `AcmeChallenge` of the order so DNS-01 / TLS-ALPN-01 issuances are reported correctly (#109).
- **SSO SAML login crash**: `/api/v2/sso/login/saml` and `/api/v2/sso/callback/saml` raised `NameError: name 'logger' is not defined` (and `_get_saml_auth` / `traceback`) on the first error path, masking the real failure. Added the missing `logging`, `traceback`, and `_get_saml_auth` imports in `api/v2/sso/login_routes.py`, plus `logger` in `api/v2/sso/mapping_tests.py` and `api/v2/sso/connection_tests.py` (audit confirmed no other runtime modules were affected).

## [2.146] - 2026-05-05

### Fixed
- **Release workflow**: validate stable tags against `main` and prerelease tags against `test`, and stamp `VERSION` / frontend package metadata before every frontend build so published DEB, RPM, and Docker artefacts embed the correct UI version (#108).

## [2.145] - 2026-05-04

### Fixed
- **ACME Local server tab**: restored the `GET`/`PATCH /api/v2/acme/settings` endpoint and passed the missing `cas` prop to `ConfigTab`, fixing a `TypeError: Cannot read properties of undefined (reading 'map')` that crashed the Local ACME tab on click (#107).
- **Boot import**: re-exported `commit_or_rollback` from `utils/db_transaction` (lost during a refactor) so the service starts cleanly.

## [2.144] - 2026-05-03

### Added
- **`utils/key_codec.py`**: `load_pem_bytes(prv, *, context)` / `store_pem_bytes(pem)` helpers that consolidate the previously duplicated `base64.b64decode(decrypt_private_key(model.prv))` pattern across 26 sites in `api/v2/*` and `services/*`. Errors now surface a caller-supplied context (`"CA 42"`, `"certificate 17"`) instead of an opaque `binascii.Error` when a stored `.prv` is malformed or was encrypted with a different `KEY_ENCRYPTION_KEY`.
- **`utils/db_transaction.commit_or_rollback()`**: boolean-returning service-layer counterpart to `safe_commit()` (which is Flask-response-returning). Replaces 10 bare `db.session.commit()` calls in `auth/unified.py`, `services/mtls_auth_service.py`, `services/webauthn_service.py` that previously could leak partial transactions on integrity errors.
- **`security/encryption.encrypt_text()` / `decrypt_text()`**: text-oriented helpers (PEM, JSON blobs, plain strings) that share the same wire format as `encrypt_string()` but never confuse the caller about the input contract. The mixed `encrypt()` (expects base64) vs `encrypt_string()` (expects text) split caused #105.
- **Generic release tooling**: `scripts/smoke_release.py` (auth/CDP/OCSP/EST/health probe), `scripts/release_publish.sh` (tag + GitHub release publish), `scripts/wiki_release_notes.py` (changelog → wiki page generator). Lab-specific hostnames removed; everything is parameterised via `UCM_BASE` env var.
- **CI workflows**: `.github/workflows/tests.yml` runs the backend suite against both SQLite and PostgreSQL on every push (closes the gap that let #103 ship). `.github/workflows/release-smoke.yml` runs `smoke_release.py` against the published artefacts after every `v*` tag.
- **Pytest `postgres` marker**: opt-in marker for tests that require a live PostgreSQL backend; skipped by default locally, always run in CI.

### Fixed
- **Silent `except Exception: pass` blocks in critical auth/security paths now log with `exc_info=True`.** Specifically: `auth/unified.py` (4 sites: lockout config read, account-locked notification, login/logout WebSocket broadcasts, SMTP probe), `api/v2/auth.py` (7 sites: password policy import, password reset audit, etc.), `security/csrf.py` (CSRF token extraction failures), `security/encryption.py`, `config/https_manager.py`, `services/audit/core.py`, `services/email_service.py`, `services/syslog_service.py`, `utils/backup_codes.py`. These were not bugs in themselves but made post-mortem debugging of auth failures effectively impossible.
- **Latent #105-class regressions**: 4 additional sites that round-tripped PEM through `encrypt()`/`decrypt()` were migrated to `encrypt_text()`/`decrypt_text()`.
- **10 bare `db.session.commit()` sites** in auth/mTLS/WebAuthn paths now wrap in `commit_or_rollback()` and rollback cleanly on `IntegrityError`.

### Changed
- **26-site refactor** to `utils/key_codec.load_pem_bytes()`. Behaviour-preserving (asserted by `TestEquivalenceWithLegacyPattern` test class); reduces import footprint (single `utils.key_codec` import vs `base64` + `security.encryption`).

### Tests
- `tests/test_key_codec.py` (8 tests): round-trip with/without `KEY_ENCRYPTION_KEY`, error messages with caller context, byte-for-byte equivalence with the legacy inline pattern.
- `tests/test_db_transaction.py` (5 tests): `commit_or_rollback()` returns False + rolls back on `IntegrityError`, returns True on success, no double-rollback when called twice.
- `tests/test_pem_encryption_helpers.py`, `tests/test_acme_proxy_key_encrypted.py`, `tests/test_key_encryption_pem_passthrough.py`, `tests/test_migration_runner_pg.py`: regression coverage for #103/#104/#105 to prevent re-introduction.

### Internal
- Backend suite: 1645 passed / 1 skipped (was 1632 / 1 in v2.143).
- Frontend suite: 461 passed.

## [2.143] - 2026-05-03

### Fixed
- **PostgreSQL migration runner crashed on startup** when applying any pending migration written for the legacy `Engine` interface. `_run_pending_pg()` now opens a single transactional `Connection` via `engine.begin()` and passes it to `mod.upgrade(conn)`, matching the SQLite path and the migration module signatures (#103, #104). Without this fix, fresh PostgreSQL deployments couldn't boot past first start, and existing PG instances couldn't apply any future migration.
- **ACME proxy account private key was stored in plaintext in `system_config`.** It is now encrypted at rest with the application key via `encrypt_private_key()` / `decrypt_private_key()`, and existing plaintext keys are migrated transparently on first read (#105).
- **`KeyEncryption.decrypt()` no longer raises `binascii.Error` on PEM-formatted input** that was never encrypted in the first place. The probe now isolates base64 detection from Fernet decryption so legacy plaintext keys round-trip cleanly through the new ACME proxy decrypt path.

### Changed
- **Cross-target release validation now covers PostgreSQL** in addition to SQLite for every supported package (DEB, RPM, Docker). The PostgreSQL backend is now part of the mandatory pre-release smoke matrix because the #103 regression only manifested on PostgreSQL and would have shipped silently against a SQLite-only matrix.

## [2.142] - 2026-05-02

### Security
- **EST `/cacerts`, `/simpleenroll`, `/simplereenroll`, `/serverkeygen`, `/csrattrs` now enforce `est_enabled` on every request** and short-circuit with `503 EST disabled` instead of falling through to the SPA. The `/serverkeygen` body is also size-capped and stricter about content negotiation.
- **EST and SCEP mTLS client certificates are only honoured when the request comes from a trusted reverse proxy** (`security.trusted_proxies`). Direct hits without TLS termination by UCM no longer accept proxy-injected client cert headers.
- **mTLS login route gated behind trusted-proxy check.** Same protection as EST/SCEP: header-based mTLS is rejected unless the request originates from a trusted proxy.
- **2FA backup codes are now hashed at rest** (Argon2id) and consumed atomically; plaintext codes are returned only at generation time and never stored.
- **Approval quorum is race-safe and idempotent.** Concurrent approvals on the same request can no longer over-approve; double-submits are deduplicated.
- **On-demand CRL generation is serialised per-CA** with a per-CA lock and `503 Retry-After: 5` under contention: closes a CPU/IO DoS vector when many clients hit `/cdp/<ca>.crl` simultaneously.
- **Outbound webhooks revalidate the resolved IP at delivery time** (DNS-rebinding window closed) and reject cloud-metadata IPs (`169.254.169.254`, GCP/Azure/Alibaba equivalents) and loopback. RFC1918 / `.lan` / `.local` targets remain allowed by design (UCM is on-prem).
- **SSO/IdP, ACME proxy and webhook URL fields all share the same SSRF helper** (`validate_url_not_cloud_metadata`): cloud metadata is blocked everywhere.
- **CSV bulk user-import capped at 5 MB / 10 000 rows** with `413` on overflow.
- **Runtime HSM `pip install` disabled by default**, returns `403` with a hint to set `UCM_ALLOW_RUNTIME_PIP=1` or install the dependency via the system package manager.
- **SCEP CSRs no longer copy arbitrary KU/EKU bits**: only a whitelist (`digitalSignature`, `keyEncipherment`, `serverAuth`, `clientAuth`) is honoured.
- **SCEP RFC 8894 P0/P1/P2 hardening**: stricter PKCS#7 parsing, transaction-ID validation, signed/encrypted response envelope checks; iOS/macOS enrollment fixes (#102).
- **ACME account private keys encrypted at rest** with the application key.
- **Password change endpoint ignores client-supplied `force_change`** (only operators can clear that flag).
- **CSRF token entropy increased**; password hash algorithm tightened; database migration identifiers validated against an allow-list.
- **`ProxyFix` is opt-in** via `security.trusted_proxies`: prevents unauthenticated `X-Forwarded-For` spoofing on direct deployments.
- **Filesystem session directory is now created/enforced at mode `0o700`** and the application refuses to boot if it has group/world-readable bits.
- **EST audit lines use the trusted-proxy-aware client IP** instead of the raw socket address.

### Added
- `utils/trusted_proxy.py`: shared `is_request_from_trusted_proxy()` / `client_ip()` / `reject_untrusted_proxy_headers()` helpers used by EST, SCEP, mTLS login and audit.
- `utils/ssrf_protection.py`: single source of truth for `validate_url_not_cloud_metadata` and `validate_host_not_cloud_metadata`, used by webhooks, SSO, ACME proxy, OPNsense import.
- `utils/safe_commit.py`, `utils/require_json_body`, `utils/parse_request_pagination`, `utils/safe_call`, `utils/audit_event`: small composable helpers applied across `api/v2/*` to remove boilerplate and silence intermittent rollback bugs.
- `useCRUDPage` frontend hook covering 4 list/create/edit pages.

### Changed
- **Massive backend modularisation.** `system.py` (1556 l), `certificates.py` (2220 l), `cas.py` (1245 l), `ssh_cas.py` (1607 l), `database_admin` (817 l), `discovery_service`, `pdf_generator`, `scep_service` (981 l), `acme_service` (1456 l → 7 mixins ≤350 l), `trust_store` (1487 l), `ca_service` (788 l), `restore_mixin`, `notification_service`, `audit_service`, `crl_service`, `ssh_cert_service`, `msca_service`, `account.py`, `acme.py`, `tools.py`, `acme_client.py`, `users.py`, `settings.py`, `opnsense_import` and `models/__init__.py` were split into focused submodules. Behaviour is unchanged; module size, test isolation and review surface improve.
- **Frontend modularisation.** `CAsPage`, `CertificatesPage`, `DiscoveryPage`, `ACMEPage`, `SettingsPage` and `SsoProviderForm` split into per-section sub-components under `pages/<feature>/`.
- All `api/v2/*` `db.session.commit()` calls now go through `safe_commit()`: consistent rollback + error logging on every write path.

### Fixed
- **PKCS12/PFX export now honours the `include_chain` flag** (#100). Previously the CA chain was always included, regardless of the request.
- **Dashboard chart cards no longer overflow the grid** and System Health gained an internal scrollbar (#99).
- iOS/macOS SCEP enrollment regressions (#102).

### Internal
- ~20 test files de-duplicated against `conftest.py`; pre-commit i18n + 461 frontend + 1613 backend tests gate every commit.
- RC validated end-to-end on Debian, Fedora and Docker: smoke API 8/8 and Playwright use-cases 10/10 on all three targets.

## [2.141] - 2026-04-29

### Fixed
- **Admin lockout prevented on database backend switch** (#96). Switching the database backend (SQLite ↔ PostgreSQL) no longer locks the admin out. Boolean and JSON columns are now coerced correctly when migrating rows from SQLite to PostgreSQL, the migration runs per-table in its own transaction so a single bad row no longer aborts the whole switch, and the active admin session survives the cutover.
- **PostgreSQL backups via `pg_dump`.** The Docker image now ships `postgresql-client`, so PostgreSQL-backed instances can produce native `pg_dump` backups during backend migrations and scheduled backups.

### Changed
- **In-app help covers v2.128–v2.140 features** in English plus all 8 translated languages (fr, de, es, it, ja, pt, uk, zh).
- **README features and roadmap refreshed** for v2.128 → v2.140.

### Internal
- CI: backend test collection no longer fails on missing `SECRET_KEY` / `JWT_SECRET_KEY`: workflow now exports test-mode env vars before pytest runs.

## [2.140] - 2026-04-27

### Fixed
- **Certificate SAN database columns now derived from the final SAN list** (#94). When a CN is auto-promoted to an `rfc822Name` SAN at issuance, the `san_email` / `san_dns` / `san_ip` / `san_uri` columns are now written from the canonical SAN list instead of the raw form payload, so DB queries match the X.509 extension. Migration `027_backfill_san_email` re-parses existing certificate PEMs and backfills any rows that were out of sync (idempotent on SQLite and PostgreSQL). Thanks @Hemsby.
- **Certificate and CA files written to disk on creation** (#95). Added SQLAlchemy `after_insert` listeners on the `Certificate` and `CA` models that immediately materialize `.crt` / `.key` files under `data/certs/` and `data/cas/` for every creation path (UI, CSR signing, ACME, SCEP, import). The startup file-regeneration scan is kept as a safety net. File-write errors are logged but never abort the database transaction. Thanks @Hemsby.

## [2.139] - 2026-04-27

### Added
- **ACME External Account Binding (EAB): RFC 8555 §7.3.4.** Full EAB credentials manager (backend models, API, UI under ACME → EAB Credentials). Operators can issue, list, rotate and revoke `kid` / `hmac` pairs; clients (cert-manager, certbot, acme.sh) bind their account on `newAccount` via JWS over the MAC key. Brings UCM in line with public ACME CAs (Let's Encrypt EAB, ZeroSSL, Google Trust Services).
- **ACME custom DNS resolvers for DNS-01 validation.** Per-account override of system resolvers when validating `_acme-challenge` TXT records. Useful for split-horizon DNS, internal authoritatives, or when public resolvers cache stale records during automated renewals.
- **ACME on internal / private IPs: gated by `acme.allow_private_ips` SystemConfig (default `true`).** HTTP-01 and TLS-ALPN-01 validation now works out of the box for RFC1918, loopback, `.lan` / `.local` / `.corp` targets: UCM's primary deployment model. Cloud metadata IPs (`169.254.169.254`) remain blocked unconditionally.
- **Kubernetes & cert-manager integration.** Reference manifests under `examples/kubernetes/cert-manager/` (HTTP-01 ClusterIssuer, DNS-01 ClusterIssuer with EAB, sample Certificate, EAB Secret template, README). Full integration guide on the wiki and on https://ucm.tools/docs.

### Changed
- **ACME audit & RBAC hardening.** Challenge state transitions now produce audit records on terminal states (`valid` / `invalid`) instead of every poll, eliminating audit log noise. `account.key_change` (RFC 8555 §7.3.5) is audited. `delete:acme` permission added to the `operator` role to match `write:acme`.
- **ACME backup/restore parity.** `acme_eab_credentials` is now exported and restored alongside `acme_accounts`; full account fields (contact, status, terms-of-service, external-account-binding metadata) are now round-tripped end-to-end.

### Fixed
- `backend/services/ssh_cas.py`: converted f-strings containing escape sequences to raw f-strings to silence Python `SyntaxWarning: invalid escape sequence` on 3.12+.

## [2.138] - 2026-04-25

### Fixed
- **CAs page silently dropped CAs beyond the first 20 (#89)**: `GET /api/v2/cas` defaulted to `per_page=20` even when no pagination parameters were supplied, so a fresh import of 24 CAs only displayed 20 in `Certificate Authorities`. The endpoint now returns the full set when no pagination is requested, and continues to honour `page` / `per_page` when they are explicitly provided.
- **API key creation UX & no-expiration support (#90)**: three regressions in `Account → API Keys`:
  - Newly issued keys are now shown in a dedicated modal with the full key in a `<code>` block, an explicit copy button, and a warning that the key won't be shown again. The previous toast disappeared too quickly and its copy button copied the literal string `undefined`.
  - The list view's per-key "copy" affordance now renders the real key prefix (e.g. `ucm_ak_AbC1`) instead of `undefined…`. Backed by a new `key_prefix` column persisted at creation time. Migration `026_add_api_key_prefix` adds the column on SQLite and PostgreSQL; legacy keys without a stored prefix render an "unavailable (legacy key)" placeholder.
  - Leaving the expiration field empty now creates a key that **never expires**, matching the field's helper text. The backend distinguishes "field absent" (keeps the historical 365-day default for API/CLI compatibility) from explicit `null` / `0` / `""` (no expiration). Validation rejects negative or non-integer values with HTTP 400.

## [2.137] - 2026-04-24

### Fixed
- **Datetime serialisation now consistently UTC across the API (#87)**: every `datetime.isoformat()` returned by the backend now carries an explicit `Z` suffix via the new `utc_isoformat()` helper. Frontend components (audit log viewer, dashboards, certificate detail) consistently render in the user's local timezone without ambiguity. Backend-wide sweep: 84 auto-fixed call sites + 9 manual fixes; full backend test suite (1558 tests) green.
- **Windows SSH Host/User CA setup script: clearer diagnostics on `Add-WindowsCapability` failure (#75).** When OpenSSH Server install fails on a domain-joined / WSUS-managed machine (typical errors `0x8024500c WU_E_PT_WMT_MISSING`, `0x800f0954`, WU connectivity codes), the script now prints a labelled diagnostic block: classifies the error, reports the detected `UseWUServer` / `WUServer` group-policy values, and lists three policy-compliant remediation paths (WSUS approval / FoD-from-WU policy / offline FoD ISO / manual install via Optional Features). The script never modifies WSUS or update policy itself: it explains the problem so the Windows / AD team can fix it.

## [2.136] - 2026-04-24

### Fixed
- **Smart Import duplicate detection (#85)**: duplicate detection across `Smart Import`, `Auto-Renewal`, and mTLS enrollment previously matched only on `serial_number`. Per RFC 5280, serials are only unique per-issuer, so two unrelated certs from different CAs that happened to share a serial were flagged as duplicates (or worse, the wrong cert was returned).
  - New helper `find_existing_cert_by_identity()` uses an indexed `(serial_number, issuer DN)` pre-filter (RFC 5280) and confirms with the **SHA-256 fingerprint of the DER bytes**: globally unique, immune to PEM reformatting, 0% false positives.
  - Applied to: `services/smart_import/validator._check_duplicate_cert()`, `services/smart_import/importer` (CA + leaf cert paths), `api/v2/users` mTLS import, `api/v2/mtls` mTLS enrollment.
  - Auto-renewal lookup now also scopes by `caref` to disambiguate identical serials issued by different CAs.
## [2.135] - 2026-04-23

### Fixed
- **Database Stats panel on PostgreSQL (#83)**: `Settings → Database` previously showed `-` for size and `Never` for `Last Optimized` on PostgreSQL deployments, and the panel never refreshed after `Optimize` / `Integrity Check`.
  - `get_db_stats()` now queries `pg_database_size(current_database())` on PostgreSQL (was using `os.path.getsize` on the SQLite file path → always `0` → frontend rendered `-`).
  - `Last Optimized` and `Last Integrity Check` timestamps are persisted via `SystemConfig` (`db_last_optimized`, `db_last_integrity_check`) and surfaced from `get_db_stats()` (was hardcoded `Never` with a TODO).
  - `SettingsPage` now re-runs `loadDbStats()` after `Optimize` and `Integrity Check` succeed.
- **Certificate Activity chart on PostgreSQL (#84)**: the dashboard chart always rendered all-zero bars on PostgreSQL.
  - Replaced SQLite-only boolean comparisons (`revoked = 0`, `is_active = 1`, `ocsp_enabled = 1`, `cdp_enabled = 1`, `active = 1`) with `IS NOT TRUE` / `= true`, which work on both SQLite and PostgreSQL.
  - Replaced SQLite-only `datetime('now', '+30 days')` in the auto-renewal status query with Python-computed bounds passed as parameters.
  - Without these fixes, the shared `try` block in `get_certificate_trend()` raised `operator does not exist: boolean = integer` on PostgreSQL and the `except` handler returned an empty trend for all three series.

## [2.134] - 2026-04-23

### Added
- **SMTP OAuth2 (XOAUTH2) for Gmail, Outlook.com & Microsoft 365 (#67)**: modern OAuth2 authentication for outbound mail, replacing legacy app-password flows that Microsoft and Google are deprecating.
  - Three provider presets (Gmail / Outlook.com / Microsoft 365) auto-fill SMTP host, port, scopes and authorization endpoints. A "Custom OAuth2" option remains for power users who need to register their own Entra/Workspace app.
  - Outlook.com personal accounts use a simplified flow that does not require tenant ID / client secret: the user just authorizes UCM with their Microsoft account.
  - Microsoft 365 (Entra) flow keeps the full tenant-id / client-id / client-secret form for org admins.
  - Per-provider helpers display the exact redirect URI to register, and the UI surfaces clear guidance when a refresh token is missing or unverified.
  - Tokens are stored encrypted; refresh is automatic on send.
- **Friendlier Windows SSH CA setup (#75)**: the PowerShell script generated by `/ssh/setup` no longer closes the prompt before the user can read the output, and ships with a self-elevating one-liner that downloads the script, opens an elevated `-NoExit` PowerShell, and bypasses `ExecutionPolicy` for that single run. Works around hosts where `.ps1` files are blocked by policy.

### Fixed
- **Database maintenance & integrity check on PostgreSQL (#82)**: `Optimize Database` and `Check Integrity` previously assumed SQLite and failed on PostgreSQL deployments.
  - `optimize_db()` now branches on the configured backend: SQLite runs `VACUUM` + `ANALYZE` via the standard session, PostgreSQL runs `VACUUM ANALYZE` on a dedicated `AUTOCOMMIT` connection (PG forbids VACUUM inside a transaction).
  - `check_integrity()` runs `PRAGMA integrity_check` / `foreign_key_check` on SQLite, and a connectivity + `information_schema.tables` probe on PostgreSQL.
  - Frontend `handleIntegrityCheck` was reading the response payload at the wrong nesting level, so the success toast never fired even on SQLite: now reads `response.data.passed` consistently with the rest of the API surface.
  - Both endpoints continue to use the standard `success_response` envelope.

## [2.133] - 2026-04-23

### Fixed
- **SSO Default Role overrides UCM-managed roles on every login (#81)**: until v2.132, `_resolve_role` was called inside `auto_update_users` for existing users and always fell back to `default_role` when no `role_mapping` matched. The result: any role change made in the UCM UI (e.g. promoting a user to `admin`) was silently reverted to the provider's `default_role` on the next SSO login. Two semantically separate concerns: userinfo sync (email/full name) and role sync: were also conflated under a single toggle.
  - `auto_update_users` now controls **userinfo only** (email, full name) and never touches the role.
  - `default_role` is now strictly a **creation-time** value.
  - Role re-sync at login is opt-in via a new `sync_role_on_login` flag (default `false`). When enabled, the role is updated only if `role_mapping` resolves the user's external groups to a UCM role; if no mapping matches, the stored role is preserved (no `default_role` fallback for existing users).
  - New backend helper `_resolve_role_from_mapping()` returns `None` when no mapping match is found, making the existing-user code path explicit.
  - DB migration `023_sso_sync_role_on_login` adds the new column to `pro_sso_providers` (SQLite + PostgreSQL).
  - SSO settings UI gains a "Sync role from SSO on each login" toggle on LDAP, OAuth2 and SAML provider forms, with explanatory help text.
  - Help content updated (in-app help + 9 i18n locales).
  - Backend tests added covering the four behaviours: existing user role preserved, mapped sync, no-match no-op, userinfo without role, creation uses `default_role`.

### Added
- **User authentication source tracking**: every user record now exposes its origin (`local` / `ldap` / `oauth2` / `saml`) plus the originating SSO provider when applicable. New `auth_source` and `sso_provider_id` columns on the `users` table, populated automatically when SSO provisions an account, and backfilled for existing SSO users by migration `024_user_auth_source` (SQLite + PostgreSQL) and an in-place fallback in `_get_or_create_sso_user`. The Users & Groups page gains a colour-coded **Source** column showing both the auth method and the provider name (e.g. `LDAP · Corporate AD`).
- **Wiki: dedicated SSO-Authentication page** covering LDAP / OAuth2 / SAML setup, role mapping, `sync_role_on_login`, `auth_source` tracking, and audit events.

## [2.132] - 2026-04-23

### Fixed
- **HSM provider dropdown empty in Create CA wizard (#80)**: `CAsPage` filtered HSM providers on `is_active && is_connected`, fields that don't exist on the `/api/v2/hsm/providers` response. The dropdown was therefore always empty, displaying "No connected HSM provider" even when an HSM was correctly configured and successfully tested. Now uses the actual `enabled` field returned by the backend (computed as `status === 'connected'`). Test fixture in `CertificatesForms.test.jsx` updated to match the real API contract.

## [2.131] - 2026-04-22

### Fixed
- **PostgreSQL backend on DEB/RPM (#78)**: `psycopg2-binary` is now declared in `backend/requirements.txt` so the runtime install pulls the driver automatically. `Test connection` and `Switch to PostgreSQL` no longer fail with `No module named 'psycopg2'` on a fresh DEB/RPM install.
- **SSO callback crash on role auto-update (#79)**: the audit log call after a role change in `api/v2/sso.py` used keyword arguments not accepted by `AuditService.log_action()` (`status='success'`) and passed the username as a positional `resource_type`. Rewritten with the correct kwargs (`action='role_change'`, `resource_type='user'`, `resource_name=<username>`, `username=<username>`, `success=True`). SSO logins that change a user's role no longer raise `TypeError`.
- **PostgreSQL URL examples harmonized**: in-app help, guides and admin docs now show `postgresql://user:pass@host:5432/ucm` (consistent with the UI placeholder) instead of mixing in `postgresql+psycopg2://`. Both forms remain accepted by the backend validator.

### Also in this release (carried over from cancelled v2.131-rc)
- **HSM warning is now provider-aware**: the "SoftHSM not detected" banner only shows when SoftHSM is actually the configured provider. Users running OpenBao or a vendor PKCS#11 module no longer see a misleading warning.

## [2.130] - 2026-04-22

### Added
- **HSM-backed Certificate Authorities (#77.3)**: the CA's private signing key can now be generated or stored inside an HSM and never leaves it. The Create CA wizard exposes a **Key Storage** toggle (Local / HSM); in HSM mode you can generate a new key in the HSM (RSA-2048/3072/4096, EC-P256/P384/P521) or pick an existing unused signing key. All certificate issuance, CRL generation and OCSP responses for the CA are signed by the HSM. PKCS#12, JKS and raw-key export endpoints return HTTP 409 for HSM-backed CAs. CA list and detail views show an "HSM" badge. In-app help and wiki updated in all 9 UI languages.

### Security
- **`python-dotenv` upgraded to 1.2.2** to pick up the latest CVE patches.

### Notes
- HSM-backed CAs are backed by the existing HSM provider plumbing (PKCS#11, AWS CloudHSM, Azure Key Vault, GCP KMS, OpenBao/Vault Transit). Only OpenBao is exercised in CI; the other providers share the same code path but are not yet end-to-end tested.
- In-place migration of existing local CAs to HSM and HSM key rotation for existing HSM CAs are intentionally out of scope and tracked as separate follow-up items.

## [2.129] - 2026-04-21

### Security
- **ACME client and proxy now offer user-controlled SSL verification**: both the ACME client (upstream CA directory) and the ACME proxy (target ACME server) expose `verify_ssl` / `proxy_verify_ssl` toggles persisted via `/api/v2/acme/client/settings`. Default is **on**; the UI shows a warning banner when disabled. The proxy "Test connection" endpoint now uses the persisted flag (no per-request override) and rejects cloud metadata IPs and loopback targets.
- **Outbound HTTP sessions now verify TLS by default**: `utils.safe_requests.create_session()` defaults to `verify_ssl=True`. Callers must opt out explicitly when targeting an internal endpoint with a self-signed certificate.
- **CSRF exemptions narrowed for SSO and mTLS**: previously any `/api/v2/sso/*` or `/api/v2/mtls/*` route was CSRF-exempt. Exemptions are now restricted to the specific public callback/handshake subpaths; admin-write endpoints under those prefixes are now CSRF-protected.
- **WebSocket admin endpoints require `admin:system` permission**: `/api/v2/websocket/clients` and `/api/v2/websocket/broadcast` now require admin scope instead of any authenticated session.
- **Forgot-password endpoint is now rate-limited** to mitigate enumeration and brute-force.
- **API keys linked to deactivated users are now rejected**: `auth/unified.py` checks the `is_active` flag in addition to the key's own validity.

### Fixed
- **Service no longer starts silently when database migrations fail**: `run_all_migrations()` failures now block startup with a clear error instead of leaving the app half-initialized.
- **Database migration runner uses `DATABASE_URL` as single source of truth**: eliminates the SQLite path mismatch that could arise when `DATABASE_URL` and `DATABASE_PATH` disagreed.
- **Database migration target check is now fail-closed**: if the emptiness check on the target database raises, migration aborts instead of continuing. The `_migrations` bookkeeping table DDL is now PostgreSQL-compatible (`SERIAL`/`IDENTITY` instead of SQLite `INTEGER PRIMARY KEY`).
- **Audit logs for background tasks no longer appear as `anonymous`**: actions performed without a Flask request context (CRL auto-regeneration, ACME auto-approve, scheduler tasks, startup work) are now correctly labelled `system`, `scheduler`, or `acme`. `anonymous` is reserved for genuinely unauthenticated HTTP requests.

## [2.128.1] - 2026-04-21

### Fixed
- **Service fails to start after upgrading to v2.128 on SQLite installs**: the new v2.128 database migrations did not apply on upgrade and the service stayed in a failed state. Fresh installs were not affected.

## [2.128] - 2026-04-21

### Added
- **Custom Extended Key Usage (EKU) OIDs when issuing certificates and signing CSRs (RFC 5280 §4.2.1.12)**: the *Issue Certificate* form and the *Sign CSR* modal now expose an "Extra EKUs" multi-select that combines a dropdown of well-known EKUs (Microsoft RDP `1.3.6.1.4.1.311.54.1.2`, smartcard logon `1.3.6.1.4.1.311.20.2.2`, document signing, IPsec, Kerberos PKINIT, etc.: 18 catalog entries via the new `GET /api/v2/eku/known` endpoint) with a free-text input that accepts any well-formed dotted OID. The cert_type's default EKUs (e.g. `serverAuth` for server certs) remain locked-in as chips and the extras are merged on top: never replaced. Backend validation (`utils/eku_validation.py`) enforces a 16-OID cap, the `^[0-2](?:\.(?:0|[1-9]\d*)){1,15}$` OID regex, and explicitly rejects `anyExtendedKeyUsage` (2.5.29.37.0). For CSR signing, if the CSR already carries an EKU extension it is rebuilt with the merged set. Fixes [#76](https://github.com/NeySlim/ultimate-ca-manager/issues/76).
- **Active filter state persisted across reloads**: applying a filter on Certificates, CAs, Audit Logs, Templates, Policies, TrustStore, HSM, RBAC, SSH Certificates, SSH CAs, Users/Groups, or User Certificates now saves the live selection to `localStorage` (one key per filter, e.g. `ucm-filter-certs-status`). Reloading the page or navigating away and back instantly restores the same filter, with no flash of unfiltered data: the new `usePersistedState` hook reads the value synchronously in the React state initializer. Clearing a filter through the UI also removes the corresponding `localStorage` entry, so empty state stays clean. Works alongside the existing named filter presets (which keep using a separate `…-presets` key). Fixes [#57](https://github.com/NeySlim/ultimate-ca-manager/issues/57).
- **Windows quick-install script for SSH CA trust**: the SSH CA setup script endpoint now accepts a `?platform=windows` query parameter and returns a PowerShell (`.ps1`) script that configures the Windows OpenSSH Server to trust the CA (writes the public key to `%ProgramData%\ssh`, locks down ACLs, adds `TrustedUserCAKeys`/`HostCertificate` directives to `sshd_config`, validates with `sshd -T`, and restarts the `sshd` service). Supports both user and host CAs, includes a `-DryRun` switch, and works on the public unauthenticated `/ssh/setup/<refid>` endpoint too. The SSH CA detail panel now shows two download buttons (Linux/macOS `.sh` + Windows `.ps1`) and two Quick Install one-liners (`curl … | bash` for Linux/macOS, `iwr … | iex` for Windows). Fixes [#75](https://github.com/NeySlim/ultimate-ca-manager/issues/75).
- **User UI preferences persisted server-side**: language, theme family, and theme mode are now saved per-user in the database (`users.preferences` JSON column) instead of only in the browser's `localStorage`. New endpoints `GET/PUT /api/v2/account/preferences` (whitelist-validated, admin or self) store the preferences, and `/api/v2/auth/verify` returns them so they are applied on every page load. Logging in from a fresh browser, a different device, or after clearing site data now restores the user's chosen language and theme instead of falling back to the browser locale and default theme. Migration `022` adds the column on both SQLite and PostgreSQL. Fixes [#73](https://github.com/NeySlim/ultimate-ca-manager/issues/73).
- **ACME proxy orders linked to local accounts**: proxy order rows now record which local `AcmeAccount` initiated them (FK `account_id` resolved from the client JWK thumbprint). The proxy order list now displays the account email/short id beside each order, and the account detail "Orders" tab now merges local + proxy orders with a "Proxy" badge so operators can see all activity per account in one place. Migration `021` backfills `account_id` for existing proxy orders by joining on `acme_accounts.jwk_thumbprint`. Fixes [#71](https://github.com/NeySlim/ultimate-ca-manager/issues/71).

### Fixed
- **ACME renewal storm with Let's Encrypt**: `AcmeClientOrder.expires_at` was being set from the ACME order resource's `expires` field (RFC 8555 §7.1.3, ~7 days for LE) instead of the issued certificate's `notAfter` (typically 90 days). The renewal scheduler then re-issued the same certificate every tick, hitting the LE production rate limits. `finalize_order` now stores the leaf certificate's `notAfter`, and migration `020` backfills `expires_at` for all already-issued orders. Fixes [#74](https://github.com/NeySlim/ultimate-ca-manager/issues/74).

### Changed
- **No more compilation toolchain required at install time**: `gcc` and `python3-dev` (DEB) / `python3-devel` (RPM) have been removed from package dependencies. Previously they were needed to build the `twofish` C extension pulled in transitively by `pyjks` (Java KeyStore export). Investigation confirmed `twofish` is only used by pyjks for the BKS UBER keystore format, which UCM never produces: UCM only exports JKS. `pyjks` is now installed via `pip install --no-deps pyjks==20.0.0` in the postinst scripts (with its actual runtime deps `javaobj-py3` + `pycryptodomex` listed in `requirements.txt`), keeping the install pure-wheel and ~30 MB lighter on RPM systems.

## [2.127] - 2026-04-21

### Added
- **PostgreSQL 13+ as a native database backend (alongside SQLite)**: UCM now supports PostgreSQL via the `DATABASE_URL` environment variable (e.g. `postgresql://user:pass@host:5432/ucm`). When unset, UCM falls back to the bundled SQLite at `UCM_DATA_DIR/ucm.db`. The schema is created automatically on first start; no manual SQL required. The `psycopg2-binary` driver is bundled in DEB/RPM/Docker.
- **Settings → Database**: new UI section showing the active backend (sqlite/postgresql), database size, table count, and migration version. Operators can:
  - **Test** an arbitrary `DATABASE_URL` before switching
  - **Switch** the backend (persists to `/etc/ucm/ucm.env` on DEB/RPM and triggers restart)
  - **Migrate data** between backends in either direction (SQLite → PostgreSQL or PostgreSQL → SQLite)
- **Bidirectional database migration** (`/api/v2/database/migrate`): backs up the source first, creates the schema on the target via SQLAlchemy, disables FK checks during bulk load (PostgreSQL `session_replication_role`, SQLite `PRAGMA foreign_keys`), intersects source/target columns to handle legacy schema drift, normalizes `memoryview`/JSON values across drivers, and resets PostgreSQL sequences after load. Verified end-to-end with 47 tables / 3800+ rows in both directions.
- **Migration safety checks**: `Test connection` rejects PostgreSQL servers older than 13 (UCM minimum supported version) with a clear message. `Migrate` performs a pre-flight check on the target and refuses (HTTP 409) if `users`, `cas`, or `certificates` already contain rows, with a cleanup hint (`DROP SCHEMA public CASCADE; CREATE SCHEMA public;` for PG, file delete for SQLite). On mid-way failure, the source is left untouched and the error message points the admin to the source backup so recovery is straightforward.
- **Documentation**: `docs/ADMIN_GUIDE.md` and `docs/installation/docker.md` updated with PostgreSQL setup, `DATABASE_URL` reference, and migration workflow. In-app **Help** (Quick Help + Guide) updated for the Database section in all 9 languages.

### Notes
- Docker installs cannot persist `/etc/ucm/ucm.env` from inside the container. After running **Migrate** on Docker, the API returns the target URL and operators must set `DATABASE_URL` in their `docker-compose.yml` / `docker run -e` and restart the container manually.
- The migration runner's `_migrations` bookkeeping table is created on the target if missing (it is bootstrapped outside SQLAlchemy metadata).

## [2.126] - 2026-04-19

### Fixed
- **Local ACME refused HTTP-01 / TLS-ALPN-01 for internal domains (CRITICAL for on-prem use)**: The Phase 2 SSRF hardening unconditionally rejected RFC1918 / loopback / link-local / reserved targets in HTTP-01 and TLS-ALPN-01 validators. UCM's local ACME exists precisely to issue certificates for internal infrastructure (`.lan`, `.local`, `.corp`), which by definition resolves to private addresses. The check is now gated by a new `acme.allow_private_ips` setting (default `true`). Operators issuing only for public domains can flip it to `false`.
- **OPNsense import refused LAN hosts**: `import_opnsense.py` rejected any RFC1918 OPNsense host. OPNsense is a LAN firewall by design. Replaced the broad SSRF check with the narrow guard (`validate_url_not_cloud_metadata`) that only blocks cloud metadata services and loopback.
- **Webhooks refused internal targets**: Creating or testing a webhook pointing at an internal Slack-compatible / Mattermost / Teams self-hosted / Jenkins / Gitea / Home Assistant / n8n endpoint was rejected. UCM is on-prem; internal automation is the primary use case. Both `api/v2/webhooks.py` and the legacy `api/v2/settings.py` webhook routes now use the narrow guard.
- **Discovery scans could not include `127.0.0.1`**: Loopback was unconditionally blocked, preventing operators from discovering certificates of services bound to localhost on the UCM host itself. Loopback is now allowed; only link-local / multicast / reserved remain blocked.

### Security
- The narrow SSRF guard (`validate_url_not_cloud_metadata`) still blocks the highest-impact targets in the on-prem context: cloud instance metadata services (AWS `169.254.169.254`, GCP `metadata.google.internal`, Azure, Alibaba) and loopback. These remain rejected for webhook/OPNsense/SSO/ACME-proxy outbound traffic.

## [2.125] - 2026-04-17

### Security
- **Backup format v2 (encrypted container, magic header, Argon2id KDF)**: The backup system now emits a versioned binary container with `UCMB` magic bytes, explicit format version byte, feature flags (gzip on by default), and KDF identifier. Key derivation uses Argon2id (`time_cost=3`, `memory_cost=64 MiB`, `parallelism=4`, 32‑byte output) instead of PBKDF2‑HMAC‑SHA256 at 100k iterations, providing memory‑hard resistance against GPU/ASIC brute force. Ciphertext is AES‑256‑GCM with a 12‑byte random nonce, and the magic prefix is bound as additional authenticated data so a tampered header fails decryption. If Argon2id is unavailable at runtime, v2 falls back to PBKDF2‑HMAC‑SHA256 at 600 000 iterations (6× previous). v1 backups remain fully restorable for backward compatibility; restore auto‑detects the format.
- **Backup passwords must be ≥ 12 characters**: Enforced server‑side via `_validate_password`.

### Fixed
- **Backup silently dropped certificate revocation state (CRITICAL)**: The previous `_export_certificates` did not include `revoked`, `revoked_at`, `revoke_reason`, or `archived`. Restoring from a backup silently resurrected revoked certificates as valid, a significant security issue for any CA that had issued revocations. These fields are now exported and restored.
- **Backup excluded 15+ model types**: Previously only 20 categories were exported; SSH CAs, SSH certificates, Microsoft ADCS connections and requests, scan profiles / runs / discovered certificates, certificate approval requests, HSM keys, ACME client orders (including proxy state), SCEP requests, and audit logs were all missing. All are now exported in v2 backups. Restore is implemented for SSH CAs (with private‑key re‑encryption), SSH certificates, Microsoft CAs, scan profiles, HSM keys, approval requests, and ACME client orders.
- **Backup `.ucmbkp` extension rejected by upload validator**: `BACKUP_EXTENSIONS` only allowed `.zip` / `.enc`, breaking restore via the UI for the format the system itself produced. `.ucmbkp` is now accepted.

### Changed
- **Every export call is now wrapped in a `_safe()` helper**: Missing tables (e.g. optional feature models on a minimal install) or transient failures log a warning and return `[]` instead of aborting the entire backup.
- **SSH CA private keys are re‑encrypted with the master key on export and decrypted + re‑encrypted on restore**, matching the pattern used for certificate private keys.
- **Backups are gzip‑compressed before encryption**, reducing container size ~5× on typical installs.

### Testing
- Round‑trip restore verified end‑to‑end via `/api/v2/system/backup/restore`: 60 certs, 9 CAs, 5 policies, 3 SSO providers, 7 custom roles, 6 API keys, 52 trusted CAs restored from live v2 backup (329 KB container, magic `UCMB\x02\x01\x02`).
- Backend: 1483 pass.

### Fixed (ACME)
- **ACME proxy badNonce retry (#70)**: The proxy did not implement RFC 8555 §6.5 nonce retry. Lenient upstream CAs (Let's Encrypt staging/production) accepted stale nonces silently, but strict implementations (Pebble, HARICA, and any CA with strict anti-replay) rejected them with `urn:ietf:params:acme:error:badNonce`, leaving orders stuck pending while authz fetches returned 400. The proxy now detects `badNonce`, extracts the fresh nonce from the error response's `Replay-Nonce` header, and retries the signed request once. Verified end-to-end with Pebble + EAB (custom upstream mode).

### Changed (ACME)
- **ACME domain `auto_approve` is now functional (#69)**: Previously the toggle on ACME Domains and Local Domains was stored in the database and exposed in the UI but never consulted by the ACME service, so every order still required full challenge validation. When `auto_approve=True` is now set on a matching domain entry (exact match or any parent domain, wildcard prefixes stripped), UCM skips HTTP-01/DNS-01/TLS-ALPN-01 validation: authorizations are created directly in the `valid` state, orders move straight to `ready`, and an `acme_auto_approve` audit event is logged. This applies to both order-driven authorizations and RFC 8555 pre-authorizations (`newAuthz`). Only affects local UCM issuance, not the ACME proxy.

### Security / Migration
- **`auto_approve` defaults flipped to `False`**: Historically the column defaulted to `True`, which had no effect because the flag was unused. Now that the flag is honored, existing rows with `auto_approve=True` would silently start skipping challenge validation on upgrade. Migration `019_acme_auto_approve_safe_default` resets every existing `AcmeDomain` and `AcmeLocalDomain` row to `False`. Model defaults and API create defaults are also `False`. Administrators must explicitly opt in per domain after upgrading. A UI warning banner is shown when the toggle is enabled.

### Roadmap
- **PostgreSQL support**: Abstract the data layer so deployments can back UCM with PostgreSQL instead of SQLite, for multi-instance HA and larger certificate inventories
- **Environment Variables**: Sync Docker env vars (SMTP, HSM, etc.) to database at startup; track `managed_by` source; mark UI fields as read-only when sourced from environment
- **Policy Enforcement on Protocols**: Apply certificate policies to ACME, SCEP, and EST protocol handlers (currently only enforced on REST API); add CA issuance restriction flags to prevent direct issuance from root/intermediate CAs

---

## [2.124] - 2026-04-17

### Fixed
- **ACME proxy: Let's Encrypt "contact email has invalid domain" (#68)**: The proxy registered its upstream LE account with a synthesized `admin@<FQDN>` address, ignoring the email configured by the admin via `POST /api/v2/acme/client/proxy/register`. On typical installs the FQDN resolves to a private TLD (`.lan`, `.local`, `.internal`), which LE rejects against its Public Suffix List, breaking every proxied order (win-acme, certbot, etc.). The proxy now reads `acme.proxy_email` as the contact address and no longer synthesizes internal addresses.
- **`register_proxy_account` was a no-op**: The endpoint only stored the email in config; actual upstream registration happened lazily on the first client order, using the wrong address. It now validates the email format, rejects non-public TLDs (`.local`, `.lan`, `.home`, `.internal`, `.corp`, `.test`, `.invalid`, `.localhost`) server-side, clears any stale `acme.proxy.account_url`, and triggers real registration against the upstream CA so EAB-required / unreachable-CA / forbidden-domain errors surface immediately. The response now includes the upstream account URL.
- **`unregister_proxy_account` left zombie credentials**: Removed `acme.proxy_email` but not the cached `acme.proxy.account_url`, so the next registration attempt reused a deactivated account. Unregister now cleans all proxy account state.
- **ACME proxy nonce / JWS hangs**: `_get_nonce()` and `_post_jws()` issued requests with no timeout and could hang indefinitely if the upstream was unresponsive. Explicit timeouts added (15 s / 30 s).
- **Wildcard domain lookup used `lstrip('*.')`**: `lstrip` strips characters, not a prefix, so `*abc.example.com` would incorrectly become `example.com`. Replaced with a proper `startswith('*.')` + slice.
- **Upstream response body leaked to clients**: `RuntimeError(f"...: {resp.text}")` in the proxy surfaced raw upstream bodies to end clients. Errors are now logged server-side with a truncated body; clients see only the upstream `detail` field or a generic message.

### Testing
- 5 new unit tests covering PSL validation (accept public, reject private TLDs), email format validation, and mocked upstream registration flow.
- Backend: 1476 pass (+5). Frontend: 450 pass.
- Functional verification on a development instance against LE staging: valid public email registers successfully, private-TLD emails rejected with HTTP 400, unregister fully cleans credentials.



---

## [2.123] - 2026-04-18

### Security (Phase 2: unified SSRF + error hygiene)
- **ACME directory URL SSRF**: `PATCH /api/v2/acme/client/settings` now validates `directory_url` and `proxy_upstream_url` against cloud-metadata endpoints (AWS `169.254.169.254`, GCP `metadata.google.internal`, Alibaba `100.100.100.200`) and loopback addresses. RFC1918 private ranges remain allowed so internal ACME CAs keep working.
- **OAuth2 discovery SSRF**: `_test_oauth2_connection()` now guards the well-known endpoint URL before issuing the HEAD request, with the same narrow cloud-metadata + loopback policy.
- **SAML metadata SSRF consistency**: `fetch_idp_metadata()` replaced the literal-IP-only filter (trivially bypassed via hostnames) with a unified resolver-aware check. Internal IdPs on private networks remain fetchable; only cloud metadata + loopback are blocked.
- **Error message hygiene**: removed `str(e)` / stack-trace leaks in MSCA CSR submission, SSH CA KRL generation, webhook URL validation, and ACME DNS access testing. Exceptions are now logged server-side and clients receive generic messages.

### Fixed
- **Policy approval self-check bypassed (HIGH)**: `approve_request()` read `request.current_user` (which is always None; Flask's `request` has no such attribute), so the "creator cannot approve own request" guard never triggered. Now uses `g.current_user`.
- **Policy audit trail wrong actor**: `reject_request()` always logged `'system'` as the rejector for the same reason; now logs the real username.
- **Policy `created_by` always null**: `create_policy()` set `created_by = request.current_user` (always None). Now reads from `g.current_user`.

---

## [2.122] - 2026-04-17


### Security (Phase 1: critical hotfixes)
- **SAML authentication bypass (CRITICAL)**: removed unsigned-XML fallback parser in `/api/v2/sso/saml/callback`. Any `process_response()` exception or validation error now hard-rejects with `saml_validation_failed` instead of trusting attributes from un-verified XML.
- **Webhook SSRF (CRITICAL)**: `POST /api/v2/settings/webhooks` and `POST /api/v2/settings/webhooks/:id/test` now validate destination URL via `validate_url_not_private()`, rejecting private/loopback/link-local/metadata IPs (the parallel `/api/v2/webhooks` endpoints were already protected; the legacy duplicate is now on par).
- **P12 password leak via URL (HIGH)**: `GET /api/v2/certificates/:id/export` and `GET /api/v2/user_certificates/:id/export` refuse `password=` query params and PKCS12/PFX/JKS formats. Password-bearing exports must use `POST` with a JSON body (matches what the UI already does) to keep secrets out of reverse-proxy / web-server access logs.
- **Brute-force protection activated (HIGH)**: `init_rate_limiter(app)` is now wired up in `create_app()`. Auth/login endpoints are rate-limited (default 30 rpm, configurable via `RATE_LIMIT_AUTH_RPM`). Previously the rate-limit module was fully implemented but never registered as middleware.
- **Rate limiter**: added `/.well-known/est/` to the protocol whitelist bucket (EST endpoints get the same permissive limits as ACME/SCEP instead of falling through to the default).

### Fixed
- **Auto-renewal crash (CRITICAL)**: `services/auto_renewal_service.py` referenced columns that do not exist on the `Certificate` model (`not_before`, `not_after`, `ca_id`, `status`, `superseded_by`). The 12-hour scheduler pass silently crashed on every run, so nothing was ever auto-renewed. Rewrote the query + renewal logic against the real schema (`caref`, `valid_from`, `valid_to`, `revoked`, `archived`, `source`), and old certificates are now marked `archived = true` when a successful renewal is issued.

---


## [2.121] - 2026-04-16

### Fixed (ACME code review: 7 bugs)
- **EAB validation**: fixed `SystemConfig.set()` call on non-existent method (EAB validation was always failing, blocking external account bindings)
- **Manual renewal endpoint**: `renew_certificate()` now returns `(bool, str)` tuple as caller expects (manual renewal via API no longer crashes)
- **ACME server base URL**: service instantiated per-request instead of cached globally, fixing stale base URLs behind reverse proxies or multi-hostname setups
- **key-change endpoint (RFC 8555 §7.3.5)**: properly decode and verify inner JWS signed with the new key (was unconditionally failing)
- **HTTP-01 / TLS-ALPN-01 SSRF protection**: reject challenge validations against domains resolving to private/loopback/link-local IPs
- **DNS-01 exact match**: TXT record validation uses exact equality over `rdata.strings` instead of substring match (prevents false positives)
- **Order/Authorization POST-as-GET**: enforce account ownership per RFC 8555 §7.4/§7.5 (reject cross-account reads with 403)

---

## [2.120] - 2026-04-16

### Fixed
- **ACME proxy directory resilience**: Proxy `/directory` endpoint no longer fails with 500 when the upstream ACME server is unreachable; account registration is now lazy (only when placing orders), with proper timeouts and detailed error messages (#66)
- **ACME auto-renewal crash**: Fixed `create_order() missing 1 required positional argument: 'email'` error in the renewal service; rewrote renewal to use current AcmeClientService API with proper email sourcing, challenge verification, and order finalization (#66)

---

## [2.119] - 2026-04-16

### Fixed
- **CSR excluded from certificates list**: Signed CSRs no longer appear in the certificates list, stats, or compliance endpoints; only records with an issued certificate are shown
- **SAN auto-generation from CN**: When signing a CSR that has no SAN extension, UCM now auto-adds the CN as a DNS SAN (and subject emailAddress as RFC822Name SAN), ensuring modern browser/TLS compatibility
- **MSCA UPN auto-fill improvement**: EOBO enrollee UPN now also tries the CSR subject emailAddress when SAN email is empty; UPN field is required when EOBO is enabled

---

## [2.118] - 2026-04-16

### Added
- **ACME proxy settings UX overhaul**: Unified mode selector (Let's Encrypt Staging / Production / Custom), inline account status indicator, connection test, and CA/account mismatch detection (#64)
- **Collapsible ACME sections**: Custom ACME Directory and Proxy EAB Credentials sections with chevron indicators and bordered containers for better discoverability (#64)

### Fixed
- **ACME proxy stale account recovery**: Auto-re-registers upstream account when CA returns "Account is not valid" (e.g., LE staging cleanup); applied to all 8 proxy operations (#65)
- **ACME proxy empty URL fallback**: Proxy now falls back to default upstream URL when stored URL is empty, preventing crashes after custom mode reset (#65)
- **ACME proxy custom mode credential clearing**: Switching to custom mode now properly clears stale upstream URL and credentials (#64)
- **ACME challenge initiation**: Moved challenge initiation to authorization phase for correct RFC 8555 flow (#63)

### Documentation
- Added OpenBao HSM and ACME proxy documentation

---

## [2.117] - 2026-04-15

### Added
- **OpenBao HSM provider**: Native Transit Secrets Engine integration for OpenBao/HashiCorp Vault; supports RSA, ECDSA, AES key types with full key lifecycle management (#60)
- **ACME proxy EAB support**: External Account Binding fields for upstream ACME proxy connections (#61)

### Fixed
- **ACME proxy authorization URL rewriting**: `get_order` and `finalize_order` now correctly proxy authorization URLs, preventing stateless clients from bypassing the proxy (#62)

---

## [2.116] - 2026-04-15

### Added
- **Multi-select filters with chips**: All page filters now support multi-select with visual chips across certificates, CAs, SSH, discovery, audit, users, operations, CSRs, reports, and policies pages (#58)
- **CA multi-select filters**: CA type and status filters on CAs page now support multi-select with proper filtering logic
- **Copy-to-clipboard**: Detail panels across pages now include clipboard copy buttons for key fields
- **Keyboard shortcut tooltips**: Toolbar buttons show keyboard shortcuts on hover
- **Table density toggle**: Configurable row density with persistent storage per page
- **Filter presets**: Tables support filter preset keys for quick filter switching
- **Accessibility**: Added aria-labels to all icon-only buttons across the frontend

### Fixed
- **CAs page status filter was dead code**: Filter dropdown was rendered but completely ignored in filtering logic; now properly filters Active/Expired CAs
- **Dashboard duplicate quick actions**: Quick action buttons were duplicated in header and below header; consolidated into single header bar with RBAC guards
- **SSH status display and stats**: Corrected status field reading and statistics computation on SSH certificates page
- **MultiSelectFilter prop mismatch**: Fixed prop names (`filterType` vs `type`) causing filters to silently fail in ResponsiveDataTable
- **ACME proxy async DNS setup**: `respond_challenge` refactored to use background thread for DNS propagation, preventing Traefik timeouts on slow DNS providers (PR #59, @C0DEbrained)

### Security
- **pytest bump 9.0.2 → 9.0.3**: Fixes CVE-2025-71176

---

## [2.115] - 2026-04-14

### Fixed
- **ACME settings: text inputs saved on every keystroke**: Directory URL, contact email, and EAB fields fired an API call on each keystroke, causing validation errors mid-typing (e.g., "h" rejected as non-HTTPS). Text inputs now save on blur instead (issue #56).

### Added
- **ACME proxy upstream URL**: New UI field and API endpoint to configure the upstream ACME directory URL for the Let's Encrypt proxy. Previously only configurable via database.
- **4 new backend tests** for proxy upstream URL PATCH/GET validation.

---

## [2.114] - 2026-04-14

### Fixed
- **ACME Proxy: Account not found after KID fix**: Proxy `new-account` returned a hardcoded static account ID that didn't exist in the database after the KID verification refactor (issue #55). Now creates real persistent `AcmeAccount` records with proper JWK storage and deduplication via thumbprint. Certbot and other ACME clients work correctly again with the proxy.

### Added
- **ACME proxy protocol tests**: 6 new regression tests covering account creation, deduplication, KID-based JWS verification, and wrong-key rejection to prevent future proxy breakage.

---

## [2.113] - 2026-04-13

### Fixed
- **ACME Private Network Support**: Removed SSRF filter that blocked ACME challenge validation on private networks (10.x, 172.16.x, 192.168.x), which is the primary self-hosted use case
- **CSR Intermediate CA Signing**: Signing a CSR as "Intermediate CA" now correctly creates a Certificate Authority record instead of leaving it as a regular certificate ([#54](https://github.com/NeySlim/ultimate-ca-manager/issues/54))

### Added
- **Configurable Lockout Settings**: Account lockout duration and max login attempts are now configurable from the Settings page instead of hardcoded constants; applies to password, LDAP, and 2FA authentication
- **Admin User Unlock**: New `POST /api/v2/users/{id}/unlock` endpoint allows administrators to unlock locked-out user accounts

---

## [2.112] - 2026-04-10

### Added
- **SSH Certificate Authority**: Full SSH CA support: create ED25519/RSA/ECDSA SSH CAs, sign host and user certificates with configurable validity and principals, manage and revoke SSH certificates; RBAC-enforced with 6 dedicated permissions; dashboard widget shows SSH certificate stats; curl-friendly setup script endpoint (`/api/v2/ssh/cas/:id/setup-script`) for one-command client trust configuration
- **SSH Import**: Import existing SSH CAs (public+private key) and SSH certificates with full validation; supports OpenSSH key formats
- **HTTPS Certificate Picker**: Settings HTTPS certificate selection now uses a searchable modal with pagination instead of a limited dropdown; supports filtering by name, subject, or issuer across all certificates

### Security
- **Session Fixation Prevention**: Added `session.clear()` before session assignment in OAuth2, SAML, LDAP, and mTLS login paths
- **Export Password Protection**: Certificate/CA export endpoints now accept POST with password in request body instead of GET with password in URL query string
- **EST Password Hashing**: EST authentication password stored with `generate_password_hash()` instead of plaintext; seamless migration for existing deployments
- **LDAP Settings Allowlist**: LDAP configuration endpoint restricted to known keys, preventing arbitrary SystemConfig injection
- **LIKE Injection Prevention**: Search wildcards (`%`, `_`) properly escaped in groups, users, templates, truststore, and user-certificates endpoints
- **Self-Approval Prevention**: Users cannot approve their own certificate requests
- **OPNsense Credentials**: Moved from persistent `localStorage` to session-scoped `sessionStorage`
- **RBAC Hardening**: Added audit logging and try/except to all RBAC and policy write operations; Discovery profile edit/delete buttons now gated by permissions

### Fixed
- **Dependency Update**: Bumped `cryptography` 46.0.6 → 46.0.7 (CVE-2026-39892)
- **SSH i18n**: Navigation menu items and help content translated in all 8 languages

---

## [2.111] - 2026-04-09

### Fixed
- **PKCS7/PKCS12 Decode Support**: Certificate decoder now handles DER/PEM PKCS7 bundles (.p7b/.p7c) and passwordless PKCS12 files in addition to standard PEM/DER certificates; returns chain info when multiple certs found in a bundle

---

## [2.110] - 2026-04-09

### Added
- **ACME Auto-Supersede**: Automatically revoke previous certificates with reason 'superseded' when a new certificate is issued via ACME finalize (controlled by `revoke_on_renewal` setting)

### Fixed
- **DER File Upload Detection**: All file upload handlers (SmartImport, Cert Tools, mTLS) now detect PEM vs DER by content (`-----BEGIN` header) instead of file extension; fixes corrupted DER uploads for `.crt`/`.cer` files
- **CA Template in Certificates Page**: Remove incorrect "Certificate Authority" template from Certificates page template dropdown; CAs should only be created from the CAs page

---

## [2.109] - 2026-04-08

### Added
- **Multiple CDP/OCSP/AIA URLs**: Support multiple CRL Distribution Point, OCSP responder, and AIA URLs per CA with add/remove UI in the CRL/OCSP page; migration converts single-URL columns to JSON arrays with backward compatibility (#49)
- **Certificate Practice Statement (CPS)**: Per-CA CPS URI and Policy OID configuration; embedded in issued certificates as CertificatePolicies extension (RFC 5280 §4.2.1.4); toggle, URI input, and OID input in CRL/OCSP page (#49)
- **RFC 5280 Extensions**: PathLength constraints, NameConstraints (permitted/excluded subtrees), PolicyConstraints, InhibitAnyPolicy, Subject Information Access (SIA), OCSP Must-Staple
- **RFC 6844 CAA Checking**: Validate CAA DNS records before certificate issuance; NameConstraints enforcement on certificate creation; ACME account lifecycle (deactivate)
- **ACME Enhancements**: Order management, newAuthz endpoint, External Account Binding (EAB) support; EST csrattrs endpoint; SCEP GetNextCACert and renewal support
- **TSA (RFC 3161)**: Full Time Stamping Authority: backend API (`/api/v2/settings/tsa`), protocol endpoint (`/tsa`), frontend management page with signing CA, policy OID, hash algorithms, and accuracy settings
- **Certificate Transparency (RFC 6962)**: CT log URL management, enable/disable toggle, auto-submit on certificate creation, manual CT submission endpoint, SCT extension parsing and display in certificate details
- **OCSP Delegated Responder (RFC 5019)**: API to assign/remove delegated OCSP responders per CA with OCSPSigning EKU validation; eligible responder listing; UI section in CRL/OCSP page
- **In-App Help Translations**: 208 help content files across 8 languages (fr, de, es, it, ja, pt, uk, zh) for all 26 sections; per-section lazy loading with English fallback

### Security
- **6 CRITICAL fixes**: CSRF token rotation, password complexity enforcement, account lockout on all auth paths, audit log integrity, session security hardening, input sanitization
- **14 HIGH fixes**: Rate limiting on sensitive endpoints, generic error messages (no username enumeration), secure session cookie attributes, WebAuthn origin validation
- **18 MEDIUM fixes**: Content Security Policy headers, X-Frame-Options, request size limits, backup file access controls, password history enforcement

### Improved
- **Help Button**: Translated "Help" button text in all 9 languages
- **CT Settings UX**: Configure CT log URLs first, then enable: more intuitive workflow

---

## [2.108] - 2026-04-03

### Fixed
- **CRL Auto-Regeneration**: Fix scheduler silently returning no CAs: `has_private_key` is a Python `@property`, not a DB column; `filter_by(has_private_key=True)` returned empty results; replaced with Python-side filtering (Issue #52)
- **Centralized Logging**: Module-level loggers (`logging.getLogger(__name__)`) had no handlers; added root logger configuration in `app.py` with RotatingFileHandler (native) or stdout (Docker); all scheduler/service logs now visible in `/var/log/ucm/ucm.log`

### Improved
- **CRL/OCSP Page Redesign**: Replace text toggle headers with language-independent icon+tooltip headers; merge Status into CA Name column; merge Last Update + Next Update into single stacked Updates column; add `compact` column flag to ResponsiveDataTable for fixed-width toggle columns (48px); table reduced from 9 → 7 columns

---

## [2.107] - 2026-04-02

### Fixed
- **SoftHSM Status**: Fix HSM providers always showing "Disabled" in the UI: backend returned `status` string but frontend expected `enabled` boolean; add `enabled` field to `HsmProvider.to_dict()` (Discussion #26)
- **Key Encryption (Docker)**: Ensure `/etc/ucm/` directory exists with correct ownership in Docker entrypoint; improve error message with Docker-specific hints when permission denied writing master.key (Discussion #26)

### Added
- **CDP Auto-Enable**: Automatically enable CRL Distribution Point (CDP) on newly created CAs when a Protocol Base URL or HTTP protocol server is configured; users no longer need to manually enable CDP per CA (Discussion #26)
- **SoftHSM Auto-Register**: Automatically create an `SoftHSM-Default` HSM provider in the database when Docker entrypoint initializes a SoftHSM token; the provider appears immediately in the HSM page (Discussion #26)

---

## [2.106] - 2026-04-01

### Fixed
- **ACME Proxy**: Fix challenge validation staying pending when using certbot: proxy now only exposes dns-01 challenges (http-01/tls-alpn-01 cannot work through a proxy); add clear error messages when upstream CA has no dns-01 challenge, DNS provider is not configured, or no matching order found; replace all silent exception handling with proper logging (fixes #51)

### Added
- **ACME Proxy EAB**: Support External Account Binding for upstream CA registration (required by HARICA, Sectigo, etc.) via `acme.proxy.eab_kid` and `acme.proxy.eab_hmac_key` settings; auto-detect when upstream requires EAB and show clear error

### Security
- **Dependencies**: Update requests 2.32.5 → 2.33.1 (CVE-2026-25645), cbor2 5.8.0 → 5.9.0 (CVE-2026-26209), cryptography 46.0.5 → 46.0.6 (CVE-2026-34073)

---

## [2.105] - 2026-03-31

### Fixed
- **ACME Proxy**: Add missing route decorators on `authz`, `order`, `finalize`, `cert` endpoints (were unreachable dead code: certbot failed after `new-order`); add POST-as-GET empty payload validation (RFC 8555 §6.3); fix error responses to use `urn:ietf:params:acme:error` URN format with `application/problem+json` (RFC 7807); add `revoke-cert` and `key-change` stub endpoints (advertised in directory but missing) (fixes #50)
- **ACME Main API**: Add `Cache-Control: no-store` to all ACME responses (RFC 8555 §8); add POST-as-GET payload validation on order, authz, cert endpoints; fix `revoke-cert` success response missing `Replay-Nonce`, `Cache-Control`, `Link` headers
- **ACME Services**: Wrap all bare `db.session.commit()` calls with try/except + rollback + logging across acme_service, acme_proxy_service, acme_client_service; add input validation for identifiers in proxy `new_order()`
- **OCSP**: Add debug logging to silent CA cert parsing exception in issuer hash lookup
- **SCEP**: Use module-level logger instead of `current_app.logger` for consistency

### Fixed
- **Settings API**: `system_name`, `base_url`, `date_format`, `show_time` were missing from the GET response and PATCH allowed keys; frontend fields now properly persist (credit: f1lint, PR #47)

---

## [2.103] - 2026-03-27

### Fixed
- **Protocol URL regression**: OCSP and AIA CA Issuers URLs were incorrectly generated with `https://host:8443/...` instead of `http://host:8080/...` when enabling features; now uses configured FQDN and HTTP protocol port
- **Protocol URL auto-repair**: Toggling OCSP/CDP/AIA on now automatically regenerates any URL that incorrectly uses `https://`; migration 013 fixes existing bad URLs on upgrade
- **Localhost protection**: Protocol URL generation returns an error instead of generating unusable `localhost` URLs; FQDN or Protocol Base URL must be configured first

### Changed
- **CRL/OCSP page**: Removed `window.location.origin` fallbacks; URLs only shown when properly configured by backend; shows "URL not configured" message when enabled but no URL available
- **Help guides**: CDP and AIA sections now mention FQDN/Protocol Base URL prerequisite

---

## [2.102] - 2026-03-27

### Fixed
- **DEB/RPM packaging**: Added `gcc` and `python3-dev` as package dependencies to fix install failures on Ubuntu 24.04 and other minimal systems where C compiler is not present (needed to compile `twofish` extension for JKS export)
- **API key creation**: Fixed "Permissions are required" error when creating API keys from the UI; added permission scope selector (Full Access, Read Only, Read & Write, Certificates Only) to the creation form ([#46](https://github.com/NeySlim/ultimate-ca-manager/issues/46))

### Changed
- **Documentation**: Added AIA CA Issuers to README, API reference, in-app help, and wiki

---

## [2.101] - 2026-03-26

### Added
- **AIA CA Issuers** (RFC 5280 §4.2.2.1): Public `/ca/{refid}.cer` and `.pem` endpoints serve CA certificates for chain building; CA Issuers URL embedded in Authority Information Access extension of issued certificates (#45)
- **AIA toggle & URLs**: CRL/OCSP page now has AIA CA Issuers toggle per CA with copy-to-clipboard URLs alongside CDP and OCSP

### Fixed
- **showWarning crash**: Creating wildcard certificates no longer crashes with "showWarning is not defined" toast error
- **Admin approval bypass**: Admin users now bypass approval policies when issuing certificates; previously admins were incorrectly subject to approval workflows
- **Wildcard policy default**: Wildcard certificate policy now seeded as inactive by default (was incorrectly active, blocking wildcard creation for all users)

---

## [2.100] - 2026-03-23

### Fixed
- **Migration system**: Upgrades from old versions (pre-v2.52) no longer fail; baseline migration now creates all tables unconditionally with `CREATE TABLE IF NOT EXISTS` instead of skipping schema for existing installs
- **Missing database columns**: Added fallback for columns missing after partial upgrades: `key_type`, delta CRL fields, `request_data`, EOBO fields, SAN fields on discovered certificates

### Added
- **docker-compose.simple.yml**: Minimal compose file for Portainer and quick deployments (just image, ports, volume)

### Changed
- **Docker Compose fixes**: Removed non-existent `development` build target from dev compose, removed deprecated `FLASK_ENV` (Flask 3.x), fixed nginx healthcheck and `depends_on` condition in prod compose

---

## [2.99] - 2026-03-20

### Added
- **JKS (Java KeyStore) export**: Export certificates and CAs as password-protected JKS files with optional CA chain inclusion; available in all export modals, detail panels, and certificate converter tool

### Fixed
- **Orphan certificate re-chaining**: SKI/AKI backfill now fixes certificates with stale CA references (e.g. after OPNsense migration) by matching AKI to existing CA SKI

---

## [2.98] - 2026-03-20

### Fixed
- **Security: socket.io-parser CVE-2026-33151**: Updated to 4.2.6, also fixed ajv ReDoS, flatted DoS, minimatch ReDoS, rollup path traversal (0 npm audit issues)

### Changed
- **Docker: HTTP port 8080**: Added missing HTTP port mapping for CRL/CDP and OCSP public endpoints to all Docker examples (docker-compose.hsm.yml, README, DockerHub, quickstart, installation docs)
- **Documentation**: Complete rewrite of features section across README, DockerHub README, and ucm.tools website to reflect all actual features (EST, ADCS, Discovery, Backup/Restore, Policies, Webhooks, etc.)
- **Website screenshots**: Updated all screenshots to dark mode with realistic data

---

## [2.97] - 2026-03-19

### Fixed
- **Certificate CA filter**: Filtering certificates by CA now works correctly; frontend was using nonexistent `ca_id` field instead of `caref`
- **Orphan certificate detection**: Orphan count and filter now properly compare `caref`/`refid` instead of missing `ca_id`
- **ACME order serialization**: Fixed `AcmeOrder.to_dict()` crash caused by referencing `self.expires_at` instead of `self.expires`
- **Trust store detail panel**: Subject and issuer fields now display correctly using actual API response fields
- **Trust store search**: Search now works on `subject`/`issuer` fields instead of nonexistent `subject_cn`/`issuer_cn`
- **Certificate subtitle**: Floating detail window now extracts issuer CN from full DN string
- **CA parent name**: CA history subtitle now resolves parent name from parent_id instead of missing `parent_name` field

---

## [2.96] - 2026-03-19

### Fixed
- **Timezone not applied on login**: All login endpoints (password, 2FA, mTLS, WebAuthn, LDAP) now return timezone, date_format, and show_time settings so the frontend applies them immediately without requiring a page refresh
- **Consistent date formatting**: Replaced 13 raw `toLocaleString`/`toLocaleDateString` calls with centralized `formatDate()` across 8 frontend files

---

## [2.95] - 2026-03-18

### Fixed
- **HTTPS certificate chain**: Apply managed certificate now includes full CA chain (leaf + intermediates + root) in https_cert.pem
- **EST enrollment chain**: simpleenroll, simplereenroll, and serverkeygen now return full CA chain in PKCS#7 response (RFC 7030 §4.2.3)
- **mTLS trust file**: mtls_ca.pem now includes parent CA hierarchy for intermediate CA trust

---

## [2.94] - 2026-03-18

### Added
- **Microsoft CA in-app documentation**: Help content and guide for MSCA integration, EOBO, connection setup
- **Wiki: Microsoft CA Integration**: Full wiki page covering connections, auth methods, EOBO, API reference

### Fixed
- **ACME EAB HMAC key input**: Field was not accepting typed input due to controlled component bug

---

## [2.93] - 2026-03-18

### Added
- **ADCS Enroll on Behalf Of (EOBO)**: Sign CSRs on behalf of other users via Microsoft AD CS enrollment agent certificates
- EOBO fields (Enrollee DN, Enrollee UPN) in sign CSR modal with checkbox activation
- Auto-prefill EOBO fields from CSR subject and SAN email data
- Migration 011 adds EOBO tracking columns to MSCA requests

---

## [2.92] - 2026-03-18

### Added
- **ACME ECDSA support**: Certificate keys: RSA-2048, RSA-4096, EC-P256, EC-P384; Account keys: ES256, ES384, RS256
- **ACME External Account Binding**: EAB support per RFC 8555 §7.3.4 for CAs requiring pre-registration (ZeroSSL, HARICA, Google Trust)
- **ACME custom server**: Configure any RFC 8555-compliant CA directory URL (not just Let's Encrypt)
- **ACME key type per order**: Each certificate request can specify its own key type (migration 010)

### Changed
- **In-app help**: Updated ACME guide with ECDSA/EAB/custom server documentation, certbot & acme.sh examples
- **Wiki**: Updated ACME-Support.md with custom CA table, EAB instructions, RFC compliance list

### Security
- **pyasn1** 0.6.2 → 0.6.3: CVE-2026-30922 (HIGH)
- **pyOpenSSL** 25.3.0 → 26.0.0: CVE-2026-27459 (HIGH), CVE-2026-27448 (LOW)

---

## [2.91] - 2026-03-18

### Fixed
- **RFC 5280 SAN compliance**: All code paths (CSR upload, import, MSCA, smart import, discovery) now extract and store all 4 SAN types: DNS, IP, Email (RFC822Name), URI
- **CSR import SAN storage**: Fixed `str(list)` → `json.dumps()` for proper JSON serialization of SANs
- **CSR Email SAN handling**: Emails in CSR SANs are now correctly stored as RFC822Name instead of being misclassified as DNS names
- **Certificate creation**: URI SANs now properly saved to database; URI: prefix correctly parsed
- **sign_csr() extensions**: SubjectKeyIdentifier and AuthorityKeyIdentifier now added as fallback when missing from CSR (RFC 5280 §4.2.1.1/§4.2.1.2)
- **SAN critical flag**: SAN extension now marked critical when certificate subject is empty (RFC 5280 §4.2.1.6)
- **Delta CRL**: Added mandatory IssuingDistributionPoint critical extension (RFC 5280 §5.2.5)
- **FreshestCRL URL**: Fixed delta CRL URL to use `ca.refid` instead of `ca.id` matching CDP route pattern
- **OCSP POST validation**: Content-Type `application/ocsp-request` now validated on POST requests (RFC 6960 §4.2.2)
- **CSR signature verification**: Upload and import endpoints now verify CSR signature before accepting (RFC 2986 §2.2)
- **Certificate import**: SANs now extracted and stored when importing certificates via file upload

### Added
- **Discovery SAN columns**: `san_emails` and `san_uris` columns added to discovered certificates (migration 009)

---

## [2.90] - 2026-03-18

### Added
- **ADCS badge**: Certificates signed by Microsoft CA now show a purple "ADCS" tag in the certificate list
- **EST badge**: Certificates issued via EST protocol now show a yellow "EST" tag in the certificate list

---

## [2.89] - 2026-03-18

### Fixed
- **SubCA CDP/OCSP embedding**: SubCA certificates now embed parent CA's CRL Distribution Point and OCSP URLs in extensions (Fixes #39)
- **Certificate CA filter crash**: Filtering certificates by specific CA caused 500 error due to using non-existent `ca_id` column instead of `caref` FK (Fixes #41)
- **DN subject field order**: Reordered all forms (CAs, Certificates, CSRs) and detail displays to follow OpenSSL standard order: C → ST → L → O → OU → Email (Fixes #40)

---

## [2.88] - 2026-03-17

### Fixed
- **ADCS cert import completely rewritten**: Previous code used 6 non-existent Certificate model fields (`cn`, `org`, `status`, `issuer_cn`, `not_before`, `not_after`, `cert_id`); now uses correct columns (`refid`, `descr`, `subject`, `subject_cn`, `issuer`, `valid_from`, `valid_to`, `source`, etc.)
- **ADCS cert import extracts SANs, AKI, SKI**: Full certificate metadata parsed and stored, matching UCM standard cert creation pattern
- **ADCS CSR update**: Populates `crt` field on original CSR record (converts CSR → full cert) instead of setting non-existent `status`/`cert_id` fields

---

## [2.87] - 2026-03-17

### Fixed
- **ADCS cert import "Incorrect padding"**: Handle certsrv base64-encoded DER (missing padding), full PEM, and PEM-wrapping fallback; robust cert parsing for all ADCS return formats

---

## [2.86] - 2026-03-17

### Fixed
- **ADCS cert bytes serialization**: `certsrv` returns `bytes` from `get_cert()`, `get_existing_cert()`, `get_ca_cert()`; now decoded to `str` for JSON responses and DB storage

---

## [2.85] - 2026-03-17

### Fixed
- **ADCS CSR signing crash**: Fixed `ImportError: cannot import name 'CSR' from 'models'`; CSRs use the `Certificate` model (no separate CSR class exists)
- **ADCS request status check**: Same CSR→Certificate fix for pending request polling

---

## [2.84] - 2026-03-17

### Fixed
- **ADCS CSR signing robustness**: certsrv import in exception handler no longer masks real errors; string-based error classification runs first, typed exceptions used only if available
- **ADCS error visibility**: 500 responses now return actual error message instead of generic "Internal server error"; all error paths log with full stack trace (`exc_info=True`)
- **ADCS DB resilience**: All `db.session.commit()` calls wrapped in try/except with rollback to prevent cascading failures
- **CSR validation**: Empty CSR data and bytes-vs-string mismatches now caught before submission

---

## [2.83] - 2026-03-17

### Fixed
- **ADCS template parsing**: Extract template name from compound ADCS values (`E;TemplateName;1;...`) instead of using raw string
- **ADCS CSR signing 500 error**: Proper certsrv exception handling (CertificatePendingException, RequestDeniedException) with full stack trace logging
- **ADCS submitted_by tracking**: Fixed username access (`g.current_user` instead of non-existent `request.current_user`)
- **Expiry alerts ignore disabled setting**: Scheduler now uses NotificationService (DB-backed) instead of in-memory settings; disabling alerts in UI actually stops emails
- **Expiry emails use custom template**: Alert emails now go through NotificationService with configured email template

---

## [2.82] - 2026-03-17

### Fixed
- **CDP URLs now use HTTP protocol**: CDP URL generation in CA API was hardcoded to HTTPS (`request.host_url`), now uses `get_protocol_base_url()` which respects HTTP protocol port configuration
- **CRL/OCSP page shows actual URLs**: Distribution Points section now displays the real CDP/OCSP URLs stored on the CA (with HTTP protocol) instead of hardcoded `window.location.origin` (HTTPS)
- **Migration updates existing CA URLs**: Existing CAs with HTTPS CDP/OCSP URLs are automatically migrated to HTTP when HTTP protocol port is enabled
- **Expiry alerts respect disabled setting**: Scheduler now uses NotificationService (DB-backed) instead of in-memory ExpiryAlertSettings; disabling alerts in UI actually stops emails
- **Expiry emails use custom template**: Alert emails now go through NotificationService which applies the configured email template
- **Missing i18n keys**: Added `details.subjectAltNames`, `common.enable`, `common.disable` across all 9 locales

---

## [2.81] - 2026-03-17

### Added
- **HTTP Protocol Server for CDP/OCSP**: Optional plain HTTP server (port 8080 by default) serving only CDP and OCSP endpoints, avoiding TLS verification loops when clients fetch CRLs
- **Refid-based CDP URLs**: CDP URLs now use CA refid (UUID) instead of sequential numeric IDs, preventing CA enumeration; legacy numeric IDs still supported
- **Protocol Base URL Setting**: Configurable base URL for protocol endpoints (CDP/OCSP) in Settings UI; auto-detects HTTP port when enabled
- **HTTP Protocol Port in UI**: Port configurable via Settings > General with validation (0=disabled, 1024-65535)
- **Global JSON Error Handlers**: All API errors (400, 404, 405, 413, 500) now return consistent JSON responses instead of HTML

### Fixed
- **Integer Overflow Crash**: Requesting certificates with absurdly large IDs no longer causes 500; returns 400 JSON
- **Unhandled Exception Logging**: All uncaught exceptions are now logged with full stack trace and return safe JSON error

---

## [2.80] - 2026-03-16

### Added
- **Approval Workflow Enforcement**: Certificate policies with `requires_approval` now actually block issuance until approved; approved requests auto-issue certificates with stored request data
- **Smart Policy Matching**: Approval policies evaluate request data (CN, SANs) against rules; wildcard policy only triggers for `*.domain` certificates, not all requests
- **X.509 Extensions for CA & Discovery**: Shared extension parser displays full X.509 details in CA detail and Discovery certificate views (reuses certificate extension components)

### Fixed
- **CDP/OCSP in Certificates (#39)**: CRL Distribution Points and OCSP URLs now embedded in all issued certificates (direct creation, CSR signing, SCEP, EST) when enabled on the CA
- **EST Protocol**: Implemented missing `CAService.sign_csr_from_crypto()` and `get_certificate_chain()` methods; all 5 EST endpoints now functional
- **Auto-Renewal Service**: Fixed same missing CAService methods that caused auto-renewal to crash at runtime
- **Scheduler Crash**: Removed reference to non-existent `SMTPConfig.admin_email` in expiry alerts and discovery notifications (used `smtp_from` instead)
- **CRL/OCSP URL Format**: Fixed frontend displaying wrong CDP/OCSP URLs; auto-generates correct URLs when toggles are enabled
- **Overbroad Seed Policies**: Deactivated "Code Signing" demo policy that had no narrowing rules and would block all certificate creation

---

## [2.77] - 2026-03-16

### Added
- **X.509 Certificate Extensions**: Full extension display in certificate detail view: Basic Constraints, Key Usage, Extended Key Usage, Subject Alternative Names (DNS/IP/Email/URI/UPN/DirName), Subject Key Identifier, Authority Key Identifier, CRL Distribution Points, Authority Information Access, Certificate Policies, Name Constraints
- **EKU OID Name Mapping**: 18 common Extended Key Usage OIDs resolved to human-readable names (IPsec, Microsoft, Netscape SGC, etc.) instead of "Unknown OID"
- **Typed SAN Badges**: Subject Alternative Name entries displayed with colored badges per type (DNS, IP, Email, URI, UPN, DirName)
- **Critical Extension Indicator**: Red badge for extensions marked as critical

---

## [2.76] - 2026-03-16

### Fixed
- **FK Cascade on Delete (#39)**: All DELETE endpoints now properly handle foreign key dependencies (CAs cascade CRL/OCSP records, certificates/policies clean up ApprovalRequests), with try/except + rollback preventing HTTP 500 on constraint failures
- **Protocol Middleware Exemptions (#39)**: CDP, OCSP, SCEP, ACME, and EST endpoints now exempt from FQDN redirect, HTTPS enforcement, and safe-mode middleware (was causing protocol clients to get HTML login page)
- **SPA Catch-All (#39)**: Added `/cdp/` and `/ocsp/` to SPA exclusion list so protocol endpoints aren't intercepted by React Router
- **i18n Completeness**: Replaced ~160 hardcoded English strings with `t()` calls across certificate discovery, website, and various UI components; all 9 locales updated (3086 keys each)

---

## [2.75] - 2026-03-15

### Added
- **Delta CRL Support (RFC 5280 §5.2.4)**: Generate delta CRLs containing only recent revocations, with DeltaCRLIndicator (CRITICAL), FreshestCRL on base CRLs, dedicated CDP endpoint, scheduler auto-generation, and full frontend management (toggle, detail, interval selector)
- **PDF Reports Tab**: PDF report templates with custom builder, purple icons, grid card layout, and scheduling support
- **Roadmap**: Added market comparison gaps (Clustering/HA, K8s/Helm, PQC, SSH, CMP, Key Archival, Code Signing) to README

### Fixed
- **Security Audit (76 findings)**: Fixed 38 issues across 6 audit phases: XXE/SSRF protection, str(e) leak prevention, RSA-512/1024 removal, ACME JWS bypass, EST timing-safe auth, SCEP decrypt fix, RBAC operator permission trimming, discovery rate limiting
- **PKI Protocol Hardening**: CSR signature verification, cert validity clamping to CA, parent CA expiry check, atomic ACME nonces, SCEP serial fix, EST reenroll subject check, serverkeygen fail-safe
- **RBAC**: Correct delete: permissions on DELETE endpoints, operator role trimmed to 23 permissions
- **Frontend Quality**: ARIA overlays, dashboard valid count, pie chart backend data, barrel exports, theme-safe colors, i18n completeness
- **Reports**: Sidebar tab layout, centered content matching Settings pattern
- **CDP**: Cache-Control and Last-Modified headers on CRL/delta CRL distribution points
- **SAN Normalization**: Certificate SAN field accepts both string and array formats
- **Black CVE**: Bumped black 26.1.0 → 26.3.1 (CVE-2026-32274)

### Security
- Content-Disposition filename sanitization
- Generic error messages (no internal detail leakage)
- Rate limiting on discovery scans
- Unique index on CRL numbers (race condition prevention)

---

## [2.74-dev] - 2026-03-13

### Fixed
- **MS CA Template Listing**: Implemented template scraping via certrqxt.asp (certsrv library has no template listing method)
- **MS CA Client Error Handler**: Fixed NameError (`verify` → `cafile`) in connection error cleanup
- **Certificate/CA Export Decryption**: Export endpoints now properly decrypt private keys before export (was exporting encrypted data)
- **Managed Cert Selection**: CertificateInput managed mode correctly fetches cert PEM + key via export endpoint
- **Cryptography Deprecation Warnings**: Replaced `not_valid_before`/`not_valid_after` with UTC-aware variants across all services

---

## [2.73] - 2026-03-13

### Added
- **CertificateInput Component**: Unified cert/key input with 3 modes: paste PEM, upload file (auto-detect via SmartImport), select from managed certificates
- **MS CA File Upload**: Client certificate for MS CA mTLS can now be uploaded or selected from managed certs (not just pasted)
- **Converter Password Guardrails**: PKCS12 input requires password, PKCS12 output requires password; clear error messages

### Changed
- **SSL Converter Refactored**: Uses SmartParser (same engine as Smart Import) instead of duplicated parsing logic
- **Converter UX Improved**: Password field appears when .p12/.pfx uploaded; textarea hidden for binary files; frontend validation before API call
- **SSO CA Bundle Fields**: Replaced raw HTML textareas with Textarea component for LDAP, OAuth2, SAML CA bundles
- **Export Modal Simplified**: Password field only shown for PKCS12 format (removed for PEM key export)

### Fixed
- **MS CA certsrv Client Params**: Fixed cert auth: `username`/`password` = cert/key paths, `cafile` = SSL CA bundle
- **MS CA SSL Verify**: `session.verify = False` when SSL verification disabled
- **Dashboard Chart Height**: Fixed `-1` height error with explicit container sizing
- **CertificateInput Select Import**: Fixed import path for SelectComponent

---

## [2.72] - 2026-03-13

### Added
- **Microsoft AD CS Setup Guide**: Help panel recommends client certificate (mTLS) auth, documents all three methods with setup steps
- **Current Version Release Notes**: Settings page shows release notes for the installed version (markdown rendered), respects update channel
- **Session Timeout from Backend**: Frontend fetches actual session timeout from server instead of using hardcoded 30min value

### Changed
- **Kerberos Made Optional**: `requests-kerberos` removed from default requirements; users install manually if needed. Eliminates `libkrb5-dev` build dependency and cross-compilation issues
- **Simplified Packaging**: Removed all precompiled wheels machinery from DEB/RPM/CI; smaller packages (~2MB vs ~5.6MB)
- **Product Name Unified**: "Ultimate CA Manager" → "Ultimate Certificate Manager" everywhere
- **Copyright Updated**: © Lionel Alarcon

### Fixed
- **False Session Expiration**: Frontend timer was 30min while backend defaults to 8h; now synced. Verifies with backend before logging out
- **Hardcoded Domain Removed**: Replaced a hardcoded internal domain with `example.com` in templates and config
- **Kerberos UI Clarification**: Marked as "(Optional)" in MS CA auth dropdown with warning banner

---

## [2.70] - 2026-03-12

### Added
- **Microsoft AD CS Integration** (Experimental): Sign CSRs via Microsoft Certificate Authority through certsrv Web Enrollment. Supports client certificate (mTLS), Kerberos, and Basic Auth over HTTPS. Dynamic template loading, permission detection, pending approval tracking with auto-import
- **Re-key from CSR**: Create new CSR/certificate from an existing CSR whose private key was lost, preserving subject and SAN fields with a fresh key pair
- **Update Channel Selector**: Replace checkboxes with a channel selector (Stable / Pre-release / Development) in Settings, with warning banner for unstable channels
- **Compliance Grade Sorting**: Sort certificates by compliance grade, configurable date format with time display
- **Precompiled Wheels**: DEB/RPM packages include precompiled Python wheels for x86_64 and aarch64, eliminating compilation at install time (no compiler or dev headers needed)

### Fixed
- **SCEP pytz Removal**: Replace deprecated `pytz.UTC` with stdlib `timezone.utc` in SCEP CertRep signing (fixes #38)
- **MS CA Foreign Key**: Fix `msca_requests.csr_id` FK referencing non-existent `csrs` table → `certificates`
- **Docker Path Alignment**: Align Docker container paths with DEB/RPM layout (`/app/` → `/opt/ucm/`), backward-compatible data migration for existing users
- **OCI/Incus Container Startup**: Fix gunicorn crash in non-Docker OCI containers (Incus/LXD) by checking `UCM_DOCKER` env var alongside `/.dockerenv` (fixes #36)
- **Update Cache Invalidation**: Force-refresh update cache when switching channels or clicking "Check Now"
- **Package Dependency Resolution**: DEB: always run `apt-get -f install` after dpkg; RPM: use dnf/yum for automatic dependency resolution
- **CI Build Dependencies**: Add `libkrb5-dev` for requests-kerberos/gssapi compilation in CI builds
- **Prerelease Filter**: Accept all non-dev prerelease formats (not just alpha/beta/rc)
- **Docker Migration Glob Safety**: Skip glob loops on empty directories in entrypoint
- **Code Review Fixes**: Security hardening for re-key feature (input validation, error handling)

### Changed
- **Minimum Python 3.12**: Drop Ubuntu 22.04 support, require Python 3.12+ (Ubuntu 24.04+)
- **No compiler required**: `libkrb5-dev` removed from runtime dependencies, only `libkrb5-3` needed

---

## [2.69] - 2026-03-10

### Added
- **Executive PDF Report**: New downloadable PDF with cover page, executive summary, risk assessment, certificate inventory, compliance status, lifecycle analysis, CA infrastructure, and recommendations (~1200 lines, fpdf2/matplotlib)
- **Full Report Scheduler**: 6 schedulable report types (expiring certs, revoked certs, CA hierarchy, audit summary, compliance status, certificate inventory) with configurable frequency, time, day, format (CSV/JSON/PDF), and email recipients
- **Reports Page Redesign**: List-based layout matching Dashboard/Certificates style with stat cards, inline schedule status, and mobile-responsive actions

### Fixed
- **Input Validation & Security Hardening**: Email regex validation, report type allowlist, time format validation, day range checks, max 50 recipients, file handle leak fix, info disclosure removal
- **EmailService Signature**: Fixed parameter mismatch (`to`→`recipients`, `body`→`body_html`) that prevented scheduled emails from sending
- **Accessibility**: Added `type="button"` to 18 native buttons, `aria-label` to 9 icon-only buttons across ResponsiveLayout and AppShell
- **i18n Completeness**: Replaced 7 hardcoded English strings with translation calls, added 8 new keys to all 9 locales
- **Performance**: Memoized `filteredMobileGroups` in AppShell, fixed N+1 query in CA hierarchy report (batch GROUP BY), replaced in-memory audit log aggregation with DB-level GROUP BY queries

---

## [2.68] - 2026-03-10

### Fixed
- **ACME Wildcard CSR Mismatch**: Wildcard certificate finalization failed with "CSR does not specify same identifiers as Order" because CN used stripped base domain instead of exact wildcard domain (fixes #34)
- **ACME Certificate Import**: Let's Encrypt certificates imported with missing metadata (no issuer, SANs, key algorithm, signature algorithm). Now delegates to CertificateService for proper chain splitting, base64 encoding, and full field extraction (fixes #35)
- **Infinite API Loop on User Click**: Clicking a user in management page triggered endless /certificates requests due to unstable useEffect dependencies; fixed with useRef guard
- **mTLS Certificate Hover Disappear**: Certificate item disappeared on hover due to native title tooltip; replaced with aria-label
- **mTLS Generate Missing Name**: API response for mTLS certificate generation was missing the `name` field
- **Reports Grid Spacing**: Report cards grid had no margin spacing; wrapped in space-y-4

---

## [2.67] - 2026-03-10

### Fixed
- **SSO CA Bundle Round-Trip Bug**: CA certificate PEM content was returned as boolean in API responses, causing PEM to be destroyed on re-save (fixes #33 follow-up)
- API now returns actual PEM content for ca_bundle fields instead of boolean presence indicator
- Update endpoint rejects non-string ca_bundle values to prevent data corruption

---

## [2.66] - 2026-03-09

### Added
- **SSO SSL Verification Controls**: Per-protocol SSL toggle and custom CA certificate (PEM) for OAuth2, SAML, and LDAP providers (fixes #33)
- Users with private/self-signed CA certificates can now connect to OIDC, SAML, and LDAP identity providers
- Custom CA bundle stored as PEM text in database: no filesystem dependency
- SSL warning banner when verification is disabled
- 4 new i18n keys across all 9 locales

### Security
- **SAML Silent Fallback Removed**: SAML metadata fetch no longer silently falls back to `verify=False` (MITM risk)

### Fixed
- All 5 outbound HTTPS requests in SSO module now respect SSL verification settings (3 OAuth2, 1 SAML, 3 LDAP)

---

## [2.65] - 2026-03-09

### Security
- **Unbounded Compliance Query**: `/api/v2/certificates/compliance` now processes certificates in batches of 200 instead of loading all into memory (DoS prevention)
- **LIKE Wildcard Injection**: Certificate search now escapes `%` and `_` wildcards in LIKE queries
- **HTML Injection in Emails**: Discovery notification emails now HTML-escape profile names
- **per_page Cap**: List certificates endpoint now caps `per_page` at 100

### Fixed
- **OCSP Stats Logging**: OCSP stats endpoint now logs query failures instead of silently swallowing errors
- **Compliance Breakdown Null Safety**: Certificate detail compliance breakdown handles malformed data gracefully
- **Unused Variable Cleanup**: Removed unused result variable in OCSP toggle handler

---

## [2.64] - 2026-03-08

### Added
- **Certificate Compliance Scoring**: A+ to F grading system based on key strength, signature algorithm, validity status, SAN presence, and certificate lifetime; grade badge in table and full breakdown in detail view
- **Discovery Expiry Notifications**: `notify_on_expiry` alerts count expiring certificates (≤30 days) after each scan and include them in email notifications
- **Notification Event Toggles**: Three per-profile toggles (new, changed, expiring) in discovery profile form, visible when schedule is enabled
- **Markdown Release Notes**: Update checker renders release notes as styled markdown using react-markdown
- **OCSP Per-CA Toggle**: CRL/OCSP page now has separate CRL and OCSP toggle switches per CA
- **Compliance Stats API**: `/api/v2/certificates/compliance` returns aggregate grade distribution

### Fixed
- **OCSP Dashboard Status**: Dashboard OCSP badge was always gray; `/ocsp/status` endpoint was hardcoded to `enabled: true` without checking DB: now queries actual `ocsp_enabled` flags
- **OCSP Detail Panel**: Detail panel showed global OCSP status instead of selected CA's `ocsp_enabled` state
- **OCSP Stats**: `/ocsp/stats` now returns real response counts from `ocsp_responses` table instead of hardcoded zeros

---

## [2.63] - 2026-03-08

### Added
- **Auto-SAN from CN**: Common Name is automatically included as SAN (DNS for server/combined, Email for email/combined certs) with visual indicator in the form
- **Wildcard base domain suggestion**: When CN is `*.example.com`, suggests adding `example.com` as additional SAN since wildcards don't cover the bare domain
- **Subject email auto-SAN**: Subject DN email field automatically included as Email SAN for email/combined certificates
- Backend auto-includes CN and subject email as SANs during certificate generation

---

## [2.62] - 2026-03-06

### Fixed
- **ACME Challenges Endpoint**: Fixed crash on `/api/v2/acme/accounts/{id}/challenges` caused by accessing non-existent `identifier_value` attribute; now correctly parses JSON `identifier` field

---

## [2.61] - 2026-03-06

### Fixed
- **Dashboard ACME Widget**: Fixed crash when ACME account contact is an array (`.replace()` TypeError)

### Improved
- **OCSP RFC 6960 Compliance**: Unknown certificate serials now return proper `UNKNOWN` status in a signed OCSP response instead of `UNAUTHORIZED` error; deduplicated GET/POST handlers; added `Cache-Control` and `Expires` headers
- **CRL/CDP RFC 5280 Compliance**: CDP endpoint now serves CRLs from database (auto-generates if missing) instead of filesystem; logs warning when serial numbers exceed 159 bits
- **SCEP RFC 8894 Compliance**: Error responses now include `failInfo` attribute; encryption upgraded from DES-CBC to AES-256-CBC (matching advertised capabilities); `GetCACert` returns PKCS#7 chain for intermediate CAs; replaced debug prints with proper logging
- **EST RFC 7030 Compliance**: `/simplereenroll` now requires mTLS only (no longer accepts Basic auth); `/serverkeygen` encrypts private key with client password when available

---

## [2.60] - 2026-03-06

### Fixed
- **ACME Finalize Response**: Certificate URL was missing from finalize order response, causing GitLab and other ACME clients to fail with "No certificate_url to collect the order"

### Improved
- **ACME RFC 8555 Compliance**: Comprehensive audit and fixes for full RFC compliance:
  - Error responses now use `application/problem+json` with `status` field (RFC 7807)
  - EC signature verification converts raw R||S to DER format (RFC 7518 §3.4): fixes EC key clients
  - Challenge lookup uses proper URL suffix/ID matching instead of unreliable LIKE query
  - JWS signature verification enforced on finalize, order, authz, and cert endpoints
  - POST-as-GET pattern implemented on all resource endpoints (RFC 8555 §6.3)
  - `Retry-After` header on pending/processing order responses
- **ACME New Endpoints**: Added `revokeCert` (RFC 8555 §7.6) and `keyChange` (RFC 8555 §7.3.5) endpoints
- **ACME Account Management**: Support for `onlyReturnExisting` account lookup, contact updates, and account deactivation

---

## [2.59] - 2026-03-06

### Fixed
- **Audit Log Binding Error**: Fixed `sqlite3.InterfaceError` when signing CSRs; dict was passed as positional arg to audit logger instead of string
- **Missing i18n Keys**: Added 12 missing translation keys across all 9 locales (`common.deleted`, `common.dismiss`, `common.exportFailed`, `common.generating`, `common.createdBy`, `acme.renew`, `certificates.cnRequired`, `certificates.localityPlaceholder`, `certificates.statePlaceholder`, `csrs.generateFailed`, `operations.selectCA`, `userCertificates.exportError`)

### Improved
- Added safety guard in `AuditService.log_action()` to auto-serialize dict/non-string values, preventing future binding errors

---

## [2.58] - 2026-03-06

### Fixed
- **SAML IdP Certificate**: Fixed SAML certificate field showing "True" instead of PEM content; `to_dict()` was converting public cert to boolean
- **ACME Account Orders/Challenges**: Fixed queries using integer PK instead of string `account_id` FK, causing orders and challenges to never display
- **ACME Account Email Dedup**: Added email uniqueness check on UI account creation to prevent duplicate accounts
- **ACME Dashboard Widget**: Fixed `mailto:` prefix showing in account emails on dashboard
- **ACME History Environment**: Local ACME certificates now show "Local ACME" badge instead of incorrect "Staging"
- **ACME Domain Form CA Select**: Fixed Radix Select value type mismatch (integer vs string) causing selected CA to not display
- **ACME History Tab Placement**: Moved History tab to its own group since it contains both Local ACME and Let's Encrypt certificates

---

## [2.57] - 2026-03-05

### Fixed
- **CSR SAN Prefix Duplication**: Fixed generated CSRs embedding `DNS:` prefix in SAN values (e.g., `DNS:DNS:example.com`) when frontend sends typed SANs (#31)
- **CSR Key Upload Flash Error**: Fixed brief "Something went wrong" error during private key upload by reordering data refresh (#31)

### Documentation
- Updated UPGRADE.md with version-specific notes for v2.49–v2.56
- Updated USER_GUIDE with Discovery, EST, and Certificate Tools sections
- Updated ADMIN_GUIDE with SSO configuration, EST, and Discovery admin sections
- Updated SECURITY.md with v2.52+ security features (SSRF, WebAuthn, SSO audit)

---

## [2.56] - 2026-03-05

### Fixed
- **ACME/CSR Certificate Compatibility**: Certificates signed from CSRs (ACME, SCEP) now include Extended Key Usage (`serverAuth`) and populate CN from SAN when subject is empty, fixing Edge/Chrome rejection while Firefox accepted them

---

## [2.55] - 2026-03-05

### Fixed
- **Certificate DN Formatting**: Subject and issuer fields now use RFC 4514 abbreviations (CN, C, ST, O, L) instead of verbose Python OID names (commonName, countryName, etc.)
- **ACME Order Status Transitions**: Failed verifications reset to "pending" (retry allowed); successful verifications immediately poll Let's Encrypt for actual status (#29)
- **Auto-fix Migration**: New migration automatically corrects existing certificates with verbose DN format on upgrade

---

## [2.54] - 2026-03-05

### Fixed
- **ACME Client Orders Visibility**: Orders are now displayed in the Let's Encrypt tab with status, actions (verify, finalize, download, renew, delete), and error messages (#29)

---

## [2.53] - 2026-03-05

### Added
- **Intermediate CA Signing**: CSR signing now supports "Intermediate CA" certificate type with `BasicConstraints(CA:TRUE, pathlen:0)` and keyCertSign/crlSign key usage
- **DNS Challenge Warnings**: ACME certificate requests now surface DNS challenge setup failures as user-visible warnings instead of silently failing

### Fixed
- **ACME Account Creation**: Generate JWK key pair (RSA/EC) when creating accounts; previously failed with NOT NULL constraint on `jwk` field (#28)
- **ACME Order Status**: Orders no longer get stuck in "pending" when DNS challenge setup fails (#29)
- **DNS Provider Test Feedback**: Test button now correctly shows success/failure result to user (#30)
- **SSL Checker Local Networks**: Allow checking certificates on private/local networks (192.168.x, 10.x, loopback): essential for self-hosted PKI
- **HTTPS Certificate Apply**: Show restart overlay when applying a new HTTPS certificate in Settings
- **IPv6 Resolution**: SSL checker uses `getaddrinfo` instead of `gethostbyname` for proper IPv6 support

### Changed
- Removed hardcoded version references from docker-compose files

---

## [2.52] - 2025-07-14

### Added
- **Certificate Discovery**: Network scanner to find TLS certificates on hosts, IPs, and CIDR subnets
- **Quick Scan**: Instant scan without saving a profile; enter targets and ports inline
- **Scan Profiles**: Save and manage reusable scan configurations with targets, ports, worker count
- **Discovered Certificates Inventory**: Track all found certs with managed/unmanaged/error/expired/expiring status
- **Scan History**: Browse past scan runs with duration, found/new/changed/error counts
- **CSV & JSON Export**: Export discovered certificates with all metadata
- **SNI Probing**: Multi-hostname TLS handshake (PTR, target, bare IP) for maximum coverage
- **SAN Extraction**: Extracts all Subject Alternative Names from discovered certificates
- **Bulk DNS Resolution**: Parallel PTR lookups for IP-based targets
- **WebSocket Progress**: Real-time scan progress updates in the UI
- **Split-View Layout**: Table + detail panel for discovered certs, profiles, and scan history
- **Clickable Stats**: Click stat cards to filter the table by status
- **Error Visibility**: Scan errors shown in results with troubleshooting hints
- **In-App Help**: Expanded help panel with scan profiles, filters, errors, export, and security docs
- **Wiki Documentation**: Certificate Discovery page and updated Security page

### Security
- **SSRF Protection**: Blocks scanning of loopback, link-local, multicast, and reserved IPs
- **DNS Rebinding Protection**: PTR hostname validated with forward DNS resolution
- **2FA Brute-Force Protection**: 5 attempt limit with 15-minute lockout for TOTP verification
- **WebAuthn Brute-Force Protection**: Same lockout pattern for FIDO2/WebAuthn verification
- **User Enumeration Prevention**: Generic error messages for WebAuthn credential lookup
- **SSO Audit Logging**: OAuth2/SAML login success/failure events logged to audit trail
- **LDAP Audit Logging**: LDAP authentication attempts logged with success/failure
- **LDAP Password Encryption**: LDAP bind passwords encrypted at rest using master key
- **mTLS Trusted Proxies**: `UCM_TRUSTED_PROXIES` env var limits proxy client cert injection
- **SSO Rate Limiting**: OAuth2 callback and LDAP login endpoints rate-limited
- **Discovery Input Validation**: Target format regex, port range validation, field length limits
- **API Error Sanitization**: ~150 error responses no longer expose internal details

---

## [2.51] - 2026-02-28

### Added
- **EST management page**: full EST (RFC 7030) configuration UI with config, stats, and endpoint info tabs; backend management API (`/api/v2/est/config`, `/stats`)
- **Certificate unhold**: `POST /certificates/<id>/unhold` endpoint to remove certificateHold status; frontend button in detail panel with confirmation dialog
- **Enriched system-status**: dashboard now shows 8 service badges: ACME, SCEP, EST, OCSP, CRL, Auto-Renewal (with pending count), SMTP, Webhooks
- **WebSocket real-time updates**: wired all backend emitters (certificate CRUD, CA, user, settings, audit) to push live updates to dashboard and tables
- **Accordion sidebar navigation**: collapsible section groups with smooth animations, polished styling (200px width), mobile bottom sheet
- **In-app help updates**: documentation for EST, certificate unhold, CSR generate, enriched system-status
- **CSR generation form**: generate CSR directly from the UI with full DN fields and key options
- **Enhanced certificate issuance form**: full options including key usage, extended key usage, SANs, and validity

### Changed
- **Global UI density harmonization**: unified component scale (~34px height): Input, Select, Textarea, SearchBar, Button all aligned; Card padding compacted; table rows tightened (13px font, reduced padding); icon frames 28→24px in tables
- **Settings sidebar**: harmonized with main nav (200px, 13px text, accent bar active state)
- **Dashboard chart curves**: switched from monotone to basis (B-spline) interpolation for smooth rounded lines
- **Sidebar navigation**: mega-menu flyout with hover groups, then refined to accordion pattern with persistent expand/collapse state

### Fixed
- **OCSP null cert crash**: use `add_response_by_hash` when certificate `.crt` data is missing instead of crashing
- **OCSP HSM signing**: added `_HsmPrivateKeyWrapper` to delegate OCSP response signing to HSM providers
- **Dashboard expired count**: backend now returns actual expired certificate count; `expiring_soon` excludes already-expired certs
- **System Health widget spacing**: fixed padding between header and content (desktop + mobile)
- **Flyout menu overlap**: prevented menu superposition on fast hover transitions with debounce
- **Post-install experience**: improved DEB/RPM post-install scripts with FQDN alternatives and correct API URLs
- **Orphan cleanup**: removed obsolete files and unused components

---

## [2.50] - 2026-02-22

### Added
- **Login architecture redesign**: complete rewrite of the authentication flow with state machine (init → username → auth → 2fa/ldap), automatic method detection, and zero-interaction mTLS auto-login
- **mTLS auto-login**: client certificate authentication now happens entirely in the TLS handshake via middleware; no explicit POST required, browser cert → session → auto-redirect to dashboard
- **AuthContext session check on all routes**: removed the `/login` skip guard; `checkSession()` now always calls `/auth/verify` on mount, enabling mTLS auto-login discovery
- **`sessionChecked` state**: new boolean in AuthContext exposed to components, prevents flash of login form during session verification
- **Enhanced `/auth/methods` endpoint**: returns `mtls_status` (auto_logged_in/present_not_enrolled/not_present), `mtls_user`, and `sso_providers` in a single call

### Changed
- **mTLS middleware**: clean rewrite with `_extract_certificate()` helper (DRY), `g.mtls_cert_info` for cross-endpoint reuse, proper stale session handling
- **LoginPage**: removed cascade login logic; each auth method is standalone with proper state transitions; WebAuthn auto-prompts after username entry if keys detected
- **App.jsx `/login` route**: shows `PageLoader` while session is being checked, then redirects if already authenticated

### Fixed
- **mTLS peercert injection**: custom Gunicorn worker (`MTLSWebSocketHandler`) extracts peercert DER bytes into WSGI environ
- **OpenSSL 3.x CA names**: ctypes hack in `gunicorn_config.py` to send client CA names in CertificateRequest
- **Timezone-aware datetime comparison**: fixed crash in `mtls_auth_service.py` when comparing naive vs aware datetimes
- **Serial number format mismatch**: normalized hex/decimal serial matching in `mtls_auth_service.py`
- **Scheduler SSL errors at startup**: added 30s grace period before first scheduled task execution
- **Stale sessions blocking mTLS**: middleware now validates existing sessions before skipping certificate processing
- **`checkSession()` false positive**: now properly checks `userData.authenticated` before setting `isAuthenticated=true`

---

## [2.49] - 2026-02-22

### Fixed
- **mTLS login endpoint**: `login_mtls()` was missing its `@bp.route` decorator, causing 404 on client certificate login
- **ACME account creation**: added missing `POST /acme/accounts` route; "Create Account" button was returning 404
- **ACME account deactivation**: added missing `POST /acme/accounts/<id>/deactivate` route
- **CRL generate**: `crlService.generate()` now calls the correct `/crl/<caId>/regenerate` backend endpoint

### Changed
- **CHANGELOG**: complete rewrite with accurate entries for all versions from 2.1.1 through 2.48 (extracted from git log)

---

## [2.48] - 2026-02-22

> Version jump from 2.1.6 to 2.48: UCM migrated from Semantic Versioning to Major.Build format.

### Added
- **Comprehensive backend test suite**: 1364 tests covering all 347 API routes (~95% route coverage)
- **mTLS client certificate management**: full lifecycle (list, export, revoke, delete) via `/api/v2/user-certificates` API (6 endpoints), User Certificates page, mTLS enrollment modal, PKCS12 export, dynamic Gunicorn mTLS config, admin per-user mTLS management
- **TOTP 2FA login flow**: complete two-factor authentication with QR code setup and verification at login
- **Experimental badges**: visual indicators for untested features (mTLS, HSM, SSO) in Settings and Account pages
- **ucm-watcher system**: systemd path-based service management replacing direct systemctl calls; handles restart requests and package updates via signal files
- **Auto-update mechanism**: backend checks GitHub releases API, downloads packages, triggers ucm-watcher for installation
- **Pre-commit checks**: i18n sync, frontend tests (450), backend tests (1364), icon validation: all run before every commit

### Changed
- **Versioning scheme**: migrated from Semantic Versioning (2.1.x) to Major.Build (2.48) for simpler release tracking
- **Single VERSION file**: removed `backend/VERSION` duplicate; repo root `VERSION` is sole source of truth
- **Service restart**: centralized via signal files (`/opt/ucm/data/.restart_requested`) instead of direct systemctl calls
- **Branch rename**: development branch renamed from `2.1.0-dev`/`2.2.0-dev` to `dev`
- **RPM packaging**: systemd units renamed from `ucm-updater` to `ucm-watcher` for consistency with DEB
- **Centralized `buildQueryString` utility**: all 10 frontend services now use `buildQueryString()` from `apiClient.js`
- **Tailwind opacity removal**: replaced `bg-x/40` patterns with `color-mix` CSS utilities

### Fixed
- **RPM build failure**: spec referenced non-existent `ucm-updater.path`/`ucm-updater.service` files
- **RPM changelog dates**: fixed incorrect weekday names causing bogus date warnings
- **CA tree depth**: recursive rendering for unlimited depth hierarchies
- **DN parsing**: support both short (`CN=`) and long (`commonName=`) field formats
- **Password change modal**: close button (X) now properly closes the modal
- **2FA enable endpoint**: fixed 500 error on `/api/v2/account/2fa/enable`
- **PEM export**: use real newlines in PEM concatenation
- **Export blob handling**: pages now correctly handle `apiClient` return value (data directly, not `{ data }` wrapper)
- **`groups.service.js` params bug**: was passing `{ params }` to `apiClient.get()` which silently ignored query parameters

### Security
- **1364 backend security tests**: all authentication, authorization, and RBAC endpoints tested
- **Rate limiting verified**: brute-force protection on all auth endpoints confirmed via tests
- **CSRF enforcement**: all state-changing endpoints verified to require CSRF tokens

---

## [2.1.6] - 2026-02-21

Versioning cleanup release, no code changes.

---

## [2.1.5] - 2026-02-21

### Fixed
- **SAN parsing**: parse SAN string into typed arrays (DNS, IP, Email, URI) for proper display and editing

---

## [2.1.4] - 2026-02-21

### Fixed
- **Encrypted key password**: password field now shown in SmartImport for encrypted private keys
- **Mobile navigation i18n**: use short translation keys for nav items on mobile
- **Missing mobile icons**: added Gavel, Stamp, ChartBar icons to AppShell mobile nav

---

## [2.1.3] - 2026-02-21

### Fixed
- **ECDSA key sizes**: correct key size options (256, 384, 521) and backend mapping (fixes #22)

---

## [2.1.2] - 2026-02-21

### Fixed
- **Sub CA creation**: fixed parent CA being ignored + DN fields lost + error detail leak + import crash

### Security
- **Flask 3.1.2 → 3.1.3**: CVE-2026-27205

---

## [2.1.1] - 2026-02-20

### Fixed
- **DB version sync**: `app.version` in database now synced from VERSION file on startup
- **OPNsense import**: fixed double JSON.stringify on API client POST, added type validation for nested JSON fields
- **DNS provider status**: fixed `status` kwarg in DNS provider endpoints
- **Screenshots**: replaced with correct dark theme 1920×1080 screenshots

### Changed
- Consolidated changelog: merged all 2.1.0 pre-release entries into single entry
- CI: exclude `rc` tags from Docker `latest` tag
- CI: auto-push DOCKERHUB_README.md to Docker Hub on release

---

## [2.1.0] - 2026-02-19

### Added
- **SSO authentication**: LDAP/Active Directory, OAuth2 (Google, GitHub, Azure AD), SAML 2.0 with group-to-role mapping
- **Governance module**: certificate policies, approval workflows, scheduled reports
- **Auditor role**: new system role with read-only access to all operational data except settings and user management
- **4-role RBAC**: Administrator, Operator, Auditor, Viewer with granular permissions + custom roles
- **ACME DNS providers**: 48 providers with card grid selector and official SVG logos
- **Floating detail windows**: click any table row to open draggable, resizable detail panel with actions (export, renew, revoke, delete)
- **Email template editor**: split-pane HTML source + live preview with 6 template variables
- **Certificate expiry alerts**: configurable thresholds, recipients, check-now button
- **SoftHSM integration**: automatic SoftHSM2 setup across DEB, RPM, and Docker with PKCS#11 key generation
- **AKI/SKI chain matching**: cryptographic chain relationships instead of fragile DN-based matching
- **Chain repair scheduler**: hourly background task to backfill SKI/AKI, re-chain orphans, deduplicate CAs
- **Backup v2.0**: complete backup/restore of all database tables (was only 5, now covers groups, RBAC, templates, trust store, SSO, HSM, API keys, SMTP, policies, etc.)
- **File regeneration**: startup service regenerates missing certificate/key files from database
- **Human-readable filenames**: `{cn-slug}-{refid}.ext` instead of UUID-only
- **Dashboard charts**: day selector, expired series, optimized queries, donut chart with gradients
- **SSO settings UI**: collapsible sections, LDAP test connection/mapping, OAuth2 provider presets, SAML metadata auto-fetch
- **Login page SSO buttons**: SSO authentication buttons before local auth form
- **Login method persistence**: remembers username + auth method across sessions
- **ESLint + Ruff linters**: catches stale closures, undefined variables, hook violations, import errors
- **SAML SP certificate selector**: choose which certificate to include in SP metadata
- **LDAP directory presets**: OpenLDAP, Active Directory, Custom templates
- **Template duplication**: clone endpoint: POST /templates/{id}/duplicate
- **Unified export actions**: reusable ExportActions component with inline P12 password field
- **Trust store chain validation**: visual chain status with export bundle
- **Service reconnection**: 30s countdown with health + WebSocket readiness check
- **Settings about**: version, system info, uptime, memory, links to docs
- **Webhooks**: management tab in Settings for webhook CRUD, test, and event filtering
- **Searchable Select** component
- **Complete i18n**: 2273+ keys across all 9 languages (EN, FR, DE, ES, IT, PT, UK, ZH, JA)

### Changed
- Renamed RBAC system role "User" → "Viewer" with restricted permissions
- Simplified themes to 3 families: Gray, Purple Night, Orange Sunset (× Light/Dark)
- Consolidated API routes: removed `features/` module; all routes under `api/v2/`
- No more Pro/Community distinction: all features are core
- SSO service layer extracted to `sso.service.js`
- Tables use proportional column sizing, actions moved to detail windows
- Mobile navbar with user dropdown, compact 5-column nav grid
- WebSocket/CORS auto-detect short hostname and dynamic port
- Default password is always `changeme123` (not random)
- Removed unnecessary gcc/build-essential from DEB/RPM dependencies

### Fixed
- **LDAP group filter malformed** when user DN contains special characters (`escape_filter_chars`)
- **17 bugs found by linters**: undefined variables, missing imports, conditional hooks across 6 files
- **CSRF token not stored** on multi-method login: caused 403 on POST/PUT/DELETE
- **Select dropdown hidden behind modals**: Radix portal z-index fix
- **SAML SP metadata schema-invalid**: now uses python3-saml builder
- **CORS origin rejection** breaking WebSocket on Docker and fresh installs
- **Dashboard charts**: width/height(-1) errors, gradient IDs, react-grid-layout API
- **6 broken API endpoints**: schema mismatches between models and database
- **z-index conflicts** between confirm dialogs, toasts, and floating windows
- **CSR download**: endpoint mismatch (`/download` → `/export`)
- **PFX/P12 export**: missing password prompt in floating detail windows
- **Auto-update DEB postinst**: updater systemd units were never enabled
- Fixed force_password_change not set on fresh admin creation
- Fixed infinite loop in reports from canWrite in useCallback deps
- Removed 23 console.error statements from production code

### Security
- **JWT removal**: session cookies + API keys only (reduces attack surface)
- **cryptography** upgraded from 46.0.3 to 46.0.5 (CVE-2026-26007)
- SSO rate limiting on LDAP login attempts with account lockout
- CSRF token validation on all SSO endpoints
- RBAC permission enforcement across all frontend pages and floating windows
- SQL injection fixes and debug leak prevention
- Referrer-Policy security header added
- Role validation against allowed roles list
- Internal error details no longer leaked to API clients
- 28 new SSO security tests

---

## [2.0.7] - 2026-02-13

### Fixed
- **Packaging**: ensure scripts are executable after global `chmod 644`
- **Auto-update**: replace shell command injection with systemd trigger
- **Packaging**: restart service on upgrade instead of start

---

## [2.0.6] - 2026-02-12

### Fixed
- **OPNsense import**: import button not showing after connection test

### Security
- **cryptography** upgraded from 46.0.3 to 46.0.5 (CVE-2026-26007)

---

## [2.0.4] - 2026-02-11

### Fixed
- **Certificate issue form**: broken Select options and field names
- **SSL/gevent**: early gevent monkey-patch for Python 3.13 recursion bug, safe_requests in OPNsense import
- **Docker**: fix data directory names and migration, use `.env.docker.example`
- **VERSION**: centralize VERSION file as single source of truth

---

## [2.0.1] - 2026-02-08

### Fixed
- **HTTPS cert paths**: use `DATA_DIR` dynamically instead of hardcoded paths
- **Docker**: WebSocket `worker_class` (geventwebsocket), HTTPS cert restart uses `SIGTERM`
- **Service restart**: reliable restart via sudoers for HTTPS cert apply
- **WebSocket**: connect handler accepts auth parameter
- **Version**: single source of truth from `frontend/package.json`

---

## [2.0.0] - 2026-02-07

### Security Enhancements (from beta2)

- **Password Show/Hide Toggle** - All password fields now have visibility toggle
- **Password Strength Indicator** - Visual strength meter with 5 levels (Weak → Strong)
- **Forgot Password Flow** - Email-based password reset with secure tokens
- **Force Password Change** - Admin can require password change on next login
- **Session Timeout Warning** - 5-minute warning before session expires with extend option

### Dashboard Improvements

- **Dynamic Version Display** - Shows current version
- **Update Available Indicator** - Visual notification when updates are available
- **Fixed Layout** - Proper padding and spacing in all dashboard widgets

### Bug Fixes

- Fixed dashboard scroll issues
- Fixed padding in System Health widget
- Fixed padding in Certificate Activity charts
- Restored hierarchical CA view

---

## [2.0.0-beta1] - 2026-02-06

### Complete UI Redesign

Major release with a completely new React 18 frontend replacing the legacy HTMX UI.

#### New Frontend Stack
- **React 18** with Vite for fast builds
- **Radix UI** for accessible components
- **Custom CSS** with theme variables
- **Split-View Layout** with responsive design

#### New Features
- **12 Theme Variants** - 6 color themes (Gray, Ocean, Purple, Forest, Sunset, Cyber) × Light/Dark modes
- **User Groups** - Organize users with permission-based groups
- **Certificate Templates** - Predefined certificate configurations
- **Smart Import** - Intelligent parser for certs, keys, CSRs
- **Certificate Tools** - SSL checker, CSR decoder, certificate decoder, key matcher, format converter
- **Command Palette** - Ctrl+K global search with quick actions
- **Trust Store** - Manage trusted CA certificates
- **ACME Management** - Account tracking, order history, challenge status
- **Audit Logs** - Full action logging with filtering, export, and integrity verification
- **Dashboard Charts** - Certificate trend (7 days), status distribution pie chart
- **Activity Feed** - Real-time recent actions display

#### UI Improvements
- **Responsive Design** - Mobile-first with adaptive layouts
- **Mobile Navigation** - Grid menu with swipe support
- **Keyboard Navigation** - Full keyboard accessibility
- **Real-time Updates** - WebSocket-based live refresh
- **Inter + JetBrains Mono** fonts
- **Contextual Help** - Help modals on every page

#### Backend Improvements
- **API v2** - RESTful JSON API under `/api/v2/`
- **Unified Paths** - Same structure for DEB/RPM/Docker (`/opt/ucm/`)
- **Auto-migration** - Seamless v1.8.x → v2.0.0 upgrade with backup
- **CRL Auto-regeneration** - Background scheduler for CRL refresh
- **Health Check API** - System monitoring endpoints
- **WebSocket Support** - Real-time event notifications

#### Deployment
- **Unified CI/CD** - Single workflow for DEB/RPM/Docker
- **Tested Packages** - DEB (Debian 12) and RPM (Fedora 43) verified
- **Python venv** - Isolated dependencies

---

## [1.8.3] - 2026-01-10

### Bug Fixes

#### Fixed
- **Nginx Dependency** - Nginx is now truly optional
- **Standalone Mode** - UCM runs without reverse proxy
- **Packaging** - Fixed GitHub Actions workflow

#### Documentation
- All guides updated to v1.8.3
- Clear deployment options documented

---

## [1.8.2] - 2026-01-10

### Improvements

- Export authentication for all formats (PEM, DER, PKCS#12)
- Visual theme previews with live preview grid
- Docker/Native path compatibility
- Global PKCS#12 export modal

---

## [1.8.0-beta] - 2026-01-09

### Major Features

- **mTLS Authentication** - Client certificate login
- **REST API v1** - Full API for automation
- **OPNsense Import** - Direct import from firewalls
- **Email Notifications** - Certificate expiry alerts

---

## [1.7.0] - 2026-01-08

### Features

- **ACME Server** - Let's Encrypt compatible
- **WebAuthn/FIDO2** - Hardware security key support
- **Collapsible Sidebar** - Improved navigation
- **Theme System** - 8 beautiful themes

---

## [1.6.0] - 2026-01-05

### UI Overhaul

- Complete Tailwind CSS removal
- Custom themed scrollbars
- CRL Information pages
- Full responsive design

---

## [1.0.0] - 2025-12-15

### Initial Release

- Certificate Authority management
- Certificate lifecycle (create, sign, revoke)
- SCEP server
- OCSP responder
- CRL/CDP distribution
- Web-based administration
