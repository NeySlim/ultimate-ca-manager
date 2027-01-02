"""What a report says of a certificate, from the columns its certificate was stored with.

Only a row whose columns cannot say it (no certificate, a key the columns do not spell,
unreadable) has its PEM read, by the same properties the model uses."""
from models import Certificate
from utils import key_algorithms

CLASSICAL = ('RSA ', 'EC ', 'DSA ')


def stored_key_type(key_algo):
    """``Certificate.key_type`` as ``key_algo`` spells it; None when only the PEM can say it."""
    if not key_algo:
        return None
    post_quantum = key_algorithms.post_quantum_info(key_algo)
    if post_quantum:
        return post_quantum.label
    registered = key_algorithms.get(key_algo)
    if registered is not None:
        return registered.legacy_key_algo
    return key_algo if key_algo.startswith(CLASSICAL) else None


def columns_say(key_type, key_bits, sig_hash) -> bool:
    """Whether a row with a certificate and this ``stored_key_type`` is described without its PEM.

    An unreadable certificate keeps ``key_algo`` but neither ``key_bits`` nor ``sig_hash``: a row
    missing both is read, as is a classical key with no size."""
    if key_type is None:
        return False
    return key_bits is not None or (not key_type.startswith(CLASSICAL) and sig_hash is not None)


class PemRow:
    """A row of selected columns that parses its certificate or request as the model does."""
    _crt_or_csr = Certificate._crt_or_csr
    key_facts = Certificate.key_facts
    key_type = Certificate.key_type
    signature_algorithm = Certificate.signature_algorithm
    san_entries = Certificate.san_entries

    def __init__(self, row):
        self.__dict__.update(getattr(row, '_mapping', None) or vars(row))
