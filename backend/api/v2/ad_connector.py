"""
Active Directory connector field validation and tests, shared by the collection
(api/v2/ad_connectors.py); kept apart from SSO's own LDAP provider config (see
models/ad_connector.py's module docstring for why).
"""
import logging
import re

from models import db
from services.ad_connector import health, lookup
from services.ad_connector.health import (
    MAX_PROBE_INTERVAL_SECONDS as MAX_PROBE_INTERVAL,
    MIN_PROBE_INTERVAL_SECONDS as MIN_PROBE_INTERVAL,
)
from utils.datetime_utils import utc_now
from utils.db_transaction import safe_commit
from utils.response import success_response, error_response, test_passed_response, test_verdict_response
from utils.secret_target import keeps_saved_secret, retarget_error

logger = logging.getLogger(__name__)

MAX_SERVER_LEN = 500
MAX_DN_LEN = 500
GLOBAL_CATALOG_PORTS = (3268, 3269)
GLOBAL_CATALOG_REFUSAL = 'the connector must reach a domain controller, not a global catalog'
# ldap3 takes a scheme or a port written in the host over the port field; a bare IPv6 address has several colons
_HOST_WITH_PORT = re.compile(r'://|^[^:]*:[^:]*$|\]:')
# Every configured DC is bound to in turn by the health probe, which runs on
# the scheduler's single thread and waits out _LDAP_CONNECT_TIMEOUT_SECONDS
# on each black-holed one. A long list would delay CRL generation, backups
# and discovery behind it every cycle, so the list is capped at more DCs
# than a domain realistically fails over between.
MAX_SERVERS = 8


def _parse_servers(data):
    """The submitted domain controller list -> ``(joined, error)``.

    Accepts ``servers`` (the list the settings form sends) or the older
    single ``server`` string, so an API client written against the
    one-server shape keeps working. Exactly one of the two returned values
    is ever meaningful.
    """
    raw = data['servers'] if 'servers' in data else data.get('server')
    if raw is not None and not isinstance(raw, (str, list, tuple)):
        return None, error_response('servers must be a hostname or a list of hostnames', 400)
    if isinstance(raw, (list, tuple)) and not all(isinstance(entry, str) for entry in raw):
        # split_servers skips these rather than raising (it also reads a
        # column that could have been hand-edited), so the shape has to be
        # refused here or a client would get a silent 200 having stored
        # fewer servers than it sent.
        return None, error_response('each server must be a hostname string', 400)
    servers = lookup.split_servers(raw)
    for host in servers:
        if len(host) > MAX_SERVER_LEN:
            return None, error_response('server is too long', 400)
        if _HOST_WITH_PORT.search(host):
            return None, error_response('servers are host names; set the port in the port field', 400)
    if len(servers) > MAX_SERVERS:
        return None, error_response(f'at most {MAX_SERVERS} servers are supported', 400)
    joined = lookup.join_servers(servers)
    if len(joined) > MAX_SERVER_LEN:
        return None, error_response('too many servers', 400)
    return joined, None


def _ad_retarget_error(saved, data):
    """The saved bind password stays with the saved DCs, port and TLS trust. The stored
    token is read, so a password this node cannot open still counts as kept."""
    if saved is None or not keeps_saved_secret(data, 'bind_password', saved._bind_password,
                                               blank_clears=True):
        return None
    current = {'port': saved.port or 389, 'use_ssl': bool(saved.use_ssl),
               'verify_ssl': bool(saved.verify_ssl), 'ca_bundle': saved.ca_bundle,
               'bind_dn': saved.bind_dn}
    requested = dict(data)
    if 'servers' in data or 'server' in data:
        joined, err = _parse_servers(data)
        if err:
            return err
        # Dropping a DC sends the secret nowhere new; adding one does
        current['servers'] = 'saved'
        added = set(lookup.split_servers(joined)) - set(lookup.split_servers(saved.server))
        requested['servers'] = 'added' if added else 'saved'
    if 'port' in requested and requested['port'] in (None, ''):
        requested['port'] = 389  # what the update stores for a blank port
    return retarget_error(current, requested, True)


