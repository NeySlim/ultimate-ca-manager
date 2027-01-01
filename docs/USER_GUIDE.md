# UCM User Guide

A tour of the Ultimate Certificate Manager console: where each page is and what it does. Each page has a built-in help page (the help button in the top bar, or `?` outside a text field) with the full detail of its fields.

---

## Getting Started

### First Login

1. Navigate to `https://your-server:8443`
2. Login as `admin` with the password you provided at installation, or the generated one (see [First access](installation/README.md#first-access))
3. Set a new password when asked: until then the server refuses every other request of that session, API included

### Navigation

The menu on the left lists the pages you may open. **Overview** and **Approvals** come first, then the groups **Certificates**, **Enrollment**, **SSH**, **Governance** and **Administration**. A path such as **Certificates** > **Templates** in this guide means the group, then the page. A page your account has no right to is not listed; its address opens a page that names the missing permission.

- **Counts.** **Approvals** counts the requests you may decide yourself, **Certificates** the certificates to renew by hand. A count goes down when the work is done, not when you look at it.
- **Tabs.** Pages that go together share one entry and stand as tabs under its title: Users, Groups and Roles, for example.
- **Folding.** The button at the top of the menu folds it to its icons, and your account remembers it. In a window under 1200 pixels wide it folds by itself, and the button opens the whole menu over the page.
- **Foot of the menu.** It says whether the service answers, the version, a backup or a restore that is running, and the windows you detached. In HA mode it also names the nodes, the one you are on and whether it is the leader.

The top bar holds the search (`Ctrl K`), the notification bell, the help of the page and your account menu. The account menu shows who you are and how you signed in, and holds **My Account**, **Settings** (administrators), the **Language**, the **Theme** and the **Mode**, **Lock** and **Sign out**.

**Lock** (also `Alt Shift L` outside a text field) locks every tab. The server keeps the session locked until your account unlocks it with its password, then its second factor, or with its client certificate or security key. With a client certificate the lock protects only as well as the certificate itself, since the same certificate unlocks: keep it on a smart card with a PIN, or in a certificate store that asks before using it.

The bell lists what needs your attention: critical items and pending approvals from the To handle queue (ACME failure, Approval pending, Revocation not published, CRL due, CRL overdue, CRL refused, Manual renewal due, Automatic renewal blocked, CA expiring, Deployment left on the old certificate, HTTPS left on the old certificate, Trust store certificate expiring or expired, HSM suspended, HSM not answering, Auto-renewal failed, Deployment failed, CRL deployment failed, Public certificate order failed, Alert e-mails not delivered), plus Backup failed, Restore failed, Session revoked and Sessions revoked from the audit log. Queue entries open the page of the item, audit entries open the audit log, and a queue entry without a path has no link; nothing is approved from the bell itself; a failed deployment or ACME renewal can be retried there, and a CRL that is due, overdue or does not list a revocation yet can be published. Mark an item, or all of them, as read. For who may read the settings, its foot says whether e-mail alerts are really sent: they are only when a mail server is set up too.

When the network is lost, or while a cluster maintenance holds the writes, a banner says so and the write buttons of every page, the details and the dialogs are disabled until it ends; reading goes on.

### Lists and Details

Click a row to open its **details** beside the list; another row takes its place. When the window is too narrow for both, the details open over the page. The cross, `Escape` or the Back button of the browser closes them and leaves the list as it was.

- The main action of the open object sits beside its name. Everything else is in its ⋯ menu, deletion last.
- That menu also sets the panel: dock it at the bottom, detach a certificate, a CA or a request into a window, or **Keep open** a certificate as a tab beside the next one.
- The panel resizes by its edge, with the mouse or the arrow keys. Its place and size follow your account.
- The filters above a list narrow it by state. **Columns** chooses the columns; a column with nothing to show on the page steps aside.

### Dashboard

**Overview** is the home page. It opens on **To handle**, what waits for you, then the cards. Statistics start folded at the foot of the page: click a title to open it.

On an instance without any certificate, an administrator first sees three steps: a root CA, an issuing CA, then a protocol (ACME, SCEP or EST). The first two open **Set up a PKI**; **Later** folds the steps into one line that keeps the progress.

- **To handle** lists the interventions by urgency, critical first. Each row gives the name, its type, the cause and the due date; an approval names its object and who asked. A button acts where UCM can: **Renew**, **Retry** or **Publish now**, each with the matching right. Otherwise **Review**, **View the CA** or **Open** leads to the object. What needs no action today, or a right your account does not hold, is counted apart and unfolds with **Show**. With the right to read the trust store, its certificates that expire within 90 days or have expired are listed too.
- **Automation health** shows, per protocol (ACME, SCEP, EST), the last operation and the successes and failures per UTC day over 30 days. The services (time-stamping, scheduler and, with the right to read settings, e-mail, webhooks and automatic renewal) appear only when they have something to report; one line counts the others and shows them on a click.
- **Expiry horizon** lays out the expirations of the next 30 days, 90 days or year; a day or a week opens the certificate list on exactly that interval.
- **Compliance** counts live certificates by key algorithm and weakness, each counter opening the list it counts.
- **Issuances by source**, **Revocation coverage**, **Hierarchy**, **Latest operations**, **Authorities and HSM** and **Revocations per day** start folded.

**Cards** chooses the cards to show and their order, or applies a preset (**Operator**, **Manager**, **All cards**). The menu of a card folds or hides it. The layout follows your account. Cards reload by themselves when certificates or CAs change, when the live link comes back and when you return to the tab.

### Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Ctrl/Cmd + K` | Open search: jump to a page or find a certificate |
| `?` | Open the help of the current page (outside a text field) |
| `Alt + Shift + L` | Lock the session (outside a text field) |
| `Escape` | Close the open menu, the details or the search |

---

## Certificates and Authorities

### Certificates

Open **Certificates** > **Certificates**.

**Issuing.** Click **Issue**, fill in the common name, subject alternative names, issuing CA, template and validity, then review and confirm. The common name of a server certificate is also its DNS name: a name with a dot always, a single word such as `nas` when no alternative name is given; the form and the review show it. When one of your CAs or templates is the only one you may use, it is already chosen; on an instance without a CA the form leads to **Set up a PKI**. The result offers **Download** and, for administrators, **Deploy**. Certificates can also be imported (PEM, DER or PKCS#12). A hybrid pair (a classical certificate and an ML-DSA one, RFC 9763) is issued from the same form. A validity has no ceiling of ten years: it lasts at least 60 seconds and ends before 31 December 9999. Under a CA without expiry, **Without expiry** issues a certificate whose expiry reads "No expiry" (notAfter 9999-12-31, RFC 5280); only its revocation ends it.

**Exporting.** Select a certificate and use **Export** in its details: PEM, DER, PKCS#12 or JKS. Set a password for PKCS#12. When the chain cannot be completed, the dialog says it before the download and names the missing CA. If it is the CA that issued the certificate, import it first, with **Import** on the **Authorities** page: a server that sends the certificate without it is refused by most clients. If only a CA above is missing, a server does not need it when it is the root.

**Copying a value.** The serial number in **Overview** and the fingerprints under **More details** sit in a chip with a copy button, a digest in equal lines as wide as its column allows; a URL (a CRL distribution point, an OCSP responder) shows its start and its end on one line, whole when clicked or hovered. The copy is always the whole value, as the API gives it.

**Key usage.** Under **Advanced**, **Key usage** requests the key usage bits of the certificate. The boxes already ticked are what the template, else the certificate type, gives this key; change one to set your own list. Your list wins over the template's; bits the generated key cannot honour (keyEncipherment on an EC key) are removed at issuance and named in the result, and bits other than the template's are recorded as a change from it. keyCertSign and cRLSign, which belong to CAs, are never offered.

**Duplicating.** **Duplicate**, in the ⋯ menu of a certificate's details, opens the issue form prefilled from it: subject, subject alternative names, key type and size, validity, key usage, extended key usages, OCSP Must-Staple, the extensions UCM accepts in a request, and the CA and the template when you may still use them. Change what differs, then review and issue. A duplicate is a new issuance under today's rules: a new key is always generated; the key, serial number, key identifiers, authority information access, CRL distribution points, SCTs and signature algorithm are never copied, policies may refuse what the original had, and a notice above the form lists what was not carried over. A duplicate of one half of a hybrid pair is a single certificate, and a duplicate of a certificate enrolled through ACME, SCEP, EST or Windows enrollment is a manual issuance. **Duplicate** is offered to whoever may issue on at least one CA; a CA certificate is duplicated as a CA, from the Certificate Authorities page.

**Prefilling from a file.** **Prefill from a file**, at the top of the issue form, reads a certificate you choose or paste (PEM or DER) and fills the form as **Duplicate** does; nothing is stored. A .p12, .pfx or .key file is refused, a key in a PEM is never sent, and of a file holding several certificates only the first is read. A file carries no template; its issuing CA is chosen only when the file's authority key identifier is the subject key identifier of a CA you may issue from, otherwise the notice says so. A CA certificate is refused: it prefills **Create CA**.

**Making a template from a certificate.** **Create template from certificate**, in the same menu, opens the template editor filled from the certificate: O, OU, C, ST and L of its subject (the common name and email belong to each request), key usage, extended key usages, validity, the template type its usages match, the key type when templates support it, the certificate policies without qualifiers and, first, a CA/Browser Forum validation type OID (DV, OV, IV or EV) even when it carries the CA's CPS (anyPolicy is then left out, as a template refuses it beside that OID), qcStatements and the extensions UCM accepts. **Enforce the allowed SAN types** is on, for the name types the certificate has. Nothing is saved before **Create**; the name proposed is the common name followed by "template", numbered when taken. It needs the right to write templates.

**Renewing.** **Renew** replaces the certificate in place: same identifier, new key, serial and validity. One window shows the end date now and once renewed, and lets you change the duration, the only thing that may change. It warns when the CA expires first, or when the renewed certificate would not last longer. The same window says what becomes of the previous version, see below. A revoked certificate cannot be renewed, nor one whose private key the server does not hold (enrolled by a device, or imported without its key): renew it through its enrollment protocol, sign a new request or issue a new certificate. When a private key may be exposed, choose **Revoke it instead**: a renewal is not the answer.

**The previous version after a renewal.** It is kept with its key, so a server that still uses it goes on working while you install the new one. The renewal window, the renewal of a selection and the automatic renewal settings offer four choices:

- **Revoke it once the new one is deployed** (the default): UCM revokes it one hour after every deployment of the certificate sent the new one and reloaded the service. Without a deployment, or when one reloads nothing, UCM cannot tell when the new certificate is in use: the previous version stays valid until its end: the window then starts on **Keep it until its end**. A paused deployment holds the revocation until it is enabled and delivered, or removed.
- **Revoke it after a number of days**, deployed or not.
- **Keep it until its end.**
- **Revoke it now**: a service that still uses it stops working.

When a policy submits revocations to approval, only **Keep it until its end** is offered, except to an administrator: renew, then ask for the revocation of the previous version.

The details of a certificate list its **Previous versions** with their serial, the date each was replaced and what is planned for it. **Keep it until its end** cancels a planned revocation. Open one to download it, export its key, recover it or revoke it, with the same rights as for any certificate; what was encrypted for an old certificate is read with its key only. Previous versions are out of the certificate list and of every count: the **Archived** view and a search by serial find them. Revoking a certificate revokes its previous versions still valid too, unless you clear the box; a request for approval always covers them.

While nothing proves the new certificate is in use, UCM goes on watching the old one: the expiry alert names it "Previous version of", and discovery marks a server that still serves it.

**Revoking.** Open the certificate, choose **Revoke** in its ⋯ menu, then a reason. The window names the certificate and says who will refuse it: clients that read the CRL, that ask the OCSP responder, or UCM alone. A revocation is permanent, except with the reason Certificate Hold, which **Remove Hold** lifts. With the reason Key compromise, UCM never certifies that key again: request the replacement with a new key. The message names the other certificates still valid on that key: revoke them too. CA compromise speaks of the key of the CA that issued the certificate. When clients do not learn of it yet, because the issuing CA is offline or its CRL could not be signed, the message, the certificate and the To handle queue say so, with the cause and what to do.

**Deleting.** A valid certificate whose revocation would be published is not deleted as it is: UCM offers **Revoke, then delete**, so that clients stop accepting it. In a selection, the valid ones are named and stay until they are revoked.

**Short-lived certificates.** A certificate valid seven days or less is marked **Short-lived**. Its details say from when it reads as to renew, the last third of its life. Under a CA created since 3.7 it carries no revocation information: it is left to expire.

**Certificates of a CA held without its key.** UCM signs no CRL or OCSP answer for a CA imported without its key (a public CA), nor for a certificate linked to no CA: **Delete** removes a valid certificate of such a CA without revoking it, and says so. A revocation made there was never published: an administrator lifts it with **Lift revocation** in the certificate's actions, after a confirmation, recorded in the audit log, and the certificate stays valid when it is imported again. A revocation recorded by an earlier release asks to acknowledge that it may have been published. Under a CA whose key UCM holds, an offline CA or one with a delegated OCSP responder, a revocation is never lifted, except a hold with **Remove Hold**.

**Deploying to a server.** **Deploy to a server**, in the ⋯ menu of a certificate's details or beside **Attach target** in its **Deployment** section (administrators), links it to an SSH or HTTP target in four steps: the target, access (UCM's public key, the command that authorizes it and a connection test), the files, then the first delivery and whether automatic renewal will renew and redeploy it, with a box that turns that global setting on where it is off and would renew the certificate.

### Certificate Authorities

Open **Certificates** > **Authorities**.

**Creating a CA.** Click **Create CA**. The dialog chooses what to make: a self-signed root, an intermediate signed by a parent CA, or a CA signed by an external CA (CSR). Set the common name, organization, key type and validity. **Without expiry** makes a root, or an intermediate under a CA without expiry, whose notAfter is 9999-12-31; it is not offered in the CA/Browser Forum mode. RSA 4096 or ECDSA P-384 are sensible choices; ML-DSA keys are offered too. EdDSA (Ed25519, Ed448) suits only clients that verify it (OpenSSL, Go, Java 15 and later): web browsers, Windows (CryptoAPI/CNG) and SCEP clients reject what such a CA issues. **Import**, in the ⋯ menu of the page head, brings in an existing CA certificate, with or without its private key.

**Setting up a PKI.** **Set up a PKI**, in the page head and on the empty page (the first-run card of the overview leads there too), builds a first hierarchy in one dialog of four steps. **Address**: the protocol address every CRL, OCSP and AIA pointer starts with; it must be plain HTTP and reachable by the clients, and it can be set there with `write:settings` and `admin:settings` (a global setting). **Root**: an existing root, or a new one from a name, organization, country, key type and validity in years, its CRL, OCSP and AIA pointers turned on. **Issuing CA**: the root is read again, then an existing issuing CA is reused or a new one created under it, and the first CRLs are produced with `write:crl`. **Check**: the pointers the issuing CA's certificate actually carries, and those of the certificates it will issue. The certificate of an intermediate CA copies its parent's CRL, OCSP and AIA pointers as they are when it is signed, and nothing adds them afterwards: a pointer turned on later on the parent only reaches a new intermediate. The button of each step says what it creates or saves; closing keeps what was created and a reopening picks it up. An HSM key, a CA signed by an external CA or advanced settings go to **Create CA**. It needs `write:cas` and `read:settings`. The last step links to [Have the root trusted](#have-the-root-trusted): devices refuse the certificates until they hold the root.

**Duplicating a CA.** **Duplicate**, in the ⋯ menu of a CA, opens the creation dialog prefilled from it: type, parent CA (only while it can sign), the subject without its common name, key type and size (on the same HSM provider while it is connected), validity, path length, name constraints, the CA name in URLs, digest, RSA scheme, compliance profile, key usage, serverAuth, and the policy constraints, inhibitAnyPolicy and SIA addresses. The common name is left empty on purpose: RFC 5280 allows two CAs with the same name, but many clients then build the wrong chain, so enter a new one. A new key is always generated; the serial number, key identifiers, signature and dates are never copied. The CRL distribution point, OCSP, AIA, the CPS and the other settings of the CA details are not taken at creation: set them again on the new CA. A notice above the form lists what was not carried over. A revoked, expired or keyless CA can be duplicated too. It needs the right to create a CA (write:cas).

**Prefilling from a file.** **Prefill from a file**, at the top of the creation dialog, reads a CA certificate you choose or paste (PEM or DER) and fills the dialog as **Duplicate** does, the common name left empty; nothing is stored. A .p12, .pfx or .key file is refused, a key in a PEM is never sent, and of a file holding several certificates only the first is read. A file carries no compliance profile and no HSM key; the parent CA is chosen only when the file's authority key identifier is the subject key identifier of a CA you may read. A certificate that is not a CA's is refused: it prefills the issue form.

**Views.** The page opens on the trust hierarchy as a tree: each root with its sub-authorities, folded beyond the first level, each node with its state and the number of its certificates and sub-authorities; roots without a sub-authority take one line each, and those without a certificate either fold into one group once there are many. The tabs (All, Roots, Intermediates, Expired, and Offline, Revoked or Awaiting certificate when there are some) and the search field filter it, and **Hierarchy** and **List** switch between the tree and a flat list. Select a CA, or press Enter on it in the tree, to see its details and issued certificates. The chain repair strip shows by itself when there is something to repair; otherwise **Chain Repair**, in the ⋯ menu of the page head, opens it. Under the name of the selected CA, a bar stays in view with its main action (**Issue**, **Restore CA** when it is offline, **Upload certificate** while it awaits its certificate) and its **Certificates**.

**Revoking a CA.** **Revoke CA**, in the ⋯ menu of an intermediate CA, revokes the certificate it holds. Its key can carry others: the certificates it had before and its cross-certificates, which clients accept until they expire or are revoked. The dialog lists them. A key compromise ticks every one UCM can revoke; for another reason, tick those you want. One issued by a CA UCM does not hold is marked "To revoke at" its issuer. On a revoked CA, a notice names what clients still accept, with **Revoke them**. A root is not revoked: remove it from the trust stores, and revoke its cross-certificates one by one.

**Cross certificates and replaced certificates.** The details of a CA list both. **Revoke** ends the trust of one of them and leaves the CA its current certificate; it is offered when UCM holds the issuer. **Detach** only removes a cross-certificate from UCM: its window says until when clients accept it and offers to revoke it instead. **Replaced certificates** keeps every certificate the CA had since 3.14, with its state and a download. UCM no longer presents a cross-certificate that is revoked, nor any of a revoked CA or of a compromised key. When the key of a CA is compromised, **Attach** still takes a certificate of that key that UCM can revoke: it is marked **Key compromised**, never served, and waits for you to revoke it.

**Tags.** Each CA takes a free tag of at most 64 characters (a client, a site, production, test) that sorts CAs and certificates in lists. It grants and removes no right, and never enters a certificate, a CRL or an issuance decision. Set it in **Create CA**, with **Edit** beside the display name in the CA details, or in **Smart Import**, where one tag goes to every CA the import creates; a CA already here keeps its own. A CA without a tag takes that of its nearest tagged parent, marked **Inherited from a parent CA** in its details, and follows it when it changes. Two spellings that differ by case are one tag: a CA given a tag another CA already carries takes the spelling of that one. Once a CA carries one, the tree and the list show it, and a filter by tag appears here and on the Certificates page, with **No tag** for the rest. Duplicating a CA carries its own tag. Changing a tag needs `write:cas` and is audited with the old and the new value.

**Algorithms and profiles.** The key type and validity are chosen at creation, and a CA can sign RSA certificates with RSA-PSS instead of PKCS#1 v1.5 (**Sign with RSA-PSS** in its details). A **Compliance profile** (ANSSI, BSI or EU ACM) binds what the CA issues: key types, digests, RSA scheme and date horizons. Pick one at creation or attach it from the CA details; the rules apply to future issuance only. Templates and policies carry their own key types and digests (see Templates and Policies below), and the protocols sign with those of the profile or template they use.

### CA Certificates With a Serial Number That Is Not Positive

RFC 5280 §4.1.2.2 requires a positive serial number; some older CAs were issued with a zero or negative one. UCM keeps such a CA working: its detail warns that the serial number is not positive (RFC 5280 §4.1.2.2), the list marks it **Non-conforming certificate**, the compliance check reports it under every profile, and the journal names it at most once per CA and per server process, when the CA is read. If the cryptography library refuses the certificate outright, the CA stays listed from its stored subject and dates, marked as unreadable; UCM cannot reissue such a certificate, which has to be reissued outside UCM with its key or by its parent CA.

For a self-signed root whose key UCM holds (software or HSM), **Reissue the root with the same key** in the notice signs a new certificate with the same subject, key, SKI and extensions under a positive random serial, until the end of the old one or for the days you choose (`write:cas`, audited). The CA switches to the new certificate; the old one is kept and downloadable from the CA detail, and everything the key signed before still verifies. Certificates whose authority key identifier names the CA by its old serial keep chaining to the old certificate only: UCM counts them, links to the first 100 (the certificates only for an account that can read them) and asks for a confirmation first. An intermediate CA must be reissued by its parent CA.

### Taking a CA Offline

Offline mode prevents a CA from signing anything (CSRs, certificates, intermediate CAs, new CRLs). Useful for Root CAs that should only be brought online during planned signing events.

1. Select the CA
2. Choose **Take Offline** in its ⋯ menu
3. Read until when the CRL of the CA holds. UCM cannot sign one while the CA is offline: once it has ended, clients that check revocation may refuse what the CA issued. If it ends before your next ceremony, or if there is none, choose 90, 180 or 365 days and click **Publish the CRL** (`write:crl`). The duration becomes the CRL validity of the CA
4. Click **Continue**, then enter and confirm a password of at least 12 characters that also meets the user password policy (mixed case, digit, symbol by default)
5. Choose a mode:
   - **Password Protected**: key stays in the database, re-wrapped under your password (plus the master key on top). Restore = enter password.
   - **Key File Exported**: key is exported as a password-encrypted PKCS#8 PEM and **deleted from UCM**. Restore = re-upload file + password. The downloaded file is the only copy: store it safely.

The CA list shows an **Offline** badge while offline. Existing CRLs continue to be served via CDP; new CRLs cannot be signed until restore. A revocation made meanwhile is not published: the **Revocation not published** entry of the To handle queue stays until a CRL lists it. Restore the CA, which signs its CRL at once, or sign a CRL where the key is kept and upload it.

### Restoring an Offline CA

1. Select the offline CA
2. Click **Restore CA**, under its name
3. Enter the offline password
4. If the CA was exported to file, also select the previously downloaded `<CA name>-offline.key` file
5. The CA returns to its previous status and resumes signing

⚠️ Lose the password (or the file in file-exported mode) and the CA is unrecoverable: there is no master override.

### Have the root trusted

A device accepts the certificates of your PKI once it trusts your root. Install the root certificate only: never an intermediate, which the servers send, and never a private key.

1. Open the root CA, then its ⋯ menu > **Export**, and take the certificate in PEM. If a system asks for a `.crt` file, rename it
2. Read the SHA-256 fingerprint in the details of the CA
3. Compare it on each device before you accept. Give it by another way than the file: whoever makes a device trust another root can pass for any site

#### Windows
- *One computer*, in a command prompt opened as administrator: `certutil -addstore -f Root root.crt`
- *A domain*: in Group Policy Management, edit a policy linked to the computers, open *Computer Configuration, Policies, Windows Settings, Security Settings, Public Key Policies*, then import the file under *Trusted Root Certification Authorities*. The computers take it when they next refresh their policies, or at once with `gpupdate /force`

Edge and Chrome read this store.

#### Firefox
On Windows and macOS, recent versions accept the roots an administrator installed in the system. Elsewhere: *Settings, Privacy & Security, Certificates, View Certificates, Authorities, Import*, and tick the trust for websites. For many computers, use the `Certificates` policy of Firefox.

#### macOS
Import the file in *Keychain Access*, keychain *System*, open the certificate, then *Trust, When using this certificate: Always Trust*. In a terminal:

```bash
sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain root.crt
```

#### iPhone and iPad
1. Open the file on the device, then install the profile it brings, in *Settings*
2. Turn the root on in *Settings, General, About, Certificate Trust Settings*. Without this step it is installed but not trusted

A root sent by a device management tool (MDM) needs no second step.

#### Android
In *Settings*, search for *CA certificate* and install the file: the place depends on the brand. Chrome accepts it, but many applications ignore the roots a user adds.

#### Linux
Debian and Ubuntu (the file must end in `.crt`):

```bash
sudo cp root.crt /usr/local/share/ca-certificates/
sudo update-ca-certificates
```

RHEL and Fedora:

```bash
sudo cp root.crt /etc/pki/ca-trust/source/anchors/
sudo update-ca-trust
```

Firefox, Java and some other programs keep a list of their own.

⚠️ A root is never revoked: when it is retired, or its key exposed, remove it from every device.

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

Certificates linked by any proof of the table (a shared key, a renewal, an identity, a SID) are one entity, even when the link runs through a third certificate. A renewal that changes the key keeps that link: the renewed certificate and those of its old key record one holder. The old certificate a renewal keeps holds that link too: two certificates that each record a different identity and share only a key stay one entity when one of them renews with a new key, until that old certificate is deleted. When several entities already carry the subject (certificates issued before the option was turned on, or imported), nothing tells which of them the operator attests. A confirmed CSR signing that names a related certificate A it proves the key of (an RFC 9763 related certificate request) joins A's entity; any other confirmed issuance adds one more entity. The subject stays shared either way: renewals of its certificates are refused as they are (only a manual issuance or a CSR signing goes through, with the confirmation), so **Renew** answers `409` and automatic renewal fails for them, every day, until the certificates of the other entities are gone from the CA or the subject changes.

Turning the option on is allowed when subjects are already shared. UCM answers with how many subjects are in that case and names the first 20 of them with the serial numbers of their certificates, so that they can be reissued under distinct subjects, or left to fail their renewals knowingly, before they are due.

### Certificate Signing Requests

Open **Certificates** > **Signing requests**.

1. Click **Import** and, in the **Upload CSR** dialog, give a PEM file or paste the PEM text; or click **Generate CSR** to make a CSR with its key pair in UCM
2. Click the request's name in the **Pending** list: its details open, with its subject, names and key
3. Click **Sign**, then choose the issuing CA, the template and the validity
4. Confirm with **Sign CSR**, then download or copy the signed certificate

Signed requests move to the **Signed** list, where **Sign again**, in the request's ⋯ menu, puts one back in Pending.

**Duplicate**, in the request's ⋯ menu (named Re-key before 3.7), starts from the request with a new key: a new CSR generated in UCM, or a certificate issued at once, with the same subject fields, subject alternative names and key type. The extensions the request asked for are not carried over.

### Templates

Open **Certificates** > **Templates**. A template holds reusable certificate settings: type, subject defaults, key usage, extended key usage, name types, validity, key type and digest.

Click **Create Template** to make one, or open a template and click **Copy** in its ⋯ menu to start from it. Choose **Custom** in the source filter to list your own templates only. The built-in templates (Web Server, Email, Client Auth, Code Signing, among others) are marked System: they cannot be edited or deleted, only copied. A deactivated template is no longer offered by the Issue Certificate form or to Windows autoenrollment.

### Trust Store

Open **Certificates** > **Trust store**. It keeps trusted root and intermediate CA certificates; a certificate's chain view and exports complete the chain with a trust store certificate whose subject matches the issuer. The list shows each entry's subject, its description as its usage, its type and its expiry, and a name opens its details. **Sync** imports the operating system's trusted CAs, **Export** in the detail downloads one certificate, and **Export Bundle**, in the ⋯ menu of the page head, downloads all of them as one PEM file. The serial number and the fingerprints of an entry, under **Details**, sit in a chip with a copy button, the fingerprints in colon-separated pairs as a certificate's. An entry that contains a private key is refused: the trust store keeps certificates only. When the bundle or another export leaves out unreadable entries, a warning gives their number.

### CRL and OCSP

Open **Certificates** > **CRL and OCSP**. The page says whether the OCSP responder is active, then lists the CAs with their CRL number, publication, next update, OCSP and a state read from the CRL: **Revocations missing** when it does not list a revocation UCM knows, else its dates. A CA opens its details: regeneration and download, then the **Publication** (automatic regeneration, validity, schedule, delta CRL, deployment), OCSP and distribution point tabs. The OCSP responder is served at `https://your-server:8443/ocsp`; its URL and the CA Issuers URL are the ones embedded in issued certificates. A delegated responder certificate can sign the answers instead of the CA key.

**A CRL signed outside UCM.** For an offline CA or one whose key UCM does not hold, **Download the list** gives the serial numbers to revoke where the key is kept, then **Upload CRL** installs the CRL signed there. Its entries become revocations in UCM: a certificate it lists shows as revoked. A CRL that misses revocations UCM knows is not installed: UCM names them, and **Install anyway** installs it, after which clients accept those certificates again until a CRL lists them.

### Discovery

Open **Certificates** > **Discovery**. It scans your network for TLS certificates and matches them against the inventory.

1. The page opens on the analyses: **New analysis…** creates one with its range (hosts, IPs, IPv4 ranges), ports and a schedule
2. Run it with **Analyse now** in its details or let it run on schedule
3. Review **Found certificates**: each certificate is **In inventory**, **Not in inventory** or **In error**, and a changed certificate is flagged; the **Expiring within 30 days** and **Expired** views list those near or past their end date
4. Open **Run history** to see what a run made of each host

**What became of each host.** A run opens on its **Hosts**: the count of each outcome (new certificate, changed, unchanged, TLS failure, no answer, refused, unknown name…), then the hosts with the reason of each failure. An outcome narrows the list, the search finds a host, a name or an error, and the ⋯ menu exports the list as CSV or JSON. The hosts appear while the scan runs: the notice of a running scan leads to them, and what was read stays when a scan is cut short. UCM keeps the hosts of the last run of each analysis and of the last 20 quick scans; older runs keep their counts.

A found certificate opens on its properties, with the TLS version and cipher of the connection; **Chain** lists the certificates the server sent, **PEM** gives its text, and **Download and import** saves it or imports it into UCM, with its chain to the trust store when asked. The certificate alone is imported, never a private key, and the record reads **In inventory** at once. To take several, tick them in the list, then **Download or import…**. A certificate last read by an earlier version shows its chain and TLS version after the next scan.

The **Protocol** of an analysis or a quick scan applies to all its ports: Automatic uses STARTTLS on ports 25 and 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) and 21 (FTP) and direct TLS elsewhere; choose SMTP, IMAP, POP3, LDAP or FTP for such a service on another port. Each found certificate shows the protocol it was read with.

**Quick scan…** scans targets without saving an analysis. A DNS wildcard, an IPv6 range and an IPv4 range of more than 65,536 hosts are refused. Running scans and managing analyses requires administrator rights.

### User Certificates

Open **Certificates** > **Certificates**, then the **User Certificates** tab. It lists the mutual TLS client certificates enrolled from **My Account**: a name opens one to export it (PEM or PKCS#12), and its ⋯ menu revokes or deletes it; **Inspect the certificate** opens the certificate itself on the Certificates page, and **Export the list** saves the list as CSV or JSON. A viewer sees only their own.

---

## Enrollment

Every protocol page opens on a line that says whether the service is active or what it still lacks, with a link to fix it, then the CA that signs, the address to give to clients, the last operation and the last failure. The settings of a protocol are its last tab, with **Save** in the page head.

### ACME

Open **Enrollment** > **ACME server**, the ACME server of your network: clients obtain certificates signed by your CAs from the directory `https://your-server:8443/acme/directory`. Its tabs are **Accounts** (an account opens its orders and challenges, and **Disable the account…**, which is final, RFC 8555 §7.3.6), **Orders**, **Domains** (the domains it may issue for and their CA), **EAB credentials**, **Devices** (see [Apple devices](ADMIN_GUIDE.md#acme-device-attestation-apple-devices)), **Certificates** and **Settings** (enable it, choose the default CA, certificate profiles chosen per order with a template and a validity). A client's account key can be RSA, EC or ML-DSA.

An EAB credential limits the accounts registered with it: the domains they may order, and under **Restrictions and quotas** (at creation, or **Edit restrictions and quotas** in its details) the validation types (DV, OV, IV, EV, or *No type*), read from the template of the ACME profile, else from the CA/Browser Forum mode of the CA, else from the CA's own policy with its CPS when it is a reserved OID, the ACME profiles, and issuance limits such as 10 certificates every 10 minutes, for every type or one, from 1 second to 10 years. Every limit applies; the list shows each with its use (`3 / 10 in 10 minutes`). A type or profile left out refuses the order; a limit reached refuses it until the window moves, with the wait in the answer. These restrictions apply to the built-in ACME server, not to the ACME proxy.

### Public Certificates

Open **Enrollment** > **Public certificates** to obtain certificates from a public CA such as Let's Encrypt, ZeroSSL or HARICA: UCM is then the ACME client. **Request Certificate** places an order. With manual DNS, the order shows the TXT record to create and waits: once the record is there, **I have added the record** checks it, then UCM carries the order to the certificate. Nothing is sent to the CA before, and there is no time limit on UCM's side. The tabs are **Orders** (a DNS-01 order's DNS provider can be changed from its details, or on several ticked orders with **Change DNS provider**; the next renewal uses it), **CA accounts**, **DNS providers**, **Domains**, **ACME Proxy**, **Certificates** and **Settings**. A CA account's key can be ML-DSA if the CA accepts it; of the ML-DSA keys, Let's Encrypt accepts only ML-DSA-44.

The details of an order show its key (type and origin) and the certificate request (CSR) sent to the CA, to copy or download in PEM or DER; before the request is sent, it says when UCM creates them. Once issued, the order shows its certificate in PEM, to copy; the chain is in the downloaded file. **Copy Key** puts the private key on the clipboard without showing it, over HTTPS only; **Download with key** saves it with the certificate. Both need `read:private_keys`, are audited, and are absent when UCM does not hold the key. Public CAs generally refuse Brainpool and ML-DSA keys: the form says so beside the choice, which stays open for a private CA. When the CA refuses the request, the order shows **Request refused** with the answer of the CA and the key type sent. If the key is the reason, **Choose another key** finishes the same order with another type, without validating the domains again; an order placed with your own CSR asks for another one. UCM never changes the key by itself: the certificate in place stays, and the next renewals use the type you choose. When the answer of the CA may have another cause than the key (`malformed`, `badPublicKey`), **Send the same request again** keeps the key, and the automatic renewal does the same once a day at most. For an order that reuses the key of a certificate, choosing another key replaces that key: update what depends on it, such as TLSA records. When the CA does not find an order whose request was sent, UCM keeps the order and its key, and **Check Status** reads it again.

The proxy obtains public certificates for your own ACME clients. **Set up the proxy** sets it up in four steps (DNS provider, domains, upstream CA account, clients), described in the [Admin Guide](ADMIN_GUIDE.md#acme-proxy-setup-dialog); see [ACME proxy clients](integrations/acme-proxy-clients.md) for the clients.

### SCEP

Open **Enrollment** > **SCEP and MDM**. SCEP enrolls network devices and MDM solutions with a challenge password. While nothing is set up, the page offers **SCEP setup**. It then lists the profiles, named endpoints each with its own URL (`/scep/<segment>/pkiclient.exe`), CA, template and challenge; a profile opens its details with **Enable** or **Disable** and **Regenerate the password…**, whose new value is shown once.

The **Default profile** is the address without a profile name, `https://your-server:8443/scep/pkiclient.exe`: its details show and regenerate the challenge password of its CA. The other tabs are the **Requests** (pending ones are approved or rejected in their details), the **Intune app registrations** that let a profile validate Microsoft Intune challenges (see [Intune SCEP](integrations/intune-scep.md)), and the **Settings** tab, which enables the server and chooses the CA of that profile.

**SCEP setup** connects Microsoft Intune (Windows, iOS/iPadOS), another MDM or a network device in one dialog: the Entra app registration for Intune, the profile with its CA, template and challenge, then the values to report on the other side and the trusted certificates to download. It warns when the address of UCM is one the devices cannot reach. **Values to report**, in a profile's details, shows them again. See the [Admin Guide](ADMIN_GUIDE.md#scep-administration).

### EST

Open **Enrollment** > **EST**. RFC 7030 enrollment over HTTPS with mutual TLS or HTTP Basic authentication. The page shows the authentication accepted, the validity, the certificates issued and the requests refused, one address per CA label, and the URL of each operation under `https://your-server:8443/.well-known/est`: `/cacerts`, `/simpleenroll`, `/simplereenroll`, `/csrattrs` and `/serverkeygen`. In the **Settings** tab, enable EST and choose the signing CA, the CA labels, the credentials and the **Names a certificate may request**: its own by default, so a device that presents a certificate gets no name and no usage that certificate lacks.

### Windows enrollment (XCEP and WSTEP)

Native Windows enrollment, with policy discovery by MS-XCEP and issuance by MS-WSTEP, is set up under **Enrollment** > **Windows** (administrators), whose tabs are **Automatic enrollment**, **Active Directory** (the connectors) and **Microsoft CA** (the connections to AD CS). Enrollment is organized in profiles, one per Active Directory realm: each has its own issuing CA, template subset, Active Directory connector and keytab, and a client is routed to a profile by the realm of its Kerberos principal. The form of each profile lists what it still lacks (realm, CA, keytab, a reachable connector, a template that allows autoenrollment, the profile enabled).

**Add a forest**, in the first tab, sets up one Active Directory forest in five steps (shared settings, AD connector, profile, keytab, stations) and gives the domain controller commands composed from the service name, the realm and the account ([step by step](ADMIN_GUIDE.md#setting-up-a-forest-step-by-step)). Once no profile remains, **Withdraw Windows enrollment** turns off XCEP, WSTEP and Kerberos, clears the SPN and the flags of the templates left ticked ([Withdrawing Windows enrollment](ADMIN_GUIDE.md#withdrawing-windows-enrollment)).

### Deployment

Open **Enrollment** > **Deployment** (administrators) to push certificates and CRLs to the servers that use them.

- **Targets**: the servers UCM reaches over SSH or HTTP. **Deploy a certificate** opens the four-step assistant, which asks for the certificate at its third step.
- **History**: the last 200 deliveries, each with its certificate, its target and its result, the cause of a failure and **Retry**.
- **Automatic renewal**: whether the server renews by itself, how long before expiry, and which sources: certificates issued by the server (form, signed requests), SCEP, ACME, EST, and **Approved requests** for certificates issued through an approval. **Previous version** sets what becomes of the certificates renewals replace, for automatic renewal and as the first choice of every renewal window.

### Timestamping

Open **Enrollment** > **Timestamping**. The RFC 3161 time stamp authority: the page gives the `/tsa` URL, the certificate that signs, the policy and OpenSSL examples. In the **Settings** tab, enable it, choose the signing CA and set the policy OID (the default is a placeholder: use one from your organization's arc). A dedicated signing certificate is required by default: until one is set, the page reads **Needs a signing certificate** and `/tsa` answers 503. **Generate a signing certificate** issues one from the signing CA, with the timeStamping EKU alone and critical (RFC 3161), and selects it when no usable signer is set. Turning off **Require a dedicated TSA certificate** lets the CA certificate sign, which is not RFC 3161 compliant and which the overview shows as a warning.

### Code Signing

Open **Enrollment** > **Code Signing**. A CI signs Windows programs with a certificate of UCM, without ever holding its private key. The page leads through the first steps: the certificate, the timestamping service, the profile. Each profile then lists its API keys, with **New key**, **Disable** and why it cannot sign. The **Signatures** tab finds what was signed, by the digest of the file first. See [Code Signing](ADMIN_GUIDE.md#code-signing).

### Approvals on protocols

When a policy requires approval, an ACME finalize, an EST enrollment, a SCEP request or a WSTEP enrollment or renewal is held: the client is told the request is pending and polls, and the approval issues the certificate through that protocol. A rejection or an expiry is reported to the client as a refusal. The one exception is an ACME renewal near the end of its certificate, when every such policy has [Don't require approval for ACME renewals](ADMIN_GUIDE.md#acme-renewals-without-approval). See Approvals below.

---

## SSH

### SSH CAs and SSH Certificates

**SSH** is one entry of the menu, with three tabs: **Authorities**, **Certificates** and **Hosts**. Under **Authorities**, create user and host CAs (Ed25519, ECDSA or RSA 4096, or on an RSA or NIST ECDSA key of an HSM provider) and download a setup script that makes sshd trust the CA and a key revocation list. Under **Certificates**, issue certificates by signing a public key you paste, or by generating a key pair, with principals, a validity and extensions.

The setup script of a user CA adds its key to the ones sshd already trusts, so several CAs can be trusted on one server, and never replaces a key. It writes its lines at the top of `sshd_config`, outside any `Match` block, then checks them with `sshd -t` and `sshd -T`; when a check fails it puts the previous files back and ends with an error. When the server already trusts a CA, the script leaves `AuthorizedPrincipalsFile` as it is. `--dry-run` (`-DryRun` on Windows) shows what would change.

In the detail of an SSH certificate or an SSH CA, the serial number and the fingerprints sit in a chip with a copy button that copies the whole value, as do a critical option's command or addresses.

A key revocation list names the certificates of a CA by serial number, so UCM gives out each serial once per SSH CA, after restores, imports and changes of database as well. An installation upgraded from 2.x, or one that restored a 2.x archive, may hold two certificates of one CA sharing a serial: the list marks them **Shared serial**, and revoking one revokes them all; when one of them was already revoked, the upgrade or the restore revokes the others with it. Revoke them and issue new certificates.

An SSH CA on an HSM key keeps its private key on the token and needs the `read:hsm` permission besides `write:ssh_cas`. An HSM key backs one authority, X.509 or SSH, user or host: the key list offers only unused keys, and a key already held is refused with the name of the CA that holds it, and neither the key nor its provider can be deleted while the CA exists.

### SSH Hosts

The **SSH agent** command of a CA's **Quick Install** tab installs on a server a script that pulls from UCM every 15 minutes; UCM never connects to the server. For a user CA it keeps sshd on the CA's KRL, published at `/ssh/krl/<refid>`, so a revoked certificate is refused within minutes. For a host CA it enrolls the server: under the **Hosts** tab, create an enrollment token for the host CA and the server's host names, and run the command shown with it, as root, before the token expires; the server needs OpenSSH 8.1 or later (`ssh-keygen -Y sign`). The token is shown once and works once; the agent exchanges it for a host certificate of the server's own key, then renews it by signing a challenge with that key once 30 % of its lifetime is left.

The page lists the enrolled hosts with the state of their certificate, whether they renew, and their last KRL pull as the agent reports it. **Pause renewal** stops the renewals until resumed; **Revoke host** revokes every unexpired certificate of its key, the ones renewals replaced included, which the KRL then lists, and ends its renewals. These actions need `write:ssh`; the page needs `read:ssh`, and choosing the CA of a token `read:ssh_cas`.

---

## Governance

### Approvals

Open **Approvals**, at the top of the menu. When a policy requires approval, the operation waits until the required approvers have decided: an issue form, CSR signing, the creation of an intermediate CA, a cross-signing, a renewal, a revocation, a renewal queued by the scheduler or a protocol enrollment. One rejection stops the request, a request not decided within seven days expires, and nobody approves their own request. Administrators bypass the queue. Open requests are grouped by deadline; several can be approved or rejected together, each in turn, with the outcome of each, and a rejection needs a reason.

An intermediate CA or a cross-certificate is an issuance of the CA that signs it: the policies of that CA hold it. Nothing exists before the approval, and the request shows the levels, the name limits, the duration, the issuer, the subject and the fingerprint of the key when it already exists. When the key of the CA to cross-sign is not in UCM, the request says so: check the fingerprint with its owner. A root CA signs itself, so no policy holds it. When **Set up a PKI** stops on such a request, open it again after the approval to finish.

An approval counts for what its author may do when the request is decided: it no longer counts once the account is disabled, deleted, or has lost the right or the approver group, and enabling the account again does not bring it back. A request whose author is disabled waits, or can be rejected; it is cancelled when the account is deleted. Decided requests and their votes stay, under the names of the time, when an account, a policy or a certificate is deleted.

The request to revoke a renewed certificate lists its previous versions still valid: the approval revokes them with it.

The details and the decision window say what will be issued, read from the issuance itself: whether it is an intermediate CA (its levels, its name limits), the usages, the validity and every extension the CSR, the template or the requester brings. Usages that act for others (OCSP response signing, code signing, time stamping, smart card logon, any usage) stand out. A renewal says whether it is identical to the certificate it renews. If the template, a policy or the replacement of the CA changes these terms while the request waits, the details say what changed and earlier approvals no longer count: their authors may approve again. UCM signs nothing else than what the approver read. The SCEP requests waiting for manual approval say the same in **SCEP and MDM** > **Requests**. For a CA in CA/Browser Forum mode, a refusal of the mode is told there too, but for the CAA records, looked up when the certificate is signed.

### Key Recovery

Open **Approvals** > **Key Recovery**. It recovers the archived private key of an issued certificate under dual control. A user asks from the certificate (**Recover key**) with a reason; an approver other than the requester approves; the key is then released as a password-protected PKCS#12 file. An approval stands seven days, or the time set in **Settings** > **Security** (**Approval valid for (hours)**): the page shows when each one expires, and past that date the key needs a new request. Dual control is on by default, and every step is audited. A key that was never archived cannot be recovered.

### Policies

Open **Governance** > **Policies**. A policy governs issuance, renewal or revocation: maximum validity, allowed key types, signature schemes and hashes, name restrictions, and an approval workflow (an approval group and a minimum number of approvers). Policies are evaluated in priority order and can be scoped to CAs.

### Reports

Open **Governance** > **Reports**. The scheduled reports are grouped by their next run, and those without a schedule are folded below, unfolded while none is scheduled. A report downloads at once (CSV or JSON for a data report), and its details show its schedule, the current figure and a preview. The data reports are:

- **Certificate Inventory**: every certificate with its status
- **Expiring Certificates**: certificates expiring within a time window
- **Revoked Certificates**: certificates revoked during the period, with date and reason
- **CA Hierarchy**: the authorities and their statistics
- **Audit Summary**: the most frequent actions and the most active users
- **Compliance Status**: three checks (active certificates, expired CAs, certificates expiring within 30 days); certificate policies are not read

The PDF templates, the executive report among them, download the same way, **Build a PDF…** composes one from chosen sections, and **Schedule a report** sends any report by e-mail daily, weekly or monthly.

### Audit Logs

Open **Governance** > **Activity**. Every operation is recorded: who did what, when and from where. Search the text, choose an operation type, and open **Filters** for the dates, the user, the result and the action codes. **Export the log** downloads CSV or JSON; in the ⋯ menu, **Verify integrity** checks the log chain for tampering and **Clean up old logs…** purges old entries with a retention.

### System Logs

Open **Governance** > **Activity** > **System logs** (administrators). It reads back the server's own log without shell access: the application log, and on native installs the access and error logs and the service journal. Filter by component, level, text and date. It explains failures that never reached a record, such as a SCEP enrollment refused during validation.

---

## Administration

### Users

Open **Administration** > **Users and roles** (administrators). Its tabs are **Users**, **Groups** and **Roles**.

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

### Roles

Open **Administration** > **Users and roles** > **Roles** (administrators). Custom roles are built from a permission matrix by category; the five system roles are built in. A custom role or a group can limit the certificate, CSR, CA, private key, approval and key recovery permissions it grants to chosen CAs, in its **Scope: CA** section; an account limited in what it reads takes the built-in role **No access**. See [Access Control](RBAC.md).

### HSM

Open **Administration** > **HSM**. Providers hold CA private keys in hardware or a key service: PKCS#11, AWS CloudHSM, Azure Key Vault, Google Cloud KMS and OpenBao/Vault Transit. **New Provider** configures one, **Test** checks it and a key can be generated directly on the module. A provider never reached, whose keys are not known yet, reads **Not read yet**: test it, then sync its keys. **Sync keys** in the provider details reads the keys of the token again: it adds the new ones and removes those gone from the token, except keys a CA uses, which are kept; if the token listing fails, nothing is removed. The message gives the counts of each case. For Google Cloud KMS, each enabled version of a key is listed as a key of its own (see [ADMIN_GUIDE.md](ADMIN_GUIDE.md#google-cloud-kms-keys)). In a Docker deployment see [HSM in Docker](HSM_DOCKER.md).

**Suspended** means that the module refused the PIN or the credentials. UCM stops using it at the first refusal, because many modules lock the PIN or erase their keys after a few of them. Nothing is signed with its keys until you edit the provider to give the new PIN, or choose **Retry**, which makes one attempt after a confirmation. **Error** covers a module that cannot be reached or does not answer in time; UCM tries again after a pause, the next time it needs the module. The detail of the provider gives the cause and its date, and both cases appear in **To handle** on the overview.

**Time limit per call (seconds)**, in the provider form, is how long UCM waits for the module (15 seconds by default). The rest of UCM goes on meanwhile.

Creating a CA on an HSM key, an existing one or one generated for it, needs the `read:hsm` permission besides `write:cas` (`write:ssh_cas` for an SSH CA). Deleting the CA leaves its key in the module, where it can still sign: delete the key on this page to destroy it.

### Import and Export

Open **Administration** > **Import and export** (administrators). The list on the left chooses the operation: **Import** takes certificates from files or from OPNsense (Smart Import detects the file type, and reads the files of a ZIP, TAR or TAR.GZ archive), **Export** downloads bundles and **Bulk Actions** acts on many items at once.

An archive added to Smart Import is one file of the list. The server opens it in memory and reads each `.pem`, `.crt`, `.cer`, `.key`, `.csr`, `.p7b`, `.p7c`, `.der`, `.p12` or `.pfx` file inside, in any folder, as if it had been added alone; the preview names a file as `archive.zip/folder/file.pem`. Its password field is for the encrypted keys and PKCS#12 files inside. Other files and links are named in a warning and left out. The whole archive is refused, with the reason, when it is damaged, when an entry is encrypted or uses a compression method other than deflate, when a `.zip`, `.tar.gz` or similar file inside, or one named as a certificate or a key, is another archive, or when it holds nothing to import. One import takes 5 MB of files once unpacked and 1000 files, archives included. The archives as sent are limited to 5 MB too, and a binary file (DER, PKCS#12) counts for its size in base64, a third more than on disk.

A CA certificate with the name of a CA already in UCM but another key does not replace it: Smart Import adds it as a second CA. An import through the API is refused, unless it asks to replace the key with `replace_key=true` (see [API Reference](API_REFERENCE.md)).

### Certificate Tools

Open **Administration** > **Tools**, the last entry of the menu, open to every account:

- **SSL Checker**: test the certificate of a remote server, list the chain it presents, download the certificate (PEM or DER, the chain in PEM) or import it into UCM. **Protocol** opens STARTTLS first for a mail, directory or file server: Automatic does it on ports 25 and 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) and 21 (FTP), or choose the protocol for another port. For a list of hosts, **Save the certificates of the list** downloads them as one ZIP or imports them at once after a confirmation that lists every CA bound for the trust store, and **Keep the current results** adds the next check to the list instead of replacing it
- **CSR Decoder**: inspect the subject, names, key type and extensions of a CSR
- **Certificate Decoder**: view all the fields of a PEM certificate
- **Key Matcher**: verify that a key, a certificate and a CSR match
- **SSL Converter**: convert between PEM, DER, PKCS#12 and PKCS#7

In the results of the checker and the decoders, the common name, the serial number (in octets) and the fingerprints sit in chips that copy them whole, as described in [Copying a value](#certificates).

### Settings

Open **Administration** > **Settings** (administrators). One section shows at a time; the list beside it holds four groups:

| Group | Sections |
|-------|----------|
| **Instance** | **General**, **Appearance**, **HTTPS** |
| **Security** | **Security**, **Single sign-on** |
| **Alerts and logs** | **E-mail and alerts**, **Webhooks**, **Audit and log export**, **Certificate Transparency** |
| **Maintenance** | **Backup**, **Scheduler**, **Database**, **Updates and about** |

**Find a setting** opens the section that holds a setting from a word of its name. A change waits for the **Save** of its section, shown in the page head with what changed; leaving with changes pending asks whether to keep editing, discard or save. A test, an import or a list (providers, webhooks, backups) acts at once.

- **Backup** says when the last backup was made, or that there is none, then offers **Create Backup** and **Restore from a file**. An archive holds neither the keys kept in an HSM nor the audit log. The archives are kept on the server and are lost with it: download the ones you keep to another place. In HA mode they are stored in PostgreSQL.
- **Scheduler** shows the scheduled tasks, with their last run and a **Run now**.
- **Updates and about** installs updates (in HA mode on DEB and RPM, the nodes one at a time) and shows system information and, for administrators, **Check FIPS readiness** and **Check profile** (the compliance profile check), which list what would be refused and change nothing; **Default profile for new CAs** sets the profile a CA receives when none is chosen.

Windows enrollment, deployment and automatic renewal are not settings any more: see [Windows enrollment](#windows-enrollment-xcep-and-wstep) and [Deployment](#deployment).

---

## Single Sign-On (SSO)

UCM supports external identity providers for authentication:

- **LDAP / Active Directory**: Bind-based authentication with group-to-role mapping
- **OAuth2**: Google, GitHub, Azure AD, or any OpenID Connect provider
- **SAML 2.0**: Enterprise identity providers (Okta, Azure AD, ADFS)

Configure SSO in **Settings** > **Single sign-on** (administrators only). Each provider type supports automatic role mapping based on group membership. **Configure** opens a five-step wizard that saves the provider disabled, tries a real sign-in (for LDAP, a read of a named user) and sets the role rules from the groups received before it activates the provider; **Resume setup** reopens it on a provider still disabled.

---

## My Account

Open **My Account** from the account menu (your initials, right end of the top bar). It is one page, and the list on its left goes to each section: **Profile** (name, e-mail, account information), **Security** (password, two-factor authentication, security keys, client certificates for mutual TLS) and **API Keys** (create a key with a scope, optionally expiring, and revoke it). The **Language** is chosen in the account menu, in the Profile section and on the sign-in page.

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

A passwordless login and a security key unlock require user verification: the key must check that you are you (PIN, fingerprint, face) and say so, or the login is refused. A key without a PIN or biometric still answers the second step after a password.

### Changes that sign out your other sessions

Enabling or disabling 2FA, regenerating recovery codes, adding, removing, enabling or disabling a security key, and turning **Security key as second factor** on or off sign out every other session of your account, as a password change does. The session you make the change from stays open.

Pages that ask for your current password (password change, turning off the security key as second factor) refuse it for a while after too many wrong tries, the right one included, with the same limit and duration as the login's second step. Signing in again is not blocked by it.

---

## Themes

The account menu holds two lists picked apart, as the sign-in page does: the **Theme**, **Instance theme** or one of seven families, and the **Mode**, **System** (follows your OS light/dark preference), **Dark** or **Light**. System follows the OS in any theme. The families place everything at the same spot:

- **Atelier**: flat, its state pills on a tinted ground.
- **Aurore**: a drifting aurora along the top of the page and its right edge, seen through glass panels, its gradient under the active tab, the sorted column and beside the open row, a glow around the focus ring and module icons coloured by family.
- **Sunset**: warm dusk, a sky from plum to brick in the top bar, rounded buttons and fields, the selection in an orange gradient.
- **Métal**: graphite and brushed steel, monochrome, buttons and table headers in a steel gradient, tight corners.
- **Verre**: frosted glass panels over a slowly drifting coloured ground. Where the browser cannot blur, or when the system asks to reduce transparency, the panels are opaque.
- **Encre**: paper and ink, serif titles, double rules, no rounded corner, the selection as a highlighter.
- **Phosphore**: a terminal, monospaced type, reverse video for the active tab and the primary button; in light mode, listing paper.

**Instance theme** follows the theme an administrator set for this server (**Settings** > **Appearance**, **Instance theme**), which the sign-in page shows too; choosing a family or a mode yourself always wins over it. An account set to Orange Sunset in an earlier version opens in Sunset; Purple Night and Gray open in Atelier, with the light, dark or system mode kept.

The choice is saved with your account and follows you to every browser.

---

## High Availability

UCM can run on two or more nodes that share one PostgreSQL database, started with `UCM_HA=1`. Sessions and locks live in the database and a single node, the leader, runs the scheduler; the foot of the side menu names the node you are on and its role. Requirements, the three deployment methods and what is refused in HA mode are in [High availability](HA.md).

---

## FIPS Mode

An instance started with `UCM_FIPS=1` enforces FIPS mode, in force only while the cryptographic libraries run on an active FIPS provider; otherwise it refuses to start. The `-fips` Docker image provides that module. In FIPS mode the algorithms the module does not approve are not offered (Brainpool curves, for example, and ML-DSA or EdDSA when the module does not approve them), and Argon2id backups cannot be restored. Kerberos to a Microsoft CA (certsrv and the WinRM channel) and the Kerberos binding of Windows autoenrollment are allowed only when UCM accepts the Kerberos library: on RHEL that needs the `FIPS:AD-SUPPORT` crypto subpolicy, which your FIPS auditor must accept, and KRB5KDF then runs outside the module, as the readiness check warns; the Docker images' library does its own cryptography, so FIPS mode refuses them there. Windows clients renew their certificates through the Certificate policy (`/ADPolicyProvider_CEP_Certificate/service.svc`). Before switching, **Settings** > **Updates and about** > **Check FIPS readiness** lists what FIPS mode would refuse on the instance, with a remedy for each.

---

## Mobile Usage

On a phone the menu button of the top bar opens the menu over the page, the details of an item cover the screen, the ⋯ menus open from the bottom, and the save bar of a form stands at its foot.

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

1. Read the first line of its page: it says what is missing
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
