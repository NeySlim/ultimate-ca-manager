# UCM Advanced Features

All features are included in UCM as core functionality. There is no separate "Pro" or "Community" edition: everything ships in a single unified codebase under `api/v2/`.

## Features Overview

| Feature | Status | Backend Module |
|---------|--------|----------------|
| Certificate Management | Stable | `api/v2/certificates/` |
| Multiple CAs | Stable | `api/v2/cas/`, `api/v2/cas.py` |
| Smart Import | Stable | `api/v2/smart_import.py`, `services/smart_import/` |
| ACME Server | Stable | `api/acme/`, `api/v2/acme/` |
| ACME Client | Stable | `api/v2/acme_client/` |
| ACME Device Attestation | Stable | `api/v2/acme/devices.py`, `services/acme/devices/` |
| SCEP Protocol (with RA) | Stable | `api/scep_protocol.py`, `api/v2/scep.py`, `services/scep/` |
| EST Protocol | Stable | `api/est_protocol.py`, `api/v2/est.py` |
| Windows Enrollment (CEP/CES) | Stable | `api/xcep_protocol.py`, `api/wstep_protocol.py`, `api/v2/windows_profiles.py` |
| CRL and OCSP | Stable | `api/cdp_routes.py`, `api/ocsp_routes.py`, `api/v2/crl.py`, `services/crl_service.py`, `services/ocsp_service.py` |
| Time Stamping Authority (TSA) | Stable | `api/tsa_protocol.py`, `api/v2/tsa.py`, `services/tsa_service.py` |
| SSH CA | Stable | `api/v2/ssh/`, `api/v2/ssh_cas.py`, `api/v2/ssh_certificates.py`, `api/v2/ssh_hosts.py` |
| User Groups | Stable | `api/v2/groups.py` |
| Custom RBAC Roles | Stable | `api/v2/rbac.py` |
| SSO (LDAP/OAuth2/SAML) | Stable | `api/v2/sso/` |
| HSM Integration | Stable | `api/v2/hsm.py`, `services/hsm/` |
| mTLS Authentication | Stable | `api/v2/mtls.py`, `services/mtls_auth_service.py` |
| WebAuthn/FIDO2 | Stable | `api/v2/webauthn.py` |
| TOTP 2FA | Stable | `api/v2/account/twofa.py` |
| Certificate Policies and Approvals | Stable | `api/v2/policies.py`, `services/policy_service.py`, `services/approval_gate.py` |
| Key Recovery | Stable | `api/v2/key_recovery.py` |
| Webhooks | Stable | `api/v2/webhooks.py` |
| Trust Store | Stable | `api/v2/truststore.py`, `services/trust_store.py` |
| Advanced Audit Logs | Stable | `api/v2/audit.py`, `services/audit_service.py` |
| Reports & Analytics | Stable | `api/v2/reports.py`, `services/report_service.py` |
| Updates (ucm-watcher) | Stable | `api/v2/system/updates.py`, `services/updates.py` |
| Microsoft AD CS | Stable | `api/v2/msca.py`, `services/msca/` |
| High Availability | Stable | `utils/ha.py`, `services/cluster_commands.py`, `services/scheduler_leader.py` ([HA](HA.md)) |
| FIPS Mode | Stable | `fips_mode.py`, `services/fips_preflight.py` |
| CA/Browser Forum Mode | Stable | `services/cabf/` |
| Certificate Discovery | Stable | `api/v2/discovery.py`, `services/discovery_service.py` |
| Backups | Stable | `api/v2/system/backup.py`, `services/backup_service.py`, `services/backup/` |

Paths are relative to `backend/`. No feature is marked **Experimental**, and the UI shows no such badge.

---

## User Groups

Organize users into groups with shared permissions.

### Features
- Create unlimited groups
- Assign multiple users per group
- Define group-level permissions
- Role inheritance from group membership

### Default Groups
- **Certificate Operators** - Manage certificates and CSRs
- **Auditors** - Read-only access to audit logs, certificates and CAs

A group never grants the admin role, so there is no Administrators group.

### API Endpoints
```
GET /api/v2/groups - List groups
POST /api/v2/groups - Create group
GET /api/v2/groups/:id - Get group details
PUT /api/v2/groups/:id - Update group
DELETE /api/v2/groups/:id - Delete group
POST /api/v2/groups/:id/members - Add member
DELETE /api/v2/groups/:id/members/:uid - Remove member
```

---

## Custom RBAC Roles

Define granular permissions beyond the built-in roles.

