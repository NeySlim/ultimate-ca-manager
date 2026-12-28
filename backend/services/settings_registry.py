"""One place that says what a system setting means when nobody set it.

`SystemConfig` is a bare key/value table: no defaults, no types, no list of
what exists. Every reader hand-rolled its own query, its own coercion and its
own fallback, and with a dozen readers the fallbacks drifted. The settings API
drifted furthest, because it restates the defaults as literals in its GET
handler rather than asking the code that actually uses them -- so the screen
said the timestamping service was off while `/tsa` was serving, and said the
lockout lasted 300 seconds while the enforcer locked for 900.

What follows is deliberately **not** a tidy-up. Each entry records what the
reader that *decides* already does, so adopting the registry changes what the
API reports and nothing else. One entry is an exception, `mtls_enabled`,
where the deciding reader was itself wrong.

Why several flavours of boolean, rather than one:

* `permissive` reads `yes` / `on` / `1` as true, which is what most runtime
  readers do and what an operator hand-editing the table expects;
* `strict` accepts only the exact string `true`, which is what the readers
  that configure a socket or grandfather a protocol endpoint do;
* `strict_off` refuses only on the exact string `false`, for a safeguard that
  must stay on when its row is garbled (the dedicated TSA signer).

Picking one flavour for everything would silently flip real behaviour. A key
whose deciding reader is strict keeps strict; the flavour is part of what the
key means, so it is written down here instead of being re-derived per caller.
"""

import json
import logging
from typing import Any, Callable, Optional

from utils.request_fields import CHECKED, number, whole_number
from utils.row_id import row_id

logger = logging.getLogger(__name__)

_TRUE_WORDS = frozenset({'true', '1', 'yes', 'on'})
_FALSE_WORDS = frozenset({'false', '0', 'no', 'off'})

# The date styles the SPA can actually render (`stores/dateFormatStore.js`
# VALID_FORMATS). It drops anything else on the floor and keeps the previous
# style, while the settings dropdown -- which has exactly these options --
# shows no selection at all. So the row may only hold one of them.
DATE_FORMATS = ('short', 'iso', 'eu', 'us', 'long')

# The interface's theme families and modes (frontend ThemeContext.jsx); the
# instance default and the guide's drawn pages accept these and nothing else.
THEME_FAMILIES = ('atelier', 'aurore', 'sunset', 'metal', 'verre', 'encre', 'phosphore')
THEME_MODES = ('system', 'dark', 'light')


def as_boolean_word(value) -> Optional[str]:
    """`'true'` / `'false'` for anything that reads as a boolean, else None.

    The settings API converted `True`/`False` and nothing else, so a client
    sending `0` -- `isinstance(0, bool)` is False in Python -- stored the
    string `"0"`, which one reader called on and the other called off.
    """
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return 'true' if value else 'false'
    if isinstance(value, str):
        word = value.strip().lower()
        if word in _TRUE_WORDS:
            return 'true'
        if word in _FALSE_WORDS:
            return 'false'
    return None


# ----------------------------------------------------------------- coercions

def bool_permissive(raw: str, default: bool) -> bool:
    word = str(raw).strip().lower()
    if word in _TRUE_WORDS:
        return True
    if word in _FALSE_WORDS:
        return False
    return default


def bool_strict(raw: str, default: bool) -> bool:
    """Only the exact word `true` enables. Anything else disables."""
    return str(raw).strip().lower() == 'true'


def bool_strict_off(raw: str, default: bool) -> bool:
    """Only the exact word `false` disables. Anything else enables (fails closed)."""
    return str(raw).strip().lower() != 'false'


def integer(raw: str, default: int) -> int:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


def text(raw: str, default: Optional[str]) -> Optional[str]:
    value = str(raw).strip()
    return value or default


def json_list(raw: str, default):
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return default
    return parsed if isinstance(parsed, list) else default


def stored_id(raw):
    """The row a stored setting names by its number, None when it is not one."""
    return row_id(whole_number(raw))


class Setting:
    """A key's default and how a stored value is read.

    `default` may be a callable for the settings whose fallback is computed
    (the ACME public port follows the HTTPS port unless it is pinned).
    """

    __slots__ = ('default', 'coerce', 'why')

    def __init__(self, default, coerce: Callable, why: str = ''):
        self.default = default
        self.coerce = coerce
        self.why = why

    def written_as(self):
        """The field a route accepts for this setting; any value for one it judges itself."""
        return CHECKED

    def fallback(self):
        return self.default() if callable(self.default) else self.default

    def read(self, raw) -> Any:
        fallback = self.fallback()
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return fallback
        return self.coerce(raw, fallback)


