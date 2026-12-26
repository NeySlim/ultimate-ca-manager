# Installation Guide

This guide covers all installation methods for Ultimate Certificate Manager.

## System Requirements

### Minimum Requirements
- **CPU:** 2 cores
- **RAM:** 2 GB
- **Storage:** 5 GB free space
- **OS:** Linux (any distribution)

### Recommended Requirements
- **CPU:** 4 cores
- **RAM:** 4 GB
- **Storage:** 20 GB free space (for CA data and backups)

### Software Requirements
- **Docker:** 20.10+ (for Docker installation)
- **Python:** 3.12+ (for source installation)
- **Node.js:** 22.22+ or 24+ with npm (to build the web interface from source)
- **Database:** SQLite (included) or PostgreSQL 13+ (optional, set via `DATABASE_URL`)
- **Web browser:** Chrome or Edge 117+, Safari 16.6+ or Firefox 128+ (to use the web interface)

### Optional: Kerberos/SPNEGO support

Windows Autoenrollment's Kerberos binding (silent GPO autoenrollment via MS-XCEP/MS-WSTEP) and the Kerberos method of a Microsoft CA connection need an extra dependency. The Docker images ship it; the DEB, RPM and source installs do not install it by default, since it requires a C compiler and the system's Kerberos headers to build:

```bash
# Debian/Ubuntu
apt-get install -y libkrb5-dev build-essential python3-dev
# RHEL/Rocky/Alma
dnf install -y krb5-devel gcc python3-devel

pip install pyspnego[kerberos]   # run inside the venv UCM uses, e.g. /opt/ucm/venv
systemctl restart ucm
```

Skip this if you don't need Kerberos/SPNEGO: every other autoenrollment binding (username/password, certificate) and Microsoft CA method (certificate, basic) works without it. See the "Windows Autoenrollment" section in [ADMIN_GUIDE.md](../ADMIN_GUIDE.md) for details.

---

## Installation Methods

### Method 1: Docker (Recommended)

**Fastest and easiest installation method. Updates are made by pulling the new image (UCM does not update itself in a container).**

See: [Docker Installation Guide](docker.md)

```bash
docker run -d \
  --name ucm \
  -p 8443:8443 \
  -p 8080:8080 \
  -v ucm-data:/opt/ucm/data \
  -v ucm-config:/etc/ucm \
  neyslim/ultimate-ca-manager:latest
```

