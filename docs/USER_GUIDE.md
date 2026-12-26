# UCM User Guide

A tour of the Ultimate Certificate Manager console: where each module lives and what it does. Each module has a built-in help page (the help button in the top bar, or `?` outside a text field) with the full detail of its fields.

---

## Getting Started

### First Login

1. Navigate to `https://your-server:8443`
2. Login as `admin` with the password you provided at installation, or the generated one (see [First access](installation/README.md#first-access))
3. Set a new password when asked: until then the server refuses every other request of that session, API included

### Navigation

A menu path in this guide such as **Modules** > **PKI** > **Templates** means: open the **Modules** menu in the top bar, pick the group, then the page. The top bar holds:

- the UCM logo, which goes back to the Dashboard
- **Overview**, **Certificates** and **Authorities**, always present, and **Activity** (the audit log) for accounts that may read it; a count on the Certificates link shows how many certificates are expiring or expired, and following the link dismisses it until the count changes
- up to three modules you pinned
- the **Modules** menu, which lists every module you may open in five groups: **PKI**, **SSH**, **Protocols**, **Governance** and **Administration**. Modules you have no right to are not shown. The pin button next to a module keeps it in the bar; a message says so when a fourth is refused
- search (`Ctrl K`), the language menu, the theme menu, the notification bell, the help button and your account menu (a card with your initials, name, role and login, your e-mail, sign-in method and its SSO or LDAP provider, two-factor authentication, inactivity lock and end of the session, then **My Account**, **Lock** (also `Alt Shift L` outside a text field: every tab locks, the lock screen says the session was locked; the server keeps the session locked, refusing it everything and reopening it neither for a client certificate nor for an SSO sign-in, until your account unlocks it with its password, then its second factor, or with its client certificate or passkey, all offered together on the lock screen; with a client certificate the lock protects only as well as the certificate itself, since the same certificate unlocks: keep it on a smart card with a PIN, or in a certificate store that asks before using it) and **Sign out**); one menu or panel of the bar is open at a time

The bell lists what needs your attention: critical items and pending approvals from the To handle queue (ACME failure, Approval pending, CRL due, CRL overdue, CRL refused, Manual renewal due, Automatic renewal blocked, CA expiring, Deployment left on the old certificate, HTTPS left on the old certificate, Trust store certificate expiring or expired), plus Backup failed, Restore failed, Session revoked and Sessions revoked from the audit log. Queue entries open the page of the item, audit entries open the audit log, and a queue entry without a path has no link; nothing is approved or retried from the bell itself. Mark an item, or all of them, as read.

A status bar shows the UCM version, whether the service is running and the live connection, links the approvals waiting for a decision when you may read them, and on an instance in HA mode names the node and whether it is the leader.

When the network is lost, or while a cluster maintenance holds the writes, a banner says so and the write buttons of every page, the details and the dialogs are disabled until it ends; reading goes on.

On a page, the **list** holds the items and the **details** show the selected item, beside the list on wide screens and over the page on narrower ones.

### Dashboard

Open **Overview** in the top bar. On an instance without any certificate, an administrator first sees three steps: a root CA, an issuing CA, then a protocol (ACME, SCEP or EST), each leading to its screen (the first two open **Set up a PKI**); **Later** folds them into one line that keeps the progress. The overview then shows four figures (certificates, items to handle, certificates expiring within 30 days with those already expired, and the ACME, SCEP and EST failures of the current UTC day) with, under them, the pending signing requests, revoked certificates and SSH certificates, each opening its list; then ten cards, each loading on its own: **To handle**, **Automation health**, **Issuances by source**, **Expiry horizon**, **Compliance**, **Revocation coverage**, **Hierarchy**, **Latest operations**, **Authorities and HSM** and **Revocations per day**. The header offers **Issue** to who may issue certificates.

- The **Operator** and **Manager** presets of the header choose which cards are shown; **Cards** opens a dialog to tick the cards, move them up and down or apply a preset (**All cards** shows them all in the initial order). The menu of a card hides it or opens the same dialog. The layout follows your account. The **To handle** figure, or a link of another card, shows the To handle card again if you had hidden it; the failures figure does the same with **Automation health**, one row per protocol. A type asked for that has no row keeps its chip, at 0, and says so, with **See the whole queue**.
- **To handle** lists the interventions by urgency, critical first, six of them, and a button under them shows the rest. Each row gives the name, its type and the cause, then a short delay with the exact date. A button acts where UCM can: **Renew** for a manual renewal, **Retry** for a renewal the ACME client failed, **Publish now** for a CRL due or missing, each with the matching write permission, and the name then opens the object; any other row has **Review**, **View the CA** or **Open**, which opens the object it names: the approval, the SCEP or key recovery request, the ACME order, the CA or its CRL; if someone handled it meanwhile, a message says so. A failed Retry or publication leaves a message with **Retry** to start it again. The chips filter by type, and what needs no action today is counted on a line of its own that **Show** unfolds.
- With the right to read the trust store, **To handle** also lists the trust store certificates that expire within 90 days (warning) and those already expired, however long ago (critical); each opens its detail in the Trust Store page.
- **Automation health** shows, per protocol (ACME, SCEP, EST), the last operation, the successes and failures of today and of the period, and a curve per day; the ACME rate opens To handle on its ACME rows, and a day with ACME failures opens the Audit Logs on that day's failed ACME operations. Then come the TSA signer and the scheduler. The TSA line appears while the TSA is enabled; until a signer is set up it reads "Not configured", without alert; while the CA certificate signs (**Require a dedicated TSA certificate** turned off, as an upgrade from 2.x keeps it for a TSA that signed with its CA) it is a warning, since those tokens do not satisfy RFC 3161; it turns red when the signer is expired, revoked, without its key or within 30 days of expiry. The Scheduler line turns red when a task failed or when its state is no longer published, even if the latest run was fine.
- The **Email**, **Webhooks** and **Auto-Renewal** lines of the health card appear only with the right to read settings. A setting that is not configured is shown as information; email that is configured but disabled or missing its port or From address, and webhooks with none active, show as alerts. These lines read the settings when the page opens, when you return to the tab or on a refresh.
- **Hierarchy** draws at most ten CAs, one column per root, the trees that issued most over 7 days first: a root with its offline mark, its CRL and its cross-signing, each CA under it with its CRL and OCSP state and its issuances over 7 days; each opens its page, and **Explore** opens the Certificate Authorities page.
- **Expiry horizon** lays out the expirations of the next 30 days, 90 days or year by UTC week, automatic and manual apart, over a calendar of days that marks the expiry of an authority or a signer; a day or a week shows its first certificates and opens the certificate list on exactly that interval. **Compliance** counts live certificates by key algorithm and five weaknesses, its counters opening the certificate list filtered to what they count.
- **Latest operations** lists the most recent operations with who did them and when, all of them, the PKI ones or the sign-ins and accounts; with the right to read the audit log, an operation opens the log searched on it.
- **Issuances by source** stacks the certificates issued and renewed per UTC day over 7, 30 or 90 days by source (ACME, SCEP, EST, WSTEP, import, manual); a day opens the certificate list on the certificates created that day.
- **Authorities and HSM** shows at most six tiles, the authorities in alert first, then the HSM modules with their keys, the authorities they serve and **Test**. **Revocation coverage** gives the share of active authorities with a current CRL and lists those to publish first, with **Publish**.
- Cards reload by themselves when certificates or CAs change, when the live link comes back and when you return to the tab. The refresh button of the header reloads them all at once. While the live link is down, cards reload once a minute.

### Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Ctrl/Cmd + K` | Open search: jump to a page or find a certificate |
| `?` | Open the help of the current page (outside a text field) |
| `Escape` | Close the open menu or the search |

In the **Modules** menu, the arrow keys, `Home` and `End` move between pages.

---

## PKI

### Certificates

Open **Certificates** in the top bar.

**Issuing.** Click **Issue**, fill in the common name, subject alternative names, issuing CA, template and validity, then confirm. Certificates can also be imported (PEM, DER or PKCS#12). A hybrid pair (a classical certificate and an ML-DSA one, RFC 9763) is issued from the same form. A validity has no ceiling of ten years: it lasts at least 60 seconds and ends before 31 December 9999. Under a CA without expiry, **Without expiry** issues a certificate whose expiry reads "No expiry" (notAfter 9999-12-31, RFC 5280); only its revocation ends it.

**Exporting.** Select a certificate and use **Export** in its details: PEM, DER, PKCS#12 or JKS. Set a password for PKCS#12.

**Copying a value.** The serial number in **Overview** and the fingerprints under **More details** sit in a chip with a copy button, a digest in equal lines as wide as its column allows; a URL (a CRL distribution point, an OCSP responder) shows its start and its end on one line, whole when clicked or hovered. The copy is always the whole value, as the API gives it.

**Key usage.** Under **Advanced**, **Key usage** requests the key usage bits of the certificate. None ticked, the template's apply, else those of the certificate type. Ticked bits win over the template's; bits the generated key cannot honour (keyEncipherment on an EC key) are removed at issuance and named in the result, and bits other than the template's are recorded as a change from it. keyCertSign and cRLSign, which belong to CAs, are never offered.

**Duplicating.** **Duplicate**, in the ⋯ menu of a certificate's details, opens the issue form prefilled from it: subject, subject alternative names, key type and size, validity, key usage, extended key usages, OCSP Must-Staple, the extensions UCM accepts in a request, and the CA and the template when you may still use them. Change what differs, then review and issue. A duplicate is a new issuance under today's rules: a new key is always generated; the key, serial number, key identifiers, authority information access, CRL distribution points, SCTs and signature algorithm are never copied, policies may refuse what the original had, and a notice above the form lists what was not carried over. A duplicate of one half of a hybrid pair is a single certificate, and a duplicate of a certificate enrolled through ACME, SCEP, EST or Windows enrollment is a manual issuance. **Duplicate** is offered to whoever may issue on at least one CA; a CA certificate is duplicated as a CA, from the Certificate Authorities page.

**Prefilling from a file.** **Prefill from a file**, at the top of the issue form, reads a certificate you choose or paste (PEM or DER) and fills the form as **Duplicate** does; nothing is stored. A .p12, .pfx or .key file is refused, a key in a PEM is never sent, and of a file holding several certificates only the first is read. A file carries no template; its issuing CA is chosen only when the file's authority key identifier is the subject key identifier of a CA you may issue from, otherwise the notice says so. A CA certificate is refused: it prefills **Create CA**.

**Making a template from a certificate.** **Create template from certificate**, in the same menu, opens the template editor filled from the certificate: O, OU, C, ST and L of its subject (the common name and email belong to each request), key usage, extended key usages, validity, the template type its usages match, the key type when templates support it, the certificate policies without qualifiers and, first, a CA/Browser Forum validation type OID (DV, OV, IV or EV) even when it carries the CA's CPS (anyPolicy is then left out, as a template refuses it beside that OID), qcStatements and the extensions UCM accepts. **Enforce the allowed SAN types** is on, for the name types the certificate has. Nothing is saved before **Create**; the name proposed is the common name followed by "template", numbered when taken. It needs the right to write templates.

**Renewing.** **Renew** replaces the certificate in place: same identifier, new serial and validity. A revoked certificate cannot be renewed, nor one whose private key the server does not hold (enrolled by a device, or imported without its key): renew it through its enrollment protocol, sign a new request or issue a new certificate.

**Revoking.** Select the certificate, click **Revoke** and choose a reason. The certificate appears in the CRL and answers OCSP as revoked. A certificate revoked with the reason Certificate Hold can be released with **Remove Hold**.

**Certificates of a CA held without its key.** UCM signs no CRL or OCSP answer for a CA imported without its key (a public CA), nor for a certificate linked to no CA: **Delete** removes a valid certificate of such a CA without revoking it, and says so. A revocation made there was never published: an administrator lifts it with **Lift revocation** in the certificate's actions, after a confirmation, recorded in the audit log, and the certificate stays valid when it is imported again. A revocation recorded by an earlier release asks to acknowledge that it may have been published. Under a CA whose key UCM holds, an offline CA or one with a delegated OCSP responder, a revocation is never lifted, except a hold with **Remove Hold**.

**Deploying to a server.** **Deploy to a server**, in the ⋯ menu of a certificate's details or beside **Attach target** in its **Deployment** section (administrators), links it to an SSH or HTTP target in four steps: the target, access (UCM's public key, the command that authorizes it and a connection test), the files, then the first delivery and whether automatic renewal will renew and redeploy it, with a box that turns that global setting on where it is off and would renew the certificate.

### Certificate Authorities

Open **Authorities** in the top bar.

**Creating a CA.** Click **Create CA**. The dialog chooses what to make: a self-signed root, an intermediate signed by a parent CA, or a CA signed by an external CA (CSR). Set the common name, organization, key type and validity. **Without expiry** makes a root, or an intermediate under a CA without expiry, whose notAfter is 9999-12-31; it is not offered in the CA/Browser Forum mode. RSA 4096 or ECDSA P-384 are sensible choices; ML-DSA keys are offered too. EdDSA (Ed25519, Ed448) suits only clients that verify it (OpenSSL, Go, Java 15 and later): web browsers, Windows (CryptoAPI/CNG) and SCEP clients reject what such a CA issues. **Import** brings in an existing CA certificate, with or without its private key.

**Setting up a PKI.** **Set up a PKI**, in the page head and on the empty page (the first-run card of the overview leads there too), builds a first hierarchy in one dialog of four steps. **Address**: the protocol address every CRL, OCSP and AIA pointer starts with; it must be plain HTTP and reachable by the clients, and it can be set there with `write:settings` and `admin:settings` (a global setting). **Root**: an existing root, or a new one from a name, organization, country, key type and validity in years, its CRL, OCSP and AIA pointers turned on. **Issuing CA**: the root is read again, then an existing issuing CA is reused or a new one created under it, and the first CRLs are produced with `write:crl`. **Check**: the pointers the issuing CA's certificate actually carries, and those of the certificates it will issue. The certificate of an intermediate CA copies its parent's CRL, OCSP and AIA pointers as they are when it is signed, and nothing adds them afterwards: a pointer turned on later on the parent only reaches a new intermediate. Each step saves when **Next** is pressed; closing keeps what was created and a reopening picks it up. An HSM key, a CA signed by an external CA or advanced settings go to **Create CA**. It needs `write:cas` and `read:settings`.

**Duplicating a CA.** **Duplicate**, under **Other actions** (⋯) in the panel of a CA, opens the creation dialog prefilled from it: type, parent CA (only while it can sign), the subject without its common name, key type and size (on the same HSM provider while it is connected), validity, path length, name constraints, the CA name in URLs, digest, RSA scheme, compliance profile, key usage, serverAuth, and the policy constraints, inhibitAnyPolicy and SIA addresses. The common name is left empty on purpose: RFC 5280 allows two CAs with the same name, but many clients then build the wrong chain, so enter a new one. A new key is always generated; the serial number, key identifiers, signature and dates are never copied. The CRL distribution point, OCSP, AIA, the CPS and the other settings of the CA details are not taken at creation: set them again on the new CA. A notice above the form lists what was not carried over. A revoked, expired or keyless CA can be duplicated too. It needs the right to create a CA (write:cas).

**Prefilling from a file.** **Prefill from a file**, at the top of the creation dialog, reads a CA certificate you choose or paste (PEM or DER) and fills the dialog as **Duplicate** does, the common name left empty; nothing is stored. A .p12, .pfx or .key file is refused, a key in a PEM is never sent, and of a file holding several certificates only the first is read. A file carries no compliance profile and no HSM key; the parent CA is chosen only when the file's authority key identifier is the subject key identifier of a CA you may read. A certificate that is not a CA's is refused: it prefills the issue form.

**Views.** The page opens on the trust hierarchy as a tree: each root with its sub-authorities, folded beyond the first level, each node with its state and the number of its certificates and sub-authorities; roots without a sub-authority take one line each, and those without a certificate either fold into one group once there are many. The tabs (All, Roots, Intermediates, Expired, and Offline, Revoked or Awaiting certificate when there are some) and the search field filter it, and two buttons switch to columns (one per level) or to a flat list. Select a CA, or press Enter on it in the tree, to see its details and issued certificates. The chain repair strip shows by itself when there is something to repair; otherwise the **Chain Repair** button opens it.

**Tags.** Each CA takes a free tag of at most 64 characters (a client, a site, production, test) that sorts CAs and certificates in lists. It grants and removes no right, and never enters a certificate, a CRL or an issuance decision. Set it in **Create CA**, with **Edit** beside the display name in the CA details, or in **Smart Import**, where one tag goes to every CA the import creates; a CA already here keeps its own. A CA without a tag takes that of its nearest tagged parent, marked **Inherited from a parent CA** in its details, and follows it when it changes. Two spellings that differ by case are one tag: a CA given a tag another CA already carries takes the spelling of that one. Once a CA carries one, the tree and the list show it, and a filter by tag appears here and on the Certificates page, with **No tag** for the rest. Duplicating a CA carries its own tag. Changing a tag needs `write:cas` and is audited with the old and the new value.

**Algorithms and profiles.** The key type and validity are chosen at creation, and a CA can sign RSA certificates with RSA-PSS instead of PKCS#1 v1.5 (**Sign with RSA-PSS** in its details). A **Compliance profile** (ANSSI, BSI or EU ACM) binds what the CA issues: key types, digests, RSA scheme and date horizons. Pick one at creation or attach it from the CA details; the rules apply to future issuance only. Templates and policies carry their own key types and digests (see Templates and Policies below), and the protocols sign with those of the profile or template they use.

### CA Certificates With a Serial Number That Is Not Positive

RFC 5280 §4.1.2.2 requires a positive serial number; some older CAs were issued with a zero or negative one. UCM keeps such a CA working: its detail warns that the serial number is not positive (RFC 5280 §4.1.2.2), the list marks it **Non-conforming certificate**, the compliance check reports it under every profile, and the journal names it at most once per CA and per server process, when the CA is read. If the cryptography library refuses the certificate outright, the CA stays listed from its stored subject and dates, marked as unreadable; UCM cannot reissue such a certificate, which has to be reissued outside UCM with its key or by its parent CA.

For a self-signed root whose key UCM holds (software or HSM), **Reissue the root with the same key** in the notice signs a new certificate with the same subject, key, SKI and extensions under a positive random serial, until the end of the old one or for the days you choose (`write:cas`, audited). The CA switches to the new certificate; the old one is kept and downloadable from the CA detail, and everything the key signed before still verifies. Certificates whose authority key identifier names the CA by its old serial keep chaining to the old certificate only: UCM counts them and asks for a confirmation first. An intermediate CA must be reissued by its parent CA.

### Taking a CA Offline

Offline mode prevents a CA from signing anything (CSRs, certificates, intermediate CAs, new CRLs). Useful for Root CAs that should only be brought online during planned signing events.

1. Open the CA detail panel
2. Click **Take Offline**
3. Confirm, then enter and confirm a password of at least 12 characters that also meets the user password policy (mixed case, digit, symbol by default)
4. Choose a mode:
   - **Password Protected**: key stays in the database, re-wrapped under your password (plus the master key on top). Restore = enter password.
   - **Key File Exported**: key is exported as a password-encrypted PKCS#8 PEM and **deleted from UCM**. Restore = re-upload file + password. The downloaded file is the only copy: store it safely.

The CA list shows an **Offline** badge while offline. Existing CRLs continue to be served via CDP; new CRLs cannot be signed until restore.

### Restoring an Offline CA

1. Open the offline CA's detail panel
2. Click **Restore CA**, under its name
3. Enter the offline password
4. If the CA was exported to file, also select the previously downloaded `<CA name>-offline.key` file
5. The CA returns to its previous status and resumes signing

⚠️ Lose the password (or the file in file-exported mode) and the CA is unrecoverable: there is no master override.

### Unique Subject

RFC 5280 §4.1.2.6 requires a CA to give each distinct entity it certifies a distinct subject name. **Enforce** next to **Unique subject**, in the CA details (`write:cas`, the help folded behind the button after the term), makes the CA refuse a certificate whose subject a certificate of another entity already carries under that CA. It is off by default, including on CAs carried over from 2.254.

Every certificate of the CA counts, whatever its status: valid, expired, revoked or superseded. A name once certified stays bound to its entity, so that a relying party that saw it on one certificate never finds it on another entity's later.

The rule is the issuer's ("the one CA as defined by the issuer field"), not the record's: when UCM holds several records of one issuer, same subject and same key (a root and its cross-certificate, a CA imported twice), the option on one of them counts the certificates of all of them for what that record issues. Two of those records issuing the same subject at the same moment never both succeed.

The issuance is the same entity's, and goes through, when one of these holds:

| Proof | Paths |
|-------|-------|
| The request carries the public key of a certificate of that subject | every path |
| It renews a certificate of that subject, or one renewed from it | **Renew**, automatic renewal, EST `simplereenroll`, SCEP `RenewalReq`, WSTEP renewal |
| It is authenticated by a client certificate of the CA that carries that subject | EST `serverkeygen` over mTLS |
| The same ACME account | ACME |
| The same Windows SID | XCEP/WSTEP |
| The same UCM user | user mTLS certificates |

EST `serverkeygen` generates a new key on every request and renews nothing: authenticated by Basic credentials, or by a client certificate of another subject or another CA, it proves no entity, so once a certificate of the subject exists the CA refuses it. A certificate recorded without an identity (imported, issued from a CSR or the issue form, or by 2.x outside ACME, whose certificates take their order's account at the upgrade) belongs to another entity unless the key or a renewal links it. Not checked: an empty subject, CA certificates (sub-CAs and cross-signing), the pre-certificate submitted to Certificate Transparency logs next to its final certificate, the two certificates of a hybrid pair, and the certificates UCM issues to its own services (OCSP responder, TSA signer, EST key generation signer).

A refused manual issuance or CSR signing names the certificate that carries the subject (serial number) and offers **Issue to the same entity**. Confirming it is the operator's attestation that the new certificate is for the same entity as the one that already carries the subject, the one case RFC 5280 §4.1.2.6 allows ("A CA MAY issue more than one certificate with the same DN to the same subject entity"). When one entity carries the subject, the new certificate joins it as a renewal would: the existing certificates and the new one then renew without any confirmation, automatic renewal included. The audit log records the attestation (`certificate.subject_override`): the operator, the subject, the new certificate and the one whose entity it joins. Protocols have no override: ACME answers `badCSR`, SCEP a failure with `badRequest`, EST a `400` with the reason, WSTEP a fault. Every refusal is audited: `certificate.subject_taken` (an automatic renewal adds `certificate.auto_renewal_failed`), or on WSTEP exactly one `windows_enrollment.refused` entry (for a request held for approval, the entry that closes the approval). A request held for approval is checked again when it is approved.

Certificates linked by any proof of the table (a shared key, a renewal, an identity, a SID) are one entity, even when the link runs through a third certificate. A renewal that changes the key keeps that link: the renewed certificate and those of its old key record one holder. The exception is two certificates that each record a different identity and share only a key: once one of them renews with a new key they are two entities, and the subject is shared. When several entities already carry the subject (certificates issued before the option was turned on, or imported), nothing tells which of them the operator attests. A confirmed CSR signing that names a related certificate A it proves the key of (an RFC 9763 related certificate request) joins A's entity; any other confirmed issuance adds one more entity. The subject stays shared either way: renewals of its certificates are refused as they are (only a manual issuance or a CSR signing goes through, with the confirmation), so **Renew** answers `409` and automatic renewal fails for them, every day, until the certificates of the other entities are gone from the CA or the subject changes.

Turning the option on is allowed when subjects are already shared. UCM answers with how many subjects are in that case and names the first 20 of them with the serial numbers of their certificates, so that they can be reissued under distinct subjects, or left to fail their renewals knowingly, before they are due.

### Certificate Signing Requests

Open **Modules** > **PKI** > **Certificate Signing Requests**.

1. Click **Import** and, in the **Upload CSR** dialog, give a PEM file or paste the PEM text; or click **Generate CSR** to make a CSR with its key pair in UCM
2. Click the request's name in the **Pending** list: its detail opens under the list, with its subject, names and key
3. Click **Sign**, then choose the issuing CA, the template and the validity
4. Confirm with **Sign CSR**, then download or copy the signed certificate

Signed requests move to the **Signed** list, where **Sign again**, in the request's ⋯ menu, puts one back in Pending.

**Duplicate**, in the request's ⋯ menu (named Re-key before 3.7), starts from the request with a new key: a new CSR generated in UCM, or a certificate issued at once, with the same subject fields, subject alternative names and key type. The extensions the request asked for are not carried over.

### Templates

Open **Modules** > **PKI** > **Templates**. A template holds reusable certificate settings: type, subject defaults, key usage, extended key usage, name types, validity, key type and digest.

Click **Create Template** to make one, or open a template and click **Copy** in its ⋯ menu to start from it. Choose **Custom** in the source filter to list your own templates only. The built-in templates (Web Server, Email, Client Auth, Code Signing, among others) are marked System: they cannot be edited or deleted, only copied. A deactivated template is no longer offered by the Issue Certificate form or to Windows autoenrollment.

### Trust Store

Open **Modules** > **PKI** > **Trust Store**. It keeps trusted root and intermediate CA certificates; a certificate's chain view and exports complete the chain with a trust store certificate whose subject matches the issuer. The list shows each entry's subject, its description as its usage, its type and its expiry, and a name opens its detail under the list. **Sync** imports the operating system's trusted CAs, **Export** in the detail downloads one certificate, and **Export Bundle** at the top of the page downloads all of them as one PEM file. The serial number and the fingerprints of an entry, under **Details**, sit in a chip with a copy button, the fingerprints in colon-separated pairs as a certificate's. An entry that contains a private key is refused: the trust store keeps certificates only. When the bundle or another export leaves out unreadable entries, a warning gives their number.

### User Certificates

Open **Modules** > **PKI** > **User Certificates**. It lists the mutual TLS client certificates enrolled from **My Account**: a name opens one under the list to export it (PEM or PKCS#12), and its ⋯ menu revokes or deletes it; **Inspect the certificate** opens the certificate itself on the Certificates page, and **Export the list** saves the list as CSV or JSON. A viewer sees only their own.

### Certificate Tools

Open **Modules** > **PKI** > **Certificate Tools**:

- **SSL Checker**: test the certificate of a remote server, list the chain it presents, download the certificate (PEM or DER, the chain in PEM) or import it into UCM. **Protocol** opens STARTTLS first for a mail, directory or file server: Automatic does it on ports 25 and 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) and 21 (FTP), or choose the protocol for another port. For a list of hosts, **Save the certificates of the list** downloads them as one ZIP or imports them at once after a confirmation that lists every CA bound for the trust store, and **Keep the current results** adds the next check to the list instead of replacing it
- **CSR Decoder**: inspect the subject, names, key type and extensions of a CSR
- **Certificate Decoder**: view all the fields of a PEM certificate
- **Key Matcher**: verify that a key, a certificate and a CSR match
- **SSL Converter**: convert between PEM, DER, PKCS#12 and PKCS#7

In the results of the checker and the decoders, the common name, the serial number (in octets) and the fingerprints sit in chips that copy them whole, as described in [Copying a value](#certificates).

---

## Protocols

In the details of ACME, SCEP, EST, TSA, CRL & OCSP and HSM, a URL, a path, an identifier (order, EAB key, SCEP transaction) or a serial number sits in a chip with a copy button, as described in [Copying a value](#certificates); a rule such as *Wildcard* or *Auto-approve* shows as a pill, and **Edit e-mail** of an ACME account sits apart from the contact.

### ACME

Open **Modules** > **Protocols** > **ACME**. The page opens on the accounts of the local ACME server: a state chip per state, the contact, creation date, state and number of orders of each account. An account opens its detail (**Account**, **Orders**, **Challenges**), with **Disable the account…**, which is final (RFC 8555 §7.3.6). **Copy the directory URL** gives the URL clients use, `https://your-server:8443/acme/directory`.

The view menu of the page head reaches the rest of the page. For the server: **Orders**, **Domains** (the domains it may issue for and their CA), **EAB credentials** and **Server settings** (enable it, choose the default CA, certificate profiles chosen per order with a template and a validity). For the ACME client, which obtains certificates from public CAs such as Let's Encrypt: **Client settings** (with the ACME proxy), **Client orders** (a DNS-01 order's DNS provider can be changed from its detail, or on several ticked orders with **Change DNS provider**; the next renewal uses it), **Upstream CAs**, **DNS providers** and **Client domains**. **Issued certificates** lists what both issued. To put UCM in front of a public ACME CA, see [ACME proxy clients](integrations/acme-proxy-clients.md); **Set up the proxy**, in any view of the ACME client, does it in four steps (DNS provider, domains, upstream CA account, clients), described in the [Admin Guide](ADMIN_GUIDE.md#acme-proxy-setup-dialog).

An EAB credential limits the accounts registered with it: the domains they may order, and under **Restrictions and quotas** (at creation, or **Edit restrictions and quotas** in its details) the validation types (DV, OV, IV, EV, or *No type*), read from the template of the ACME profile, else from the CA/Browser Forum mode of the CA, else from the CA's own policy with its CPS when it is a reserved OID, the ACME profiles, and issuance limits such as 10 certificates every 10 minutes, for every type or one, from 1 second to 10 years. Every limit applies; the list shows each with its use (`3 / 10 in 10 minutes`). A type or profile left out refuses the order; a limit reached refuses it until the window moves, with the wait in the answer. These restrictions apply to the built-in ACME server, not to the ACME proxy.

### SCEP

Open **Modules** > **Protocols** > **SCEP**. SCEP enrolls network devices and MDM solutions with a challenge password. The page opens on the profiles, named endpoints each with its own URL (`/scep/<segment>/pkiclient.exe`), CA, template and challenge; a profile opens its detail with **Enable** or **Disable** and **Regenerate the password…**, whose new value is shown once.

The view menu of the page head reaches the **Requests** (pending ones are approved or rejected in their detail), the **Challenges of the authorities** (the challenge of each CA, for `https://your-server:8443/scep/pkiclient.exe`), the **Intune app registrations** that let a profile validate Microsoft Intune challenges (see [Intune SCEP](integrations/intune-scep.md)), and the **Configuration**, which enables the server and chooses the CA.

**SCEP setup**, at the head of the profiles, connects Microsoft Intune (Windows, iOS/iPadOS), another MDM or a network device in one dialog: the Entra app registration for Intune, the profile with its CA, template and challenge, then the values to report on the other side and the trusted certificates to download. **Values to report**, in a profile's detail, shows them again. See the [Admin Guide](ADMIN_GUIDE.md#scep-administration).

### EST

Open **Modules** > **Protocols** > **EST**. RFC 7030 enrollment over HTTPS with mutual TLS or HTTP Basic authentication. The page lists the enrollment endpoints, the default one and one per CA label; an endpoint opens its detail with its URLs under `https://your-server:8443/.well-known/est`: `/cacerts`, `/simpleenroll`, `/simplereenroll`, `/csrattrs` and `/serverkeygen`. In the **Configuration** view, enable EST and choose the signing CA, the CA labels and the credentials.

### TSA

Open **Modules** > **Protocols** > **TSA**. The RFC 3161 time stamp authority: the page lists the service, and its detail gives the `/tsa` URL and OpenSSL examples. In the **Configuration** view, enable it, choose the signing CA and set the policy OID (the default is a placeholder: use one from your organization's arc). A dedicated signing certificate is required by default: until one is set, `/tsa` answers 503. **Generate a signing certificate** issues one from the signing CA, with the timeStamping EKU alone and critical (RFC 3161), and selects it when no usable signer is set. Turning off **Require a dedicated TSA certificate** lets the CA certificate sign, which is not RFC 3161 compliant and which the overview shows as a warning.

### CRL & OCSP

Open **Modules** > **Protocols** > **CRL & OCSP**. The page lists the CAs with their CRL number, publication, next update, OCSP and a state read from the CRL dates. A CA opens its detail: regeneration and download, then the **Publication** (automatic regeneration, validity, schedule, delta CRL, deployment), OCSP and distribution point tabs. The OCSP responder is served at `https://your-server:8443/ocsp`; its URL and the CA Issuers URL are the ones embedded in issued certificates. A delegated responder certificate can sign the answers instead of the CA key.

### Windows enrollment (XCEP and WSTEP)

Native Windows enrollment, with policy discovery by MS-XCEP and issuance by MS-WSTEP, is configured under **Settings** > **Windows Autoenrollment** (see Settings below). Enrollment is organized in profiles, one per Active Directory realm: each has its own issuing CA, template subset, Active Directory connector and keytab, and a client is routed to a profile by the realm of its Kerberos principal. The form of each profile lists what it still lacks (realm, CA, keytab, a reachable connector, a template that allows autoenrollment, the profile enabled).

**Add a forest**, in that section, sets up one Active Directory forest in five steps (shared settings, AD connector, profile, keytab, stations) and gives the domain controller commands composed from the service name, the realm and the account ([step by step](ADMIN_GUIDE.md#setting-up-a-forest-step-by-step)). Once no profile remains, **Withdraw Windows enrollment** turns off XCEP, WSTEP and Kerberos, clears the SPN and the flags of the templates left ticked ([Withdrawing Windows enrollment](ADMIN_GUIDE.md#withdrawing-windows-enrollment)).

### Approvals on protocols

When a policy requires approval, an ACME finalize, an EST enrollment, a SCEP request or a WSTEP enrollment or renewal is held: the client is told the request is pending and polls, and the approval issues the certificate through that protocol. A rejection or an expiry is reported to the client as a refusal. The one exception is an ACME renewal near the end of its certificate, when every such policy has [Don't require approval for ACME renewals](ADMIN_GUIDE.md#acme-renewals-without-approval). See Approvals below.

---

## Governance

### Policies

Open **Modules** > **Governance** > **Policies**. A policy governs issuance, renewal or revocation: maximum validity, allowed key types, signature schemes and hashes, name restrictions, and an approval workflow (an approval group and a minimum number of approvers). Policies are evaluated in priority order and can be scoped to CAs.

### Approvals

Open **Modules** > **Governance** > **Approvals**. When a policy requires approval, the operation waits until the required approvers have decided: an issue form, CSR signing, a renewal, a revocation, a renewal queued by the scheduler or a protocol enrollment. One rejection stops the request, a request not decided within seven days expires, and nobody approves their own request. Administrators bypass the queue. Open requests are grouped by deadline; several can be approved or rejected together, each in turn, with the outcome of each, and a rejection needs a reason.

### Key Recovery

Open **Modules** > **Governance** > **Key Recovery**. It recovers the archived private key of an issued certificate under dual control. A user asks from the certificate (**Recover key**) with a reason; an approver other than the requester approves; the key is then released as a password-protected PKCS#12 file. An approval stands seven days, or the time set in **Settings** > **Security** (**Approval valid for (hours)**): the page shows when each one expires, and past that date the key needs a new request. Dual control is on by default, and every step is audited. A key that was never archived cannot be recovered.

### Reports

Open **Modules** > **Governance** > **Reports**. The scheduled reports are grouped by their next run, and those without a schedule are folded below, unfolded while none is scheduled. A report downloads at once (CSV or JSON for a data report), and its detail shows its schedule, the current figure and a preview. The data reports are:

- **Certificate Inventory**: every certificate with its status
- **Expiring Certificates**: certificates expiring within a time window
- **Revoked Certificates**: certificates revoked during the period, with date and reason
- **CA Hierarchy**: the authorities and their statistics
- **Audit Summary**: the most frequent actions and the most active users
- **Compliance Status**: three checks (active certificates, expired CAs, certificates expiring within 30 days); certificate policies are not read

The PDF templates, the executive report among them, download the same way, **Build a PDF…** composes one from chosen sections, and **Schedule a report** sends any report by e-mail daily, weekly or monthly.

### Certificate Discovery

Open **Modules** > **Governance** > **Certificate Discovery**. It scans your network for TLS certificates and matches them against the inventory.

1. The page opens on the analyses: **New analysis…** creates one with its range (hosts, IPs, IPv4 ranges), ports and a schedule
2. Run it with **Analyse now** in its dock or let it run on schedule
3. Review **Found certificates**: each certificate is In UCM, Unknown to UCM or In error, and a changed certificate is flagged; the **Expiring within 30 days** and **Expired** views list those near or past their end date
4. **Run history** lists past runs

The **Protocol** of an analysis or a quick scan applies to all its ports: Automatic uses STARTTLS on ports 25 and 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) and 21 (FTP) and direct TLS elsewhere; choose SMTP, IMAP, POP3, LDAP or FTP for such a service on another port. Each found certificate shows the protocol it was read with.

**Quick scan…** scans targets without saving an analysis. A DNS wildcard, an IPv6 range and an IPv4 range of more than 65,536 hosts are refused. Running scans and managing analyses requires administrator rights.

---

## Administration

### Operations

Open **Modules** > **Administration** > **Operations** (administrators). The **Import** tab imports certificates from files or from OPNsense (Smart Import detects the file type, and reads the files of a ZIP, TAR or TAR.GZ archive), **Export** downloads bundles and **Bulk Actions** acts on many items at once.

An archive added to Smart Import is one file of the list. The server opens it in memory and reads each `.pem`, `.crt`, `.cer`, `.key`, `.csr`, `.p7b`, `.p7c`, `.der`, `.p12` or `.pfx` file inside, in any folder, as if it had been added alone; the preview names a file as `archive.zip/folder/file.pem`. Its password field is for the encrypted keys and PKCS#12 files inside. Other files and links are named in a warning and left out. The whole archive is refused, with the reason, when it is damaged, when an entry is encrypted or uses a compression method other than deflate, when a `.zip`, `.tar.gz` or similar file inside, or one named as a certificate or a key, is another archive, or when it holds nothing to import. One import takes 5 MB of files once unpacked and 1000 files, archives included. The archives as sent are limited to 5 MB too, and a binary file (DER, PKCS#12) counts for its size in base64, a third more than on disk.

### Users

Open **Modules** > **Administration** > **Users** (administrators).

1. Click **Create User**
2. Give the username, e-mail, role and initial password
3. Confirm

The **Groups** tab defines groups of users: a group grants permissions to every member on top of their own role. A user's source (local, LDAP, OAuth2 or SAML) is shown next to the account.

In an account's **Profile**, what its role allows folds behind the help button after **Role**; the second factor, TOTP and an exemption from 2FA read as states, and an account that never signed in reads *Never*.

| Role | Permissions |
|------|-------------|
| **Admin** | Full access |
| **Operator** | Manages certificates, CAs, CSRs, ACME and SSH; templates and groups read-only; no access to users or access control |
| **Auditor** | Read-only access to operational data, for compliance and audit |
| **Viewer** | Read-only access to certificates, user certificates, CAs, CSRs, templates, the trust store, SSH CAs and SSH certificates |
| **No access** | No permission of its own: the account holds what its custom role and groups give |

### Access Control

Open **Modules** > **Administration** > **Access Control** (administrators). Custom roles are built from a permission matrix by category; the five system roles are built in. A custom role or a group can limit the certificate, CSR, CA, private key, approval and key recovery permissions it grants to chosen CAs, in its **Scope: CA** section; an account limited in what it reads takes the built-in role **No access**. See [Access Control](RBAC.md).

### HSM Management

Open **Modules** > **Administration** > **HSM Management**. Providers hold CA private keys in hardware or a key service: PKCS#11, AWS CloudHSM, Azure Key Vault, Google Cloud KMS and OpenBao/Vault Transit. **New Provider** configures one, **Test** checks it and a key can be generated directly on the module. **Sync keys** in the provider details reads the keys of the token again: it adds the new ones and removes those gone from the token, except keys a CA uses, which are kept; if the token listing fails, nothing is removed. The message gives the counts of each case. In a Docker deployment see [HSM in Docker](HSM_DOCKER.md).

Creating a CA on an HSM key, an existing one or one generated for it, needs the `read:hsm` permission besides `write:cas` (`write:ssh_cas` for an SSH CA).

### Audit Logs

Open **Activity** in the top bar (shown to accounts that may read the audit log). Every operation is recorded: who did what, when and from where. Search the text, choose an operation type, and open **Filters** for the dates, the user, the result and the action codes. **Export the log** downloads CSV or JSON; in the « ⋯ » menu, **Verify integrity** checks the log chain for tampering and **Clean up old logs…** purges old entries with a retention.

### System Logs

Open **Activity** in the top bar, then its **System logs** tab (administrators; the tabs show only for them), or **System Logs** from the search (`Ctrl K`). It reads back the server's own log without shell access: the application log, and on native installs the access and error logs and the service journal. Filter by component, level, text and date. It explains failures that never reached a record, such as a SCEP enrollment refused during validation. A pin made while this page was in the **Modules** menu still opens it, and the menu lists the page as long as it is pinned, so that you can unpin it.

### SSH CAs and SSH Certificates

Open **Modules** > **SSH** > **SSH CAs** to create user and host CAs (Ed25519, ECDSA or RSA 4096, or on an RSA or NIST ECDSA key of an HSM provider) and to download a setup script that makes sshd trust the CA and a key revocation list. Open **Modules** > **SSH** > **SSH Certificates** to issue certificates by signing a public key you paste, or by generating a key pair, with principals, a validity and extensions.

In the detail of an SSH certificate or an SSH CA, the serial number and the fingerprints sit in a chip with a copy button that copies the whole value, as do a critical option's command or addresses.

A key revocation list names the certificates of a CA by serial number, so UCM gives out each serial once per SSH CA, after restores, imports and changes of database as well. An installation upgraded from 2.x, or one that restored a 2.x archive, may hold two certificates of one CA sharing a serial: the list marks them **Shared serial**, and revoking one revokes them all; when one of them was already revoked, the upgrade or the restore revokes the others with it. Revoke them and issue new certificates.

An SSH CA on an HSM key keeps its private key on the token and needs the `read:hsm` permission besides `write:ssh_cas`. An HSM key backs one authority, X.509 or SSH, user or host: the key list offers only unused keys, and a key already held is refused with the name of the CA that holds it, and neither the key nor its provider can be deleted while the CA exists.

#### SSH Hosts

The **SSH agent** command of a CA's **Quick Install** tab installs on a server a script that pulls from UCM every 15 minutes; UCM never connects to the server. For a user CA it keeps sshd on the CA's KRL, published at `/ssh/krl/<refid>`, so a revoked certificate is refused within minutes. For a host CA it enrolls the server: open **Modules** > **SSH** > **SSH Hosts**, create an enrollment token for the host CA and the server's host names, and run the command shown with it, as root, before the token expires; the server needs OpenSSH 8.1 or later (`ssh-keygen -Y sign`). The token is shown once and works once; the agent exchanges it for a host certificate of the server's own key, then renews it by signing a challenge with that key once 30 % of its lifetime is left.

The page lists the enrolled hosts with the state of their certificate, whether they renew, and their last KRL pull as the agent reports it. **Pause renewal** stops the renewals until resumed; **Revoke host** revokes every unexpired certificate of its key, the ones renewals replaced included, which the KRL then lists, and ends its renewals. These actions need `write:ssh`; the page needs `read:ssh`, and choosing the CA of a token `read:ssh_cas`.

### Settings

Open **Modules** > **Administration** > **Settings** (administrators), or **Settings** from the search (`Ctrl K`). Its sections, one under the other on a single page and listed by group in the table of contents, are: General, Appearance & Language, Updates, Scheduler, Database, HTTPS and Backup (Instance); Security, SSO, CT and Audit (Security and audit); SMTP, Webhooks, Auto-Renewal and Deployment (Notifications and automation); Microsoft CA, Active Directory and Windows Autoenrollment (Windows integrations); then About. A section you have no right to is not shown.

- **Backup** takes and restores archives. In HA mode they are stored in PostgreSQL.
- **Updates** installs updates; in HA mode on DEB and RPM it updates the nodes one at a time.
- **Scheduler** shows the scheduled tasks, with their last run and a **Run now**.
- **Windows Autoenrollment** holds the XCEP and WSTEP profiles described above.
- **About** shows system information and, for administrators, **Check FIPS readiness** and **Check profile** (the compliance profile check), which list what would be refused and change nothing; **Default profile for new CAs** sets the profile a CA receives when none is chosen.
- **Auto-Renewal** chooses the sources the scheduler renews: certificates issued by the server (form, signed requests), SCEP, ACME, EST, and **Approved requests** for certificates issued through an approval.
- **Deployment** lists the deploy targets; **Deploy a certificate** opens the four-step deployment assistant, which asks for the certificate at its third step.

---

## Single Sign-On (SSO)

UCM supports external identity providers for authentication:

- **LDAP / Active Directory**: Bind-based authentication with group-to-role mapping
- **OAuth2**: Google, GitHub, Azure AD, or any OpenID Connect provider
- **SAML 2.0**: Enterprise identity providers (Okta, Azure AD, ADFS)

Configure SSO in **Settings** > **SSO** (administrators only). Each provider type supports automatic role mapping based on group membership. **Configure** opens a five-step wizard that saves the provider disabled, tries a real sign-in (for LDAP, a read of a named user) and sets the role rules from the groups received before it activates the provider; **Resume setup** reopens it on a provider still disabled.

---

## My Account

Open **My Account** from the account menu (your name, right end of the top bar). Its tabs are **Profile** (name, e-mail, account information), **Security** (password, two-factor authentication, security keys, client certificates for mutual TLS) and **API Keys** (create a key with a scope, optionally expiring, and revoke it). The **Language** is chosen in the Profile tab and on the sign-in page; the account menu holds **Sign out**.

### Enabling 2FA (TOTP)

1. Open **My Account** > **Security**
2. Click **Enable 2FA**
3. Scan QR code with authenticator app, or copy the key shown under it into an app that cannot scan
4. Enter verification code
5. Save backup codes securely

To replace used or lost backup codes, click **Regenerate** next to **Backup codes** and enter a code from the authenticator app.

### Adding WebAuthn Key

1. Open **My Account** > **Security**
2. Click **Add Key**
3. Insert and touch your hardware key
4. Name the key for identification

To sign in with it, enter your username on the sign-in page and choose **Sign in with a security key**: the button names the account the key is asked for. A refusal reads the same whether the key belongs to another account, the account has no key or does not exist, or the request was cancelled.

With 2FA enabled (or enforced by an administrator), a registered key can answer the second step of a password login: choose **Use a security key** instead of typing a code.

When an administrator enforces 2FA, registering a key fulfils it as well as a TOTP app does; the account must keep at least one of the two.

Without enforcement, turn on **Security key as second factor** under **My Account** > **Security** to have every password login ask for one of your keys. Keys used only for passwordless login change nothing until you do. Under enforcement, it cannot be turned off while the account has no TOTP.

A passwordless login and a passkey unlock require user verification: the key must check that you are you (PIN, fingerprint, face) and say so, or the login is refused. A key without a PIN or biometric still answers the second step after a password.

### Changes that sign out your other sessions

Enabling or disabling 2FA, regenerating recovery codes, adding, removing, enabling or disabling a security key, and turning **Security key as second factor** on or off sign out every other session of your account, as a password change does. The session you make the change from stays open.

Pages that ask for your current password (password change, turning off the security key as second factor) refuse it for a while after too many wrong tries, the right one included, with the same limit and duration as the login's second step. Signing in again is not blocked by it.

---

## Themes

The theme button in the top bar opens the theme menu, two groups picked apart: the theme, **Instance theme** or one of seven families, and the **Mode**, **System** (follows your OS light/dark preference), **Dark** or **Light**, the current choices checked. System follows the OS in any theme. The families place everything at the same spot:

- **Atelier**: flat, its state pills on a tinted ground.
- **Aurore**: a drifting aurora along the top of the page and its right edge, seen through glass panels, its gradient under the active tab, the sorted column and beside the open row, a glow around the focus ring and module icons coloured by family.
- **Sunset**: warm dusk, a sky from plum to brick in the top and status bars, rounded buttons and fields, the selection in an orange gradient.
- **Métal**: graphite and brushed steel, monochrome, buttons and table headers in a steel gradient, tight corners.
- **Verre**: frosted glass panels over a slowly drifting coloured ground. Where the browser cannot blur, or when the system asks to reduce transparency, the panels are opaque.
- **Encre**: paper and ink, serif titles, double rules, no rounded corner, the selection as a highlighter.
- **Phosphore**: a terminal, monospaced type, reverse video for the active tab and the primary button; in light mode, listing paper.

**Instance theme** follows the theme an administrator set for this server (Settings, Appearance & Language, **Instance theme**), which the sign-in page shows too; choosing a family or a mode yourself always wins over it. An account set to Orange Sunset in an earlier version opens in Sunset; Purple Night and Gray open in Atelier, with the light, dark or system mode kept.

The choice is saved with your account and follows you to every browser.

---

## High Availability

UCM can run on two or more nodes that share one PostgreSQL database, started with `UCM_HA=1`. Sessions and locks live in the database and a single node, the leader, runs the scheduler; the status bar names the node you are on and its role. Requirements, the three deployment methods and what is refused in HA mode are in [High availability](HA.md).

---

## FIPS Mode

An instance started with `UCM_FIPS=1` enforces FIPS mode, in force only while the cryptographic libraries run on an active FIPS provider; otherwise it refuses to start. The `-fips` Docker image provides that module. In FIPS mode the algorithms the module does not approve are not offered (Brainpool curves, for example, and ML-DSA or EdDSA when the module does not approve them), and Argon2id backups cannot be restored. Kerberos to a Microsoft CA (certsrv and the WinRM channel) and the Kerberos binding of Windows autoenrollment are allowed only when UCM accepts the Kerberos library: on RHEL that needs the `FIPS:AD-SUPPORT` crypto subpolicy, which your FIPS auditor must accept, and KRB5KDF then runs outside the module, as the readiness check warns; the Docker images' library does its own cryptography, so FIPS mode refuses them there. Windows clients renew their certificates through the Certificate policy (`/ADPolicyProvider_CEP_Certificate/service.svc`). Before switching, **Settings** > **About** > **Check FIPS readiness** lists what FIPS mode would refuse on the instance, with a remedy for each.

---

## Mobile Usage

On a narrow screen the top bar shows a single list of pages in place of the links and the menu, and the details of an item open over the page.

---

## Troubleshooting

### Can't Login

1. Check username/password
2. Clear browser cache
3. Try incognito mode
4. Check server logs: `journalctl -u ucm -f`, or the **System logs** tab of **Activity**

### Certificate Creation Fails

1. Verify CA has valid private key
2. Check CA validity period
3. Review error message in notification

### SCEP/ACME Not Working

1. Verify the protocol is enabled on its page
2. Check firewall allows port 8443
3. Verify DNS/hostname configuration
4. Test with `curl https://server:8443/scep/pkiclient.exe?operation=GetCACaps`

---

## More Resources

- [API Reference](API_REFERENCE.md)
- [Administrator Guide](ADMIN_GUIDE.md)
- [High availability](HA.md)
- [Installation Guide](installation/README.md)
- [Docker Guide](installation/docker.md)
- [Changelog](../CHANGELOG.md)
