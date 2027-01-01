/**
 * Help content for all UCM pages: v2.50
 * Each entry: { title, subtitle, overview, sections[], tips[], warnings[], related[] }
 * Section: { title, icon, content?, items?[], definitions?[], example? }
 * Item: string | { label, text }
 */

import {
  TreeStructure, Certificate, FileText, ClockCounterClockwise,
  ShieldCheck, Key, Users, Gear, Database, Lock, Globe,
  ListChecks, CloudArrowUp, HardDrive, UsersFour, Fingerprint,
  ArrowClockwise, Wrench, Stack, Robot, Gavel, CalendarBlank, FilePdf,
  WindowsLogo, UserSwitch, Clock, UserPlus, ShieldWarning
} from '@phosphor-icons/react'

export const helpContent = {

  // ===== DASHBOARD =====
  dashboard: {
    title: 'Overview',
    subtitle: 'What needs action, and the state of the PKI',
    overview: 'What waits for you, then a strip of figures with three counts under it, then the cards of the overview over the live data of your PKI, in the order and selection you choose. Each card loads on its own and shows its own loading, empty, error or missing-permission state. Every figure that has a list opens the certificate list filtered to exactly the certificates it counts.',
    sections: [
      {
        title: 'Cards',
        icon: ListChecks,
        items: [
          { label: 'Figures', text: 'Certificates (the inventory, its issuances per day over 30 days and the active ones), the items to handle while their card is hidden, the certificates expiring within 30 days (the next 30 UTC days in weekly columns, the busiest day named, those already expired under it), and the ACME, SCEP and EST failures of the current UTC day (14 days in columns and the gap with yesterday); pointing at a figure or focusing it shows its details; the items to handle bring their card back, the failures show the Automation health card, one row per protocol. Under them, the pending signing requests, the revoked certificates and the SSH certificates, each opening its list' },
          { label: 'First steps', text: 'On an empty instance, an administrator sees three steps above the figures (a root CA, an issuing CA, a protocol), each leading to its screen; Later folds them into one line that keeps the progress, Resume brings them back' },
          { label: 'To handle', text: 'The interventions by urgency, critical first, six shown and Show the others for the rest; each row gives the name and its type, the cause, a short delay with the exact date under it, and a button: Renew, Retry or Publish now where UCM can act, Review, View the CA or Open otherwise. What UCM could not do stays with its cause until it is settled: an automatic renewal, a deployment, an order to a public CA, a revocation not published. Chips filter by type with their totals, and what only needs watching, or a right your account does not hold, is folded apart; an approval gives its object and who asked; a deadline still to come carries a bar that empties over its last 30 days' },
          { label: 'Automation health', text: 'Per protocol (ACME, SCEP, EST) the last operation, 30 days of bars, successes rising and failures dropping, and the success rate; the ACME rate opens To handle on ACME, a day with ACME failures opens the Activity page on that day\'s failed ACME operations. Under them, the services in default only (TSA signer, scheduler and, with the right to read settings, email, webhooks and auto-renewal); one line counts the protocols without operation and the services with nothing to report, a click shows them' },
          { label: 'Hierarchy', text: 'At most ten authorities, one column per root: each root with its offline mark, CRL and cross-signing, each authority below with its CRL, OCSP and its issuances over 7 days; each authority opens its page, Explore opens them all' },
          { label: 'Expiry horizon', text: 'The expirations to come over 30 days, 90 days or a year: one column per UTC week, the automatic renewals below and the manual ones hatched above, then a calendar of days shaded by count, a diamond where an authority or a signer expires; a day or a week shows its count and first certificates beside it and opens the Certificates page on exactly that interval' },
          { label: 'Compliance', text: 'The average score as a ring with its grade and the grades A+ to F, then one gauge per rule (RSA keys of at least 3072 bits, server validity of 398 days at most, safe signature hash, complete chain, private key kept in UCM) with its conforming share and count; a rule opens the list of its gaps' },
          { label: 'Latest operations', text: 'The latest operations on a timeline grouped by day, each with the icon of its family, who did it and when; successive sign-ins of one user fold into one line; with the audit permission, an operation opens the audit log searched on it and See all opens the whole trail; All, PKI and Access keep every operation, the PKI ones, or the sign-ins and accounts' },
          { label: 'Issuances by source', text: 'The certificates issued and renewed per UTC day over 7, 30 or 90 days, stacked by source (ACME, SCEP, EST, WSTEP, import, manual), with the total, its gap with the period before and the automated share; a day opens the Certificates page on the certificates created that day' },
          { label: 'Authorities and HSM', text: 'Six tiles at most, the authorities in alert first, then the most active, then the HSM modules: an authority with its state, algorithm, key guard, validity spent, CRL, OCSP and issuances over 7 days, a module with its state, keys, authorities served and last test, which Test runs again' },
          { label: 'Revocation coverage', text: 'The share of active authorities whose CRL is current, the whole split into current, to publish and without distribution point, then the authorities to publish first, each with Publish where it can sign a CRL' },
          { label: 'Revocations per day', text: 'The certificates revoked per UTC day over 7, 30 or 90 days, one column per day with the busiest one labelled, and their total over the period; pointing at a day, or focusing the chart and pressing the arrow keys, shows its count; Revoked certificates opens the certificate list filtered on Revoked' },
        ]
      },
    ],
    tips: [
      'Open Cards to show, hide and reorder the cards or apply the Operator or Manager preset; the menu of a card folds it at the foot of the page; the layout is saved with your account and follows you across browsers',
      'The menu of a card hides it or opens the Cards dialog; a hidden To handle card comes back when a figure or another card asks for it',
      'On the certificate list, filters coming from the overview appear as chips; remove one with its x',
      'The menu of a card with a chart shows its figures as a table, which Download as CSV saves; on a chart, the arrow keys read one day at a time and Escape closes the tooltip',
    ],
    related: ['Certificates', 'CAs', 'Settings']
  },

  // ===== NAVIGATION =====
  navigation: {
    title: 'Navigation',
    subtitle: 'The side menu and the top bar',
    overview: 'The menu on the left lists the pages you may open, in titled groups; the current one is marked. The top bar holds the search, the notifications, the help and your account.',
    sections: [
      {
        title: 'Side menu',
        icon: ListChecks,
        items: [
          { label: 'Counts', text: 'Approvals counts the requests you may decide, Certificates those to renew by hand; a count goes down when the work is done, not when you look at it' },
          { label: 'Tabs', text: 'Pages that go together share one entry and stand as tabs under their title: Certificates and User certificates, Approvals and Key recovery, Activity and System logs, Users, Groups and Roles, the three SSH pages' },
          { label: 'Fold', text: 'The button at its top folds it to its icons, each named on hover and on focus; the choice follows your account. Under 1200 px wide it folds by itself, and the button opens it whole over the page' },
          { label: 'Phone width', text: 'The menu button of the top bar opens the menu over the page; a page chosen, Escape or a tap beside it closes it' },
        ]
      },
      {
        title: 'Detail panel',
        icon: Stack,
        items: [
          { label: 'Place', text: 'A row opens its detail beside the list, or over it when the list would lose its main columns; another row takes its place. Drag its edge, or use the arrow keys on it, to set its width' },
          { label: 'Panel options', text: 'Its ⋯ menu puts the panel under the list; for a certificate or a request it also detaches it into a window, and a certificate can be kept open as a tab beside the next. Place and size follow your account' },
          { label: 'Close', text: 'The cross, Escape or the browser\'s Back closes it, and the row, the filters and the focus are as you left them' },
        ]
      },
      {
        title: 'Search and shortcuts',
        icon: Stack,
        items: [
          { label: 'Search', text: 'Press Ctrl K (Cmd K on macOS) or select the search field to jump to any page of the menu you may open (listed under its menu name, its menu group as the hint), run an action (Issue New Certificate opens its form), open a tab of the ACME, SCEP, EST and TSA pages by typing its name (ACME: DNS providers), or find a certificate, an authority, a user, a template, an ACME account or a SCEP profile. Down Arrow moves from the field to the results, Up Arrow from the first result back to the field, and Enter in the field opens the first result. An object found opens in the detail of its page; a revoked or expired certificate carries its state badge, as in the certificate list' },
          { label: 'Address', text: 'The object open in a page\'s detail dock and its section are part of the address: a reload or a shared link reopens them, and the browser\'s Back closes the dock' },
          { label: 'Help', text: 'Press ? outside a text field, or select the help button of the bar, to open the help of the current page' },
          { label: 'Column widths', text: 'In a list, drag the line between two column headers, grabbed on either side of it, or focus it with Tab and use Left and Right Arrow (Shift for larger steps, Escape to cancel), to set a column\'s width; a double-click or Delete returns it to its automatic width, the width is kept in this browser for each list, and Reset columns, in the footer of the list or in the Columns dialog of the certificates, clears them all' },
          { label: 'Guide', text: 'Open in a new tab, at the top of the help, opens the whole guide on the chapter of the page, beside the console; Guide in the search does the same. The guide lists every chapter at the left and the sections of the chapter read under On this page, searches all of them, and prints a chapter or the whole guide' },
        ]
      },
      {
        title: 'Account menu',
        icon: Users,
        items: [
          { label: 'Account', text: 'Your initials beside your name, role and login, then what the server knows of your session, read again each time the menu opens: e-mail, sign-in method (with the SSO or LDAP provider), two-factor authentication on or off and its methods, inactivity lock and end of the session; then My account, Settings (for who may open it) and, set apart, Lock and Sign out. The language, the theme and its mode are chosen there too, as on the sign-in page; Settings is also in the side menu and the search' },
        ]
      },
      {
        title: 'Session',
        icon: Clock,
        items: [
          { label: 'Warning', text: 'Five minutes before the inactivity timeout, a banner shows the time left; Extend keeps the session and says for how long, other activity no longer does' },
          { label: 'Lock', text: 'At the end the session locks: the server keeps it for your account only and serves nothing more, and nothing of the console stays open behind the screen' },
          { label: 'Lock now', text: 'Lock in the account menu, or Alt+Shift+L (Option+Shift+L on a Mac) outside a text field, locks the session and the screen at once, which says the session was locked rather than expired; every tab of the browser locks with it' },
          { label: 'Unlock', text: 'The lock screen offers together the ways your account has: its password (then its second factor, as at sign-in), Unlock with the certificate when it has a client certificate, Unlock with a security key when it has one. Nothing else reopens the session: neither a client certificate the browser presents by itself nor an SSO sign-in. With a client certificate the lock protects only as well as the certificate itself, since the same certificate unlocks: keep it on a smart card with a PIN, or in a certificate store that asks before using it' },
          { label: 'Return', text: 'Unlocking comes back to the page that was open; Sign in with another account signs out first and starts afresh. A session that ended meanwhile asks to sign in again with the same account' },
        ]
      },
      {
        title: 'Theme and mode',
        icon: Stack,
        items: [
          { label: 'Choose', text: 'The account menu holds two lists chosen apart: the theme, Instance theme or one of seven families (Atelier, Aurore, Sunset, Métal, Verre, Encre, Phosphore), and the mode, System, Dark or Light; System follows your device in any theme' },
          { label: 'Instance theme', text: 'Follows the theme an administrator set for this server, which the sign-in page shows too, so a lab server is told from production at a glance; a family or a mode you choose yourself always wins over it. Administrators set it under Settings, Appearance and Language, Instance theme' },
          { label: 'Saved', text: 'The choice is the one under Settings, Appearance, and follows you to every browser' },
        ]
      },
      {
        title: 'Notifications',
        icon: Stack,
        items: [
          { label: 'Bell', text: 'The count is the number of unread items in the panel: critical items and approvals (each with its object and who asked) from the overview queue, and failed scheduled backups, failed restores or revoked sessions from the audit log' },
          { label: 'Order', text: 'The panel groups the items by day, newest first: today, yesterday, then the date' },
          { label: 'Actions', text: 'A failed ACME renewal offers Retry and a CRL to publish offers Publish, for who may do it; the other items only open their page' },
          { label: 'Rights', text: 'You only see items from sources you may read; a source you have no right on shows nothing' },
          { label: 'Read', text: 'Mark an item or all of them read; the marks are saved with your preferences, and an item that resolves leaves the panel' },
          { label: 'Keyboard', text: 'Escape closes the panel wherever the focus is and returns to the bell; a click outside or another menu of the bar closes it too. One menu or panel of the bar is open at a time: opening another, the help or the search closes the one open. After Mark read the focus stays on the line, after Mark all read it goes to the title' },
          { label: 'Open', text: 'Open goes to the page of the item and marks it read; approvals are decided on their own page' },
          { label: 'Email', text: 'For who may read the settings, the foot says whether email notifications are really sent: on only once the mail server is set up too; it links to the settings' },
        ]
      },
      {
        title: 'High availability',
        icon: Stack,
        items: [
          { label: 'Nodes', text: 'In high availability mode the foot of the side menu shows the nodes, or how many stopped sending heartbeats, and the node you are on; select it to list the nodes' },
          { label: 'Degraded', text: 'When a node stops sending heartbeats, a banner says so and what still works: reading and issuing on the nodes that answer, scheduled tasks on the leader node' },
          { label: 'Maintenance', text: 'During a cluster maintenance, a restore for instance, the server refuses every write: the banner says until when, and the write buttons of every page are disabled with that reason' },
          { label: 'Offline', text: 'When the network is lost, a banner says so: reading continues with the data already loaded, the write buttons of every page are disabled, and they come back by themselves with the network' },
          { label: 'Live connection', text: 'When the live connection to the server is lost, an icon says so after the service state, at the foot of the side menu; select it to reconnect' },
        ]
      },
      {
        title: 'Detached windows',
        icon: Stack,
        items: [
          { label: 'Service', text: 'The foot of the side menu says whether the service answers, its version, and a backup, a restore or an audit chain check running; each leads to its page' },
          { label: 'Detach', text: 'Detach into a window, among the tools or in the options of the detail of a certificate, an authority or a request, opens it in a window over the page. Several windows stay open at once, across pages, until you close them or sign out; none opens on a phone' },
          { label: 'Move and resize', text: 'Drag the title bar to move a window, and an edge or a corner to resize it. With the keyboard, focus the move button at the start of the title bar: the arrow keys move the window, Shift with the arrow keys resizes it. A window stays inside the browser window, and keeps its place and size for the session' },
          { label: 'Maximize', text: 'The maximize button of the title bar, or a double-click on the bar, spreads the window over the page beside the menu and under the top bar; maximized, it neither moves nor resizes. The same button, or another double-click, gives back its place and size. Each window keeps its state for the session, the comparison window too' },
          { label: 'Front and close', text: 'The window you click or move the focus into comes in front; the list of windows at the foot of the side menu brings one back in front. The cross, or Escape while the focus is in the window, closes it' },
        ]
      },
      {
        title: 'First run',
        icon: Stack,
        items: [
          { label: 'Initial setup', text: 'On an instance without any CA nor certificate, administrators see the Initial setup assistant on the overview and on the certificate list: a root, an issuing CA, a protocol. Until its steps are done, the empty certificate list and the empty Authorities page offer Open the setup assistant' },
          { label: 'Steps', text: 'Each step opens the screen that does it, and is ticked once what it creates exists' },
          { label: 'Later and Hide', text: 'Later folds the card into one line and Resume opens it again; Hide closes a finished setup, which is not shown again' },
        ]
      },
    ],
    tips: [
      'The menu, folded or whole, follows you to every browser and device you sign in from',
      'A page you have no right to open is left out of the menu; it comes back with the right',
    ],
    related: ['Overview', 'Certificates', 'Settings']
  },

  // ===== CERTIFICATE AUTHORITIES =====
  cas: {
    title: 'Certificate Authorities',
    subtitle: 'Manage your PKI hierarchy',
    overview: 'Create and manage Root and Intermediate Certificate Authorities. Build a complete trust chain for your organization. CAs with private keys can sign certificates directly.',
    sections: [
      {
        title: 'Views',
        icon: TreeStructure,
        items: [
          { label: 'Tabs', text: 'All, Roots, Intermediates and Expired, each with its count, then Offline, Revoked and Awaiting certificate when there are some. The tab is part of the address' },
          { label: 'Tree view', text: 'The trust hierarchy, opened by default beside the panel of the selected authority: each root with its sub-authorities on its right, folded beyond the first level. A node shows its state, its certificates and its sub-authorities; a dotted line joins a CA to the one that cross-certified it. Roots without a sub-authority take one line each, and those without a certificate either fold into one group once there are many' },
          { label: 'Keyboard', text: 'In the tree, the arrow keys move, right and left unfold and fold, Enter or a click selects the CA and shows it in the side panel; the selected CA is part of the address' },
          { label: 'Search', text: 'Filters the tree and the list on the name, the common name and the subject; the tree keeps the branch that leads to each match' },
          { label: 'Side panel', text: 'Beside the tree (under it on a phone): identity, key, issuance and revocation of the selected CA, its issuer, sub-authorities and cross-certificates as links, its CRL (number, published, next update, a warning a day ahead) and whether its OCSP responder is active. Under the name, a bar that stays in view while the panel scrolls holds the main action (Issue, Restore CA when the CA is offline, Upload certificate while it awaits its certificate) and Certificates, the list of what it issued; Other actions (⋯) holds the rest: Download the chain, export, CSR, duplicate, revoke, take offline, template pins, delete. The other details (constraints, extensions, fingerprints, PEM, metadata) are folded below. A CA opened from another page (a certificate chain, the command palette, an approval) opens here' },
          { label: 'List view', text: 'Flat sortable table beside the side panel, 25 authorities a page (10, 50 or 100 on choice): one action per row (download the certificate) and a chevron that shows the CA in the panel; on a phone each CA is a card, opened by a tap anywhere on it' },
          { label: 'Selection in the list', text: 'In the list view (the tree has none), tick authorities to Export PEM or Delete them together, as in Import and export. Delete needs delete:cas on every CA. Ticked sub-CAs are sent before their parents, so a root goes with the intermediates ticked with it; a report names each CA the server refused, with its reason. A search or a tab drops from the selection the CAs it hides' },
        ]
      },
      {
        title: 'Actions',
        icon: Certificate,
        items: [
          { label: 'Create CA', text: 'One button; the dialog chooses a self-signed root, an intermediate signed by a parent CA, or a CA signed by an external CA (CSR)' },
          { label: 'Duplicate', text: 'In Other actions (⋯) of the side panel, offered to whoever may create a CA (write:cas): opens Create CA prefilled from the CA (type, parent while it can sign, subject without its common name, key type and size, HSM provider while it is connected, validity, path length, name constraints, CA name in URLs, digest, RSA scheme, compliance profile, key usage, serverAuth, and the policy constraints, inhibitAnyPolicy and SIA addresses). The common name is left empty: RFC 5280 allows two CAs with the same name, but many clients then build the wrong chain. A new key is always generated; the serial number, key identifiers, signature and dates are never copied. CDP, OCSP, AIA, the CPS and the other settings of the CA details are set again on the new CA, and a notice above the form lists what was not carried over. A revoked, expired or keyless CA can be duplicated too' },
          { label: 'Prefill from a file', text: 'At the top of Create CA: choose or paste a CA certificate (PEM or DER; a .p12, .pfx or .key file is refused, and of a PEM only its certificate blocks are read) to prefill the form under the rules of Duplicate, the common name left empty. Nothing is stored. A file carries no compliance profile and no HSM key; the parent is chosen when the file\'s AKI is the SKI of a CA you may read that can still sign (it holds its key and is neither expired, revoked, under a revoked CA, offline nor waiting for its certificate), else left empty and said in the notice. Of a file holding several certificates the first is read, and the notice says so. A certificate that is not a CA\'s is refused: it prefills Issue a certificate' },
          { label: 'Import CA', text: 'Import existing CA certificate (with or without private key)' },
          { label: 'Export', text: 'PEM, DER, or PKCS#12 (P12/PFX) with password protection' },
          { label: 'Revoke', text: 'Revoke an intermediate CA from its parent: published on the parent\'s CRL and OCSP, and the CA can no longer sign (permanent)' },
          { label: 'Chain Repair', text: 'Fix broken parent-child relationships automatically. Its strip shows by itself when a CA is orphaned, a record waits for its repair or a repair runs; otherwise Chain Repair, in the ⋯ menu of the page head, opens it' },
          { label: 'Import private key', text: 'Attach the private key of a CA that holds only its certificate, so it can sign' },
          { label: 'Use a key from the HSM', text: 'For a CA imported without its key whose key stayed in an HSM: choose the provider, then one of its keys whose public key is the certificate\'s. Before the CA uses it, UCM checks that the certificate verifies a signature made by the chosen key; a key another CA holds is shown but cannot be chosen' },
          { label: 'Key and validity', text: 'RSA-3072 by default, local or HSM. Validity of 1, 2, 3, 5, 10, 15 or 20 years, Custom (days), or Without expiry for a root or an intermediate under a CA without expiry, outside the CA/Browser Forum mode (notAfter 9999-12-31, RFC 5280). An RSA-2048 CA that would outlive 2030 is flagged: ANSSI accepts RSA-2048 until the end of 2030, ETSI TS 119 312 until the end of 2026' },
          { label: 'Post-quantum (ML-DSA)', text: 'ML-DSA-44, ML-DSA-65 or ML-DSA-87 (FIPS 204, NIST levels 2, 3 and 5), generated in software or on an HSM provider that holds ML-DSA; in FIPS mode only a software key, offered when the FIPS module approves ML-DSA (the -fips Docker image does). An ML-DSA key signs without a separate digest, so the CA, its CRLs and its OCSP responses have no digest to choose. An ML-DSA CA can sign RSA or EC certificates, and an RSA or EC CA can sign an ML-DSA intermediate' },
          { label: 'EdDSA (Ed25519, Ed448)', text: 'Ed25519 or Ed448 keys for a root, intermediate or external CA, in software only (no HSM provider signs EdDSA) and hidden in FIPS mode unless the FIPS module approves EdDSA (the -fips Docker image does). Like ML-DSA, an EdDSA key signs without a digest, and the hierarchy can mix with RSA, EC or ML-DSA. Browsers, Windows (CryptoAPI/CNG) and SCEP clients do not accept what an EdDSA CA signs, whatever the leaf key: reserve it for OpenSSL, Go or Java 15+ consumers. SCEP and XCEP refuse such a CA' },
          { label: 'EdDSA import (v2.251)', text: 'An Ed25519 or Ed448 CA key can be imported with its certificate, or afterwards with Import private key' },
          { label: 'Default digest (v2.251)', text: 'Under a P-384 or P-521 CA, what is signed without a chosen digest (EST, SCEP, WSTEP, Sign CSR, the issue form, ACME orders without one, CRLs) uses SHA-384 or SHA-512; the policies bound the certificates, not the CRLs. CRLs already issued are unchanged: the next one follows' },
          { label: 'No private key (v2.247)', text: 'A CA held without its private key is marked No private key, with an Import private key action. The CA pickers say how many CAs they leave out because they cannot sign' },
          { label: 'Name constraints', text: 'Advanced Constraints (RFC 5280): permitted and excluded subtrees (DNS, IP range, email) limit the names the CA may certify. For an externally-signed CA they are set by the signing CA' },
          { label: 'RSA signature scheme', text: 'PKCS#1 v1.5 by default, or RSA-PSS (salt as long as the hash) for an RSA CA with a local, PKCS#11 or OpenBao key. It applies to the certificates, CRLs, OCSP responses and SCEP replies the CA signs; timestamps stay PKCS#1 v1.5, the scheme openssl ts -verify checks. "Sign with RSA-PSS" in the CA details switches an existing CA either way: certificates already issued keep their signature' },
          { label: 'Compliance profile', text: 'ANSSI, BSI or EU ACM: rules aligned with a reference text bind what the CA issues (key types, digests, RSA scheme, date horizons, and for EU ACM an HSM-held CA key). Pick one at creation (an intermediate CA is offered its parent profile, otherwise the default set in Settings, About). On an existing CA, the field in the details attaches, changes or removes it: the profile check runs on that CA first, its findings are listed, and you confirm that the rules apply to future issuance only, nothing already issued is re-signed. Needs write:cas, and admin:system to attach or change' },
          { label: 'Issuance pickers', text: 'Hide from issuance, in the CA details, keeps a CA (a root, typically) out of the CA lists of Issue Certificate, Sign CSR, the bulk signing of CSRs and the user mTLS certificates (My Account, Users & Groups) and the TSA signing certificate. A link under those lists, Show hidden CAs, brings it back when needed, and a CA already chosen stays listed. Protocol settings (ACME, EST, SCEP, XCEP/WSTEP), the parent of a new CA and cross-signing still list it. Needs write:cas' },
          { label: 'Name and description', text: 'Edit, beside Display name in the CA details, changes the name UCM shows for the CA everywhere (tree, lists, pickers, protocol settings, audit entries from then on) and a free-text description of up to 1000 characters. The certificate is not touched: its subject keeps its Common Name. The CA import, the certificate import of a CA and the smart import take both too, the CN being the default name, and a re-import keeps the name given since. Both come back from a backup, and each change is audited with the old and new values. Needs write:cas' },
          { label: "Tag", text: "A free word per CA (a client, a site, production, test; 64 characters at most) that sorts the CAs and the certificates in lists. It grants and removes no right, and never enters a certificate, a CRL or an issuance decision. Set it when creating the CA, with Edit beside Display name, or in Smart Import for the CAs it creates (a CA already here keeps its own). A CA without a tag takes that of its nearest tagged parent, at once when that one changes: the details then read Inherited from a parent CA. Prod and prod are one tag, stored in the spelling another CA already gives it. Once a CA carries one, both views show it and the toolbar filters by tag, or by none; the filter is part of the address. Needs write:cas to change" },
          { label: 'Unique subject', text: 'Enforce, in the CA details, makes the CA refuse a certificate whose subject (RFC 5280 §4.1.2.6) a certificate of another entity already carries under it, valid, expired, revoked or superseded alike: a name once certified stays bound to its entity. The same entity is recognised by the same public key, by a renewal of one of its certificates (renew, automatic renewal, EST simplereenroll, SCEP RenewalReq, WSTEP renewal), by the same ACME account or the same Windows SID. An empty subject, CA certificates and the services UCM certifies for itself are not checked. Issue Certificate and Sign CSR then name the certificate holding the subject and offer Issue to the same entity: the operator attests that the new certificate is for the entity that already carries the subject, the certificate joins that entity (the old and the new one then renew as usual, automatic renewal included) and the audit log records the attestation; protocols get no override. A subject several entities already carry (shared before the option was turned on, or imported) stays shared: nothing tells which entity is meant, so its renewals are refused as they are and its automatic renewal fails; only Issue Certificate and Sign CSR go through, with that confirmation. Turning the option on is allowed with subjects already shared: their count and the first of them are shown. Off by default. Needs write:cas' },
          { label: 'Short certificates', text: 'In the CA details: a certificate of 7 days or less issued by the CA carries no CRL or OCSP pointer (noRevAvail, RFC 9608) unless Keep pointers is on, an exemption for clients that require one. CAs created before 3.7 have it on' },
          { label: 'Unverifiable parent', text: 'A CA whose parent\'s key UCM cannot check (SLH-DSA, GOST) is imported without a parent. Its details name the probable parent (same subject as its issuer, same key identifier when both carry one) and the algorithm; Link to this parent asks for an explicit confirmation, checks everything again and records who confirmed it and when. Chain repair keeps the link, a re-import too while that CA is still the probable parent, and Withdraw the link removes it. A signature that does not verify is never linked. Needs write:cas' },
          { label: 'Set up a PKI', text: 'Set up a PKI, in the page head and on the empty page (the first-run card of the overview leads there too), builds a first hierarchy in one dialog of four steps: the protocol address every CRL, OCSP and AIA pointer starts with (set there with write:settings and admin:settings), the root, the issuing CA, then a check of what the issuing CA\'s certificate actually carries. The root\'s pointers must be on before the issuing CA is created: its certificate copies them once, when it is signed, and only a new issuing CA can carry a pointer turned on afterwards. The button of each step says what it saves; closing keeps what was created and a reopening picks it up. An HSM key, a CA signed by an external CA or advanced settings go to the full Create CA form. Needs write:cas and read:settings' },
        ]
      },
      {
        title: 'Externally-signed CAs (CSR mode, v2.214)',
        icon: Certificate,
        content: 'The "Signed by external CA (CSR)" creation type covers the offline-root pattern: the key pair lives in UCM, the certificate is signed elsewhere. The private key never leaves UCM.',
        items: [
          { label: 'Create', text: 'UCM generates the key pair (local or HSM) and a CA-type CSR, the CSR downloads automatically' },
          { label: 'Awaiting certificate', text: 'The pending CA cannot sign, be exported, be a parent or go offline until its certificate is installed' },
          { label: 'Upload certificate', text: 'Paste or upload the externally signed certificate (PEM/DER). Its public key must match the stored private key; CA constraints are enforced' },
          { label: 'Chain', text: 'Linked automatically when the issuer is known to UCM, import the external root (certificate only) for a complete chain' },
          { label: 'Renew via CSR', text: 'Re-issues a CSR from the same key (stable SKI); sign it externally and upload the new certificate' },
          { label: 'After renewal', text: 'The superseded certificate stays valid until its notAfter, UCM shows its serial after the upload; revoke it at the external root if it should no longer be trusted' },
        ]
      },
      {
        title: 'Cross certificates',
        icon: Certificate,
        content: 'A cross-certificate carries a CA\'s subject and key under another issuer, so clients that trust only that other root can still build a path. It sits beside the CA\'s own certificate and never replaces it.',
        items: [
          { label: 'Where', text: 'Side panel of the CA › Cross certificates; a CA that carries one shows a Cross-signed badge' },
          { label: 'Attach', text: 'Paste or pick a certificate (PEM or DER) issued by another CA for this CA\'s key; name or policy constraints it carries are reported' },
          { label: 'Cross-sign', text: 'Sign this CA\'s key with another CA held in UCM, with a validity and a path length' },
          { label: 'Serve', text: 'At most one per CA is served in the default chain (TLS, PKCS#12, ACME, WSTEP, TSA, deployments, AIA .cer and .pem). A revoked, expired or not yet valid one, or one of a revoked CA, is never served' },
          { label: 'Revoke', text: 'Publishes the cross-certificate on the CRL and OCSP of the CA that issued it, when UCM holds that CA. This CA keeps its own certificate' },
          { label: 'Detach', text: 'Only removes the cross-certificate from UCM: clients accept one that is still valid until it expires or is revoked' },
          { label: 'Replaced certificates', text: 'Each time the certificate of a CA is replaced, UCM keeps the former one in the CA details. Clients accept it until it expires, unless you revoke it' },
          { label: 'Chain to present', text: 'Exports and deploy bindings can pin the default chain, the self-signed root or one cross-certificate. ACME offers the other chains as alternates (certbot --preferred-chain)' },
          { label: 'Import', text: 'A certificate over a held CA\'s key is attached to a self-signed root; on an intermediate the 409 offers Attach as cross certificate or Replace. Smart Import attaches it next to a held root or reports it as skipped' },
          { label: 'Still chaining', text: 'Side panel of the CA › Still chaining to this CA lists the certificates, active sub-CAs, deploy bindings and CRL pushes that still depend on the CA, directly or through a cross-certificate, to tell when an old root can be retired; a client that cached a chain is not counted' },
          { label: 'Repair', text: 'The bar under the statistics lists records an older import damaged: Convert to cross-certificate (needs delete:cas) and Restore as primary. Nothing runs by itself' },
        ]
      },
      {
        title: 'HSM-backed CAs',
        icon: Key,
        items: [
          { label: 'Key Storage', text: 'Choose Local (in the database, encrypted under the master key) or HSM at CA creation time' },
          { label: 'Generate new key', text: 'Create a fresh signing key on the selected HSM provider' },
          { label: 'Use existing key', text: 'Bind the CA to an unused signing key already on the HSM' },
          { label: 'No private key export', text: 'HSM-backed keys never leave the HSM, PKCS#12, JKS and key-only exports are disabled' },
          { label: 'Prerequisite', text: 'Configure and connect an HSM provider in HSM first. The form lists every provider with its state; one not connected shows why (never tested since its creation or last change, or the message of its last failed test) with Test Connection for whoever holds write:hsm, and the CA cannot be created on it until it connects' },
          { label: 'One authority per key', text: 'The list of existing keys offers only unused keys: an HSM key backs one authority, X.509 or SSH. A key a CA already holds is refused (409) with the name of that CA' },
          { label: 'Deleting the CA', text: 'Its key stays in the HSM, where it can still sign: to destroy it, delete it on the HSM page' },
          { label: 'Permission', text: 'Creating a CA on an HSM key needs read:hsm besides write:cas; the HSM choice is disabled without it' },
        ]
      },
      {
        title: 'Offline Mode',
        icon: ShieldWarning,
        items: [
          { label: 'Purpose', text: 'Protect a CA private key (typically a Root) from runtime use while keeping its certificate, chain and last CRL available' },
          { label: 'Password protected', text: 'Key is wrapped with a user-supplied password (PKCS#8) and stays in the database. Restore by entering the password.' },
          { label: 'File exported', text: 'Key is exported as a password-protected PEM download and removed from the database. Restore by re-uploading the file with the password.' },
          { label: 'Password policy', text: 'The password follows the UCM password complexity rules (length and character classes). Lose it and the key is unrecoverable.' },
          { label: 'Effect on signing', text: 'CSR signing, certificate issuance and renewal are blocked while offline. The last CRL stays served until you upload a new one signed next to the key; OCSP answers through a delegated responder, otherwise only from responses already cached, until their nextUpdate.' },
          { label: 'CRL before going offline', text: 'Take Offline shows when the CRL of the CA ends, or that it has none, and can publish a longer one first (90, 180 or 365 days), as UCM cannot sign one while the CA is offline. The duration becomes the CRL validity of the CA' },
          { label: 'CRL on return', text: 'When you restore the CA, UCM signs its CRL at once if revocations were made meanwhile' },
          { label: 'Sub-CAs', text: 'Both Root and Intermediate CAs can be taken offline independently' },
        ]
      },
      {
        title: "Serial numbers that are not positive",
        icon: ShieldWarning,
        content: "RFC 5280 §4.1.2.2 requires a positive serial number. A CA whose certificate has a zero or negative serial keeps working: its detail, the CA list and the compliance check flag it, and the journal names it at most once per CA and per process, when the CA is read.",
        items: [
          { label: "Notice", text: "The CA detail reads Serial number not positive (RFC 5280 §4.1.2.2) with the action that fits; the list marks it Non-conforming certificate" },
          { label: "Root", text: "Reissue the root with the same key signs a new certificate with the same subject, key, SKI and extensions under a positive random serial, ending when the old one did or after the days chosen. Needs write:cas and is audited" },
          { label: "Replaced certificate", text: "Kept under Replaced certificates in the CA details, where it can be downloaded; what the CA signed before still verifies against either" },
          { label: "Issuer and serial", text: "A certificate whose authority key identifier names the CA by its old serial keeps chaining to the replaced certificate only: UCM counts them, links to the first 100 (the certificates only for an account that can read them) and asks for a confirmation first" },
          { label: "Intermediate", text: "No reissue here: its parent CA must reissue it" },
          { label: "Unreadable", text: "If the cryptography library refuses the certificate, the CA stays listed from its stored subject and dates, marked as unreadable, and cannot sign" },
        ]
      },
      {
        title: 'External CRLs for key-less CAs (v2.215)',
        icon: ListChecks,
        content: 'A CA whose key UCM cannot use (offline CA, certificate-only import) cannot sign its own CRL, upload one generated next to the offline key instead.',
        items: [
          { label: 'Where', text: 'CA detail view › Revocation list (CRL): shows the served CRL number, entry count, this/next update, and a warning once nextUpdate has passed' },
          { label: 'Upload', text: 'PEM or DER, complete (non-delta) CRLs only. The signature must verify against the CA certificate and the issuer must match its subject' },
          { label: 'Missing revocations', text: 'A CRL that misses revocations UCM knows is not installed until you confirm it. UCM names each missing certificate first' },
          { label: 'Monotonicity', text: 'An upload older than the currently served CRL (CRL number or thisUpdate) is refused, issue it with a higher CRL number' },
          { label: 'Serving', text: "The uploaded CRL is served at the CA's existing CDP path, and OCSP answers revoked for the serials it lists" },
          { label: 'Workflow', text: 'Revoke at the offline root, generate the root CRL in the air-gapped environment, upload it here, the root key never goes online' },
          { label: 'Sub-CAs', text: "A sub-CA managed in UCM whose current certificate the CRL lists is revoked for good, with the date, reason and invalidity date of the entry; listed on hold (certificateHold), it cannot issue while the latest CRL of its issuer lists it on hold. Each one is audited and counted in the upload message" },
        ]
      },
      {
        title: "CA/Browser Forum mode",
        icon: ShieldCheck,
        content: "A CA in the mode signs only TLS server certificates that conform to the CA/Browser Forum Baseline Requirements 2.3.2: every certificate its key signs, on every path, is checked and linted with pkilint first, and one that breaks a requirement is refused with that requirement, nothing signed.",
        items: [
          { label: "Turn on", text: "In the CA panel, CA/Browser Forum mode › Turn on runs the preflight first: blockers, warnings and information, each with its BR section and a link to the setting to correct (protocol base URL, CAA identity, distribution points, CRL, OCSP). It confirms only without blockers; the list and the panel then mark the CA CA/B" },
          { label: "Validation type", text: "DV, OV, IV or EV, DV proposed, for the certificates whose template names none (ACME without profile, EST, SCEP); a template's type wins. UCM checks no identity: choose OV, IV or EV only for what you validated yourself" },
          { label: "What it refuses", text: "Certificates other than TLS server ones (mTLS, S/MIME, code signing, time stamping), Windows enrollment (WSTEP), a key UCM generated, whatever path brings it (issue form key, renewal with a new key, EST serverkeygen: send a CSR; an imported key is not refused), internal and .onion names, and a validity asked beyond the BR maximum" },
          { label: "Refusals and notices", text: "The issue form, CSR signing, renewals, approvals and Create CA list each violation with its section, text and code; a duration capped under the maximum and pkilint's warnings come as notices after the issuance" },
          { label: "Debian weak keys", text: "The lists are not shipped: UCM downloads them when a CA enters the mode, at a pinned commit, checks their SHA-256 and keeps them in its data directory. Without outbound HTTPS, copy the seven files there by hand (administration guide); without them the mode is refused" },
          { label: "CAA", text: "The CA checks CAA against its own issuer domain names (the ACME CAA identifiers, else the public ACME host), never the host a request names; without one the mode cannot be turned on" },
          { label: "CRL and OCSP", text: "Automatic CRL regeneration stays on; complete CRLs only, valid 10 days at most (an ARL of a root certifying CAs only: 12 months), a new one every 94 hours at most, never certificateHold; OCSP responses valid 8 hours at least" },
          { label: "Creation", text: "Create CA offers the mode for a root; a TLS subordinate of a CA in the mode is in it. Both need a protocol base URL in http and a CAA issuer domain name, and pass the blockers of the preflight" },
          { label: "Turn off and the past", text: "Turn off is refused for a TLS subordinate of a CA in the mode (BR 1.1). Nothing issued before the activation changes: the preflight counts the active certificates the mode would refuse" },
          { label: "High availability", text: "The mode cannot be turned on while a node older than 3.7 runs, and a node must not be rolled back once a CA is in the mode" },
        ]
      },
    ],
    tips: [
      'CAs with a key icon (🔑) have a private key and can sign certificates',
      'Take the Root CA offline once your Intermediates work and its CRL ends after your next ceremony',
      'Use "File exported" for the strongest air-gap; use "Password protected" for fast in-place restore',
      'PKCS#12 export includes the full chain and is ideal for backup',
      'Devices accept your certificates once they hold the root: the guide has the steps for each system, under Have the root trusted',
    ],
    warnings: [
      'An ML-DSA CA cannot be exported as PKCS#12 or JKS yet: export the certificate and the private key as PEM. Clients without ML-DSA support (OpenSSL before 3.5, most browsers today) cannot verify what it signs',
      'A CA cannot be deleted alone while it has intermediate CAs or issued certificates: revoke and delete them first, or tick Also delete what it issued in its Delete dialog',
      'Private keys are stored encrypted under the master key; losing the database, or the master key without a UCM backup, means losing the keys',
      'Offline-mode passwords are NOT recoverable: store them in your password manager / vault before confirming',
      'A cross-certificate never replaces a CA\'s own certificate: an intermediate that would be re-certified under another issuer is refused (409) unless you attach it as a cross certificate or replace the current one; a root rollover under the same issuer name replaces it',
      'A self-signed root that was overwritten or deleted is not recovered by Convert to cross-certificate: restore it from a backup, or give its certificate to Restore as primary',
      "The CA/Browser Forum mode makes certificates conform to the profiles; domain and identity validation, the CP and CPS, audits and the protection of the key remain the operator's: being in the mode does not make a CA publicly trusted",
    ],
    related: ['Certificates', 'Templates', 'CRL/OCSP']
  },

  // ===== CERTIFICATES =====
  certificates: {
    title: 'Certificates',
    subtitle: 'Issue, manage, and monitor certificates',
    overview: 'Central management for all X.509 certificates. Issue new certificates from your CAs, import existing ones, track expiry dates, and handle renewals and revocations.',
    sections: [
      {
        title: "Conformance linting",
        content: "The Lint action on a certificate's detail runs it through standards linters and shows the findings. Informative only, it never blocks issuance.",
        items: [
          { label: "Profiles", text: "RFC 5280 (always relevant), CA/Browser Forum Baseline Requirements (TLS server certificates) and ETSI EN 319 412 (qualified and eIDAS-related certificates, including qcStatements)" },
          { label: "Severities", text: "Findings are graded fatal, error, warning, notice, info" },
          { label: "Engine", text: "Powered by pkilint (and zlint when its binary is present): an optional server dependency" },
          { label: "Internal PKI", text: "CA/Browser Forum rules target public certificates; expect non-applicable findings on an internal PKI" },
        ]
      },
      {
        title: 'Certificate Status',
        icon: Certificate,
        definitions: [
          { term: 'Valid', description: 'Within validity period and not revoked' },
          { term: 'To renew', description: 'Will expire within 30 days' },
          { term: 'Expired', description: 'Past the "Not After" date' },
          { term: 'Revoked', description: 'Explicitly revoked (published in CRL)' },
          { term: 'Revoked chain', description: 'Not revoked itself, but issued under a revoked CA: its chain no longer validates. Marked CA revoked beside its state, out of Valid and To renew' },
          { term: 'Orphan', description: 'Issuing CA no longer exists in the system' },
          { term: 'Archived', description: 'A previous version of a renewed certificate, or a certificate a device renewed through its protocol (SCEP, EST, WSTEP, ACME, OCSP responder), kept for history; listed under the "Archived" tab' },
        ]
      },
      {
        title: 'Actions',
        icon: Key,
        items: [
          { label: 'Issue', text: 'Two steps. Configure: template, authority, common name, key source (generated in UCM, or a provided CSR that joins the CSR list and is then signed), key algorithm, validity (an amount in seconds, minutes, hours, days or years, days by default, 60 seconds at least) or an end date, typed alternative names; Advanced holds the certificate type, the EKUs, the full subject, the hybrid pair and the custom extensions. The column on the right says what the template and the CA policies impose. An authority or a template is chosen for you only when it is the only one; Advanced stays folded until you open it, its folded line saying when the template sets values there. Review shows exactly the request about to be sent and holds the only Issue button; a result screen then offers to view, download or deploy the certificate, or, when a policy requires an approval, says the request waits for it and links to it. A form closed without issuing keeps its draft for its next opening, in memory only and never with a key or a password; under a validity, here and in every form that takes one (templates, policies, ACME profiles, CA creation, CSR signing, mTLS, protocols), a line gives its approximate duration (≈ 1 year and 4 months, ≈ 3 hours) and the end it would have if issued now, to the hour under two days. CAs, cross-certificates and the TSA signer stay in days. Without any authority to sign, the form leads to the assistant that creates one' },
          { label: 'Import', text: 'Import an existing certificate (PEM, DER, or PKCS#12)' },
          { label: 'Renew', text: 'In-place since v2.214: same id/refid, new serial and validity, the certificate it replaces is kept with its key as a previous version, and the window says what becomes of it. A revoked certificate cannot be renewed. One window: the end date now and once renewed, the validity, the only thing to change (left as is, the current duration is kept, an hour for an hour, and a certificate without expiry is renewed without expiry; a typed one lasts at least 60 seconds and ends before 31 December 9999), and, folded, what does not change. It warns when the CA ends first or when the renewed certificate would not last longer. A certificate from a Microsoft CA only asks for a confirmation, the CA sets the duration. Policies and the CA\'s expiry still cap it' },
          { label: 'Previous versions', text: 'The details of a certificate list the ones its renewals and imports replaced: serial, dates, state and planned revocation, which Keep it until its end cancels. Open one to download it, export or recover its key, or revoke it. They are out of the list and of every count: the Archived tab and a search by serial find them' },
          { label: 'Renewed by its client', text: 'A certificate requested over ACME, the ACME proxy, SCEP, EST or Windows enrollment is renewed by the client that holds its key. Its Overview says so, and names the certificate that replaced one of the ACME proxy' },
          { label: 'Rename', text: 'Set a display name independent from the CN (defaults to CN or first SAN DNS name for CN-less certificates)' },
          { label: 'Duplicate', text: 'In the detail panel\'s ⋯ menu: opens the issue form prefilled from the certificate (subject, SANs, key type and size, validity, key usage, EKUs, OCSP Must-Staple, the extensions UCM accepts, and its CA and template while you may still use them), so you only change what differs. A duplicate is a new issuance under today\'s rules: a new key is always generated; the key, serial number, key identifiers, AIA, CDP, SCTs and signature algorithm are never copied, and a notice above the form lists what was not carried over. Offered to whoever may issue on at least one CA; a CA certificate is duplicated as a CA, from the Authorities page' },
          { label: 'Prefill from a file', text: 'At the top of the issue form: choose or paste a certificate (PEM or DER; a .p12, .pfx or .key file is refused, and of a PEM only its certificate blocks are read) to prefill the form under the rules of Duplicate. Nothing is stored. A file carries no template; its issuing CA is chosen when the file\'s AKI is the SKI of a CA you may issue from, else left empty and said in the notice. Of a file holding several certificates the first is read, and the notice says so. A CA certificate is refused: it prefills Create CA, on the Authorities page' },
          { label: 'Create template from certificate', text: 'In the detail panel\'s ⋯ menu: the template editor seeded from the certificate (O, OU, C, ST and L of its subject, key usage, EKUs, validity, type, key type, policies without qualifiers, the CA/Browser Forum validation type OID placed first even when it carries the CA\'s CPS and with anyPolicy left out, qcStatements, accepted extensions), Enforce the allowed SAN types on, with the SAN types the certificate has. The common name and email are left to each request, and nothing is saved before Create. Needs write:templates' },
          { label: 'Key usage', text: 'In Advanced of the issue form: the key usage bits to request, those the certificate will carry already ticked (the template\'s, else the type\'s); Review names them again. What you change wins over the template, the bits the key cannot honour are removed at issuance and named in the result, and bits other than the template\'s are recorded as a change from it. keyCertSign and cRLSign are never offered' },
          { label: 'Comment', text: 'A plain-text note beside the display name, up to 4,000 characters, line breaks kept: Add comment or Edit comment in the Overview of the detail panel, for a user who may write certificates; an empty text removes it, and a change is audited by its length only. The list search and the global search find it, the Columns button adds its column and the list export carries it' },
          { label: 'Revoke', text: 'Mark as revoked with a reason, will appear in CRL. Its previous versions still valid are revoked with it, unless you clear the box, which a policy that submits the revocation to approval does not allow. For Key compromise, the message names the other certificates still valid on the key. When clients cannot learn of it yet, the certificate says so, with the cause and what to do' },
          { label: 'Short-lived certificates', text: 'A certificate valid 7 days or less (notBefore to notAfter, the CA/Browser Forum definition) is short-lived. Under a CA created since 3.7 it carries no CRL or OCSP pointer and the noRevAvail extension (RFC 9608), except the certificates of long-lived signatures (time stamping, code or document signing, e-mail protection); the list and the detail panel mark it Short-lived. Revoking it makes UCM stop trusting it: no CRL lists the revocation and no OCSP pointer is published, but the OCSP responder answers revoked if asked. The detail panel says from when it reads To renew, the last third of its life, and what is left reads in hours and minutes. Keep the clocks of UCM and of the clients synchronised by NTP' },
          { label: 'Remove Hold', text: 'Unhold a certificate revoked with "Certificate Hold" reason, restores it to valid status' },
          { label: 'Revoke a held certificate', text: 'A certificate on hold can also be revoked for good with another reason, without passing through valid. The CRL and OCSP then give the new reason, and the invalidity date is the start of the hold unless one is given' },
          { label: 'Revocation at the ACME CA', text: 'Revoking a certificate obtained over ACME (by the client, or by the proxy under an upstream account UCM holds) also revokes it at that CA, whether it is revoked alone, in bulk, by an approved request, as a user certificate, with the enrollment or user it belongs to, as the related member of a pair, or by its key at UCM\'s own ACME server. If the CA does not confirm, the revocation is kept owed and sent again by the renewal task; a hold stays in UCM, ACME having none. If no account of UCM can speak for it, it stays local and a warning says to revoke it with the CA directly. The reason is sent when it is keyCompromise, affiliationChanged, superseded, cessationOfOperation or privilegeWithdrawn' },
          { label: 'Export', text: 'Choose PEM, DER, PKCS#7, PKCS#12, JKS or the private key alone; the formats that carry the key stay listed, greyed, when UCM does not hold it or you may not export keys. The dialog previews what the file will hold (chain, root CA, key) before the download. When a CA of the chain is unknown to UCM, the dialog names it: import it from the Authorities page. A server does not need the root' },
          { label: 'PKCS#12 compatibility mode (v2.222)', text: 'The export dialogs offer a 3DES/SHA-1 profile for importers that reject the default AES-256 archive as a wrong password: Android 15 and earlier, macOS 14 and earlier, Windows Server 2016 and earlier, old Java. Off by default, it protects the file less well' },
          { label: 'Compare', text: 'Side-by-side comparison of two to four certificates: tick them, then Compare in the selection bar. The comparison opens in a detached window (in a dialog on a phone), one column per certificate: subject, issuer, validity, key algorithm and size, alternative names, key usages, fingerprints, serial number and every other extension; a line identical for all is merged into one cell marked Identical, a line that differs is marked by a stroke beside its label and, in a list, + marks the element not every certificate has; Show only the differences hides the identical lines' },
          { label: 'Detach', text: 'Detach into a window, in the options of the detail panel, moves the certificate to a window over the page, with its sections and actions; open several to look at them side by side. See Navigation for moving, resizing and closing the windows' },
          { label: 'Export the list', text: 'The export button of the toolbar and Export… of the selection bar open one dialog: the certificates in PEM, or their metadata (name, description, issuer, source, state, expiry, algorithm, serial, template, comment) in CSV or JSON, never a private key. Once the whole page is ticked, Select all N results takes every result of the search and filters, 10,000 at most' },
          { label: 'Bulk actions', text: 'Tick rows, then Renew, Revoke or Delete in the selection bar act on all of them through the routes of Import and export: Renew and Revoke for write:certificates, Delete for delete:certificates, held on at least one CA. Revoke asks the reason and, for a hybrid pair, whether to revoke the other member. Renew says what becomes of the previous versions, with the same choice; where a policy submits revocations to approval, only an administrator may choose another than to keep them. They take the ticked rows only, never Select all N results. A report then names each certificate the server refused, with its reason (a valid certificate under a CA that publishes must be revoked before it can be deleted), and the list is read again' },
          { label: 'Filters', text: 'The Filters button at the end of the toolbar holds the template filter (certificates modified from their template, shown as a removable chip once on) and the saved filters: the search, the state and the filters under a name, in this browser, applied again in one click' },
          { label: 'Other extensions (v2.251)', text: 'The certificate and CA details list the extensions UCM has no section for under Other extensions, with their OID, name when known, criticality and raw value. The issue form can add custom extensions on top of the template\'s' },
          { label: 'Compromised keys (v2.251)', text: 'A key revoked as Key compromise is never certified again, nor is the key of a CA revoked as CA compromise, even after its certificate is deleted: by the form, a CSR, a renewal, an approval, ACME, EST, SCEP, Windows enrollment, a Microsoft CA or SSH. The replacement needs a new key' },
          { label: 'ACME client certificates (v2.251)', text: 'A certificate obtained by the ACME client is renewed in place too, keeping its id and refid. The copies earlier renewals imported as new rows stay in the inventory until archived or deleted' },
        ]
      },
      {
        title: 'Access limited to some CAs',
        icon: ShieldWarning,
        content: 'A role or a group may give your account its certificate permissions on some CAs only. The page then holds only what those CAs reach.',
        items: [
          { label: 'List', text: 'Only the certificates of the CAs you may read; the CA filter lists those CAs, and the counts and exports hold only them' },
          { label: 'Actions', text: 'Each certificate offers the actions your permissions give on its own CA: one you may read but not revoke shows no Revoke. Issue shows when you may issue on at least one CA, and the issue form offers only those CAs. Import shows only with read:certificates and write:certificates on every CA' },
          { label: 'Links', text: 'A certificate of another CA opened by a link shows Item #N no longer exists., as a deleted one' },
          { label: 'Import', text: 'A certificate whose issuer is not one of your CAs, a CA UCM does not hold included, is refused: The certificate was not issued by a CA in your scope' },
          { label: 'Hybrid pairs', text: 'Revoking a member with its partner, renewing a member and the Hybrid bundle export need both members within your CAs' },
          { label: 'Bulk actions', text: 'A certificate outside your CAs fails as Not found, as one that does not exist; the others are carried out' },
        ]
      },
      {
        title: 'Custom Extra EKUs (RFC 5280 §4.2.1.12)',
        icon: ShieldCheck,
        content: 'The Issue Certificate form (Advanced, as ticked usages and an Other OID field) and the Sign CSR modal (an "Extra EKUs" multi-select) add Extended Key Usage OIDs on top of the cert type defaults:',
        items: [
          { label: 'Catalog', text: '26 well-known EKUs in a dropdown: Microsoft RDP (1.3.6.1.4.1.311.54.1.2), smartcard logon, document signing, IPsec, Kerberos PKINIT, etc.' },
          { label: 'Free-text OIDs', text: 'Any well-formed dotted OID matching ^[0-2](?:\\.(?:0|[1-9]\\d*)){1,15}$' },
          { label: 'Limit', text: 'Up to 16 OIDs total per certificate' },
          { label: 'Merged, never replaced', text: 'The cert type\'s default EKUs (e.g. serverAuth) stay locked-in as chips, extras are added on top' },
          { label: 'Rejected', text: 'anyExtendedKeyUsage (2.5.29.37.0) is explicitly disallowed' },
        ]
      },
      {
        title: 'Hybrid certificate pairs (RFC 9763)',
        icon: Stack,
        content: 'A classical certificate (A) and an ML-DSA one (B) for the same subject, linked: B carries the relatedCertificate extension naming A by its hash. Clients that know ML-DSA check both; the others keep using A.',
        items: [
          { label: 'Issue', text: 'Tick "Issue a hybrid pair" under Advanced in the Issue Certificate form and choose the classical key and the ML-DSA level; both come from the same CA, with the same subject, names and validity, and B asserts no key usage or EKU that A lacks. Offered only when the policies of the CA allow both, never in FIPS mode. Under the ANSSI, BSI and EU ACM profiles, ML-DSA-65 and ML-DSA-87 are offered in the pair only. A policy that requires approval refuses the pair for now' },
          { label: 'Linked by request', text: 'A CSR carrying a relatedCertRequest signed by A\'s key (Sign CSR, ACME, EST, WSTEP) issues a B linked to A. A must be held here, valid, unrevoked and an end-entity certificate; a newer B naming the same A takes over the pair' },
          { label: 'Linked', text: 'Each member carries a link mark after its name in the list and a Linked badge in its details, with a link that opens the other member; the Columns button adds a Linked column to the list' },
          { label: 'Revoke', text: 'Revoking one member, alone or in a bulk operation, also revokes the other unless you untick "Also revoke the linked certificate", e.g. to keep A when only the ML-DSA key is compromised; under a policy that requires approval both go together. A warning names the other member when it could not be revoked. ACME revocation revokes only the certificate presented' },
          { label: 'Renew', text: 'Renewing either member renews both, manually, in bulk or automatically, and the new B names the new A. A member renewed alone names only the certificate its original named; once that one is renewed since, revoked, archived or expired, it leaves the pair and the renewal says why. A member that cannot be read refuses the renewal' },
          { label: 'Export', text: 'The Hybrid bundle format downloads a ZIP of both certificates, and of both keys when you include the key and may export keys' },
        ]
      },
      {
        title: 'On-disk certificate files (v2.140)',
        icon: HardDrive,
        items: [
          { label: 'Auto-materialized', text: '.crt / .key files are written under data/certs/ on every creation path (UI, CSR signing, ACME, SCEP, import)' },
          { label: 'CAs too', text: 'CA .crt / .key files are written under data/cas/ via the same mechanism' },
          { label: 'Safety net', text: 'A startup file-regeneration scan rebuilds any missing file from the database' },
          { label: 'Non-blocking', text: 'File-write errors are logged but never abort the database transaction' },
        ]
      },
      {
        title: 'Deployment (v2.215)',
        icon: CloudArrowUp,
        content: 'Push this certificate to remote hosts over SSH/SFTP or to an HTTP API, admin-only, targets are managed in Enrollment › Deployment.',
        items: [
          { label: 'Attach target', text: 'From the certificate detail view: pick a deploy target and set absolute destination paths for the certificate, private key and/or full chain (at least one). The full chain leaves out the root CA unless Include Root CA is ticked. A chain UCM cannot complete is pushed as it is, and the deployment names the missing CA' },
          { label: 'HTTP API (v2.252)', text: 'An HTTP target takes no paths: on issuance, renewal and Deploy now, UCM sends one request built from the target\'s body template (certificate, chain, subject, serial, and the private key only when the target allows it)' },
          { label: 'Same host', text: 'To deploy on the UCM host itself, use an SFTP target at 127.0.0.1 with a dedicated SSH account; the sandboxed service cannot write outside its data directory' },
          { label: 'Automatic', text: 'On issuance and renewal, the bound files are pushed again and that deployment\'s optional reload command runs; deliveries are queued with retries' },
          { label: 'Files', text: 'Written atomically at the exact configured paths (parent directory must exist): key 0600, certificate/chain 0644' },
          { label: 'Deploy now', text: 'Manual push from the detail view, with the delivery status and last error shown per target' },
          { label: 'Renewal without the key', text: 'An EST, SCEP or WSTEP renewal moves deployments to the new certificate, except one that sends the private key when UCM does not hold the new key: it shows Not following the renewal, appears in the bell and the overview, and offers Reattach to the renewed certificate once UCM holds the key or the deployment stops sending it. Importing the key moves it on its own' },
          { label: "Assistant", text: "Deploy to a server, in the ⋯ menu of the certificate or beside Attach target in its Deployment section, links it to a server in four steps: the target (existing or new), access (UCM's public key and the command that authorizes it, then a connection test), the files, then the first delivery and whether automatic renewal will renew and redeploy it. Where that global setting is off and would renew this certificate, a box turns it on for every certificate whose key UCM holds" },
        ]
      },
    ],
    tips: [
      'Star ⭐ important certificates to add them to your favorites list',
      'The tabs above the list filter by state and count each one; the tab is part of the address, so a reload or a shared link keeps it. The search, the sort, the page and the CA, CA tag, source, template and validation type filters are part of the address too; a bare address shows the whole list, the browser keeping no filter aside. The certificates open in the detail panel are part of the address as well (item for the one shown, open for those kept open), so a reload reopens each of them',
      'A click anywhere on a row opens its certificate in the detail panel, except on its checkbox or buttons or at the end of a text selection; from the keyboard the name and the chevron do it. A row keeps one action, Export. The detail panel heading has Export and Renew; its ⋯ opens the Certificate actions dialog: copy the common name, view its activity in the audit log, revoke, then duplicate, create a template from it, lint, key upload, rename, favorites, adding the issuing CA to the trust store, and delete. Tick rows to compare two certificates or to export them; while rows are ticked, names and row actions wait. Inspect the authority, in the chain, opens it on the Authorities page. Escape closes the detail panel from anywhere on the page',
      'The Expiry column gives hours and minutes below two days, days below 60, then months, then years and months (5 h 12 min, 45 d, 16 mo, 1 y 4 mo, 9 y, Expired), the end with its hour for a short-lived certificate; hover it for the exact date and time. The list shows 25 certificates a page by default (12, 50 or 100 on choice, remembered), with a page number field to go to any page. Columns opens a dialog to choose the columns; the name and the state always show, and a column with nothing on the page steps aside, still ticked. Each column shows whole while the room allows; short of room the name and the long texts give way together, then the list folds its least needed columns, the description then the qualifiers, and its footer says how many; a folded column stays ticked in Columns. A header that sorts is a button across its cell with a sign of two small triangles, the sorted column reads in bold with an arrow, the order stays in the address, and on a phone a Sort by select and a button showing the direction stand for the headers. The density button switches the rows between 36 and 44 px, on every list of the interface. Under 800 px wide, each certificate is a record with its state and expiry date, and the detail panel takes the whole screen; the page scrolls down to its pages. In a narrow detail panel the overview keeps two columns, the chain of trust under the validity; More details follows it and, in the dock at the right or a detached window, stays in view at the foot of the panel',
      'Renewing keeps the same record (id, refid, creation date). Renew from the page generates a new key; the automatic renewal keeps the key. A certificate whose key UCM does not hold (SCEP, EST, WSTEP or ACME enrollment, import without the key) is refused (409): renew it through its protocol or sign a new request',
      'Need a non-standard EKU (Microsoft RDP, smartcard logon, document signing)? Add it via "Extra EKUs" instead of editing templates',
      'When a policy or the issuing CA\'s expiry shortens the requested validity, the result says so: "Issued for N day(s) instead of the M requested", with the reason',
      'An RSA-PSS signature is shown with its hash and salt length, e.g. RSASSA-PSS SHA-256 (salt 32)',
      'In a link view (opened from the overview), the filters of the link show as chips under the toolbar; removing a chip drops that filter, Clear all filters leaves the link view, and your saved filters are left untouched. When nothing matches, Reset the filters clears the search and the filters; the weak-key link of the compliance card shows as one chip, Compliance: Weak key, RSA < 3072',
      'Escape closes an open menu of the toolbar first (a filter, the presets, the export), then the detail panel; the focus returns to the row that opened it',
      'The search also finds an alternative name: DNS, IP, email, URI or UPN',
    ],
    warnings: [
      'Revocation is generally permanent: except for "Certificate Hold" which can be removed (unhold) or made permanent with another reason',
      'A valid, non-revoked certificate cannot be deleted on its own: Delete explains why and offers "Revoke, then delete", so the revocation reaches CRL/OCSP; revocations survive deletion',
      'Under a CA held without its key (an imported public CA), or under no CA, UCM publishes no revocation: Delete removes a valid certificate without revoking it, and an administrator lifts a revocation made there with Lift revocation, after a confirmation recorded in the audit log. A revocation by a CA whose key UCM holds is never lifted, except a hold with Remove Hold',
      'UCM signs with SHA-256, SHA-384 or SHA-512 only: SHA-224 and unknown hash names are refused instead of being replaced by SHA-256',
      'Renewing does not answer an exposed key: issue another certificate with a new key, deploy it, then revoke this one with the reason Key compromise',
    ],
    related: ['CAs', 'CSRs', 'Templates', 'CRL/OCSP']
  },

  // ===== USER CERTIFICATES =====
  'user-certificates': {
    title: 'User Certificates',
    subtitle: 'Manage mTLS client certificates',
    overview: 'Dedicated management for mTLS client certificates enrolled via the Account page. View, export, revoke, and delete certificates issued to users for mutual TLS authentication.',
    sections: [
      {
        title: 'Certificate Status',
        icon: Certificate,
        definitions: [
          { term: 'Valid', description: 'Within validity period and not revoked' },
          { term: 'Expiring', description: 'Will expire within 30 days' },
          { term: 'Expired', description: 'Past the "Not After" date' },
          { term: 'Revoked', description: 'Explicitly revoked by an operator or admin' },
        ]
      },
      {
        title: 'Actions',
        icon: Key,
        items: [
          { label: 'Export', text: 'In the certificate\'s detail: PEM, DER, PKCS#7, PKCS#12 or JKS, the private key only when ticked and allowed' },
          { label: 'Revoke', text: 'In the detail\'s ⋯ menu: revoke with a reason, the certificate will appear in the CRL' },
          { label: 'Delete', text: 'In the detail\'s ⋯ menu: remove the certificate and its user association from UCM' },
          { label: 'Export the list', text: 'Every certificate the search and state filter keep, as CSV or JSON (10,000 at most)' },
        ]
      },
      {
        title: 'Permissions',
        icon: ShieldCheck,
        items: [
          { label: 'Viewers', text: 'Can see only their own certificates' },
          { label: 'Operators', text: 'Can view, export, revoke and delete all user certificates; exporting the private key of another user\'s certificate needs read:private_keys, which the role lacks' },
          { label: 'Admins', text: 'Full access, private keys included' },
          { label: 'Auditors', text: 'Can view and export certificates, without their private key' },
        ]
      },
    ],
    tips: [
      'Enroll new mTLS certificates from My Account → Security',
      'Certificates are stored and managed by UCM like any other certificate',
      'The state chips above the list count and filter Valid, To renew, Expired and Revoked certificates',
      'Click a name to open its detail under the list; Inspect the certificate opens the certificate itself on the Certificates page',
    ],
    warnings: [
      'Revoking a user certificate immediately prevents mTLS login with that certificate',
      'Deleting removes the certificate permanently: it cannot be recovered',
    ],
    related: ['Certificates', 'Account', 'Settings']
  },

  // ===== CSRs =====
  csrs: {
    title: 'Certificate Signing Requests',
    subtitle: 'Manage CSR workflow',
    overview: 'Upload, review, and sign Certificate Signing Requests. CSRs allow external systems to request certificates from your CAs without exposing private keys.',
    sections: [
      {
        title: 'Workflow',
        icon: FileText,
        items: [
          { label: 'Generate CSR', text: 'Create a new CSR with key pair directly in UCM: RSA, EC, Brainpool or ML-DSA-44/65/87' },
          { label: 'Upload CSR', text: 'Accept PEM-encoded CSR files or paste PEM text. Import opens Smart Import and shows only with read:certificates and write:certificates on every CA; an account limited to some CAs uploads a CSR through the API, POST /api/v2/csrs/upload or /api/v2/csrs/import' },
          { label: 'Review', text: 'Inspect subject, SANs, key type, and signature before signing' },
          { label: 'Sign', text: 'Select a CA, certificate type, set validity period, and issue the certificate' },
          { label: 'Request checks', text: 'The subject and names of the request are held to the issue form\'s rules: CN at most 64 characters, C two letters, DNS names in RFC 5280 syntax (no space, underscore, trailing dot, IP address, all-digit last label, or wildcard past the first label). A CN in DNS name syntax gives a DNS name (a single label only for a server or device certificate, none for S/MIME); another gives none, with a notice when a server CN looks like a host. A sub-CA gets none, and a valid emailAddress in the subject is added to the SAN. Each refusal names its reason' },
          { label: 'Add names', text: 'When signing, add email, DNS, IP or URI names to those of the request, for instance the email address of an S/MIME certificate requested from a smart card. They pass the CA name constraints, issuance policies and approval like any other' },
          { label: 'Sign again', text: 'In History, put a signed request back in Pending to sign it once more with other EKUs, names or validity, without generating a new key' },
          { label: 'Download', text: 'Download the original CSR in PEM format' },
          { label: 'Download key', text: 'Download the private key of a CSR generated in UCM, to deploy it next to a certificate issued by an external CA (requires the read:private_keys permission)' },
        ]
      },
      {
        title: 'States',
        icon: ListChecks,
        items: [
          { label: 'Pending', text: 'CSRs awaiting review and signing' },
          { label: 'Signed', text: 'Signed requests with their certificate: download either one, or sign the request again. Both lists page, search and sort across every request; the signed one also searches by signing CA' },
          { label: 'Detail', text: 'A request\'s name opens its detail under the list: Overview (subject, requester, key, state), Details (subject fields, names) and PEM. Sign and Download are its buttons; the key, Check status, Sign again, Duplicate (a new CSR or certificate with the same subject and SANs and a new key) and Delete are in its ⋯ menu' },
        ]
      },
    ],
    tips: [
      'CSRs preserve the requester\'s private key: it never leaves their system',
      'Upload Key attaches a private key to a pending CSR, so the signed certificate can be exported as PKCS#12',
      'A certificate imported for a CSR generated in UCM completes that CSR: the record keeps its private key, so the certificate exports with it',
      'Use Microsoft CA mode to sign CSRs via AD CS when connected to a Windows PKI',
      'A certificate for an ML-DSA key keeps only signature bits: keyEncipherment, dataEncipherment and keyAgreement asked by the template are removed, and the result says so',
      'A CSR generated with related_to (API, needs read:private_keys) names an existing certificate A: signing it issues a certificate linked to A (RFC 9763), refused if it asserts a key usage or EKU A lacks',
      'When signing, use "Extra EKUs" to add Microsoft RDP, smartcard logon, IPsec or any other dotted OID: the CSR\'s existing EKU is rebuilt with the merged set',
      'When a policy or the issuing CA\'s expiry shortens the requested validity, the result says so: "Issued for N day(s) instead of the M requested", with the reason',
    ],
    related: ['Certificates', 'CAs', 'Templates', 'Microsoft CA']
  },

  // ===== TEMPLATES =====
  templates: {
    title: 'Certificate Templates',
    subtitle: 'Reusable certificate profiles',
    overview: 'Define reusable certificate profiles with pre-configured subject fields, key usage, extended key usage, validity periods, and other extensions. Apply templates when issuing or signing certificates.',
    sections: [
      {
        title: 'Source',
        icon: FileText,
        definitions: [
          { term: 'System', description: 'Seeded at install. Copy one to get an editable version: it cannot be edited or deleted itself' },
          { term: 'Custom', description: 'Created or imported here, and the only kind that can be edited or deleted' },
        ]
      },
      {
        title: 'Features',
        icon: Gear,
        items: [
          { label: 'Type', text: 'Web Server, Email, VPN Server or Client, Code Signing, Client Auth, OCSP Signing, Smartcard Logon or Custom. Sets the Key Usage, EKU and SAN defaults' },
          { label: 'Subject Defaults', text: 'Pre-fill Organization, OU, Country, State, City and Email. The Email also becomes a SAN, whatever the certificate type' },
          { label: 'Key Usage', text: 'Digital Signature, Key Encipherment, etc.' },
          { label: 'Extended Key Usage', text: 'Any purpose the server knows: Server Auth, Client Auth, Code Signing, Email Protection, Smartcard Logon, Time Stamping, OCSP Signing, IPsec, Microsoft RDP and others' },
          { label: 'SAN types', text: 'The name types (DNS, IP, Email, URI, UPN) a request made with the template may carry. With "Enforce the allowed SAN types" on, the issue form, Sign CSR, the enrollment protocols, renewals and approvals refuse any other type, and a name only implied by the CN is left out. New templates have it on; older ones and the built-in ones have it off. None checked: every type is allowed' },
          { label: 'Validity', text: 'Default validity period, in seconds, minutes, hours, days or years (days by default); a template shorter than a day lists in hours' },
          { label: 'Copy', text: 'Clone an existing template and modify it' },
          { label: 'Source filter', text: 'Choose Custom in the toolbar to hide the built-in templates and work with your own only. Remembered per browser' },
          { label: 'Deactivate', text: 'A deactivated template, built-in ones included, is no longer offered by the Issue Certificate form nor to Windows autoenrollment, and shows an Inactive badge. Activate brings it back. A built-in template can be deactivated, not edited: copy it to change it' },
          { label: 'Import/Export', text: 'Share templates as JSON files between UCM instances: the page exports one template at a time, and an import file may hold one or several' },
          { label: 'qcStatements', text: 'Optional ETSI EN 319 412-5 statements added to every certificate issued from the template: QcCompliance, QcType (signature, seal or website), QcSSCD, QcPDS (HTTPS URL and two-letter language), QcRetentionPeriod, QcLimitValue, QcCClegislation (for a certificate qualified under a non-EU legal framework) and the semantics identifier. WSTEP applies those of the template it matched; EST and mTLS issue without a template, and a qcStatements extension in a CSR is ignored. QcIdentMethod, QcQSCDlegislation and PSD2 statements are not supported' },
          { label: 'Policy OIDs', text: 'Extra certificate policy OIDs (for example the ETSI QCP-n, QCP-l, QCP-n-qscd, QCP-l-qscd and QCP-w policies), added after the CA\'s own policy, WSTEP included; a CA/Browser Forum validation type comes first instead' },
          { label: 'Validation type (CA/Browser Forum)', text: 'None, DV, OV, IV or EV: sets the reserved CA/Browser Forum policy OID (DV 2.23.140.1.2.1, OV 2.23.140.1.2.2, IV 2.23.140.1.2.3, EV 2.23.140.1.1) among the policy OIDs and removes the other three. The OID asserts compliance with the CA/Browser Forum requirements; UCM adds what you declare and does not check it (the conformance lint, CA/Browser Forum profile, checks an issued certificate). A template holds one at most: two are refused, and so is anyPolicy beside it. On issuance the OID comes first; when the CA\'s own policy is anyPolicy (the default), its CPS URI moves onto the OID and anyPolicy is left out. The certificate detail shows the type read from the certificate, and ACME profiles show the type of their template. A CA whose certificate lists its own policies, without anyPolicy or that OID, does not let it through policy validation (RFC 5280 §6.1.3)' },
          { label: 'Custom extensions', text: 'Extensions UCM does not model, each an OID, a critical flag and the DER value in hex, added as given to every certificate issued from the template (issue form, Sign CSR, ACME, SCEP, WSTEP, approvals; renewals keep them). The issue form can add more or replace one of the same OID. Extensions UCM sets itself are refused: use their own settings. A client that does not recognise a critical extension rejects the certificate' },
          { label: 'Key Type', text: 'RSA-2048, RSA-3072, RSA-4096, EC-P256, EC-P384 or EC-P521, with a SHA-256, SHA-384 or SHA-512 digest, or ML-DSA-44, ML-DSA-65 or ML-DSA-87. The digest is the issuing CA\'s signing hash, not the leaf key\'s: it still applies to an ML-DSA leaf under an RSA or EC CA, and an ML-DSA CA ignores it' },
          { label: 'Digest preference (v2.251)', text: 'Every path that issues from the template (issue form, Sign CSR, ACME, SCEP, WSTEP, TSA signer; EST uses no template) signs with its digest, raised to the one matching the CA key: SHA-384 for P-384, SHA-512 for P-521. When a policy forbids it, the closest stronger digest allowed signs instead, and the result says "Signature digest X replaced by Y by policy"' },
          { label: 'Brainpool', text: 'EC-BP256, EC-BP384 and EC-BP512 (RFC 5639, listed under Brainpool in key type lists, hidden in FIPS mode). OpenSSL and Windows read their chains and signatures, but Chrome, Firefox, Go, rustls, GnuTLS and Java without Bouncy Castle refuse them for TLS, and Windows Schannel does not enable them by default. On an HSM, only PKCS#11 providers hold them' },
        ]
      },
      {
        title: 'Windows Autoenrollment',
        icon: WindowsLogo,
        items: [
          { label: 'Allow autoenrollment', text: 'Advertise the template as autoEnroll=true in Certificate Enrollment Policy so GPO/Kerberos clients request it automatically at logon. Off by default, manual enrollment stays possible without it' },
          { label: 'Build subject from Active Directory', text: 'Derive the subject and SAN from the requester\'s AD object (via the AD Connector) instead of requiring the client to supply one, for unattended GPO autoenrollment. On the Kerberos endpoints a subject named in the request is ignored and computer accounts are refused; machine templates always take the computer\'s DNS name' },
          { label: 'Restrict enrollment to AD group', text: 'Only members of the configured AD group (nested membership included) may enroll over the Kerberos endpoint. Blank = any authenticated principal. Not enforced on the Username/Password endpoint' },
          { label: 'Pinned subject fields', text: 'Force C/ST/L/O/OU values onto every certificate issued over WSTEP, overriding the CSR or AD derivation for those fields. CN and SAN are never affected, leave a field blank to keep it dynamic' },
          { label: 'Common name pattern', text: 'Builds the CN from fixed text and directory variables, e.g. {hostname}-WiFi or {displayName}, for a template whose subject UCM builds. Only the CN changes: the SAN and the SID extension stay the directory\'s. A variable left empty or a CN over 64 characters refuses the request, and so does a subject that a certificate of the same CA already carries for another account' },
        ]
      },
    ],
    tips: [
      'Create separate templates for TLS servers, clients, and code signing',
      'Use the Copy action to quickly create variations of a template, including of a system one',
      'Templates with autoenrollment flags list AD / Auto / ACL / Pinned under Marks in their detail',
    ],
    related: ['Certificates', 'CSRs', 'CAs']
  },

  // ===== CRL/OCSP =====
  crlocsp: {
    title: 'CRL & OCSP',
    subtitle: 'Certificate revocation services',
    overview: 'Manage Certificate Revocation Lists (CRL) and Online Certificate Status Protocol (OCSP) services. These services allow clients to verify whether a certificate has been revoked.',
    sections: [
      {
        title: 'CRL Management',
        icon: ClockCounterClockwise,
        items: [
          { label: 'List and detail', text: 'A line above the list says whether the OCSP responder is active and how many requests it answered. Each authority with its CRL number, publication, next update, OCSP and a state read from the CRL dates (Up to date, Under 24 h, Revocations missing, Expired, No CRL). A name opens its detail: Overview, Publication (schedule, delta CRL, deployment), OCSP (responder, delegated responder) and Distribution points (named URLs, CDP, OCSP and CA Issuers URLs, CPS)' },
          { label: 'Auto-Regeneration', text: 'Toggle automatic CRL regeneration per CA, in the Publication tab of its detail' },
          { label: 'Manual Regenerate', text: 'Force CRL regeneration immediately' },
          { label: 'Download CRL', text: 'Download the CRL as PEM (.crl file); the DER form is served at the CDP URL' },
          { label: 'CRL deployment', text: 'Attach an SSH/SFTP target to push every regenerated CRL automatically. Each binding selects PEM or DER, its destination path, optional parent CRLs and its own reload command' },
          { label: 'CDP URL', text: 'CRL Distribution Point URL to embed in certificates' },
          { label: 'Validity', text: 'Per-CA CRL validity from 1 day up to 5 years (90d/180d/1y/3y/5y for offline CAs that cannot re-sign on schedule). A warning appears past one year, relying parties may keep stale revocation data for the whole window' },
          { label: 'Signature digest', text: 'SHA-256, SHA-384 or SHA-512 for an RSA or EC CA. An Ed25519, Ed448 or ML-DSA CA signs without one: a digest stored for it earlier is shown as ignored, with a Clear button' },
          { label: 'Default digest (v2.251)', text: 'Without a digest set, a P-384 or P-521 CA signs its CRLs with SHA-384 or SHA-512. CRLs already issued keep theirs: the next one follows' },
          { label: 'External CRL', text: 'Key-less/offline CAs cannot self-sign a CRL, upload one generated next to the offline key from the CA detail view; it is validated (signature, issuer, monotonicity) and served at the same CDP URL (v2.215)' },
          { label: 'Revocations missing', text: 'The CRL in service does not list a revocation UCM knows: clients still accept that certificate. The page says why and what to do. For a CA whose key is kept elsewhere, download the list, revoke those certificates where the key is, then upload the new CRL' },
          { label: 'Delta CRL', text: 'When delta CRLs are enabled, a new delta is generated right after each complete CRL, so the delta served always refers to the latest base' },
          { label: 'CRL number', text: 'Base and delta CRLs of a CA share one increasing number, never given to two CRLs, even when two generations run at once. The highest number reached is kept per CA name and key and travels in backups, so a CA restored on another server, or deleted and imported again, continues from it' },
        ]
      },
      {
        title: 'OCSP Service',
        icon: Globe,
        items: [
          { label: 'Status', text: 'Indicates whether the OCSP responder is active for each CA' },
          { label: 'AIA URL', text: 'Authority Information Access URLs, OCSP responder and CA Issuers certificate download endpoints embedded in issued certificates' },
          { label: 'Cache', text: 'Response cache with automatic daily cleanup of expired entries' },
          { label: 'Total Queries', text: 'Number of OCSP requests answered since the service started, and how many were served from the cache' },
          { label: 'HTTP caching', text: 'An answer without a nonce can be kept by HTTP caches until its nextUpdate, an hour at most (RFC 5019 §6.2: Expires, Last-Modified, ETag); an answer with a nonce is not reused' },
          { label: 'Delegated Responder', text: 'Sign responses with a dedicated OCSPSigning certificate instead of the CA key, assign one per CA from its panel on this page' },
          { label: 'Responder Auto-Renewal', text: 'A daily task re-issues the delegated responder certificate before expiry (same key pair, renewed at par) and rebinds it, enabled by default. The switch and its window (days before expiry, default 30) are in Settings › Security' },
        ]
      },
    ],
    tips: [
      'Enable auto-regeneration to keep CRLs fresh after certificate revocations',
      'Copy CDP, OCSP, and AIA CA Issuers URLs to embed them in your certificate profiles',
      'OCSP provides real-time revocation checking and is preferred over CRL',
    ],
    related: ['Certificates', 'CAs']
  },

  // ===== SCEP =====
  scep: {
    title: 'SCEP',
    subtitle: 'Simple Certificate Enrollment Protocol',
    overview: 'SCEP enables network devices (routers, switches, firewalls) and MDM solutions to automatically request and obtain certificates. Devices authenticate using a challenge password.',
    sections: [
      {
        title: 'Tabs',
        icon: ListChecks,
        items: [
          { label: 'Profiles', text: 'The page opens on the profiles, under a line saying whether SCEP answers, the CA and address of the default profile and the last operation. A name opens its detail with Enable or Disable, Regenerate the password… (the new value is shown once, to copy before closing), Edit and Delete. While nothing is set up, the page offers SCEP setup instead of an empty list' },
          { label: 'Default profile', text: 'The address without a profile name, /scep/pkiclient.exe, served by the CA chosen in the settings. Its detail holds the challenge password of that CA: Show, Copy, Regenerate, and the Cisco IOS example' },
          { label: 'Requests', text: 'Pending, approved and rejected SCEP enrollment requests, filtered by the state chips, searched and paged by the server; a request opens its detail with Approve and Reject' },
          { label: 'Intune app registrations', text: 'Entra app registrations (tenant ID, client ID, client secret) shared by the profiles that validate Intune challenges; an empty secret on edit keeps the current one, Test connection requests a token and discovers the service without consuming any challenge, and an app still used by a profile cannot be deleted' },
          { label: 'Settings', text: 'SCEP server settings in a form with its save bar: CA selection, auto-approve, challenge validity (a value outside the server range is refused before saving)' },
        ]
      },
      {
        title: 'Configuration',
        icon: Gear,
        items: [
          { label: 'Signing CA', text: 'Select which CA signs SCEP-enrolled certificates. Devices encrypt their request to this CA, so it must hold an RSA key in software: EC, HSM-backed, keyless, offline and revoked CAs are not listed (v2.248)' },
          { label: 'Auto-Approve', text: 'Automatically approve requests with valid challenge passwords, or renewals signed by a certificate the same endpoint issued. Auto-approval needs a challenge password, or Intune validation on a profile: without one every new enrollment is refused, so it is not saved; a profile or a setting saved so before shows Enrollment refused' },
          { label: 'Serve on plain HTTP', text: 'Off by default. Also answers SCEP on the HTTP protocol port (8080 by default), at http://your-server:8080/scep/pkiclient.exe and the profile URLs, for clients such as sscep that cannot use HTTPS. RFC 8894 §7.10: SCEP messages are already protected, the CMS envelope keeps the challenge password private' },
          { label: 'Challenge Password', text: 'Shared secret that devices use to authenticate enrollment. A renewal (RenewalReq) signed by a certificate that the same endpoint (profile or global) issued is authenticated by that certificate, so its challenge is not checked and rotating the secret does not stop enrolled devices from renewing (RFC 8894 §2.4). Any other certificate still needs the endpoint\'s challenge' },
          { label: 'Device keys (v2.248)', text: 'A device signs its request with an RSA, ECDSA, Ed25519 or ML-DSA key; an ML-DSA signature follows RFC 9882 (SHA-512 digest). Ed448 is refused, and ML-DSA too in FIPS mode when the FIPS module does not approve it' },
          { label: 'Request names', text: 'A request whose subject or DNS names break RFC 5280 (a CN over 64 characters, a DNS name with a space, apostrophe or underscore, such as an iOS device name) is refused with its reason, once its challenge is checked and before it is queued, and Intune is told of the refusal; a renewal keeps the names its certificate carries. Build an Intune SAN DNS from a DNS-safe value' },
        ]
      },
      {
        title: 'Profiles',
        icon: Gear,
        items: [
          { label: 'URL segment', text: 'Each profile is served at /scep/<segment>/pkiclient.exe, point each device fleet or MDM profile at its own URL' },
          { label: 'Certificate template', text: 'When a template is bound, its key usage, extended key usage and validity govern every certificate issued through the profile' },
          { label: 'Signature digest (v2.251)', text: 'Certificates issued through a profile are signed with its template\'s digest, raised to the one matching the CA key, as a preference the policies can override. Without a template, the CA key\'s digest applies' },
          { label: 'Per-profile challenge', text: 'Each profile has its own challenge password, stored encrypted, with the same expiry window as the global challenge' },
          { label: 'Default endpoint', text: 'The unlabelled /scep/pkiclient.exe endpoint keeps serving the global configuration' },
          { label: 'Microsoft Intune validation', text: 'A profile can validate against Intune\'s own per-device SCEP challenge instead of a static password: pick an app registration from the Intune app registrations tab (SCEP challenge validation + Application.Read.All permissions), Auto-Approve stays required; on upgrade each existing profile gets an app named after it, deduplicated by tenant and client' },
          { label: 'Manual approval', text: 'A request that came through a profile is approved with that profile\'s template (validity, key usages), exactly as auto-approval would issue it. The details show everything that will be issued before you approve; UCM signs nothing else' },
          { label: 'Purposes no enrollee may hold', text: 'A template bound to a profile cannot carry OCSP signing, timestamping, any purpose or Smartcard Logon, and a SCEP renewal never carries them over; Smartcard Logon is allowed when the profile validates against Intune, which vouches for the identity' },
          { label: 'RA certificate', text: 'Off by default. When on, the profile has its own registration authority certificate, issued by its CA when the profile is saved: RSA-3072, digitalSignature and keyEncipherment, the Certificate Request Agent EKU, 365 days, replaced with a new key 30 days before its end. GetCACert serves it with the CA chain up to the root, clients encrypt their requests to it and it signs the replies. Windows needs it when the Intune profile names the root CA; Apple devices are not tested with it yet. Renew RA certificate replaces it at once, the previous one still decrypting until it expires; a second renewal revokes the one before it. Its private key is never exported nor used for another role. In high availability, it can be turned on once every node runs 3.7' },
          { label: 'SCEP setup', text: 'SCEP setup (head of the profiles) connects Microsoft Intune, another MDM or a network device in steps: the Entra app registration for Intune (created, then tested), the profile (its CA, template and challenge password, generated or typed), then the values to report: the URL for each platform (Windows without /pkiclient.exe), the Root Certificate with its SHA-1 thumbprint, the template\'s key usages and validity, the trusted certificates to download as .cer, the Cisco IOS snippet for a device. The button of each step says what it saves: closing keeps what was saved and the next opening picks it up as long as the page stays open. Values to report, in a profile\'s detail, shows them again' },
        ]
      },
    ],
    tips: [
      'Use unique challenge passwords per CA for better security auditing',
      'Auto-approve is convenient but review requests manually in high-security environments',
      'SCEP URL: https://your-server:8443/scep/pkiclient.exe for the configured CA, https://your-server:8443/scep/<profile>/pkiclient.exe for a profile',
      'Intune profiles need Auto-Approve on. Intune\'s enrollment is a synchronous validate-then-issue round trip with no approval queue on its side',
    ],
    warnings: [
      'The challenge password belongs in the CSR, which travels inside the CMS envelope encrypted to the CA (RFC 8894 §2.4), so plain HTTP does not expose it; a client that sends it as a signed attribute outside the envelope does, over HTTP and to anything that logs the request',
    ],
    related: ['Certificates', 'CAs']
  },

  // ===== EST =====
  est: {
    title: 'EST',
    subtitle: 'Enrollment over Secure Transport',
    overview: 'EST (RFC 7030) provides secure certificate enrollment over HTTPS with mutual TLS (mTLS) or HTTP Basic authentication. Ideal for modern enterprise environments requiring standards-based enrollment with strong transport security.',
    sections: [
      {
        title: 'Tabs',
        icon: ListChecks,
        items: [
          { label: 'Service', text: 'The state line gives the CA, the address to copy and the last operation; the sheet below gives the authentication accepted (client certificate, or client certificate or password once HTTP Basic credentials are saved), the validity, the certificates issued and the requests refused, one address per CA label, and the address of each operation, folded' },
          { label: 'Settings', text: 'Enable EST, issuing CA, validity, chain in responses, CA labels, HTTP Basic credentials and the names a certificate may request, in a form with its save bar; a repeated label blocks the save' },
        ]
      },
      {
        title: 'Authentication',
        icon: ShieldCheck,
        items: [
          { label: 'mTLS (Mutual TLS)', text: 'Client presents a certificate during TLS handshake, strongest authentication method' },
          { label: 'HTTP Basic Auth', text: 'Username/password fallback when mTLS is not available. With allow_empty_username set through PATCH /api/v2/est/config, a client may also send an empty username with the password (RFC 7030 §3.2.3, v2.252). A username is saved only with a password, and without a colon (:); leave the username empty to accept client certificates only. A username saved without a password before shows a notice: Basic stays off until a password is saved' },
          { label: 'Presented certificate', text: 'For /simpleenroll and /serverkeygen over mTLS, a certificate signed by the EST CA must be one it still holds: revoked, superseded or deleted certificates are refused (RFC 7030 §3.3.2). A certificate another CA of this server issued is refused once it or a CA above it is revoked, once it expired, or once its renewal replaced it. The sign-in certificate of a disabled UCM account is refused. One from an authority this server does not hold is left to the TLS layer' },
          { label: 'Names a certificate may request', text: 'By default a client certificate obtains only the names it already carries, and no key usage it lacks. Choose Any name for devices that make their first enrollment with a manufacturer certificate (IDevID): any device certificate can then obtain a certificate for any name. A first enrollment that carries the EST password may ask for any name; a re-enrollment always keeps the names of its certificate' },
          { label: 'tls-unique linking', text: 'A CSR with a challengePassword must carry the tls-unique value of its TLS 1.2 connection to UCM (RFC 7030 §3.5); it is refused with 400 when the value differs or cannot be verified (TLS 1.3, a proxy in front). /csrattrs does not ask for one. ignore_challenge_password, set through PATCH /api/v2/est/config, skips the check for a client that puts a password there (v2.252)' },
          { label: 'Compromised keys', text: 'A CSR whose key was revoked as compromised is refused with 400 (v2.252)' },
        ]
      },
      {
        title: 'Endpoints',
        icon: Globe,
        items: [
          { label: '/cacerts', text: 'Retrieve the CA certificate chain (no authentication required)' },
          { label: '/simpleenroll', text: 'Submit a CSR and receive a signed certificate' },
          { label: '/simplereenroll', text: 'Renew an existing certificate (requires mTLS; without a client certificate: 403). A CSR without SubjectAltName renews the certificate\'s own names, or none when it had none, instead of a name built from the CN (RFC 7030 §4.2.2, v2.252)' },
          { label: '/csrattrs', text: 'Get CSR attributes recommended by the server: keyUsage, subjectAltName and extKeyUsage as bare OIDs (RFC 9908 §5.2, v2.252). csrattrs_legacy_encoding, set through PATCH /api/v2/est/config, serves the former shape (the OIDs inside an extensionRequest) for a client that needs it' },
          { label: 'Errors', text: 'Enrollment refusals, rate limiting included, come as a plain-text message (text/plain, RFC 8951 §5) saying why, such as a body that is not base64 or not a PKCS#10 CSR, or the CA\'s name constraints (v2.252)' },
          { label: '/serverkeygen', text: 'Server generates a key pair and returns certificate + key. The key takes the issuing CA\'s strength, in the family of the request\'s key when RSA or EC (its size or curve is ignored), else the CA\'s, moved to the closest type the policies allow. The key comes as unencrypted PKCS#8 under TLS; a CSR naming the mTLS certificate\'s key (AsymmetricDecryptKeyIdentifier) gets it encrypted to that certificate, by key transport for RSA of 2048 bits or more (keyEncipherment) or key agreement for EC (keyAgreement), with the algorithms the CSR\'s SMIMECapabilities list, in a key package signed by an EST key generator certificate that the issuing CA issues for this purpose (Ed25519 under an Ed448 CA, v2.252)' },
        ]
      },
    ],
    tips: [
      'EST is the modern replacement for SCEP: prefer EST for new deployments',
      'Use mTLS authentication for highest security. Basic Auth is a fallback',
      'The /simplereenroll endpoint requires the client to present its current certificate via mTLS',
      'Copy the addresses from the page to configure your EST clients',
    ],
    warnings: [
      'EST requires HTTPS: the client must trust the UCM server certificate or CA',
      'mTLS authentication requires proper TLS termination config (reverse proxy must forward client certs)',
    ],
    related: ['Certificates', 'CAs', 'SCEP', 'ACME']
  },

  // ===== TSA =====
  tsa: {
    title: 'TSA',
    subtitle: 'Time Stamp Authority',
    overview: 'TSA (RFC 3161) provides trusted timestamps that prove a document or hash existed at a specific point in time. Used for code signing, legal compliance, and audit trails.',
    sections: [
      {
        title: 'Tabs',
        icon: ListChecks,
        items: [
          { label: 'Service', text: 'The state line gives the CA, the /tsa URL to copy and the last operation; the sheet below gives the signing certificate, the policy, the hashes a request may carry, the time-stamps issued and the requests refused, and the OpenSSL usage, folded' },
          { label: 'Settings', text: 'Enable TSA, signing CA, policy OID, signing certificate and strict mode, in a form with its save bar; Generate a signing certificate stays in its section' },
        ]
      },
      {
        title: 'Configuration',
        icon: Gear,
        items: [
          { label: 'Signing CA', text: 'The CA that issues the dedicated signing certificate. Its own certificate signs timestamp tokens only when no dedicated signer is set and Require dedicated certificate is off. A CA outside its validity period does not sign: /tsa answers 503. Strict verifiers (openssl ts -verify, jarsigner) refuse tokens signed by a CA certificate, and the page warns while the CA signs' },
          { label: 'Policy OID', text: 'Object Identifier for the TSA policy, included in every timestamp response. The default 1.2.3.4.1 is OpenSSL\'s example OID, a placeholder the page warns about: use an OID from your organization\'s arc' },
          { label: 'Enable/Disable', text: 'Toggle the TSA endpoint on or off without losing configuration' },
          { label: 'Require dedicated certificate', text: 'On by default: refuse to sign timestamps with the CA certificate itself, so /tsa answers 503 until a dedicated end-entity signing certificate with a critical timeStamping EKU (RFC 3161) is set. Turning it off is not RFC 3161 compliant; an installation upgraded from 2.x whose TSA signed with its CA keeps it off, and the overview shows a warning' },
                  { label: 'Signing certificate (v2.217)', text: 'Sign tokens with a dedicated end-entity certificate picked from issued certificates (timeStamping EKU, RSA, ECDSA or ML-DSA key held by UCM; Ed25519 and Ed448 certificates are not offered, nor ML-DSA in FIPS mode when the FIPS module does not approve it). Renewals are followed automatically; an expired or revoked signer fails requests with 503 and never falls back to the CA certificate' },
                  { label: 'Generate a signing certificate (v2.218)', text: 'One-click issuance of a purpose-built RFC 3161 signer: CA:FALSE, KeyUsage digitalSignature only, and a critical exclusive timeStamping EKU, the shape strict verifiers (openssl ts -verify) require. Issued from the configured TSA CA and selected automatically when no usable signer is set. The certificate has source "manual": add "manual" to the auto-renewal sources or renew it yourself before expiry' },
        ]
      },
      {
        title: 'Usage',
        icon: Clock,
        items: [
          { label: 'Create Request', text: 'openssl ts -query -data file.txt -sha256 -cert -out request.tsq (-cert asks for the signer certificate in the response, which openssl ts -verify needs)' },
          { label: 'Send to TSA', text: 'curl -H "Content-Type: application/timestamp-query" --data-binary @request.tsq https://your-server/tsa -o response.tsr' },
          { label: 'Verify', text: 'openssl ts -verify -data file.txt -in response.tsr -CAfile ca-chain.pem (dedicated RSA or ECDSA signer; a token signed by the CA certificate fails with "unsuitable certificate purpose"). An ML-DSA token fails openssl ts -verify: check its signature with openssl cms -verify (OpenSSL 3.5 or later), then compare the message imprint with the hash of the file' },
        ]
      },
    ],
    tips: [
      'TSA timestamps are used in code signing to ensure signatures remain valid after certificate expiry',
      'The TSA endpoint accepts HTTP POST with Content-Type: application/timestamp-query (or application/octet-stream)',
      'A request carrying any extension is refused with unacceptedExtension, and a malformed one with badDataFormat (RFC 3161 §2.4.1)',
      'Tokens carry genTime in whole seconds with a declared accuracy of 1 second, and the request message imprint copied as sent',
      'Use SHA-256 or stronger hash algorithms when creating timestamp requests',
      'No authentication is required: the TSA endpoint is publicly accessible like CRL/OCSP',
    ],
    warnings: [
      'A dedicated signing certificate must be set before /tsa signs: generate one in the configuration',
      'openssl ts -verify and jarsigner refuse tokens signed by the CA certificate: RFC 3161 requires a dedicated signer with a critical, exclusive timeStamping EKU. Generate one in the configuration',
      'The TSA endpoint is a public protocol endpoint: do not put sensitive data in timestamp requests',
    ],
    related: ['CAs', 'Certificates', 'CRL & OCSP']
  },

  // ===== CODE SIGNING =====
  codeSigning: {
    title: 'Code Signing',
    subtitle: 'Sign programs from a CI',
    overview: 'A CI signs Windows programs (EXE, DLL, MSI) with a certificate of UCM. It sends the digest of the file only, and the private key stays in UCM.',
    sections: [
      {
        title: 'Profiles',
        icon: ListChecks,
        items: [
          { label: 'Profile', text: 'One certificate, what may be signed with it, and the API keys it accepts' },
          { label: 'New key', text: 'The API key of a CI, shown once with the commands to paste. It signs with this profile and does nothing else' },
          { label: 'Disable', text: 'Takes effect at once: no key of the profile signs any more' },
          { label: 'Delete', text: 'Revokes its keys. The private key of its certificate can be exported again if no other profile uses it' },
        ]
      },
      {
        title: 'Signatures',
        icon: Clock,
        items: [
          { label: 'Search', text: 'By the digest of the file first, then by profile, key, certificate, state and date' },
          { label: 'File', text: 'The name the CI declared: UCM never sees the file, so it does not verify it' },
          { label: 'Maybe signed', text: 'A signature may have been made, and UCM did not return it: it is not counted as signed' },
        ]
      },
    ],
    tips: [
      'Renew the certificate in place: the profile follows it',
      'Give each CI its own key, limited to its addresses',
    ],
    warnings: [
      'If a key leaks: revoke it, search what it signed, and revoke the certificate if a file should not have been signed',
    ],
    related: ['Certificates', 'TSA', 'My Account']
  },

  // ===== ACME =====
  acme: {
    title: 'ACME server',
    subtitle: 'Certificates to ACME clients',
    overview: 'UCM is the ACME server (RFC 8555) of your network: ACME clients obtain certificates signed by your CAs, with one CA per domain where needed. Certificates from an outside authority are under Public certificates.',
    sections: [
      {
        title: 'Tabs',
        icon: ListChecks,
        items: [
          { label: 'Tabs', text: 'The state line under the title says whether the server answers, the CA that signs, the directory URL to copy and the last operation. The tabs reach the accounts, orders, domains, EAB credentials, devices, certificates issued and, last, the settings. The address keeps the view (?tab=)' },
          { label: 'Accounts', text: 'The page opens on the server accounts: chips by state, Contact, Created, State and Orders. An account opens its detail on Account, Orders and Challenges, with Disable the account… (final, RFC 8555 §7.3.6) and Delete' },
        ]
      },
      {
        title: "Renewal Information (ARI, RFC 9773)",
        content: "The local ACME server advertises a renewalInfo resource so clients learn the ideal moment to renew each certificate.",
        items: [
          { label: "Suggested window", text: "Returns a start/end window centered before expiry so renewals spread over time" },
          { label: "Revocation", text: "A revoked certificate returns a window in the past so compliant clients renew immediately" },
          { label: "Unauthenticated", text: "renewalInfo is a plain GET, no account or JWS required (RFC 9773)" },
          { label: "ACME proxy (v2.252)", text: "For a certificate issued through the proxy, the upstream CA's window is relayed with its Retry-After, kept up to an hour. The window is computed locally when the CA announces no renewalInfo or gives no usable answer, or when the certificate is revoked in UCM" },
        ]
      },
      {
        title: 'Local ACME Server',
        icon: HardDrive,
        items: [
          { label: 'Configuration', text: 'Enable/disable the built-in ACME server, select default CA' },
          { label: 'Local Domains', text: 'Map internal domains to specific CAs for multi-CA issuance' },
          { label: 'Accounts', text: 'View and manage registered ACME client accounts' },
          { label: 'Account e-mail (v2.218)', text: 'The contact e-mail of a local account can be edited from its detail panel. Per RFC 8555 the contact belongs to the ACME client, so its next account update may overwrite the value' },
          { label: 'History', text: 'Track all ACME certificate issuance orders' },
                  { label: 'Local orders (v2.217)', text: 'The Orders view lists the built-in server orders with a status filter, per-order delete and a purge action; expired non-issued orders are purged automatically every 6 hours, and a default signing digest applies to orders without a profile. Since v2.218 the purge also removes leftover pending sibling challenges of already-validated authorizations, and since v2.252 the expired and used nonces' },
                  { label: 'Profiles and templates (v2.221)', text: 'Certificate profiles (draft-ietf-acme-profiles) are advertised in the directory and selected by the client per order. Each profile sets validity and digest and can bind a certificate template, whose key usage and extended key usage then govern the issued certificate' },
                  { label: 'Default profile', text: 'Most clients request no profile. The default profile, chosen under the profiles, applies to their orders; without one they get 90 days and the default digest' },
                  { label: 'Revocation (v2.248)', text: 'The certificate a client sends to revoke must match the stored one byte for byte. Only an RSA or EC P-256, P-384 or P-521 certificate key can sign the request itself: revoke an ML-DSA, EdDSA or Brainpool certificate with the account that ordered it' },
                  { label: 'Revocation by authorizations (v2.252)', text: 'An account holding valid, unexpired authorizations for every name and IP address of a certificate this ACME server issued may revoke it, even if another account ordered it (RFC 8555 §7.6). Authorizations granted by auto-approval do not count' },
                  { label: 'Auto-approved domains', text: 'An authorization granted by auto-approval is used only while its domain is auto-approved. Clear the option or remove the domain, and the client has to answer a challenge again' },
                  { label: 'Requested dates (v2.252)', text: 'An order may ask for notBefore and notAfter (cert-manager duration, lego --not-after): the certificate carries exactly those dates. A window longer than the profile\'s validity, outside the issuing CA\'s, forbidden by a policy or already past is refused instead of issued with other dates' },
                  { label: 'Expiry (v2.252)', text: 'An order past its expiry, or whose valid authorization has expired, can no longer be finalized: it becomes invalid and the client places a new order. An expired valid authorization reads expired' },
                  { label: 'Challenges (v2.252)', text: 'Reading a challenge with an empty payload never starts its validation: the client posts {} for that. A tls-alpn-01 certificate must carry exactly the validated name or IP address as its subject alternative name' },
                  { label: 'CAA identities (v2.252)', text: 'The directory advertises the configured CAA identifiers as caaIdentities, else the public ACME host, the same list finalize checks the CAA records against' },
        ]
      },
      {
        title: 'EAB Credentials (Server-side)',
        icon: Key,
        content: 'When UCM acts as an ACME server, External Account Binding (RFC 8555 §7.3.4) lets you require pre-issued credentials before clients can register accounts:',
        items: [
          { label: 'Issue', text: 'Generate a new kid + HMAC key pair from ACME → EAB Credentials' },
          { label: 'Distribute', text: 'Hand the kid + HMAC to the client (cert-manager, certbot, acme.sh)' },
          { label: 'Bind', text: 'The client signs a JWS over the MAC key on newAccount to bind its ACME account' },
          { label: 'Revoke', text: 'Revoke a kid at any time, existing accounts continue to work, new bindings are refused. To rotate, create a new kid and revoke the old one' },
          { label: 'Audit', text: 'Issuance, rotation and revocation are audited under the operator who performed them' },
          { label: 'Domain restrictions', text: 'Limit a credential to the domains it may request: * (any), *.example.com (all sub-domains), or an explicit list, an empty list blocks issuance entirely. Enforced on new-order/new-authz, server and proxy; only meaningful when EAB is required' },
          { label: 'Validation types, profiles and limits', text: 'Limit a credential to validation types (DV, OV, IV, EV, or No type: no CA/Browser Forum policy), read from the template of the ACME profile, else from the CA/Browser Forum mode of the CA, else from the CA\'s own policy with its CPS when it is a reserved OID, and to ACME profiles; add issuance limits such as 10 certificates every 10 minutes, for every type or one. A type or profile left out refuses new-order (unauthorized); a limit reached refuses new-order and finalize (rateLimited, with Retry-After). Built-in ACME server only' },
        ]
      },
      {
        title: 'Devices (Apple attestation)',
        icon: Fingerprint,
        content: 'An Apple device obtains a certificate for a key its hardware protects: Apple attests which device holds the key, and UCM issues only to the devices of the list. The service is off until it is turned on in ACME → Devices.',
        items: [
          { label: 'Settings', text: 'The issuing CA (never one in CA/Browser Forum mode), the ACME profile that sets the validity and the template, and whether the serial number or UDID goes in the certificate (off by default)' },
          { label: 'List', text: 'One entry per device: its serial number or UDID exactly as it shows it, case included, and the name and addresses its certificates carry. Add them one by one or import a CSV' },
          { label: 'Device profile', text: 'The Apple payload uses the device directory URL shown in the tab, with a hardware-bound key and an attestation (HardwareBound and Attest true). The device directory asks for no external account binding and orders nothing but device certificates' },
          { label: 'What is issued', text: 'The certificate carries the attested key and the names of the entry. Nothing else of the request is taken over; a name it asks for that is not in the entry refuses it' },
          { label: 'Remove or disable', text: 'New and open orders are refused. Certificates already issued stay valid: the removal lists them and offers to revoke them' },
          { label: 'Privacy', text: 'Of an attestation, UCM keeps the fingerprint of the key and the format only. The serial number or UDID an order names also stays in the order and its authorization (deleted about 7 days later when nothing was issued, else kept until the order or its account is deleted), in its approval request if any, and in the audit log for the retention of that log (without limit by default), even once the device is removed' },
        ]
      },
      {
        title: 'ACME on Internal / Private IPs',
        icon: ShieldCheck,
        content: 'HTTP-01 and TLS-ALPN-01 validation works out of the box for RFC1918, loopback, .lan / .local / .corp targets, UCM\'s primary deployment model.',
        items: [
          { label: 'Toggle', text: 'Settings → Allow private and internal addresses (default: on)' },
          { label: 'Toggle', text: 'Public certificates, Settings → Allow loopback ACME CA, opt in for a colocated CA on 127.0.0.1 (default: off); it also governs the connection test, the creation and registration of a CA account, and the directory and proxy upstream URLs of the settings' },
          { label: 'Always blocked', text: 'Cloud metadata IPs (169.254.169.254, fd00:ec2::254, etc.) are blocked unconditionally' },
        ]
      },
      {
        title: 'Multi-CA Resolution',
        icon: TreeStructure,
        content: 'When an ACME client requests a certificate, UCM resolves the signing CA in this order:',
        items: [
          '1. Local Domain mapping: exact domain match, then parent domain',
          '2. DNS Domain mapping: checks the issuing CA configured for the DNS provider',
          '3. Global default: the CA set in ACME server configuration',
          '4. Only when none of the above chose a CA: the first intermediate CA able to sign (private key, online, valid, not revoked), offered for issuance and free of limits (CA/Browser Forum mode, name constraints, an extended key usage without server authentication); without one, the first CA able to sign, a root included',
          'A chosen CA (domain mapping or default) that cannot sign (deleted, without its private key, offline or revoked) refuses the order: no other CA signs instead',
        ]
      },
      {
        title: 'IP Address Certificates (RFC 8738)',
        icon: Globe,
        content: 'The local ACME server can issue certificates for IPv4 and IPv6 addresses, not just DNS names. Use the "ip" identifier type in the order.',
        items: [
          { label: 'Identifier', text: 'Order with { "type": "ip", "value": "192.0.2.10" } (IPv4) or an IPv6 literal like 2001:db8::1' },
          { label: 'Challenges', text: 'Only HTTP-01 and TLS-ALPN-01 are offered, DNS-01 is forbidden for IP identifiers per RFC 8738' },
          { label: 'TLS-ALPN-01 SNI', text: 'Validation uses the reverse-DNS form (in-addr.arpa / ip6.arpa) as the SNI hostname' },
          { label: 'Issued SAN', text: 'The certificate carries an iPAddress SAN; mixed DNS + IP orders are supported' },
          { label: 'Internal IPs', text: 'RFC1918 and loopback addresses validate out of the box, UCM\'s primary deployment model' },
        ]
      },
      {
        title: 'Persistent DNS Validation (dns-persist-01)',
        icon: ArrowClockwise,
        content: 'The local ACME server can validate domains through a persistent TXT record bound to the ACME account (draft-ietf-acme-dns-persist): clients renew without writing DNS records. Opt-in, off by default.',
        items: [
          { label: 'Record', text: 'Create _validation-persist.<domain> TXT "<issuer-domain>; accounturi=<account URL>", the challenge object advertises both expected values' },
          { label: 'Enable', text: 'Settings → Persistent DNS Validation (dns-persist-01)' },
          { label: 'Wildcard / subdomains', text: 'Append policy=wildcard to also authorize wildcard certificates and subdomains of the validated name' },
          { label: 'persistUntil', text: 'Optional persistUntil=<unix timestamp> stops new validations after that time' },
          { label: 'Security', text: 'The record grants the account key issuance capability for as long as it exists, delete the TXT record to revoke' },
        ]
      },
    ],
    tips: [
      'ACME directory URL: https://your-server:port/acme/directory',
      'When UCM is the ACME server, issue your own EAB credentials in ACME → EAB Credentials',
      'For Kubernetes/cert-manager: see the reference manifests under examples/kubernetes/cert-manager/',
      'Use Local Domains to assign different CAs to different internal domains',
      'The issuing CA must be able to sign: its private key held, online and not revoked',
      'Wildcard domains (*.example.com) require DNS-01 validation',
    ],
    warnings: [
      'Domain validation is required: your server must be reachable or DNS configured',
    ],
    related: ['Public certificates', 'CAs']
  },
  acmeClient: {
    title: 'Public certificates',
    subtitle: 'Certificates from outside authorities',
    overview: 'UCM requests and renews certificates from any RFC 8555 authority (Let\'s Encrypt, ZeroSSL, HARICA…), and its proxy obtains them for your own ACME clients. The certificates your CAs sign over ACME are under ACME server.',
    sections: [
      {
        title: 'Tabs',
        icon: ListChecks,
        items: [
          { label: 'Tabs', text: 'The state line under the title says whether renewal is on, the default CA account, the proxy address once an account serves it, and the last operation. The tabs reach the orders, CA accounts, DNS providers, domains, proxy, certificates obtained and, last, the settings. The address keeps the view (?tab=)' },
          { label: 'First use', text: 'While nothing is set up, the page offers Set up the proxy and Request certificate instead of empty lists' },
          { label: 'Settings', text: 'The renewal, key type and DNS-01 resolver settings are one form saved in one request; the proxy has its own form in ACME Proxy' },
        ]
      },
      {
        title: 'ACME Client',
        icon: Globe,
        items: [
          { label: 'Client', text: 'Request certificates from any ACME CA, Let\'s Encrypt, ZeroSSL, HARICA, or custom' },
          { label: 'Client orders', text: 'The client orders have their own view, with chips by state, the renewal failures on the row, and their detail with the actions their state allows' },
          { label: 'CA accounts', text: 'One or more accounts per CA, several accounts can share the same CA directory URL (e.g. two Let\'s Encrypt accounts for administrative separation); an empty Directory URL defaults to Let\'s Encrypt Production' },
          { label: 'Custom Server', text: 'Set a custom ACME directory URL to use any RFC 8555-compliant CA' },
          { label: 'EAB', text: 'External Account Binding support for CAs that require pre-registration (ZeroSSL, HARICA, etc.)' },
          { label: 'Key Types', text: 'RSA-2048, RSA-4096, ECDSA P-256, ECDSA P-384, Brainpool P-256 or P-384, ML-DSA-44, ML-DSA-65 or ML-DSA-87 for certificate keys; ML-DSA is not offered on a build without it, nor in FIPS mode when the FIPS module does not approve it. A configured default this instance cannot generate fails the order instead of falling back to RSA-2048 (v2.248)' },
          { label: 'Reused key in FIPS mode', text: 'Reusing the key of a source certificate is refused when FIPS mode does not approve that key, ML-DSA included (v2.248)' },
          { label: 'Account Keys', text: 'ES256 (P-256), ES384 (P-384), RS256, or post-quantum ML-DSA-44, 65 and 87 for ACME account keys. Of the ML-DSA keys, Let\'s Encrypt accepts only ML-DSA-44. Change the key, in the ⋯ menu of a registered account, replaces it at the CA without a new account' },
          { label: 'DNS Providers', text: 'Configure DNS-01 challenge providers (Cloudflare, Route53, Tencent DNSPod, Plesk, etc.). Plesk goes through its XML API; Verify TLS Certificate can be turned off for a self-signed panel and a DNS propagation delay added' },
          { label: 'Custom Command', text: 'DNS provider type running a hook the host administrator installed in /etc/ucm/dns-hooks for TXT create/delete, record details passed via DOMAIN, RECORD_NAME, RECORD_VALUE, TTL, ACTION environment variables. The command names the hook file (no path), then its arguments; no shell, configurable timeout' },
          { label: 'Domains', text: 'Map domains to DNS providers for automatic validation' },
          { label: 'Manual DNS', text: 'The order shows the TXT record to create and waits, as long as the CA keeps the order open. Click I have added the record once it is there: UCM checks it, then carries the order to its certificate' },
          { label: 'HTTP-01', text: 'UCM serves the challenge file of its pending orders at /.well-known/acme-challenge/ on the HTTP protocol port (8080 by default): forward that path from port 80 of the domain to UCM. Verify checks the file first, and HTTP-01 orders renew automatically' },
          { label: 'Renewal in place (v2.251)', text: 'A renewal keeps the certificate\'s id and refid, so the HTTPS binding, deployment bindings and webhooks follow it. Certificates that earlier renewals imported as new rows stay in the inventory: archive or delete them by hand' },
          { label: 'Interrupted orders (v2.251)', text: 'An order left processing by a restart goes back to pending with a message, ready for Verify Challenge, within about 15 minutes. A certificate the CA issued before a restart or a failed import is fetched by Check Status, the finalization or the next renewal' },
          { label: 'Stale pending orders (v2.251)', text: 'The renewal task removes the orders left pending for more than 7 days whose order at the CA has expired, or whose expiry is unknown, with their TXT records, and audits each removal. The TXT records of an order whose validation failed are removed once it is invalid' },
          { label: 'Order list (v2.251)', text: 'The Let\'s Encrypt orders tab loads every order, up to 5000, four pages at a time, and retries a page refused with 429 after its Retry-After. A page still missing leaves the orders obtained, with a notice that the list is partial' },
          { label: 'Renewal failures (v2.251)', text: 'An order shows its failed renewal count, with the last error and its date. After 5 failed scheduled renewals it is retried once a day, and each failure, manual ones included, emits the acme_order.renewal_failed event' },
          { label: 'Automatic renewal per order (v2.251)', text: 'A selected order shows an Automatic renewal switch that stops or resumes its renewal. Deleting a certificate after revoking it turns its order\'s renewal off, with a message' },
          { label: 'DNS provider per order (#495)', text: 'A selected DNS-01 order shows a DNS provider choice (the manual one included), and ticked orders in the list can be moved together with Change DNS provider, each order answered on its own. The next renewal uses the new provider; a proxy order, a renewal of another order, an HTTP-01 order and an order still in progress are refused' },
          { label: 'Request refused by the CA (#534)', text: 'When the CA refuses the certificate request, the order shows Request refused with the answer of the CA and the key type sent. If the key is the reason, Choose another key finishes the same order, or its renewal, without validating the domains again. UCM never changes the key by itself. When the answer may have another cause than the key, Send the same request again keeps the key. Public CAs generally refuse Brainpool and ML-DSA keys' },
          { label: 'Certificate request (#534)', text: 'The details of an order show its key and the CSR sent to the CA, to copy or download in PEM or DER' },
          { label: 'Certificate and key (#534)', text: 'Once issued, the order shows its certificate in PEM, to copy; its chain is in the downloaded file. Copy Key puts the private key on the clipboard without showing it, over HTTPS only; Download with key saves it with the certificate. Both need the right to export private keys (read:private_keys), are written to the activity log, and are absent when UCM does not hold the key' },
          { label: 'One renewal at a time (v2.251)', text: 'A renewal or finalization holds its order: a second one started meanwhile gets a 409, and the scheduler skips the order' },
          { label: 'Missing account or provider (v2.251)', text: 'An order whose CA account was deleted, whose DNS provider is disabled, or that reuses the key of a deleted certificate stops before the CA with a message saying what to do. Deleting or deactivating a CA account is refused (409) while issued orders renew through it' },
          { label: 'Compromised keys (v2.251)', text: 'A key revoked as compromised, whatever CA issued its certificate, is refused (409) at the request and before a renewal opens an order, even after that certificate was deleted. A certificate still valid on such a key is not renewed: issue another one, deploy it, then revoke it' },
          { label: 'Revocation at the CA', text: 'Revoking a certificate obtained over ACME (by the client, or by the proxy under an upstream account UCM holds) also revokes it at that CA, whether it is revoked alone, in bulk, by an approved request, as a user certificate, with the enrollment or user it belongs to, as the related member of a pair, or by its key at UCM\'s own ACME server. If the CA does not confirm, the revocation is kept owed and sent again by the renewal task; a hold stays in UCM, ACME having none. If no account of UCM can speak for it, it stays local and a warning says to revoke it with the CA directly. The reason is sent when it is keyCompromise, affiliationChanged, superseded, cessationOfOperation or privilegeWithdrawn' },
          { label: 'Revoke on renewal (v2.251)', text: 'With Revoke old certificate after renewal on (ACME server, Settings › Renewal Policy), the previous version is revoked, there and here, once its deployments use the new one, or at once when no deployment can prove it. Off, it is kept until its end. The CA receives the local reason when it is keyCompromise, affiliationChanged, superseded or cessationOfOperation, and none otherwise. A failed revocation is retried by the renewal task until the certificate expires, emitting acme_order.revocation_failed' },
          { label: 'Renewal threshold (v2.249)', text: 'Days before expiry applies when the CA suggests no renewal window (ARI). A certificate whose lifetime is shorter than 1.5 times that threshold renews in its last third instead' },
          { label: 'Long names (v2.249)', text: 'A first name over 64 characters goes in the subject alternative name alone, marked critical, instead of failing the finalization' },
          { label: 'Domain and wildcard (v2.252)', text: 'An order for a domain and its wildcard gets one TXT value per authorization under the shared name, and the DNS providers add each value next to the others. DuckDNS, Hurricane Electric and FreeDNS keep one value per name, so such an order is refused before the CA is asked, as is a DuckDNS order naming two hosts under one subdomain: request them in separate orders, one after the other' },
          { label: 'TXT cleanup (v2.252)', text: 'Cleanup removes only the TXT value of its order, so another order, or the wildcard and apex sharing the name, keep theirs. DuckDNS, Hurricane Electric and FreeDNS hold one value per name: they clear it only when no other order in progress uses the name' },
          { label: 'Unique names (v2.251)', text: 'A DNS provider or External CA Account name already in use is refused (409), on creation and on rename. The upgrade renamed earlier duplicates "name (2)", "name (3)", oldest first' },
          { label: 'Vercel team (v2.251)', text: 'The Vercel provider takes an optional Team ID for domains owned by a team' },
          { label: 'RFC 2136 provider (v2.252)', text: 'The DNS server can be a host name. A filled-in Zone is used for the names inside it; for other names, or when it is empty, the zone is read from the SOA the configured server returns, then from the system resolver' },
          { label: 'ARI renewal time (v2.252)', text: 'When the CA suggests a renewal window, each certificate renews at the last 6-hour pass before a random moment drawn once inside it. The window is checked again after the CA\'s Retry-After, kept between one minute and one day, and never once the certificate has expired (RFC 9773)' },
          { label: 'CA errors (v2.252)', text: 'A CA error page that is not an ACME problem (an HTML 503) is reported with its HTTP status and Retry-After' },
          { label: 'RcodeZero token (v2.251)', text: 'RcodeZero needs an API token with zone read and write access, not one limited to the ACME permission' },
          { label: 'Checkdomain (v2.251)', text: 'Checkdomain removes a value by rewriting the zone\'s records without it, as its API documents, after reading every page. The SOA, the apex NS and the generated www copies are left out of that rewrite' },
        ]
      },
      {
        title: 'ACME Proxy',
        icon: Globe,
        items: [
          { label: 'Set up the proxy', text: 'Set up the proxy does it in four steps: a DNS provider (created, then tested), its zones (each tested, then added), an upstream CA account (existing, or created from a preset: Let\'s Encrypt by default, ZeroSSL, Google Trust Services, HARICA, another CA; tested, created, registered, then put on /acme/proxy/directory or on its own path), then the proxy URL and certbot, acme.sh and Traefik configurations to copy. The button of each step says what it saves: closing keeps what was saved and the next opening picks it up' },
          { label: 'Upstream CA account', text: 'Select one of the accounts in CA accounts: its directory URL (Let\'s Encrypt, ZeroSSL, any RFC 8555 CA) and EAB credentials are set on that account' },
          { label: 'Account Status', text: 'Shows whether UCM is registered with the upstream CA. Accounts are auto-registered on first proxy request' },
          { label: 'Test Connection', text: 'Verify connectivity to the upstream CA and check if EAB credentials are required' },
          { label: 'Reset Account', text: 'Clear the upstream registration of the selected CA account to force a new registration' },
          { label: 'EAB Credentials', text: 'External Account Binding credentials for CAs that require them (e.g., ZeroSSL, Google Trust), entered on the CA account in CA accounts' },
          { label: 'DNS Challenges', text: 'UCM handles DNS-01 challenges on behalf of clients using configured DNS providers' },
          { label: 'Purge replaced certificates', text: 'Opt-in toggle: when a proxy order finalizes, certificates previously imported by proxy orders for the exact same domain set are deleted. Revoked certificates are always kept; non-proxy certificates are never touched. Off by default' },
                  { label: 'Client pre-checks (v2.217)', text: 'The proxy also publishes the dns-01 TXT values computed with each client account key, so lego/Traefik/Caddy propagation pre-checks pass without being disabled, except on DuckDNS, Hurricane Electric and FreeDNS, which hold one value: disable the client pre-check there; a retried new-order returns the account still-pending order' },
          { label: 'Client compatibility (v2.246)', text: 'With EAB required, an onlyReturnExisting lookup and a new-account with a registered key return the existing account (cert-manager). The account URL answers reads, contact updates and deactivation, authorization deactivation is accepted (lego), and challenge responses carry Link rel="up"' },
          { label: 'Upstream errors (v2.252)', text: 'An error of the upstream CA reaches the client with its type (rateLimited, badCSR, rejectedIdentifier, alreadyRevoked...), status, subproblems and Retry-After. Errors about the proxy\'s own upstream account stay serverInternal' },
          { label: 'Profiles and validity (v2.252)', text: 'The directory lists the upstream CA\'s profiles. A profile, notBefore and notAfter requested by the client are passed upstream, a retried new-order reuses a pending order only when it carries them, and a profile the upstream CA does not offer is refused with invalidProfile' },
          { label: 'Refused TXT record (v2.252)', text: 'When the DNS provider refuses the TXT record, the challenge is not submitted upstream: the order, its authorizations and challenges turn invalid, none of its other challenges is submitted, and the provider\'s message is logged and kept on the order. TXT records of an invalid or deactivated order are removed' },
          { label: 'Failed challenge submission (v2.252)', text: 'When the upstream CA refuses the challenge response (a nonce refused more than three times, a rate limit), or answers a 5xx or nothing and the authorization does not show the challenge taken, the order turns invalid with the upstream error and stays invalid even if the CA validates it later. Its TXT records are removed (two minutes later while the CA may still read one, or at the 15-minute order housekeeping pass when a restart interrupted that delay); the client\'s next order on the same names is validated again, or is ready at once when the CA already validated them' },
          { label: 'CSR checks (v2.252)', text: 'At finalization the CSR must name exactly the order\'s identifiers, in its CN or SAN (RFC 8555 §7.4): otherwise it is refused with badCSR before anything reaches the upstream CA' },
          { label: 'Deactivated authorization (v2.252)', text: 'An order whose authorization the client deactivated stays invalid and gets no certificate, even when the order of another account on the same upstream order is issued (RFC 8555 §7.5.2)' },
          { label: 'Unknown URLs (v2.252)', text: 'A URL or method no route serves under /acme or /acme/proxy gets a malformed problem document linking the directory, as 405 with Allow when another method is served, such as a GET on a POST-only resource (RFC 8555 §6.3)' },
          { label: 'Challenge reads (v2.252)', text: 'The proxy reads a challenge through its authorization, never with a POST-as-GET on the challenge, which starts the validation on some CAs before the TXT record exists. Key rollover is not offered by the proxy directory' },
        ]
      },
      {
        title: 'DNS UPDATE (RFC 2136) for the ACME proxy',
        items: [
          { label: 'What it is', text: 'Clients use their standard rfc2136 solver (certbot, lego, cert-manager, acme.sh, win-acme, Posh-ACME) and point it at UCM. UCM still creates the TXT record through its own DNS provider' },
          { label: 'Keys', text: 'Create keys for each proxy account under CA accounts. A key can be linked to an EAB credential: it then works only for orders of the ACME account registered with that credential. UCM shows the secret once' },
          { label: 'Accepted changes', text: 'UCM accepts only a TXT record under _acme-challenge with the value it expects for the order. It refuses other changes. It always answers a delete with NOERROR' },
          { label: 'Port and network', text: 'Set the listener port in the ACME proxy section (0 disables it, 1024 to 65535, a restart is needed). Use it in the internal network only. To use port 53, map it in Docker or Kubernetes, or with a firewall redirect' },
          { label: 'Algorithms', text: 'hmac-sha256, hmac-sha384 and hmac-sha512. UCM refuses md5 and sha1, the defaults of many clients: set the algorithm in every client. cert-manager does not support sha384, and win-acme computes it wrongly' },
          { label: 'Zone discovery (SOA)', text: 'Clients ask for the SOA record to find the zone, and UCM answers it. win-acme sends test updates instead, and always uses port 53' },
          { label: 'Client DNS checks', text: 'Some clients check the TXT record in public DNS before they continue (lego, cert-manager, acme.sh). They need a resolver that sees the public zone, or a wait time: --dns.propagation-wait (lego), --dnssleep (acme.sh), --dns01-recursive-nameservers (cert-manager)' },
        ]
      },
      {
        title: 'Custom DNS Resolvers (DNS-01)',
        icon: Globe,
        items: [
          { label: 'Mode', text: 'Settings → DNS-01 resolvers: Automatic (listed, authoritative, public, then system), System resolver only, or Listed resolvers only. The restricted modes never query public resolvers, for networks that block them' },
          { label: 'Split-horizon', text: 'Useful when your authoritative server is internal but the public view is cached elsewhere' },
          { label: 'Stale records', text: 'Avoids public-resolver caching during fast automated renewals' },
          { label: 'host:port entries', text: 'Comma-separated IPs with an optional port (127.0.0.1:5353, [2001:db8::53]:5300), each resolver keeping its own port: e.g. a loopback-only BIND or dnsmasq on an alternate port' },
        ]
      },
    ],
    tips: [
      'Use a custom directory URL to connect to ZeroSSL, HARICA, or any RFC 8555 CA',
      'EAB credentials (Key ID + HMAC Key) are provided by your CA upon registration',
      'ECDSA P-256 keys offer equivalent security to RSA-2048 with much smaller size',
      'Wildcard domains (*.example.com) require DNS-01 validation',
      'Each CA account keeps its own upstream registration: switching the proxy to another account uses that account\'s',
      'Use the proxy URL with certbot: certbot certonly --server https://your-server:port/acme/proxy/directory',
    ],
    warnings: [
      'Domain validation is required: your server must be reachable or DNS configured',
      'An account key is replaced only while none of the account\'s orders awaits validation: the challenges of an order depend on the key',
    ],
    related: ['ACME', 'Certificates']
  },

  // ===== TRUST STORE =====
  truststore: {
    title: 'Trust Store',
    subtitle: 'Manage trusted certificates',
    overview: 'Keep trusted root and intermediate CA certificates. A certificate\'s chain view and its exports complete the chain with a trust store certificate whose subject matches the issuer name. The store can be filled from the operating system trust store or from the CAs UCM manages.',
    sections: [
      {
        title: 'Certificate Types',
        icon: ShieldCheck,
        definitions: [
          { term: 'Root CA', description: 'Self-signed top-level trust anchor' },
          { term: 'Intermediate', description: 'CA certificate signed by a root or another intermediate' },
          { term: 'System', description: 'Imported from the operating system trust store' },
          { term: 'Code Signing', description: 'Certificate used for code signature verification' },
          { term: 'Email', description: 'Certificate used for S/MIME' },
          { term: 'Custom', description: 'Manually categorized trusted certificate' },
        ]
      },
      {
        title: 'Actions',
        icon: CloudArrowUp,
        items: [
          { label: 'Add', text: 'Add certificates of the CAs UCM manages. An external certificate is added through the API (POST /api/v2/truststore with PEM, or /api/v2/truststore/import with a PEM or DER file)' },
          { label: 'Sync from System', text: 'Import OS trusted CAs into UCM, up to the chosen count (500 by default, 1000 at most)' },
          { label: 'Export', text: 'Download trusted certificates individually' },
          { label: 'Delete selected', text: 'Select several certificates and remove them together, for instance the system CAs filtered as expired; only the rows the current filters show are removed' },
        ]
      },
    ],
    tips: [
      'Use "Sync from System" to quickly populate the trust store with OS-level CAs',
      'Filter by type to focus on specific certificate categories; the chips count Valid, Expiring soon and Expired entries',
      'The Usage column shows the entry\'s description; its notes are the summary of its detail',
    ],
    related: ['CAs', 'Certificates']
  },

  // ===== USERS & GROUPS =====
  usersGroups: {
    title: 'Users & Groups',
    subtitle: 'Identity and access management',
    overview: 'Manage user accounts and group memberships. Assign roles to control access to UCM features. Groups allow bulk permission management for teams.',
    sections: [
      {
        title: 'Users',
        icon: Users,
        items: [
          { label: 'Create User', text: 'Add a new user with username, email, and initial password' },
          { label: 'Roles', text: 'Assign a system role and, optionally, a custom role that adds to it. No access grants nothing of its own: the account holds what its custom role and groups give. The form warns when No access is chosen without a custom role, and the profile of an account that nothing grants a permission warns an administrator' },
          { label: 'Status', text: 'The chips above the list count All, Active, Disabled and SSO accounts. Disable… asks for a confirmation; your own account cannot be disabled or deleted from this page' },
          { label: 'Password Reset', text: 'Reset a user\'s password (admin action). The user\'s open sessions are signed out, as they are by a 2FA reset' },
          { label: 'Delete User', text: 'Deleting a user revokes the certificates they enrolled for mTLS (cessationOfOperation), then deletes them. A certificate the CA cannot revoke does not block the deletion: it stays valid, is named in the warning and the audit log, and must be revoked under Certificates. A failure after some revocations keeps the user and names the certificates already revoked. Removing a user or one of its mTLS certificates warns when the ACME CA that issued a certificate was not told of its revocation. The open approval requests of the user are cancelled; the decided ones stay, under the user\'s name' },
          { label: 'API Keys', text: 'In a user\'s details, list their API keys and revoke a leaked or unused one: it stops working at once, and a revoked or expired key can then be deleted. Owners create their keys on their Account page' },
          { label: 'Source', text: 'Shows what opens each account: Local (its UCM password), or each provider attached to it, by type and name (for example OAuth2 · Okta, SAML · AD FS). An account may be attached to several providers.' },
          { label: 'Permissions', text: 'The Permissions tab of an account shows each resource by Read, Write and Delete, Allowed or Not allowed, as authorisation applies it: its role, custom role and groups together; the Permissions tab of a group reads the same grid. A permission held on some CAs only is marked CAs, and the Scope: CA section under the grid names its CAs' },
          { label: 'Export the list', text: 'Downloads every account as a CSV file: name, username, email, source, role, state and last access' },
          { label: 'Groups', text: 'The Groups button of the page head shows the groups, Accounts goes back to the accounts' },
        ]
      },
      {
        title: 'Groups',
        icon: UsersFour,
        items: [
          { label: 'Create Group', text: 'Define a group and assign members' },
          { label: 'Group Permissions', text: 'A group grants a set of permissions, ticked in a grid of resources by Read, Write and Delete; every member receives them on top of their own role' },
          { label: 'Member Management', text: 'Add or remove users from groups' },
          { label: 'Scope: CA', text: 'In the group form, the CAs button beside a certificate, CSR, CA, approval or key recovery permission limits it to the CAs ticked in the Scope: CA field, listed by hierarchy; Add its child CAs ticks the CAs under one. A CA does not cover its child CAs. The Scope: CA section of the group\'s details shows what it limits and to which CAs; with no CA ticked, the limited permissions grant nothing' },
        ]
      },
    ],
    tips: [
      'Use groups to manage permissions for teams rather than individual users',
      'Disabled users cannot log in but their data is preserved',
    ],
    warnings: [
      'Deleting a user is permanent: consider disabling instead',
    ],
    related: ['RBAC', 'Audit Logs', 'Settings']
  },

  // ===== RBAC =====
  rbac: {
    title: 'Role-Based Access Control',
    subtitle: 'Fine-grained permission management',
    overview: 'Define custom roles with granular permissions. System roles (Admin, Operator, Auditor, Viewer, No access) are built-in. Custom roles let you control exactly which operations each user can perform, and on which CAs.',
    sections: [
      {
        title: 'System Roles',
        icon: ShieldCheck,
        definitions: [
          { term: 'Admin', description: 'Full access to all features and settings' },
          { term: 'Operator', description: 'Can manage certificates, CAs, CSRs, ACME, SSH and the settings an admin does not reserve; templates and groups read-only, no access to users or RBAC' },
          { term: 'Auditor', description: 'Read-only access to all operational data for compliance and audit' },
          { term: 'Viewer', description: 'Basic read-only access to certificates, CAs, and templates' },
          { term: 'No access', description: 'No permission of its own: the account holds what its custom role and groups give. The built-in role of an account whose reading is limited to some CAs, since every other one reads every CA' },
        ]
      },
      {
        title: 'Custom Roles',
        icon: Key,
        items: [
          { label: 'Create Role', text: 'Define a new role with a name and description' },
          { label: 'Inherits From', text: 'The role chosen at creation gives its permissions too: a custom role, or the built-in Operator, Auditor or Viewer. Those of a built-in role follow UCM versions; the grid shows inherited permissions checked and read-only' },
          { label: 'Permission Matrix', text: 'The Permissions tab of a custom role shows each resource with check boxes under Read, Write and Delete; the box in the All column grants or removes all of them, and Save Changes records the role' },
          { label: 'Coverage', text: 'The Overview tab gives the n/N count of the permissions granted to the role' },
          { label: 'User Count', text: 'The Users column gives the accounts holding each role; the System and Custom chips above the list narrow it' },
          { label: 'System role permissions', text: 'A system role shows the permissions UCM applies to it; Admin shows every permission of the matrix' },
          { label: 'SSH CA permissions (v2.248)', text: 'read:ssh_cas, write:ssh_cas and delete:ssh_cas govern SSH CAs, so write:ssh no longer creates or edits them. Roles, groups and API keys holding an SSH permission received the matching one on upgrade' },
        ]
      },
      {
        title: 'Scope: CA',
        icon: ShieldWarning,
        content: 'A custom role can limit the permissions on certificates, CSRs, private keys, CAs, approvals and key recovery to chosen CAs. Every other permission applies to all CAs.',
        items: [
          { label: 'Limit a permission', text: 'In the Permissions section, tick the permission, then press the CAs button beside it: its title goes from All CAs to Selected CAs. Save Changes records the role' },
          { label: 'Choose the CAs', text: 'The Scope: CA section lists the CAs by hierarchy, each root followed by the CAs under it. A CA does not cover its child CAs, and a CA created later enters no scope: Add its child CAs ticks those that exist under one. With no CA ticked, the limited permissions grant nothing' },
          { label: 'Union', text: 'An account holds what its built-in role, its custom role (with the roles it inherits from, each on its own CAs) and its groups give together. A permission granted on every CA by one of them is held on every CA; otherwise on the CAs of all the sources that limit it' },
          { label: 'Limited reading', text: 'Give the account the built-in role No access: every other one reads the certificates and CAs of every CA. Grant read:cas on the same CAs as the certificate permissions, since the CA choosers list only the CAs the account reads. An account holding write:cas reads every CA, whatever the CAs of its read:cas. In the role and group editors, read:cas is then checked and disabled, included in write:cas, and a read:cas limit saved beside it is stored on every CA' },
          { label: 'What the account sees', text: 'Lists, searches, counts, the overview, reports and exports hold only its CAs; a certificate, CSR, CA or request of another CA does not exist for it. API keys hold their owner\'s scope, read again at each request' },
          { label: 'Not limited', text: 'CA administration, templates, policies, the audit log (read:audit reads every CA), the protocols (ACME, SCEP, EST, Windows enrollment, OCSP, CRL, TSA) and the settings stay global. Certificates whose issuer is no CA of UCM, discovery, the Microsoft CA connections and the smart import are for accounts holding the permission on every CA' },
        ]
      },
    ],
    tips: [
      'Follow the principle of least privilege: grant only necessary permissions',
      'System roles cannot be modified or deleted',
      'Toggle entire categories on/off for quick role setup',
    ],
    related: ['Users & Groups', 'Audit Logs']
  },

  // ===== AUDIT LOGS =====
  systemLogs: {
    title: 'System Logs',
    subtitle: 'The server\'s own application log',
    overview: 'The second tab of Activity, for administrators. Reads back what UCM itself wrote, without shell access to the host. This is the log that explains a protocol failure the request never reached a record for: a SCEP enrollment refused during validation is rejected before a request row exists, so it appears here and nowhere else.',
    sections: [
      {
        title: 'Sources',
        icon: Stack,
        items: [
          { label: 'Application', text: 'UCM\'s own log. Only this source carries components' },
          { label: 'Access', text: 'Gunicorn access log: HTTP requests and status codes, native installs only' },
          { label: 'Errors', text: 'Gunicorn error log: worker startup and unhandled tracebacks, native installs only' },
          { label: 'Journal', text: 'The systemd unit journal, where the service user can read it' },
        ]
      },
      {
        title: 'Filters',
        icon: ListChecks,
        items: [
          { label: 'Source', text: 'Which log to read. Only sources this deployment actually has are offered' },
          { label: 'Component', text: 'One subsystem of the application log, or all of them. Every subsystem is listed, not only those on screen' },
          { label: 'Log level', text: 'A floor, not an exact match: WARNING shows warnings, errors and critical' },
          { label: 'Search', text: 'Case-insensitive, across the message and the component name. Literal text, not a pattern' },
          { label: 'Exclude', text: 'Drops the lines that match: the quickest way to silence a heartbeat' },
          { label: 'Date', text: 'A From/To window, applied on the server' },
          { label: 'Lines', text: 'How many matching lines to return, newest first' },
        ]
      },
      {
        title: 'Live logs',
        icon: ArrowClockwise,
        items: [
          'Polls every five seconds; the newest line is the first row',
          'Clears the date window, which asks the opposite question',
          'The Live logs button stays pressed while it polls',
        ]
      },
    ],
    tips: [
      'Timestamps are written in the server\'s local time with no offset in the line; the zone is named at the foot of the page',
      'A line that matches no known format is still shown, with no level, rather than hidden',
      'A traceback is one entry, not one line each: the message cell wraps to show it whole',
      'Secrets are redacted server-side before anything leaves the process',
    ],
    warnings: [
      'A component that has logged nothing recently is still listed, so picking one can come back empty',
      'Reading this log is admin-only, and is deliberately not audited: the audit trail echoes to this same log, so recording every read would bury the lines it exists to surface',
    ],
    related: ['auditLogs', 'settings'],
  },

  auditLogs: {
    title: 'Activity',
    subtitle: 'The audit log of every operation',
    overview: 'Every operation performed in UCM, from certificate to log: who did what, when, from where, with what result. The list reads the server page by page; the filters, the export, the integrity check and the clean-up act on the whole log. Administrators also have the System logs tab, the server\'s own log.',
    sections: [
      {
        title: 'Find an entry',
        icon: ListChecks,
        items: [
          { label: 'Search', text: 'Free text in the user name, action code, details, resource type and IP address; the resource name itself is not searched' },
          { label: 'Operation type', text: 'Issuances, renewals, revocations, sign-ins, users, settings and the other types each group the server’s action codes' },
          { label: 'Filters', text: 'Dates, user, result and individual action codes; each active filter shows as a chip under the toolbar, with its own remove button' },
          { label: 'Shortcuts and saved filters', text: 'Failed sign-ins or all failures in one click; the current filters can be saved under a name and applied again (kept in this browser)' },
          { label: 'Detail', text: 'The resource name or the arrow of a row opens the entry: its text, user, date and time, result, action code, IP address and client; Inspect the certificate (or View the authority) opens what the entry names. On a phone each entry is a card that opens with a tap anywhere on it' },
        ]
      },
      {
        title: 'Journal actions',
        icon: Database,
        items: [
          { label: 'Export the log', text: 'CSV or JSON, with the current search and filters, 10,000 entries at most; on a phone it is in the « ⋯ » menu' },
          { label: 'Verify integrity', text: 'In the « ⋯ » menu: checks the hash chain of the log; on a large log it runs in the background, its progress and Cancel verification show in the summary line' },
          { label: 'Clean up old logs', text: 'In the « ⋯ » menu, with the right to delete the log: deletes the entries older than a retention of 30 to 3650 days' },
        ]
      },
    ],
    tips: [
      'Export the log regularly for compliance and archiving',
      'Failed sign-ins are recorded with their source IP address, and every entry with its client (user agent)',
      'A certificate’s « View its activity » opens this page on a search for its name',
    ],
    warnings: [
      'Cleaning up is irreversible: an exported log cannot be imported back',
    ],
    related: ['Settings', 'Users & Groups', 'RBAC']
  },

  // ===== SETTINGS =====
  settings: {
    title: 'Settings',
    subtitle: 'System configuration',
    overview: 'Configure the UCM instance: addresses, security, sign-in, e-mail and alerts, logs, backup, database and updates.',
    sections: [
      {
        title: 'Page layout',
        content: 'One section per screen. The menu on the left lists them in four groups: Instance, Security, Alerts and logs, Maintenance (on a phone, the Go to section list). Deployment and automatic renewal, and everything about Windows, have their own pages in the Enrollment group of the menu.',
        items: [
          { label: 'Find a setting', text: 'The field at the top finds a setting by its name, its section or its key, and opens it: a folded part opens on the setting found. The arrows choose, Enter opens, Escape clears' },
          { label: 'Saving', text: 'A bar comes with the first change, in the page head, above the form (at the bottom of the page on a phone): it names what changed, with Undo changes and Save. Save, or Enter in a field, stores this section. The parts with a route of their own (syslog, mTLS, expiry alerts) are saved or refused apart; what is refused stays on screen with its reason' },
          { label: 'Leaving', text: 'With changes pending or refused, opening another section or page, going back or closing the tab asks first: keep editing, discard the changes, or save and leave' },
          { label: 'Value refused', text: 'A value out of bounds (a port out of 1 to 65535, a duration, a required server, an address or a URL badly formed) is marked on its field with what it expects, and nothing is sent until it is corrected' },
          { label: 'Own actions', text: 'A test, an import, a generation or a list (providers, webhooks, backups) acts at once, without the bar. A test reads the saved values, so save your changes first' },
          { label: 'Links', text: '/settings?tab=<section> opens a section. The addresses of the sections that moved lead to their new page' },
        ]
      },
      {
        title: "Prometheus metrics",
        content: "Opt-in /metrics endpoint exposing certificate, CA, scheduler, webhook and ACME counters in Prometheus format.",
        items: [
          { label: "Enable", text: "Set a metrics token in Settings › General; without a token the endpoint returns 404 (disabled)" },
          { label: "Auth", text: "Scrape with Authorization: Bearer <token>" },
          { label: "Counters", text: "ucm_certificates, ucm_certificate_authorities, ucm_scheduler_task_*, ucm_webhook_deliveries, ucm_acme_*" },
        ]
      },
      {
        title: "Public ACME vhost",
        content: "Settings › General: public hostname and port for ACME directory URLs behind a reverse proxy.",
        items: [
          { label: "Admin", text: "admin.ucm.example.com, GUI and API (mTLS per policy)" },
          { label: "ACME", text: "acme.ucm.example.com, /acme/* and /acme/proxy/* (no client mTLS)" },
          { label: "Wildcard TLS", text: "Use a concrete hostname here (e.g. acme.ucm.example.com). A *.ucm.example.com certificate SAN covers TLS for admin and ACME vhosts, do not enter *.ucm.example.com as the vhost" },
          { label: "Before saving", text: "Have DNS and TLS working for the ACME vhost first, clients that re-read the directory switch URLs immediately and renewals fail if the vhost is unreachable" },
          { label: "TLS certificate ID", text: "Metadata for the certificate deployed on the ACME vhost (e.g. wildcard)" },
        ]
      },
      {
        title: "Webhook delivery history",
        content: "Each webhook endpoint keeps a delivery log with status, attempts and a manual retry.",
        items: [
          { label: "Statuses", text: "pending / delivered / failed, with the last HTTP code and error" },
          { label: "Retry", text: "Manually re-queue a failed or already-delivered event" },
          { label: "Async", text: "Deliveries run from a durable queue with exponential backoff (up to 5 attempts)" },
        ]
      },
      {
        title: "Scheduler view",
        content: "Settings › Scheduler lists the background tasks with their status and last run.",
        items: [
          { label: "Tasks", text: "Expiry checks, CRL refresh, webhook delivery, scheduled backups, auto-renewal, etc." },
          { label: "Run now", text: "Trigger any task on demand" },
          { label: "Visibility", text: "State in words (succeeded, failed, skipped), last run, last duration and run count per task; on a phone each task is a card with its Run now button" },
          { label: "Detail panel", text: "A task opens from its row in the detail panel, which shows every column of the list, those a narrow window folds included, and its Run now button" },
          { label: 'Scheduler process (v2.251)', text: 'The tasks run in a scheduler process of their own, started with the service and restarted within seconds after a crash or a reload, so a long task delays neither requests nor workers. It takes about 150 MB of memory' },
          { label: 'Stale status (v2.251)', text: 'When the scheduler process has not reported for a while, the tab warns that the status shown may be out of date' },
          { label: 'Long tasks (v2.251)', text: 'Run now waits up to 30 seconds for the result. A task still running then is reported as started and still running, and its result shows on a later refresh' },
        ]
      },
      {
        title: "Scheduled backups",
        content: "Automatic, encrypted database backups on a configurable cadence with retention.",
        items: [
          { label: "Cadence", text: "Daily / weekly / monthly, or Off (not recommended), which stops the scheduled backups" },
          { label: "Retention", text: "Backups older than the set number of days (30 by default) are pruned" },
          { label: "Size ceiling", text: "A ceiling in MB for all archives (0 for none): the oldest are removed, each audited, until the total fits. Retention never removes, on a single node, the newest archive that matches its validation record, up to 2 archives with no validation record and the minimum kept, and in HA the minimum kept: the total can stay above the ceiling, which is reported. A manual backup removes nothing. Settings > Backup shows the space used" },
          { label: "Encryption", text: "Backups are encrypted with the configured backup password. Turning the schedule on needs one, and Clear password turns the schedule off with it; a schedule left on without a password makes no archive, and the section says so until one is set" },
          { label: "High availability", text: "In HA the archives are stored in PostgreSQL: every node lists them with the node that wrote them and downloads them, and retention runs on the leader. They are lost with the database: download the ones you keep out of the cluster, and back PostgreSQL up with its own tools" },
          { label: "Key derivation", text: "Automatic (Argon2id when available, PBKDF2 in FIPS mode), PBKDF2-HMAC-SHA256 or Argon2id. Archives written with Argon2id cannot be restored on an instance in FIPS mode" },
        ]
      },
      {
        title: "Manual backup",
        items: [
          { label: "In the background", text: "Create Backup runs on the server: the dialog shows which part of the database is being exported and offers the archive for download when it is ready. A backup done within 25 seconds downloads at once, as before. Closing the dialog or reloading the page does not stop it: Create Backup shows it again" },
          { label: "Cancel", text: "Cancel the backup stops it between two parts of the export: no archive is kept and its temporary file is removed" },
          { label: "One at a time", text: "One manual backup runs at a time on the whole installation, HA cluster included: a second one is refused (409) and names the one running. A backup that finds a scheduled backup or a restore holding the backup lock waits up to 15 seconds, then is refused (409)" },
        ]
      },
      {
        title: 'Restore (v2.251)',
        items: [
          { label: 'Replace or merge', text: 'Restore from Backup replaces the data here with the archive\'s and removes what the archive does not carry; the audit entry lists what was removed. The API also accepts mode=merge, which adds the archive to the data here' },
          { label: 'Report and size', text: 'The picker accepts the archive sizes the server accepts: it reads the archive\'s header to apply the ceiling of its format before the upload, leaves a file it does not recognize to the server, and shows the upload progress. When the restore ends with something to do, a report stays open until closed: what was restored, then a To do list with one line per warning (sections not restored, CAs whose CRL could not be signed, secrets to enter again, deploy bindings reset to the automatic chain) and the state of the restart. With nothing to do, the page reloads after two seconds. An archive without data restores nothing, and the report says so. The report is kept with the restore\'s background job; the restore itself is recorded in the audit log' },
          { label: 'Shared lock', text: 'Backups and restores share one lock: a restore is refused (409) while a backup runs, and a manual backup waits for a running restore' },
          { label: 'HA mode', text: 'In HA mode, a restore from any node first has every node refuse writes (503) and leave the balancer\'s rotation until it ends; it is refused, naming the node, when a node does not acknowledge within 30 s. The nodes then restart one at a time, and each serves the restored state once restarted' },
          { label: 'Upload limit', text: 'An archive created since 3.0 is restored in chunks and has no size limit unless BACKUP_MAX_ARCHIVE_MB sets one. An older archive is accepted up to BACKUP_MAX_UPLOAD_MB (512 MB by default). Both are set in the server environment and a refusal names its setting. A reverse proxy in front of UCM keeps its own body limit' },
          { label: 'What an archive carries', text: 'Archives include ACME client orders, approval requests and key recovery requests. Restoring an archive written before this version leaves those rows here as they are' },
          { label: 'Same names', text: 'A DNS provider, ACME CA account or webhook whose name another row holds here is restored as "name (2)", and the restore result returned by the API lists it' },
          { label: 'Ids and history', text: 'A replacement whose audit log comes from the archive, or that restores this very database, gives each certificate and CA back its archived id, so the audit entries naming it are its own; an id held here by another row gives a new id, named in the To do list. A restored audit entry whose id is not that of its object here (from another installation, or after such a new id) is marked: the history of the object holding that id here leaves it out, and Inspect the certificate or View the authority is turned off on it' },
          { label: 'Settings that name a row', text: 'The SCEP and ACME issuing CAs, OCSP responders and similar settings follow the archived rows. From an older archive restored on another installation, they are emptied and must be chosen again' },
          { label: 'Background restore', text: 'The restore runs in the background, in the scheduler process. Past 25 seconds the dialog shows its progress and a Cancel the restore button, which restores nothing until the restore commits. While it runs every write is refused (503), on a single node as in HA, and reads, OCSP and CRLs are served. On a single node with SQLite, while the restore writes the archive\'s rows its transaction holds the database: only the progress, the Cancel button and the health checks answer then, any other request answers 503 with Retry-After and OCSP answers tryLater. It ends by signing every session out: the dialog asks to sign in again, and the report shows after the sign-in. A sign-in refused meanwhile (503; in HA until that node has restarted) is tried again by the sign-in page itself, after the wait the server asks, and a Retry now button tries at once. A security key sign-in is never tried again by itself: Retry now asks for the key again. Nothing else runs beside a restore: a backup or a verification started meanwhile is refused (409). A restore that committed but could not finish says so in a message that stays until closed: restart the application before using it' },
        ]
      },
      {
        title: 'Automatic updates (v2.215)',
        content: 'Settings › Updates: a daily background check for new versions, and an optional unattended install.',
        items: [
          { label: 'Channel', text: 'Stable follows final releases only; Release candidates additionally accepts rcN versions only, alpha/beta never qualify' },
          { label: 'Notification', text: 'A newly available version fires the system.update_available webhook/email event, once per version' },
          { label: 'Major versions', text: 'Updates stay within the installed major version, on both channels. The latest final release of the next major version (installed + 1) is shown apart with its own Upgrade button and a confirmation; automatic updates never install it, and system.update_available is emitted once per offered major version with major_upgrade set' },
          { label: 'Auto-install', text: 'Off by default. When enabled, UCM downloads, verifies and installs the update at the chosen hour, then restarts, DEB/RPM installs only' },
          { label: 'Checksum', text: "An unattended install requires the release's published SHA256 to verify; a manual install also verifies whenever a checksum is published" },
          { label: 'Docker', text: 'Containers cannot update themselves, the check and notification still work; pull the new image to update' },
          { label: 'HA mode', text: 'In HA mode on DEB/RPM, Install Update and the auto-install update the nodes one at a time; the next node starts once the previous one is back on the new version. The screen shows the nodes done, the node in progress and the node where it stopped with the reason; Resume continues from it. Docker and Kubernetes leave it to the orchestrator' },
          { label: 'Post-update popup', text: 'Optional (v2.217): shows the release notes once after an update is installed, per user. Off by default' },
        ]
      },
      {
        title: 'HSTS (Strict Transport Security)',
        icon: Globe,
        content: 'Operator-configurable HSTS policy so instances serving self-signed certificates during setup can opt out entirely.',
        items: [
          { label: 'Default', text: 'HSTS on, includeSubDomains, max-age 1 year (backward compatible)' },
          { label: 'Disable', text: 'Turn off for instances with self-signed certs during initial setup (avoids browser lock-out)' },
          { label: 'Env override', text: 'UCM_HSTS_ENABLED, UCM_HSTS_INCLUDE_SUBDOMAINS, UCM_HSTS_MAX_AGE in /etc/ucm/ucm.env win over the DB setting' },
          { label: 'Subdomains', text: 'Drop includeSubDomains when subdomains host separate services with their own certs' },
        ]
      },
      {
        title: 'Categories',
        icon: Gear,
        items: [
          { label: 'General', text: 'Public address, dates and times, service status; folded: the addresses written in certificates and ACME, the Prometheus metrics and, with read:audit, the last saves of the settings' },
          { label: 'Appearance', text: 'Theme family and mode, instance theme, desktop mode' },
          { label: 'E-mail and alerts', text: 'SMTP server, credentials, email template editor, and expiry alert notifications. Supports OAuth2 (XOAUTH2) for Gmail, Outlook.com & Microsoft 365 in addition to legacy password auth. Expiry alerts switched on need at least one recipient; while a stored configuration has none, the section says no e-mail is sent and Check Now says so too. The CAs have their own alert days' },
          { label: 'Security', text: 'Sign-in and sessions (inactivity, duration, lockout, 2FA), password policy, private key encryption, anomalies; folded: admin access allowlist, mTLS, HSTS, OCSP and revocation, key recovery, session key' },
          { label: 'Single sign-on', text: 'SAML 2.0, OAuth2/OIDC, and LDAP single sign-on integration' },
          { label: 'Backup', text: 'Whether a backup exists and when the last one was made, then create one or restore from a file; the schedule and the stored archives are below' },
          { label: 'Not in a backup', text: 'The keys held in an HSM, which stay in the module, and the audit log. The archives are kept on this server and are lost with it: download the ones you keep to another place' },
          { label: 'Audit and log export', text: 'Log retention, syslog forwarding and the hostname it sends' },
          { label: 'Database', text: 'Active backend (SQLite or native PostgreSQL), size, table count, bidirectional migration UI with safety checks' },
          { label: 'PostgreSQL schema (v2.251)', text: 'A PostgreSQL URL whose search_path names a schema other than public is supported: the integrity check counts the tables of that schema, and a migration to it realigns its sequences' },
          { label: 'HTTPS', text: 'TLS certificate for the UCM web interface. The applied certificate is remembered and re-applied when it is renewed (v2.217); the bound certificate is shown with an unbind button to stop following renewals (v2.218). A protocol renewal whose key UCM does not hold leaves HTTPS on the previous certificate and says so, until the key of the renewed certificate is imported. A chosen certificate is checked against the names this interface is reached by (the address in the browser, the Base URL, UCM_FQDN or FQDN): a name its subject alternative name does not cover is named under the selector, and Apply Selected Certificate asks a second confirmation, Apply anyway, that says when HSTS is on that browsers will refuse the connection; nothing is checked behind a reverse proxy' },
          { label: 'Updates', text: 'Check for new versions, view changelog, scheduled daily check with opt-in unattended install (DEB/RPM)' },
          { label: 'Webhooks', text: 'HTTP webhooks for certificate events (issue, revoke, expire): internal LAN URLs allowed; cloud-metadata IPs blocked. Optional outbound auth: Bearer, Basic, API key, or custom header' },
          { label: 'CA filter', text: 'A webhook limited to a CA receives the events of that CA only. Events tied to no CA are left out' },
          { label: 'Custom payload', text: 'A webhook can send the JSON body its receiver expects: a template with the event, a readable summary and any field of the event' },
          { label: 'Unique webhook names (v2.251)', text: 'A webhook name already in use is refused (409), on creation and on rename. The upgrade renamed earlier duplicates "name (2)", "name (3)", oldest first' },
          { label: 'Updates and about', text: 'System Information, Links & Resources and the Support UCM link to Ko-fi (administrators also see a dismissible Ko-fi card once per UCM version). With admin:system, Check FIPS readiness lists what FIPS mode would refuse on this instance, with a remedy for each, and changes nothing' },
          { label: 'Compliance profiles', text: 'In Updates and about, with admin:system: Check profile lists what ANSSI, BSI or EU ACM (rules aligned with a reference text) would refuse or advise against on this instance, changes nothing. With admin:settings, Default profile for new CAs sets the profile a CA receives when none is chosen; existing CAs are not changed' },
        ]
      },
      {
        title: 'SMTP OAuth2 (XOAUTH2)',
        icon: Lock,
        content: 'Modern OAuth2 authentication for outbound mail, replacing legacy app-password flows that Microsoft and Google are deprecating:',
        items: [
          { label: 'Gmail', text: 'Configure a Google Cloud OAuth2 client with the https://mail.google.com/ scope' },
          { label: 'Microsoft 365 / Outlook.com', text: 'Register an Azure AD app with SMTP.Send delegated permission' },
          { label: 'Refresh tokens', text: 'UCM stores the refresh token and renews access tokens automatically before each send' },
          { label: 'Fallback', text: 'Password auth is still supported when OAuth2 is not configured' },
        ]
      },
    ],
    tips: [
      'Look at the foot of the side menu to check that the service answers',
      'Test SMTP settings before relying on email notifications',
      'Customize the email template with your branding using the built-in HTML/Text editor',
      'Schedule automatic backups for production environments',
      'Switching SQLite ↔ PostgreSQL is bidirectional: the UI runs safety checks (driver loaded, target reachable, target empty) before migrating',
    ],
    warnings: [
      'Changing the HTTPS certificate reloads the TLS listener without a restart, in a container too (HA: a rolling restart)',
      'Modifying security settings may lock out users: verify access before saving',
    ],
    related: ['Users & Groups', 'Audit Logs', 'Account']
  },

  // ===== WINDOWS =====
  windows: {
    title: 'Windows',
    subtitle: 'Automatic enrollment, Active Directory, Microsoft CAs',
    overview: 'Windows machines and users get their certificates by themselves; UCM reads the directory they belong to, and can have a Microsoft CA sign.',
    sections: [
      {
        title: 'Tabs',
        items: [
          { label: 'Automatic enrollment', text: 'The shared switches and the service name, the enrollment profiles, one per realm, and the policy URLs to put in Group Policy' },
          { label: 'Active Directory', text: 'The connectors: the directories UCM reads to name a machine or a user' },
          { label: 'Microsoft CA', text: 'The connections to AD CS, described in their own chapter' },
        ]
      },
      {
        title: 'Windows Autoenrollment (XCEP/WSTEP)',
        icon: WindowsLogo,
        content: 'Native Windows certificate enrollment via MS-XCEP policy discovery and MS-WSTEP issuance, supports MMC/certreq manual enrollment and unattended GPO autoenrollment.',
        items: [
          { label: 'Profiles', text: 'One profile per Active Directory realm, routed by the realm of the client\'s Kerberos principal: its own issuing and policy CA, template subset, AD connector and keytab; the UsernamePassword accounts belong to the default profile. The list is paginated and filtered by the server (name or realm, CA, state: complete, keytab missing, connector failing, disabled)' },
          { label: 'Realm', text: 'In capital letters exactly as the KDC writes it (CORP.EXAMPLE): a KDC compares realms character by character. The default profile without a realm refuses Kerberos until one is set. A disabled profile refuses the machines of its realm; its keys stay in the served keytab so the refusal is audited by realm' },
          { label: 'XCEP', text: 'Lets Windows clients discover available certificate templates before enrolling' },
          { label: 'WSTEP', text: 'Handles certificate request and renewal once policy has been discovered' },
          { label: 'Kerberos/SPNEGO', text: 'Binds the Kerberos-authenticated endpoints used for silent GPO autoenrollment (an SPN shared by every profile, and a keytab per profile from the domain controller of its realm; the form lists the entries of a chosen file by realm and flags a realm that is not the profile\'s)' },
          { label: 'Setup checklist', text: 'The form of each profile lists what that profile still lacks: realm, issuing CA, keytab, a reachable connector, a template that allows autoenrollment, the profile enabled' },
          { label: 'Policy URLs', text: 'The same for every profile, each ending in /service.svc: ADPolicyProvider_CEP_UsernamePassword for manual enrollment (the default profile), ADPolicyProvider_CEP_Kerberos for unattended GPO autoenrollment (routed by realm) and ADPolicyProvider_CEP_Certificate for renewal without Kerberos (routed by the certificate the client presents). The Certificate URL needs mTLS on, with the profile\'s issuing CA or a CA above it trusted, or a reverse proxy that forwards the verified certificate; register it in Group Policy with the X.509 Certificate authentication type' },
          { label: 'AD-derived subjects', text: 'Templates can opt into deriving their subject/SAN from Active Directory (via the AD Connector) for unattended enrollment' },
          { label: 'ML-DSA templates (v2.248)', text: 'Announced by their key algorithm OID with the Microsoft Software Key Storage Provider, not yet tested with a real Windows client, and hidden in FIPS mode when the FIPS module does not approve ML-DSA. Certificate-based renewal cannot use an ML-DSA certificate (XML-DSig has no ML-DSA signature): enroll a new one' },
          { label: 'ECDSA templates (v2.251)', text: 'Announced in policy schema 3 with their curve (ECDSA_P256, ECDSA_P384, ECDSA_P521) as a signature key and a request hash, the stronger of the template digest and the one matching the curve. RSA templates outside FIPS mode stay schema 2, where Windows signs its CMC request with SHA-1, which UCM accepts (a plain SHA-1 PKCS#10 is still refused)' },
          { label: 'Template named in the request (v2.252)', text: 'Each policy announces its template extension (szOID_CERTIFICATE_TEMPLATE), which Windows copies into its request, so a certificate is issued under the template chosen on the client even when another one has the same EKUs. A request naming no template is matched by its EKUs. A template whose EKUs are all never issued to an enrollee, such as OCSP Signing, is not announced, and a request for it is refused' },
          { label: 'Template and key (v2.251)', text: 'The request key must fit the template it is issued under: the same curve or ML-DSA set, or an RSA key at least as long, so a P-384 request is no longer issued under a P-256 template sharing its EKU. The request envelope Windows signs with an ECDSA key is accepted' },
          { label: 'Renewal from Windows (v2.248)', text: 'certreq ... Renew authenticates with the certificate being renewed as TLS client certificate: it needs mTLS enabled with the WSTEP CA, or one of its ancestors, trusted. Since 3.0 only a certificate issued through Windows enrollment renews this way: one signed in the interface is refused and must be reissued through Windows enrollment. A renewal keeps the template and EKUs of the certificate it renews, and its SubjectAltName when the CSR carries none (v2.252)' },
          { label: 'Renewal by certificate (3.0)', text: 'Served by the profile the certificate records (a 2.x WSTEP certificate: the default profile), under its issuing CA, and refused when that profile was deleted or is disabled; each refusal is audited with the profile and the reason. Only the SID is checked again, by the profile\'s connector: a computer removed from the group keeps renewing until its certificate is revoked. Over TLS it needs the profile\'s issuing CA to be the mTLS CA or under it; other profiles renew over Kerberos, where the realm\'s profile serves and the new certificate records it' },
          { label: "Durations under a day", text: "A profile lasts an hour at least, and a template shorter than an hour is announced by XCEP and issued by WSTEP for an hour: the profile form names each such template, and the audit entry of the issuance or renewal (the approval's, for a request held for approval) gives the template's duration, the hour it was raised to and, when less was issued, the duration applied. A policy's validity cap and the expiry of the issuing CA apply after that, so WSTEP may still issue less than an hour; XCEP does not announce them. Windows treats a certificate with less than an hour left as expired, and autoenrollment renews only within the renewal period, a fifth of the duration: under about 5 hours a certificate is never renewed (enroll it again over the first-enrollment URL or by a script); above, only when an autoenrollment cycle (every 8 hours, and at logon) falls between the start of that period and the last hour. Microsoft recommends a renewal period of more than 8 hours. The 5-hour threshold is deduced from two measurements (one hour never renewed, 6 hours renewed), not measured in between" },
          { label: 'Certificate type', text: 'Without Server Auth, a template with Email Protection or EFS issues an S/MIME certificate, one with Client Auth or Smartcard Logon a client one: a user request CN=jdoe without SAN gets no DNS name from its CN. A request without Key Usage gets the Key Usage the template configures, else the template kind\'s: Digital Signature, Key Encipherment and Non Repudiation for S/MIME or EFS, Digital Signature and Key Encipherment for Smartcard Logon, Digital Signature alone for Client Auth. Any other template, or none, issues a server one' },
          { label: 'Kerberos in Docker', text: 'The Docker images ship the Kerberos backend of pyspnego, so the Kerberos binding works in a container as it does in the DEB and RPM installs, except in FIPS mode: the Kerberos library of the images does its own cryptography, outside the FIPS module, so the binding is refused there. A package install on RHEL in FIPS mode allows it only with the FIPS:AD-SUPPORT crypto subpolicy, which your FIPS auditor must accept: KRB5KDF then runs outside the module, as the FIPS readiness check warns. To renew certificates in FIPS mode, use the Certificate policy (/ADPolicyProvider_CEP_Certificate/service.svc) and enroll the first time over the UsernamePassword binding' },
          { label: 'Withdraw Windows enrollment', text: 'Once no profile remains (the default one is deleted last, when no valid certificate was issued through it) and a switch, the SPN or a template flag is left: turns off XCEP, WSTEP and Kerberos and clears the SPN in one step, and clears Allow autoenrollment and Build subject from Active Directory on the templates left ticked. The section then says how many templates keep a flag. Turning WSTEP off reloads the TLS listener, which lifts the TLS 1.2 cap. Needs write:xcep, write:wstep and write:kerberos, and write:templates with read:templates to clear template flags (the templates are named to read:templates only)' },
          { label: "Add a forest", text: "A wizard in five steps (Settings, AD connector, Profile, Keytab, Stations) sets up the Windows enrollment of one Active Directory forest: it turns on the shared switches and sets the service name, tests then creates the AD connector, creates or completes the profile of the realm, and uploads its keytab after a dry run. The domain controller commands (service account, SPN, keytab by ktpass or ktutil) are composed from the service name, the realm and the account typed; the last step describes the GPO and the checks of a station. Closing keeps what each step saved, and a reopening resumes. The button needs write:xcep, read:kerberos and write:kerberos" },
        ]
      },
      {
        title: 'Active Directory Connector',
        icon: UsersFour,
        content: "UCM's own LDAP connection to Active Directory, independent of any LDAP provider configured under SSO, that one is for logging into UCM, this one is for certificate-related AD lookups.",
        items: [
          { label: 'Purpose', text: 'Resolves a Kerberos machine or user principal to its AD object so UCM can derive a certificate subject/SAN, the same way a real Windows CA would' },
          { label: 'Connectors', text: 'One per directory (forest or domain), listed with its realm, the domain SID that was read and its health. A connector that Windows enrollment profiles use cannot be deleted, and the refusal lists them, each a link to its editor' },
          { label: 'Fields', text: 'Name, domain controllers (one per row, each by its own hostname, tried in order with failover), port, LDAPS with optional CA verification, Base DN, Bind DN and password (both required while the connector is enabled)' },
          { label: 'Disabled connector', text: 'A disabled connector looks nothing up, but its base DN still names the realm of the default profile as a last resort, when no enabled connector, SPN or keytab does' },
          { label: 'Test Connection', text: 'Verify connectivity and credentials before saving; the test also reads the domain SID' },
          { label: 'Health check', text: 'Each domain controller is probed with a real bind at the Health Check Interval; an unreachable one is skipped at enrollment time until it recovers. The verdict shows on the settings row and against each DC' },
        ]
      },
    ],
    tips: [],
    warnings: [],
    related: ['Microsoft CA', 'Templates', 'Settings']
  },

  // ===== DEPLOYMENT =====
  deployment: {
    title: 'Deployment',
    subtitle: 'Targets, history, automatic renewal',
    overview: 'Push certificates and CRLs to the servers that use them, and renew them before they expire.',
    sections: [
      {
        title: 'Tabs',
        items: [
          { label: 'Targets', text: 'The servers and appliances UCM can reach. Deploy a certificate opens the assistant' },
          { label: 'History', text: 'The last 200 deliveries of every target, the failed ones with their cause and Retry' },
          { label: 'Automatic renewal', text: 'When and for which certificates the server renews by itself, and who is told' },
        ]
      },
      {
        title: 'Deploy hooks (v2.215)',
        icon: CloudArrowUp,
        content: 'Enrollment › Deployment (admin-only): reusable SSH/SFTP connections, or HTTP API requests, for certificate and CRL deployments. Paths and optional reload commands are configured on each SSH deployment.',
        items: [
          { label: 'Target', text: 'Host, port, SSH user. UCM generates an ed25519 key (install the shown public key on the target) or accepts an imported private key, stored encrypted' },
          { label: 'HTTP API target (v2.252)', text: 'URL, method (POST, PUT, PATCH), request headers stored encrypted and never shown again, and a body template with {{cert_pem}}, {{fullchain_pem}}, {{cn}}, {{serial}}... plus |json, |jsonstr, |b64 and |urlencode filters. A JSON body is checked at save time. The private key ({{key_pem}}) leaves only with the target\'s explicit opt-in and an https URL; the TLS certificate is always verified, against a pasted trust anchor if the appliance is self-signed. Redirects are refused, cloud-metadata and loopback addresses blocked. Certificates only: CRLs stay on SSH targets' },
          { label: 'Host key', text: 'Pinned on the first successful connection (trust-on-first-use); any later change fails closed. Changing the host re-pins' },
          { label: 'Reload command', text: 'An optional command configured per certificate or CRL binding and run after a successful push (e.g. systemctl reload nginx): exit 0 = success, no templating. A push has 150 seconds in all: start a slow service in the background, e.g. systemctl --no-block restart tomcat' },
          { label: 'Bindings', text: 'Certificates are attached from the certificate detail view; CRLs are attached under CRL & OCSP. Each binding owns its paths, file options and reload command' },
          { label: 'Delivery', text: 'Pushes run asynchronously through a durable queue with retries and backoff; per-delivery status, manual deploy-now and retry, full audit trail' },
          { label: 'Least privilege', text: 'Use a dedicated SSH account on each target: write access to the certificate paths and permission to reload the service, nothing more' },
          { label: "Assistant", text: "Deploy a certificate opens the same four-step assistant from here; its third step asks for the certificate. What each step saved stays saved if the dialog is closed, and a reopening picks up where it stopped as long as you stay on this tab; once you leave the tab (for another tab of this page too), it starts again at step 1" },
        ]
      },
      {
        title: 'Auto-renewal',
        icon: ArrowClockwise,
        items: [
          { label: 'Sources', text: 'The scheduler renews certificates whose private key the server holds: by default those issued from the form or a signed request ("manual"), and SCEP, ACME and EST enrollments with a server-generated key. Devices holding their own key renew through their protocol. Certificates issued by an approved request ("approval") are renewed once that source is ticked; the scheduler asks for a new approval only under a policy that governs renewals' },
          { label: 'Awaiting approval', text: 'A certificate whose renewal is queued for approval is left to that decision, as long as it can come before the certificate expires' },
          { label: 'Renewed meanwhile', text: 'A certificate an operator renewed during the batch is not renewed a second time; one deleted during the batch is skipped' },
          { label: 'Failure', text: 'One e-mail per failure, to the addresses set here or else to the recipients of the expiry alerts. The certificate stays in To handle until it is renewed, replaced, archived or revoked' },
          { label: 'Previous version', text: 'The certificate a renewal replaces is revoked one hour after every deployment sent the new one and its reload command succeeded. An HTTP target, or a deployment without a reload command, proves nothing: the previous version stays valid until its end. A paused deployment holds the revocation until it is enabled and delivered, or removed' },
          { label: 'Short-lived certificates', text: 'Renewal never starts before the last third of a certificate\'s lifetime: a 27-day certificate is renewed with 9 days left, not from the day it is issued' },
          { label: 'Run now', text: 'Runs a renewal pass at once and reports the expiring certificates it left alone, counted by reason: not yet in the last third of their lifetime, private key not held by the server, source not selected' },
          { label: 'Signature digest (v2.251)', text: 'A renewal keeps the original certificate\'s digest while it is at least the one matching the CA key and the policies allow it, otherwise it follows the issuance rule: under a P-384 or P-521 CA, a SHA-256 original is renewed with SHA-384 or SHA-512' },
        ]
      },
    ],
    tips: [],
    warnings: [],
    related: ['Certificates', 'CRL & OCSP', 'Settings']
  },

  // ===== ACCOUNT =====
  account: {
    title: 'My Account',
    subtitle: 'Personal settings and security',
    overview: 'Manage your profile, security settings, and API keys. Enable two-factor authentication and register security keys for enhanced account protection.',
    sections: [
      {
        title: 'Page layout',
        content: 'Profile, security and API keys are on one page, each in its frame; the table of contents on the left jumps to them (on a phone, the Go to section list).',
        items: [
          { label: 'Own actions', text: 'The name and email are edited in place: the save state in the page head, above the form (at the bottom of the page on a phone) says what is changed and not saved, Undo changes puts back the stored values and Save sends them (Enter in a field too); Create key opens the key form' },
          { label: 'Links', text: 'A link to /account?tab=security or /account?tab=api-keys opens the page on that frame' },
          { label: 'Edit kept', text: 'A profile change not yet saved is marked Modified in the table of contents, is kept in this tab when you leave the page and comes back on your return; Undo changes forgets it' },
          { label: 'Preferences', text: 'Close the detail panel when navigating: the certificates kept open in the detail panel close when you go to another page. Off by default: they stay open, as their tabs. The choice is kept in this browser' },
        ],
      },
      {
        title: 'Profile',
        icon: Users,
        items: [
          { label: 'Full Name', text: 'Your display name shown across the application' },
          { label: 'Email', text: 'Used for notifications and account recovery. Changing it asks for your password, and a notice goes to the old address' },
          { label: 'Account Information', text: 'Creation date, last login, total login count' },
        ]
      },
      {
        title: 'Security',
        icon: Lock,
        items: [
          { label: 'Password', text: 'Change your current password. Your other sessions are signed out; this one stays' },
          { label: '2FA (TOTP)', text: 'Enable time-based one-time passwords via authenticator app. Enabling it again while it is on is refused: disable it first. Each code works once: after using one, wait for the next to confirm another action' },
          { label: 'Backup codes', text: 'One-time codes to sign in, unlock or disable 2FA without your authenticator app. Regenerate replaces them all' },
          { label: 'Security Keys', text: 'Register WebAuthn/FIDO2 keys (YubiKey, fingerprint, etc.). Adding one asks for your password first, or your authenticator code for an account without one' },
          { label: 'mTLS', text: 'Manage client certificates for mutual TLS authentication. Adding one asks for your password first, or your authenticator code for an account without one' },
          { label: 'Forced password change (v2.245)', text: 'An account asked for a new password, such as the first administrator whose password UCM generated at first start, can do nothing else until it changes it, API and WebSocket included; the prompt cannot be skipped and its only other button is Logout. That change removes the file holding the generated password. A password provided through INITIAL_ADMIN_PASSWORD or INITIAL_ADMIN_PASSWORD_FILE does not have to be changed, unless INITIAL_ADMIN_PASSWORD_FORCE_CHANGE is set (the Helm chart sets it for the password it generates)' },
        ]
      },
      {
        title: 'API Keys',
        icon: Key,
        items: [
          { label: 'Create Key', text: 'Generate a new API key, optionally expiring after a number of days' },
          { label: 'Permissions', text: 'A key carries the scope chosen at creation, never more than your own permissions. A permission your account holds on some CAs only, the key holds on those CAs only, read again at each request: a CA taken out of your role or group is out of your keys at their next call. A key can create or regenerate only a key whose permissions it holds itself, expiring no later than itself; it needs write:apikeys to create a key or manage another one, and read:apikeys to list them. A key created by a key stops working when that key is revoked or expires. Regenerating, offered by the API only, keeps the key, its name and its lifetime and stops the old secret at once; a revoked or expired key cannot be regenerated' },
          { label: 'Revoke', text: 'Immediately invalidate an API key and every key it created' },
          { label: 'Instance management', text: 'Preset for a console that watches several instances: reads the instance state and the settings, starts a backup or an update, nothing else. Offered to administrators only' },
          { label: 'Allowed source addresses', text: 'IP addresses or CIDR networks the key may be used from; from any other address the key is refused (403) and its last use is not updated. A key created or regenerated by a limited key stays inside its networks. Empty: any address' },
          { label: 'Fixed at creation', text: 'The permissions, the source addresses and the expiry of a key are fixed when it is created: to change them, create another key' },
          { label: 'Deactivated users', text: 'API keys belonging to a deactivated user are rejected even if the key itself is still valid' },
          { label: 'Interactive session only', text: 'API keys, even Full Access ones, cannot read or change your profile, preferences, password, 2FA, security keys, mTLS certificates or sessions, nor reach your own account through the user administration actions: sign in interactively' },
        ]
      },
      {
        title: 'Preferences (synced server-side)',
        icon: Gear,
        content: 'Your language, theme family and theme mode are persisted in the database and follow you across browsers and devices:',
        items: [
          { label: 'Stored', text: 'In users.preferences (JSON). New endpoints GET/PUT /api/v2/account/preferences manage them' },
          { label: 'Auto-applied', text: '/api/v2/auth/verify returns your preferences and they\'re applied on every page load' },
          { label: 'Fresh browser', text: 'Logging in from a new device, or after clearing site data, restores your chosen language and theme, no fallback to browser locale' },
        ]
      },
    ],
    tips: [
      'Enable at least one second factor (TOTP or Security Key) for admin accounts',
      'API keys can expire after a set number of days for short-lived integrations',
      'API keys can also be created with no expiration for long-running automation',
      'Scan the QR code with any TOTP app: Google Authenticator, Authy, 1Password, etc.',
      'Filter selections on the main list pages (Certificates, CAs, Templates, Audit, Policies, Trust Store and others) are persisted across reloads; CSRs, Approvals, Key Recovery, Discovery and System Logs start unfiltered',
    ],
    related: ['Settings', 'Users & Groups']
  },

  // ===== IMPORT/EXPORT =====
  importExport: {
    title: 'Import & Export',
    subtitle: 'Data migration and backup',
    overview: 'Import certificates from external sources and export your PKI data. Smart Import auto-detects file types. The OPNsense integration imports the certificates and CAs of a firewall on demand.',
    sections: [
      {
        title: 'Import',
        icon: CloudArrowUp,
        items: [
          { label: 'Smart Import', text: 'Upload any certificate file, UCM auto-detects format (PEM, DER, P12, P7B), or a ZIP, TAR or TAR.GZ of such files' },
          { label: 'OPNsense import', text: 'Connect to an OPNsense firewall and import its certificates and CAs, once per run (no ongoing sync)' },
        ]
      },
      {
        title: 'Export',
        icon: Database,
        items: [
          { label: 'Export Certificates', text: 'Bulk download certificates as PEM or PKCS#7 bundle' },
          { label: 'Export CAs', text: 'Bulk download CA certificates and chains' },
        ]
      },
      {
        title: 'OPNsense Integration',
        icon: Globe,
        items: [
          { label: 'Connection', text: 'Provide the OPNsense host and port, API key, and API secret' },
          { label: 'Test Connection', text: 'Verify connectivity before importing' },
          { label: 'Select Items', text: 'Choose which certificates and CAs to import' },
        ]
      },
    ],
    tips: [
      'Smart Import handles PEM bundles with multiple certificates in a single file',
      'Test the OPNsense connection before running a full import',
      'PKCS#12 files require the correct password to import private keys',
      'Post-quantum certificates (ML-DSA, SLH-DSA) and ML-DSA keys import as PEM or DER, and the certificates carry a Post-quantum badge; UCM cannot read an ML-DSA key from a PKCS#12 file yet',
    ],
    related: ['Certificates', 'CAs', 'Operations']
  },

  // ===== CERTIFICATE TOOLS =====
  certTools: {
    title: 'Certificate Tools',
    subtitle: 'Decode, convert, and verify certificates',
    overview: 'A suite of tools for working with certificates, CSRs, and keys. Decode certificates to inspect their contents, convert between formats, check remote SSL endpoints, and verify key matches.',
    sections: [
      {
        title: 'Page layout',
        content: 'The table of contents on the left lists the five tools; the chosen tool shows in its frame. Its button runs it on the line under the fields, which then says the outcome; the details follow below. A file is read with Choose a file… under each PEM field.',
        items: [
          { label: 'Switching tool', text: 'Choosing another tool clears the result of the previous one' },
          { label: 'Links', text: 'A link to /tools?tab=<tool> (ssl-checker, csr-decoder, cert-decoder, key-matcher, converter) opens that tool' },
        ],
      },
      {
        title: 'Available Tools',
        icon: Wrench,
        items: [
          { label: 'SSL Checker', text: 'Connect to a remote host, or to a list of hosts, 4 at a time, and inspect the certificate each presents and the chain it sends; save the certificate (PEM or DER, the chain in PEM) or import it into UCM, one host or the whole list at once. Needs admin:system, as network discovery' },
          { label: 'CSR Decoder', text: 'Paste a CSR in PEM format to view its subject, SANs, and key info' },
          { label: 'Certificate Decoder', text: 'Paste a certificate or a fullchain to inspect its subject, issuer, validity, key, SANs, key usages and fingerprints, the certificates it came with under it; save or import it as in the SSL Checker. CDP, AIA and policies are not shown' },
          { label: 'Key Matcher', text: 'Verify that a certificate, CSR, and private key belong together' },
          { label: 'Converter', text: 'Convert between PEM, DER, PKCS#12, and PKCS#7 formats' },
        ]
      },
      {
        title: 'Converter Details',
        icon: ArrowClockwise,
        items: [
          'PEM ↔ DER conversion',
          'PEM → PKCS#12 with password and full chain',
          'PKCS#12 → PEM extraction',
          'PEM → PKCS#7 (P7B) chain bundling',
        ]
      },
    ],
    tips: [
      'SSL Checker supports custom ports: use it to check any TLS service',
      'The Protocol field opens STARTTLS before reading the certificate of a mail, directory or file server: Automatic does it on ports 25 and 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) and 21 (FTP); choose the protocol for such a service on another port',
      'Key Matcher compares public keys, ML-DSA included: an ML-DSA private key must carry its seed, a key file holding only the expanded form is refused',
      'Converter preserves the full certificate chain when creating PKCS#12',
      'Decoders name a post-quantum key with its NIST security level, e.g. ML-DSA-65 (level 3), without a size in bits',
      'UCM cannot yet write an ML-DSA key into PKCS#12 or JKS: export it as PEM with the private key instead',
    ],
    related: ['Certificates', 'CSRs', 'Import/Export']
  },

  // ===== OPERATIONS =====
  operations: {
    title: 'Operations',
    subtitle: 'Import, export & bulk actions',
    overview: 'Centralized operations center. Import certificates from files or OPNsense, export bundles in PEM/P7B formats, and perform bulk actions across all resource types with inline search and filters.',
    sections: [
      {
        title: 'Page layout',
        content: 'The table of contents on the left lists Import, Export and Bulk Actions; the chosen operation shows in its frame. Each keeps its own buttons, there is no save bar.',
        items: [
          { label: 'Links', text: 'A link to /operations?tab=export or /operations?tab=bulk opens that operation' },
        ],
      },
      {
        title: 'Operations',
        icon: Stack,
        items: [
          { label: 'Import', text: 'Import files… opens Smart Import (automatic format detection) in its dialog; the OPNsense import pulls certificates from a firewall, its connection tested first' },
          { label: 'Export', text: 'Download certificate bundles per resource type in PEM or P7B format, one line each with its Download button' },
          { label: 'Bulk Actions', text: 'Select a resource type and perform batch operations on multiple items' },
        ]
      },
      {
        title: 'Bulk Actions',
        icon: ListChecks,
        items: [
          { label: 'Certificates', text: 'Revoke, renew, delete, or export, filter by status and issuing CA' },
          { label: 'CAs', text: 'Delete or export certificate authorities' },
          { label: 'CSRs', text: 'Sign with a CA or delete pending requests' },
          { label: 'Templates', text: 'Delete certificate templates' },
          { label: 'Users', text: 'Delete user accounts' },
        ]
      },
    ],
    tips: [
      'Use the resource chips to quickly switch between resource types',
      'The inline search and filters (Status, CA) let you narrow down items without leaving the toolbar',
      'Selection shows the ticked items alone, from every page, to check or untick them before the action',
      'Revoke, renew, sign and delete ask for confirmation before they run; an export starts at once',
    ],
    warnings: [
      'Bulk delete is irreversible: always create a backup first',
      'Bulk revoke will publish updated CRLs for all affected CAs',
    ],
    related: ['Certificates', 'CAs', 'Import/Export']
  },

  // ===== HSM =====
  hsm: {
    title: 'Hardware Security Modules',
    subtitle: 'External key storage',
    overview: 'Integrate with Hardware Security Modules for secure private key storage. Support for PKCS#11, AWS CloudHSM, Azure Key Vault, Google Cloud KMS, and OpenBao/Vault Transit.',
    sections: [
      {
        title: 'Supported Providers',
        icon: HardDrive,
        definitions: [
          { term: 'PKCS#11', description: 'Industry standard HSM interface (Thales, Entrust, SoftHSM)' },
          { term: 'AWS CloudHSM', description: 'Amazon Web Services cloud-based HSM' },
          { term: 'Azure Key Vault', description: 'Microsoft Azure managed key storage' },
          { term: 'Google KMS', description: 'Google Cloud Key Management Service' },
          { term: 'OpenBao / Vault Transit', description: 'OpenBao or HashiCorp Vault Transit Secrets Engine for encryption-as-a-service key management' },
        ]
      },
      {
        title: 'Actions',
        icon: Key,
        items: [
          { label: 'New Provider', text: 'Configure connection to an HSM (library path, credentials, slot)' },
          { label: 'Test Connection', text: 'Verify the HSM is reachable and credentials are valid; for a PKCS#11 module, also record what it reports (library, manufacturer, library and firmware versions), shown on the provider page' },
          { label: 'Generate', text: 'Create a new key pair directly on the HSM' },
          { label: 'Sync keys', text: 'Reads the provider\'s keys again from the token: new keys are added, keys gone from the token are removed, except those a CA uses, which are kept. When the token listing fails, nothing is removed. The message gives the counts, the keys kept and the unreadable keys; the button stays disabled while the synchronization runs' },
          { label: 'Status', text: 'The list gives each provider\'s type, keys, last check (its last connection test) and state: Connected, Suspended, Error, Disconnected or Not tested; until a first connection its keys read Not read yet, not zero. A provider\'s detail has its overview, keys and configuration' },
          { label: 'Suspended', text: 'The module refused the PIN or the credentials. UCM stops using it at the first refusal, because many modules lock the PIN or erase their keys after a few of them. Edit the provider to give the new PIN, or choose Retry, which makes one attempt after a confirmation' },
          { label: 'Time limit per call', text: 'How long UCM waits for the module, 15 seconds by default and 120 at most. Past this time UCM gives the call up, tries again after a pause, and the rest of UCM goes on meanwhile. Making or listing keys may take four times as long' },
          { label: 'Certification', text: 'Declare the certification of the HSM: Common Criteria EAL 4+, EUCC high, FIPS 140-3 level 3, FIPS 140-2 level 3 or other. Left empty, it is not declared. The eu-acm compliance profile accepts only Common Criteria EAL 4+, EUCC high, and FIPS 140-3 level 3 (until 31 December 2030) for an HSM-backed CA' },
          { label: 'Name already held (v2.249)', text: 'Generating a key under a name OpenBao or Azure Key Vault already holds is refused (409): bring an existing key in with a key sync (POST /api/v2/hsm/providers/<id>/sync)' },
          { label: 'One generation at a time (v2.249)', text: 'Key generations take turns on each provider, and one still waiting after 60 seconds gets a 409. A key whose record could not be stored is removed from the HSM' },
          { label: 'PIN in backups (v2.249)', text: 'A backup holds the provider\'s PIN or token in clear inside the archive, protected by its password, so it restores on another installation. A value only another installation\'s key opens is dropped on restore, with a log entry asking to enter it again' },
          { label: 'Keys in backups', text: 'A backup never holds the keys kept in the module. Back the module up with its own tools: a restore on another server needs the same module, or its keys restored in another one' },
          { label: 'SoftHSM in FIPS mode (v2.247)', text: 'FIPS mode refuses a new SoftHSM provider, SoftHSM not being a validated module; UCM_FIPS_ALLOW_SOFTHSM=1 allows one for tests' },
        ]
      },
      {
        title: 'HSM-backed CAs (v2.130+)',
        icon: ShieldCheck,
        content: 'Once a provider is configured, you can pin a CA\'s private key to that HSM at creation time:',
        items: [
          { label: 'Key Storage toggle', text: 'On the CA creation form, choose Local (encrypted in DB) or HSM. Pick the provider + key label' },
          { label: 'Signing path', text: 'Every issuance, CRL signing and OCSP signing for that CA uses the HSM, the key never leaves' },
          { label: 'Export restrictions', text: 'PKCS#12, JKS and key-only exports are disabled for HSM-backed CAs (only the public certificate / chain can be exported)' },
          { label: 'CRL & OCSP', text: 'Both work transparently with HSM-backed CAs (signed via HSM)' },
          { label: 'Migration', text: 'Existing local CAs cannot be moved to an HSM after creation, choose at creation time' },
          { label: 'One authority per key', text: 'An HSM key backs one authority only, X.509 or SSH. The lists of existing keys offer unused keys, a second CA on a key is refused (409) with the name of the CA that holds it, and a key or its provider cannot be deleted while a CA holds it' },
          { label: 'Another key in the module', text: 'UCM verifies each signature with the public key of the CA before it issues anything. When the module holds a different key under the same identifier, nothing is issued and the last CRL stays published' },
          { label: 'Permissions', text: 'Creating a CA on an HSM key, X.509 or SSH, needs read:hsm besides write:cas or write:ssh_cas; the HSM choice is unavailable without it' },
          { label: 'SSH CAs', text: 'An SSH user or host CA can use an RSA or ECDSA P-256/P-384/P-521 signing key (see SSH CAs). In HA mode a key on SoftHSM or on a local smart card reader is refused, as it exists on one node only' },
        ]
      },
      {
        title: 'ML-DSA keys',
        icon: Key,
        content: 'ML-DSA-44, ML-DSA-65 and ML-DSA-87 (FIPS 204) keys are offered only on providers that sign with them. They sign the data itself, so no digest is chosen.',
        items: [
          { label: 'PKCS#11', text: 'A token implementing PKCS#11 3.2 with the ML-DSA mechanisms' },
          { label: 'OpenBao / Vault Transit', text: 'Transit key types mldsa-44, mldsa-65 and mldsa-87' },
          { label: 'Google Cloud KMS', text: 'PQ_SIGN_ML_DSA key versions, mapped from the KMS API but not yet tested against the service. KMS signs at most 64 KiB of data, so a CRL larger than that cannot be signed' },
          { label: 'Not available', text: 'Azure Key Vault and AWS CloudHSM providers hold no ML-DSA key, and FIPS mode refuses ML-DSA on every provider' },
        ]
      },
    ],
    tips: [
      'Use SoftHSM for testing before deploying with a physical HSM',
      'Keys generated on an HSM never leave the hardware: they cannot be exported',
      'Test connection before using an HSM provider for CA signing',
      'For long-lived root CAs in production, prefer HSM-backed key storage',
    ],
    warnings: [
      'The declared certification is the operator\'s statement about the HSM: UCM does not verify the hardware. Profiles aligned with eIDAS read it to check CA key protection',
      'HSM provider misconfiguration can prevent certificate signing',
      'Losing access to the HSM means losing access to the keys stored on it',
    ],
    related: ['CAs', 'Certificates', 'Settings']
  },

  // ===== SSO (sub-page of Settings, kept for reference) =====
  sso: {
    title: 'Single Sign-On',
    subtitle: 'SAML, OAuth2, and LDAP integration',
    overview: 'Configure Single Sign-On to allow users to authenticate via their organization identity provider. Supports SAML 2.0, OAuth2/OIDC, and LDAP protocols.',
    sections: [
      {
        title: 'SAML 2.0',
        icon: Lock,
        items: [
          { label: 'Identity Provider', text: 'Configure IDP metadata URL or upload XML' },
          { label: 'SP Metadata URL', text: 'Provide this URL to your IDP to auto-configure UCM as a service provider' },
          { label: 'SP Certificate', text: 'UCM HTTPS certificate included in metadata, must be trusted by the IDP or metadata will be rejected' },
          { label: 'Entity ID', text: 'UCM service provider entity identifier' },
          { label: 'ACS URL', text: 'Assertion Consumer Service callback URL' },
          { label: 'Attribute Mapping', text: 'Left column: the attribute name sent by the IdP. Right column: the UCM field it fills (username, email, fullname or groups). Example: user.userprincipalname → username. An attribute takes one row: a second row with the same name is marked and the provider is not saved until one of them is changed or removed.' },
          { label: 'Groups for role mapping', text: 'Read from the attributes mapped to groups, else from groups and the Microsoft Entra ID / AD FS group and role claims. When Entra ID sends groups.link instead of the groups (users in more than 150 groups), a warning is logged and, when role mapping rules exist, the user is refused: emit only the groups assigned to the application, or app roles.' },
          { label: 'IdP-initiated login', text: 'Accepts logins started from the IdP portal, checked like any other response. On for providers created before 2.243, off for new ones: turn it on only if users start from the IdP portal.' },
          { label: 'NameID format', text: 'Unspecified (IdP default), Persistent, Email address or Transient: sent in each login request and published in the SP metadata. Persistent gives a stable identifier; a transient NameID is never used to recognise the account.' },
          { label: 'Single Logout', text: 'A LogoutRequest signed by the IdP and sent to the SLO URL of the SP metadata (HTTP-Redirect) closes the UCM session of that NameID in this browser, unless its SessionIndex names another session. A LogoutResponse goes back to the IdP SLO URL, signed with the SP key (unsigned when the SP certificate is not RSA, which a strict IdP refuses); without an IdP SLO URL the browser returns to the login page. An unsigned, forged, stale or replayed request, or one without Destination, is refused.' },
        ]
      },
      {
        title: 'OAuth2 / OIDC',
        icon: Globe,
        items: [
          { label: 'Authorization URL', text: 'OAuth2 authorization endpoint' },
          { label: 'Token URL', text: 'OAuth2 token endpoint' },
          { label: 'Client ID/Secret', text: 'OAuth2 client credentials from your IDP' },
          { label: 'Scopes', text: 'OAuth2 scopes to request (openid, profile, email)' },
          { label: 'Auto-Create Users', text: 'Automatically create UCM accounts on first SSO login' },
          { label: 'Groups for role mapping', text: 'The values of the roles and groups claims, from the ID token of the login and from the UserInfo response together. Microsoft Entra ID sends them only in the ID token: add the groups claim in the token configuration of the application (its values are group object IDs, so the mapping keys are these IDs), or use app roles. A user in more than about 200 groups gets no groups claim from Entra ID: a warning is logged and only the app roles can match. Emit only the groups assigned to the application, or app roles.' },
        ]
      },
      {
        title: 'Role Provisioning (#81)',
        icon: UserPlus,
        items: [
          { label: 'Identity matching', text: 'A login opens the account bound to the IdP identifier (OIDC sub, SAML persistent NameID, LDAP entryUUID or objectGUID). A username or email only matches an account attached to this provider and not bound yet; a local account, one attached to other providers only, or one bound to another identity, is refused at sign-in. Attach a provider in Users adds a provider to any account, whose other providers keep opening it: its next sign-in through the new one binds the identifier.' },
          { label: 'Default Role', text: 'Given to accounts created at first SSO login when the provider has no role mapping rule, and as the base role of a new account whose matching rule gives only a custom role (viewer when None). None: nobody signs in without a rule. Role changes made later in UCM are preserved.' },
          { label: 'Role Mapping', text: 'Map external groups (Azure AD, Okta, LDAP) → UCM roles (admin / operator / auditor / viewer) or custom roles. With at least one rule, a user no rule matches is refused at every SSO sign-in (OIDC, SAML, LDAP), new account or existing one; a security key or certificate sign-in is not checked. Used at user creation, and at every login when role sync is enabled. When several groups match, the highest-privilege role wins (admin > operator > auditor > viewer): entry order does not matter (#221). Each group can also name a custom role (chosen from the existing custom roles): it is added to the base role, or used alone. If several matching groups give a custom role, the first one in the list wins. With role sync on, a custom role set by SSO is removed when no group gives one; a custom role assigned by hand in UCM is never touched. System roles cannot be used as the custom role.' },
          { label: 'Sync role on each login', text: 'OFF (default): SSO never overrides UCM-managed roles. ON: role is re-synced from role_mapping at every login; a matching rule that gives no base role keeps the stored one (default_role is never re-applied). An account with several providers follows the rules of the provider it signed in through last. The last active administrator is never demoted: the sign-in succeeds, the admin role is kept and the audit log records role_change_skipped; create a second administrator for the rule to apply to that account.' },
          { label: 'Enforce 2FA', text: 'Users of this provider must enrol a second factor. LDAP sign-ins ask for an enrolled TOTP code or security key, as local sign-ins do, with or without this option; OIDC and SAML sign-ins only require the enrollment and rely on the identity provider for MFA.' },
          { label: 'Auto-update users', text: 'Updates email and full name on each login. Does NOT touch the role.' },
        ]
      },
      {
        title: 'LDAP',
        icon: Database,
        items: [
          { label: 'Server', text: 'LDAP server hostname and port (389, or 636 for LDAPS)' },
          { label: 'StartTLS', text: 'On a plain LDAP port, upgrades the connection to TLS before any bind, with the same certificate verification as LDAPS. On by default for a new provider without SSL/TLS. Without SSL/TLS or StartTLS, the bind and user passwords cross the network in clear.' },
          { label: 'Bind DN', text: 'Distinguished name for LDAP bind authentication' },
          { label: 'Base DN', text: 'Search base for user lookups' },
          { label: 'User Filter', text: 'LDAP filter to match users (e.g., (uid={username}))' },
          { label: 'Attribute Mapping', text: 'Map LDAP attributes to username, email, full name' },
          { label: 'Unique ID attribute', text: 'Immutable id that recognises the account (entryUUID, objectGUID). An account bound by its DN moves to this id at its next sign-in; changing it from one id attribute to another refuses every bound user until its identity is reset (Reset identity) on each account.' },
          { label: 'Groups', text: 'With memberOf, read from the user\'s own entry; with member or uniqueMember, searched under the Group Search Base when set, else under the parent of the Base DN when the directory holds it, then under the Base DN if that search fails, otherwise under the Base DN; the group filter defaulting to (objectClass=*). Direct membership only, unless the Nested groups and primary group option is on: on Active Directory it adds every group above the user\'s groups, at any depth, searched under the same bases as a member search (with memberOf too), and the primary group (usually RID 513, Domain Users on an English-language domain), whose own name counts only under that base and through the group filter; when rules or required groups exist, on another directory, or when that search fails or passes 1000 groups, the sign-in is refused. Names compare with rules and required groups ignoring case, edge spaces and the length of inner space runs. When rules or required groups exist and the groups cannot be read, the sign-in is refused saying so. Test Mapping reads the groups and decides as the sign-in does.' },
        ]
      },
      {
        title: 'Setup wizard',
        icon: ListChecks,
        items: [
          { label: 'Configure and Resume setup', text: 'Configure, on a protocol without a provider, opens a wizard in five steps: type and preset, exchange, trial, roles, activation. The button of each step says what it saves: the provider is saved disabled at the exchange step, and closing keeps what was saved. Resume setup, on a disabled provider, reopens the wizard. The full form (Use the full form, or Edit) keeps request signing, several Entra tenants, enforced 2FA and the default provider.' },
          { label: 'What each trial proves', text: 'OIDC and SAML: a real sign-in at the provider on the saved, disabled provider, the whole round trip, with no account created and no session opened. LDAP: the service account binds, then the directory reads a named user and their groups; that user\'s password is not tried.' },
          { label: 'Activation', text: 'Activate sets the provider enabled after reading it again. A confirmation is asked when no trial succeeded, when there is no role rule, when an LDAP provider syncs the role at each sign-in, when an OIDC or SAML provider has its role sync or rules set after the trial (until a new trial), and when the trial shows an administrator losing that role: Sync the role at each sign-in can take an administrator\'s role away; the last active administrator keeps theirs, which the trial says.' },
        ]
      },
    ],
    tips: [
      'Test SSO with a non-admin account first to avoid lockouts',
      'Keep local admin login available as a fallback',
      'Map the IDP email attribute to ensure unique user identification',
      'Use the SP Metadata URL to auto-configure your IDP (SAML)',
      'UCM HTTPS certificate must be trusted by the IDP for SAML metadata to be accepted',
    ],
    warnings: [
      'Misconfigured SSO can lock all users out: always keep a local admin',
    ],
    related: ['Settings', 'Users & Groups']
  },

  // ===== SECURITY (sub-page of Settings) =====
  security: {
    title: 'Security Settings',
    subtitle: 'Authentication and access policies',
    overview: 'Configure password policies, session management, rate limiting, and network security. These settings apply system-wide and affect all user accounts.',
    sections: [
      {
        title: 'Private Key Encryption',
        icon: Lock,
        items: [
          { label: 'Status & counters', text: 'Shows whether encryption is enabled and how many stored private keys are encrypted vs unencrypted' },
          { label: 'Enable / Disable', text: 'Encrypt all CA and certificate private keys with AES-128 (Fernet, with HMAC-SHA256) under a master key file. Enabling also removes plaintext key mirrors, while disabling recreates them. A disable stopped before every value was decrypted is shown as left half-way: run it again to finish it. After a disable, enabling again waits until every node has reloaded, then two minutes (ten at most, unless a live node never reloads). The data keys stay for reading only for seven days, so a value written late under them still opens; a daily sweep decrypts any such value, and each key is deleted after its date once a sweep finds nothing under it. Outside HA master.key is removed with the last of them; a key set by KEY_ENCRYPTION_KEY, and the key in HA, stay configured but unused' },
          { label: 'First start', text: 'Without a master key, UCM creates master.key (0600) at startup in its configuration directory (/etc/ucm unless UCM_CONFIG_DIR moves it) and encrypts the keys already stored. A container does so only when /etc/ucm is a named volume or a host directory. Skipped with KEY_ENCRYPTION_KEY set, with encrypted keys or a keyed audit chain already in the database, after encryption was disabled here, or with UCM_AUTO_MASTER_KEY=false. At each start a loaded key also encrypts the values still stored unencrypted, and a key that does not decrypt them puts UCM in safe mode. Back up the key file' },
          { label: 'Key files on disk', text: 'Shows how many plaintext key mirrors remain; use deploy hooks when another service needs a key file' },
          { label: 'UCM_REQUIRE_DB_ENCRYPTION_KEY', text: 'Opt-in environment variable: refuse to start without an explicit database encryption key' },
          { label: 'UCM_REQUIRE_KEY_ENCRYPTION', text: 'Opt-in environment variable: refuse to start unless private-key encryption is enabled' },
          { label: 'Encrypt remaining keys', text: 'Shown while encryption is enabled and some keys or secrets are still stored unencrypted: encrypts them, leaving those already encrypted as they are' },
          { label: 'Data key rotation', text: 'Keys are encrypted under a data key stored in the database and wrapped by the master key (master.key or KEY_ENCRYPTION_KEY), still the only file to back up. Rotate Data Key re-encrypts every stored key and secret under a new data key without changing the master key; an interrupted rotation keeps both data keys and is finished by running it again. The next rotation is possible once every node has loaded the new data key, then two minutes later (ten at most, unless a live node never loads it). The previous data keys stay for reading only for seven days, listed with their deletion date, so a value written late under one still opens; a daily sweep re-encrypts such values under the current key, and an old key is deleted after its date once a sweep finds nothing under it. The fingerprint shown names the master key without revealing it' },
          { label: 'Session key', text: 'The session key (SECRET_KEY) signs the CSRF tokens of the web interface; sessions themselves are stored on the server and do not depend on it. With encryption enabled (in HA, the KEK every node holds), Rotate Session Key stores a new key encrypted under the data key in the database: every node loads it without a restart, and the previous key stays accepted for 24 hours, the lifetime of a CSRF token, so nobody is logged out; another rotation waits for that period to end. SECRET_KEY in the environment is then only the fallback used when the stored key cannot be read at startup (another installation\'s database, a different master key), which is logged; a node already running keeps the key it has and tries again until it reads the stored one. Without encryption the key is never stored in the database: on a single node the rotation writes SECRET_KEY to the environment file and restarts the service; in HA it is refused until encryption is enabled, and in Docker too (409), where the code of the image belongs to root and the key comes from UCM_SECRET_KEY or /etc/ucm/secret.key: change it there and recreate the container. Once a disable of encryption succeeds, the stored key is removed and SECRET_KEY signs again. A page opened before a restart keeps working: a CSRF token stays valid for the session that received it, whatever key signs. The stored key is never part of a backup' },
        ]
      },
      {
        title: 'Password Policy',
        icon: Lock,
        items: [
          { label: 'Minimum Length', text: 'Minimum number of characters required, 6 to 32' },
          { label: 'Complexity', text: 'Require uppercase letters, numbers and special characters, each switched on separately' },
        ]
      },
      {
        title: 'Session & Access',
        icon: Fingerprint,
        items: [
          { label: 'Session Timeout', text: 'After this inactivity period the screen locks; signing in again returns to the page that was open (Settings › General)' },
          { label: 'Session Duration', text: 'Maximum session length in hours, whatever the activity' },
          { label: 'Account lockout', text: 'Max Login Attempts and Lockout Duration (Settings › General) lock an account after repeated failures. Request rate limits per IP are set by the RATE_LIMIT_* environment variables, not on this page' },
          { label: 'Admin access allowlist', text: 'Limit the web interface and the management API to listed IP addresses and networks' },
          { label: '2FA Enforcement', text: 'Require two-factor authentication for all users' },
        ]
      },
      {
        title: 'Admin Access Allowlist',
        icon: Globe,
        items: [
          { label: 'Networks', text: 'One IPv4 or IPv6 address or CIDR network per line, up to 100. Empty means no restriction. IPv4 and IPv6 are listed separately: 0.0.0.0/0 does not admit an IPv6 client, nor ::/0 an IPv4 client' },
          { label: 'What is blocked', text: 'From other addresses: the web interface, the login, the /api/v2 API (API keys included) and the WebSocket channel answer 403' },
          { label: 'Always reachable', text: 'ACME, SCEP, EST, OCSP, CRL/AIA, TSA, XCEP/WSTEP, the SSH setup script and the health endpoints' },
          { label: 'Your address', text: 'The section shows the address the server sees for you; a list that does not include it is refused' },
          { label: 'UCM_ADMIN_ALLOWED_NETWORKS', text: 'Environment variable (comma-separated) that wins over the setting and makes it read-only' },
          { label: 'UCM_ADMIN_ALLOWLIST_DISABLE', text: 'Set to 1 and restart to turn the check off after a lock-out' },
        ]
      },
      {
        title: 'mTLS Authentication',
        icon: ShieldCheck,
        items: [
          { label: 'Trusted CA', text: 'The CA whose client certificates are accepted at login, and the default issuer when a user generates one. Any CA whose certificate is not revoked can be chosen, keyless or offline included: such a CA issues nothing, so its users upload certificates issued elsewhere (v2.248). It is the only trust anchor of the HTTPS port: a client certificate from its parent or from a sibling CA is refused at the TLS handshake, so trust a root to accept its whole hierarchy (v2.252). To clear it, choose None and save: a CA named here cannot be deleted' },
          { label: 'Require client certificate', text: 'The HTTPS port then refuses every connection without a valid client certificate (the web UI, ACME, SCEP and EST clients, the TSA, Windows enrollment CEP/CES with Kerberos or password, the SSH KRL and setup scripts /ssh/krl and /ssh/setup, API keys that present none). The HTTP protocol port (CRL, OCSP, AIA, and SCEP over plain HTTP) stays open. It can be turned on only from an account holding a valid certificate issued by the trusted CA or by a CA under it (the browser must then also send the intermediate certificates). Saved mTLS changes apply without a manual restart: the TLS listener reloads (in a cluster, the nodes restart one after another)' },
          { label: 'Same serial, other CA (v2.251)', text: 'An enrollment is identified by its issuer and serial number, so a client certificate can be enrolled, imported or assigned when another CA\'s enrolled certificate has the same serial' },
          { label: 'Reverse proxy headers (v2.252)', text: 'Behind a proxy that forwards the client certificate as headers, send the issuer DN (X-SSL-Client-I-DN) with the serial, read as hexadecimal, or the certificate itself (X-SSL-Client-Cert). A serial without its issuer opens no enrollment that recorded one, and a presented certificate cannot be enrolled without it' },
          { label: 'Revoked issuer', text: 'A client certificate issued under a revoked CA, at any level of its chain, opens no session and can be neither enrolled nor imported (v2.252). When that CA or a CA above it becomes revoked or on hold (in UCM, by its issuer\'s uploaded CRL, or by an import or a parent link that places it in such a chain), the sessions its client certificates had already opened are closed' },
          { label: 'Generated keys (v2.251)', text: 'A user mTLS certificate generated by UCM gets a key at the issuing CA\'s strength, RSA or a NIST curve browsers accept, moved to the closest type the policies allow, instead of RSA-2048 always' },
        ]
      },
    ],
    tips: [
      'Enable rate limiting to protect against automated attack tools',
      'Use the admin access allowlist to limit the web interface to your management VLAN, bastion or VPN',
    ],
    warnings: [
      'Locking the password policy too tightly may frustrate users',
      'Behind a reverse proxy, set UCM_BEHIND_PROXY and UCM_TRUSTED_PROXIES before using the admin access allowlist, otherwise every request appears to come from the proxy',
      'Security-sensitive settings (session, lockout, HSTS, public URL, SMTP server and account, email template, password policy) require admin:settings, the fields are locked for operators',
    ],
    related: ['Account', 'Users & Groups', 'Settings']
  },

  // ===== POLICIES =====
  policies: {
    title: 'Certificate Policies',
    subtitle: 'Issuance rules and compliance enforcement',
    overview: 'Define and manage certificate policies that control issuance rules, key requirements, validity limits, and approval workflows. Policies are evaluated in priority order when certificates are requested.',
    sections: [
      {
        title: 'Operations',
        icon: Gavel,
        items: [
          { label: 'Issuance', text: 'The issue form, CSR signing and bulk signing, the creation of an intermediate CA, cross-signing, and the renewals an operator performs' },
          { label: 'Renewal', text: 'Renewals by an operator, one or in bulk, and by the scheduler, which queues its renewal instead of performing it' },
          { label: 'Revocation', text: 'Revocations of certificates and intermediate CAs by an operator (a CA also under the policies scoped on it); an ACME client cannot wait for a decision, so its revocation is refused' },
          { label: 'Several at once', text: 'A policy can govern several operations; one with none (an old renewal or revocation type, never enforced) governs nothing until you choose' },
        ]
      },
      {
        title: 'Rules',
        icon: ShieldCheck,
        items: [
          { label: 'Max Validity', text: 'Maximum certificate lifetime, in seconds, minutes, hours, days or years (days by default)' },
          { label: 'Allowed Key Types', text: 'Restrict which key algorithms and sizes can be used, ML-DSA-44, ML-DSA-65 and ML-DSA-87 included; FIPS mode removes ML-DSA when the FIPS module does not approve it' },
          { label: 'Signature schemes (API only)', text: 'The allowed_signature_schemes rule, absent from the policy form: PKCS#1 v1.5, RSA-PSS, ECDSA, EdDSA, ML-DSA or SLH-DSA, matched against the signing CA\'s key. Allowed Signature Hashes do not bind an ML-DSA CA, which signs without a separate digest' },
          { label: 'SAN Restrictions', text: 'Limit the number of DNS names (other SAN types are not counted); one DNS pattern per policy (*.company.com, or company.com to include the domain itself) scopes the policy to the matching names' },
          { label: 'Allowed Signature Hashes', text: 'SHA-256, SHA-384 or SHA-512; none selected allows any. When nobody chose the hash, the default applies if allowed, else the weakest allowed one. The issue form offers only the allowed key types, Create CA only the allowed key types and hashes' },
        ]
      },
      {
        title: 'Approval Workflows',
        icon: Users,
        items: [
          { label: 'Approval Groups', text: 'Assign a user group responsible for approving requests; without one, every user holding the approval permission votes. Administrators can always vote. The group cannot be deleted while a policy names it' },
          { label: 'Min Approvers', text: 'Number of approvals required before issuance, from 1 to 10, and never more than the users who can approve; a policy left with fewer shows Cannot be approved' },
          { label: "Don't require approval for ACME renewals", text: 'ACME orders that renew a certificate near its end are issued at once: same account, names, subject, CA and profile, previous certificate valid and not revoked. A first certificate, or a client renewing earlier, still waits. Not available on a policy that governs renewals' },
          { label: 'Notifications', text: 'E-mail when the policy refuses an operation or holds one for approval; to the listed addresses, else to its approvers. A repeated refusal is reported once per hour' },
        ]
      },
    ],
    tips: [
      'Lower priority number = higher precedence for the approval. The rules of every policy in scope apply together, the strictest winning.',
      'Scope policies to specific CAs for granular control.',
      'Enable notifications to catch policy violations early.',
      'A rule sent by the API with a name or a type UCM does not know is refused, so a policy never looks stricter than it is.',
    ],
    related: ['Approvals', 'Certificates', 'CAs']
  },

  // ===== APPROVALS =====
  approvals: {
    title: 'Approval Requests',
    subtitle: 'Certificate approval workflow management',
    overview: 'Review and manage certificate approval requests. When a policy requires approval, certificate issuance is paused until the required number of approvers have reviewed and approved the request.',
    sections: [
      {
        title: 'Request Lifecycle',
        icon: ClockCounterClockwise,
        items: [
          { label: 'Pending', text: 'Awaiting review, certificate cannot be issued yet' },
          { label: 'Approved', text: 'All required approvals received, certificate can be issued' },
          { label: 'Rejected', text: 'Any rejection immediately stops the request' },
          { label: 'Expired', text: 'Not decided within seven days; closed as expired and never counted as pending' },
          { label: 'Cancelled', text: 'Its requester performed the action directly or approved a duplicate of it, since nobody approves their own request, or the account of the requester was deleted' },
        ]
      },
      {
        title: 'Where requests come from',
        icon: ListChecks,
        items: [
          { label: 'Issue form', text: 'A certificate request matching a policy that requires approval' },
          { label: 'Sign CSR and bulk signing', text: 'Signing a stored request, alone or from Import and export, is queued the same way; the approval performs the signing' },
          { label: 'Intermediate CA and cross-signing', text: 'Creating an intermediate CA, also from Set up a PKI, or cross-signing a CA is an issuance of the CA that signs, and is queued under its policies. Nothing exists before the approval, and the key of a new CA is generated at that moment. A root CA signs itself, so no policy holds it' },
          { label: 'Renewal', text: 'Renewing a certificate, alone or in bulk, is queued too; a renewal that could not be honoured (revoked, key not held by the server) is refused at once' },
          { label: 'Revocation', text: 'Revoking a certificate (alone, in bulk, from the user certificates) or an intermediate CA under a revocation policy is queued; the approval revokes with the reason asked for' },
          { label: 'Scheduler', text: 'Under a renewal policy the scheduler queues the renewal; the approval re-signs the key the server holds, as the scheduler would have' },
          { label: 'Enrollment protocols', text: 'An ACME finalize, an EST enrollment, re-enrollment or server key generation, a SCEP request (even on an auto-approving profile) or a WSTEP enrollment or renewal under a policy that requires approval is held: the client is told the request is pending and polls; the approval issues the certificate through that protocol, a rejection or expiry is reported to the client as a refusal. An ACME renewal near the end of its certificate passes when every such policy has the option Don\'t require approval for ACME renewals' },
          { label: 'Administrators', text: 'Bypass the queue on every path, as on the issue form' },
        ]
      },
      {
        title: 'Requests closed for you',
        icon: ClockCounterClockwise,
        items: [
          { label: 'Signed or renewed directly', text: 'A queued request whose target an administrator signed or renewed meanwhile is closed as approved by that action and linked to the certificate' },
          { label: 'Deleted or revoked', text: 'A request whose target was deleted or revoked is closed as rejected; a certificate hold keeps the renewal request waiting for the unhold' },
          { label: 'Already satisfied', text: 'Approving a request already fulfilled closes it on the existing certificate; approving one of several requests for the same target closes the others as approved by you' },
          { label: 'Target gone', text: 'Approving a request whose stored request, certificate or CA no longer exists closes it as rejected' },
          { label: 'Revoked or renewed meanwhile', text: 'A queued revocation whose certificate was revoked directly is closed as approved; one whose certificate was renewed since is closed as rejected when approved' },
          { label: 'Deadline', text: 'A request waits seven days; past that it is closed as expired, never counted as pending, and the renewal scheduler resumes for its certificate' },
          { label: 'Account disabled or deleted', text: 'The approvals of the account no longer count on open requests, even if it is enabled again. Its own open requests wait while it is disabled, and are cancelled when it is deleted. Decided requests stay, under the names of the time' },
        ]
      },
    ],
    tips: [
      'Any single rejection immediately stops the approval: this is intentional for security. A rejection asks for a reason of at least five characters.',
      'While a renewal awaits approval, the scheduler leaves the certificate to that decision, as long as it can come before the certificate expires; under a renewal policy it never renews without one.',
      'Each decision and its comment are kept in the request\'s log. The audit log has a line for each request, vote, refused vote, rejection, expiry and cancellation.',
    ],
    related: ['Policies', 'Certificates', 'Audit Logs']
  },

  // ===== KEY RECOVERY =====
  keyRecovery: {
    title: 'Key Recovery',
    subtitle: 'Recover archived private keys under dual control',
    overview: 'Key Recovery retrieves the archived private key of a previously issued certificate through an approval-gated, fully audited workflow. It exists for keys that were not exported at issuance time (the preset did not allow it, or export was skipped) and are needed later, with an approval trail attached to the retrieval.',
    sections: [
      {
        title: 'Workflow',
        icon: ClockCounterClockwise,
        items: [
          { label: 'Request', text: 'A user requests recovery of a specific certificate\'s archived key, with a reason' },
          { label: 'Approve (four-eyes)', text: 'An administrator reviews and approves; with dual control on (the default), the requester cannot approve their own request' },
          { label: 'Download', text: 'Once approved, the key is released as a password-protected PKCS#12 bundle' },
          { label: 'Expiry (v3.12)', text: 'An approval stands for the time set in Settings › Security (seven days by default). Past it the request reads Expired and the key is not released, not even to an administrator: open a new request' },
          { label: 'Certificate replaced (v2.251)', text: 'A request opens one key: when the certificate is renewed meanwhile, it still gives the key it was made for. A replacing restore cancels the open requests on the certificates it removes' },
        ]
      },
      {
        title: 'Requirements',
        icon: Key,
        items: [
          { label: 'Archived key', text: 'The certificate\'s private key must be stored in the database, recovery cannot reconstruct a key that was never archived' },
          { label: 'Dual control', text: 'On by default: request and approval are separate actions by different people. Requests, approvals, rejections and downloads are written to the audit trail, as are a self-approval refused by dual control, a download refused because the approval expired and a download whose archive could not be built; a call refused for any other reason is not' },
        ]
      },
    ],
    tips: [
      'Key Recovery is for keys that were not exported when the certificate was issued; it is not a replacement for restricting key export at issuance time.',
      'Every request, approval, rejection and download is recorded in the audit trail, as are a self-approval refused by dual control, a download refused because the approval expired and a download whose archive could not be built; a call refused for any other reason is not.',
    ],
    warnings: [
      'A certificate whose private key was never archived cannot be recovered: there is nothing to release.',
    ],
    related: ['Certificates', 'Approvals', 'Audit Logs']
  },

  // ===== REPORTS =====
  reports: {
    title: 'Reports',
    subtitle: 'PKI compliance and inventory reports',
    overview: 'Generate, download, and schedule reports for compliance auditing. Reports cover certificate inventory, expiring certificates, CA hierarchy, audit activity, and policy compliance status. Download a PDF executive report for management review.',
    sections: [
      {
        title: 'Report Types',
        icon: FileText,
        items: [
          { label: 'Certificate Inventory', text: 'Complete list of all certificates with status' },
          { label: 'Expiring Certificates', text: 'Certificates expiring within a specified time window' },
          { label: 'CA Hierarchy', text: 'Certificate Authority structure and statistics' },
          { label: 'Audit Summary', text: 'The most frequent actions and the most active users over the period' },
          { label: 'Compliance Status', text: 'Three checks: active certificates, expired CAs, and certificates expiring within 30 days; certificate policies are not read' },
          { label: 'Revoked Certificates', text: 'Certificates revoked during the period, with date and reason' },
        ]
      },
      {
        title: 'Executive PDF Report',
        icon: FilePdf,
        items: [
          { label: 'Download', text: 'Each PDF template is a report of the page: Download generates it; Build a PDF… composes one from chosen sections' },
          { label: 'Contents', text: 'Executive summary, risk assessment, certificate inventory, compliance scores, CA infrastructure, audit activity, and recommendations' },
          { label: 'Charts & Visuals', text: 'Includes risk gauge, status distribution, expiration timeline, and compliance breakdown' },
        ]
      },
      {
        title: 'Scheduling',
        icon: CalendarBlank,
        items: [
          { label: 'Schedule a report', text: 'Choose any data report or PDF template, then its frequency (daily, weekly or monthly), time (typed and shown in your timezone; a weekly or monthly run that would fall on another day for you keeps its UTC time, said), format and recipients; the scheduled reports are grouped by next run' },
          { label: 'Attachment', text: 'The report is attached to the email in its format: CSV or JSON for data reports, PDF for the PDF templates' },
        ]
      },
    ],
    tips: [
      'Use the PDF executive report for management reviews and compliance audits.',
      'Download reports as CSV for spreadsheet analysis or JSON for automation.',
      'Use the test send feature to verify email delivery before enabling schedules.',
    ],
    related: ['Policies', 'Certificates', 'Audit Logs', 'Settings']
  },

  // ===== DISCOVERY =====
  discovery: {
    title: 'Certificate Discovery',
    subtitle: 'Find TLS certificates on your network',
    overview: 'Scan your network to find TLS certificates deployed on servers and endpoints, and match them against your managed PKI inventory. Locate untracked certificates, detect changes, and watch for expiring certificates outside UCM\'s control.',
    sections: [
      {
        title: 'Views',
        icon: ListChecks,
        items: [
          { label: 'Analyses', text: 'The page opens on the analyses, one per scan profile: its range, what its last run found and when, and the state of that run (Completed, Failed, Running, Scheduled, Never run). A name opens it in the dock, with Analyse now, Edit… and Delete…' },
          { label: 'Found certificates', text: 'Every certificate the scans met, with host, issuer, expiry and state; the search, the state chips and the analysis filter are applied by the server. A name opens the certificate: its problems, TLS version and cipher, the chain the server sent, its PEM, and Download and import. Ticked certificates are saved or imported together' },
          { label: 'Run history', text: 'Every run, of an analysis or a quick scan, newest first. A run opens on its hosts: the count of each outcome, then each host with the reason of a failure, while the scan runs too. Filter, search, and export as CSV or JSON. The hosts are kept for the last run of each analysis and the last 20 quick scans, the counts for every run' },
        ]
      },
      {
        title: 'Scanning',
        icon: Globe,
        items: [
          { label: 'Quick Scan', text: 'Ad-hoc scan without saving a profile, enter targets and ports, results stream live' },
          { label: 'Targets', text: 'One per line, or separated by commas: hostname, IP, IPv4 range (192.0.2.0/24) or host:port (mail.example.com:465). A DNS wildcard (*.example.com), an IPv6 range and an IPv4 range of more than 65,536 hosts are refused in the form: the scanner reaches no host for the first two and refuses the third' },
          { label: 'Ports', text: 'Comma-separated TCP ports (e.g. 443, 8443, 636), or the common-ports preset' },
          { label: 'Protocol', text: 'What is spoken before TLS, for every port of the analysis or quick scan: Automatic opens STARTTLS on ports 25 and 587 (SMTP), 143 (IMAP), 110 (POP3), 389 (LDAP) and 21 (FTP) and uses direct TLS elsewhere; choose SMTP, IMAP, POP3, LDAP or FTP for such a service on another port. A found certificate shows the protocol it was read with, and a retry keeps it' },
          { label: 'Advanced options', text: 'Reverse DNS resolution (PTR records), off by default: when on, each scan looks up the name of every host that answered with a certificate, two seconds at most each, and refreshes the stored names. Timeout, and concurrency' },
          { label: 'Reverse DNS names', text: 'The host column shows the name of a host (its SNI name, else its reverse DNS name) above its address, and the search matches both. Resolve all names, or Resolve this profile\'s names when the list is filtered on an analysis, looks the names up in the background, eight at a time and two seconds at most each; Resolve name in a certificate\'s panel does it for one host. A name the system finds (the hosts file included) replaces the old one. When it finds none, the DNS servers are asked for the PTR record directly: a name that does not exist or has no PTR record clears the old one, a time-out or a server that does not answer keeps it' },
          { label: 'Schedule', text: 'Profiles run manually or automatically every 1h / 6h / 12h / 24h / 7d' },
          { label: 'Notifications', text: 'Email alerts on new certificates, certificate changes, or upcoming expiry. A certificate found through SNI on an IP target is counted as new at every scan' },
        ]
      },
      {
        title: 'Result Statuses',
        icon: ShieldCheck,
        items: [
          { label: 'In inventory', text: 'The certificate\'s SHA-256 fingerprint matches a certificate in UCM\'s inventory. It changes as soon as the certificate is imported or issued' },
          { label: 'Not in inventory', text: 'Found on the network but not in the inventory, a candidate for bringing under management. This says where it stands in the inventory only: its end date carries its validity, in days when it nears, or Expired' },
          { label: 'Previous version', text: 'The server still serves a certificate already renewed in UCM: install the new one there' },
          { label: 'In error', text: 'The endpoint answered but its TLS handshake or certificate failed (SNI rejected, unreadable certificate). A refused connection, a timeout, a DNS or network failure leaves no row here: it is listed among the hosts of the run. Retry a row, or Retry all errors on the current page' },
          { label: 'Changed', text: 'An endpoint presenting a different certificate than the previous scan is flagged with a Last changed timestamp' },
        ]
      },
    ],
    tips: [
      'Filter the found certificates with the state chips: All, In inventory, Not in inventory, Expiring within 30 days, Expired, In error. The two expiry chips leave out the rows in error',
      'Export downloads, as CSV, the found certificates the search, state and analysis filters show',
      'Schedule a daily scan of your server subnets with the new-certificate notification enabled',
    ],
    warnings: [
      'Running scans and managing profiles requires admin permissions; a profile subnet is capped at 1024 addresses (/22), a CIDR entered as a target at 65,536 hosts',
    ],
    related: ['Certificates', 'CAs', 'Reports']
  },

  // ===== MICROSOFT CA =====
  msca: {
    title: 'Microsoft AD CS Integration',
    subtitle: 'Sign certificates with Microsoft Certificate Authority',
    overview: 'Connect UCM to Microsoft Active Directory Certificate Services (AD CS) to sign CSRs using your Windows PKI infrastructure and manage the full certificate lifecycle. Supports certificate (mTLS), Kerberos, and Basic authentication, plus an optional WinRM admin channel for revocation, CRL, inventory and pending-request management.',
    sections: [
      {
        title: 'Authentication Methods',
        icon: Key,
        items: [
          { label: 'Client Certificate (mTLS)', text: 'Most secure. Generate a client cert on your MS CA, export as PFX, upload cert and key PEM.' },
          { label: 'Basic Auth', text: 'Username/password over HTTPS. Works without domain join. Enable basic auth in IIS certsrv.' },
          { label: 'Kerberos', text: 'Requires pyspnego[kerberos] package and domain-joined machine or keytab configured.' },
        ]
      },
      {
        title: 'Signing CSRs',
        icon: Certificate,
        items: [
          { label: 'Template Selection', text: 'Choose from available certificate templates on the MS CA' },
          { label: 'Auto-Approved', text: 'Templates with autoenroll return the certificate immediately' },
          { label: 'Manager Approval', text: 'Some templates require manager approval, UCM tracks the pending request' },
          { label: 'Pending requests', text: 'A request the CA holds for its manager stays Pending in UCM: use Check status in the CSR details, or approve it from the CA Control Panel. Inventory sync also completes a pending request the CA shows issued, and marks one it shows denied. A request whose CSR is signed elsewhere (a local CA, an import) is closed; if its details are still open, Check status shows "This CSR was signed elsewhere: its Microsoft CA request is closed". A certificate the CA still issues for it enters as a separate certificate when the request is approved from the CA Control Panel, or through a full inventory sync (full: true on POST /api/v2/microsoft-cas/{id}/inventory-sync): Import from CA now and the scheduled sync are incremental and can miss it' },
        ]
      },
      {
        title: 'Enroll on Behalf Of (EOBO)',
        icon: UserSwitch,
        items: [
          { label: 'Overview', text: 'Submit CSR on behalf of another user using enrollment agent certificates' },
          { label: 'Enrollee DN', text: 'Distinguished Name of the target user (auto-filled from CSR subject)' },
          { label: 'Enrollee UPN', text: 'User Principal Name of the target user (auto-filled from CSR SAN email)' },
          { label: 'Requirements', text: 'CA template must allow enrollment on behalf of others. UCM service account needs an enrollment agent certificate.' },
        ]
      },
      {
        title: 'Lifecycle: Renew & Revoke',
        icon: Certificate,
        items: [
          { label: 'Renew', text: 'Renewing an AD CS-issued certificate resubmits its original CSR to the same connection and template, the issuing CA signs it, UCM does not.' },
          { label: 'Revoke', text: 'Revoking an AD CS-issued certificate is local to UCM unless the WinRM admin channel is configured, in which case it is propagated to the Windows CA.' },
          { label: 'Pending renewal', text: 'If the CA holds the renewal for manager approval, UCM tracks it as a pending request like any other.' },
        ]
      },
      {
        title: 'WinRM Admin Channel (optional)',
        icon: Lock,
        items: [
          { label: 'Purpose', text: 'Runs management operations on the Windows CA (revoke, unrevoke, publish CRL, inventory, approve/deny) via PowerShell remoting + certutil, things AD CS Web Enrollment cannot do.' },
          { label: 'Transport', text: 'NTLM or Kerberos over HTTP/HTTPS. Kerberos + HTTPS recommended; Kerberos reuses the connection\'s keytab.' },
          { label: 'Credentials', text: 'Reuses the connection\'s own by default. mTLS-enrolled connections must set a dedicated WinRM account (least-privilege "Issue and Manage Certificates" officer).' },
          { label: 'Requirement', text: 'WinRM enabled on the CA and the optional pywinrm package installed. Management operations require admin:system; propagating a revocation or a hold release to the CA follows the certificate\'s write:certificates.' },
        ]
      },
      {
        title: 'CRL Revocation Sync',
        icon: ShieldCheck,
        items: [
          { label: 'One-way sync', text: 'Periodically fetches the CA\'s CRL and marks certificates revoked on the CA as revoked in UCM. Never un-revokes.' },
          { label: 'CRL source', text: 'An explicit CRL URL, or auto-detected from the CRL Distribution Point of issued certificates.' },
          { label: 'Verified', text: 'The CRL signature is checked against the CA certificate before anything is applied.' },
        ]
      },
      {
        title: 'CA Inventory & Control Panel',
        icon: HardDrive,
        items: [
          { label: 'Inventory sync', text: 'Imports certificates issued directly on the CA that UCM doesn\'t know yet (incremental by request id); reconciliation is available through the API.' },
          { label: 'Pending requests', text: 'List, approve (resubmit + auto-import) or deny requests awaiting CA manager approval.' },
          { label: 'CA health', text: 'CA service status, CA certificate expiry, CRL next-update and pending count at a glance.' },
        ]
      },
    ],
    tips: [
      'Test the connection first to verify authentication and discover available templates.',
      'Enable EOBO by checking the checkbox in the sign modal: fields auto-fill from CSR data.',
      'Client certificate authentication is recommended for production: it doesn\'t require domain join.',
      'Enable the WinRM admin channel to propagate revocations to the CA and manage pending requests from UCM.',
    ],
    warnings: [
      'Kerberos requires the machine to be domain-joined or a keytab configured. The Docker images ship it, but FIPS mode refuses it there (their Kerberos library does its own cryptography, outside the module); a package install on RHEL in FIPS mode allows it only with the FIPS:AD-SUPPORT crypto subpolicy, which your FIPS auditor must accept: KRB5KDF then runs outside the module, as the FIPS readiness check warns.',
      'EOBO requires an enrollment agent certificate configured on the AD CS server.',
      'Without the WinRM admin channel, revoking an AD CS certificate only marks it revoked in UCM: the Windows CA is not notified.',
    ],
    related: ['CSRs', 'Certificates', 'Settings']
  },

  // ===== SSH CAS =====
  sshCas: {
    title: 'SSH Certificate Authorities',
    subtitle: 'Manage SSH CAs for user and host authentication',
    overview: 'Create and manage SSH Certificate Authorities following OpenSSH standards. SSH CAs eliminate the need to distribute individual public keys, instead, servers and users trust the CA, and the CA signs certificates that grant access.',
    sections: [
      {
        title: 'CA Types',
        icon: Key,
        items: [
          { label: 'User CA', text: 'Signs user certificates for SSH login. Servers trust this CA and accept any certificate it signs.' },
          { label: 'Host CA', text: 'Signs host certificates to prove server identity. Clients trust this CA to verify they are connecting to the right server.' },
        ]
      },
      {
        title: 'Key Algorithms',
        icon: ShieldCheck,
        items: [
          { label: 'Ed25519', text: 'Modern, fast, small keys (256-bit). Recommended for new deployments.' },
          { label: 'ECDSA P-256 / P-384 / P-521', text: 'Elliptic curve keys, widely supported. Good balance of security and compatibility.' },
          { label: 'RSA 4096', text: 'Traditional algorithm, always 4096-bit. Broadest compatibility with older systems.' },
        ]
      },
      {
        title: 'HSM-backed SSH CAs',
        icon: HardDrive,
        items: [
          { label: 'Key storage', text: 'At creation, choose Local or HSM, then the provider and an unused signing key. The CA takes its key type from the key and the private key never leaves the HSM' },
          { label: 'Algorithms', text: 'RSA and ECDSA P-256, P-384 or P-521 keys. Ed25519 keys are not offered: UCM\'s HSM signing does not cover EdDSA, so an Ed25519 SSH CA is a software key. Brainpool and ML-DSA keys are not offered either: UCM signs with them on an HSM for X.509 CAs, but OpenSSH certificates have no key type for them' },
          { label: 'One key, one authority', text: 'A key backs one authority, X.509 or SSH. A key already held is not offered, and a request naming it is refused (409) with the name of the CA that holds it. Neither the key nor its provider can be deleted while the CA exists' },
          { label: 'Permissions', text: 'write:ssh_cas and read:hsm. Without read:hsm the HSM choice is disabled, and a refusal (403) names the missing permission' },
          { label: 'FIPS and HA', text: 'In FIPS mode a key that FIPS mode refuses is not offered. In HA mode a key on SoftHSM or on a local smart card reader is refused (409), as it exists on one node only' },
          { label: 'Unreachable token', text: 'If the provider cannot be reached when the CA is created (503), nothing is created: check the provider in HSM and try again' },
        ]
      },
      {
        title: 'Server Configuration',
        icon: HardDrive,
        items: [
          { label: 'Linux/macOS Setup Script', text: 'Download a POSIX shell script (.sh) that auto-configures sshd to trust this CA. Quick install: curl -sSL <url> | sudo bash' },
          { label: 'Windows Setup Script', text: 'Download a PowerShell script (.ps1) that configures Windows OpenSSH Server (adds the CA key to the ones sshd already trusts, writes TrustedUserCAKeys or HostCertificate at the top of sshd_config, outside any Match block, checks the result with sshd -t and sshd -T, puts the previous files back when a check fails, restarts sshd). Quick install: iwr <url> | iex' },
          { label: 'Diagnostic block', text: 'On Add-WindowsCapability failure (WSUS / domain-joined), the script prints a labelled block explaining the policy state and three remediation paths, it never modifies WSUS / WU policy itself' },
          { label: 'Dry-run', text: 'Both scripts support a -DryRun / --dry-run flag to preview changes without applying them' },
          { label: 'Manual Setup', text: 'Copy the CA public key and add TrustedUserCAKeys (user CA) or HostCertificate (host CA) to sshd_config' },
        ]
      },
      {
        title: 'Key Revocation',
        icon: Lock,
        items: [
          { label: 'KRL (Key Revocation List)', text: 'Compact binary format to revoke individual certificates. Configured via RevokedKeys in sshd_config.' },
          { label: 'Download KRL', text: 'Download the current KRL file from the CA detail panel.' },
        ]
      },
      {
        title: 'TTL Formats',
        icon: Clock,
        items: [
          { label: 'Suffixed durations', text: 'Default TTL and Max TTL accept 24h, 7d, 365d, suffixes s, m, h, d, w, y' },
          { label: 'Bare numbers', text: 'A plain number is interpreted as seconds (e.g. 3600 = 1 hour)' },
          { label: 'Validation', text: 'Malformed values are rejected with an error naming the accepted formats' },
        ]
      },
      {
        title: 'Allowed Principals',
        icon: Users,
        items: [
          { label: 'Allowed principals', text: 'Comma-separated patterns (e.g. deploy, team-*). Every principal in a request must match one of them.' },
          { label: 'Allow any principal', text: 'A CA with an empty list signs for any name, root included, only when this option is ticked. Otherwise it signs nothing.' },
          { label: 'Upgrade', text: 'CAs created before 2.245 without a list keep signing for any principal: the upgrade ticks the option for them.' },
        ]
      },
      {
        title: 'Key ID',
        icon: Key,
        items: [
          { label: 'Set by the CA', text: 'sshd logs the key ID as the holder\'s identity. By default the CA names every certificate principals@CA name, and a request that sets another key ID is refused.' },
          { label: 'Let requesters set the key ID', text: 'Tick it to let requesters choose their own, e.g. a ticket or employee number.' },
          { label: 'Upgrade', text: 'From 2.249, existing CAs start with the option off too.' },
        ]
      },
    ],
    tips: [
      'Use separate CAs for user and host certificates, never mix them.',
      'Ed25519 is recommended for new deployments due to speed and security.',
      'Download the setup script for easy server configuration: it handles backup and validation automatically.',
    ],
    warnings: [
      'A CA cannot be deleted while certificates it signed remain: delete them first, and update server trust.',
      'If the CA private key is compromised, all certificates signed by it must be considered untrusted.',
    ],
    related: ['SSH Certificates', 'Settings']
  },

  // ===== SSH CERTIFICATES =====
  sshCertificates: {
    title: 'SSH Certificates',
    subtitle: 'Issue and manage OpenSSH certificates',
    overview: 'Issue SSH certificates signed by your SSH CAs. Certificates replace manual authorized_keys management by providing time-limited, principal-scoped access with automatic expiry. Both user and host certificates are supported.',
    sections: [
      {
        title: 'Issuance Modes',
        icon: Certificate,
        items: [
          { label: 'Sign Mode', text: 'Paste an existing SSH public key to sign it. The private key stays on the user\'s machine, UCM never sees it.' },
          { label: 'Generate Mode', text: 'UCM generates a new key pair and signs the certificate. Download the private key immediately, it cannot be retrieved later.' },
        ]
      },
      {
        title: 'Certificate Fields',
        icon: FileText,
        items: [
          { label: 'Key ID', text: 'Identifier sshd logs for the holder. The CA sets it to principals@CA name, unless it lets requesters choose it.' },
          { label: 'Principals', text: 'Usernames (user cert) or hostnames (host cert) this certificate is valid for. Comma-separated.' },
          { label: 'Validity', text: 'Certificate lifetime. Choose a preset (1h, 8h, 24h, 7d, 30d, 90d, 365d) or set custom seconds. Valid from 5 minutes before issuance, for servers whose clock lags (v2.252). The CA\'s maximum TTL is the limit: a longer request is refused and the presets beyond it are not offered. Under a CA without maximum (0), Without expiry signs a certificate valid until revoked, which only the KRL deployed on the servers withdraws.' },
          { label: 'Extensions', text: 'SSH extensions like permit-pty, permit-agent-forwarding. Only applicable to user certificates.' },
          { label: 'Critical Options', text: 'User certificates only: force-command, source-address (addresses or CIDR networks, comma-separated) and verify-required, plus vendor options named name@domain. Host certificates carry none, and any other option is refused (v2.252).' },
        ]
      },
      {
        title: 'Certificate Types',
        icon: Users,
        items: [
          { label: 'User Certificate', text: 'Authenticates a user to a server. The server must trust the signing CA via TrustedUserCAKeys.' },
          { label: 'Host Certificate', text: 'Authenticates a server to clients. Clients trust the CA via @cert-authority in known_hosts.' },
        ]
      },
      {
        title: 'Management',
        icon: ArrowClockwise,
        items: [
          { label: 'Revoke', text: 'Add a certificate to the CA\'s Key Revocation List (KRL). Servers must be configured to check the KRL. A revoked certificate stays in the KRL and cannot be deleted until it expires (v2.252).' },
          { label: 'Download', text: 'Download the certificate, public key, or private key (generate mode only).' },
        ]
      },
    ],
    tips: [
      'Use short-lived certificates (8h-24h) for user access to minimize the impact of key compromise.',
      'Sign mode is preferred: the user\'s private key never leaves their machine.',
      'Where a CA lets requesters set the key ID, keep it descriptive (e.g. "jdoe-prod-2025") for easy log auditing.',
      'For host certificates, the principal must match the hostname clients use to connect.',
    ],
    warnings: [
      'In generate mode, download the private key immediately: it is not stored and cannot be recovered.',
      'Revoking a certificate only works if servers are configured to check the CA\'s KRL file.',
    ],
    related: ['SSH CAs', 'Audit Logs']
  },

  // ===== SSH HOSTS =====
  sshHosts: {
    title: 'SSH Hosts',
    subtitle: 'Enroll servers and renew their host certificates',
    overview: 'The SSH agent installed on a server keeps sshd in step with UCM: it pulls the KRL of a user CA and, with a single-use enrollment token, gets a host certificate of the server\'s own key, which it then renews by itself. This page lists the enrolled servers and the enrollment tokens.',
    sections: [
      {
        title: 'Enrollment',
        icon: Key,
        items: [
          { label: 'Token', text: 'Create a token for a host CA and the host names of the server. It is shown once, works once and expires after the lifetime chosen, one hour by default.' },
          { label: 'Command', text: 'Run the command shown with the token, as root, on the server: the agent sends the server\'s public host key and installs the host certificate it gets back as HostCertificate.' },
          { label: 'Names', text: 'The server may ask for some of the names of the token; a name the token does not list is refused.' },
        ]
      },
      {
        title: 'Renewal',
        icon: ArrowClockwise,
        items: [
          { label: 'When', text: 'Once a certificate has 30 % of its lifetime left (set per token), the agent asks UCM for a challenge at its next sync, every 15 minutes.' },
          { label: 'Proof', text: 'The agent signs the challenge with the host key the certificate certifies. UCM keeps no secret of the host: the key is the proof.' },
          { label: 'Pause and revoke', text: 'Pause renewal stops the renewals until they are resumed. Revoke host revokes its certificate, which the KRL then lists, and ends its renewals for good.' },
        ]
      },
      {
        title: 'States',
        icon: ListChecks,
        items: [
          { label: 'Valid, expired, revoked', text: 'The state of the certificate the host presents now.' },
          { label: 'Last KRL pull', text: 'When the agent of the server last downloaded a KRL, as the agent reports it. Not reported when the server follows no KRL.' },
        ]
      },
    ],
    tips: [
      'Give host certificates a validity of weeks or months: the agent renews them, and revoking a host stops it at once.',
      'Create one token per server, with the lifetime it needs to be run there.',
    ],
    warnings: [
      'A token is shown once: UCM keeps only its fingerprint.',
      'Removing the agent from a server does not revoke the host: revoke it here.',
    ],
    related: ['SSH CAs', 'SSH Certificates', 'Audit Logs']
  },
}

export default helpContent
