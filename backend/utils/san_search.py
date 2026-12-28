"""Finding a certificate by a subject alternative name (DNS, IP, email, URI, UPN)."""
import json
from ipaddress import ip_address

from models import Certificate
from utils.request_names import a_labels

SAN_COLUMNS = ('san_dns', 'san_ip', 'san_email', 'san_uri', 'san_upn')


def _spellings(search: str) -> list:
    """*search* as typed, and as the certificate stores it: the short form of an address, the
    A-labels of an internationalized name."""
    forms = [search]
    try:
        forms.append(str(ip_address(search.strip('[]'))))
    except ValueError:
        forms.append(a_labels(search))
    return list(dict.fromkeys(forms))


def san_search_terms(search: str) -> list:
    """The conditions, any of which says a SAN of a certificate contains *search*. The columns hold JSON
    lists: the text is written as JSON writes it, and the marks of the list itself find nothing."""
    if not search.strip('[]", '):
        return []
    patterns = []
    for form in _spellings(search):
        text = json.dumps(form)[1:-1]
        patterns.append('%' + text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%')
    return [getattr(Certificate, column).ilike(pattern, escape='\\') for column in SAN_COLUMNS for pattern in patterns]