def _ca_bundle(value):
    """(PEM text or None, None), or (None, a 400) for a value that is not text."""
    if value is None:
        return None, None
    if not isinstance(value, str):
        return None, error_response('ca_bundle must be PEM text', 400)
    return value.strip() or None, None


def apply_fields(config, data):
    """Copy the submitted settings onto *config*; an error response, or None. The domain
    SID read for a base DN or a DC list is dropped when either changes."""
    if 'servers' in data or 'server' in data:
        joined, err = _parse_servers(data)
        if err:
            return err
        if joined != (config.server or ''):
            # The health blob is keyed by hostname, so a verdict about a DC
            # that is no longer listed (or a renamed one) must not linger and
            # get applied to the new list. Clearing it means the next probe
            # decides, and until then _connect simply has no opinion.
            config.health = None
            config.domain_sid = None
        config.server = joined or None
    if 'port' in data:
        try:
            config.port = int(data['port']) if data['port'] not in (None, '') else 389
        except (TypeError, ValueError):
            return error_response('port must be an integer', 400)
        # A global catalog searches child domains too, so an account name stops being unique
        if config.port in GLOBAL_CATALOG_PORTS:
            return error_response(GLOBAL_CATALOG_REFUSAL, 400)
    if 'health_probe_interval' in data:
        try:
            interval = int(data['health_probe_interval'])
        except (TypeError, ValueError):
            return error_response('health_probe_interval must be an integer', 400)
        if not (MIN_PROBE_INTERVAL <= interval <= MAX_PROBE_INTERVAL):
            return error_response(
                f'health_probe_interval must be between {MIN_PROBE_INTERVAL} '
                f'and {MAX_PROBE_INTERVAL} seconds', 400)
        config.health_probe_interval = interval
    if 'use_ssl' in data:
        config.use_ssl = bool(data['use_ssl'])
    if 'verify_ssl' in data:
        config.verify_ssl = bool(data['verify_ssl'])
    if 'ca_bundle' in data:
        bundle, err = _ca_bundle(data['ca_bundle'])
        if err:
            return err
        config.ca_bundle = bundle
    if 'base_dn' in data:
        base_dn = (data['base_dn'] or '').strip()
        if len(base_dn) > MAX_DN_LEN:
            return error_response('base_dn is too long', 400)
        # The realm of Kerberos requesters is read from the DC components
        if base_dn and not lookup.realm_of_base_dn(base_dn):
            return error_response('base_dn must name the domain with DC components, '
                                  'such as DC=corp,DC=example', 400)
        if (base_dn or None) != config.base_dn:
            config.domain_sid = None
        config.base_dn = base_dn or None
    if 'bind_dn' in data:
        bind_dn = (data['bind_dn'] or '').strip()
        if len(bind_dn) > MAX_DN_LEN:
            return error_response('bind_dn is too long', 400)
        config.bind_dn = bind_dn or None
    if 'bind_password' in data and data['bind_password'] != '***':
        config.bind_password = data['bind_password'] or None
    if 'enabled' in data:
        config.enabled = bool(data['enabled'])

    # An enabled connector must never bind anonymously, which is what ldap3
    # does whenever either half is missing. Only while enabled: switching a
    # connector off, or filling it in field by field, binds nothing.
    if config.enabled and not config.bind_dn:
        db.session.rollback()
        return error_response('bind_dn is required while the connector is enabled', 400)
    if config.enabled and not config.bind_password:
        # A saved password this node cannot open is named: only typing it again saves
        unreadable = lookup.unreadable_bind_password(config)
        db.session.rollback()
        if unreadable:
            return error_response(unreadable, 400)
        return error_response('bind_password is required while the connector is enabled', 400)
    return None


def refresh_domain_sid(config):
    """Read the SID of the domain head the base DN sits under when the row has none; a failed
    read leaves it empty.
    Every save route calls it, so renewals routed on the SID see the saved connector."""
    if config.domain_sid or not config.base_dn:
        return
    config.domain_sid = lookup.fetch_domain_sid(config)


