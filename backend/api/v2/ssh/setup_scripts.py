"""
SSH CA setup scripts — Unix shell variants + dispatcher.
"""

from .script_quoting import one_line, sh_literal
from .setup_scripts_win import _user_ca_script_windows, _host_ca_script_windows


def _generate_setup_script(ca, pub_key, ca_type, hostname, platform='unix'):
    """Build a shell or PowerShell script for SSH CA trust configuration."""
    descr = ca.descr or ''
    if platform == 'windows':
        ps_key = one_line(pub_key.strip())
        if ca_type == 'user':
            return _user_ca_script_windows(ps_key, descr)
        return _host_ca_script_windows(ps_key, descr, hostname)

    safe_key = one_line(pub_key.strip()).replace("'", "'\\''")
    # The description is data: a one-line comment, and a single-quoted word where it is printed
    if ca_type == 'user':
        return _user_ca_script(safe_key, one_line(descr), sh_literal(descr))
    return _host_ca_script(safe_key, one_line(descr), sh_literal(descr), hostname, ca.id)


# Both scripts: the sshd configuration is read as sshd reads it, changed at its head (a Match block runs
# to the next one or the end of the file), checked by sshd -t then sshd -T, and put back on any failure.
_SSHD_EDIT = r'''
# --- sshd configuration ---
SSHD=""
STAMP=$(date +%Y%m%d%H%M%S)
BACKUP="$SSHD_CONFIG.bak.$STAMP"
CHANGED="" CONFIG_SAVED="" KEY_SAVED="" KEY_CREATED=""

find_sshd() {
    for candidate in "$(command -v sshd 2>/dev/null || true)" /usr/sbin/sshd /usr/local/sbin/sshd; do
        if [ -n "$candidate" ] && [ -x "$candidate" ]; then SSHD=$candidate; return 0; fi
    done
    err "sshd not found: nothing was changed."
    exit 1
}

sshd_accepts() {
    if REASON=$("$SSHD" -t -f "$SSHD_CONFIG" 2>&1); then return 0; fi
    err "sshd -t: $REASON"
    return 1
}

# The value sshd uses for a keyword outside any Match block
sshd_value() { "$SSHD" -T -f "$SSHD_CONFIG" 2>/dev/null | sed -n "s/^$1 //p" | head -n 1; }

# DEST takes the content of SRC in one rename, mode and owner kept: sshd never reads half a file
replace_file() {
    if [ -L "$2" ]; then cat "$1" > "$2"; return 0; fi
    cp -p "$2" "$2.ucm-new"
    cat "$1" > "$2.ucm-new"
    mv -f "$2.ucm-new" "$2"
}

put_back() {
    status=$?
    trap - EXIT
    rm -f "$SSHD_CONFIG.ucm-new" "$SSHD_CONFIG.ucm-edit" "$CA_KEY_FILE.ucm-new" "$CA_KEY_FILE.ucm-edit"
    if [ -n "$CHANGED" ] && [ "$status" -ne 0 ]; then
        if [ -n "$CONFIG_SAVED" ]; then replace_file "$BACKUP" "$SSHD_CONFIG"; fi
        if [ -n "$KEY_SAVED" ]; then replace_file "$KEY_SAVED" "$CA_KEY_FILE"; fi
        if [ -n "$KEY_CREATED" ]; then rm -f "$CA_KEY_FILE"; fi
        err "Setup failed: the previous files are back, sshd was not reloaded."
    fi
    if [ -n "$KEY_SAVED" ]; then rm -f "$KEY_SAVED"; fi
    exit "$status"
}
trap put_back EXIT
trap 'exit 1' HUP INT TERM

key_is_in() { # FILE: whether it already holds this CA key, whatever its comment
    [ -f "$1" ] && awk -v type="${CA_PUB_KEY%% *}" -v key="$(printf '%s' "$CA_PUB_KEY" | awk '{ print $2 }')" '
        /^[ \t]*#/ { next }
        { for (i = 1; i < NF; i++) if ($i == type && $(i + 1) == key) found = 1 }
        END { exit !found }' "$1"
}

# The key joins those of CA_KEY_FILE, one per line
add_ca_key() {
    if key_is_in "$CA_KEY_FILE"; then ok "The CA key is already in $CA_KEY_FILE"; return 0; fi
    if [ "$DRY_RUN" = true ]; then info "Would add the CA key to $CA_KEY_FILE, keeping the keys it holds"; return 0; fi
    mkdir -p "$(dirname "$CA_KEY_FILE")"
    CHANGED=1
    if [ -f "$CA_KEY_FILE" ]; then
        cp -p "$CA_KEY_FILE" "$CA_KEY_FILE.ucm-old"
        KEY_SAVED="$CA_KEY_FILE.ucm-old"
        # awk ends every line, the last one included
        { awk '{ print }' "$CA_KEY_FILE"; printf '%s\n' "$CA_PUB_KEY"; } > "$CA_KEY_FILE.ucm-edit"
        replace_file "$CA_KEY_FILE.ucm-edit" "$CA_KEY_FILE"
        rm -f "$CA_KEY_FILE.ucm-edit"
    else
        KEY_CREATED=1
        printf '%s\n' "$CA_PUB_KEY" > "$CA_KEY_FILE"
        chmod 644 "$CA_KEY_FILE"
    fi
    ok "CA key added to $CA_KEY_FILE"
}

add_on_top() { # LINES: before every other line, so in no Match block
    if [ "$DRY_RUN" = true ]; then
        info "Would add at the top of $SSHD_CONFIG:"
        printf '%s\n' "$1" | sed 's/^/          /'
        return 0
    fi
    cp -p "$SSHD_CONFIG" "$BACKUP"
    ok "Backup created: $BACKUP"
    CHANGED=1 CONFIG_SAVED=1
    { printf '# Added by the UCM setup script\n%s\n\n' "$1"; cat "$SSHD_CONFIG"; } > "$SSHD_CONFIG.ucm-edit"
    replace_file "$SSHD_CONFIG.ucm-edit" "$SSHD_CONFIG"
    rm -f "$SSHD_CONFIG.ucm-edit"
    ok "Added at the top of $SSHD_CONFIG"
}

reload_sshd() {
    if [ -n "$ROOT" ]; then info "Files are under $ROOT: no sshd is reloaded."; return 0; fi
    if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
        for unit in ssh sshd; do
            if systemctl is-active --quiet "$unit.service" && systemctl reload "$unit.service"; then return 0; fi
        done
        # Socket activated: every connection starts an sshd that reads the files anew
        if systemctl is-active --quiet ssh.socket; then return 0; fi
    fi
    if command -v rc-service >/dev/null 2>&1 && rc-service sshd reload; then return 0; fi
    if command -v service >/dev/null 2>&1 && { service ssh reload || service sshd reload; }; then return 0; fi
    return 1
}

[ -f "$SSHD_CONFIG" ] || { err "sshd_config not found at $SSHD_CONFIG"; exit 1; }
find_sshd
sshd_accepts || { err "sshd refuses the present configuration: nothing was changed."; exit 1; }
'''