**Access:** https://localhost:8443 or https://your-server-fqdn:8443  
**First login:** `admin`, password read with `docker exec ucm cat /opt/ucm/data/initial-admin-password` (see [First access](#first-access))

---

### Method 2: Debian/Ubuntu Package

**Native installation for Debian, Ubuntu, and derivatives.**

```bash
# Download latest package (replace VERSION with the actual version, e.g. 3.7)
wget https://github.com/NeySlim/ultimate-ca-manager/releases/latest/download/ucm_VERSION_all.deb

# Install
sudo dpkg -i ucm_VERSION_all.deb
sudo apt-get install -f  # Fix any dependencies

# Enable and start
sudo systemctl enable ucm
sudo systemctl start ucm
sudo systemctl status ucm
```

**Access:** https://localhost:8443 or https://your-server-fqdn:8443

---

### Method 3: Fedora and RHEL/Rocky/Alma Package

**Native installation for Fedora, Red Hat Enterprise Linux, Rocky Linux, AlmaLinux, and derivatives.**

Each release has three RPMs: `ucm-VERSION-1.fc43.noarch.rpm` for Fedora, `ucm-el9-VERSION-1.el9.noarch.rpm` for RHEL, Rocky Linux and AlmaLinux 9, which runs on the `python3.12` package of the distribution (its `python3` is 3.9), and `ucm-el10-VERSION-1.el10.noarch.rpm` for the same distributions at 10, which runs on the system `python3` (3.12). FIPS builds of the packages are supported on EL9 and Ubuntu 24.04 only.

```bash
# Download latest package (replace VERSION with the actual version, e.g. 3.7,
# and el9 with el10 on RHEL, Rocky Linux or AlmaLinux 10)
wget https://github.com/NeySlim/ultimate-ca-manager/releases/latest/download/ucm-el9-VERSION-1.el9.noarch.rpm

# Install
sudo dnf install ./ucm-el9-VERSION-1.el9.noarch.rpm

# Enable and start
sudo systemctl enable ucm
sudo systemctl start ucm
sudo systemctl status ucm
```

**Access:** https://localhost:8443 or https://your-server-fqdn:8443

---

### Upgrading a DEB or RPM installation

The 3.0 packages install over UCM 2.254 or later only. Over an older version, the pre-installation script refuses before writing anything and leaves that version installed and running: install 2.254, start it once, then install 3.0. See the [Upgrade Guide](../../UPGRADE.md#upgrading-to-v30).

Where an older UCM was removed but left its data (an RPM removal, a DEB removed or purged), the 3.0 package installs as new. If 3.0 cannot start on the SQLite database left there, the package moves that installation's files, unchanged, into `/opt/ucm-archive/<UTC date and time>/` (root only, with a `README.txt` that gives the way back through 2.254; a file that cannot be renamed out of its filesystem goes into a root-only `.ucm-archive-<UTC date and time>/` directory beside it, which that README lists), then starts a new, empty UCM. Data that 3.0 starts on is kept. The Docker image never archives: it refuses an older volume at startup.

---

### FIPS hosts: DEB and RPM built against the system OpenSSL

The packages install pre-built Python wheels, and the `cryptography` and `psycopg-binary` wheels carry their own OpenSSL, which ignores the FIPS mode of the host. On RHEL 9 (or AlmaLinux and Rocky Linux 9) and on Ubuntu 24.04 (Ubuntu Pro for the FIPS module), `UCM_FIPS_BUILD=1` makes the package compile `cryptography`, `psycopg`, `lxml` and `xmlsec` against the system OpenSSL instead. Other distributions refuse the option.

1. Install the build tools.

   RHEL 9 needs the CodeReady Builder repository (`sudo subscription-manager repos --enable codeready-builder-for-rhel-9-$(arch)-rpms`); on AlmaLinux and Rocky Linux it is CRB:

   ```bash
   sudo dnf config-manager --set-enabled crb
   sudo dnf install -y python3.12-devel gcc pkgconf-pkg-config libpq-devel libxml2-devel libxslt-devel \
       openssl-devel xmlsec1-devel xmlsec1-openssl libtool-ltdl-devel rust cargo
   ```

   Ubuntu 24.04 (its default Rust 1.75 is too old, the package uses `rustc-1.91` from `/usr/lib/rust-1.91/bin`):

   ```bash
   sudo apt-get install -y gcc pkg-config python3-dev python3-venv libpq-dev libxml2-dev libxslt1-dev \
       zlib1g-dev libssl-dev libxmlsec1-dev libxmlsec1t64-openssl rustc-1.91 cargo-1.91
   ```

2. Ask for the build before installing, then install the package:

   ```bash
   sudo install -d -m 750 /etc/ucm && echo 'UCM_FIPS_BUILD=1' | sudo tee /etc/ucm/ucm.env
   sudo dnf install ./ucm-el9-VERSION-1.el9.noarch.rpm  # or: sudo apt install ./ucm_VERSION_all.deb
   ```

   The package completes `/etc/ucm/ucm.env` with its secrets and defaults. `sudo UCM_FIPS_BUILD=1 dnf install ...` works too and records the option in `ucm.env` (a variable exported before `sudo` does not reach the package). The first build takes about five minutes (log: `/var/log/ucm/fips-build.log`). Later installs rebuild a package only when its version changed, and otherwise reuse pip's wheel cache. When a tool is missing or the build fails, the installation stops with the command to run, and an upgrade keeps the previous environment. The built-in updater checks the build tools before installing: when one is missing it refuses the update and leaves the installation untouched, and a failed build is reported as a failed update.

3. When the host is in FIPS mode (`/proc/sys/crypto/fips_enabled` is 1), the package adds `UCM_FIPS=1` to `ucm.env` (an explicit `UCM_FIPS=0` is kept), checks that the FIPS provider is active, and prints the readiness report of `python -m scripts.fips_preflight`. Otherwise UCM runs in standard mode on the system OpenSSL: enable FIPS mode with `sudo fips-mode-setup --enable` (RHEL) or `sudo pro enable fips` (Ubuntu Pro: the certified binaries; `fips-updates` installs patched versions, see below), reboot, and reinstall the package.

TLS follows the host's configuration: with the FIPS crypto policy of RHEL 9 and the FIPS module of Ubuntu 24.04, X25519 and X448 are not offered, and UCM refuses to start in FIPS mode when its TLS contexts still accept them.

#### What FIPS mode allows on each installation

In FIPS mode UCM asks the loaded module whether it approves ML-DSA, Ed25519 and Ed448, and allows them only when it does; RSA keys of an even length from 2048 to 16384 bits and ECDSA on P-256, P-384 and P-521 are allowed everywhere, at issuance, for HSM signatures and in the readiness check, though EST, SCEP and WSTEP enrollment caps RSA at 8192 bits in every mode. FIPS 186-5 approves every such RSA length, but the module validations test only 2048, 3072 and 4096 bits (the security policy of #5586 lists the others as approved and untested).

| Installation | FIPS module (CMVP certificate) | ML-DSA-44/65/87 | Ed25519, Ed448 |
|---|---|---|---|
| Docker image `-fips` | OpenSSL FIPS Provider 3.5.9 (#5586) | allowed | allowed |
| DEB, Ubuntu 24.04 Pro | Ubuntu 24.04 OpenSSL Cryptographic Module (#5115) | refused | refused |
| RPM, RHEL 9 | Red Hat Enterprise Linux 9 OpenSSL FIPS Provider (#5573) | refused | refused |

- The binary certified under #5115 is the one of Ubuntu Pro's `fips` stream; `fips-updates` carries later, patched versions that are not the certified binary.
- The image is built on Debian 13, and also for arm64: neither is among the tested configurations of certificate #5586.
- Still refused with the image: Ed25519 SSH keys of deployment targets and Ed25519 host keys (paramiko signs and verifies them with libsodium, outside the module), HSM and OpenBao keys other than RSA of an even length from 2048 to 16384 bits and ECDSA P-256, P-384 and P-521, ML-DSA and EdDSA among them (the provider signs, not the module), and SLH-DSA, which the module approves but the Python cryptography library does not provide.
- The readiness check of the `-fips` image, run before the switch without `UCM_FIPS`, judges these keys by the image's module, asked when the image was built. Run it with that image, not the standard one: without a FIPS module the check lists EdDSA and ML-DSA keys as refused, and its report says so (`module_known: false`).
- At each start in FIPS mode the `-fips` image runs the module's self-tests and compares the module's HMAC-SHA2-256 integrity value to the one recorded when the image was built; when they differ, or the record is missing or malformed, it refuses to start, and the published image has to be pulled again. It also refuses to start when `OPENSSL_MODULES` is set to anything but the absolute path of the checked module's directory, and keeps that directory for the whole process, whatever `ucm.env` sets.
- SCEP in FIPS mode takes only RSA-OAEP key transport and AES content encryption: a request whose content key is wrapped with RSA PKCS#1 v1.5, encrypted with 3DES or signed with SHA-1 is refused (`badAlg`), so a client without RSA-OAEP, such as sscep, does not enroll.
- In FIPS mode UCM runs the blocker checks of the readiness check at each start (about one database query per check, none that reads every certificate) and writes each blocker to the log as an error line with its remedy; `GET /api/v2/system/service/status` carries those of the start under `crypto.blockers`, with their time in `crypto.blockers_checked_at`, until the next start; the readiness check run on demand gives a fresh report. UCM starts anyway, since a native package sets `UCM_FIPS=1` by itself when the host switches, and refuses each affected operation when it is used. In HA mode every node logs its own.
- With the image, TLS 1.2 without Extended Master Secret is refused in both directions, and TLS also offers the hybrid groups X25519MLKEM768, SecP256r1MLKEM768 and SecP384r1MLKEM1024; X25519 and X448 alone stay refused.
- An HMAC key under 14 bytes (112 bits) is refused in FIPS mode with the FIPS reason: a webhook secret or TSIG key when saved, and a webhook secret, a Constellix, DNS Made Easy, INWX or Tencent Cloud secret, an external EAB key of an ACME account or the `SECRET_KEY` when used, even if saved before the switch. A short `SECRET_KEY` makes every sign-in fail and is a blocker of the readiness check; the other secrets are listed as warnings when the check can read them (one that does not decrypt is not listed).
- HMAC that UCM computes itself (webhook signatures, CSRF tokens, ACME External Account Binding, DNS provider API signatures) uses the one-shot call, which the image's module runs in its own HMAC service, key check included. Known limits: TSIG (dnspython), TOTP codes (pyotp) and Fernet tokens (the Python cryptography library) compute HMAC in OpenSSL around the module's digests, where the module checks no key length; for TSIG keys only UCM's own 14-byte check, at save, applies.
- Kerberos (Microsoft CA connections, the Kerberos binding of Windows autoenrollment) is allowed only when the `libk5crypto` python-gssapi loads is linked to the system OpenSSL, as on RHEL; the image's Debian library does its own cryptography, so FIPS mode refuses Kerberos there. Known limit: PostgreSQL's GSSAPI authentication (`gss` in `pg_hba.conf`, as opposed to GSSAPI encryption, which UCM refuses) runs in libpq's own Kerberos library, which UCM neither inspects nor refuses: authenticate UCM's database account with SCRAM or a client certificate in FIPS mode.

A standard package installed on a host in FIPS mode prints a reminder to set `UCM_FIPS_BUILD=1`. To return to the standard build, remove the line from `ucm.env` and reinstall.

---

### Method 4: From Source

**For development or custom deployments.**

```bash
# Clone repository
git clone https://github.com/NeySlim/ultimate-ca-manager.git
cd ultimate-ca-manager

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r backend/requirements.txt

# Build the web interface (served from frontend/dist)
(cd frontend && npm ci && npm run build)

# Run
python wsgi.py
```

Building the Docker image from a clone needs the same frontend build first: the `Dockerfile` copies `frontend/dist/` as is. It also needs BuildKit, for the standard image as for the FIPS one: the `Dockerfile` uses `RUN --mount` steps that the legacy builder refuses ("the --mount option requires BuildKit"). Docker uses BuildKit when its buildx plugin is installed: check with `docker buildx version`, and install the `docker-buildx-plugin` package (Docker's repositories) or `docker-buildx` (Debian, Ubuntu) when the command is missing.

```bash
(cd frontend && npm ci && npm run build)
docker build -t ucm:local .
```

**Access:** https://localhost:8443 or https://your-server-fqdn:8443

---

## First Access

UCM has no default password. The first administrator (`admin`, or `INITIAL_ADMIN_USERNAME`) gets its password from one of two sources, read only at the first start:

- **Provided:** `INITIAL_ADMIN_PASSWORD_FILE` names a file holding it (a Docker, Compose or Kubernetes secret), or `INITIAL_ADMIN_PASSWORD` holds it. Setting both refuses the start; an unreadable or empty file refuses it too, it never falls back to a generated one. A provided password is yours: no change is forced. The password policy is not applied to it: a weak one is accepted, and the log says it does not meet the policy. The Helm chart's generated value is the exception: the chart sets `INITIAL_ADMIN_PASSWORD_FORCE_CHANGE=1`, so the log says the deployment drew it (it is in the release's Secret), no policy warning is given, and it must be changed at first login.
- **Generated:** with neither set, the first start writes a random password to `initial-admin-password` in the data directory (`/opt/ucm/data` for every package and the image), mode 0600, owned by the service user. It never appears in a log, the container output or the installation message: they give the path and the command to read it. The first login must change it, and that change removes the file.

Once the administrator exists, neither variable is read again: remove the value from your environment or secret after the first start. The [Administration Guide](../ADMIN_GUIDE.md#initial-administrator-password) has the full model, the HA case and what to do if the file was lost.

### DEB (Debian, Ubuntu) and RPM (Fedora, RHEL, Rocky, Alma)

The package starts UCM at installation. Generated password:

```bash
sudo cat /opt/ucm/data/initial-admin-password
```

To provide it, write `/etc/ucm/ucm.env` before installing the package: the package keeps a file it finds, completes it, and gives `/etc/ucm` to the `ucm` user before starting UCM.

```bash
sudo install -d -m 750 /etc/ucm
sudo sh -c 'umask 077; printf "%s\n" "Your-Chosen-Password" > /etc/ucm/admin-password'
echo 'INITIAL_ADMIN_PASSWORD_FILE=/etc/ucm/admin-password' | sudo tee /etc/ucm/ucm.env
sudo apt install ./ucm_VERSION_all.deb      # or: sudo dnf install ./ucm-...rpm
```

`INITIAL_ADMIN_PASSWORD=...` in `/etc/ucm/ucm.env` works the same way. The installation message says which source it found, or gives the command above for a generated password; it never shows the value. Delete the file and the line after the first login.

### Docker

Generated password:

```bash
docker exec ucm cat /opt/ucm/data/initial-admin-password
```

To provide it, prefer a file: `-v /path/to/admin-password:/run/secrets/ucm_admin_password:ro -e INITIAL_ADMIN_PASSWORD_FILE=/run/secrets/ucm_admin_password`. The plain variable `-e INITIAL_ADMIN_PASSWORD=...` works too, but `docker inspect` shows it to anyone who can reach the Docker daemon. The file must be readable by the container user (`ucm`, UID set by the image).

### Docker Compose with a secret

```yaml
services:
  ucm:
    image: neyslim/ultimate-ca-manager:latest
    environment:
      - INITIAL_ADMIN_PASSWORD_FILE=/run/secrets/ucm_admin_password
    secrets:
      - ucm_admin_password
secrets:
  ucm_admin_password:
    file: ./ucm_admin_password.txt
```

Without the secret, read the generated password with `docker compose exec ucm cat /opt/ucm/data/initial-admin-password`. The `docker-compose*.yml` files of the repository carry this example, commented.

### Helm (Kubernetes)

The chart provides the password: `initialAdminPassword` when set, otherwise one it generates into its Secret and keeps across upgrades (that one must be changed at first login). To use your own Secret, set `INITIAL_ADMIN_PASSWORD` or `INITIAL_ADMIN_PASSWORD_FILE` in `extraEnv`: the chart then passes none. Read the generated one with:

```bash
kubectl -n ucm get secret ucm-secrets -o jsonpath='{.data.UCM_INITIAL_ADMIN_PASSWORD}' | base64 -d; echo
```

(`<fullname>-secrets` for another release name.) The value the chart generated must be changed at the first login, as a generated password (the chart sets `INITIAL_ADMIN_PASSWORD_FORCE_CHANGE=1`); a value you set in `initialAdminPassword` is yours and no change is forced. No file is written in the pod. `helm template` and GitOps tools cannot look the Secret up and render a new value each time: set `initialAdminPassword` there.

### HA (several nodes on one PostgreSQL)

The administrator is created once, in the database, by the first node to start (creation runs under the startup lock). With nothing provided, only that node writes the file. Each node's log says where it is: `generated password in <path>` on that node, `its generated password file is on node <id>` on the others. A password change made through any node removes the file on every node: at once on the node that holds it when the change is made there, through a cluster command otherwise, and at the next start for a node that was down. Providing the password through a secret shared by the nodes avoids the question.

### At the first login

With a generated password, UCM asks for a new one right after login. Until it is set, the server refuses every other request of that session, API and WebSocket included. The new password follows the password policy (Settings > Security). Once it is saved, `initial-admin-password` is deleted. The file is never removed after a delay.

---

## Data Locations

### Docker
- **Data:** `/opt/ucm/data` (inside container, mount as volume)
- **Volumes:** `ucm-data` for the data and `ucm-config` for `/etc/ucm`, where `master.key` lives (both Docker volumes)
- **Config:** Environment variables

### DEB/RPM Packages
- **Data:** `/opt/ucm/data`
- **Config:** `/etc/ucm/ucm.env`
- **Master key:** `/etc/ucm/master.key`, created at the first start; it encrypts the private keys in the database, which cannot be read without it: back it up with the data
- **Logs:** `/var/log/ucm/`
- **Service:** `/lib/systemd/system/ucm.service` (DEB) or `/usr/lib/systemd/system/ucm.service` (RPM); put local overrides in `/etc/systemd/system/ucm.service.d/`
- **Archive of a removed older installation:** `/opt/ucm-archive/` (only after one was archived; see above)
- **After `apt purge ucm`:** `/opt/ucm/data` stays; while it holds data, or `ucm.env` names a PostgreSQL `DATABASE_URL`, `master.key`, `ucm.env` and `audit-chain.keys` move to a root-only `/opt/ucm-archive/<UTC date and time>-purge/`, which the output names. To start UCM on that data again, before `apt install ucm` (it starts UCM): put `master.key` and `audit-chain.keys` back into `/etc/ucm` with mode 600 (the package gives them to the `ucm` account; put back after the install, they need `chown ucm:ucm`, `chmod 600` and `systemctl restart ucm`), and carry `DATABASE_URL` and `KEY_ENCRYPTION_KEY` over from the archived `ucm.env` into `/etc/ucm/ucm.env`.

### Source Installation
- **Data:** `./data` (relative to repository root), or the directory `DATA_DIR` names
- **Config:** Environment variables or `/etc/ucm/ucm.env`
- **Logs:** `/var/log/ucm/ucm.log`

---

## Next Steps

After installation:

1. **Log in and set your password**: see [First Access](#first-access); there is no default password
2. **Configure HTTPS certificate**: upload a trusted certificate or use the auto-generated one
3. **Create your first CAs**: **Set up a PKI**, under Certificates → Authorities, builds a root and an issuing CA in one dialog
4. **Configure email notifications** (optional): Settings → E-mail and alerts
5. **Enable ACME/SCEP** (optional): the pages of the **Enrollment** group; **Set up the proxy** on Public certificates puts UCM in front of a public ACME CA, **SCEP setup** on SCEP and MDM connects Intune, another MDM or a network device
6. **Single sign-on** (optional): **Configure**, in Settings → Single sign-on
7. **Windows enrollment** (optional): **Add a forest**, in Enrollment → Windows

---

## Additional Resources

- [Docker Deployment Guide](docker.md)
- [Upgrade Guide](../../UPGRADE.md)
- [Redis (optional, holds the sessions and events of a high-availability cluster instead of PostgreSQL)](../REDIS.md)

---

## Support

- **Issues:** [GitHub Issues](https://github.com/NeySlim/ultimate-ca-manager/issues)
- **Wiki:** [GitHub Wiki](https://github.com/NeySlim/ultimate-ca-manager/wiki)
- **Discussions:** [GitHub Discussions](https://github.com/NeySlim/ultimate-ca-manager/discussions)