def run_unsaved_test(data, saved_connector):
    """Test the submitted values; a blank password is the *saved_connector*'s only when
    the target is the one it was saved for."""
    from types import SimpleNamespace

    joined, err = _parse_servers(data)
    if err:
        return err
    if not joined:
        return error_response('server is required', 400)

    # Blank password means "unchanged" (form never re-sends the saved one),
    # not "use an empty password".
    if not (data.get('bind_dn') or '').strip():
        return error_response('bind_dn is required', 400)

    try:
        port = int(data['port']) if data.get('port') else 389
    except (TypeError, ValueError):
        return error_response('port must be an integer', 400)
    if port in GLOBAL_CATALOG_PORTS:
        return error_response(GLOBAL_CATALOG_REFUSAL, 400)
    use_ssl = bool(data.get('use_ssl'))
    verify_ssl = data.get('verify_ssl', True)
    ca_bundle, err = _ca_bundle(data.get('ca_bundle'))
    if err:
        return err

    bind_password = data.get('bind_password')
    if not bind_password:
        # The saved secret only goes to the saved target, trusted the saved way
        saved = saved_connector
        if (saved and saved._bind_password
                and set(lookup.split_servers(joined)) <= set(lookup.split_servers(saved.server))
                and (saved.port or 389, bool(saved.use_ssl), bool(saved.verify_ssl),
                     saved.ca_bundle or None)
                == (port, use_ssl, bool(verify_ssl), ca_bundle)):
            try:
                bind_password = lookup._bind_password(saved)
            except lookup.ADSecretUnreadable as e:
                # named, never taken for a missing one
                return test_verdict_response(str(e), reason='secret_unreadable')
    if not bind_password:
        # Same rule as the save: an anonymous bind is not a connection this
        # connector is allowed to make, so testing one would report a
        # success it will never be configured to repeat.
        return error_response('bind_password is required', 400)

    cfg = SimpleNamespace(
        server=joined,
        port=port,
        use_ssl=use_ssl,
        verify_ssl=verify_ssl,
        ca_bundle=ca_bundle,
        bind_dn=data.get('bind_dn'),
        bind_password=bind_password,
        base_dn=(data.get('base_dn') or '').strip() or None,
    )
    result = lookup.test_connection(cfg)
    if result.get('success'):
        return test_passed_response(result.get('message'), data=result)
    # The per-server breakdown rides along on the failure too: with several
    # DCs configured, "which ones failed and why" is the whole point of the
    # test, and a flat message string can't be rendered per row.
    reason = result.pop('reason', 'failed')
    return test_verdict_response(result.get('message', 'Connection test failed'), reason=reason,
                                 details={'servers': result.get('servers', [])}, data=result)


def run_saved_test(config):
    """Test *config*'s saved settings, record the verdict on the row."""
    if config is None or not config.server:
        return test_verdict_response('AD Connector is not configured', reason='not_configured')

    result = lookup.test_connection(config)
    if result.get('success') and result.get('domain_sid'):
        config.domain_sid = result['domain_sid']
    # The badge reflects the test just run, which is the same per-DC bind the
    # probe performs. Only for an enabled connector (a disabled one serves no
    # lookup), and only when DCs were tried: a refused bind reached none.
    if config.enabled and result.get('servers'):
        health.record(config, [
            (s['server'], s['success'], s['message']) for s in result.get('servers', [])
        ])
    config.last_test_at = utc_now()
    # last_test_result is a String(500) and a multi-DC failure detail can
    # run far past that -- store the verdict, the full per-server breakdown
    # goes back in the response for the settings page to render.
    if result.get('success'):
        config.last_test_result = 'partial' if result.get('partial') else 'success'
    else:
        config.last_test_result = f"failed: {result.get('message')}"[:500]
    safe_commit(logger, 'Failed to record AD Connector test result')

    if result.get('success'):
        return test_passed_response(result.get('message'), data=result)
    # The per-server breakdown rides along on the failure too: with several
    # DCs configured, "which ones failed and why" is the whole point of the
    # test, and a flat message string can't be rendered per row.
    reason = result.pop('reason', 'failed')
    return test_verdict_response(result.get('message', 'Connection test failed'), reason=reason,
                                 details={'servers': result.get('servers', [])}, data=result)