def _user_ca_script(pub_key, ca_label, ca_label_sh):
    return rf'''#!/bin/sh
# ============================================================================
# SSH User CA Trust Setup Script
# CA: {ca_label}
# Generated by UCM (Ultimate Certificate Manager)
#
# This script configures sshd to trust certificates signed by the above CA
# for user authentication (TrustedUserCAKeys).
#
# Usage:
#   sudo sh setup_script.sh              # Apply changes
#   sudo sh setup_script.sh --dry-run    # Preview without modifying
# ============================================================================

set -eu

# --- Configuration ---
# A prefix for every path, without a reload: tries the script beside the sshd of this server
ROOT=${{UCM_SETUP_ROOT:-}}
CA_KEY_FILE="$ROOT/etc/ssh/ssh_ca_keys/user_ca.pub"
SSHD_CONFIG="$ROOT/etc/ssh/sshd_config"
PRINCIPALS_DIR="$ROOT/etc/ssh/auth_principals"
DRY_RUN=false

# --- Colors ---
if [ -t 1 ]; then
    RED="\\033[0;31m"
    GREEN="\\033[0;32m"
    YELLOW="\\033[0;33m"
    BLUE="\\033[0;34m"
    BOLD="\\033[1m"
    NC="\\033[0m"
else
    RED="" GREEN="" YELLOW="" BLUE="" BOLD="" NC=""
fi

# --- Helpers ---
info()  {{ printf "%b[INFO]%b  %s\\n" "$BLUE" "$NC" "$1"; }}
ok()    {{ printf "%b[OK]%b    %s\\n" "$GREEN" "$NC" "$1"; }}
warn()  {{ printf "%b[WARN]%b  %s\\n" "$YELLOW" "$NC" "$1"; }}
err()   {{ printf "%b[ERROR]%b %s\\n" "$RED" "$NC" "$1" >&2; }}

# --- Parse arguments ---
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=true ;;
        --help|-h)
            printf "Usage: sudo sh %s [--dry-run]\\n" "$0"
            printf "  --dry-run  Show what would be changed without modifying anything\\n"
            exit 0
            ;;
        *) err "Unknown option: $arg"; exit 1 ;;
    esac
done

# --- Root check ---
if [ "$(id -u)" -ne 0 ]; then
    err "This script must be run as root (or with sudo)."
    exit 1
fi

printf "%b========================================%b\\n" "$BOLD" "$NC"
printf "%bSSH User CA Trust Setup%b\\n" "$BOLD" "$NC"
printf 'CA: %s\n' {ca_label_sh}
if [ "$DRY_RUN" = true ]; then
    printf "%b>>> DRY RUN, no changes will be made <<<%b\\n" "$YELLOW" "$NC"
fi
printf "%b========================================%b\\n\\n" "$BOLD" "$NC"

CA_PUB_KEY='{pub_key}'
{_SSHD_EDIT}
# --- Step 1: Add the CA key to those sshd trusts ---
TRUSTED=$(sshd_value trustedusercakeys)
case "$TRUSTED" in
    ""|none) TRUSTED="" ;;
    *) CA_KEY_FILE=$TRUSTED
       info "sshd already trusts the CA keys of $CA_KEY_FILE" ;;
esac
add_ca_key

# --- Step 2: Make sshd read them, for every user ---
if [ -z "$TRUSTED" ]; then
    LINES_ADDED="TrustedUserCAKeys $CA_KEY_FILE"
    # Not beside a trust already in place: a user without a principals file would lose their login
    case "$(sshd_value authorizedprincipalsfile)" in
        ""|none)
            LINES_ADDED="$LINES_ADDED
AuthorizedPrincipalsFile $PRINCIPALS_DIR/%u"
            if [ "$DRY_RUN" != true ]; then mkdir -p "$PRINCIPALS_DIR"; chmod 755 "$PRINCIPALS_DIR"; fi ;;
        *) ok "AuthorizedPrincipalsFile is already set" ;;
    esac
    add_on_top "$LINES_ADDED"
fi

# --- Step 3: Check what sshd reads, then reload it ---
if [ "$DRY_RUN" != true ]; then
    sshd_accepts || exit 1
    if [ "$(sshd_value trustedusercakeys)" != "$CA_KEY_FILE" ] || ! key_is_in "$CA_KEY_FILE"; then
        err "sshd -T does not show the CA as trusted."
        exit 1
    fi
    CHANGED=""
    ok "sshd trusts the CA (checked with sshd -t and sshd -T)"
    if ! reload_sshd; then
        err "The configuration is in place, but sshd could not be reloaded: reload it yourself."
        exit 1
    fi
fi
PRINCIPALS_FILE=$(sshd_value authorizedprincipalsfile)

# --- Done ---
printf "\\n%b========================================%b\\n" "$BOLD" "$NC"
if [ "$DRY_RUN" = true ]; then
    printf "%bDry run complete, no changes were made.%b\\n" "$YELLOW" "$NC"
else
    printf "%bSetup complete!%b\\n" "$GREEN" "$NC"
fi
printf "%b========================================%b\\n\\n" "$BOLD" "$NC"

if [ "$DRY_RUN" != true ]; then
    info "Next steps:"
    case "$PRINCIPALS_FILE" in
        ""|none) info "  1. Sign user keys with their login name as principal" ;;
        *) info "  1. List the principals of each user, one per line, in: $PRINCIPALS_FILE (%u is the user)" ;;
    esac
    info "  2. Users can then log in with a certificate signed by this CA"
fi
'''