# (key, value) pairs already reported, so that a value read on every request is logged once
_reported = set()


class Number(Setting):
    """A whole number with bounds, the same for whoever writes it and whoever reads it.

    A stored value nobody can use never stops UCM: unreadable, negative, or 0 where 0 means
    nothing, it reads as the default; a number out of bounds reads as the nearest bound, what
    the administrator asked for being closer to it than to the default. ``nearest`` False
    (a port, a purge): the default for that one too.
    """

    __slots__ = ('key', 'minimum', 'maximum', 'zero', 'nearest')

    def __init__(self, default, minimum: int, maximum: int, why: str = '', zero=False, nearest=True):
        super().__init__(default, self._usable, why)
        self.key = None
        self.minimum, self.maximum, self.zero, self.nearest = minimum, maximum, zero, nearest

    def written_as(self):
        return number(self.minimum, self.maximum, zero=self.zero)

    def _usable(self, raw, default):
        value = whole_number(raw)
        if value is not None and (self.minimum <= value <= self.maximum or (value == 0 and self.zero)):
            return value
        if value is None or value <= 0 or not self.nearest:
            used = default
        else:
            used = min(max(value, self.minimum), self.maximum)
        self._report(raw, used)
        return used

    def _report(self, raw, used):
        seen = (self.key, str(raw)[:40])
        if seen in _reported:
            return
        if len(_reported) >= 1000:
            _reported.clear()
        _reported.add(seen)
        logger.warning('Setting %s holds %r, which is not %s: using %s. Save the setting again to correct it.',
                       self.key, seen[1], self.written_as().expected, used)


def _https_port_default() -> int:
    from utils.public_endpoints import _https_port
    return _https_port()


