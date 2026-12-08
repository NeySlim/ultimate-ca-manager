# HSM Docker Deployment Guide

UCM includes SoftHSM2 in its Docker image. HSM features work out of the box, no extra configuration required.

## Quick Start

```bash
docker compose -f docker-compose.hsm.yml up -d
```

On first start, a default SoftHSM token (`UCM-Default`) is automatically initialized, with a random PIN unless `HSM_PIN` is set. UCM keeps the PIN in the `SoftHSM-Default` provider.

**Auto-registration:** UCM automatically creates an `SoftHSM-Default` provider in the database when it detects the Docker entrypoint initialized a token (`HSM_DEFAULT_PIN` env var). The provider appears immediately in the HSM page, no manual setup needed.

Until that provider is saved, the entrypoint keeps the new token's PIN in `/opt/ucm/data/softhsm/.default-pin` (mode 0600): a first start that stops before UCM registers the token hands the PIN again at the next start, and UCM removes the file once the provider holds it. The entrypoint removes it itself once the token is gone, and UCM removes it when `SoftHSM-Default` opens another token. In HA mode, or in FIPS mode without `UCM_FIPS_ALLOW_SOFTHSM=1`, no token is created, and the PIN of an existing token is kept for a later standard start.

## Legacy PKCS#11 key normalization (upgrade)

On upgrade, UCM maintains compatibility for PKCS#11 providers created by older configuration paths:

- Legacy: `library_path` / `pin`
- Canonical: `module_path` / `user_pin`

Normalization runs at three levels:

1. **Upgrade from 2.x**: migration 057 of 2.x already rewrote the legacy fields of every `pkcs11` row in `hsm_providers` before the 2.254 pivot.
2. **Startup repair**: if the `SoftHSM-Default` row already exists, UCM normalizes its configuration at startup as well.
3. **Runtime fallback**: `PKCS11Provider` accepts legacy aliases on read (before validation).

**Expected outcome:** after upgrade, the `SoftHSM-Default` provider should no longer fail a connection test (no `module_path is required` error) and the UI should show `module_path` / `user_pin`.


## Persistent Tokens

Since 2.233, SoftHSM tokens are stored in the data volume, under `/opt/ucm/data/softhsm/tokens`, so they survive a recreated container (an upgrade) with no extra volume:

```bash
docker run -d --name ucm -p 8443:8443 \
  -v ucm-data:/opt/ucm/data \
  -v ucm-config:/etc/ucm \
  neyslim/ultimate-ca-manager:latest
```

**Upgrading from a volume at `/var/lib/softhsm/tokens`:** keep that volume mounted for the first start of 2.233. The entrypoint copies its tokens into the data volume when the data volume holds none yet, and the `SoftHSM-Default` provider keeps its PIN. The old volume can be removed afterwards.

If 2.233 first started without that volume, it created a new `UCM-Default` in the data volume and the provider switched to it, keeping the previous PIN. To go back to the old token: stop the container, empty `softhsm/tokens` in the data volume, mount the old volume again and start. The tokens are carried over and the provider opens them with its previous PIN. Do not sync the provider keys before that: a sync against the new, empty token finds none of them and removes the records of the keys no CA uses. Since 2.240 the keys a CA uses are kept, and nothing is removed when the token reports keys it cannot read, but the others still go.

Before 2.233, a container started without that volume kept its tokens inside the container and created a new one at every recreation: keys made there were lost with the old container. When the entrypoint has to create `UCM-Default` anew, it points an existing `SoftHSM-Default` provider aimed at `UCM-Default` to the new token and logs a warning; a provider edited to open another token is left alone.

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `HSM_AUTO_INIT` | `true` | Auto-create a default SoftHSM token on first start |
| `HSM_PIN` | *(random)* | PIN for the auto-initialized token |
| `HSM_SO_PIN` | *(random)* | SO PIN for the auto-initialized token |
| `UCM_ALLOW_RUNTIME_PIP` | *(unset)* | Set to `1` to enable the in-app "Install dependencies" button (HSM page). Disabled by default since v2.142, see below. |

## Runtime PKCS#11 dependency installer

Since **v2.142**, `POST /api/v2/hsm/dependencies/install` (the "Install dependencies" button on the HSM page) is **disabled by default** and returns `403` with an RFC 7807 body:

```json
HTTP/1.1 403 Forbidden
Content-Type: application/problem+json
{
  "status": 403,
  "detail": "Runtime pip install is disabled. Install HSM dependencies via your system package manager (apt/dnf) or run `/opt/ucm/venv/bin/pip install <pkgs>` manually. To allow in-app installation set UCM_ALLOW_RUNTIME_PIP=1 and restart UCM.",
  "error": true,
  "message": "Runtime pip install is disabled. ...",
  ...
}
```

This closes a remote-code-installation surface in default deployments. Two ways to install missing PKCS#11 packages:

**Recommended: install it into the UCM environment**

`python-pkcs11` ships with every DEB, RPM and Docker image, in UCM's own Python environment (`/opt/ucm/venv`); a system package (`apt`, `dnf`) is not seen from that environment. If it is missing:

```dockerfile
# Dockerfile derivative
FROM neyslim/ultimate-ca-manager:3
USER root
RUN /opt/ucm/venv/bin/pip install python-pkcs11
USER ucm
```

```bash
# DEB / RPM
sudo /opt/ucm/venv/bin/pip install python-pkcs11
sudo systemctl restart ucm
```

**Opt-in: runtime pip install from the UI**
```yaml
# docker-compose.yml
services:
  ucm:
    image: neyslim/ultimate-ca-manager:3
    environment:
      - UCM_ALLOW_RUNTIME_PIP=1
```

```ini
# /etc/ucm/ucm.env or a systemd drop-in (DEB/RPM)
UCM_ALLOW_RUNTIME_PIP=1
```

Then click **Install dependencies** on the HSM page. The opt-in is per-deployment. UCM never enables it implicitly.

## Manual Token Management

```bash
# List tokens
docker exec ucm softhsm2-util --show-slots

# Create additional token
docker exec ucm softhsm2-util --init-token --free \
  --label "MyToken" --pin 1234 --so-pin 5678

# Delete a token
docker exec ucm softhsm2-util --delete-token --serial <serial>
```

## Hardware HSM

For hardware HSMs (Thales, SafeNet, etc.), mount the vendor PKCS#11 library and device:

```yaml
services:
  ucm:
    image: neyslim/ultimate-ca-manager:latest
    devices:
      - /dev/pkcs11
    volumes:
      - /opt/vendor/lib:/opt/vendor/lib:ro
```

Then configure the provider in the UCM web UI with the vendor library path.

### USB smart card (PIV, pcscd)

The image ships `opensc` (its PKCS#11 module is `opensc-pkcs11.so`) and `libpcsclite1`, the client library of the PC/SC daemon. It does not ship `pcscd` or a container for it: the reader, the daemon that owns it and the sharing of its socket with the UCM container are the operator's to provide. `libpcsclite1` looks for the daemon's socket at `/run/pcscd/pcscd.comm` (or at the path in `PCSCLITE_CSOCK_NAME`), and the container runs as the user `ucm` (uid 1000), which must be allowed to open it.

The provider is then created on the HSM page: type `PKCS#11`, `module_path` the image's `opensc-pkcs11.so` (`docker exec ucm sh -c 'ls /usr/lib/*/opensc-pkcs11.so'`), the slot or token label, and the card PIN. The PIN is stored in the provider's configuration, encrypted in the database. **Sync keys** registers the card's keys as HSM keys; a key a CA holds is never removed by a later sync.

In HA mode, a CA cannot be created on a key of a local smart card reader provider, OpenSC (`opensc-pkcs11.so`) or YubiKey PIV (`libykcs11.so`): the reader is attached to one host.

## Cloud HSM

Configure cloud HSM providers via the UCM web UI (**Modules** > **Administration** > **HSM Management**):

- **AWS CloudHSM**: uses PKCS#11 with the CloudHSM client library
- **Azure Key Vault**: the vault URL, plus the tenant ID, client ID and client secret in the provider form; leave all three empty to use `DefaultAzureCredential` (a managed identity, or the `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` variables of the UCM service)
- **Google Cloud KMS**: requires GCP service account credentials

## Backup & Restore

```bash
# Backup tokens
docker cp ucm:/opt/ucm/data/softhsm/tokens ./hsm-backup/

# Restore tokens: docker cp writes as root, so hand them back to ucm, then restart
docker cp ./hsm-backup/. ucm:/opt/ucm/data/softhsm/tokens/
docker exec -u root ucm chown -R ucm:ucm /opt/ucm/data/softhsm
docker restart ucm
```

Or archive them from the data volume:

```bash
docker run --rm -v ucm-data:/data -v $(pwd):/backup \
  alpine tar czf /backup/hsm-tokens.tar.gz -C /data/softhsm/tokens .
```
