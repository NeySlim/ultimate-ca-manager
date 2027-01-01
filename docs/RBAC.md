# Access Control: Roles, Groups and CA Scope

What an account may do in UCM comes from three sources, added together: its built-in role, its custom role (optional) and the groups it belongs to. A custom role and a group can also limit the certificate permissions they give to chosen CAs. Roles are edited under **Administration > Users and roles > Roles**, accounts and groups under the **Users** and **Groups** tabs of the same page (administrators).

## Built-in roles

Every account has one built-in role. The built-in roles cannot be modified or deleted.

| Role | Permissions |
|------|-------------|
| **Admin** | Every permission |
| **Operator** | Manages certificates, CAs, CSRs, ACME and SSH; templates and groups read-only; no access to users or access control |
| **Auditor** | Read-only access to operational data, the audit log included; also `read:apikeys` and `write:apikeys`, so its API keys can manage the account's other keys |
| **Viewer** | Read-only access to certificates, user certificates, CAs, CSRs, templates, the trust store, SSH CAs and SSH certificates; also `read:apikeys` and `write:apikeys`, so its API keys can manage the account's other keys |
| **No access** | No permission at all: the account holds what its custom role and its groups give, nothing more |

**No access** (`none` in the API) exists for accounts whose reading must be limited: every other built-in role reads the certificates and CAs of every CA, and a permission granted on every CA by one source is never narrowed by another. It is offered wherever a built-in role is chosen: the account form, the CSV import of accounts, and the role mapping and default role of an SSO provider. The account form warns when **No access** is chosen without a custom role, and an account's profile warns an administrator when nothing grants it a permission: such an account can sign in and do nothing.

## Custom roles

A custom role adds permissions to the built-in role of the accounts that hold it. **Create Role** under **Administration > Users and roles > Roles** gives it a name, a description and, optionally, a role it inherits from; open it, then grant its permissions in its **Permissions** section, one box per resource and action, and **Save Changes**. A custom role cannot grant what is kept for administrators (full access, wildcards, account and system administration among others): a stored permission it cannot grant is shown as ignored.

A role that inherits from another holds what that one gives as well, each with its own CA scope: inheriting a role limited to some CAs gives its permissions on those CAs, not on more.

The parent is a custom role, or the built-in **Operator**, **Auditor** or **Viewer**. The permissions of a built-in parent are read from the running version of UCM: when an update changes what Operator grants, the roles under it follow. What a custom role cannot grant is never inherited either. **Admin** and **No access** cannot be a parent. The audit log records the parent of a role when it is created and at each change.

## Groups

A group grants a set of permissions to every member, on top of their own roles. Create it with **Create Group** on the **Groups** tab of the users page, tick its permissions in the same grid, and add members. A group grants the permissions of the built-in roles other than administration, `read:apikeys` and `write:apikeys` included; it cannot grant `delete:certificates` or `read:private_keys`.

## Code signing

