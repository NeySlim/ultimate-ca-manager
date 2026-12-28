"""The body a webhook sends when it has a payload template (#526).

``{{event}}``, ``{{timestamp}}``, ``{{summary}}``, ``{{data}}`` and any field of ``data`` by path.
Without a filter a value is escaped for the inside of a JSON string; ``|json`` writes a whole value.
"""
import json
import secrets

from utils import placeholders
from utils.placeholders import MAX_TEMPLATE_CHARS

VARIABLES = ('event', 'timestamp', 'summary', 'data')
DEFAULT_FILTER = 'jsonstr'
MAX_VARIABLES = 200
MAX_BODY_BYTES = 1024 * 1024
_VAR_RE = placeholders.pattern(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_-]+)*')
# They start with a letter no JSON escape takes, in clear as in base64: a template cannot lean on a value
_SAMPLES = {'event': 'g.event', 'timestamp': '2026-01-01T00:00:00Z'}
_HOSTILE = 'g", "y": "\\\n'
_NOT_JSON = ("payload_template does not render valid JSON: write a value as \"{{name}}\" inside quotes, "
             "or as {{name|json}} without quotes for a whole JSON value")


def _known(name: str) -> bool:
    return name in VARIABLES or name.startswith('data.')


def _as_text(value) -> str:
    """A value inside a string: nothing for null, the JSON text of what is not text."""
    if value is None:
        return ''
    return value if isinstance(value, str) else json.dumps(value)


def _parsed(body: str, mark: str = None):
    """ValueError unless *body* is JSON (NaN and Infinity are not) and none of its keys holds *mark*."""
    def refuse(constant):
        raise ValueError(f'{constant} is not JSON')
    keys = []
    try:
        json.loads(body, parse_constant=refuse, object_pairs_hook=lambda pairs: keys.extend(k for k, _ in pairs))
    except (ValueError, RecursionError):
        raise ValueError(_NOT_JSON) from None
    if mark and any(mark in key for key in keys):
        raise ValueError('payload_template uses a variable in the name of a field: write the names out, '
                         'a value could take the place of another field')


def _check(template: str) -> None:
    """ValueError on a template that some event could turn into something else than the JSON it draws."""
    if len(template) > MAX_TEMPLATE_CHARS:
        raise ValueError(f'payload_template is too long (max {MAX_TEMPLATE_CHARS} characters)')
    if len(placeholders.parse(template, _VAR_RE, _known, DEFAULT_FILTER)) > MAX_VARIABLES:
        raise ValueError(f'payload_template uses variables too many times (max {MAX_VARIABLES})')
    # Where the variables stand, whatever their filter writes
    mark = f'g{secrets.token_hex(16)}'
    _parsed(placeholders.substitute(template, _VAR_RE, lambda _name, flt: f'"{mark}"' if flt == 'json' else mark,
                                    DEFAULT_FILTER), mark)
    # Hostile, then absent: whatever an event carries, the body stays JSON
    for sample in (_HOSTILE, None):
        _parsed(placeholders.substitute(
            template, _VAR_RE, lambda name, flt: _write(_SAMPLES.get(name, sample), flt), DEFAULT_FILTER))


def _write(value, flt: str) -> str:
    return placeholders.apply_filter(value if flt == 'json' else _as_text(value), flt)


def _field(data, path):
    """The field of *data* at *path* (a number indexes a list), None when the event does not carry it."""
    for part in path:
        if isinstance(data, dict):
            data = data.get(part)
        elif isinstance(data, list) and part.isdigit() and len(part) < 7 and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def render(template: str, event: str, timestamp: str, data) -> str:
    """The body of one delivery; ValueError on a template the API would refuse (an archive may hold one)
    and past MAX_BODY_BYTES, before the values are put together."""
    _check(template)
    size = len(_VAR_RE.sub('', template).encode('utf-8'))

    def value_of(name):
        if name == 'summary':
            return summary(event, data)
        root, *path = name.split('.')
        return _field({'event': event, 'timestamp': timestamp, 'data': data}[root], path)

    def write(name, flt):
        nonlocal size
        text = _write(value_of(name), flt)
        size += len(text)  # ASCII: every filter the check lets through escapes the rest
        if size > MAX_BODY_BYTES:
            raise ValueError(f'the body would exceed {MAX_BODY_BYTES} bytes: name the fields it needs '
                             'instead of the whole data')
        return text
    body = placeholders.substitute(template, _VAR_RE, write, DEFAULT_FILTER)
    _parsed(body)
    return body