def _host_ca_script(pub_key, ca_label, ca_label_sh, hostname, ca_id):
    hostname_sh = sh_literal(hostname or '')
    return rf'''#!/bin/sh
# ============================================================================
# SSH Host CA Trust Setup Script
# CA: {ca_label}
# Generated by UCM (Ultimate Certificate Manager)
#
# This script configures sshd to present a host certificate signed by the
# above CA, proving the server\'s identity to connecting clients.
#
# Usage:
#   sudo sh setup_script.sh              # Apply changes
#   sudo sh setup_script.sh --dry-run    # Preview without modifying
# ============================================================================

set -eu

# --- Configuration ---
# A prefix for every path, without a reload: tries the script beside the sshd of this server
ROOT=${{UCM_SETUP_ROOT:-}}
CA_KEY_FILE="$ROOT/etc/ssh/ssh_ca_keys/host_ca.pub"
SSHD_CONFIG="$ROOT/etc/ssh/sshd_config"
HOSTNAME={hostname_sh}
DRY_RUN=false

# --- Colors ---
if [ -t 1 ]; then
    RED="\\033[0;31m"
    GREEN="\\033[0;32m"
    YELLOW="\\033[0;33m"
    BLUE="\\033[0;34m"
    BOLD="\\033[1m"
    NC="\\033[0m"
else
    RED="" GREEN="" YELLOW="" BLUE="" BOLD="" NC=""
fi

# --- Helpers ---
info()  {{ printf "%b[INFO]%b  %s\\n" "$BLUE" "$NC" "$1"; }}
ok()    {{ printf "%b[OK]%b    %s\\n" "$GREEN" "$NC" "$1"; }}
warn()  {{ printf "%b[WARN]%b  %s\\n" "$YELLOW" "$NC" "$1"; }}
err()   {{ printf "%b[ERROR]%b %s\\n" "$RED" "$NC" "$1" >&2; }}

# --- Parse arguments ---
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=true ;;
        --help|-h)
            printf "Usage: sudo sh %s [--dry-run]\\n" "$0"
            printf "  --dry-run  Show what would be changed without modifying anything\\n"
            exit 0
            ;;
        *) err "Unknown option: $arg"; exit 1 ;;
    esac
done

# --- Root check ---
if [ "$(id -u)" -ne 0 ]; then
    err "This script must be run as root (or with sudo)."
    exit 1
fi

# --- Resolve hostname ---
if [ -z "$HOSTNAME" ]; then
    HOSTNAME=$(hostname -f 2>/dev/null || hostname)
fi

printf "%b========================================%b\\n" "$BOLD" "$NC"
printf "%bSSH Host CA Trust Setup%b\\n" "$BOLD" "$NC"
printf 'CA: %s\n' {ca_label_sh}
printf "Host: %s\\n" "$HOSTNAME"
if [ "$DRY_RUN" = true ]; then
    printf "%b>>> DRY RUN, no changes will be made <<<%b\\n" "$YELLOW" "$NC"
fi
printf "%b========================================%b\\n\\n" "$BOLD" "$NC"

CA_PUB_KEY='{pub_key}'
{_SSHD_EDIT}
# --- Step 1: Keep the CA key, for the known_hosts of the clients ---
add_ca_key

# --- Step 2: Sign the host key ---
# Find available host keys
HOST_KEY=""
for kt in ed25519 ecdsa rsa; do
    if [ -f "$ROOT/etc/ssh/ssh_host_${{kt}}_key.pub" ]; then
        HOST_KEY="$ROOT/etc/ssh/ssh_host_${{kt}}_key"
        break
    fi
done

if [ -z "$HOST_KEY" ]; then
    err "No SSH host key found in $ROOT/etc/ssh/"
    exit 1
fi

CERT_FILE="${{HOST_KEY}}-cert.pub"
info "Found host key: $HOST_KEY"

if [ -f "$CERT_FILE" ]; then
    warn "Host certificate already exists: $CERT_FILE"
    warn "If you want to re-sign, remove it first and re-run this script."
else
    printf "\\n"
    warn "Host key signing requires the CA private key, which is managed by UCM."
    info "To sign the host key, use one of these methods:"
    printf "\\n"
    info "  Option A: Sign via UCM web interface"
    info "    1. Copy the host public key: $HOST_KEY.pub"
    info "    2. Go to UCM > SSH > Certificates > Sign Host Key"
    info "    3. Upload the public key and specify principals: $HOSTNAME"
    info "    4. Download the signed certificate"
    info "    5. Place it at: $CERT_FILE"
    printf "\\n"
    info "  Option B: Sign via UCM API (API key needs the write:ssh permission)"
    info "    curl -sk -X POST https://<ucm-server>/api/v2/ssh/certificates \\\\"
    info "      -H 'X-API-Key: <api-key>' \\\\"
    info "      -H 'Content-Type: application/json' \\\\"
    info "      -d '{{\"ca_id\": {ca_id}, \"cert_type\": \"host\", \"principals\": [\"$HOSTNAME\"], \"public_key\": \"<contents of $HOST_KEY.pub>\"}}'"
    info "    Then save the \"certificate\" field of the JSON response to: $CERT_FILE"
    printf "\\n"
fi

# --- Step 3: Make sshd present the certificate ---
CURRENT=$(sshd_value hostcertificate)
case "$CURRENT" in
    ""|none) add_on_top "HostCertificate $CERT_FILE" ;;
    "$CERT_FILE") ok "sshd already presents $CERT_FILE" ;;
    *) warn "sshd already presents another host certificate: $CURRENT"
       warn "It is kept. Add the new one yourself if this server needs both." ;;
esac

# --- Step 4: Check what sshd reads, then reload it ---
if [ "$DRY_RUN" != true ]; then
    sshd_accepts || exit 1
    if [ -n "$CONFIG_SAVED" ] && [ "$(sshd_value hostcertificate)" != "$CERT_FILE" ]; then
        err "sshd -T does not show the host certificate."
        exit 1
    fi
    CHANGED=""
    ok "sshd accepts the configuration (checked with sshd -t and sshd -T)"
    if [ ! -f "$CERT_FILE" ]; then
        warn "sshd was not reloaded: the host certificate is not there yet."
    elif ! reload_sshd; then
        err "The configuration is in place, but sshd could not be reloaded: reload it yourself."
        exit 1
    fi
fi

# --- Done ---
printf "\\n%b========================================%b\\n" "$BOLD" "$NC"
if [ "$DRY_RUN" = true ]; then
    printf "%bDry run complete, no changes were made.%b\\n" "$YELLOW" "$NC"
else
    printf "%bSetup complete!%b\\n" "$GREEN" "$NC"
fi
printf "%b========================================%b\\n\\n" "$BOLD" "$NC"

if [ "$DRY_RUN" != true ]; then
    info "Next steps:"
    if [ ! -f "$CERT_FILE" ]; then
        info "  1. Sign the host key via UCM (see instructions above)"
        info "  2. Place the signed certificate at: $CERT_FILE"
        info "  3. Run this script again: it reloads sshd"
    fi
    info "  Clients should add to their ~/.ssh/known_hosts or ssh_known_hosts:"
    info "    @cert-authority * $CA_PUB_KEY"
fi
'''