`read:code_signing` (held by **Auditor**) reads the profiles and the journal. `write:code_signing` is kept for administrators. `sign:code_signing` is not enough to sign: only an [API key bound to a profile](ADMIN_GUIDE.md#code-signing) does. They are global: none can be limited to some CAs.

## How the sources add up

An account holds the union of what its built-in role, each role of its custom role's chain and each of its groups give. There is no deny rule: adding a group or a role never takes a permission away, and the most permissive grant wins. A permission granted on every CA by any source is held on every CA; otherwise it is held on the union of the CAs of the sources that limit it. Changes apply from the account's next request, API keys included.

The **Permissions** tab of an account shows what authorization applies to it, all sources together.

## Limiting permissions to some CAs

### What can be limited

| Permission | Limited to the CA of |
|------------|----------------------|
| `read:certificates`, `write:certificates`, `delete:certificates` | the certificate (its issuing CA in UCM) |
| `read:private_keys` | the certificate whose key is exported or reused |
| `read:csrs`, `write:csrs`, `delete:csrs` | the signed request's CA; a pending request has no CA yet (see below) |
| `read:cas` | the CA itself: a CA outside the scope is in no list, count or search; `write:cas` includes `read:cas` on every CA, so a limit beside it is stored as held on every CA |
| `read:approvals`, `write:approvals` | the CA the request would issue from or revoke under |
| `read:key_recovery`, `write:key_recovery` | the certificate whose key is asked for |

Any other permission stays global, even on a role that limits some: CA administration (`write:cas`, `delete:cas`, CRLs, OCSP), templates, policies, the audit log, protocols, SSH and settings. A limited account therefore creates and changes no CA. `write:cas` includes `read:cas` on every CA: a role or an API key holding `write:cas` reads every CA, whatever `read:cas` it is given. A role or group saved with `write:cas` and `read:cas` limited to some CAs stores `read:cas` as held on every CA, and its editor shows the `read:cas` box checked, disabled and marked as included in `write:cas`. The session, the account's **Permissions** tab and `GET /api/v2/rbac/effective-permissions/{id}` list `read:cas` among the permissions held on every CA.

### Setting a scope on a role

1. Open the custom role under **Administration > Users and roles > Roles**, section **Permissions**.
2. Tick the permission. A permission that can be limited has a **CAs** button beside its box: press it to limit the permission to the CAs of the role (its title reads **Selected CAs**; unpressed, **All CAs**).
3. Open the **Scope: CA** section and tick the CAs. They are listed by hierarchy, each root followed by the CAs under it. **Add its child CAs** ticks every CA that exists under one.
4. **Save Changes**.

Once a role limits a permission, the permissions without **CAs** pressed are noted as applying to all CAs. A role that limits permissions without any CA ticked grants none of them; the section warns about it.

A group is set the same way in its form (**Create Group**, or editing it): a **CAs** button beside each permission that can be limited, then a **Scope: CA** field listing the CAs. A group's details show its scope in their **Scope: CA** section, and its **Permissions** tab marks the limited permissions with **CAs**.

An account's **Permissions** tab marks with **CAs** each permission it holds on some CAs only, and its **Scope: CA** section names those CAs, per permission.

### Child CAs

The list of CAs is flat: a CA does not cover the CAs under it, and a CA created later enters no scope until an administrator adds it. **Add its child CAs** adds the child CAs that exist when it is pressed.

### Example: managing the certificates of one CA

1. Create a custom role. Grant `read:cas`, `read:certificates`, `write:certificates` and `delete:certificates`, and press **CAs** on each.
2. In **Scope: CA**, tick the issuing CA. **Save Changes**.
3. Give the account the built-in role **No access** and this custom role.

The account lists, opens, issues, imports, renews, revokes, exports and deletes the certificates of that CA, and sees none other. Without `read:cas`, the account still issues and imports (and signs CSRs, with `read:csrs` and `write:csrs` on that CA) on the CAs of its `write:certificates` scope: the issuance and signing choosers list them by name, and only the CA pages need `read:cas`. The **Import** button of the Certificates, CSRs, CAs and Trust Store pages opens Smart Import, which needs `read:certificates` and `write:certificates` on every CA: a limited account does not see it. It imports a certificate through `POST /api/v2/certificates/import`, checked against its CA, and a CSR through `POST /api/v2/csrs/upload` or `POST /api/v2/csrs/import`, which its `write:csrs` on some CAs allows; the request waits among its own pending requests.

### What a limited account sees

- **Lists, searches and counts** hold only what the scope reaches: the certificate and CA lists, the CA filter, the global search, the counts of the CA list and of templates, the overview figures and cards, the reports and the exports. A total counts the rows shown.
- **A certificate, request or CA outside the scope** answers as one that does not exist (`404`). A link to one, opened in the console, says *Item #N no longer exists.*
- **An action the scope does not cover** on an object the account can read is refused with `403` `Insufficient permissions for this CA`. The console offers the actions of each certificate according to its own CA.
- **Bulk operations** fail an id outside the scope with `Not found`, as an id that does not exist, and carry out the others.
- **Issuing and signing** offer only the CAs where the account holds `write:certificates`, read or not through `read:cas`. A CA covered by neither answers as one that does not exist (`404`).
- **Importing** a certificate is refused with `400` `The certificate was not issued by a CA in your scope` when its issuer is not a CA of the scope, a CA UCM does not hold included.
- **A hybrid pair (RFC 9763)** across two CAs: revoking a member with the other or lifting their hold together, renewing a member (a pair renews as one) and the hybrid bundle export need the scope on both members, else `403` `The related certificate is outside your scope` and nothing is done. Unticking **Also revoke the linked certificate** revokes the member alone.
- **Pending CSRs** have no CA yet: a limited holder of `read:csrs` sees the pending requests it created itself and the signed requests of its CAs.
- **Approvals** list and decide only the requests of the account's CAs. A request that names no CA is for holders on every CA. A request to issue, sign, renew or revoke whose requester has lost `write:certificates` on its CA meanwhile is closed as rejected at the next vote, with the reason. Approvers are notified only of the requests of their CAs.
- **Key recovery** requests and recoveries follow the CA of the certificate.
- **Live updates** reach the account for the certificates and CAs of its scope only.
- **Reports** that list or count certificates also require `read:certificates` and hold only the certificates and CAs the account reads.
- **The overview** counts only what each permission reaches; a figure governed by a permission the account lacks reads 0.

### Certificates without a CA of UCM

A certificate whose issuer is not a CA held in UCM (imported from an unknown issuer, issued by a Microsoft CA, obtained by the ACME client from an outside CA), or whose CA record is gone, is seen and managed only by holders on every CA. For the same reason certificate discovery, the Microsoft CA connections, the OPNsense import, the smart import and the TSA signer certificate refuse a limited account (`403`).

### API keys

An API key holds the CA scope of its owner, read again at each request: a permission the owner holds on some CAs only, the key holds on those CAs only, and a CA taken out of the owner's role or group is out of the key at its next call. A key has no scope of its own.

### What is not limited

- **Protocols.** ACME, SCEP, EST, Windows enrollment (XCEP and WSTEP), OCSP, CRL, AIA and TSA do not sign in a UCM account: no account scope applies to them. Their own settings (profiles, challenge passwords, ACME domains) say which CAs they use.
- **The audit log.** `read:audit` is global: a limited account that holds it reads the audit entries of every CA.
- **Scheduled reports and notification e-mails** are settings of the instance, sent to the addresses they name.

### CAs deleted, backups and upgrades

- Deleting a CA removes it from every scope, with an audit entry on each role and group concerned. A role whose limited permissions no longer name any CA grants none of them; it never becomes global.
- A backup carries the scopes by CA. Restored on an instance where a CA is missing, the scope loses that CA, never gains one. A merging restore gives each role and group of the archive the archive's limited permissions and CAs, in place of those it held here.
- Going back to 3.4, or a 3.4 node during a rolling update, ignores the limited permissions: such an account holds less there, never more. See [UPGRADE.md](../UPGRADE.md).

The API of roles, groups and effective permissions is in the [API reference](API_REFERENCE.md#roles--permissions-rbac).