SETTINGS = {
    # --- absent means "on", and only the exact word turns it off -----------
    'tsa_enabled': Setting(
        True, bool_strict,
        'the row did not exist before 2.200, so a missing row is an enabled '
        'service; services/tsa_service.tsa_is_enabled decides and is strict'),

    # --- absent means "on", and only the exact word turns it off: RFC 3161 §2.3 wants a
    # dedicated signer; a 2.x TSA signing with its CA had the explicit false written (step 162)
    'tsa_require_dedicated_cert': Setting(
        True, bool_strict_off,
        'services/tsa_service decides: the CA certificate signs timestamps only '
        'when the operator wrote false'),

    # --- absent means "on", read forgivingly ------------------------------
    'hsts_enabled': Setting(
        True, bool_permissive,
        'utils/hsts decides: anything that is not an explicit off is on'),
    'hsts_include_subdomains': Setting(True, bool_permissive,
                                       'same rule as hsts_enabled'),
    'acme.enabled': Setting(
        True, bool_permissive,
        'the dashboard and the documented intent default to enabled; '
        'api/v2/acme.py read only the exact word and disagreed on "yes"'),
    'show_time': Setting(
        True, bool_permissive,
        'auth/session_payload serves the preference to the UI and reads it '
        'through this entry, so the screen and the session cannot disagree'),
    'date_format': Setting(
        'short', lambda raw, default: (
            raw if raw in DATE_FORMATS else default),
        'stores/dateFormatStore.js honours these five names and ignores '
        'anything else, so a word outside the list is the default here too'),

    # --- the theme of whoever chose none, sign-in page included (#485) ------
    'instance_theme_family': Setting(
        'atelier', lambda raw, default: raw if raw in THEME_FAMILIES else default,
        'the interface reads a family outside its list as Atelier'),
    'instance_theme_mode': Setting(
        'system', lambda raw, default: raw if raw in THEME_MODES else default,
        'system follows the browser, as an account that chose nothing does'),

    # --- absent means "off" ------------------------------------------------
    'mtls_enabled': Setting(
        False, bool_strict,
        'gunicorn_config configures the TLS socket on the exact word; a '
        'reader that says yes where the socket says no claims a client '
        'certificate is required when none is asked for'),
    'crl_auto_delete_expired_revoked': Setting(
        False, bool_permissive,
        'services/crl/query decides and reads true/1/yes/on'),
    'crl_auto_purge_stale_serials': Setting(False, bool_permissive,
                                            'same rule as the delete flag'),

    # --- numbers -----------------------------------------------------------
    'session_timeout': Number(
        28800, 300, 86400, 'auth/unified ends an idle session after these seconds'),
    'session_max_lifetime': Number(
        86400, 3600, 2592000, 'auth/unified ends any session after these seconds'),
    'max_login_attempts': Number(
        5, 3, 20, 'under 3 every login would lock at its first failure'),
    'lockout_duration': Number(
        900, 60, 3600,
        'api/v2/sso/helpers is the enforcer; the settings screen showed 300 '
        'while accounts were locked for 900'),
    'min_password_length': Number(8, 6, 32, 'security/password_policy decides'),
    'max_password_length': Number(
        128, 32, 1024, 'never under the largest minimum, or no password would be accepted'),
    'hsts_max_age': Number(31536000, 0, 2147483647, 'seconds; 0 makes browsers forget the policy'),
    'key_recovery_approval_hours': Number(
        168, 1, 720, 'api/v2/key_recovery: an approval never stands longer than chosen', nearest=False),
    'ocsp_response_validity_hours': Number(
        24, 1, 168, 'services/ocsp_service: over 7 days, a cached answer would mask a revocation'),
    'ocsp_responder_renew_days': Number(30, 1, 365, 'services/ocsp_responder_renewal decides'),
    'backup_retention_days': Number(30, 1, 3650, 'services/backup/schedule decides'),
    'backup_max_total_mb': Number(0, 0, 1024 * 1024, 'MiB of all archives, 0 for no ceiling'),
    'audit_retention_days': Number(
        0, 7, 1825, 'days, 0 keeps every log: services/retention_service purges nothing on a value '
        'it cannot use', zero=True, nearest=False),
    'auto_renewal_days': Number(
        30, 1, 365,
        'the scheduler and services/acme/ari._DEFAULT_RENEW_BEFORE_DAYS held '
        'the same 30 in two places; one number now'),
    'http_protocol_port': Number(
        8080, 1, 65535, 'protocol_http_server binds it, 0 turns it off', zero=True, nearest=False),
    'acme_public_port': Number(
        _https_port_default, 1, 65535,
        'utils/public_endpoints builds the advertised directory URL and '
        'follows the HTTPS port; the settings screen showed a flat 443', nearest=False),
    'acme.client.renewal_days': Number(30, 1, 60, 'services/acme_renewal_service decides'),
    'acme.client.dns_propagation_timeout': Number(120, 0, 3600, 'seconds'),
    'acme.client.dns_propagation_delay': Number(10, 0, 300, 'seconds'),
    'acme.client.tls_alpn_port': Number(443, 1, 65535, 'the TLS-ALPN-01 listener', nearest=False),
    'est_validity_days': Number(365, 1, 3652058, 'api/est_protocol decides'),
    'scep_challenge_validity': Number(24, 1, 720, 'hours, api/scep_protocol decides'),
    'scep_time_skew_minutes': Number(10, 1, 1440, 'services/scep/scep_service decides'),
    'auto_update_hour': Number(3, 0, 23, 'services/updates decides'),
    'syslog_port': Number(514, 1, 65535, 'services/syslog_service decides', nearest=False),

    # --- values whose absence is itself meaningful -------------------------
    'ct_log_urls': Setting(
        None, json_list,
        'utils/ct_client reads absent as "use the built-in log list"; the '
        'settings screen reported an empty list, which reads as "no logs"'),
    # Not a divergence to collapse: the settings API answers "what did the
    # operator configure" (absent, so nothing) while the client service
    # answers "what address do I register with". An installation that never
    # set the key still has to be able to create its account row, and the
    # address is overwritten at registration, so the placeholder stays.
    'acme.client.email': Setting(
        'admin@localhost', text,
        'services/acme/acme_client_service registers with this when the '
        'operator set no address; readers that can refuse keep treating an '
        'absent row as "not configured"'),

    # --- how long delivery history is kept --------------------------------
    # Two windows, because the two kinds of row answer different questions.
    # Zero or less keeps that kind for ever, which is how one window is
    # turned off without turning the task off.
    'deliveries.retention.succeeded_days': Setting(
        30, integer,
        'services/delivery_retention: a delivered row is history; the '
        'operator reads the endpoint, not the thirty-first copy of a '
        'successful POST'),
    'deliveries.retention.failed_days': Setting(
        90, integer,
        'services/delivery_retention: a failed row is what gets opened when '
        'someone asks why a notification never arrived, so it outlives the '
        'successful ones'),
}


for _key, _setting in SETTINGS.items():
    if isinstance(_setting, Number):
        _setting.key = _key


def effective(key: str):
    """The value this setting has right now, default included.

    Raises KeyError for a key with no registry entry, so a typo is a failure
    here rather than a silent default somewhere far away.
    """
    setting = SETTINGS[key]
    try:
        from utils.config_snapshot import config_row
        row = config_row(key)
    except Exception as exc:                       # no table yet, no app, ...
        logger.debug('settings registry could not read %s: %s', key, exc)
        return setting.fallback()
    return setting.read(row.value if row else None)


def default_for(key: str):
    """What this setting falls back to, without touching the database."""
    return SETTINGS[key].fallback()
