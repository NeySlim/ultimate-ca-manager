# UCM Admin Guide

Administration and configuration guide for Ultimate Certificate Manager.

---

## Configuration Overview

UCM stores data in:
- **Database** -- `/opt/ucm/data/ucm.db` (SQLite, default) or PostgreSQL via `DATABASE_URL`
- **Data Directory** -- `/opt/ucm/data/` (certificates, keys, backups)
- **Config** -- `/etc/ucm/ucm.env` (DEB/RPM) or environment variables (Docker)
- **Logs** -- `/var/log/ucm/` (DEB/RPM), or stdout plus `/opt/ucm/data/ucm.log` (Docker)

---

## Server Configuration

### Environment Variables

Native installs (DEB/RPM) read `/etc/ucm/ucm.env`; the Docker image reads the `UCM_*` names and writes that file itself.

| ucm.env (DEB/RPM) | Docker | Default | Description |
|-------------------|--------|---------|-------------|
| `SECRET_KEY` | `UCM_SECRET_KEY` | (generated) | Session signing key (signs the CSRF tokens). Once rotated with encryption enabled, the key stored in the database signs and this value is only the fallback; see [Session key rotation](#session-key-rotation) |
| `HOST` | `HOST` | `0.0.0.0` | Listen address for HTTPS and the HTTP protocol port; `::` = IPv6 + IPv4 (dual-stack) |
| `HTTPS_PORT` | `UCM_HTTPS_PORT` | `8443` | HTTPS port |
| `UCM_WORKER_TIMEOUT` | `UCM_WORKER_TIMEOUT` | `120` | Seconds a web request may run before gunicorn restarts the worker, from 30 to 3600; a value outside these bounds or not a whole number stops UCM at startup with a message naming the variable and exit code 78, which the systemd unit does not restart. Manual backups and the audit chain verification run in the background and do not need it raised |
| `DATA_DIR` | (fixed) | `/opt/ucm/data` | Data storage |
| `UCM_CONFIG_DIR` | `UCM_CONFIG_DIR` | `/etc/ucm` | Directory holding `ucm.env` and `master.key`. Set it in the process environment (the service unit or the shell), not in `ucm.env`, which is read from it; the packages leave it unset |
| `LOG_LEVEL` | `UCM_LOG_LEVEL` | `INFO` | Logging verbosity |
| `UCM_LOG_FILE` | `UCM_LOG_FILE` | `/var/log/ucm/ucm.log` | Application log file (native installs). Falls back to `DATA_DIR/ucm.log` when it cannot be opened |
| `UCM_LOG_MAX_BYTES` | `UCM_LOG_MAX_BYTES` | `10485760` | Size at which `ucm.log` is rotated by the application (10 MB) |
| `UCM_LOG_BACKUPS` | `UCM_LOG_BACKUPS` | `5` | Generations of `ucm.log` kept |
| `HTTPS_CERT_PATH` | `UCM_HTTPS_CERT` | (auto) | Server certificate: a file path natively, the PEM itself in Docker. With a wrong pair UCM has no HTTPS: the log says `ERROR: HTTPS:` with the files and the reason |
| `HTTPS_KEY_PATH` | `UCM_HTTPS_KEY` | (auto) | Server private key: a file path natively, the PEM itself in Docker |
| `DATABASE_URL` | `DATABASE_URL` | (unset → SQLite) | SQLAlchemy URL. Set to `postgresql://user:pass@host:5432/dbname` to use PostgreSQL. When unset, UCM uses SQLite at `DATA_DIR/ucm.db`. |
| `UCM_ADMIN_ALLOWED_NETWORKS` | `UCM_ADMIN_ALLOWED_NETWORKS` | (unset) | Comma-separated IP addresses or CIDR networks allowed to reach the web interface and the management API. When set, it wins over the setting in Settings > Security, which becomes read-only. See [Admin access allowlist](#admin-access-allowlist) |
| `UCM_ADMIN_ALLOWLIST_DISABLE` | `UCM_ADMIN_ALLOWLIST_DISABLE` | (unset) | `1` turns the admin access allowlist off (recovery after a lock-out); a warning is logged at startup |
| `UCM_HA` | `UCM_HA` | (unset) | `1` enables HA mode: settings and restarts propagate to every node and operations that only change the local host are refused (see [HA.md](HA.md)). Requires PostgreSQL, `SECRET_KEY`, `KEY_ENCRYPTION_KEY` and `UCM_DB_ENCRYPTION_KEY`, identical on every node (the native packages generate a random key per node); the node exits at startup when one is missing (the Docker image also refuses to generate `UCM_SECRET_KEY`) |
| `UCM_DB_ENCRYPTION_KEY` | `UCM_DB_ENCRYPTION_KEY` | (unset) | Fernet key of the integration secrets (DNS, LDAP, SMTP, SSO, webhook, ACME EAB and TSIG, Microsoft CA and HSM credentials) and of the authenticator app secrets. Unset: a key derived from the machine identifier, with a warning; required in HA, where every node needs the same one. To set it on an instance that already holds secrets, re-encrypt them with `python -m scripts.rewrap_db_key` (see [HA.md](HA.md#re-encrypting-the-integration-secrets)). Back it up with the KEK |
| `UCM_REQUIRE_DB_ENCRYPTION_KEY` | `UCM_REQUIRE_DB_ENCRYPTION_KEY` | (unset) | `true` refuses to start without a usable `UCM_DB_ENCRYPTION_KEY` |
| `INITIAL_ADMIN_PASSWORD_FILE` | `UCM_INITIAL_ADMIN_PASSWORD_FILE` (or `INITIAL_ADMIN_PASSWORD_FILE`) | (unset) | File holding the first administrator's password (a secret), read at the first start only. See [Initial administrator password](#initial-administrator-password) |
| `INITIAL_ADMIN_PASSWORD` | `UCM_INITIAL_ADMIN_PASSWORD` (or `INITIAL_ADMIN_PASSWORD`) | (unset: generated) | The first administrator's password, read at the first start only. No default |
| `INITIAL_ADMIN_PASSWORD_FORCE_CHANGE` | `INITIAL_ADMIN_PASSWORD_FORCE_CHANGE` | (unset) | `1`: the provided password was drawn by a deployment tool, nobody chose it; it must be changed at first login. The Helm chart sets it for the value it generates |
| `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_EMAIL` | `UCM_INITIAL_ADMIN_USERNAME` / `UCM_INITIAL_ADMIN_EMAIL` | `admin` / `admin@localhost` | Identity of the first administrator |
| `UCM_NODE_ID` | `UCM_NODE_ID` | hostname | Node name reported as `node_id` by `/health` and `/health/ready`; in HA mode it must differ on every node (a node whose identifier a live node uses refuses to start) |
| `BACKUP_MAX_UPLOAD_MB` | `BACKUP_MAX_UPLOAD_MB` | `512` | Largest archive written before 3.0 (format v1 to v3) a restore accepts and reads, in MB; its decompressed content may be four times that. Archives written since 3.0 (v4) are read in chunks and not bound by it. Every other request keeps the 50 MB limit |
| `BACKUP_MAX_ARCHIVE_MB` | `BACKUP_MAX_ARCHIVE_MB` | `0` | Largest v4 archive a restore accepts, in MB; `0` accepts any size |
| (not read) | `UCM_ACCEPT_MAJOR_UPGRADE` | (unset) | Docker image only: `3` lets it upgrade a database last started by 2.254; unset or any other value, it stops on such a database without writing anything. The Helm chart sets it. The packages ignore it. See [UPGRADE.md](../UPGRADE.md#upgrading-to-v30) |

### Systemd Service

```bash
# Check status
sudo systemctl status ucm

# Restart service
sudo systemctl restart ucm

# View logs
sudo journalctl -u ucm -f

# Enable on boot
sudo systemctl enable ucm
```

The service runs as user `ucm` with restricted permissions (NoNewPrivileges, ProtectSystem=strict).

### Log Rotation

The gunicorn access and error logs are rotated by logrotate, from a file the
Debian package and the RPM install:
- Location: `/etc/logrotate.d/ucm`
- Rotation: Daily, 14 copies kept
- Compression: gzip

The application log, `ucm.log`, is rotated by the application itself, ten
megabytes over five generations, on every kind of install. `UCM_LOG_MAX_BYTES`
and `UCM_LOG_BACKUPS` change those two numbers.

A container keeps writing everything to standard output, so `docker logs` is
unchanged, and also writes the same lines to `/opt/ucm/data/ucm.log` inside the
data volume. That file is what **System Logs** and the diagnostic bundle read
back, and it is why log history now survives the container.

See [LOG_ROTATION.md](LOG_ROTATION.md) for details.

---

## Security Configuration

### HTTPS Certificate

UCM auto-generates a self-signed certificate on first run.

**Replace with trusted certificate:**

1. Go to **Settings** > **HTTPS**
2. Select certificate from your CA
3. Click **Apply Selected Certificate**

Once a certificate is chosen, UCM compares the names of its subject alternative name with the names this interface is reached by: the address in the browser, the Base URL, `UCM_FQDN` (Docker) and `FQDN` (DEB and RPM packages). When one is not covered, a notice under the selector names it and **Apply Selected Certificate** asks a second confirmation, **Apply anyway**, which says when HSTS is on that browsers will refuse the connection with no option to continue. The check warns and never refuses (a certificate served behind a reverse proxy is not checked: the browser sees the proxy's certificate); the audit entry of the apply lists the names not covered. The apply offered after a certificate import makes the same check.

The TLS listener reloads at once, without stopping the service (HA: a rolling restart): the gunicorn master replaces its workers, which load the new files. A renewal of the applied certificate does the same. The page shows *Renewed, not served yet* while the listener still presents another certificate than the one on disk; the service log says why a reload failed.

**Or via files:**
```bash
sudo cp /path/to/cert.pem /opt/ucm/data/https_cert.pem
sudo cp /path/to/key.pem /opt/ucm/data/https_key.pem
sudo chown ucm:ucm /opt/ucm/data/https_*.pem
sudo systemctl reload ucm
```

### Session Security

| Setting | Where | Default | Description |
|---------|-------|---------|-------------|
| Sign-out after inactivity | **Settings** > **Security** | 480 minutes (8 hours) | Signs a session out after this idle time |
| Maximum session duration | **Settings** > **Security** | 24 hours | Maximum lifetime of a session, whatever the activity |
| Enforce Two-Factor Authentication | **Settings** > **Security** | Off | Requires every user to enable 2FA |

There is no per-user session limit.

A sign-in begun at an OIDC or SAML provider has 30 minutes to come back; after that UCM asks to start it again. So has a sign-in whose password is accepted and that waits for its second factor. Each request of the browser starts the 30 minutes again. The session of a signed-in user, locked or not, keeps the durations above. To unlock it, the second factor must follow the password within 30 minutes.

A value out of bounds is refused when it is saved, from the screen or the API ([the bounds](API_REFERENCE.md#general-settings)). One already stored, by an older version or straight into the database, never locks anybody out: UCM reads it as the default, or as the nearest accepted value, and the system log names the setting (`Setting session_timeout holds ...`).

#### Session store

On PostgreSQL without Redis, sessions are in the database (`flask_sessions` table) and shared between nodes; with `REDIS_URL` they are in Redis; otherwise they are files on disk, as below.

The database session store opens its own connection pool, so a worker process can hold up to 2x (`DB_POOL_SIZE` + `DB_MAX_OVERFLOW`) connections: size PostgreSQL `max_connections` accordingly. Without Redis, each web worker also keeps one more connection, outside both pools, listening for real-time event notifications (HA or not).

#### Session key rotation

`SECRET_KEY` signs the CSRF tokens of the web interface; the session id is a random server-side record, not signed with it. **Settings > Security > Session key** (`POST /api/v2/system/security/rotate-secrets`) rotates it:

- **Encryption enabled** (in HA, under the KEK every node holds): the new key is stored in `system_config` (`session.secret_key`), encrypted under the data key like the other secrets and rewritten by a data key rotation. Every node loads it without a restart (cluster command `reload_secret_key`; outside HA the single web worker reloads it at once). The previous key stays accepted for 24 hours, the lifetime of a CSRF token, then is dropped from the database and from every process; a second rotation is refused until then. Nobody is logged out. The key never appears in a response, the audit log or a cluster command.
- **Encryption disabled**: on a single node, unchanged, the new `SECRET_KEY` is written to `ucm.env` and the service restarts; in HA the rotation is refused (409 `ha_mode`), enable encryption first. In Docker it is refused too (409): the key is `UCM_SECRET_KEY`, or `/etc/ucm/secret.key` when that variable is not set, so change it there and recreate the container, or enable encryption to rotate it from the interface. The key is never stored in the database in the clear; a disable of encryption removes a stored key once it succeeds (a failed one keeps it) and `SECRET_KEY` signs again: pages opened before must be reloaded.

At startup the stored key is read after the master key and before the first request is served. A stored key that does not decrypt (a database restored from another installation, another master key) is ignored with a warning in the log, and the environment's `SECRET_KEY` signs; rotate again to store a new one. This fallback holds at startup only: a running node whose reload fails keeps the keys it has and tries again before its next requests. Backups never carry the stored key: a restore keeps the target's own.

In HA, `SECRET_KEY` stays required and identical on every node: it is the key every node starts with before any rotation and the fallback after one. To change it, set the same new value on every node and restart them one at a time; the stored key, if any, keeps signing.

#### Filesystem permissions (since v2.142)

When sessions are files, UCM sets its session directory to `0700` at boot. If the mode is still wider afterwards (for example on a filesystem that ignores chmod), it logs the error below and refuses to start:

```
Session directory <path> has world/group-readable perms (755). Session files contain CSRF tokens; refusing to start.
```

The directory is `/opt/ucm/data/sessions/` on DEB, RPM and Docker installs (inside the container for Docker).

DEB/RPM post-install scripts and the Docker entrypoint already set the right perms. After a manual `cp -r` or migration that lost ownership:

```bash
sudo chown -R ucm:ucm /opt/ucm/data/sessions
sudo chmod 0700 /opt/ucm/data/sessions
sudo systemctl restart ucm
```

The same recommendation applies to any directory holding TLS keys or HSM PINs (`/etc/ucm/`, `/opt/ucm/data/private/`).

#### Reverse proxy & trusted_proxies (since v2.142)

If you terminate TLS on a reverse proxy (Nginx, Traefik, HAProxy, NPM) and forward client info to UCM via headers, declare the proxy addresses or CIDR networks in the `UCM_TRUSTED_PROXIES` environment variable:

```
UCM_TRUSTED_PROXIES=10.0.0.5,192.168.10.0/24
```

This affects:

- **Audit log IP**: `X-Forwarded-For` is honoured **only** when the request comes from a trusted CIDR; otherwise the direct `remote_addr` is used. Spoofed XFF from untrusted networks is ignored.
- **mTLS / EST / SCEP**: proxy-injected `X-SSL-Client-*` headers are only accepted from trusted CIDRs. Direct deployments (UCM terminates TLS itself) are unaffected.

#### Admin access allowlist

**Settings > Security > Admin access allowlist** restricts the web interface and the management API to a list of IPv4/IPv6 addresses and CIDR networks (one per line, up to 100). An empty list restricts nothing. IPv4 and IPv6 are listed separately: `0.0.0.0/0` does not admit an IPv6 client, and `::/0` does not admit an IPv4 client.

- **Blocked from other addresses**: the web interface and its assets, the login, every `/api/v2/...` call (API keys included), the API docs and the WebSocket channel. API calls get a `403` JSON error, the interface a plain `403` page.
- **Never blocked**: the PKI protocol endpoints (ACME and the ACME proxy, SCEP including `/cgi-bin/pkiclient.exe`, EST, OCSP, CRL and AIA under `/cdp` and `/ca`, TSA, XCEP/WSTEP, the SSH setup script and KRL) and the health and metrics endpoints, so devices and probes outside the list keep working. The session check `/api/v2/auth/verify` answers `200` and says in its body whether the caller is authenticated; for a refused client it answers `"authenticated": false` when the request comes from a proxy listed in `UCM_TRUSTED_PROXIES` (loopback by default), and `403` otherwise.
- **No lock-out from the screen**: the section shows the address the server sees for you, and a list that does not include it is refused. Each change is written to the audit log; refused requests are logged as warnings, once per address every few minutes.
- **Environment variable**: `UCM_ADMIN_ALLOWED_NETWORKS=10.20.0.0/24,2001:db8:20::/64` wins over the stored list and makes the field read-only. An entry that is not a valid address or network is ignored with a warning; a variable with no valid entry admits nobody. A backup restored meanwhile keeps its list in the database without applying it: that list takes over once the variable is removed.
- **Recovery**: if you are locked out, set `UCM_ADMIN_ALLOWLIST_DISABLE=1` in `/etc/ucm/ucm.env` (or the container environment) and restart UCM, fix the list, then remove the variable and restart again. While the variable is set, the list is saved even if it does not include your own address.
- **Restore**: a backup whose list would not admit the client restoring it (or holds no valid entry) comes back with an empty list, with a warning in the log, an audit entry and a note in the restore message. A restore run outside an HTTP request always empties a non-empty list. While `UCM_ADMIN_ALLOWLIST_DISABLE=1` is set, the restored list is kept as is.

The check uses the address of the TCP peer, or the client address resolved from `X-Forwarded-For` when the request comes from a proxy listed in `UCM_TRUSTED_PROXIES` (loopback by default) with `UCM_BEHIND_PROXY=1`. It never trusts the header from anyone else.

Recommended patterns:

| Setup | What to list |
|-------|--------------|
| Management VLAN | The management subnet, e.g. `10.20.0.0/24` |
| Bastion / jump host | The bastion address only |
| VPN | The VPN client pool, e.g. `10.8.0.0/24` |
| Reverse proxy | The client networks, **and** set `UCM_BEHIND_PROXY=1` plus `UCM_TRUSTED_PROXIES` to the proxy address. Without them every request appears to come from the proxy, and listing the proxy address would admit everyone who can reach it |

**Docker and Kubernetes**: with a port published in bridge mode and no proxy in front, UCM may see the address after Docker's NAT (often the bridge gateway, such as `172.17.0.1`) rather than the real client. Check the address shown in the section before saving; use host networking, or a reverse proxy declared in `UCM_TRUSTED_PROXIES`, to keep real client addresses. On Kubernetes, behind an ingress controller, set the chart's `proxy.behindProxy` and `proxy.trustedProxies` (the controller's pod network), and pass `UCM_ADMIN_ALLOWED_NETWORKS` through `extraEnv` if you want it fixed by the deployment. The health probes are exempt, so liveness and readiness checks keep working.

This is an application-level filter: it does not replace a firewall in front of the HTTPS port.

### Private-Key Encryption (KEK and DEK)

Private keys and stored secrets are encrypted with a data-encryption key (DEK). The DEK is stored in the database (`encryption_keys`), wrapped with AES-256-GCM by the key-encryption key (KEK): `master.key` in `UCM_CONFIG_DIR`, or `KEY_ENCRYPTION_KEY`. Back up the KEK: a database copy without it is unreadable. The integration secrets and the authenticator app secrets are under another key, `UCM_DB_ENCRYPTION_KEY` (see [Environment Variables](#environment-variables)): back it up too, or a database copy restores without them and refuses every authenticator code (a backup archive carries them under its password). Settings > Security shows the KEK fingerprint (a truncated hash, never the key) and the DEK version.

- **Upgrade.** An installation encrypted before 3.0 keeps its data as it is: its key is DEK version 1, nothing is re-encrypted. The first DEK rotation or KEK change stores the DEK in the database.
- **Rotating the DEK.** Settings > Security > Rotate data key, or `POST /api/v2/system/security/rotate-encryption-key`, creates a new DEK and re-encrypts every stored value under it in batches. A short grace period follows: until every live node has loaded the new DEK (at once outside HA), then 2 minutes (every process re-reads the DEKs within 2 seconds of a change); a node that has not loaded it after 10 minutes holds the grace until it does or stops. Another rotation, or disabling encryption, waits for the end of that grace only (409 naming it, or saying that it waits for every node); Settings > Security then shows the rotation as possible. The old DEK is kept for reading only for 7 days (retention), so a value a long transaction (restore, bulk import, background job) encrypted under it and commits late stays readable. Several old DEKs can be kept at once: two rotations within a week leave three readable DEKs, listed with their deletion date. A daily sweep (scheduled task `dek_sweep`, the leader in HA) rewrites under the current DEK every value still under an old one; past its retention an old DEK is dropped (task `dek_retire`, every minute) under the key-state lock once a sweep finds no value under it, otherwise it is kept one more day. The KEK does not change. If the rotation is interrupted, both DEKs stay in the database and every value stays readable; it finishes at the next start (outside HA) or when you run it again. A value that no DEK opens stops the rotation (409) with the old DEK kept.
- **HA.** Enabling, disabling and rotating work from any node: the other nodes reload the DEKs within seconds (cluster command `reload_encryption`). A rotation re-encrypts only once every live node has loaded the new DEK; otherwise it answers 202 and you run it again. Every node publishes its KEK fingerprint in `cluster_nodes`, also while in safe mode; a node whose fingerprint differs from a live peer's refuses to start and names that peer, unless the database names its KEK and not the peer's. Enabling encryption is refused (409, naming the node) while a live node holds another KEK, and a node that found its KEK is not the cluster's stays in safe mode until it restarts.
- **Disabling** decrypts every value; the DEKs are then kept for reading only through the same 7-day retention, so a value a process encrypted before it saw the disable stays readable, and the daily sweep decrypts it (rewriting its plaintext `.key` mirror). Enabling again waits only for the short grace (409 naming its end, or saying that it waits for every node); enabled during the retention, encryption starts under a new DEK and the kept DEKs go on opening late values until their date. Outside HA, the `master.key` file is removed in the step that drops the last kept DEK, after a sweep found nothing under it: it wraps those DEKs, and once they are gone no stored value is encrypted, so nothing it opened is left. While DEKs are kept, enabling with a new `master.key` is refused (409): restore the one that wraps them. A `KEY_ENCRYPTION_KEY` (or the `master.key` of HA nodes) stays configured but unused until encryption is enabled again.
- **Backups** never carry `encryption_keys`: an archive holds the private keys in the clear under the backup password, and the target encrypts them under its own DEK. An archive taken during a retention, including a value still under an old DEK, restores without that DEK.

#### Changing the KEK by hand

The KEK never changes from the interface. To replace it:

1. Back up the database and the current `master.key` (or `KEY_ENCRYPTION_KEY`).
2. Stop UCM (every node in HA).
3. Move the current key to `master.key.previous` beside `master.key`, or set it in `KEY_ENCRYPTION_KEY_PREVIOUS`.
4. Install the new key as `master.key` (0600, owned by the service user) or `KEY_ENCRYPTION_KEY`, identical on every node.
5. Start UCM (one node first in HA). It rewraps the DEKs under the new KEK, rewrites no stored value, logs and audits `encryption_kek_changed`.
6. Remove `master.key.previous` or `KEY_ENCRYPTION_KEY_PREVIOUS`, start the other nodes, and back up the new key.

The audit chain is sealed with a key derived from the KEK: after a KEK change, entries sealed before it are reported as under a retired key, attested by `audit-chain.keys`. A DEK rotation leaves every seal verifiable. If the old KEK leaked, also rotate the DEK once the change is done: until then the data stays under the old DEK. A new KEK started without the previous one puts UCM in safe mode while values are encrypted, and nothing is written. With encryption disabled, outside HA UCM stays disabled under the new KEK until you enable it again; in HA the node stays in safe mode until it has the cluster's KEK. During the 7-day retention after a disable, a new KEK started without the previous one cannot open the kept DEKs: UCM starts in safe mode, they are never dropped and encryption cannot be enabled again (409, or 503 in safe mode); follow the steps above with the previous KEK to leave that state.

### Authentication Methods

- **Password** -- Standard username/password
- **2FA TOTP** -- Time-based one-time password
- **WebAuthn** -- Hardware security keys
- **mTLS** -- Client certificate authentication

Password, TOTP 2FA and WebAuthn security keys are always available. **Settings** > **Security** turns mTLS client certificate sign-in on or off (**mTLS Authentication**) and can enforce 2FA for every user.

### mTLS Certificate Management

mTLS client certificates can be enrolled from **My Account** > **Security** > **Client Certificates (mTLS)**. Once enrolled, certificates are fully managed by UCM:

- **User Certificates** (`/user-certificates`, a tab of the Certificates page): list, export, revoke and delete all mTLS client certificates
- **Export**: Download as PEM (with key and chain) or PKCS12 (password-protected)
- **Revoke**: Revoke with reason (key compromise, superseded, etc.). Revoking a client certificate, here, in Account or as a certificate in UCM (a hold included), or removing its enrollment, closes the sessions it opened, on every node in HA, and the audit log records how many (`session_revoke`). They close too when its issuing CA or a CA above it becomes revoked or on hold: revoked in UCM or through an approved request, revoked or put on hold by its issuer's uploaded CRL, or brought into a revoked or held chain by an import, an installed renewal, a parent confirmed by hand or a chain repair.
- **RBAC**: viewers see only their own certificates; auditors, operators and admins see all of them; only operators and admins can revoke or delete

Saved mTLS settings apply without a manual restart: the TLS listener reloads (in HA, a rolling restart). The trusted CA cannot be deleted while the setting names it, mTLS on or off: to clear it, choose **None** as the trusted CA and save. With mTLS on and no trusted CA, UCM asks for no client certificate: that serves only behind a proxy that checks them. In **Required** mode the HTTPS port refuses every connection without a valid client certificate: the web interface, and the clients that present none: ACME, SCEP and EST clients, the TSA, Windows enrollment (CEP/CES with Kerberos or a password), the SSH KRL and setup scripts (`/ssh/krl`, `/ssh/setup`) and API keys. The HTTP protocol port (CRL, OCSP, AIA, and SCEP when served over plain HTTP) stays open. Required is accepted only from an account that holds an enrolled, enabled, unrevoked and unexpired certificate issued by the trusted CA or by a CA under it, no CA of that chain revoked or expired; otherwise `400`. The client must then also send the intermediate certificates of a CA under the trusted one. While mTLS is off, no client certificate signs anyone in, the forwarded `X-SSL-Client-*` headers of a trusted proxy included; turning it off signs out every session a certificate opened or unlocked, yours included. A revoked client certificate, or one whose issuer is revoked, presented on the API is logged as a warning at most once per enrollment every 15 minutes, counted per worker and per node (as debug otherwise); it is not written to the audit log.

### Single Sign-On (SSO)

Configure SSO under **Settings → Single sign-on**. UCM supports three SSO providers:

*Setup wizard.* **Configure** on a protocol without a provider opens a wizard in five steps, in the safe order: the type and a preset (Microsoft Entra ID, Google, GitHub or another OpenID Connect provider; SAML by metadata URL or by hand; Active Directory, OpenLDAP or another directory); the values to declare at the provider and to copy from it, saved as a disabled provider, then checked by *Test connection*; a trial on that saved, disabled provider; role rules taken from the groups the trial received, with the default role and account creation; then the activation. The OIDC and SAML trial is *Test sign-in* below, the whole round trip with the IdP; the LDAP trial binds the service account, then reads a named user and their groups as *Test Mapping* does, without trying that user's password. For Entra, the wizard asks for the directory (tenant) ID as a GUID; `common`, `organizations` and several tenants are set in the full form. The button of each step says what it saves, closing keeps what was saved, and **Resume setup** on a disabled provider reopens the wizard where it stood, or at its exchange step once the page was reloaded. The activation asks for a confirmation when no trial succeeded, when no role rule exists, when an LDAP provider syncs the role at each login, when an OIDC or SAML provider has its role sync or rules set after the trial (until a new trial), and when the trial shows an administrator losing that role at their next sign-in: *Sync role on each login* can take an administrator's role away, but never from the last active administrator, as the trial then says. Options the wizard does not carry (request signing, several Entra tenants, enforced 2FA, the default provider) stay in the full form, reached by *Use the full form* at the first step or by **Edit**.

**LDAP / Active Directory:**
- Server URL, bind DN, search base, user/group filters
- Group-to-role mapping (map AD groups to UCM roles)
- Test Connection on the saved provider (save it first: the test reads the stored settings)

*Where groups are read.* With `memberOf`, from the user's own entry (a base search on its DN); the group filter is not used. With `member` or `uniqueMember`, by a search for the entries whose membership attribute holds the user's DN and that match the group filter (`(objectClass=*)` when empty), under the *Group Search Base* when it is set and under that base only. Without it, the search runs under the parent of the base DN when that parent lies in a naming context the server publishes (the root DSE's `namingContexts`, or when it publishes none), else under the base DN; a search under the parent that does not succeed (for example a service account allowed to search one subtree only) is tried once more under the base DN. Groups in a branch beside the users (`ou=people` and `ou=groups`) are therefore found; on a large directory, index the membership attribute for equality (OpenLDAP `index member eq`; Active Directory indexes `member`). The groups are read whenever the provider has role mapping rules or required groups.

*Direct membership by default.* A group counts when it names the user itself: nested groups are not followed, and the Active Directory primary group (`primaryGroupID`, usually RID 513, Domain Users on an English-language domain) never appears in `memberOf`. Map the groups users are direct members of, or turn on *Nested groups and primary group*.

*Nested groups and primary group* (Active Directory only, off by default). On top of the direct groups, UCM reads the user's primary group by its SID (the domain part of the user's `objectSid` with `primaryGroupID`), wherever it lies, with a base search on the DN form `<SID=…>` ([MS-ADTS] 3.1.1.3.1.2.4). It is usually RID 513, named Domain Users on an English-language domain and otherwise on a localized one (Utilisateurs du domaine in French): a rule must use the name the directory holds. Then, in one search with the matching rule `LDAP_MATCHING_RULE_TRANSITIVE_EVAL` (`member:1.2.840.113556.1.4.1941:=`), UCM reads every group that contains the user or the primary group at any depth and matches the group filter, under the *Group Search Base*, or without it under the bases of the `member` search; this holds with `memberOf` too, so the parent groups outside that base are not seen. The primary group's own name counts only when it lies under that base and matches the group filter. Role mapping rules and required groups then apply to all of them: a rule on a parent group gives its role to the members of every group below it. The server must publish the Active Directory capability `1.2.840.113556.1.4.800` in its root DSE `supportedCapabilities`; on another directory, or when one of these searches is refused, takes more than 10 seconds or returns more than 1000 groups, the groups count as unreadable and, when role mapping rules or required groups exist, the login is refused as above, never limited to the direct groups. A limit reached under the parent of the base DN is not retried under the base DN.

*Other domains of the forest.* Groups of another domain are seen only through a Global Catalog (port 3268 or 3269), and only when the group search base contains that domain: a subtree search returns only the entries under its base (RFC 4511 §4.5.1.2). Microsoft documents universal groups as the scope whose membership is meant to be read forest-wide through the Global Catalog; do not count on the members of a global or domain local group of another domain there.

*Distribution groups.* The transitive rule follows every group, distribution groups included, whereas Windows access control does not use them (Microsoft: distribution groups are not security enabled and cannot be used as a security principal in an ACL). To keep only security groups among the groups found by that search, and for the primary group, set the group filter to `(&(objectClass=group)(groupType:1.2.840.113556.1.4.803:=2147483648))` (the `GROUP_TYPE_SECURITY_ENABLED` bit, tested with `LDAP_MATCHING_RULE_BIT_AND`). With `memberOf`, the direct groups are read without the group filter.

*Matching.* LDAP group names compare with rule keys and required groups as `cn` does (caseIgnoreMatch, RFC 4519 and RFC 4518): case and edge spaces are ignored and a run of inner spaces counts as one space; OIDC and SAML groups are compared exactly. A rule key is saved without its edge spaces, and two LDAP rule keys that compare equal are refused at save; a provider saved earlier with two such keys keeps working, both rules apply and the highest-privilege role wins.

*A failed read.* When the directory does not answer the group read with success (service account rights, timeout, referral, missing base) and the admission depends on the groups, the login is refused with "your groups could not be read from the directory", and the log and the audit say the same.

*Test Mapping* (Groups and role mapping section of a saved provider) finds the user, reads the groups and decides as the login does, without a password: it shows the access verdict with its reason, and a role only for an admitted user. It does not check the password nor the UCM account the sign-in would open (an account of the same name that this identity may not open, an account disabled in UCM, automatic creation turned off, an email that belongs to an account of another provider or left without one).

**OAuth2 (Azure AD, Google, GitHub):**
- Client ID, Client Secret, Authorization/Token/UserInfo URLs
- Callback URL: `https://your-server:8443/api/v2/sso/callback/oauth2`
- Role claim mapping from token attributes
- *Presets.* Microsoft Entra ID (single tenant) fills the URLs and the issuer `https://login.microsoftonline.com/{tenant}/v2.0`: replace `{tenant}` with the directory (tenant) ID in all three, a provider saved with `{tenant}` left in is refused. Google fills the issuer `https://accounts.google.com`. GitHub is not an OpenID Connect provider and issues no ID token: its preset turns *Verify ID token signature* off and maps `login` to the username, and the account is recognised by its numeric GitHub `id` (UCM reads the UserInfo `sub`, else `id`), never by the login or the email. Switching preset puts back the issuer and the verification setting the previous one set, unless they were changed since. Each tenant signs its tokens under its own issuer, so a multi-tenant application is set up as below.
- *Microsoft Entra multi-tenant.* Set the issuer to `https://login.microsoftonline.com/organizations/v2.0` (or `common`), the authorization and token URLs with the same authority, and list the tenant IDs (GUIDs) under *Accepted tenants* (`oauth2_tenants`). The discovery document of that authority must announce the issuer template `https://login.microsoftonline.com/{tenantid}/v2.0`, else every sign-in is refused. A token is accepted only when its `tid` is a GUID in the list, its `iss` is that template with `{tenantid}` replaced by the `tid`, and the JWKS key that signed it, when it carries an `issuer` property, names that issuer (with `{tenantid}` read as the `tid`); the audience, nonce, expiry, algorithm and `azp` checks stay. There is no wildcard: the tenant of personal Microsoft accounts (`9188040d-6c67-4c5b-b112-36a304b66dad`) is accepted only when listed. Accepted tenants require *Verify ID token signature*. An identity belongs to its tenant: its stable id is `<tid>/<sub>`, the same `sub` in two tenants is two accounts, an account bound from one tenant does not open from another, and a tenant taken off the list no longer signs in while the others do. A refusal says why in the audit entry and in *Test sign-in* (`ID token tenant <tid> is not accepted by this provider` for a tenant not listed, `ID token issuer mismatch` for an `iss` that is not the issuer of its `tid`, `JWKS key issuer does not match the ID token issuer` for a key of another tenant), and the person refused sees the usual sign-in error. An account bound before the provider accepted several tenants keeps its bare `sub`: reset its SSO identity and choose its tenant so that its next sign-in binds the tenant one. A restore refuses, before any write, an archive whose accepted tenants or role tenants do not read as tenant IDs, whose role tenants are not among its accepted tenants, or that lists accepted tenants with ID token verification off.
- *Trust in an accepted tenant.* Accepting a tenant trusts its administrators for the identity of its users: they choose their usernames and e-mails. So an account attached to the provider but not bound yet is bound by its username or e-mail only by a sign-in from the *Expected tenant* of the attachment, chosen among the accepted tenants when attaching the provider or when resetting the identity (by default the tenant of the former identity), and only while the provider still accepts it. An attachment without an expected tenant is bound by no sign-in, and an account without any attachment is never taken by name. A sign-in that may not take the account of that username or e-mail is refused as a username or e-mail conflict and creates no second account.
- *Tenants whose roles are honoured* (`oauth2_role_tenants`, among the accepted tenants, none by default). The administrators of a tenant assign the app roles and the groups of its users, so honouring a tenant's roles entrusts them with UCM roles. The role mapping reads the `roles` and `groups` claims of these tenants only. When the provider has role mapping rules, a user of another accepted tenant matches none and is refused at sign-in like a user no rule matches (`sso_unmapped`), an existing account included and its role left as it is; the audit entry and *Test sign-in* say that the role claims of its tenant are not honoured. With rules and no tenant listed here, every sign-in is refused. Without rules, every accepted tenant gets the default role: an administrator default role makes every new account of every accepted tenant an administrator.
- *ID token signature.* RS256, RS384, RS512, PS256, PS384, PS512, ES256, ES384, ES512 and EdDSA (Ed25519, Ed448) are accepted, never `none` nor HS256, HS384 or HS512. The JWKS key named by `kid` must be of the type and curve the algorithm names (RSA; P-256, P-384 or P-521; OKP), its `alg` and `use`, when present, the token's algorithm and `sig`, and an RSA key 2048 bits or more. Without a JWKS URI, the algorithm must also be in the `id_token_signing_alg_values_supported` list of the discovery document. In FIPS mode, EdDSA is accepted only when the loaded FIPS module approves it, and an RSA key must have an even size of 2048 to 16384 bits. A refused algorithm is named in the audit entry.
- Role mapping rules compare their keys with the `roles` and `groups` claims, read from the ID token of the login (same `sub` as UserInfo) and from the UserInfo response together. Microsoft Entra ID sends them only in the ID token: add the groups claim under *Token configuration* of the application registration (values are group object IDs, so the mapping keys are these IDs), or define app roles and map their values. Above about 200 groups Entra ID leaves the groups claim out: UCM logs a warning and only app roles can match, so emit only the groups assigned to the application, or app roles. With *Verify ID token signature* off, the groups of the ID token count only when the Token URL is HTTPS with TLS verification on, and the issuer and client ID are set and match the token.
- An attribute mapping row `claim → groups` makes that claim the source of the groups, in the ID token of the login and in UserInfo under the same conditions, in place of `roles` and `groups`. The name is looked up as it is first (`https://example.com/groups`), then as a dotted path through nested objects: Keycloak sends realm roles in `realm_access.roles` and client roles in `resource_access.<client id>.roles`. A claim whose value is neither a string nor a list of strings gives no group. A row of the new form (`attribute → groups`) replaces a row of the legacy form (`groups → attribute`), which is then no longer read; the screen names, under the mapping, the attributes no row reads any more. To keep reading both, replace the legacy row with a row `attribute → groups`.

**SAML 2.0:**
- IdP Metadata URL or manual XML upload
- Entity ID, ACS URL, certificate configuration
- Attribute mapping for username, email, fullname and groups; an attribute takes one row, and a second row with the same name is marked and keeps the provider from being saved until one of them is changed or removed (the same holds for the OAuth2 claim mapping)
- Groups are read from the attributes the mapping assigns to `groups`, else from `groups` and the Microsoft claim URIs (`http://schemas.microsoft.com/ws/2008/06/identity/claims/groups`, `.../claims/role`, `http://schemas.xmlsoap.org/claims/Group`). Other common names are not read until mapped: Keycloak sends roles in `Role` and groups in `member`, Shibboleth sends `urn:oid:1.3.6.1.4.1.5923.1.5.1.1` (isMemberOf), and some IdPs send `memberOf`; the buttons under the attribute mapping add such a row, which takes effect once saved. An attribute is matched by its Name only, never by its FriendlyName (SAML Core 2.0 §2.7.3.1: a FriendlyName "MUST NOT be used as a basis for formally identifying SAML attributes"), so map `urn:oid:1.3.6.1.4.1.5923.1.5.1.1`, not `isMemberOf`. A row of the new form (`attribute → groups`) replaces a row of the legacy form (`groups → attribute`), which is then no longer read; the screen names, under the mapping, the attributes no row reads any more. To keep reading both, replace the legacy row with a row `attribute → groups`.
- Responses are validated strictly: signature (SHA-256 or stronger), issuer, audience (the SP entity ID `https://your-server:8443/api/v2/sso`), Destination and Recipient (the ACS URL), validity window (five minutes of clock skew) and InResponseTo of the login started in the same browser; each assertion is accepted once. These URLs come from the admin Base URL (Settings > General), else from the `FQDN` setting, and only when neither is set from the address the request arrived with; set the Base URL, especially behind a reverse proxy, and compare them with `/api/v2/sso/saml/metadata`. Serve UCM on a host name of its own: the login is tied to the browser by a cookie, which a sibling site under the same parent domain could set. Without a Base URL or `FQDN`, a native installation uses the machine's `hostname -f`, read once at service start: restart the service after renaming the host.
- *Allow IdP-initiated login* accepts logins started from the IdP portal; such a response is checked like any other but cannot be tied to the browser. Providers that existed before this option keep it on, new providers have it off: turn it on only if users start from the IdP portal.
- *Sign authentication requests* signs each AuthnRequest with the key of the SP certificate (the HTTPS certificate or one held by UCM, RSA only); register that certificate at the IdP from the SP metadata first.
- *NameID format* is asked of the IdP in each request and published in the metadata; *persistent* gives UCM a stable identifier, a transient NameID is never used to recognise the account.

**Role mapping resolution:** when a user belongs to several groups that each match a mapping entry, the highest-privilege role wins (`admin` > `operator` > `auditor` > `viewer`); the order of the entries does not matter. This lets you map a broad access group to a low role and grant higher privileges through narrower groups. With at least one entry, a user no entry matches is refused at sign-in; without entries, new accounts get the provider's default role. On later logins the stored role is kept unless *Sync role on each login* is enabled. The sync never demotes the last active administrator: the sign-in succeeds, the admin role is kept, and each such sign-in writes a warning to the server log and a `role_change_skipped` entry to the audit log (provider, mapped role, reason `last_active_admin`). An administrator removed from the admin group at the IdP therefore stays an administrator of UCM while they are the only one: create a second administrator, and the rule applies at their next sign-in. Active does not mean able to sign in: an administrator whose password is lost, or whose provider was deleted, still counts, and this guard does not cover that case. An account attached to several providers follows the rules of the provider of each sign-in, so its role is the one the provider of its last sign-in gave.

**Diagnosing a refused sign-in:** a sign-in refused because no role mapping rule matches (`sso_unmapped` on the login page) or because the provider has neither rules nor a default role (`sso_no_default_role`) is recorded in the audit log as a `login_failure` (quick filter *Failed Logins*), and the server log has the same text as a warning. The entry gives:

- the group values UCM read, at most 20, each cut at 64 characters with "…", then "(+N more)"; or "no group value was read";
- where they were read: for OIDC the ID token, UserInfo or both and the claims read, with the reason the ID token was not used when it was not; for SAML the attributes read; for LDAP the group search base, or the `memberOf` attribute of the user entry;
- when no value was read through OIDC or SAML, the names (never the values) of the claims or attributes received that hold a list or whose name contains `group`, `role` or `member`, at most 20, with the SAML FriendlyName in parentheses: map one of them to `groups` in the attribute mapping;
- the remedy: add a role mapping rule for one of the values, or set a default role.

Nothing else of the token, the assertion or the directory entry is written, and values are escaped so that each entry stays on one line. The person refused sees only the refusal message (no rule matched, or the provider has no default role and no role mapping rule), never the group values. For LDAP, *Test Mapping* returns the same text (`diagnosis`) and source (`group_source`) without a sign-in.

**Testing a sign-in before enabling a provider:** *Test sign-in*, beside *Test connection* on a saved OIDC or SAML provider, enabled or not, opens the IdP in a new window, where you sign in with the identity to try; the window is opened without a reference to the UCM tab (`noopener`), so the IdP page cannot act on it. The IdP returns to the login's own redirect URI or ACS URL, so nothing more is registered at the IdP, and UCM runs the login's checks unchanged (state, PKCE, nonce, ID token and UserInfo subject; SAML signature, audience, Destination, validity window, InResponseTo and the one-time use of the assertion), reads the identity and the groups and decides as the login does. The provider screen then shows the identity read, the groups and where they were read, the verdict and the code the login page would show, the role a sign-in would give, and what would happen to the account (the existing account it opens, or the one it creates, and whether it binds the identity); for a refusal, the text of its audit entry and, for want of a role, the diagnosis above, with a button per received attribute name that adds a `→ groups` row to the attribute mapping, to save before testing again. With *Verify ID token signature* off, the report lists what was not verified. There is one provider per type, so no other enabled provider of the same type can take the login in its place. A return from the IdP after the test expired is still recognised as the test's for 24 hours: the window says it expired, the audit log records a failed `sso_sign_in_test` and never a login failure, while the report itself is erased at the expiry.

A test signs nobody in: no session, no account created or updated, no identity bound, no SSO session; the browser session stays the one it was, and the window only says that the test is over. Its assertion ID, like a login's, cannot be used again. The test runs on the saved provider: a form with unsaved changes says so before it starts and sends none of them. The report is read by the account that started the test only, while it holds `write:sso` (another account gets `404`, one that lost `write:sso` gets `403`). The IdP has 10 minutes to answer and the report stays 10 minutes after, then is deleted (scheduled task `sso_sign_in_test_purge`, every minute, the leader in HA); a test is used once, and a return to another browser, after its expiry or a second time is refused and recorded. Each test is recorded in the audit log as `sso_sign_in_test` (who, which provider, the verdict), never as `login_success` or `login_failure`, so the sign-in counters do not count it. A disabled provider still accepts no sign-in: only the return of a test started on it is read.

**Which account a sign-in opens:** an account is opened by the providers attached to it, each with one stable identity of its IdP (OIDC `sub`, or `id` for GitHub, SAML persistent NameID, LDAP `entryUUID` or `objectGUID`, else the DN); the same person may sign in to one account through OIDC and SAML, or through two IdPs during a migration. A sign-in through a provider opens the account attached to it with its identity; a name or email matches only an account attached to this provider that is not bound yet (or left not bound by a deleted provider for the same IdP). A sign-in never attaches its provider to an existing account by a name or email another provider sent: it is refused, with an audit entry naming the account, its state and the remedy (attach this provider to the account), when its name belongs to an account it may not open (local, attached to other providers only, bound to another identity, or left by another or unknown IdP), and when no account matches but its email belongs to an account attached to other providers only or left by another or an unknown IdP (after a restore, for instance) or, with `email_verified` false, to one attached to this provider and not bound yet. An email shared with a local account still gives the SSO identity an account of its own.

**Attaching, resetting, detaching, moving:** the account panel of **Users** lists its **Single sign-on providers**, each linked, waiting for its first sign-in, or left by a deleted provider. **Attach a provider** adds one to any account (a local one, one of other providers, one left by a deleted provider): the providers it has keep opening it, an orphan the same IdP left on it is taken back with its identity, which alone opens the account through that provider, and otherwise the next sign-in through the new provider with the account's username or email binds its identity. **Reset identity** clears the identity of one attachment whose identity changed at the IdP; the next sign-in through that provider with the account's username or verified e-mail binds the new one. **Detach** removes one provider; when the last one goes the account becomes local, and an account without a password must then set one (`409` while a local account already uses its e-mail). To move an account to another provider, attach the new one, then detach the old one. An account with a password keeps it unless **Also remove its local password** is ticked when attaching, which leaves it signing in through its providers only (the password reset by e-mail sends such an account no link, and an administrator cannot tick it for their own account); an account without one is not asked to set one while it keeps a provider. For a second person who shares an email with an existing account, create an account under the name their provider sends and attach the provider with that box ticked, so the password chosen at creation does not stay outside the IdP. Attaching, resetting and detaching close the account's sessions; its password (unless removed), API keys, security keys and mTLS certificates stay, so revoke them yourself when the account now belongs to another person.

**Deleted providers:** the attachments of a deleted provider stay as orphans that keep their identity, the other providers of each account keep opening it, and a provider created again for the same IdP takes its orphans back at sign-in: same OIDC issuer (or, when neither provider has one, the same UserInfo URL), same SAML entity ID, or same LDAP server and base DN. Otherwise, attach the provider to each account. A deleted account takes its attachments with it. A restore brings the attachments back with their accounts; one whose provider the restore cannot place becomes an orphan of an unknown IdP, and so does one whose identity already opens another account here, with a warning naming both accounts: attach a provider to such an account to let it sign in again.

**Important:** After configuring SSO, test with a non-admin account first. Keep at least one local admin account as fallback.

---

## Instance Theme

**Settings** > **Appearance** > **Instance theme** sets the theme family (Atelier, Aurore, Sunset, Métal, Verre, Encre, Phosphore) and mode (System, Dark, Light) of every account that has not chosen its own, and of the sign-in page. Give a lab or test server a theme of its own (Sunset or Phosphore, say) and it is told from production at a glance, before signing in. A user who picks a theme or a mode in the account menu keeps it; **Instance theme** in that list follows the default again.

Changing it needs `write:settings`, as the instance name and the other general settings: the built-in Operator role holds it and can change the instance theme, Viewer and Auditor cannot. It is saved with the **Save** of its section and recorded in the audit log (`instance_theme_update`, before and after). It is stored in the database: every node of a cluster serves the same one, and it travels with a backup. The sign-in page reads it from `GET /api/v2/instance-theme`, which needs no session and gives these two values only.

---

## Email Notifications

### SMTP Configuration

Set the mail server under **Settings → E-mail and alerts**:

- **SMTP Host/Port**: Mail server address and port
- **Credentials**: Username and password (if required)
- **Encryption**: None, STARTTLS, or SSL/TLS
- **From Address**: Sender email for all notifications
- **Content Type**: HTML, Plain Text, or Both
- **Alert Recipients**: One or more email addresses for expiry alerts

Use the **Test** button to send a test email and verify connectivity.

The server, its account, the sender address, the OAuth2 consent and the email template change only in a signed-in session of an account holding `admin:settings`, as does the Base URL; an API key cannot change them.

### Email Template Editor

Customize the notification email template via the built-in editor:

1. Open **Settings → E-mail and alerts → Email Template**
2. Click **Edit Template** to open the editor dialog (on a wide screen)
3. Switch between **HTML** and **Plain Text** above the source
4. Edit the template source on the left, see the live preview on the right
5. Available variables: `{{title}}`, `{{content}}`, `{{datetime}}`, `{{instance_url}}`, `{{logo}}`, `{{title_color}}`
6. Click **Save** to apply, or **Reset to Default** to restore the UCM default template

### Expiry Alerts

In the same section, once a mail server is ready to send, enable automatic certificate expiry alerts:

- Toggle notifications on/off
- Select warning thresholds (90, 60, 30, 14, 7, 3, 1 days before expiry)
- Select the thresholds of the CAs apart (365, 180, 90, 30, 14, 7 and 1 days). A CA is announced only at the thresholds shorter than its lifetime, and the CAs due at the same time share one message
- **Check Now** triggers an immediate scan of all certificates and CAs, and names the addresses the mail server refused

Each threshold is announced once. An address the mail server refuses is told again at the next pass, without a second message to the others.

The same recipients are told, once, when auto-renewal fails for a certificate (unless **Automatic renewal** names its own addresses), when a queued deployment fails its last attempt, when a public CA refuses the certificate request of a renewal, and when the renewal of a public certificate has failed five times. These failures also stay in **To handle**, on the Overview, with their cause, until they are settled. So do alerts that reach nobody: no recipient, no mail server, or a refused address.

The previous version of a renewed certificate is alerted too while nothing proves it is out of use: see [Renewed Certificates](#renewed-certificates).

The `certificate.expired` webhooks of a pass cover what expired since the previous pass, at most 30 days back: after a longer outage the older expiries are not announced and the log gives their number. A first pass covers the last day.

### Webhooks

**Settings → Webhooks** posts a JSON body to your services for the events you choose, signed in `X-UCM-Signature`. When a service expects its own fields, open **Custom payload** at the end of the form and write the body it wants:

**CA filter** limits a webhook to the events of one CA: its certificates, its CRL, and the approval requests that name it. Events tied to no CA (a CSR waiting to be signed, templates, updates, ACME preflights) are then left out, so the webhook of one client never tells the names of another.

```json
{"title": "UCM: {{event}}", "desp": "{{summary}}", "tags": ["UCM"]}
```

- `{{event}}`, `{{timestamp}}`, `{{summary}}` (one readable sentence, in English) and `{{data}}`; a field of the event by its path, `{{data.certificate.common_name}}`.
- Between quotes, a value is escaped and cannot break the body. `{{data|json}}`, without quotes, writes a whole JSON value.
- A field the event does not carry is empty, or `null` with `|json`.
- Variables are for values, not for the names of the fields; 200 uses at most in a template, 1 MiB at most for a body.
- The save refuses a template that would not give valid JSON. **Send a test event** uses the template, and a retry follows the template as it is then.

An empty field keeps the body of UCM. The fields of each event are in [Custom payload](API_REFERENCE.md#custom-payload).

---

## Backup & Restore

### Creating Backups

**Via UI:**
1. Open **Settings** > **Backup**, which says when the last backup was made, or that there is none
2. Click **Create Backup**
3. Type the encryption password twice: without it, the archive can never be opened
4. Download the `.ucmbkp` file

The backup runs in the background, in the scheduler process. A backup done within 25 seconds downloads at once; a longer one keeps its dialog open with the part of the database being exported, a **Cancel the backup** button (nothing is kept, the temporary file is removed) and, once the archive is ready, a **Download** button. Closing the dialog or reloading the page does not stop it: **Create Backup** shows it again. One manual backup runs at a time on the whole installation, HA cluster included: a second one answers 409 and names the one running. A backup whose process stops before the end (service restart) fails and is not started again on its own: start it again.

Settings > Backup shows the space the archives counted by retention take (the `ucm_backup_*.ucmbkp` files of the backup directory, or in HA every archive of the database) and sets a size ceiling for all of them, in MiB (0, the default, for none). Retention removes the oldest archives until the total fits and audits each removal by name. It never removes the archives it protects: on a single node, the newest archive that matches its validation record, up to 2 archives with no validation record, and the `backup_min_keep` newest archives not found altered (2 by default); in HA, the `backup_min_keep` newest archives. The total can therefore stay above the ceiling, and the screen, the log and the retention response say so. A manual backup removes nothing: its response carries a `warning` when the total is then above the ceiling, and the next retention applies it. Other archive files of the directory (an archive copied there by hand, a `.json.enc` archive) are neither counted nor removed by retention, and the screen gives their number. The ceiling travels in a backup archive with the other settings and comes back with a restore.

Scheduled backups need a backup password: turning them on without one stored is refused, and **Clear** next to the password also turns them off. A schedule left on without a password by an earlier version makes no archive; the Backup section says so until a password is set.

Backups, retention and restores take the same lock, so an archive never holds half of a restore: a manual backup started meanwhile waits up to 15 seconds, then answers 409; the scheduled one runs at the next minute.

**Via command line (SQLite):**
```bash
sudo systemctl stop ucm
sudo cp -p /opt/ucm/data/ucm.db ~/ucm-backup-$(date +%Y%m%d).db
# Writes not yet in ucm.db are in ucm.db-wal: it belongs to the copy when it exists
sudo test ! -e /opt/ucm/data/ucm.db-wal || sudo cp -p /opt/ucm/data/ucm.db-wal ~/ucm-backup-$(date +%Y%m%d).db-wal
sudo systemctl start ucm
```
The database runs in WAL mode: the last writes can be in `ucm.db-wal` only, so a copy of `ucm.db` alone may lack them. To put a copy back, stop UCM, remove `ucm.db-wal` and `ucm.db-shm`, then copy the `.db` file and its `-wal`, if any, as `ucm.db` and `ucm.db-wal`. Never delete `ucm.db-wal` or `ucm.db-shm` otherwise.
On PostgreSQL, use `pg_dump` instead. A copy of the database is not a `.ucmbkp` archive and the restore action does not read it: the private keys stay under this installation's key-encryption key.

### Restoring Backups

**Via UI:**
1. Open **Settings** > **Backup**
2. Click **Restore from a file** and choose the `.ucmbkp` file
3. Enter its password, then **Restore Backup**

The file picker accepts the sizes the server accepts (`BACKUP_MAX_UPLOAD_MB` for archives written before 3.0, `BACKUP_MAX_ARCHIVE_MB` for v4, announced by `restore_limits` in the backup listing) and refuses a larger file naming the ceiling: it reads the archive's header to apply the ceiling of its format before the upload, and leaves a file whose header it does not recognize, a v1 archive among them, to the server. The upload shows its progress. When the restore ends, a report stays on screen until closed if the server had anything to warn about: what was restored, then a **To do** list with one line per warning (sections not restored, CAs whose CRL could not be signed, secrets to enter again, deploy bindings reset to the automatic chain, named by certificate and target, fields whose NUL characters a restore onto PostgreSQL wrote as `\0`) and the state of the restart. Without warnings the page reloads by itself after two seconds. An archive that carries no data section restores nothing and requests no restart: the report says so and lists the sections it could not restore. The report is kept with the restore's background job (see below); the restore itself is recorded in the audit log as `system_restore`, one line per restore.

The restore runs in the background, in the scheduler process: the archive stays on the server, still encrypted, in a file of its own under `DATA_DIR/tmp` (owner only), removed when the restore ends however it ends. A restore done within 25 seconds answers at once; a longer one keeps its dialog open with its progress (a percentage of the rows written, once the archive is read) and a **Cancel the restore** button, which rolls it back and restores nothing until the restore commits, and is refused after. Closing the dialog or reloading the page does not stop it. While a restore runs, on a single node as in HA, every write is refused with 503 and `Retry-After` (sign-ins included), scheduled tasks wait, and reads, OCSP, CRLs and health checks are served. On a single node with SQLite, the restore's own transaction holds the database while it writes the archive's rows: during that part only the health checks and the restore job are served. The job's progress and its **Cancel the restore** button keep working for a session or API key that was checked during this restore: a start request still waiting when the restore begins is checked again at that moment, and so is each poll made before the database is held; any other request answers 503 with `Retry-After: 30` at once, an OCSP request gets the `tryLater` status (RFC 6960), and no request makes the server wait on the database. PostgreSQL, single node or HA, keeps serving reads, OCSP and CRLs during the whole restore. The restore ends by signing every session out, the page's own included: the dialog then says that the restore has probably committed and offers **Sign in again**, and once signed in again the report shows. A sign-in refused meanwhile with that 503 (in HA, until the node has restarted at its turn of the rolling restart) is tried again by the sign-in page itself after the `Retry-After` delay (2 to 30 seconds), as long as the 503 lasts; **Retry now** tries at once. A sign-in with a security key is never tried again by itself, only from **Retry now**. A node that gives no answer while it restarts is tried every 5 seconds, for a minute at most, before the error is shown. One restore runs at a time, and nothing else (backup, audit chain verification) runs beside it: a start meanwhile answers 409 and names the job running. A restore whose process stops before its commit fails and restores nothing: start it again. One that stops after its commit is finished at the next start of the scheduler process (sessions revoked, caches cleared, CRLs signed), each step once. One that committed but could not finish its end steps says so in a message that stays on screen until closed: restart the application before using it. Every process clears its caches once it sees that a restore revoked the sessions, restarted or not.

A restore **replaces** the instance with the archive: for every section the archive carries, the rows it does not hold are removed. Sections the archive left out are not touched, and an archive whose user list is empty is refused. `POST /api/v2/system/restore` also takes `mode=merge`, which adds and updates the archived rows and removes nothing.

- A restore never makes a revoked certificate valid again: the final revocations known here before it, CAs and cross-certificates included, are kept in both modes. The report counts and names those the backup does not carry, and the next CRL lists them under a higher number. A revocation belongs to its certificate: a CSR or a CA put back as it was before does not take the one of the certificate received since. A certificate on hold follows the archive in a replacement, unless an uploaded CRL UCM still serves lists it: that CRL is read again. A hold an uploaded CRL made ends once the CRL served no longer lists it, after a restore too; a CRL never lifts a hold decided in UCM. The final revocations of a CA the replacement removes are kept for a CA of its name and key that comes back.
- A backup carries the uploaded CRL each CA serves, so a new server distributes it at once. It never replaces a newer one. When the CA was deleted here after a later CRL, the restore leaves the archived one out and says so. An archive taken before 3.14 has none: upload a newer CRL after the restore.
- SSH revocations follow the same rule: in both modes a certificate revoked here stays revoked, and the KRL of an SSH CA that stays loses no line, even for a certificate the archive does not carry. The report names them, and the SSH CAs removed with their KRL.
- In a merge, a certificate renewed since the backup stays on its new certificate and key; the backup's one stays the earlier certificate it became. So does any other certificate or CA whose certificate here is later than the backup's, or which the backup holds without a certificate (a CSR signed since, an external CA completed since): its record is left as it is. A key held here is kept when the backup has none for it. The report names them all. A replacement puts the backup's certificate back.
- In a merge, a planned revocation cancelled or changed here stays as it is here, and the approval votes voided here (account disabled or role changed) stay voided. A replacement follows the archive, and its report names the planned revocations it puts back.
- The restore is one transaction: on any error nothing is changed, the answer names the row the database refused, and no file on disk is touched. The restore itself writes no file: the certificate, CSR and key files follow the committed rows afterwards (see [Files after a restore](#files-after-a-restore)). It is refused with 409, before anything changes, when the server cannot write to `CA_DIR`, `CERT_DIR` or `PRIVATE_DIR`.
- A row of a table the archive does not carry that points at a removed row loses the link where it is optional, and goes with it in a regenerable table (CRL metadata, OCSP cache, sessions, in-flight ACME server orders); any other refuses the restore, named.
- An ACME server account the archive does not hold goes with its orders, its authorizations (those of its orders and those it asked for before any order) and their challenges, as deleting the account does; an account the archive holds keeps its orders in progress. An archive of another instance holds none of the accounts here. The legacy CRL rows of a removed CA go with it.
- Webhooks, DNS providers and ACME CA accounts are restored under the names the archive gives them. A row here that is the same endpoint or CA registration under another name is renamed to the archive's name and updated, keeping its deliveries and the rows that point at it. A row keeps its name here, or is restored under a suffixed name, listed in `renamed` in the answer, only when two archived rows share the name (an archive older than migration 124) or when the row here that holds it is still needed by a row the restore keeps; a merge also suffixes a name held here by a different row and keeps the name here of the same row.
- Rows are matched by identity (name, refid, fingerprint), never by number. Each archive carries the identifier of the database it was taken from, and row numbers are trusted only when restoring onto that same database.
- Audit log (no archive UCM makes, by hand or on schedule, carries it: this applies to one that does): the seal of an entry covers its number. A replacement removes the entries here that the archive does not hold, writes each archived entry back under its own number and numbers the later entries after the highest one, so the new entries chain on from the restored history. Entries sealed under a master key verify only on a server that holds that key: to recover after a disaster, put the original `master.key` back before restoring, and the history verifies as it did where it was written. Entries sealed under a master key this server neither holds nor rotated from are counted in one line of the **To do** list; the verification does not report them as tampered: it counts them as sealed under another key and, once this server has sealed an entry with its own key, reports them as not sealed by its key or as under a key no rotation attests. A merge, and an archive that does not carry the numbers (written by UCM 2.x or a 3.0 release candidate), write the entries under new numbers: these do not verify on this server, and the **To do** list says how many. An archived number that is not a whole number from 1 to 2147483647, or that appears twice, refuses the archive (400) before anything is changed. So does, in a replacement, a number above 1073741824 that this server's own entries have not reached, so that an archive cannot use up the numbers left for new entries: such an archive can still be merged.
- Certificates and CAs keep their id through a replacement whose audit log is the archive's (its entries restored under their own numbers) or that restores this very database, so the audit entries naming them stay their history; on this database, an id is taken back only if this database handed it out. An id held here by another row, an archive written before 3.10 (which does not carry these ids), a merge and any other replacement give new ids, as before. Only a replacement that would take the ids back writes a line in the **To do** list: one per id not taken back and, for an archive written before 3.10, one per section. A restored audit entry whose id is then not its object's here (an entry from another installation, unless it names a certificate or CA restored under its own id, or one naming an id an object moved off or onto) is marked `foreign_resource`: the history of the object holding that id here leaves it out, **Inspect the certificate** and **View the authority** are turned off on it, and the **To do** list says how many. The mark is outside the entry's seal and travels with it in later archives. From another installation, an entry is marked even when it verifies under this server's key (an installation restored with its original master key shares it): the restore then seals `audit_marks_attested` entries (300 ranges of ids each at most), listing the entries it marked, or that arrived marked and verify under this key, and naming who restored. The restore trusts the archive on the installation it comes from and on the marks it carries, which are outside the seal: a marked entry stays in the journal (and in an object's history with `include_foreign`), and, when it verifies under this key, the sealed `audit_marks_attested` entry lists it. On this database's own archive, an entry sealed under this server's key is never marked. The chain verification reports an entry sealed under this server's key and marked by any other means (`marked_here`). After every restore, the id counters of users, certificates, CAs, templates, SSH CAs, SSH certificates and SSH hosts stand above every id the restored rows name, so a new object never takes an id of the restored history, up to 1073741824 (beyond it, the **To do** list says so). A restore that fails or is cancelled can leave them raised: ids are skipped, never handed out twice.
- An archive written by an older version is repaired as the migrations repaired the source: legacy EAB keys, dead and `ldap_*` settings, SAML providers, group permissions, duplicated ACME renewal orders.
- ACME client orders: a merge keeps the order here when it is further along, was renewed or is being finalized since the archive was taken; a replacement restores the archived one and names the certificate it gives up.
- Revocations: a merge never lowers a revocation made here, final or a suspension, of a certificate or a CA, with or without its revocation record; the certificate of a CA that a merge replaces by a later one of the archive is kept among its replaced certificates; an archive that revokes it for good replaces a suspension, and between two revocations of the same weight the earlier date stays.
- Other revocations: a merge also keeps what was revoked or ended here after the archive was taken, whatever the archive says: SSH certificates (so the KRL still lists them), SSH hosts (renewals stay ended), cross-certificates, replaced CA certificates, API keys, authentication certificates, deactivated ACME accounts, EAB credentials (revoked or consumed: a credential used here stays bound to its account) and DNS UPDATE keys. An archive can still revoke them; a credential used here and revoked in the archive comes back revoked and still bound. Key recovery requests recovered, rejected or cancelled here keep that state: a recovered key is not handed out again; an approval keeps the earlier of its two deadlines, here and in the archive, and one expired here stays expired. Approval requests approved, rejected, expired or cancelled here, and SCEP requests approved or rejected here, keep that state too, with the certificate an approval issued: a merge never makes them pending again, so they are never approved a second time. An ACME account keeps the key it has here: a key changed after the archive was taken (RFC 8555 §7.3.5) is never replaced by the archived one. Nor is the key of an account registered at an ACME CA. A disabled code signing profile stays disabled. Any other state that can be switched back here, such as a disabled user account or WebAuthn key, follows the archive. A merge keeps no trace of a deletion either: a row deleted here (a revoked API key, a used EAB credential) comes back from the archive as it was there.
- Every session is revoked and a restart is requested: no session begun before the restore is accepted after it, the restoring operator's included, on every node and whatever the session store (files, database or Redis). A restore is refused (409) while a backend migration, another restore or a backup is running.
- In HA mode the other nodes refuse writes for the whole restore and restart in turn after it: see [HA.md](HA.md#restoring-a-backup).

### Files after a restore

The files under `CA_DIR`, `CERT_DIR` and `PRIVATE_DIR` are copies of the database for external tools; UCM never reads them back. A restore commits, with its rows, a new files generation and the list of the files of the rows it removed. Each node then reconciles its own directories with the database: at the start of its scheduler process, and every minute by the `files_reconcile` task, which only compares a marker file (`.ucm-files-generation`) in each directory with the generation in the database. When they differ, the node rewrites every file that is missing or differs from its row (keeping the file's mode and owner), deletes the regular files the list names (never a symbolic link, never a file outside these directories, never a key copy whose row holds no key), syncs the disk once, then writes the marker. An ordinary start only writes the files that are missing.

What the log shows: `Files: generation N, X written, Y removed` after a pass that changed something; `Files: <path> could not be written (...); retried at the next pass` for a file that failed, the pass then ends with `Files: generation N not reached on this node (... failed); next try in Ns` and is tried again after one minute, doubling up to one hour; `Files: <path> is not a regular file (a link?); left as it is` for a link at the path of a row. A pass never runs while another one holds the directories (a lock in `DATA_DIR`, a PostgreSQL advisory lock in HA): it is then tried again later, and nothing is written.

The HTTPS certificate and key of the archive are stored in the database and written by the next start, before the TLS socket opens, after a certificate bound to HTTPS and before a regenerated self-signed one. On a single node they are written once: the stored copy is dropped by that start, and a certificate replaced by hand afterwards stays. When the files cannot be written (read-only mount), that start logs `HTTPS: the restored certificate could not be written to ...` once and keeps the files on disk. With `UCM_HTTPS_CERT` and `UCM_HTTPS_KEY` in the Docker image, the entrypoint writes the variables' pair at every start and the restored pair replaces it at the start after the restore only.

Archives are written as format v4: a sequence of chunks of at most 8 MB, each authenticated on its own, so a backup is created and read section by section without ever being held whole. The upload is spooled to `DATA_DIR/tmp` and each section is kept there, encrypted under a key held only in memory, until the restore needs it. When `DATA_DIR/tmp` is missing and cannot be created, or is not writable, the upload is spooled to the system temporary directory and the sections to a directory of the instance's own under it, named after a hash of `DATA_DIR`. At startup each worker removes stale stores from the directory its restores use, and only after taking the backup lock: when the lock cannot be taken, nothing is removed. The store of a restore run in the background carries its job's identifier and is removed when that job ends, however it ends: a restore whose process was killed loses its store when it is concluded (`executor_lost`), or at the next pass of the scheduler process of the node that holds the store (every 15 seconds), never while the job is still pending or running. Decryption and the checks made before the restore plan hold about one section at a time; the plan and the writes hold every section the archive carries. A v4 archive has no size limit unless `BACKUP_MAX_ARCHIVE_MB` sets one. Archives written before 3.0 (v1 to v3) are still restored, up to `BACKUP_MAX_UPLOAD_MB` (512 MB by default), their decompressed content up to four times that, and one JSON object per 100 bytes of it. A reverse proxy in front of UCM applies its own body limit.

### Memory of backups and restores

Backups and restores run in the scheduler process, and its memory grows with the number of certificates: the restore holds every row of the archive and every row it writes until its commit. Peaks measured (resident memory of the scheduler process, by the routes, on a base with 200 CAs and one million audit lines):

| Certificates | Backup | Restore |
|---|---|---|
| 25 500 | 0.27 GB (SQLite), 0.28 GB (PostgreSQL) | 0.54 GB (SQLite), 0.55 GB (PostgreSQL) |
| 255 000 | 2.9 GB (SQLite), 3.85 GB (PostgreSQL) | 3.7 GB (SQLite and PostgreSQL) |

The web worker stays near 0.25 GB and the gunicorn master near 0.22 GB. Size the host or the container for the larger of the backup and the restore, for the largest base it holds and the largest archive it may receive, plus these two: on PostgreSQL the backup of 255 000 certificates takes more than their restore. In a container, 1 GiB holds about 25 500 certificates with about 5% to spare, and about 5 GiB holds 255 000. A scheduler process stopped for want of memory takes its job with it: a restore then fails and restores nothing, and its archive and sections are removed when the job is concluded.

### Backup Contents

- All certificates, and the private keys UCM stores
- CA hierarchy, cross-certificates, replaced CA certificates and revocation records
- Users, groups, roles, API keys, client certificates and settings
- Templates, policies, SSO, HSM, SMTP, notification, deployment, webhook and ACME configuration
- SSH CAs and certificates, Microsoft CA connections, SCEP profiles and Intune apps, DNS providers, discovery profiles
- Code signing profiles, their keys and the journal of signatures
- ACME client orders, with the key of a finalization in progress, approval requests and key recovery requests
- The HTTPS certificate and key the server presents
- Settings that name a CA, a certificate or an ACME account carry that row's identity, and are renumbered on restore. One whose row is not on the target is emptied, or left out when the number is in its name (`scep_challenge_<n>`, `ocsp_responder_cert_<n>`, `cert_scts_<n>`), with a warning

**The keys held in an HSM are not in the archive**, only the record of each one: back the module up with its own tools. A restore on another server needs the same module, or its keys restored in another one; until then, their CAs sign neither certificates nor CRLs.

**An archive is kept on the server it protects** (in HA, in the PostgreSQL database), and is lost with it: download the ones you keep to another place.

Secrets travel decrypted inside the encrypted archive and are encrypted again with the target's keys. Histories (audit log, discovery scans, their hosts and results, SCEP and Microsoft CA request logs) are not in the archives UCM writes, and a restore leaves them as they are. Live state is not carried either: lockout counters, sessions, CRL and OCSP caches, delivery queues.

---

## Database Management

UCM supports two database backends:

- **SQLite** (default): zero-config, file-based, suitable for single-node deployments
- **PostgreSQL 13+**: recommended for high availability, multi-instance, or when you already operate a managed PG cluster

The active backend is selected by the `DATABASE_URL` environment variable (or `/etc/ucm/ucm.env` on DEB/RPM):

- **Unset** → SQLite at `DATA_DIR/ucm.db`
- **`postgresql://user:pass@host:5432/dbname`** → PostgreSQL

### Switching Backend (UI)

**Settings → Database** shows the current backend, size, table count, and exposes:

- **Test connection**: validate a `DATABASE_URL` before switching
- **Switch backend**: persist `DATABASE_URL` to `/etc/ucm/ucm.env` and restart (DEB/RPM)
- **Migrate data**: copy all rows from the current backend to the target, then restart

Switching and migrating ask your password again in the confirmation dialog, or the code of your authenticator app for an account that signs in through its identity provider only; such an account without an authenticator app sets one up first. The three actions need a signed-in session: an API key cannot call them.

The migration is **bidirectional** (SQLite ↔ PostgreSQL) and:

- Backs up the source first (`/opt/ucm/data/backups/db_migration/`)
- Creates the schema on the target via SQLAlchemy
- Copies the migration registry (`_migrations`), so the target starts as the source would
- Disables FK checks during bulk load
- Intersects source/target columns (legacy columns are skipped with a warning)
- Resets PostgreSQL sequences after load

**Safety checks (fail fast, source untouched):**

- **Test connection** rejects PostgreSQL servers older than 13 (UCM minimum supported version).
- **Migrate** refuses a target where any UCM table holds rows, a target holding tables of another application, or a partial UCM schema. Reset the target first:
  - PostgreSQL: `psql ... -c 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'`
  - SQLite: delete the target `.db` file
- **Switch backend** refuses (409, `ucm.env` unchanged) a target the service would refuse to start: accounts without a migration registry, a registry missing migrations of 2.254, or a 2.254 database without accounts. Switching back to SQLite checks the file `DATABASE_PATH` names the same way. Retrying a switch cut short on the same target resumes it: a transient failure (lost connection, deadlock, locked database) answers 503 and can be retried as it is, any other failure of the copy answers 500 and its cause is corrected first; accounts copied by an attempt whose verification failed or did not run are replaced by a fresh copy of the current database, verified in turn. A target holding a data migration that did not pass its verification is refused (409) until it is reset, with or without accounts. Do not start an instance on a target before its switch succeeded: the next attempt replaces the accounts it holds. A target that already holds accounts keeps them and nothing is copied: if it already runs this release, its id counters are moved up to the current database's; a 2.254 database is taken as it is.
- If a migration fails mid-way, the source is untouched and a backup is available under `/opt/ucm/data/backups/db_migration/`. Reset the target before retrying.

> ⚠ Docker installs cannot persist `/etc/ucm/ucm.env` from inside the container. After running **Migrate** on Docker, the API returns the target URL: set `DATABASE_URL` in your `docker-compose.yml` or `docker run -e` and restart the container manually.

> **Admin lockout fix (v2.141).** Switching the active backend from PostgreSQL back to SQLite (or vice versa) no longer locks out the admin account. The bcrypt password hash is preserved across the swap and the in-process SQLAlchemy session pool is rebuilt before the next login attempt. Earlier releases could leave a stale connection pool pointing at the old backend, causing `Invalid credentials` on first login after the swap.

> **Three different backups.** **Settings** > **Backup** and `POST /api/v2/system/backup` create a password-encrypted UCM archive (`.ucmbkp`) on both database backends; restore it through UCM. The snapshot taken before **Migrate data** (`/opt/ucm/data/backups/db_migration/`, a copy of the SQLite database, a `pg_dump` custom-format file on PostgreSQL) and a `pg_dump` you take yourself are not UCM archives: restore them with the database's own tools (for PostgreSQL, see [Restoring with PostgreSQL's tools](HA.md#restoring-with-postgresqls-tools)), and keep the key-encryption key of the installation they came from.

### SQLite Database

Location: `/opt/ucm/data/ucm.db`, in WAL mode: `ucm.db-wal` (writes not yet folded into the file) and `ucm.db-shm` sit beside it. UCM switches a database to WAL at its first start. Keep it on a local filesystem: SQLite's WAL does not work over a network filesystem (https://www.sqlite.org/wal.html).

**Optimize.** **Settings > Database > Optimize Database** runs `VACUUM`, then `ANALYZE` with `PRAGMA analysis_limit = 1000`: SQLite reads about 1,000 rows of each index, so the write lock it holds stays short on a large database. SQLite never refreshes these statistics on its own. The `sqlite_statistics` task (Settings > Scheduler, "Database statistics") runs every hour under the same limit. From SQLite 3.46 it runs `PRAGMA optimize`, which analyzes only the tables that grew or shrank tenfold, or that have no statistics yet; with an older SQLite library (for example on RHEL 9 or Ubuntu 24.04) it runs the bounded `ANALYZE` on every table. Each connection loads the statistics when it opens and is reopened hourly. The task does not exist on PostgreSQL, whose autovacuum keeps its statistics; there **Optimize Database** runs `VACUUM ANALYZE`.

**Vacuum database:**
```bash
sudo systemctl stop ucm
sqlite3 /opt/ucm/data/ucm.db "VACUUM;"
sudo systemctl start ucm
```

**Export database:**
```bash
sqlite3 /opt/ucm/data/ucm.db ".dump" > ucm_dump.sql
```

### PostgreSQL Backend

UCM supports PostgreSQL 13+ as a drop-in replacement for SQLite. The schema is created automatically on first start.

**Recommended PostgreSQL setup.** The database must use the UTF8 encoding: UCM refuses to start on any other (`SHOW server_encoding;` tells it). A cluster created under the C or POSIX locale makes its databases `SQL_ASCII` by default, hence `ENCODING 'UTF8'` and `TEMPLATE template0` here:
```sql
CREATE USER ucm WITH PASSWORD 'strong-password';
CREATE DATABASE ucm OWNER ucm ENCODING 'UTF8' TEMPLATE template0;
GRANT ALL PRIVILEGES ON DATABASE ucm TO ucm;
```

The time zone of the server, of the database and of the role does not matter: UCM opens its connections in UTC and stores every date in UTC.

UCM turns PostgreSQL's JIT off on its connections: on a large database, it can spend seconds compiling one query. Behind a pooler in transaction mode, session settings may not hold: run `ALTER ROLE ucm SET jit = off;` instead. To keep the JIT, add `options=-c%20jit%3Don` to the URL.

**Activate PostgreSQL (DEB/RPM):**
```bash
echo 'DATABASE_URL=postgresql://ucm:strong-password@db.example.com:5432/ucm' | sudo tee -a /etc/ucm/ucm.env
sudo systemctl restart ucm
```

**Activate PostgreSQL (Docker):**
```yaml
# docker-compose.yml
services:
  ucm:
    image: neyslim/ultimate-ca-manager:latest
    environment:
      DATABASE_URL: postgresql://ucm:strong-password@db:5432/ucm
```

**Backup PostgreSQL:**
```bash
pg_dump -U ucm -h db.example.com ucm > ucm-pg-backup.sql
```

**Restore PostgreSQL:**
```bash
psql -U ucm -h db.example.com ucm < ucm-pg-backup.sql
```

> ℹ The psycopg 3 driver is bundled with the DEB/RPM packages and the Docker image. No extra install step is needed.

### Automatic update install (DEB/RPM)

The scheduled automatic install verifies the package against the `.sha256` file the release publishes beside it: on a single node, a release whose package is published before that file waits, logged at every check and audited once per version (`settings_update`, "waits: not published yet"), and the next check after the file appears installs it.

The install itself is done by `ucm-watcher`, as root, which checks the package again: it takes only a file of `/opt/ucm/data/updates/` (not a link) named as a release asset and declaring the package `ucm`, copies it out of the service account's reach, and installs the copy only when it matches the `.sha256` of the target release, which it fetches itself from GitHub over HTTPS against the system's CA store, without a proxy. A refused install is reported as failed, step `precheck`, with the reason.

### Major version upgrade

The update check, the notification and the automatic install stay within the installed major version, on the stable channel and on the release candidate channel. The highest final release of the next major version, the installed one plus one (never a release candidate, never a further major) is shown apart in Settings > Updates and about, with its own **Upgrade** button and a confirmation; the check reports it as `major_upgrade`, and `POST /api/v2/system/updates/install` installs it only with `"major_upgrade": true` and its `version`. A major upgrade changes the schema in one step: read the release notes and take a backup first. The `system.update_available` event is emitted once per offered major version, with `major_upgrade` set to `true` in its `update` object; in HA only one node emits it. In HA the upgrade is a rolling update campaign, with the checks of [HA.md](HA.md#rolling-update-from-the-web-interface-debrpm). Docker and Kubernetes show the image tag to deploy and no button.

### HA mode: scheduler and startup

With `UCM_HA=1`, every node runs against the same PostgreSQL database and names itself with `UCM_NODE_ID` (default: the host name, which must differ between nodes).

- **Node identifier.** Each node process draws a random token at start and writes it with its heartbeat, in one conditional statement. A node that finds its row held by another token with a fresh heartbeat waits: when that heartbeat moves on (a live node, within one pass), it refuses to start with `node identifier ... is already used by another live UCM process`; when it expires (a previous run of this node killed without stopping), it takes the row, after at most `STALE_PASSES` passes (3 × 60 s = 180 s) since that run's last heartbeat. A node stopped cleanly gives its row up and restarts at once. A running node that finds its row taken by another live process logs an error, never leads, runs no task, and `/health/ready` answers 503 until that process's heartbeat expires.
- **Leader.** One node at a time runs the scheduled tasks: the one whose scheduler process holds a PostgreSQL session advisory lock on a dedicated connection. The lock is checked before every task; if that connection drops, the node stops starting tasks (a task already running finishes) and another node takes over within `LOCK_RETRY_SECONDS` (5 s). If the leader's host vanishes without closing it (power loss, network partition), PostgreSQL drops the session after about a minute of silence (server-side TCP keepalives and user timeout set on that session), then another node takes over. No file is shared between nodes.
- **Takeover delay.** When the leader's process dies, PostgreSQL frees the lock at once and another node leads within `LOCK_RETRY_SECONDS` (5 s); when its host vanishes, add the minute PostgreSQL takes to drop the silent session. `/health` names the new leader as soon as it holds the lock, and stops naming a leader that went silent after `STALE_PASSES` passes (3 × 60 s): the bound is therefore 5 s + 180 s, which the HA bench (`docs/testing/ha-bench.md`) waits at most.
- **Heartbeat.** Each node's scheduler process writes its row in `cluster_nodes` once per pass (60 s); a row older than three passes counts as stale. A row a clean stop released counts in neither `nodes` nor `stale`; one older than 15 passes counts nowhere, and the leader deletes it once it has led for three passes (see [HA.md, Checking the cluster](HA.md#checking-the-cluster)). `/health` reports `leader` (this node) and, in HA mode only, `cluster: {leader_node_id, nodes, stale}`. `/health/ready` answers 503 until this node has ever registered in `cluster_nodes`, and while another live process holds its identifier: a row left by an earlier run counts, so a restarted node is ready before its new scheduler process writes again. Heartbeats and staleness are compared on the PostgreSQL server's clock, not on the nodes' clocks.
- **Run now.** From any node, except for the per-node tasks (see Local files below), Settings > Scheduler > Run now queues a request in `scheduler_requests`; the leader claims it on its next poll (about one second), runs it once and deletes it. The page waits up to 30 s for the result, then shows the task as started. The leader also publishes the tasks' status in `system_config` (`scheduler.state`), which every node shows. A request claimed by a leader that disappears is dropped, not replayed: ask again.
- **Startup.** Migrations and the first schema creation run under a second advisory lock: a node starting while another one migrates waits for it (at most 120 s, then refuses to start with an explicit error) and then finds nothing left to apply.
- **Discovery scans.** Each scan run records the node that runs it. A new leader marks as failed the scans of nodes without a fresh heartbeat and the scheduled scans a live node started before its current scheduler process; the other scans of live nodes are kept (a former leader that only lost its lock connection still runs them). The leader also fails, on every pass, the scans of nodes that have gone stale since and the scheduled scans a live node's former scheduler process left, and a node's web process fails that node's own scans when it starts: under gunicorn the master does it once, before forking its workers (`preload_app = True`); without preload each worker would do it again and fail the scans its siblings already run.
- **Settings across nodes.** A setting change writes a row in `cluster_commands`, in the same transaction; every node applies the new rows in id order within a few seconds (it polls every 2 s) and records the last one in `cluster_nodes.command_seen`, which `/health` reports for the answering node under `cluster.command_seen`; `GET /api/v2/system/service/status` (authenticated) lists every node with its heartbeat, `command_seen` and `package_family`. A row committed late, behind a newer one, is still applied if it commits within about 10 minutes. Applied without a restart: rate limits (Settings > Security; the changes are stored in the database and each node adds them to its own `RATE_LIMIT_*` environment, also when it starts), syslog forwarding and the admin allowlist. Read from the database on every use, so already shared: the password policy, HSTS, session timeouts. The session key, once rotated, is stored in the database and reloaded by every node (see [Session key rotation](#session-key-rotation)). The leader deletes commands older than 24 hours.
- **Rolling restart.** A restart (Settings > General, or the one mTLS and WSTEP changes ask for) restarts every node in turn, in `UCM_NODE_ID` order: a node goes once every node before it is back (its heartbeat carries a start time later than the request) or after 120 s per node ahead of it, so a dead node holds the others back no longer than that. A node waiting for its turn keeps applying setting changes, and a second restart requested meanwhile adds no restart of its own: the node still restarts once, after every node before it is back from the later request. A one-node cluster restarts at once, and a node is left alone by a request already committed when it read its settings at start; a request committed later restarts it. When the restart itself fails (for example the signal file cannot be written), the node logs it and tries again after 2 s, then waits twice as long after each new failure, up to 60 s between attempts, also when it went without a node ahead that was not back (the 120 s per node are not waited again); it keeps applying setting changes meanwhile. DEB/RPM nodes restart through their own `ucm-watcher`; a container exits with code 0 and its orchestrator starts it again only under the restart policy `always` or `unless-stopped` (`on-failure` and `no` leave it stopped).
- **HTTPS certificate.** Applying a managed certificate, regenerating the self-signed one or a renewal of the bound certificate writes the files on the node that handles it, stores what every node must serve in the database, and requests a rolling restart. Before its TLS socket opens, each node's gunicorn master writes the certificate (with the chain stored with it) and its key from the database, decrypted with the master key, when its files are missing or differ: a node without TLS files, or restored from a backup, serves the bound certificate at its next start. A node that cannot read the key (no master key) logs why and keeps its files. Without a binding the files are left alone, as before. A certificate copied by hand into the files is not shared.
- **Kerberos keytab.** Each Windows enrollment profile stores its keytab in the database under the master key; UCM composes the keytabs of all profiles into one file (`shared_files`) that every node writes to its disk within seconds (`reload_keytab`) and at each start, so the composition is rebuilt on every node. On a single node, a keytab uploaded before 3.0 is taken by the default profile at the first start; in HA, a keytab that only one node holds is not shared: upload it again. The profiles' keytabs travel in the backup archives of 3.0, re-encrypted on restore; an archive of 2.x never carried the keytab, so the one of the installation stays with the default profile.
- **Rolling update.** On DEB/RPM, installing an update from Settings > Updates and about or the scheduled automatic install updates the nodes one at a time: each node downloads and verifies the package of its own family (DEB, RPM EL9, RPM EL10, RPM Fedora) itself, and the next one starts once the previous one beats again on the new version. A node not back within 15 minutes stops the campaign until an admin resumes it. Docker and Kubernetes refuse it: the orchestrator updates the image. See [HA.md](HA.md#rolling-update-from-the-web-interface-debrpm).
- **Deployment, prerequisites and refused operations.** See [HA.md](HA.md). Encryption works from any node: see [Private-Key Encryption](#private-key-encryption-kek-and-dek).
- **Restore and cluster maintenance.** A restore from any node first sets a cluster maintenance that every node acknowledges within seconds: until it ends, each node refuses writes with 503 and `Retry-After`, runs no scheduled task, answers 503 on `/health/ready`, and keeps serving reads, OCSP and CRLs. The restore starts once every node with a fresh heartbeat has acknowledged it (or is refused after 30 s, naming the others), and each node serves the restored state after its turn of the rolling restart. `POST`, `GET` and `DELETE /api/v2/system/maintenance` set, show and lift the same maintenance by hand, for a restore with PostgreSQL's own tools. See [HA.md](HA.md#restoring-a-backup).
- **Backups.** Scheduled and manual archives are stored in PostgreSQL, so every node lists and downloads the same ones, and retention runs on the leader only; an archive in the database is lost with it, see [HA.md](HA.md#backups). The certificate files mirrored by renewals and session file cleanup run on the leader only.
- **Per-node tasks.** One task runs on every node, leader or not: `update_result` reports the outcome of an update installed on that node. Settings > Scheduler shows its runs on the node that answers, and Run now runs it on that node; every other task shows the leader's runs and Run now asks the leader.
- **A pass held by another node.** When the expiry alerts or a CA's scheduled CRL are skipped because another node holds their lease (10 and 15 minutes), the leader runs them once more 30 seconds after the lease ends, however many passes were skipped; the run finds nothing left to do when the holder finished.
- **Real-time events without Redis.** Every web worker and the scheduler process write their WebSocket events to the `websocket_relay` table; each worker emits to its own browsers the rows written by others (its own events reach its browsers at once) and reads the table every 2 s. On PostgreSQL a `NOTIFY` on channel `ucm_ws_relay` wakes the workers as soon as a row commits, through one extra connection per worker outside the pool, reopened if it drops. Rows are kept 10 minutes and hold what the browsers receive (event type, ids, names, the user and source IP of a login). With `REDIS_URL` set, Redis carries the events and the table is not used.
- **Scheduled backup.** A run reserves its slot in `system_config` (`backup.last_run`) before writing, so two nodes do not both write it. A run that never concludes (node killed mid-export) is retried after a two-hour lease. The lease is not refreshed while the export runs: an export lasting longer than two hours can be started again by another leader, giving two archives. Archives carry neither `backup.last_run` nor `backup.concluded_run`: a restore keeps the target's own schedule.

### Database Tables

| Table | Purpose |
|-------|---------|
| `users` | User accounts |
| `certificates` | Certificate records |
| `certificate_authorities` | CA records |
| `audit_logs` | Activity audit trail |
| `system_config` | Application settings |
| `certificate_templates` | Certificate templates |
| `acme_accounts` | ACME client accounts |
| `scep_requests` | SCEP enrollment requests |

---

## CA Hierarchy

### A parent whose signature cannot be verified

An imported CA is linked to a parent only when the parent's key verifies its signature. The same holds every time the certificate of a CA changes (import over an existing CA,
installed renewal, restore of a self-signed certificate): the CA moves under the stored CA whose
subject is the issuer name and whose key verifies the new certificate. When none does, the former
parent is kept unless it is provably wrong, the one rule the hourly chain repair also applies to a
link left by an earlier version: the parent's subject is not the issuer name, or the parent holds
the key named by the certificate's authority key identifier and that key does not verify it or is
of another type than the signature algorithm (an Ed25519 signature under an RSA or EC key). A
dropped link is audited as `ca_parent_unlinked`. On both paths, a parent re-keyed since the link
(the certificate names its former key) and a link whose signature cannot be checked are kept, and a
revoked CA keeps its parent, so the revocation stays on the parent's CRL, until a certificate of
another serial number replaces its own. The chain repair keeps a parent confirmed by hand too. An
installed certificate whose subject differs from the CA's former one warns when CAs issued under the
former subject are linked to it: the chain repair drops those links, except for revoked CAs and
parents confirmed by hand. When the
parent's key or signature algorithm is one this server cannot check (SLH-DSA, GOST), the CA is left
without a parent, and neither the hourly chain repair nor a re-import links it.

Its details then name the probable parent: a stored CA whose subject is the CA's issuer and, when
both carry one, whose subject key identifier is the CA's authority key identifier, with the
algorithm that could not be checked. Every import path reports it too (the CA import, the
certificate import, the smart import, the OPNsense import). **Link to this parent** asks for an
explicit confirmation; UCM checks everything again at that moment and refuses a CA that already has
a parent, a parent other than the one proposed and a signature that does not verify. The link is
recorded with who confirmed it and when, and audited (`ca_parent_confirmed`). **Withdraw the link**
removes it (`ca_parent_unconfirmed`) and the CA is proposed its parent again. Both need `write:cas`,
which includes `read:cas` on every CA.

Once linked, the CA follows that parent like any other: it is revoked in chain when the parent is,
the parent's OCSP responder and revocation records find it, and the chain export, EST `/cacerts`,
SCEP `GetCACert` (when the chain is served) and the hierarchy views include the parent. The AIA
files serve the CA's own certificate and are not affected. The hourly chain repair keeps the link;
a re-import or a renewal certificate installed on the CA keeps it while that parent is still the
one proposed, and drops the confirmation otherwise (audited as `ca_parent_unconfirmed`). If a later version can check the algorithm and finds the signature false, the parent no
longer counts for the revocation status, but the recorded link still orders the chains served:
withdraw it.

### Deleting a CA with what it issued

A CA is deleted alone only once nothing depends on it: no sub-CA, no certificate it issued, no
binding (SCEP or Windows enrollment profile, ACME domain, issuance policy, CRL deployment, a setting
that names it). For a CA that issued sub-CAs or certificates, the **Delete** dialog offers **Also
delete what it issued**, with the number of sub-CAs and certificates (#490). Once the name of the CA
is typed, the CA, every sub-CA below it and every certificate these CAs issued are deleted in one
transaction, leaves first: all of them, or nothing when anything refuses. As for one CA or one
certificate, the rows that belong to them (CRLs, OCSP responses, revocation records, deployment
bindings, CA scope entries) are removed and their pending requests closed; the files on disk are
removed after the commit.

- **Rights:** `delete:cas`, and `delete:certificates` on every CA of the tree. A role that holds
  `delete:certificates` on some CAs only is refused for a tree that reaches another one.
- **Refusals:** a binding on any CA of the tree still refuses the whole, and the dialog lists each
  one with the CA it names (the SCEP profiles, Windows enrollment profiles, ACME domains and
  issuance policies by name). Rebind them first.
- **Revocation:** the CRL and the OCSP responder of the deleted CAs stop. Certificates still valid
  are deleted without being revoked: when relying parties must stop trusting them, revoke the top CA
  at its parent before deleting (it cannot be revoked afterwards), or remove it from the trust stores.
  The final revocations already made are kept until each certificate expires, and the dialog says how
  many: a CA imported again with the same name and key takes them back, and its next CRL lists them.
- **CA/Browser Forum mode:** the certificates still valid of a CA of the tree in CA/Browser Forum
  mode are revoked before the deletion, and the dialog says how many. Each one goes through the usual
  revocation (audit entry, webhook, CRL, end of the mTLS sessions it opened) for the reason chosen in
  the dialog, one of those BR 7.2.2 allows for a subscriber certificate (Cessation of operation by
  default). The revocations are committed before the deletion: if the deletion then fails, nothing is
  deleted, the certificates stay revoked and the answer says how many. Certificates of CAs outside the
  mode are deleted as above.
- **HSM:** as for a single CA, a key held in an HSM is never destroyed: it stays in the HSM, and
  UCM keeps its record of the key. It can still sign there, and another CA can use it: delete it on
  the **HSM** page to destroy it.
- **Audit:** each CA and certificate deleted has its own entry (`ca_deleted`, `cert_deleted`), and
  the whole one more (`ca_tree_deleted`), all under the account that asked.

The selection bar of the list deletes CAs without this option. The API is
`GET` and `POST /api/v2/cas/{ca_id}/delete-tree` (see [API_REFERENCE.md](API_REFERENCE.md)).

---

## HSM outages

A CA on an HSM key depends on its module. UCM keeps the outage of one module away from everything else.

- **PIN or credentials refused.** The first refusal suspends the provider on every node, across restarts. For a cloud key service, only an answer that names the credentials as wrong or expired counts: a missing right, a proxy or an identity service that does not answer is an ordinary error, and does not suspend it. OCSP answers `tryLater`, issuance and CRL generation answer `503`, and the last CRL stays published. The suspension ends with a new PIN, token, account or address, or with a successful **Retry**. The audit log records `hsm_provider_suspended`, `hsm_provider_retried` and `hsm_provider_recovered`.
- **Slow or unreachable module.** A call is given up after its time limit (`call_timeout` of the provider, 15 seconds by default). UCM then waits 30 seconds before it tries again, and up to 5 minutes if the outage lasts. A test from the HSM page, or a change of the provider, tries at once. PKCS#11 allows one call at a time here, so a call that never returns holds its module until UCM is restarted, on that node only: the other nodes go on. The exception is a configuration the module has not accepted yet, such as a new PIN, an edited provider or a retry after a refusal: while its first login has no answer, no other node logs in, so that a wrong PIN is not tried twice. The audit log records `hsm_provider_unavailable`.
- **Another key in the module.** UCM verifies each signature with the public key of the CA before it issues anything. After a token was restored or replaced, a different key under the same identifier gives "The key in the module is not the key of this CA", and nothing is issued or published.

Raise the time limit for a module that is slow by nature, such as a smart card or a distant service. Calls to a PKCS#11 module, and those to Google Cloud KMS past four at once, wait their turn, for one minute or for the time limit when it is longer, and up to 200 of them. Azure Key Vault and OpenBao serve many calls at once. A caller that waits keeps no database connection, except when UCM has written or locked part of its work already: an approval, an order for a device certificate, or, on PostgreSQL, the renewal of a certificate whose key UCM holds. Such a caller keeps its connection until the module answers, and waits for its turn for the time limit only.

## Google Cloud KMS keys

In Google Cloud KMS the key of a CA is one version of a key. UCM lists each enabled version as a key of its own, and a CA signs with its version only.

- **Rotation.** A new version made at Google changes nothing for the CA, which keeps the version its certificate names. Sync the keys to use the new version for another CA.
- **Version disabled or scheduled for destruction.** The CA stops signing and the message says why; no other version signs in its place. Enable the version again, or restore it before Google destroys it. Google may still accept a version just disabled for about one minute, in exceptional cases for several hours ([Cloud KMS resource consistency](https://docs.cloud.google.com/kms/docs/consistency)): to stop it sooner, remove the right of the service account to use it.
- **New key.** Google makes a key after it has answered, and UCM waits for it. When it is not ready in time or cannot be read, the message says so and the key stays at Google under its name: sync the keys, then create the CA with **that existing key**. A request for approval that asked for the new key cannot take it: reject it and make it again with the synced key. When the sync does not list the key, UCM deleted it because the CA could not be made: Google keeps its name, so use another key name.
- **Large key ring.** A sync reads for up to one and a half times the time limit of the provider (`call_timeout`), about 22 seconds by default, the keys UCM does not know first. When it says that keys were not read, sync again to go on, or raise the time limit: a key gone from Google leaves the list only after a sync that read the whole ring.
- **Deletion.** Deleting a key in UCM schedules the destruction of its version only. A symmetric key is listed as a whole: deleting it schedules the destruction of all its versions.
- **Algorithm.** A version signs with one digest and one padding. A key made by UCM uses RSA PKCS#1 v1.5 (SHA-256, and SHA-512 for RSA-4096), ECDSA (P-256 with SHA-256, P-384 with SHA-384) or ML-DSA. UCM lists an RSA-PSS version but does not sign with it.
- **Integrity.** UCM checks the CRC32C checksums and the resource name of each signature and public key, asks again up to three times, then refuses the answer.

The service account needs these permissions on the key ring:

| Permission | Used to |
|------------|---------|
| `cloudkms.keyRings.get` | connect |
| `cloudkms.cryptoKeys.list`, `cloudkms.cryptoKeyVersions.list` | sync the keys, and see that a new key is ready |
| `cloudkms.cryptoKeys.get`, `cloudkms.cryptoKeyVersions.get`, `cloudkms.cryptoKeyVersions.viewPublicKey`, `cloudkms.cryptoKeyVersions.useToSign` | sign |
| `cloudkms.cryptoKeys.create` | generate a key |
| `cloudkms.cryptoKeyVersions.destroy` | delete a key |

This follows the published API and its client library; it has not been run against a real Google Cloud account.

## CA/Browser Forum mode

### What the mode does

A CA in the mode signs only what the CA/Browser Forum Baseline Requirements for TLS server
certificates (version 2.3.2) allow: every certificate its key signs, on every path (issue form, CSR
signing, renewal, approval, ACME, EST, SCEP, cross-certificate, OCSP responder), is checked and
linted with pkilint before the signature, and one that breaks a requirement is refused, nothing
signed. In particular the mode refuses:

- certificates other than TLS server ones: client only, S/MIME, code signing, time stamping, no EKU
  (BR 7.1.2), hence the mTLS and TSA certificates of a CA in the mode; nor does its key sign
  timestamp tokens itself: `/tsa` answers `503` and the TSA settings refuse it without a dedicated
  signer from a CA outside the mode; and the SCEP RA certificate (Certificate Request Agent EKU):
  a SCEP profile of a CA in the mode serves without RA, and the preflight names those that have one;
- Windows enrollment (WSTEP), whose Microsoft template extension is outside the subscriber profile;
- a key UCM generated, whatever path brings it (BR 6.1.1.3): the issue form, a renewal with a new
  key, a CSR created in UCM, a CA or HSM key, EST `/serverkeygen`; send a CSR whose key the
  requester generated. A private key imported or uploaded is the subscriber's own and is not
  refused. A key UCM already held when upgrading to 3.7 is presumed generated, its origin not
  recorded before: the subscriber then sends a CSR with a new key. **Renew** generates a new key in
  UCM and is refused: a certificate of a CA in the mode is renewed by signing a new CSR of the
  subscriber, and the issue form selects the CSR when the CA chosen is in the mode;
- weak keys (below), internal names and `.onion` names, and a name whose CAA records do not name
  the CA (below);
- a requested validity beyond the maximum of BR 6.3.2; a duration taken from a template, a profile
  or a default is capped one day under it instead, with a notice.

What the profile only discourages goes through with notices, shown as warnings after the
issuance: the duration capped, and pkilint's warnings (a common name in a DV certificate, for
instance).
Validating domains outside ACME, identities (OV, IV, EV), the CP and CPS, the audits and the
protection of the CA key remain the operator's duties: a CA is not publicly trusted by being in
the mode.

### Turning the mode on and off

In the CA panel, the **CA/Browser Forum mode** section gives the state, the default validation type
and when the mode was turned on; the CA list and the panel mark a CA in the mode **CA/B**.
**Turn on** runs the preflight (`GET /api/v2/cas/{id}/cabf-preflight`) first and lists its findings
by severity, each with its section of the Baseline Requirements and a link to the setting that
corrects it (general settings for the protocol base URL, the ACME settings for the CAA issuer
domain name, the CRL and OCSP page for the distribution points and the CRL, the security settings for the
OCSP response validity): the mode cannot be
turned on while a blocker remains. The first preflight downloads the Debian weak key lists (below).

The default validation type (DV, OV, IV or EV, DV proposed) applies to the certificates whose
template names none, such as ACME without profile, EST and SCEP; a template's type wins. UCM checks
no identity, so choose OV, IV or EV only for what you validated yourself.

**Turn off** is refused for a TLS subordinate of a CA in the mode (BR 1.1): turn the parent's off
first. Turning the mode on or off is audited (`cabf_mode off -> on`).

### Certificates issued before the mode

Turning the mode on changes and revokes nothing already issued. The preflight counts the CA's
active certificates and lints the 200 most recent: the ones the mode would refuse are listed as
issued before the activation. A CA that already claimed to follow the Baseline Requirements must
revoke within 5 days a certificate not issued in accordance with them (BR 4.9.1.1, item 12): that
decision is the operator's, UCM does not take it.

### Refusals in the interface

A refusal of the mode reads `urn:ucm:problem:cabf-refused` with one entry per requirement. The
issue form, CSR signing, renewal, approvals (including SCEP), the overview's renewals and CA
creation list each violation with its section, its text and its code, instead of a single message.

### Creating a CA in the mode

A root created with `cabfMode`, and a TLS subordinate of a CA in the mode (which is in it), enter the
mode at their creation. Before any key is generated, UCM requires a protocol base URL in http
(`protocol_base_url`, or the HTTP protocol port with the server's name) and a CAA issuer domain name
of the CA's own (below): the CA publishes its CRL from the start (BR 4.9.7), at
`<protocol base URL>/cdp/<CA>.crl`, with automatic regeneration on.
The new CA then passes the blockers of the mode's preflight (an HTTP distribution point, an OCSP
validity of 8 hours at least, the CA key) before it is stored. A creation refused answers `400`
(`urn:ucm:problem:cabf-refused`) with each requirement and its section, and stores nothing.

A CA that arrives by another way follows the same rule. An import (Import CA, a certificate import
that finds a CA, Smart Import, OPNsense, a certificate installed on a CA awaiting it) puts a TLS
subordinate of a CA in the mode into it, as does a CSR signed as an intermediate CA; one that holds its
key publishes its CRL and passes the preflight's blockers, or the import is refused with the reasons.
A Smart Import or OPNsense batch is refused whole when one of its CAs cannot enter the mode. A CA in
the mode imported without its key gets one later only when it can publish its CRL: its distribution
point keeps the one an operator set in http, else takes the protocol base URL, and the key is
refused, with the reason, when neither works.

### CAA issuer domain name

A CA in the mode checks CAA (BR 4.2.2.1, RFC 8659) against its own issuer domain names:
`acme_caa_identifiers`, else the configured `acme_public_vhost`, never the host a request names. Without
either, the mode cannot be turned on, a CA cannot be created in it, and a TLS certificate is refused
(`cabf.caa_identity_missing`). While a CA ACME issues from is in the mode (the default ACME CA, an ACME
domain's, or any CA when no default is set), the ACME directory lists those names alone in
`caaIdentities`, and a dns-persist-01 challenge in `issuer-domain-names`, empty when none is set.

### CRL and OCSP

A CA in the mode keeps automatic CRL regeneration on and publishes complete CRLs only, no delta CRL.
A CRL covering subscriber certificates is valid 10 days at most; a root that certifies CAs only
publishes an ARL valid up to 12 months, and a root still holding a valid subscriber certificate, under
any record of its key, publishes the CRL of 10 days. Every CA in the mode, a root included, publishes
a new CRL every 72 hours when it sets no cadence; a cadence above 94 hours is refused. An entry
carries one of the reasons of BR 7.2.2 or none, never `certificateHold`, never an invalidityDate (a
known compromise date becomes its revocationDate); a CA certificate's entry always carries its reason,
`cACompromise` included on the CRL of its root. A CA certificate revoked before the mode without a
reason its CRL would publish blocks the activation: revoke it again with its reason, which keeps the
revocation date; a cross-certificate is revoked again with its reason through the API (`POST /api/v2/cas/{ca_id}/key-certificates/revoke`), as is a certificate a CA replaced. A revocation whose CRL could not be regenerated at once is published at the
scheduler's next pass, the CA shown as **CRL due** until then. An offline CA in the mode still owes a CRL every 4 days: past 94 hours it appears
as **CRL due** in the work queue, and a CRL uploaded for it, signed outside UCM, is checked and linted
as one UCM signs. A certificate on hold left by a restore keeps the CRL
from being signed: the CA appears as **CRL refused** in the work queue until the hold becomes a final
revocation or is lifted. OCSP responses are valid 8 hours at least (the global setting cannot go
lower while a CA is in the mode) and never say a certificate is suspended. A cached response is
signed afresh 8 hours before its nextUpdate and 4 days after its thisUpdate at the latest, or at half
its validity when that is under 16 hours (BR 4.9.10); a revocation drops the cached responses of the
certificate at once.

### Debian weak key lists

A CA in CA/Browser Forum mode refuses the Debian weak keys (CVE-2008-0166, BR 6.1.1.3 item 5),
checked against the lists of github.com/CVE-2008-0166/dwk_blocklists, the source cited by
github.com/cabforum/Debian-weak-keys. Those lists carry no licence, so UCM does not ship them: it puts
them in the data directory, under `cabf/debian_weak_keys/` (`/opt/ucm/data/cabf/debian_weak_keys/`
for the DEB, the RPM and the container image), when a CA enters the mode: turning the mode on, its
preflight, creating a root in it, or a subordinate of a CA in it. UCM downloads the seven files of a
pinned commit, checks the SHA-256 of each against the value fixed in the code, converts them (about
16 MB) and keeps only the result. A download that fails, or a file with another SHA-256, refuses the
activation (`cabf.weak_key_list_unavailable`) with what to do, and installs nothing of that file.
The download goes out over HTTPS to raw.githubusercontent.com and honours the `HTTPS_PROXY` and
`NO_PROXY` environment variables of the service.

Without outbound access, download the seven files elsewhere, check their SHA-256 and copy them, under
these names, into that directory (readable by the service user), then turn the mode on: UCM checks
and converts them without the network. They can be deleted once the mode is on.

Commit `38b221be821e79475bd07063b16d841a7bf4b3cc`, each file at
`https://raw.githubusercontent.com/CVE-2008-0166/dwk_blocklists/38b221be821e79475bd07063b16d841a7bf4b3cc/<file>`:

| File | SHA-256 |
|------|---------|
| `sha256_modulus_2048.csv` | `f034520b265645397a81e068434655758680ac540876c0905555afff64c15c33` |
| `sha256_modulus_3072.csv` | `6406dc95ee84ea5eb6470ad98e50e6af530e75d6145f523a13794787defb98ea` |
| `sha256_modulus_4096.csv` | `12c135281a583e51630a7bafd92beb9fcb74a1fc9eedd6f06cabb9815ed6cae2` |
| `sha256_modulus_8192.csv` | `45ee3fcfb2dc0660a6bfaa9974e135186404c237d8d07416a184f5d4f25b0825` |
| `sha256_xcoord_secp256r1.csv` | `88b7fbe141277cf574e91535676d19111819a01e0ffae12fcbbdee3fac29c752` |
| `sha256_xcoord_secp384r1.csv` | `7fb43df053fec7c572c32fdb65c830fd438faa67f0a44a9b80ef94b32ac1a09b` |
| `sha256_xcoord_secp521r1.csv` | `718cdd86993bcaabbe6ed67d0d9e4683fbd6b5c04fc8a7e7d1eca9c3156c6c47` |

A CA in the mode never signs unchecked: when the lists are missing or unreadable at a signature (a
restore onto a new server, a new HA node, a deleted directory), the node downloads them at that
first check; if it cannot, it refuses every certificate of the CAs in the mode, and waits five
minutes before the next attempt. Each HA node has its own data directory and fetches its own copy: give each
node outbound access, or copy the files onto each before it serves a CA in the mode.

### High availability

The mode cannot be turned on, nor a CA created in it, while a node older than 3.7 runs
(`cabf.cluster_node_version`): such a node would sign for the CA without the checks. Finish the
rolling update first, and do not roll a node back to an older version once a CA is in the mode: UCM
does not detect it.

---

## Renewed Certificates

A renewal writes the new certificate into the record, which keeps its identifier, its deployments and its links. The certificate and key it held become a **previous version**: a certificate of its own, archived, with its serial, its dates and its key, encrypted as before.

- **It is not revoked by the renewal.** NIST SP 1800-16B 5.1.12 asks to revoke a replaced certificate once the new one is installed and working. **Previous version**, under **Enrollment** > **Deployment** > **Automatic renewal**, sets what becomes of it, by default **Revoke it once the new one is deployed**. The same choice is offered at each renewal, and the approver of a renewal reads it.
- **What counts as deployed.** Every deployment of the record sent the new certificate and its reload command succeeded. A paused deployment, or one whose server is disabled, may still serve the previous version: it holds the revocation until it is enabled and delivered, or removed. Once the last deployment is removed, nothing proves the replacement any more: revoke the previous version yourself, or it stays valid until its end. UCM then waits one hour, so that open connections end and a failure can still be seen, and revokes the previous version with the reason `superseded`. An HTTP target, or a target without a reload command, proves nothing: the previous version stays valid until its end.
- **When it happens.** A scheduled task, **Previous versions of certificates**, runs every five minutes on one node. A revocation it could not make is tried again at the next pass, and a CRL the CA could not sign is published by the hourly pass once it can.
- **Where a policy submits revocations to approval**, a renewal does not go round it: an operator can only keep the previous version, then ask for its revocation. An administrator chooses freely, and automatic renewals follow the setting above.
- **Import.** A certificate imported over a stored one of the same subject and issuer takes its record the same way: the replaced certificate and its key become a previous version, kept until its end, since an import revokes nothing. An older certificate never replaces a newer one: the import is refused.
- **ACME client.** For certificates obtained from a public CA, **Revoke old certificate after renewal** decides: on, the previous version is revoked, there and here, once its deployments use the new one, or at once when none can prove it; off, it is kept until its end. A certificate renewed by a Microsoft CA leaves the old one valid.
- **Device renewals** (EST, SCEP, WSTEP, the ACME server) are unchanged: the device holds its keys.
- **How long previous versions live.** Until they are deleted by hand. **Auto-delete expired revoked certificates** removes one that is revoked and expired only when UCM does not hold its key: what was encrypted for a previous version is read with its key only. Deleting the record keeps its previous versions, archived. Backups carry them.
- **Expiry alerts.** A previous version is alerted as "Previous version of", with the date it was replaced, until every deployment was seen using the new certificate. A certificate archived by a SCEP, EST or WSTEP renewal is not alerted; the certificate of a client that renewed over ACME still is.
- **Exposed key.** Do not renew: issue another certificate with a new key, deploy it, then revoke this one with the reason Key compromise. UCM refuses to renew a certificate whose key is recorded as compromised.

Serials an earlier version of UCM revoked at a renewal stay revoked.

## Code Signing

A CI signs Windows programs (EXE, DLL, MSI) with a certificate of UCM. The file stays on the CI and the private key stays in UCM.

1. Issue a **code signing** certificate, RSA 3072 or ECDSA P-256. UCM must hold its key.
2. In **Enrollment > Timestamping**, set a dedicated RSA or ECDSA certificate and enable the service.
3. In **Enrollment > Code Signing**, create a profile with the certificate. By API: `POST /api/v2/code-signing/profiles`. The form checks the 5,000 newest certificates whose key UCM holds: name an older one by API.
4. Open the profile, then **New key**. The key is shown once: store it among the secrets of the CI. Its reference, in the profile, names it for good.
5. Paste in the CI the commands shown with the key. They need `osslsigncode` 2.17 and `jq`:
   ```bash
   set -e
   rm -f setup.req setup.p7 setup-signed.exe
   osslsigncode extract-data -h sha256 -in setup.exe -out setup.req
   base64 < setup.req | tr -d '\n' | jq -R '{profile: "Releases", request: ., file_name: "setup.exe"}' |
     curl -sS -H "X-API-Key: $UCM_KEY" -H 'Content-Type: application/json' -d @- \
       https://ucm.example.com/api/v2/code-signing/sign | jq -r '.data.signature // error(.message)' |
     { base64 --decode 2>/dev/null || base64 -d; } > setup.p7
   osslsigncode attach-signature -h sha256 -sigin setup.p7 -in setup.exe -out setup-signed.exe
   ```
   `curl` must trust the HTTPS certificate of UCM: if a private CA issued it, give that CA in `CURL_CA_BUNDLE`. On a refusal, the step fails with the message of UCM and leaves no signed file.

   Check the result on Windows, or with the root of the signing certificate and the root of the timestamp certificate:
   ```bash
   osslsigncode verify -CAfile root.pem -TSA-CAfile tsa-root.pem -in setup-signed.exe
   ```
   It downloads the CRLs the certificates name. Offline, give them in PEM and turn the download off: `-CRLfile crl.pem -TSA-CRLfile tsa-crl.pem -ignore-cdp`. They are still checked. Before 2.14, `attach-signature` also asks for the CA and CRL files.

**Who signs.** Only an API key created from a profile, with that profile. That key does nothing else. A session never signs, not even an administrator's.

**Timestamp.** Each signature carries one, or is refused. Without **Timestamp the signatures** (`"timestamp": false`), none does: a signature stops being valid when the certificate expires.

**The private key is reserved.** As long as a profile names the certificate, no route gives its key out, and the certificate is not deleted. A copy exported before the profile still works elsewhere: heed the `key_exported` warning. An administrator can export the key again after deleting the profile or giving it another certificate, unless another profile holds that key. The audit log names the certificate.

**Renewal.** Renew the certificate in place: the profile follows it. An expired or revoked certificate signs nothing.

**If a key of the CI leaks.** Revoke it, or **Disable** the profile: both take effect at once. Then open **Its signatures** under the key for what it signed. The search uses its reference, which never changes, while two keys can share a name. By API: `GET /api/v2/code-signing/signatures?key=...&since=...`. If a file should not have been signed, revoke the certificate. The dialog says how many files it signed, how many more it may have, and since when.

**Journal.** Every signature has a line, recorded before UCM returns it. **Maybe signed** (`pending` in the API) means a signature may have been made, but UCM did not return it. It is never counted as signed. The journal is never purged, and a restore never removes nor changes a line.

**After a restore.** A merge keeps a profile disabled here and a key revoked here as they are. A profile renamed here is still the one of the backup: it keeps its name and its keys, and takes the other settings of the backup. One deleted here comes back, under a suffixed name if another took its own. A full replacement puts the profiles and keys back as they were in the backup, even those disabled or revoked since: check them.

The calls and their errors are in the [API reference](API_REFERENCE.md#code-signing).

---

## Short-lived Certificates

### Durations in seconds

Every validity field of a certificate (issue form, CSR signing alone or in bulk, templates, policy
caps, mTLS certificates, ACME profiles, EST, Windows enrollment profiles) takes an amount and a unit:
seconds, minutes, hours, days or years (365 days), days by default. The field recalls the duration
and the end it would have if issued now, to the hour under two days. A duration in days is sent as
`validity_days`, any other unit as the exact `validity_seconds`; the unit is not stored, a saved
duration reads back in the largest unit that divides it (two years saved read 730 days). The bounds
are 60 seconds and an end before 9999-12-31T23:59:59Z: there is no ceiling of ten years. Under a CA
without expiry (outside the CA/Browser Forum mode), Without expiry issues a certificate whose notAfter
is 99991231235959Z (RFC 5280); it is refused under a CA that has an end. Certificate authorities, cross-certificates, serial reissues and the
TSA signer stay in whole days.

UCM backdates notBefore by 15 minutes against clock skew, so a certificate of 60 seconds has a
validity period of 16 minutes, of which 60 seconds lie ahead at issuance. Renewed without a
duration, a certificate shorter than a day keeps its own duration (an hour for an hour); from a day
up it keeps its whole days.

### Compromised keys

Revoking a certificate, a CA, a cross-certificate or an SSH certificate for `keyCompromise` puts its key in
`compromised_keys`, by the SHA-256 of its SubjectPublicKeyInfo. So does `cACompromise` for a CA, a
cross-certificate or a certificate the CA had before; on an end certificate it says that the key of its issuer
is out, and its own key stays usable. No CA of UCM
signs a certificate for a key in it, whatever the request came through, and no request holding one is sent to
a Microsoft CA or an ACME CA. The register is in the backups; a restore only adds to it, and deleting the
certificate or the CA removes nothing from it. The upgrade adds the keys already revoked for one of these
reasons. A certificate still valid on such a key is not renewed, by the schedule nor by **Renew**, even with a
new key: issue another one with a new key, deploy it, then revoke this one for Key compromise. EST, SCEP and
Windows enrollment refuse its renewal too, and EST any request it authenticates.

A certificate of a compromised CA key that UCM did not know yet is refused, unless UCM can revoke it: not expired,
and issued by a CA whose key UCM holds. Attached or imported, it is then kept beside the CA as a cross-certificate,
never served, with a warning. Revoke it from the CA: **Revoke them** on a revoked CA, or **Revoke** on its line.

### Revocation of short-lived certificates

A certificate whose validity period, notBefore to notAfter inclusive, is 7 days or less (604,800
seconds, the CA/Browser Forum "Short-lived Subscriber Certificate") is short-lived. A CA created
since 3.7 issues it without revocation information (RFC 9608): no CRL Distribution Points, no OCSP
pointer in Authority Information Access (caIssuers is kept), and the noRevAvail extension. A
duration of "7 days" requested lasts 7 days and 15 minutes with the backdating and keeps its
revocation information. Certificates for long-lived signatures (time stamping, code signing,
document signing, e-mail protection, content commitment, qcStatements) keep it whatever their
duration, and CAs created before 3.7 keep publishing revocation for every certificate, as their
`short_lived_revocation` flag in the CA API says.

Revoking a certificate without revocation information is possible: UCM stops trusting it (an mTLS
login with it is refused) and it never appears in a CRL; the OCSP responder still answers revoked
if asked, so under a CA UCM signs for the revocation cannot be lifted. The list marks every short-lived certificate **Short-lived**, and the details of such a certificate say that it carries no revocation information. A short-lived
certificate counts as expiring in the last third of its life only (list, filters, counters,
overview), sends no expiry e-mail and keeps its whole compliance validity score; the list and the
details show what is left in hours and minutes under two days.

### Clocks

A certificate of a few minutes leaves no margin at notAfter: keep every UCM node, every client that
renews and every relying party synchronised by NTP. In high availability, configure durations under
a day only once every node runs 3.7: a node of an earlier version reads the day count stored beside
the seconds and issues for a whole day. Renew short-lived certificates through their protocol (ACME,
EST, SCEP, Windows autoenrollment) rather than through UCM's automatic renewal, which runs every 12
hours. A certificate renewed every hour adds 24 rows a day to the certificates and the audit log.

---

## Protocol Administration

### CRL Distribution

Public CDP (HTTP, typically port 8080):

```text
http://your-server:8080/cdp/<ca_refid>.crl
http://your-server:8080/cdp/<ca_refid>-delta.crl   # when delta CRL is enabled
```

**Named URLs (opt-in, per CA):** when a CA is created with *Use CA name in
protocol URLs* (Advanced), CDP/AIA paths use an immutable slug derived from the
CA name (`/cdp/my-issuing-ca.crl`) instead of the random id: easier to
configure manually in relying products. Both forms always resolve; the slug
cannot be changed after creation and reveals the CA name in URLs.

Management UI: **Certificates → CRL and OCSP**, then the CA: its **Publication** tab (regeneration, validity, delta CRL) and its distribution points tab (CDP, OCSP and CA Issuers URLs).

#### Serving protocol endpoints on port 80

CDP/OCSP/AIA clients often expect plain HTTP on port **80**. UCM runs
unprivileged, so it cannot bind ports below 1024 by itself. Three options:

1. **Systemd capability**: let the service bind 80 directly:

   ```bash
   # /etc/ucm/ucm.env
   HTTP_PROTOCOL_PORT=80
   ```

   ```bash
   sudo systemctl edit ucm
   # add:
   # [Service]
   # AmbientCapabilities=CAP_NET_BIND_SERVICE
   sudo systemctl restart ucm
   ```

2. **Reverse proxy**: keep UCM on 8080 and forward `:80 → :8080` for the
   protocol paths (`/cdp/`, `/ocsp`, `/aia/`) with nginx/HAProxy/Caddy.

3. **Docker**: map the port at run time: `-p 80:8080`.

Whichever option you pick, set the CDP/OCSP/AIA URLs on the CA so issued
certificates embed the port-80 form of the URL.

**Regenerate via API** (requires `write:crl`):

```bash
curl -k -X POST -H "Authorization: Bearer $UCM_API_KEY" \
  https://your-server:8443/api/v2/crl/<ca_id>/regenerate
curl -k -X POST -H "Authorization: Bearer $UCM_API_KEY" \
  https://your-server:8443/api/v2/crl/<ca_id>/delta/regenerate
```

#### RFC 5280 profile (what UCM puts on the wire)

| Extension / rule | Behaviour | RFC |
|------------------|-----------|-----|
| **Authority Key Identifier** | Identifies the **signing CA key**: SKI of the issuing CA certificate (fallback: hash of the CA public key if SKI is absent). **Not** a copy of the CA certificate's own AKI (that points at the parent for intermediates). | §5.2.1 (#202) |
| **CRL Number** | Monotonic, non-critical; full and delta CRLs share one number sequence | §5.2.3 |
| **Delta CRL Indicator** | Critical on delta CRLs; `BaseCRLNumber` = last complete CRL | §5.2.4 |
| **Freshest CRL** | Non-critical on complete CRLs when delta+CDP are configured; points at the delta CDP URL | §5.2.6 |
| **Serials** | Entries with serials >159 bits are **skipped** (logged); no silent truncation | §4.1.2.2 |
| **Offline CA** | Cannot regenerate while `ca.offline` | ops |

**Intermediate CAs:** clients that match `CRL.AKI` to the intermediate's SKI will reject a CRL that incorrectly carried the parent's key id. After #202, regenerate CRLs for intermediates so published CDP objects pick up the corrected AKI.

**Verify with OpenSSL** (after fetching PEM from `GET /api/v2/crl/<ca_id>` or CDP):

```bash
openssl crl -in ca.crl -inform PEM -text -noout | grep -A2 'Authority Key Identifier'
openssl x509 -in intermediate.pem -noout -text | grep -A1 'Subject Key Identifier'
# keyIdentifier bytes must match the intermediate SKI, not the parent
```

**Since #204:** IDP omitted on both full and delta (§5.2.4 parity), FreshestCRL guarded when CDP is missing, and `reasonCode` hygiene (`unspecified` omitted; `removeFromCRL` on delta only).

**RFC 5280 profile (issuing CA + CRL):**
- CRL **Authority Key Identifier** identifies the **signing CA** Subject Key Identifier (§5.2.1).
- Base and delta CRLs both **omit** IssuingDistributionPoint (§5.2.4).
- **FreshestCRL** points at the delta URL when CDP + delta CRL are enabled (§5.2.6).
- Reason `unspecified` is omitted; `removeFromCRL` appears only on delta CRLs (§5.3.1).
- Optional revoke field **`invalidity_date`** is emitted as CRL entry `invalidityDate` (§5.3.2).
- Lifting a **certificateHold** (unhold) regenerates the full CRL; with delta CRL enabled, UCM first emits a delta entry with reason `removeFromCRL`. Until the hold is lifted, OCSP and any full CRL generated meanwhile still answer `certificateHold` with the date of the hold.
- A revocation record says whether UCM published it (`revoked_serials.published`): yes when, at the write or since, the CA or a record of its key held its key in UCM (software, HSM or key provider), was offline, or had a delegated OCSP responder whose key UCM holds (bound to it, or given its key later); yes when an external CRL UCM serves lists it, or when UCM told the Microsoft CA or the ACME CA that issued the certificate (or owes the ACME CA the revocation); no under any other CA (an imported public CA); unknown for records older than the column. Only a record that is not published is lifted, by `POST /api/v2/certificates/{id}/lift-local-revocation` (`admin:system`, audited `certificate_local_revocation_lifted`), and only while no record of the CA's key publishes anything, UCM signed no CRL for one of them since the revocation (it may list it), the external CRL UCM serves does not list the serial, and no copy of the certificate comes from a Microsoft CA or over ACME; an unknown one needs `acknowledge_unknown_publication`, and a revoked certificate with no record at all is never lifted (its records may have gone with a deleted CA of the same key). A key revoked as compromised stays in `compromised_keys` after the lift, so UCM never certifies it again. A published revocation is never lifted (RFC 6960 §2.2, RFC 5280 §5.3.1), except a hold through unhold. An external CRL publishes only what it lists: under a CA held without its key, a revocation it does not list is local, and a valid certificate it does not list is deleted without revocation. A CA managed in UCM whose current certificate an uploaded CRL of its issuer lists is revoked for good, as a revocation in UCM revokes it: the record of its issuer, with the date, reason and invalidity date of the entry, and the CAs below it can no longer issue; an entry for an earlier certificate of the CA changes nothing. Listed on hold (`certificateHold`), the CA shows as revoked with that reason and cannot issue while the latest CRL of its issuer lists it; nothing is stored, so a newer CRL without the entry gives issuance back, and one that revokes it for good revokes it. A CA imported after that CRL arrives revoked or on hold. Each CA is audited (`ca_revoked_by_external_crl`, `ca_held_by_external_crl`, `ca_hold_lifted_by_external_crl`) and counted in the upload message. A `removeFromCRL` entry in a complete CRL is ignored and logged as a warning (RFC 5280 §5.3.1). The column travels in backups; a merge keeps a record published when either side says so.
- A revoked certificate stays on the CRL until a complete CRL issued after its expiry has listed it (§3.3), on delta CRLs too.
- Every entry of an uploaded CRL is kept as a revocation, even for a certificate UCM does not hold. If the CA gets its key later, the first CRL UCM signs lists them all, under a higher number (§5.2.3). An uploaded CRL that misses a final revocation UCM knows is refused with the list of what it lacks, unless it is confirmed (audited). While an uploaded CRL cannot be read, UCM signs none for its CA and says so: upload a newer complete one, even if UCM holds the key of the CA. The upload then warns that UCM does not know the revocations only the unreadable CRL listed, and the audit log names that CRL (`external_crl_unreadable`). A certificate that CRL alone had put on hold stays on hold until **Remove Hold**. A serial number longer than 100 digits is left out, with a line in the system log.
- A revocation the CRL served does not list is shown with its cause (CA offline, key not held, HSM that does not sign, signing error) on the certificate, on the CRL page and in the To handle queue. The scheduled CRL task signs the CRL as soon as it can, continues with the other CAs when one fails, and is shown as failed with the names of the CAs it could not sign for.

**Certificate issuance profile:**
- CSR-supplied SKI/AKI extensions are **ignored**; SKI comes from the subject public key and AKI from the issuing CA’s SKI.
- Intermediate CAs inherit parent **AIA caIssuers** (and OCSP) when the parent has AIA/OCSP configured.

Lab scripts (repo root):
- `python3 scripts/lab_crl_openssl_verify.py`
- `python3 scripts/lab_rfc5280_cert_crl_profile.py`

### OCSP Configuration

OCSP responder runs automatically:
- URL: `https://your-server:8443/ocsp`
- Signing: Uses issuing CA's certificate
- Caching: 5-minute response cache

### ACME Administration

Two pages hold ACME: **Enrollment > ACME server** (accounts, orders, domains, EAB credentials, devices, settings of the server UCM runs) and **Enrollment > Public certificates** (the ACME client and its proxy). The former addresses of the client views (`/acme?tab=...`) lead to the second. Read the accounts by API:

```bash
curl -k -b cookies.txt https://localhost:8443/api/v2/acme/accounts
```

### Changing the key of an account at a CA

**Enrollment > Public certificates > CA accounts**, open the account, then **Change the key** in its ⋯ menu. UCM makes a
new key of the type you choose, and the CA puts it in place of the present one (RFC 8555 §7.3.5). The account, its
orders and its certificates stay. It takes the right `delete:acme`, as the deactivation does.

| UCM refuses when | What to do |
|---|---|
| Orders of the account, the ACME proxy's included, await validation: their challenges depend on the key | Wait for them to end, or delete them |
| The CA does not offer key changes (no `keyChange` in its directory) | Add another account |
| The CA refuses the key type | Choose another type |
| FIPS mode is on and the present key is an ML-DSA key its module does not approve: it cannot sign its own replacement | Add another account |
| FIPS mode was turned on during a change to such a key: UCM cannot send it any more | Change the key again a day after that request: UCM makes another key if the CA still holds the present one. Otherwise, turn FIPS mode off to finish the change, or add another account |

Until the change is settled, UCM keeps both keys, and the account shows **Key change**. One goes only when:

- the CA proves that it holds the other: it finds the account by that key, or it answers the change with the account. A
  page, an empty answer or a silence proves nothing. The new key goes only once the CA has refused it too: twice, a pass apart, unless it
  says that the key itself is bad;
- or you decide it, as below.

UCM asks the CA again within about 25 minutes, then at each pass for a day, then every three days. If UCM stops while it
sends the change, the account opens no order for 10 minutes at most; the message says how long.

| The change does not end | What to do |
|---|---|
| The CA holds the present key but never takes the new one | **Change the key** again two days later: UCM makes another key |
| The CA has no account with either key | **Register Account**: UCM asks about both keys again, then finds the account or opens a new one, with the new key unless the CA refuses it. Orders and the ACME proxy open none: they fail until you do |

The audit log has an entry for the request (`acme_ca_account_key_change_request`) and one for its outcome
(`acme_ca_account_key_change`), with the key types and public thumbprints. An archive made before the change holds the
old key, which the CA refuses: after a replacing restore, **Register** opens a new account there. A merge keeps the key
held here.

### Key refused by an ACME CA

When UCM is the ACME client, it generates the key at the end of the order and keeps it until the certificate is
imported. It gives that key up only when the CA refuses the certificate request (`badCSR`, `malformed` or `badPublicKey`)
and, asked again, still reports the order as `ready`: a request the CA takes moves the order on (RFC 8555 §7.1.6), so no
certificate can exist for that key. After an outage, a rate limit or any other answer, the key is kept and the next
attempt sends the same request.

A CA that answers 404 for an order proves nothing either: once its request was sent, the order stays, in the state
**Error**. The same holds for any order a renewal opened and could not finish, whatever the CA answers about it. An answer
that is not the CA's, from a firewall or a maintenance page, changes nothing: UCM reads the order again. If no request was
sent, such an order ends at its expiry, or a week after its creation when the CA gave none.

Automatic renewals run every 6 hours. Without a renewal window from the CA (ARI), nor a number of days shorter than two
thirds of its life in the settings, a certificate is renewed in its last third. One of two days or less is due 15 hours
before its end, and 9 hours after its issue at the earliest: a 24-hour certificate has two tries at least. UCM promises
nothing for a shorter life.

The next automatic renewals treat an order left unfinished this way:

- they wait for it for a day at most, or a week at most when the CA took the request and reports the order as
  `processing`. Neither wait takes more than a third of the time the certificate had left when the order was opened;
- in the last 9 hours of the certificate they wait for nothing, not even the daily pace of repeated failures: another
  order opens, so that a short certificate (24 hours, 6 days) is renewed before its end;
- then they leave it beside and open another order. They still read the old one each time they run;
- a certificate the old order finally brings is imported only if no other order has renewed the certificate since, and if
  it ends later than the one in place. Otherwise the certificate in place is neither replaced nor revoked;
- once three orders wait, another opens only after a third of the time the certificate had left when the newest was
  opened: 34 hours at least, a week at most, or in the last 9 hours of the certificate. Never more than five orders in
  seven days. These are the limits of Let's
  Encrypt for one set of names. A CA that answers neither its directory nor a new order gets none.

A CA may also take hours or days to validate the names. The order of the renewal then stays, with its HTTP-01 file or its
DNS records, and the renewal goes on once the CA reports the order as `ready`. For a day, each renewal asks the CA to
validate it again; then another order opens beside it, within the bounds above. The file and the records are removed once
the order is ready, invalid or replaced, or a week after its creation if it has expired by then.

DuckDNS, Hurricane Electric and FreeDNS hold one TXT value per name: another order would overwrite the value the CA is
looking for. With them, the automatic renewal leaves the value in place as long as for an order in `processing` (a third
of the time left, a week at most) before it opens another order.

These waits and bounds hold for the automatic renewal only. A renewal you ask for, with **Renew** or through the API,
always goes: UCM reads the orders left at the CA, finishes the one that can be, else opens another at once. It stops only
on what the CA answers, such as a rate limit or a refused key, or while another renewal of the same order runs.

An order left this way is removed when a renewal reads it `invalid` at the CA, or 30 days after its expiry at the CA (120
days after its creation when the CA gave no expiry). If no other order has renewed the certificate, UCM reads it one last
time first: when the CA has the certificate, still works on it or gives no ACME answer, the order stays 30 days more. A first
order stays until you delete it: use **Check Status** to read it again. Deleting an order that holds a key it sent is noted
in the audit log.

After `badCSR`, the request is not sent again: only another key finishes the order. `malformed` and `badPublicKey` can
have another cause than the key, so UCM keeps the key: the automatic renewal sends the same request again once a day at
most, and **Send the same request again** does it at once. The order, or the order being renewed, records the problem type, the detail and the key
type (`finalize_problem` in the API), appears among the failures of the overview, and waits for **Choose another key**
under **Enrollment > Public certificates**. After `badCSR`, the scheduled renewal keeps reporting the refusal without contacting the CA.
The first refusal a scheduled renewal meets is sent by e-mail to the recipients of the renewal failures, once until the
certificate is renewed. The `acme_order.renewal_failed` event is emitted at each failure.
CAs name the cause differently: ZeroSSL answers `malformed` to a key type it does not take, and only its detail speaks of
the key. Read the detail first, as `malformed` can have another cause than the key. When a CA answers any other problem
type, the order keeps its key, and a new request with another type is needed.

The CSR sent is kept with the order and travels in backups. Orders finalized before 3.15 have none to show.

In HA, update every node before you choose another key: a node of an earlier release does not read the recorded refusal
and may send the refused type again.

### ACME renewals without approval

A policy that requires approval and governs issuance holds every order of the ACME server, renewals included: an
ACME client that renews by itself then waits for an approver at each renewal, and its certificate expires when nobody
answers. **Don't require approval for ACME renewals**, under **Require approval before issuance** in the policy form
(`acme_renewal_without_approval` in the API), lets a renewal through. It is off by default and on existing policies.

An order is a renewal when the newest certificate UCM's ACME server issued to the same ACME account, for the same
names, under the same issuing CA and the same ACME profile (with the same template), meets all of these:

- its account is active, and the certificate is neither revoked nor on hold;
- it is still valid, and in the last third of its lifetime or in the renewal window UCM announces for it (ARI,
  RFC 9773), whichever starts first: from about 32 days before the end of a 90-day certificate, 100 days before the
  end of a 300-day one;
- neither its order nor the new one asks for dates (`notBefore`, `notAfter`): a client that chooses the dates of its
  certificates chooses when they end, so each of these orders waits for approval;
- the CSR asks for the same subject as the CSR of the previous order (O, OU, C and the others, in the same order). The
  common name (CN) is not compared: it can only be one of the names of the order. The key may change;
- the CSR asks for no more than that previous CSR: no added key usage or extended key usage (what UCM grants by default
  counts when a CSR asks for none; a template that sets them decides alone), the same TLS features (Must-Staple), no
  added `ocspNoCheck`. Asking for less passes;
- it has not exempted another order yet: one certificate lets one renewal through.

Anything else waits for approval as before: a first certificate, a changed list of names, **a client that renews
before that window**, a renewal after the certificate expired, or a case UCM cannot verify: a certificate of the same
names that may have been the newest was deleted, or an issued order of these names was deleted (its account's next
renewal of them then waits). With certificates of a few days, deleting the old ones can hold every renewal for about two
weeks. The `replaces` field of an order grants nothing more. Set the client's renewal lead time
within the window, or let it follow ARI.

The application log says why such an order waits: search for `not exempt from approval as a renewal`. The line names the
order, the previous certificate when there is one and, for a renewal that comes too early, the date from which it is
exempt.

**Traefik** does not read the lifetime of the certificate to choose when to renew: it assumes 90 days, and renews
30 days before the end. For certificates of another lifetime, set `certificatesDuration` (in hours) on the resolver, for
example `certificatesDuration: 720` for 30 days: it then renews 10 days before the end, within the window. Left
at its default, Traefik renews a 30-day certificate at every daily check, and each order placed before the window waits for approval.

Every matching policy that holds issuance must have the option: one without it still holds the order. A policy that
also governs renewals always holds it, and the form then disables the option. The rules (validity, key types, names)
apply as to any order. Turning the option on does not release the requests already waiting: decide them in
**Approvals**. Each certificate issued this way is audited as `acme.order.approval_waived`, with the policy, the previous
certificate and the new one; an order let through and then refused leaves no such entry.

The option concerns UCM's own ACME server only. EST, SCEP and WSTEP requests are held as before, and the orders of the
ACME proxy, issued by the upstream CA, are not subject to approval. Orders of attested devices (see below) never benefit
from it: each of their certificates waits for approval, renewals included.

Backups do not carry the orders of the ACME server. On a server rebuilt from a backup, the first renewal of each
certificate waits for approval, whatever the option.

### ACME device attestation (Apple devices)

**ACME server > Devices** issues certificates to Apple devices that prove, by an attestation of Apple, which device holds the
key (`device-attest-01`, [draft-ietf-acme-device-attest](https://datatracker.ietf.org/doc/draft-ietf-acme-device-attest/)).
The standard is still an IETF draft. The feature is off by default and covers the `apple` attestation format only.

**Setting it up**

1. Choose the issuing CA. A CA in CA/Browser Forum mode is refused: it issues TLS server certificates only. If the CA
   later becomes unable to sign, device orders are refused; no other CA takes over.
2. Choose an ACME profile when 90 days and client authentication do not suit. The template of the profile must grant
   client authentication. The default ACME profile, chosen for servers, does not apply to devices.
3. Add the devices, one by one or from a CSV file whose first line is `identifier,name` (then `san_email` and
   `san_dns` if needed, several names separated by spaces; 1 MB and 5000 devices at most). The identifier is the serial
   number or the UDID, compared character for character: keep its exact case. The name becomes the common name (CN) of
   the certificates: 64 bytes at most in UTF-8, where an accented letter takes two.
4. Turn the service on, and put the ACME certificate payload (`com.apple.security.acme`) in the MDM profile:

| Key | Value |
|-----|-------|
| `DirectoryURL` | the device directory shown in the tab, `https://<host>/acme/device/directory` (https is required) |
| `ClientIdentifier` | the serial number or UDID of the device, as in the list |
| `KeyType` | `ECSECPrimeRandom` |
| `KeySize` | `256` or `384` |
| `HardwareBound` | `true` |
| `Attest` | `true` |
| `Subject` | required by Apple, ignored by UCM |
| `SubjectAltName` | leave out |

The device must reach that address and trust the TLS certificate of UCM: put its root CA in the same profile. If the ACME
server is reached through another name, set the public URL of ACME.

**Several nodes (HA)**. An older node does not know that a device account orders device certificates only. The service
is therefore turned on once every running node is on 3.12 or later: until then the change is refused and the nodes to
update are named. If an older node runs while the service is on (after a restore, or a node brought back), the device
directory answers 503 and takes neither account, order nor attestation until that node is updated or stopped. Do not
run an older node beside device accounts that exist already: it would treat them as ordinary ones.

**What is checked**

- The attestation chains to the Apple Enterprise Attestation Root CA, embedded in UCM, answers the challenge of this very
  order, and names the serial number or UDID the order asks for.
- The device is on the list and enabled, once its attestation is verified and again when the certificate is issued. An
  unlisted device learns it only after its attestation: the list cannot be probed from outside. The refusal and the
  number are in the audit log.
- The key of the certificate is the attested key. Of the request, nothing but that key reaches the certificate; a name
  it asks for that is neither the identifier of the device nor a name of its entry refuses it.

A device whose attestation holds neither serial number nor UDID, which Apple omits under User Enrollment, cannot be
identified and is refused.

**What the device directory is for.** Apple's payload cannot send an external account binding, so this directory asks for
none, even when the ordinary one requires it. An account created there orders device certificates only: no DNS name, no IP
address, no pre-authorization, no use of the ACME proxy. An account created by the ordinary directory never orders a
device certificate.

Anyone who reaches the directory may register an account, so what an account may leave behind is bounded: the rate limit
of the ACME server applies per address (addresses of the local network pass it by default, `RATE_LIMIT_TRUST_LAN`), and
an account holds 10 open orders at most (`rateLimited` beyond). A purge runs every 6 hours: it deletes the orders that
issued nothing once they expire, 7 days after they were placed, then the device accounts older than a day that are left
without any order.

**Afterwards**

- Removing or disabling a device refuses its new orders and the ones still open. The certificates already issued stay
  valid; the removal lists them and offers to revoke them.
- A device may hold several certificates at once: **Revoke old certificate after renewal** does not apply to them.
- Approval policies and policy rules apply, judged on the names UCM sets. If the entry changes between a request for
  approval and the approval, the order is refused and the device orders again.
- A backup carries the list and the settings. A restore puts back the devices as the archive holds them, a device disabled
  or removed since included: check the list after restoring an older archive.

**What is kept of an attestation.** The draft (section 7.3) asks servers to say how they handle attestation data. UCM
reads the serial number, the UDID, the freshness code and the public key, only to authorize the order. It keeps the
SHA-256 fingerprint of the attested key and the format with the order, neither stores nor logs the rest (the operating
system version of the security processor, for example), and shares none of it.

The serial number or UDID an order names is personal data of its own, kept with or without a certificate:

- in the order and its authorization: until the purge that follows the expiry of the order (7 days) when nothing was
  issued; for as long as the order or its account is not deleted when it issued a certificate;
- in the approval request, when a policy held the order;
- in the audit log, for the retention set for that log: without limit by default.

Removing the device from the list erases none of them. The serial number or UDID stays out of the certificate unless **Put the serial number or UDID in
the certificate** is ticked: every server the device signs in to could read it.

### ACME client: HTTP-01 challenges

UCM serves the HTTP-01 file of its own pending orders at
`/.well-known/acme-challenge/<token>`, on the HTTP protocol port (8080 by
default) as well as on HTTPS. The CA always fetches it on port **80** of the
domain being certified, so make that path reach UCM:

- **Reverse proxy** in front of the domain: forward `/.well-known/acme-challenge/`
  to `http://<ucm-host>:8080`.
- **Port 80 on UCM itself**: same options as for CDP/OCSP above (systemd
  capability, or `-p 80:8080` with Docker).

Before submitting a challenge, UCM fetches the URL itself and refuses to submit
when the file is not served; *Force verification* bypasses this check when
UCM's view of the domain differs from the CA's (split-horizon DNS). Automatic
renewal of an HTTP-01 order relies on this hosting: when the URL does not
answer, the new order is left pending with the reason (the next attempt reuses
it), and the failure is recorded in the audit log.

### ACME DNS-01 resolvers

**DNS-01 resolvers**, in **Enrollment > Public certificates > Settings**, chooses where UCM looks up
`_acme-challenge` TXT records, for the client, the proxy and the ACME server:

| Mode | Resolvers queried |
|------|-------------------|
| Automatic (default) | listed resolvers, then the zone's authoritative servers, then 9.9.9.9 / 8.8.8.8 / 1.1.1.1, then the system resolver |
| System resolver only | `/etc/resolv.conf` |
| Listed resolvers only | the list below |

Use a restricted mode when outbound DNS to public resolvers is blocked; the
public-endpoints preflight then skips its public DNS check as well. Entries
are comma-separated IPs with an optional port: `10.0.0.53, 127.0.0.1:5353,
[2001:db8::53]:5300`. API: `dns01_resolver_mode` and `dns01_nameservers` on
`PATCH /api/v2/acme/client/settings`.

These settings apply to UCM only. ACME clients that use the ACME proxy run their
own DNS checks. For per-client setup (certbot, acme.sh, lego, cert-manager,
win-acme, Posh-ACME) and for the resolver limits of those clients, see
[Using the ACME proxy from hosts without DNS API access](integrations/acme-proxy-clients.md).

### ACME client accounts: `preferred_chain` (RFC 8555 alternate chains)

UCM can select an *alternate* chain advertised by the CA via `Link: rel="alternate"` (RFC 8555 §7.4.2). This choice is driven by the `preferred_chain` field on **ACME client accounts**.

**What to put in `preferred_chain`**
- The **trust anchor CN** at the bottom of the target chain (e.g. `ISRG Root X1` for Let's Encrypt gen-Y).
- **Case-insensitive** comparison on the **last certificate's CN** in the PEM: match on **subject CN** *or* **issuer CN** (useful when the CA "shortens" the chain and **omits the root**).

**Constraints / semantics**
- Maximum length: **255** characters.
- Empty value (`""`) or unset: UCM keeps the CA's **default** chain (unchanged behavior).

**Scope (client + proxy)**
- The same registry (`AcmeClientAccount`) backs both the ACME client and the **ACME proxy**.

**API (example)**
- Update via `PATCH /api/v2/acme/client/accounts/<id>` (requires `write:acme`):
```bash
curl -k -X PATCH -H "Authorization: Bearer $UCM_API_KEY" -H "Content-Type: application/json" \
  -d '{"preferred_chain":"ISRG Root X1"}' \
  https://localhost:8443/api/v2/acme/client/accounts/<id>
```

### ACME proxy: setup dialog

**Set up the proxy**, on the **Public certificates** page (`write:acme`), sets up the proxy in four steps. The button of each step says what it saves, with the same API calls as the views of the page, so closing the dialog keeps what was saved and opening it again picks it up.

1. **DNS provider**: an existing provider, or a new one (created, then tested). The manual provider writes no TXT record and is not offered. On a failed test, **Fix** keeps the step and **Continue anyway** moves on.
2. **Domains**: each new zone is tested with that provider, then added. A zone already served by another provider is kept and the proxy uses that provider for it. DuckDNS, Hurricane Electric and FreeDNS hold one TXT value per name: wildcards are off by default for them.
3. **Upstream CA account**: an existing account, or a new one from a preset (Let's Encrypt production by default, Let's Encrypt staging, ZeroSSL, Google Trust Services, HARICA, another CA). The account is tested, created, registered with the CA (its terms of service, when the CA publishes them, must be accepted), then put on the proxy: on `/acme/proxy/directory` when no account holds that path, else on its own path `/acme/proxy/<slug>/directory`.
4. **Clients**: the proxy directory URL and ready-to-copy configurations for certbot, acme.sh and Traefik. When the ACME server of UCM requires EAB, they carry `<EAB_KID>` and `<EAB_HMAC>`, to replace with credentials of **ACME server > EAB credentials**.

### ACME proxy: DNS UPDATE listener (RFC 2136)

**Purpose.** DNS-01 clients such as cert-manager, lego, certbot, acme.sh, win-acme and Posh-ACME can use the ACME proxy without a DNS API token of their own. They send a TSIG-signed DNS UPDATE (RFC 2136) to UCM. UCM checks the TXT value against the pending proxy order. Per-client settings are in [integrations/acme-proxy-dns-update.md](integrations/acme-proxy-dns-update.md).

> **Internal network only.** The listener answers unsigned SOA queries for names of orders (see below). Put it on an internal network or a private address. Never publish it to the internet. Use `UCM_DNS_UPDATE_HOST` and a firewall (or the Helm `dnsUpdate.networkPolicy`) to limit who can reach it. A peer that opens many TCP connections from enough addresses can hold the whole pool of 128 TCP connections, so the listener belongs on the internal network.

**Enable it.** The listener is **off by default**. A restart is needed after every change.

**Reload and restart.** `systemctl reload` (HUP) starts a new worker while the old worker still holds the port. The new worker tries to bind the port again until it succeeds, first after 0.25 seconds, then after a wait that doubles each time up to 1 second (0.5 seconds, then every second). The old worker can hold the port longer than `graceful_timeout` while a long connection (for example the WebSocket of the web interface) is open. When the port is still busy after `graceful_timeout` + 5 seconds (35 seconds by default), UCM logs an error once and keeps trying. The listener starts as soon as the port is free. Another bind error (for example a wrong `UCM_DNS_UPDATE_HOST`) stops the retries, and the log shows it. `GET /api/v2/acme/client/settings` shows `dns_update_listening`.

| Method | Value |
|--------|-------|
| Environment variable | `UCM_DNS_UPDATE_PORT=8053` (`/etc/ucm/ucm.env` natively, container environment in Docker). It wins over the setting. An empty value counts as not set. A value outside 0 to 65535 turns the listener off, with a warning in the log |
| Setting | `acme.proxy.dns_update_port`, API field `dns_update_port` of `PATCH /api/v2/acme/client/settings` |
| Off | unset, or `0` |

The port is 1024 to 65535. It cannot be the HTTPS port, the HTTP protocol port or the TLS-ALPN-01 port of the ACME client. UCM serves UDP and TCP on the same port. `GET /api/v2/acme/client/settings` shows `dns_update_listening` (`true` when the listener runs) and `dns_update_port_effective` (the port the next start uses).

**Bind address.** By default the listener uses the same address as the HTTP protocol port (`HOST`). Set `UCM_DNS_UPDATE_HOST` to bind it to one internal address only.

**Port 53.** DNS clients use port 53 by default. UCM runs without the right to bind port 53, so keep a high port (8053 is the suggestion) and map port 53 to it. The DEB and RPM service units are not changed.

| Deployment | How to map port 53 |
|------------|--------------------|
| Docker | `-p 53:8053/udp -p 53:8053/tcp` and `-e UCM_DNS_UPDATE_PORT=8053`. The image exposes `8053/udp` and `8053/tcp`. The entrypoint refuses a port below 1024 |
| Kubernetes | Helm `dnsUpdate.enabled=true`. The chart creates the separate Service `<fullname>-dns-update` (port 53 to container port 8053; `ucm-dns-update` for the release `ucm`). See the [chart README](../charts/ucm/README.md) |
| DEB, RPM | A firewall redirect on the UCM host, both protocols |

```bash
iptables -t nat -A PREROUTING -p udp --dport 53 -j REDIRECT --to-port 8053
iptables -t nat -A PREROUTING -p tcp --dport 53 -j REDIRECT --to-port 8053
```

Clients on the UCM host itself need the same rules in the `OUTPUT` chain. With nftables or firewalld, use an equivalent redirect. Some clients can send only to port 53 (win-acme), so map the port for them.

**Keys.** A TSIG key belongs to one ACME proxy account. There is no global key.

- Create a key with `POST /api/v2/acme/client/accounts/<id>/dns-update-keys` (also in the web interface). UCM shows the secret **once**. It stores the secret encrypted and cannot show it again.
- The default algorithm is `hmac-sha256`. `hmac-sha384` and `hmac-sha512` are possible.
- Revoke a key with `DELETE .../dns-update-keys/<key_id>`. A revoked key stops working at once (BADKEY). Another `DELETE` removes it. Deleting an ACME proxy account removes its keys; the one chosen as **Upstream CA account** in **Public certificates** > **ACME Proxy** is not deleted before another, or none, is chosen.
- Optional link to an EAB credential (`eab_credential_id`). The key then accepts only values for orders of the ACME account that registered with that credential, so the credential must be used already. A key without the link accepts values for all orders of its proxy account. Revoking the EAB credential revokes the keys linked to it, and deleting the credential deletes them. The audit log has an entry for each key.
- The keys of an account whose ACME proxy is off stay in the database. They do not work (BADKEY). The **DNS UPDATE keys** button stays in the web interface for an account that has keys, with a warning. You can revoke and delete the keys there, but not create new ones: the API answers `409` to a new key for an account whose proxy is off. `GET /api/v2/acme/client/accounts` gives `dns_update_key_count` for each account (keys of any status).
- `last_used_at` of a key shows when it last sent an accepted update.

**What the listener accepts and answers.**

- An UPDATE must be signed (TSIG). An unsigned UPDATE gets `REFUSED`.
- An update adds only a TXT record at `_acme-challenge.<name>`, with the exact value that UCM expects for a pending proxy order of the key's scope. An add needs a pending order.
- The zone section of an UPDATE must be an entry in ACME Domains, a parent of one (not a top-level domain), or a name below one. Every record of the update must be in that zone. A record outside the zone gets `NOTZONE`.
- Deletes always get `NOERROR`, also when the order is gone. A delete can remove one record, the whole TXT set of a name, or all RRsets of a name. `update delete <name>` without a type means all RRsets (RFC 2136 §2.5.3). UCM accepts it for `_acme-challenge` names. It changes nothing, like the other deletes.
- A message with prerequisites gets `REFUSED`.
- UCM stores the expected value when a client fetches the authorization while the challenge is pending or processing. This covers sibling orders (#307).
- **The listener writes nothing to DNS.** UCM still publishes the challenge record through its DNS provider, as for every proxy order. The update only proves that the client holds the right value.
- It answers SOA queries for the zone of an order and for the names between that zone and the challenge name (the zone is the ACME Domains entry for the name). UCM answers the SOA query while a challenge is pending. It also answers for 24 hours after the expected value expires. This is also true after the validation failed or the certificate was downloaded. Clients can then find the zone again when they clean up. Adding a record still needs a pending order. Unsigned and signed SOA queries are answered. A signed query gets a signed answer. The SOA record has fixed values and no host name.
- It refuses every other query (`REFUSED`). It does not recurse and does not serve any other data.
- Over UDP, an answer to a request without a valid signature is never larger than the request. Larger answers are cut (TC) or dropped. A signed request gets a normal DNS answer size. TCP has no such limit.
- Messages larger than 4096 bytes are ignored. The listener also limits the packet rate and the TCP connections, in total and per source (one IPv4 address, or one IPv6 /64 network). Behind NAT or kube-proxy SNAT, many clients can share one source address and one limit.

**Algorithms and time.** UCM accepts only `hmac-sha256`, `hmac-sha384` and `hmac-sha512`. The default algorithm of many clients is `hmac-md5` or `hmac-sha1`. UCM refuses them with `BADKEY`, so always set the algorithm in the client. The clock of the client must be within 300 seconds of the UCM clock, or UCM answers `BADTIME`. UCM also answers `BADTIME` to a request of a key that was signed earlier than the last request it accepted from that key (RFC 8945 §5.2.3, protection against replay). A retransmission of an answered request still gets its first answer.

**Audit log.** Accepted updates, and signed refusals (wrong key, wrong signature, wrong time, wrong value), are written to the audit log (actions `acme.dns_update.accepted`, `acme.dns_update.refused`, `acme.dns_update.rejected`). Unsigned and malformed packets are only written to the application log, sampled. To keep the log usable during a flood, the listener writes at most 120 accepted entries per key per minute, and at most one refusal entry per source address and cause per minute (20 per cause in total). It counts the entries it leaves out and writes the count in one `acme.dns_update.suppressed` entry.

**Troubleshooting.** The client output shows the DNS result code.

| Code | Meaning | What to check |
|------|---------|---------------|
| `BADKEY` | UCM does not know the key, or the key is not usable | Key name (with the trailing dot in some clients), key revoked, proxy account disabled, algorithm refused (`hmac-md5`, `hmac-sha1`: set `hmac-sha256`) |
| `BADSIG` | The signature does not match | Wrong secret (copy it again from the creation dialog), secret not base64, a different algorithm than the key has. win-acme with `hmac-sha384` signs wrongly: use `hmac-sha256` |
| `BADTIME` | The client clock is more than 300 s away from UCM, or the request was signed earlier than the last accepted request of the same key | Synchronize the time (NTP) on the client and on UCM. If the clocks are correct: several clients share one key, or parallel requests arrived out of order. Give each client its own key; the client normally retries |
| `REFUSED` | The request is understood but not allowed | Unsigned UPDATE; value does not match the pending order (new order, new value); no pending order for that name (the client must fetch the authorization first; an add needs a pending order, also when the SOA query was answered); name is not `_acme-challenge.<name>`; record type is not TXT (a delete without a type is accepted for `_acme-challenge` names); the message has prerequisites; for a query, no order covers the name (the order is pending, or its expected value expired less than 24 hours ago) |
| `NOTAUTH` | The zone is not served | The zone section is not an ACME Domains entry, a parent of one, or a name below one |
| `NOTZONE` | A record of the update is outside the zone of the message | Every record must be in the zone. The client sent a zone and a record name that do not fit |

If the client times out and gets no answer, check the port mapping, the firewall, `dns_update_listening`, and that the client uses UDP and TCP on the right port. UCM does not answer a packet that is shorter than a DNS header, larger than 4096 bytes, has too many records, or is itself a response.

The client message can differ from the name of the code:

- A TSIG error (`BADKEY`, `BADSIG`, `BADTIME`) has the code `NOTAUTH` in the message header and the TSIG error in the TSIG record (RFC 8945). A zone that is not in ACME Domains also gives `NOTAUTH`. cert-manager and lego use the Go library `miekg/dns`, which shows all of these as `bad authentication`. Use the audit log to find the cause: a TSIG error is `acme.dns_update.rejected`, a zone error is `acme.dns_update.refused` with the reason `not_authoritative`.
- `nsupdate` (acme.sh, Posh-ACME) first sends a signed SOA query. With a wrong secret, UCM answers `BADSIG`, and `nsupdate` then asks again without a signature. The final message can be `REFUSED` or `could not reach any name server`. Set the zone (`NSUPDATE_ZONE` in acme.sh, `DDNSZone` in Posh-ACME) to skip the SOA query and see `BADSIG` directly.

The audit log entry gives the cause in the field `reason` of its details:

| `reason` | Meaning |
|----------|---------|
| `badkey`, `badsig`, `badtime`, `badtrunc` | TSIG check failed (action `acme.dns_update.rejected`). A malformed TSIG record is only in the application log |
| `no_pending_order` | No pending proxy order of the key's scope expects a value for this name |
| `value_mismatch` | A pending order exists for the name, but the TXT value is different |
| `type_not_allowed` | The record is not TXT, or the name does not start with `_acme-challenge` |
| `not_authoritative` | The zone is not in ACME Domains (`NOTAUTH`) |
| `prerequisite`, `not_in_zone`, `format` | The message has prerequisites, a name outside its zone, or a malformed update section |

### SCEP Administration

**SCEP setup**, on **Enrollment > SCEP and MDM**, connects Microsoft Intune (Windows, iOS/iPadOS), another MDM or a network device in one dialog: the Entra app registration for Intune, created then tested, the profile with its CA, template and challenge (generated by default, 30 days at most under the global challenge validity), then the values to report on the other side: the URL for each platform, the Root Certificate and its SHA-1 thumbprint, the template's key usages and validity, the trusted certificates as DER `.cer` and, for a device, a Cisco IOS snippet. Enabling SCEP and changing the challenge validity are global settings, offered there and saved only on a click. **Values to report**, in a profile's detail, shows the sheet of any profile.

A renewal is a RenewalReq, or a PKCSReq signed by a valid certificate issued through the same SCEP endpoint: both are checked as renewals (subject and SANs kept, signer not revoked, expired, superseded or of a Windows enrollment profile, its key not revoked as compromised) and replace the old certificate, a PKCSReq still needs the endpoint's challenge, expired or not, and Intune-bound profiles treat a PKCSReq as a new enrollment. The renewal carries no extended key usage the certificate it renews lacks: what the request asks beyond is left out, and a request that asks for none of them is refused (`badRequest`); the usages of the profile's template, when it sets some, are issued instead. Each certificate issued or renewed without manual approval is audited (`certificate.issued`, `certificate.renewed`) with the profile and whether the request was encrypted to the RA or to the CA; a renewal of a certificate stored here, refused once the request is authenticated (renewal checks, policy, names, issuance), is audited (`certificate.renewed`, failed) with the reason, as on WSTEP.

The challenge password of the address without a profile (`/scep/pkiclient.exe`) is in the details of **Default profile**, for the CA chosen in **SCEP and MDM > Settings**. Pending requests are in the **Requests** tab, or via API:

```bash
curl -k -b cookies.txt https://localhost:8443/api/v2/scep/requests?status=pending
```

### EST Administration

EST (RFC 7030) is configured in **Enrollment > EST > Settings**:

1. **Enable EST** and select the issuing CA
2. **Authentication**: Configure client authentication (HTTP Basic or TLS mutual auth)
3. **Endpoint**: `https://your-server:8443/.well-known/est/`
4. **Operations**: Simple enroll, re-enroll, CA certs distribution
5. The page counts the certificates issued and the requests refused, with the last operation and the last failure; the audit log has the detail
6. **Names a certificate may request**: what a device authenticated by its certificate alone may obtain
   - **Its own** (default): only names the presented certificate carries (subject attributes and subject alternative names of every type), and no extended key usage it lacks: a client certificate never becomes a server certificate. Anything else is refused with `403`, and the audit log names the certificate, what it asked and why it was refused.
   - **Any name**: a single device certificate can then obtain a certificate for any name. A first enrollment with a manufacturer certificate (IDevID) needs it, because the device asks for a name that certificate does not carry.
   - A first enrollment or a server key generation that carries the EST password, with or without a certificate, asks for any name.
   - A re-enrollment (`/simplereenroll`) keeps the subject and the alternative names of the certificate it renews, whatever the setting and with the password too.

Whatever this setting, a client certificate is refused once it is revoked, on hold, expired or replaced by its renewal, and when it signs in to a UCM account that is disabled or was itself disabled for sign-in. A request held for approval is checked again on approval.

### Discovery Administration

Configure certificate discovery under **Certificates** > **Discovery**:

1. **Analyses**: Create scan profiles (the page's analyses) with target hosts and IPv4 ranges, port lists, and scan options
2. **Scheduling**: Enable scheduled scans with configurable intervals
3. **Found certificates**: View discovered certificates, filter by state, analysis or search
4. **Quick scan…**: One-off scans without creating an analysis
5. **SNI support**: Enable SNI for virtual host scanning
6. **Run history**: The outcome of each host of a run, with its error, as a list to filter and export

Results are written while a scan runs, so a scan cut short (a restart, a node lost) keeps the hosts and certificates it had read. A host whose answer the database refuses is an error of that host alone. The list of hosts is kept for the last ended run of each analysis, the last 20 ended quick scans and the running ones; the count of each outcome is kept with every run.

Name lookups made in number (scans, reverse DNS names, the SSL Checker) run on threads of their own in each worker process, at most 100 at once for the scans, so names that do not answer never hold up those of ACME, webhooks, e-mail or LDAP. A scanned name that does not resolve within 15 seconds counts as an unknown name, for that host alone.

### Windows Autoenrollment (XCEP/WSTEP): Kerberos/SPNEGO

Configure under **Enrollment → Windows** (administrators): the **Automatic enrollment** tab holds the profiles and the switches shared by all of them, the **Active Directory** tab the connectors and the **Microsoft CA** tab the connections to AD CS. Policy discovery (XCEP) and issuance (WSTEP) work out of the box for the username/password binding, and policy discovery and renewal for the certificate binding (see [renewal](#windows-enrollment-profiles-renewal)). The **Kerberos** binding, used for silent GPO autoenrollment, needs one extra server-side dependency that is deliberately **not** installed by default: `pyspnego`'s `kerberos` extra pulls in `gssapi`, a C extension that requires the system's Kerberos development headers to build. Installing it by default would break `pip install -r requirements.txt` on hosts without a compiler or `libkrb5-dev`, so it's opt-in.

If the Kerberos section shows "Kerberos library not available", install the extra in the same Python environment UCM runs in, then restart the service:

```bash
# Debian/Ubuntu
apt-get install -y libkrb5-dev build-essential python3-dev
pip install pyspnego[kerberos]

# RHEL/Rocky/Alma
dnf install -y krb5-devel gcc python3-devel
pip install pyspnego[kerberos]
```

For a DEB/RPM install, run `pip install` inside `/opt/ucm/venv`, which belongs to root (e.g. `sudo /opt/ucm/venv/bin/pip install pyspnego[kerberos]`); a package upgrade reinstalls it, and also installs it in place of a `requests-kerberos` or `pykerberos` (from `pywinrm[kerberos]`) added by hand to a 2.x venv. The Docker images ship it.

```bash
systemctl restart ucm
```

In FIPS mode the binding follows the rule of the Microsoft CA connections below: the service key decrypts each client ticket in the Kerberos library, so both Kerberos endpoints (XCEP and WSTEP) answer `503` and the policy stops offering the binding unless UCM accepts that library: on RHEL only with the `FIPS:AD-SUPPORT` crypto subpolicy (Red Hat asks you to consult your FIPS auditor before enabling it), and a recent krb5 there computes its HMACs in a private OpenSSL context outside the module, so the choice rests on what your auditor accepts. With the Docker images, whose library does its own cryptography, renew certificates through the Certificate policy (`/ADPolicyProvider_CEP_Certificate/service.svc`, mutual TLS against the profile's CA) and enroll the first time over the UsernamePassword binding; the profiles show the reason, and the FIPS readiness check lists the profiles the binding serves (enabled, with a realm and a key for it, in their own keytab or the served file) under `kerberos.acceptor_outside_fips`.

Once installed, `gssapi`, `krb5` and `spnego` are importable (the check requires all three: `gssapi` alone is not enough) and the warning clears without any further configuration. The same extra serves the Kerberos authentication of a Microsoft CA connection (certsrv and the WinRM admin channel); `requests-kerberos` and `pykerberos` are no longer used.

### Microsoft CA connections: Kerberos

A connection with the **Kerberos** method signs in to the CA web enrollment (`/certsrv`), and its WinRM admin channel with the Kerberos transport, through python-gssapi (the `pyspnego[kerberos]` extra above, shipped in the Docker images).

- **Its own credential.** With a keytab (`kerberos_keytab_path`), each connection gets its tickets from that keytab alone, into an in-memory ticket cache of its own: two connections of two principals or two forests never share a ticket, and nothing goes through the process' ticket cache or `KRB5_CLIENT_KTNAME`. The tickets are kept while the keytab file and the principal stay the same; a keytab replaced, moved or removed, or another principal, takes effect at the next request, and a removed keytab fails at once. Without a keytab, the connection uses the tickets the service account holds (`kinit`, the default cache).
- **Failures say why.** A Kerberos sign-in that fails (wrong key in the keytab, principal missing from it, no KDC reachable, a ticket the CA refuses) answers `400` with the cause, `Kerberos sign-in failed: Preauthentication failed` for instance, for signing, renewal, the poll of a pending request, the template list and both connection tests, and UCM records nothing. A refusal before the CA answers leaves nothing on the CA either; an answer that fails mutual authentication (the server cannot prove it is the CA) comes after the CA received the request, so the error of a signing or renewal then adds `the CA may hold the request`: check it on the CA before submitting again.
- **FIPS mode.** Kerberos runs its cryptography in the Kerberos library: in FIPS mode a Kerberos sign-in (certsrv and the WinRM channel, whose messages it also encrypts) is allowed only when the `libk5crypto` UCM has loaded is linked to the system OpenSSL (`libcrypto` among its dependencies), that OpenSSL is in FIPS mode, and the library derives the keys of the AES-SHA1 encryption types Active Directory uses (a test vector of MIT krb5); it is otherwise refused with `400` and the cause (the library that does its own cryptography, its OpenSSL outside FIPS mode, the derivation that fails, KRB5KDF served by no provider). Those keys need KRB5KDF (RFC 3961), outside the approved functions. On RHEL with the `FIPS:AD-SUPPORT` crypto subpolicy (Red Hat asks you to consult your FIPS auditor before enabling it), as with a krb5 rebuilt on OpenSSL with the `default` provider active for the whole process, KRB5KDF comes from that provider: UCM accepts it, and the readiness check warns under `kerberos.krb5kdf_default_provider` that KRB5KDF and any explicit non-FIPS request of the process then run outside the module; a module that serves KRB5KDF without approving it is warned of under `kerberos.krb5kdf_not_approved`. The choice rests on what your auditor accepts. Before the switch, the check warns under `kerberos.krb5kdf_unjudged` that this is judged only in FIPS mode: run it again after the switch. The Docker images' library (Debian) does its own cryptography: there, use certificate or Basic authentication and turn off the WinRM channel. A krb5 rebuilt outside the distribution packages (on Ubuntu, for instance) is not supported: its security updates are yours to apply. The FIPS readiness check lists the refused connections under `msca.kerberos_outside_fips`. The library judged is the `libk5crypto` that python-gssapi's extension reaches through `libgssapi_krb5`, each found among the files the process has mapped; a library UCM cannot trace this way is refused too. The verdict is kept for the life of the process once those files were read, as the loaded code no longer changes; a file that could not be read is read again at the next sign-in.

### Windows enrollment profiles: one per realm

A **profile** is the enrollment setup of one Active Directory realm: its issuing CA and policy CA, the templates it offers, its AD connector, its keytab and its required AD group. One profile per realm (each AD domain is a realm): N realms need N profiles. One profile is the **default**: it cannot be deleted while another profile remains (disable it instead), and the UsernamePassword binding is served by it alone. The last profile, default or not, is deleted like any other (see [withdrawing Windows enrollment](#withdrawing-windows-enrollment)). The shared UsernamePassword accounts (`xcep_username`, `xcep_password`, `wstep_username`, `wstep_password`) therefore belong to the default profile: the API refuses them on any other profile (400) and the editor shows them for the default one only. A new installation has no default profile until one is designated. While no profile is the default, the profile editor offers **Default profile**, on a new profile or a saved one, and shows the shared accounts as soon as it is checked; the API takes `"is_default": true` in the same case, on `POST /api/v2/windows-profiles` or `PUT`/`PATCH /api/v2/windows-profiles/{id}`. Once a profile is the default, the box is no longer offered and the API refuses another designation with 409 naming the default profile; of two designations made at the same moment, one wins and the other gets that 409. The default is neither withdrawn nor moved to another profile this way (`"is_default": false` on it is refused with 409). The import of a keytab held by a 2.x installation at its first start also makes one, and an installation upgraded from 2.x already has one.

- **Routing.** A Kerberos request is served by the profile whose realm is the realm of the authenticated principal, compared exactly and case-sensitively, as a KDC does (RFC 4120). Realms are stored in capitals (`CORP.EXAMPLE`); two profiles cannot hold the same realm. There is no fallback: the default profile never serves the realm of another profile. The Certificate bindings, policy discovery (`/ADPolicyProvider_CEP_Certificate/service.svc`) and renewal, are served by the profile recorded on the presented certificate (see the renewal section below).
- **One keytab per profile, one file for the acceptor.** Upload each profile's keytab in its editor (or `POST /api/v2/windows-profiles/{id}/keytab`). UCM composes the entries of every profile's keytab into the single file the Kerberos acceptor reads, and rewrites it whenever a keytab is uploaded or a profile that held one is deleted; there is no file to merge by hand. Every entry must be `HTTP/<SPN host>@<realm of the profile>`; the editor lists the entries of the selected file by realm before it is stored, and the server refuses a file with an entry outside the profile's realm (400). Set the realm of each profile yourself: Kerberos is refused for a profile without one, and the realm that a profile left empty takes by itself (that of its enabled connector, else of the SPN, else the single realm of its keytab) is only a convenience for an upgraded installation.
- **One SPN for all profiles.** The service principal name is a shared setting (**Windows → Automatic enrollment**, shared settings, `kerberos_spn`): `HTTP/ucm.example.com`, with or without `@REALM`. Its service and host are the same in every forest, so each forest resolves that name to its own service account and issues its own key; the realm is told apart by the key, not by the name. The same switches (XCEP, WSTEP, Kerberos) apply to all profiles.
- **Disabled profiles keep their keys.** A disabled profile's keys stay in the composed file, so that its machines authenticate and are refused by realm, and audited, instead of failing with a bare 401.

#### Setting up a forest, step by step

**Add a forest**, in **Windows → Automatic enrollment**, runs these steps in one wizard of five steps (shared settings, AD connector, profile, keytab, stations): it composes the domain controller commands from the service name, the realm and the service account typed, uploads the keytab after a dry run, and describes the GPO and the checks of a station. The steps below do the same by hand.

Before the steps:

- **The clients trust the HTTPS certificate of the server.** The enrollment URLs are built from the address the client used to reach UCM, so enroll over the HTTPS URL of the server and make the clients trust the CA that issued its certificate.
- **Switching WSTEP reloads the TLS listener.** Enabling or disabling WSTEP in the shared settings reloads the listener, which reads the TLS behavior as it loads: the gunicorn master replaces its workers without the service or the container stopping. The API answers `listener_reload` (`failed` with the reason when the reload could not be asked for); in HA a rolling restart of the nodes is requested.
- **Computer certificates need machine templates open to autoenrollment.** A request from a computer account is served by templates of a machine type (web server, VPN server, VPN client, OCSP signing); a template whose subject is built from the user's directory entry is refused to computers (`is issued to users, not computers`). Offer at least one machine template with automatic enrollment enabled in the profile, or the machine context finds nothing to enroll.

1. **Install the Kerberos library** (above) once per UCM, then enable Kerberos and set the SPN in the shared settings. Windows clients must reach UCM by the host name of that SPN.
2. **Create the AD connector** (**Add connector**, in **Windows → Active Directory**): servers, bind account and a base DN that names the domain with DC components (`DC=corp,DC=example`). The realm of the forest comes from it. **Test** the connector: the domain SID is read then.
3. **Create the service account and register the SPN** in the forest, on a domain controller in PowerShell as a domain administrator: `New-ADUser -Name svc-ucm -SamAccountName svc-ucm -AccountPassword (Read-Host -AsSecureString -Prompt 'Password') -Enabled $true -PasswordNeverExpires $true -CannotChangePassword $true -KerberosEncryptionType AES256`, then `setspn -S HTTP/ucm.example.com svc-ucm`, then `ktpass /out ucm-CORP.EXAMPLE.keytab /princ HTTP/ucm.example.com@CORP.EXAMPLE /mapuser svc-ucm@CORP.EXAMPLE +rndPass /crypto AES256-SHA1 /ptype KRB5_NT_PRINCIPAL`. ktpass gives the account a random password and rewrites its UPN to the service name, so the account serves this one service; it prints the key in clear, so keep its output private, and each run changes the key (upload the last file). For an account that must not be modified, use `ktutil` with the salt read from the KDC (the wizard gives the commands). The keytab of each forest holds only that forest's key.
4. **Add the profile** (**Add profile**, in **Windows → Automatic enrollment**): name, realm in capitals, the connector of step 2, the issuing CA, the templates to offer, and optionally the AD group the requester must belong to, which replaces the one the template requires. Membership counts at any depth and includes the requester's primary group (`primaryGroupID`, which Active Directory leaves out of `memberOf`): Domain Users for a user account, Domain Computers for a computer account, or a group that contains it.
5. **Upload the keytab** of step 3 in the profile. The checklist of the editor turns green once the realm, issuing CA, keytab, connector and templates are set; the list flags a profile whose keytab is missing, whose connector fails, or whose realm differs from the domain of its connector.
6. **Repeat** steps 2 to 5 for each forest. No trust between the forests is needed, and a profile only serves its own realm. In a forest, only the domain whose account holds the SPN is served, and clients of the forest's other domains are refused (see below). Domains linked by trusts and child domains of a forest have not been tested.
7. **Check** from a domain-joined client of each forest: `Get-Certificate -Url <Kerberos policy URL> -Template <template>`, or wait for the GPO. Automatic enrollment needs the Windows autoenrollment policy enabled on the client (group policy **Certificate Services Client - Auto-Enrollment**) and the box **Enable for automatic enrollment and renewal** checked on the UCM entry of the enrollment policy servers: with the policy server registered but that policy or that box off, Windows asks for nothing: no request reaches UCM, and no error on either side. A GPO that sets the enrollment policy servers and names UCM alone replaces the list of the clients: the Active Directory enrollment policy (`ldap:`) is no longer used while it applies, and autoenrollment from the AD CS CA of the forest stops. To keep both, list the entry **Active Directory Enrollment Policy** in the GPO next to UCM.
8. **Requests built by a script.** The autoenrollment request, signed with SHA-1 inside its CMC envelope, is served; a PKCS#10 sent alone and signed with SHA-1 (the default of `certreq -new` with a CSP) is refused (`CSR signed with an unsupported hash algorithm (sha1); use SHA-256 or stronger`). Put `HashAlgorithm = sha256` in the `certreq` INF file.

The CA that Kerberos clients see is the policy CA of the profile that serves them; the policy and enrollment URLs are the same for every profile. The policy identifier and the template identifiers that clients cache belong to the profile: they are set when the profile is created and never change, so changing its policy CA or issuing CA does not change them, and a request naming a template identifier announced before the change is issued by the new CA. Windows keeps the policy it read for up to 8 hours (`nextUpdateHours`): until it reads it again, `certreq` still shows the former CA, while the new CA issues. Two profiles never share a policy identifier, even on the same CA. The default profile of an installation upgraded from 2.254 keeps the identifiers 2.254 served (derived from its XCEP CA, or from its WSTEP CA when XCEP had none), and a backup carries them with the profile.

#### When a request is refused

| Case | What the client gets | Where the reason is |
| --- | --- | --- |
| No keytab of any profile holds a key for that realm (no profile, or its profile has no keytab and no other keytab carries its realm) | A 401 Negotiate challenge: the client's authentication fails and nothing reaches the profile logic | The service log only (`no key for this realm`), **no audit entry**. For a profile that exists, `kerberos_refusal` in `GET /api/v2/windows-profiles/{id}` says `no key for realm ...` |
| The keytab holds keys of that realm, but not the key version of the ticket (the account's password was reset after the keytab was made, by a second `ktpass` for instance) | A 401 Negotiate challenge; Windows shows `0x803d0005` | The service log only (`uses key version N, newer than the keytab (M): the keytab is older than the key of the KDC`), no audit entry: upload a new keytab |
| The keytab holds keys of that realm, but none for the service principal the ticket names (the client asked for an alias or another name whose SPN sits on another account) | A 401 Negotiate challenge | The service log only (`no key for principal HTTP/...@REALM in the keytab`), no audit entry: register the SPN on the account of the keytab, or add that account's keytab |
| The ticket uses a key version older than any in the keytab (the client still holds a ticket from before the keytab was replaced) | A 401 Negotiate challenge | The service log only (`the client holds a ticket of an older key`), no audit entry: run `klist purge` on the client, or wait for its ticket to expire |
| The client realm differs from the realm of the key that accepted the ticket | A 401 Negotiate challenge | The service log only (`client realm ... does not match the realm ... of the key that accepted it`), no audit entry |
| A key of that realm is served but no profile has the realm (a keytab that carries several realms, or a keyed profile whose realm is not set), the profile is disabled (its keys stay in the composed keytab), or the principal names no realm | HTTP 400 with the SOAP fault `The requester's realm is not served` | The audit entry `windows_enrollment.refused` |
| The profile has no realm (the default profile after an upgrade that could not name one) | Kerberos is not advertised in the policy and is refused | The profile screen, `kerberos_refusal` in `GET /api/v2/windows-profiles/{id}` |
| A Kerberos request that names no template (certificate template extension, by OID or name) and whose Extended Key Usages match none the profile offers, as AD CS refuses it (`CERTSRV_E_NO_CERT_TYPE`); the policy announces each template's extension for CertEnroll to copy into its request. The renewal of a certificate that carries no template extension (issued before 3.0) is still served when that certificate is valid, was issued by Windows enrollment under the same profile and belongs to the requester (its SID, else its subject or the computer's `dNSHostName` in the directory); held for approval, it is checked again at the approval and refused once that certificate is revoked, renewed or expired meanwhile: the client must then send a new request. Only a request built by hand reaches this renewal (`certreq -new` with `RenewalCert` in the INF, then `certreq -submit`): CertEnroll with a policy server refuses to build it (`CERTSRV_E_NO_CERT_TYPE`, `0x80094801`), so autoenrollment does not renew such a certificate | HTTP 400 with the SOAP fault `The request names no certificate template and its Extended Key Usages match none this profile offers`; when its Extended Key Usages fit only a template of another key type, the fault names that template's key instead (`Template '<name>' issues <key> keys, not <key>`) | The audit entry `windows_enrollment.refused` |
| The AD connector cannot resolve the requester (no such account, or an account without `userPrincipalName`), or the requester is not in the AD group of the profile (or of the template, when the profile sets none) | A SOAP fault on issuance, whose text says which, whatever the shape of the request: the naked autoenrollment request (empty subject, no SAN) gets the directory's reason, not a reproach about its subject | The service log and the audit entry |

Windows shows its own error for a SOAP fault (for example `WS_E_ENDPOINT_FAULT_RECEIVED`, `0x803d0013`), never the text of the reason. To find the reason of a refusal that reached the profile logic, open **Governance > Activity** and filter on the action `windows_enrollment.refused` (resource type `windows_profile`): its details give the binding (CEP or CES), the source address, the reason, the principal, its realm and the profile. EST and SCEP renewals refused for a Windows profile certificate are audited under the same action. The audit log is not the whole story: a realm without key (first row) leaves no entry, and neither does a renewal with the TLS client certificate that the listener refuses during the TLS handshake (see the renewal section): for those, read the client (the `certreq` output and the Windows event log) and the service log.

### Windows enrollment profiles: renewal

Every certificate issued over WSTEP (Kerberos, UsernamePassword, Certificate binding, deferred approval) records the profile that issued it. A `wstep` certificate recording none, issued before profiles existed, belongs to the default profile.

- **Certificate binding.** The renewal is served by the profile recorded on the presented certificate, under that profile's issuing CA, whatever the state of the default profile. It is refused when that profile was deleted or is disabled, when the certificate was not issued through Windows enrollment, or when it comes neither from the profile's issuing CA nor from a former CA the profile lists (see **Change of the issuing CA** below). Each refusal of a certificate stored here is audited (`certificate.renewed`, failed) with the profile and the reason; the renewed certificate records the same profile.
- **Policy discovery by certificate.** `/ADPolicyProvider_CEP_Certificate/service.svc` gives the policy to a client that authenticates with its TLS client certificate, under the rules of the Certificate binding: the certificate is stored here, was issued through Windows enrollment under an enabled profile, is not revoked, expired or superseded, and comes from the profile's issuing CA or a former CA it lists. The client reads the templates of that profile, announced for key-based renewal: this URL renews only. The renewal keeps the subject and SAN of the certificate, signs the request with its key, and Windows archives the old certificate. A refusal of a certificate stored here is audited (`windows_enrollment.refused`); a client without a certificate is only logged. When the issuing CA of the profile is revoked, itself or up its chain, this URL, the Kerberos URL and the UsernamePassword URL answer `503` naming that CA instead of the policy, and audit the refusal. In the GPO (**Certificate Services Client - Certificate Enrollment Policy**), add this URL with the authentication type **X.509 Certificate** and priority 1, next to the URL of first enrollment (Username/Password or Kerberos) with a higher number such as 10: Windows tries the lowest number first. This URL serves the policy of the profile recorded on the certificate, the Kerberos URL that of the requester's realm and the UsernamePassword URL that of the default profile only, so outside the default profile this URL and the UsernamePassword URL give two policy identifiers. It needs what the TLS renewal needs (next point): mTLS on, or a reverse proxy that requests the client certificate on this path and forwards it (`SSL_CLIENT_CERT` with `SSL_CLIENT_VERIFY=SUCCESS`) from a trusted proxy address; without either, every client is refused, and the settings tab warns while mTLS is off. In HA it needs no address affinity. For autoenrollment to use this URL, Windows needs: the group policy **Certificate Services Client - Auto-Enrollment** enabled, with both **Renew expired certificates, update pending certificates, and remove revoked certificates** and **Update certificates that use certificate templates** checked; the box **Enable for automatic enrollment and renewal** checked on this URL's entry and on the entry of first enrollment; the same policy ID on this URL's entry and on the entry of first enrollment, so both must serve the same profile; and the Extended Key Usage **Client Authentication** in the template, since the certificate authenticates as TLS client. Autoenrollment then renews a certificate over this URL once the certificate enters its renewal period: Windows waits for 80% of the certificate lifetime and for the renewal period UCM announces, 20% of the template validity (Microsoft recommends a renewal period of more than 8 hours). A certificate first enrolled over Username/Password renews over this URL when both share the profile's policy ID. A certificate that has less than one hour left is treated by Windows as expired: autoenrollment then asks for a new certificate, which this URL cannot serve, and each cycle logs events 80, 82 and 13 (`NTE_SILENT_CONTEXT`); enroll the computer again over the first-enrollment URL. Without the autoenrollment policy or that box, Windows asks for nothing: no request reaches UCM, and no error shows on either side; `certreq -machine -q -enroll -cert <thumbprint> renew` renews in either case.
- **Durations under a day.** Windows enrollment issues an hour at least: a profile is not shorter than an hour, and a template shorter than that is announced by XCEP and issued by WSTEP for an hour. The profile form, and the answers of the profile routes in `meta.notices`, name each offered template raised this way; the audit entry of the issuance or renewal (the approval's, for a request held for approval) gives the template's duration, the hour it was raised to and, when less was issued, the duration applied. A policy's validity cap and the expiry of the issuing CA apply after the floor, so WSTEP may still issue less than an hour. XCEP announces neither: a policy can depend on the names of a request, and XCEP answers before any request is made; the CA's expiry shortens only the certificate issued, XCEP announcing the template's period as AD CS does. Windows treats a certificate with less than an hour left as expired, and autoenrollment renews it over the Certificate URL only within the renewal period, a fifth of its duration. Under about 5 hours that period never opens before the last hour, so autoenrollment never renews such a certificate: enroll it again over the first-enrollment URL (Username/Password or Kerberos) or by a script. Above, autoenrollment renews only if one of its cycles (every 8 hours, and at logon) falls between the start of the renewal period and the last hour; Microsoft recommends a renewal period of more than 8 hours. The 5-hour threshold is deduced from two measurements, a one-hour certificate never renewed and a six-hour one renewed, not measured between them.
- **Usages.** The template sets the extended key usages of the renewed certificate. When it sets none, or for a certificate without template renewed over Kerberos, they are those the request asks for among the ones the renewed certificate carries, or all of these when it asks for none, except Smart Card Logon, OCSP Signing and Time Stamping: only a template that carries Smart Card Logon renews it.
- **What is checked again.** That the key of the presented certificate was not revoked as compromised, and the SID of the certificate, by the connector of its profile: an enabled connector of the SID's domain (or of a domain not read yet) must still find the account; a profile without enabled connector, or whose connector is of another domain, keeps the SID as it is. Group membership is not checked again: a computer or user removed from the group keeps renewing until its certificate is revoked, so revoke it when you remove it.
- **TLS client certificate.** The listener trusts the mTLS CA (**Settings → Security → mTLS Authentication**) and, for Windows renewal and policy discovery only, the former CAs the profiles list (below). Renewal and policy discovery with the TLS client certificate therefore work only for a certificate issued under the mTLS CA (the CA or a CA under it) and for a certificate of a listed former CA; it is refused otherwise, for renewal with `Certificate renewal over TLS is served only for a certificate issued under the mTLS trusted CA, or by a former CA its profile lists; renew over the Kerberos binding` and for policy discovery with `Policy discovery over TLS is served only for a certificate issued under the mTLS trusted CA, or by a former CA its profile lists`, as is mTLS authentication on EST for such a certificate. The other profiles renew over Kerberos (or behind a proxy that terminates TLS and forwards the verified certificate). A certificate that the listener does not trust is refused during the TLS handshake, before UCM sees a request: nothing is audited by UCM. To tell in advance, compare the issuing CA of the certificate (its Windows profile is shown in the certificate detail) with the mTLS CA.
- **No other way to renew.** A certificate of a profile outside the mTLS CA renews over Kerberos only. When Kerberos refuses (the requester was removed from the AD group, the profile is disabled, the directory cannot answer), there is no renewal until the cause is lifted.
- **Kerberos binding.** A renewal there is an issuance routed by the realm of the principal: when that realm belongs to another profile than the certificate being renewed, the realm's profile serves it, under its own CA, and the new certificate records that profile. A request signed by the requester's own valid certificate of the same profile renews that certificate when it names the same template (or the certificate carries none, as one issued before 3.0): it is audited `certificate.renewed` with the old and new serials, emits the `cert.renewed` webhook, and the old certificate is marked superseded by the new one, as on the Certificate binding. A request naming another template is an enrollment (`certificate.issued`), even when the certificate that signs it was renewed already. A second renewal of the same certificate is refused on either binding (`Renewed certificate superseded by a newer one` over Kerberos), and a renewal held for approval is refused at the approval once the certificate is revoked, renewed or expired meanwhile, and is not delivered once the certificate is revoked after the approval, even when its CA was taken off the profile's list since. After a change of the profile's issuing CA, a certificate of a former CA the profile lists renews the same way (below). A certificate of a CA outside UCM or not listed, revoked, expired or of another profile is no renewal: a request naming its template is an enrollment (`certificate.issued`), one without template is refused.
- **Change of the issuing CA.** When the issuing CA of a profile changes, the outgoing CA is added to the profile's **Former CAs that still renew** (`renewal_cas` in the API) and the `windows_profile_update` audit entry says `former CA listed for renewal`. A certificate that a listed CA issued, that is stored here and recorded under the profile, renews on both bindings under the rules above (same template, same subject, not revoked, expired or superseded): the current CA issues the new certificate, the old one is marked superseded, and `certificate.renewed` names the old serial and the old CA. MS-WCCE asks of a renewal that it be based on the same certificate template as the certificate being renewed (section 3.2.2.6.2.1.2.3; section 3.2.2.6.2.1.4.8 repeats it only as a condition of the `CT_FLAG_PREVIOUS_APPROVAL_VALIDATE_REENROLLMENT` flag) and says nothing of the CA that issued it; the list is what keeps the operator in charge. A CA removed from the list, revoked (itself or up its chain) or deleted renews nothing from that moment: the Certificate binding refuses (`Signing certificate is not recognized`, or `The former CA ... is revoked`), and over Kerberos the request is judged as an enrollment. The list only shrinks (`renewal_ca_refids` may only drop entries, audited as `former CA removed from renewal`), and a CA that never was the profile's issuing CA cannot be listed. A save that changes the issuing CA always lists the outgoing CA, whatever list it sends: remove it with a later save. Remove a CA when you changed CA because it was compromised; moving the profile back to a listed CA takes it off the list.
- **Former CAs and the TLS listener.** With mTLS on, the listener also trusts each listed former CA that is not revoked and not under the mTLS CA, so that `certreq ... Renew` with a certificate of that CA reaches UCM. It reads them as it loads: a profile save or deletion that changes them reloads the listener, in a container too (a rolling restart of every node in HA), while the application refuses a removed or revoked CA at once. Such a save or deletion needs the `admin:system` permission, as the mTLS settings do: an account holding `write:xcep` alone is refused (403, nothing saved), and the editor shows the refusal. A client certificate the listener lets through on a former CA alone serves WSTEP renewal and Certificate policy discovery only: certificate login, EST and every other route do not see it. While a former CA is trusted, the same holds for any client certificate whose issuer is not a CA of UCM under the mTLS CA, such as one under an intermediate CA held outside UCM. Each worker judges this from the trust file it loaded at its start, not from a file rewritten since (by another node sharing the data directory, for instance). Behind a reverse proxy that terminates TLS, nothing is set aside: a former CA added to the proxy's trust is trusted on every route, so add it there only for the WSTEP renewal path.
- **Deferred approval.** A request held for approval records its profile by name and its CA by refid, and is replayed by them; after a restore on another installation, a request whose profile or CA does not exist there is closed with a message saying so (the profile is named). A profile renamed while a request is held keeps it, even when another profile takes the name: the request then falls back on the profile's id, provided that profile still has the request's realm.
- **Not over EST or SCEP.** EST `/simplereenroll` and SCEP RenewalReq refuse to renew a certificate of a Windows enrollment profile (enabled, disabled or deleted since, or a `wstep` certificate recording none), answering 403 and FAILURE with `badMessageCheck`, and audit the refusal (`windows_enrollment.refused`) with the profile and the reason; such a certificate renews over WSTEP only.
- **Keytab.** The keytab served to the Kerberos acceptor holds the keys of every profile, disabled ones included, so that a request of a disabled profile's realm authenticates and gets the refusal fault and its audit entry. Disabling a profile does not remove its keys from that file, and no route removes the keytab of a profile: to remove them, delete the profile (allowed unless it is the default one or has valid issued certificates).

### Windows enrollment: common name pattern

A template whose subject UCM builds on the Kerberos binding (a computer template: web server, VPN server, VPN client, OCSP signing; or a user template with **Build subject from Active Directory**) can take the CN of its certificates from a pattern (**Templates**, subject section, **Common name pattern**). The pattern is fixed text and variables in braces, read from the requester's object in the directory of the profile, never from the request: `{hostname}-WiFi`, `{username}`, `{displayName} ({username})`. An empty pattern keeps the subject described above.

| Variable | Templates | Value |
| --- | --- | --- |
| `{hostname}` | computer | `sAMAccountName` without its trailing `$` |
| `{fqdn}` | computer | `dNSHostName` |
| `{username}` | user | `sAMAccountName` |
| `{upn}` | user | `userPrincipalName` |
| `{mail}` | user | `mail`, when it is a valid address |
| `{displayName}`, `{givenName}`, `{surname}` | user | `displayName`, `givenName`, `sn` |
| `{domain}` | both | the `DC` components of the object's DN, joined with dots |
| `{realm}` | both | the realm of the profile |

- **Saving.** `{{` and `}}` write a literal brace. An unknown variable, a variable of the other kind of template, a stray brace, or a pattern on a template whose requester supplies the subject is refused when the template is saved (create, update, import), with a message naming it. Changing the type of a template, or switching off **Build subject from Active Directory**, under a pattern that no longer fits is refused the same way.
- **The subject.** With **Keep the directory path** off (the default), the subject is `CN=<pattern>` alone, plus the template's pinned fields. On, the object's DN after its own name follows the CN (`CN=<pattern>,OU=Laptops,DC=corp,DC=example`), and a user's subject keeps the e-mail attribute it has without a pattern. A value goes into the CN as text: a comma, `=` or `+` in a `displayName` adds no RDN.
- **What does not change.** The SAN (the computer's DNS name; the user's UPN and e-mail) and the SID extension are those issued without a pattern; a pattern never makes a SAN, so `{hostname}-WiFi` is never a DNS name of the certificate. The directory is searched as often as without a pattern: the attributes join the search already made for the subject.
- **Refusals.** A variable the directory leaves empty, a result longer than 64 characters (the bound of a CN, RFC 5280) or one holding a control character refuses the request, which is the requester's fault (SOAP `s:Sender`); nothing is shortened. The reason, `Template '<name>' cannot build its common name: {displayName} has no value in the directory for the requester`, is in the audit entry `windows_enrollment.refused`. A directory that cannot answer stays a server fault, as without a pattern.
- **One subject per account, checked at issuance.** RFC 5280 wants a distinct subject for each entity a CA certifies. Saving a pattern does not check it; issuing does. Before storing a certificate whose subject a pattern built (issuance, renewal, a held request once approved), UCM looks for the certificates of the same CA carrying that subject, whatever their status (valid, expired, revoked, superseded), compared as RFC 5280 §7.1 says: case and extra spaces are ignored, so `John Smith` and `john  smith` are one subject. The request is served when each of them carries the requester's SID in its SID extension, so an account renews and enrolls again under its own name. Otherwise it is refused as the requester's fault (SOAP `s:Sender`), with `Template '<name>' builds the subject CN=John Smith, which a certificate of another account already carries`, naming no account; the audit entry `windows_enrollment.refused` adds the serial of that certificate. A certificate without SID extension (issued by hand or over ACME, or a SCEP or EST certificate that carries none) proves no account and refuses too; certificates of other CAs do not count. Of two accounts asking for one subject at the same time, one is served and the other refused. The check comes after the signature: with Certificate Transparency embedding on, a refused request can leave a precertificate in the logs. A held request refused this way at approval is closed: the approver sees the reason with the serial, the client the usual refusal of a closed request.
- **Getting out of a refusal.** `{displayName}`, `{givenName}`, `{surname}` and `{mail}` can be shared by several accounts (the editor warns about them), and `{username}` or `{hostname}` alone by the accounts of two domains, or by a user `pc1` and a computer `PC1$` under two templates of one CA. Add a variable that tells the accounts apart: `{upn}` or `{fqdn}`, or `{username}` or `{hostname}` with `{domain}` or **Keep the directory path**. Issued certificates keep their subject: a refused account is served once the pattern builds a subject no other account's certificate carries.
- **Renewal.** A Kerberos renewal is an issuance and takes the pattern in force. A renewal with the certificate (Certificate binding) is still recognized by its profile and SID, and the request must still repeat the subject of the renewed certificate; the new certificate takes the CN of the pattern in force, for the account the certificate's SID names, found by the connector of the profile (one more search). It is refused when no connector of the profile finds that account, or when the directory leaves a variable empty. Without a pattern, the renewed subject is kept as before.
- **Username/Password binding.** It has no directory identity: the pattern does not apply there, and the client supplies the subject, as the policy of that binding announces.
- **Policy.** With a pattern, the policy announces the template's SAN flags without a subject flag (`0x08000000` for a computer template, `0x02000000` for a user template, instead of `0x18000000` and `0x82000000`): MS-CRTD has no flag for a CN of the CA's choosing, and the request's subject is still ignored. This announcement has not been tried against a Windows client yet.

### Windows enrollment profiles: changing the domain of a connector

When a save of an AD connector (**Windows → Active Directory**) changes the domain of its base DN, each profile that uses the connector is looked at first. A profile without keytab whose realm was the old domain takes the new domain as its realm, in the same save, and the audit entry of the connector names it. A profile with no realm, or already on the new domain, is left as is. Any other profile refuses the save (409) with its name: a profile with a keytab, whose keytab fixes its realm; a profile whose realm was not the old domain; a profile that cannot take the new realm because another profile serves it. Nothing is written then, not even for the profiles that could follow. The 409 says what to do: for a profile with a keytab, whose realm can only be moved to another realm of its keytab or cleared, give it another connector (or none); for the others, change the realm of the profile or give it another connector. Then move the connector.

Nothing is refused at the moment of serving: a profile whose realm differs from the domain of its connector (for example after the connector was disabled and the realm came from the SPN) keeps serving. The profile list and the editor flag it (`connector_domain_mismatch`), and the setup checklist of the editor warns.

---

### Withdrawing Windows enrollment

To remove Windows enrollment entirely:

1. **Delete the profiles** (**Windows → Automatic enrollment**). A profile through which valid certificates were issued (not revoked and not expired; a certificate on hold counts as valid) is refused: revoke them first, or wait until they expire. The default profile goes last, once it is the only one. A deleted profile's keytab leaves the served file; with the last profile gone, the file is removed from every node; a node that was stopped meanwhile, or could not remove it, removes it at its next start once no profile is left.
2. **Delete the AD connectors** (**Windows → Active Directory**). A connector that a profile still uses, even a disabled one, is refused; the refusal lists those profiles, each a link to its editor.
3. **Withdraw Windows enrollment**, offered under the profiles once none remains and a switch, the SPN or a template flag is left (a template flag alone, only to an account that may clear it). The templates are named to an account holding `read:templates`; another sees their number. In one transaction it turns off XCEP, WSTEP and Kerberos and clears the SPN; it lists the templates that still carry **Allow autoenrollment** or **Build subject from Active Directory**, all ticked: the ticked ones lose both flags, an unticked one keeps them (a template is shared, and its flag may be wanted). A ticked user template whose common name pattern needs **Build subject from Active Directory** loses that pattern too, so it can still be saved; the dialog marks it and the audit entry names the pattern. The section then says how many templates still carry a flag: while XCEP and WSTEP are off they do nothing, but a template still flagged is offered for autoenrollment again as soon as Windows enrollment is turned back on. Turning WSTEP off reloads the TLS listener, which lifts the TLS 1.2 cap that WSTEP puts on the HTTPS port (in HA, a rolling restart). Each effect is one audit entry (`windows_enrollment_withdraw`). The action needs `write:xcep`, `write:wstep` and `write:kerberos`, and `write:templates` to clear a template's flags.

The AD connector health probe stays in the scheduler's task list; while no connector exists, each wake is skipped (`not configured or disabled`).

The Kerberos library stays installed. On a DEB or RPM install, a package upgrade reinstalls `pyspnego[kerberos]` in `/opt/ucm/venv` whenever `gssapi` is there (or `requests-kerberos` or `pykerberos`, from a 2.x venv). To remove it, which also ends Kerberos authentication to a Microsoft CA connection, uninstall the packages of the extra from the venv, which belongs to root, then restart the service:

```bash
sudo /opt/ucm/venv/bin/pip uninstall -y gssapi krb5
sudo systemctl restart ucm
```

`pyspnego` itself stays: the WinRM client depends on it. The system packages installed to build the extra (`libkrb5-dev`, `build-essential` and `python3-dev` on Debian or Ubuntu; `krb5-devel`, `gcc` and `python3-devel` on RHEL) can be removed with the system package manager if nothing else needs them. `/etc/krb5.conf` belongs to the operating system and is left alone. The Docker images ship the extra.

## User Administration

### Initial administrator password

UCM has no default password. When the database holds no user, the start creates the first administrator, `INITIAL_ADMIN_USERNAME` (`admin`), exempt from forced 2FA enrollment, with a password from one source:

| Source | Set by | Forced change | File written |
|--------|--------|---------------|--------------|
| `INITIAL_ADMIN_PASSWORD_FILE` | path of a file holding the password (Docker, Compose or Kubernetes secret); the line endings (CR, LF) at its end are dropped, any other character is kept | no | no |
| `INITIAL_ADMIN_PASSWORD` | the value itself | no | no |
| either one, with `INITIAL_ADMIN_PASSWORD_FORCE_CHANGE=1` | a deployment tool that drew the value (the Helm chart, for the one it generates) | yes, at first login | no |
| generated | neither is set | yes, at first login | `DATA_DIR/initial-admin-password` |

- **Priority.** None: both set refuses the start (`INITIAL_ADMIN_PASSWORD and INITIAL_ADMIN_PASSWORD_FILE are both set: keep only one`), since which one was meant cannot be guessed. A `_FILE` that cannot be read or is empty refuses the start too, naming the path; UCM never falls back to generating a password the operator did not expect.
- **Password policy.** A provided password is used as provided, as before: the policy (Settings > Security) applies to every later change, and the start logs a warning, without the value, when the provided one does not meet it. A value drawn by a deployment tool (`INITIAL_ADMIN_PASSWORD_FORCE_CHANGE=1`) is not judged: the start logs that the deployment drew it and that it must be changed at first login, where the policy applies.
- **Generated password.** 24 characters drawn with Python `secrets` from 56 letters and digits without `0 O o 1 l I` (about 139 bits, no character to misread when copied). It is written atomically (temporary file, `fsync`, rename), mode 0600, owned by the service user, before the account exists: if the file cannot be written, the start fails with the reason and no account is created with a password nobody could read. Read it with `sudo cat /opt/ucm/data/initial-admin-password` (DEB/RPM) or `docker exec <container> cat /opt/ucm/data/initial-admin-password`.
- **First login.** The generated password opens a session that can only change its password (or log out), API and WebSocket included. The first successful change of that account's password, whichever way it is made (My Account > Security, the API, an emailed reset link, another administrator's reset), deletes the file once the change is committed. Nothing deletes it after a delay.
- **Read once.** Once an account exists, none of the variables is read again, not even at a later start: a value left in `ucm.env` or in a secret neither blocks the start nor changes the account. Remove it after the first start.
- **Database reset.** Settings > Database > Reset Database (`POST /api/v2/system/database/reset`) recreates the administrator through the same rules, from the configuration at that moment. The source is settled before anything is dropped: an unreadable `_FILE` or an unwritable data directory answers 409 and resets nothing. The answer gives the command to read a generated password, never the value.
- **HA.** The account is created once, in the database, by the first node to start, under the startup lock: one node generates, one file exists. A row in `system_config` (`initial_admin.generated_password`) names the account and that node; it holds no password. At each start every node logs where the file is: `generated password in <path>` on the node that holds it, `its generated password file is on node <id>` on the others. A change made through another node removes the file through the cluster command `drop_initial_password` (no payload); a node that was down then removes it at its next start. Each start and each such command keeps the local file only while its content still opens the account the row names.
- **Why nothing is logged.** Logs, journald and container output are copied to collectors, support bundles and screens; a password there outlives the file. The log, the installation message and the reset answer therefore give the path and the command, never the value. The value never reaches an API answer, the audit log or a cluster command either.

#### Initial password lost before the first login

Nobody can log in to use the database reset or another administrator's password reset, and nothing has been configured yet: start again from an empty database. Stop UCM, remove the SQLite file `DATA_DIR/ucm.db` (with PostgreSQL, drop and recreate the database), start UCM: the first start creates the administrator and a new file. Once someone has logged in, the usual procedures apply: **Users and roles > Reset Password** by another administrator, or the emailed reset link.


### Password Reset

**Admin reset:**
1. Go to **Users** page
2. Select user
3. Click **Reset Password**
4. Set temporary password
5. User must change on next login

### Role Management

| Role | Certificates | CAs | Users | Settings |
|------|--------------|-----|-------|----------|
| Admin | Full | Full | Full | Full |
| Operator | Full | Full | Read | Read |
| Auditor | Read | Read | None | None |
| Viewer | Read (limited) | Read | None | None |
| No access | None | None | None | None |

No access holds nothing of its own: its accounts hold what their custom role and groups give. Custom roles and groups can limit the certificate permissions they give to chosen CAs: see [Access Control](RBAC.md).

### API Keys

Users can create API keys for automation:
1. Go to **My Account** > **API Keys**
2. Click **Generate Key**
3. Copy key (shown only once)
4. Use in the `X-API-Key` header, or as `Authorization: Bearer <key>` (keys start with `ucm_ak_`; another bearer token, such as one an authenticating proxy relays, is ignored)

The permissions offered are those of the account: **Full Access**, **Read Only** and **Read & Write** give an administrator's key a wildcard, and the key of any other account the permissions it holds at that moment, listed one by one. They include the export of private keys when the account can read them; **Certificates Only** never does.

A key keeps the permissions, the source addresses and the expiry it was created with: to change them, create another key. A misspelled field in the request that creates it is refused, so a key never ends up open to every address because of a typo. If the stored source addresses of a key can no longer be read, the key is refused everywhere and the system log says so: replace it.

---

## Monitoring

### Health Check

```bash
curl -k https://localhost:8443/api/health
# Or remotely: curl -k https://your-server-fqdn:8443/api/health
```

### Metrics

Key metrics to monitor:
- Certificate expiration dates
- CA validity periods
- Disk space for data directory
- Database size

### Audit Log

All actions are logged:
- Open **Governance** > **Activity**
- Filter by operation type, action, user, result and date
- **Export the log** downloads CSV or JSON

Each step of an approval request has its line: `approval_requested`, `approval_approved`, `approval_rejected`,
`approval_vote_refused`, `approval_expired` and `approval_cancelled`. What an approval carries out (`certificate_created`,
`certificate_renewed`, `cert_revoked`, `ca_created`...) names the request, who asked and who approved. The changes of a
policy, of an account's role or state, and of the rights and members of a group or a role give the value before and after.

---

## Report Scheduler

UCM includes a full report scheduler that can automatically generate and email reports on a recurring basis.

> **Prerequisite:** Email delivery must be configured first. Set up the mail server in **Settings** > **E-mail and alerts** before enabling scheduled reports.

### Available Report Types

| Report Type | Description |
|-------------|-------------|
| `expiring_certificates` | Certificates expiring within N days |
| `revoked_certificates` | All revoked certificates with reason and date |
| `ca_hierarchy` | CA tree with issued certificate counts |
| `audit_summary` | Audit log activity grouped by action type |
| `compliance_status` | Policy compliance across all certificates |
| `certificate_inventory` | Full certificate inventory with metadata |

### Configuring a Schedule

1. Open **Governance** > **Reports**
2. Click **Schedule a report**, or **Schedule…** on a report listed under **Not scheduled**
3. Configure:
   - **Enabled**: Toggle schedule on/off
   - **Frequency**: `daily`, `weekly`, or `monthly`
   - **Time**: Execution time in `HH:MM` format (24-hour, server timezone)
   - **Day of Week**: For weekly: `0` (Monday) through `6` (Sunday)
   - **Day of Month**: For monthly: `1` through `28`
   - **Format**: Output format: `csv`, `json`, or `pdf`
   - **Recipients**: Email addresses to receive the report (max 50)
4. Click **Save**

### Example Schedule Configuration

A weekly expiring certificates report sent every Monday at 8 AM:

```
Report Type: Expiring Certificates
Frequency:   Weekly
Time:        08:00
Day of Week: Monday
Format:      CSV
Recipients:  admin@example.com, security@example.com
```

### Testing Scheduled Reports

Before relying on a schedule, send a test report:

1. Configure the schedule as desired
2. Choose **Send a test…** in the ⋯ menu of the report
3. A one-time report is generated and emailed to all configured recipients
4. Verify the email arrives and the content is correct

### Troubleshooting Schedules

- **Reports not sending**: Check the mail server in Settings > E-mail and alerts
- **Empty reports**: Verify the report type has data (e.g., no expiring certs if all are valid)
- **Wrong timezone**: Report time uses server timezone; check system clock
- **Recipient limit**: Maximum 50 email addresses per report schedule

---

## Upgrades

See [UPGRADE.md](../UPGRADE.md) for version-specific migration steps.

Migrations run at startup, under the startup lock (one node at a time in HA), on SQLite and PostgreSQL. The upgrade from 2.254 (migration 300) records each of its steps in `_migrations` as `300_upgrade_from_2_254/<step>`; a 3.0 database runs at its next start the steps a later release adds to it, each recorded once done; `migration_runner.py status` and `dry-run` list a step not run yet as pending.

---

## Troubleshooting

### Service Won't Start

```bash
# Check logs
sudo journalctl -u ucm -n 100

# Check permissions
ls -la /opt/ucm/data/
# A local archive (.ucm-archive-*) holds an earlier installation's keys: it stays root's
sudo find /opt/ucm/data/ -name '.ucm-archive-*' -prune -o -exec chown -h ucm:ucm {} +

# Check port
sudo netstat -tlpn | grep 8443
```

### Database Locked

```bash
# Find locking process
fuser /opt/ucm/data/ucm.db

# Stop service and fix
sudo systemctl stop ucm
sqlite3 /opt/ucm/data/ucm.db "PRAGMA integrity_check;"
sudo systemctl start ucm
```

---

## References

- [User Guide](USER_GUIDE.md)
- [API Reference](API_REFERENCE.md)
- [Installation](installation/README.md)
- [Changelog](../CHANGELOG.md)