def clean_template(value):
    """The template to store, None for none; ValueError on one that could send something else than JSON."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError('payload_template must be text or null')
    if not value.strip():
        return None
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise ValueError('payload_template is not valid text') from None
    _check(value)
    return value


# --- the summary ----------------------------------------------------------------

def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _word(*values) -> str:
    """The first value that is a text or a number, on one line."""
    for value in values:
        if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).strip():
            return ' '.join(str(value).split())
    return ''


def _named(noun: str, row: dict, *keys) -> str:
    """« Certificate www.example.net », by its id without a name, by the noun alone without either."""
    name = _word(*(row.get(k) for k in keys), row.get('id') and f"#{_word(row.get('id'))}")
    return f'{noun} {name}' if name else noun


def _after(text: str, value, form: str = ': {}') -> str:
    """*text* followed by *value* in *form*, or alone without a value."""
    said = _word(value)
    return text + form.format(said) if said else text


def _day(row: dict) -> str:
    """The end date, nothing for a certificate without expiry (stored as 9999-12-31)."""
    return '' if row.get('no_expiry') is True else _word(row.get('valid_to'))[:10]


def _certificate(d, noun='certificate'):
    return _named(noun, _dict(d.get('certificate')), 'common_name', 'descr', 'subject', 'serial_number')


def _expires(d, name, row):
    days = d.get('days_left')
    when = (f"in {days} day{'' if days == 1 else 's'}" if isinstance(days, int) else 'soon')
    return _after(f"{name} expires {when}", _day(_dict(d.get(row))), ' ({})')


def _left_behind(d):
    binding = _dict(d.get('binding'))
    what = 'the HTTPS certificate of UCM' if binding.get('type') == 'https' else _after(
        'deployment target', binding.get('target_name'), ' {}')
    return f"The renewal of {_certificate(d)} left {what} on the previous certificate"


def _ca_name(d):
    return _named('CA', _dict(d.get('ca')), 'descr', 'common_name', 'subject')


def _ca(verb):
    return lambda d: f"{_ca_name(d)} was {verb}"


def _deployment(d):
    what = _after('the CRL of', _ca_name(d), ' {}') if d.get('ca') else _certificate(d)
    return _after(f"Deployment of {what}{_after('', _dict(d.get('target')).get('name'), ' to {}')} failed", d.get('error'))


def _request(verb):
    def said(d):
        csr = _dict(d.get('csr'))
        text = _after('Approval request', csr.get('id'), ' {}')
        text = _after(text, _word(_dict(csr.get('request_summary')).get('label'), _dict(csr.get('request_summary')).get('cn')), ' for {}')
        return _after(f'{text} was {verb}', d.get('reason'))
    return said


def _template(verb):
    return lambda d: f"{_named('Certificate template', _dict(d.get('template')), 'name')} was {verb}"


def _preflight(d):
    domains = d.get('domains')
    names = ', '.join(filter(None, map(_word, domains))) if isinstance(domains, list) else ''
    return _after('ACME preflight', names, ' for {}') + (' passed' if d.get('ok') is True else ' failed')


def _acme_order(d):
    return _named('', _dict(d.get('order')), 'primary_domain').strip() or 'an order'


def _acme_revocation(d):
    return _after(f"Revocation of {_after('the replaced certificate', d.get('serial_number'), ' {}')} "
                  f"of {_acme_order(d)} failed at its CA", d.get('error'))


def _versions(form):
    """*form* with the versions of an update event, each left out when unknown."""
    def said(d):
        update = _dict(d.get('update'))
        text = form.format(old=_after('', update.get('current_version'), ' from {}'),
                           new=_after('', update.get('latest_version'), ' to {}'))
        return _after(text, update.get('error'))
    return said


def _available(d):
    update = _dict(d.get('update'))
    return _after(f"UCM {_word(update.get('latest_version')) or 'update'} is available",
                  update.get('current_version'), ' (installed: {})')


_SUMMARIES = {
    'test': lambda d: 'This is a test webhook from UCM',
    'certificate.issued': lambda d: f"{_certificate(d, 'Certificate')} was issued",
    'certificate.revoked': lambda d: _after(f"{_certificate(d, 'Certificate')} was revoked", d.get('reason'), ' ({})'),
    'certificate.unheld': lambda d: f'The hold on {_certificate(d)} was lifted',
    'certificate.renewed': lambda d: _after(f"{_certificate(d, 'Certificate')} was renewed",
                                            _day(_dict(d.get('certificate'))), ', valid until {}'),
    'certificate.expiring': lambda d: _expires(d, _certificate(d, 'Certificate'), 'certificate'),
    'certificate.expired': lambda d: _after(f"{_certificate(d, 'Certificate')} expired",
                                            _day(_dict(d.get('certificate'))), ' ({})'),
    'certificate.imported': lambda d: f"{_certificate(d, 'Certificate')} was imported",
    'certificate.deleted': lambda d: f"{_certificate(d, 'Certificate')} was deleted",
    'certificate.binding_left_behind': _left_behind,
    'certificate.auto_renewal_failed': lambda d: _after(f'Auto-renewal of {_certificate(d)} failed', d.get('error')),
    'deployment.failed': _deployment,
    'ca.created': _ca('created'),
    'ca.updated': _ca('updated'),
    'ca.deleted': _ca('deleted'),
    'ca.expiring': lambda d: _expires(d, _ca_name(d), 'ca'),
    'ca.expired': lambda d: _after(f'{_ca_name(d)} expired', _day(_dict(d.get('ca'))), ' ({})'),
    'csr.submitted': lambda d: f"{_named('CSR', _dict(d.get('csr')), 'common_name', 'descr', 'subject')} was submitted",
    'csr.approved': _request('approved'),
    'csr.rejected': _request('rejected'),
    'template.created': _template('created'),
    'template.updated': _template('updated'),
    'acme.preflight': _preflight,
    'acme_order.renewal_failed': lambda d: _after(f'ACME renewal of {_acme_order(d)} failed', d.get('error')),
    'acme_order.revocation_failed': _acme_revocation,
    'crl.updated': lambda d: f"{_after('CRL', _dict(d.get('crl')).get('crl_number'), ' {}')} was published",
    'system.update_available': _available,
    'system.update_initiated': _versions('The update of UCM{old}{new} has started'),
    'system.update_installed': _versions('UCM was updated{old}{new}'),
    'system.update_failed': _versions('The update of UCM{new} failed'),
}


def summary(event: str, data) -> str:
    """One readable sentence in English for *event*, from what its ``data`` carries."""
    said = _SUMMARIES.get(event)
    return said(_dict(data)) if said else _after('UCM event', event)