### Features
- Create custom roles with specific permissions
- Inherit from another custom role, or from the built-in Operator, Auditor or Viewer
- Granular permission control per resource type
- Role hierarchy with permission inheritance
- Certificate, CSR, CA, private key, approval and key recovery permissions limited to chosen CAs, for roles and groups ([Access Control](RBAC.md))

### Permission Categories
- Certificates: read, write, delete
- CAs: read, write, delete
- CSRs: read, write, delete
- Private keys: read
- Users: read
- Settings: read, write, delete
- Audit: read, export
- HSM: read, delete

Permissions that only an administrator may hold (for example writing users, any SSO permission, or writing HSM providers) cannot be granted to a custom role; `GET /api/v2/rbac/permissions` lists the ones that can.

### API Endpoints
```
GET /api/v2/rbac/roles - List custom roles
POST /api/v2/rbac/roles - Create role
GET /api/v2/rbac/roles/:id - Get role details
PUT /api/v2/rbac/roles/:id - Update role
DELETE /api/v2/rbac/roles/:id - Delete role
GET /api/v2/rbac/permissions - List all permissions
```

---

## SSO Integration

Single Sign-On with enterprise identity providers.

### Supported Providers
- **LDAP/Active Directory** - Bind authentication with group sync
- **OAuth2/OIDC** - OpenID Connect with major providers
- **SAML 2.0** - Enterprise SAML federation

### Features
- Auto-create users on first SSO login
- Auto-update user info on each login
- Map SSO groups to UCM roles
- One provider of each type (LDAP, OAuth2/OIDC, SAML), all usable at the same time
- Connection testing before enabling

### LDAP Configuration
```json
{
  "provider_type": "ldap",
  "ldap_server": "ldap.example.com",
  "ldap_port": 389,
  "ldap_use_ssl": true,
  "ldap_base_dn": "dc=example,dc=com",
  "ldap_bind_dn": "cn=admin,dc=example,dc=com",
  "ldap_user_filter": "(uid={username})"
}
```

### OAuth2 Configuration
```json
{
  "provider_type": "oauth2",
  "oauth2_client_id": "ucm-client",
  "oauth2_auth_url": "https://idp.example.com/oauth/authorize",
  "oauth2_token_url": "https://idp.example.com/oauth/token",
  "oauth2_userinfo_url": "https://idp.example.com/oauth/userinfo",
  "oauth2_scopes": ["openid", "profile", "email"]
}
```

### API Endpoints
```
GET /api/v2/sso/providers - List providers
POST /api/v2/sso/providers - Create provider
PUT /api/v2/sso/providers/:id - Update provider
DELETE /api/v2/sso/providers/:id - Delete provider
POST /api/v2/sso/providers/:id/test - Test connection
POST /api/v2/sso/providers/:id/toggle - Enable/disable
GET /api/v2/sso/available - Public: available providers for login
```

---

## HSM Integration

Hardware Security Module support for secure key storage.

### Supported HSM Types
- **PKCS#11** - Local HSMs (SafeNet, Thales, SoftHSM)
- **AWS CloudHSM** - AWS managed HSM clusters
- **Azure Key Vault** - Azure managed key storage
- **Google Cloud KMS** - Google Cloud key management
- **OpenBao** - OpenBao Transit secrets engine

### Features
- Store CA private keys in HSM
- Generate keys directly in HSM
- Key usage tracking and audit
- Connection health monitoring
- Multiple HSM providers

### PKCS#11 Configuration
```json
{
  "name": "UCM Token",
  "type": "pkcs11",
  "config": {
    "module_path": "/usr/lib/softhsm/libsofthsm2.so",
    "token_label": "UCM Token",
    "user_pin": "...",
    "slot_index": 0
  }
}
```

### Key Types
- RSA (2048, 3072, 4096 bit)
- ECDSA (P-256, P-384, P-521)
- ECDSA Brainpool (P-256, P-384, P-512)
- ML-DSA (44, 65, 87)
- AES (128, 256 bit) for encryption

### API Endpoints
```
GET /api/v2/hsm/providers - List HSM providers
POST /api/v2/hsm/providers - Create provider
PUT /api/v2/hsm/providers/:id - Update provider
DELETE /api/v2/hsm/providers/:id - Delete provider
POST /api/v2/hsm/providers/:id/test - Test connection
GET /api/v2/hsm/keys - List all keys
POST /api/v2/hsm/providers/:id/keys - Generate key
DELETE /api/v2/hsm/keys/:id - Destroy key
```

---

## Support

- Documentation: https://github.com/NeySlim/ultimate-ca-manager/wiki
- Discussions: https://github.com/NeySlim/ultimate-ca-manager/discussions
- Issues: https://github.com/NeySlim/ultimate-ca-manager/issues
