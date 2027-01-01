"""CSR and certificate decode routes"""
import base64

from flask import request
from cryptography import x509
from cryptography.hazmat.backends import default_backend

from auth.unified import require_auth
from fips_mode import FipsRestricted
from services.smart_import.parser import PasswordNotTried, open_pkcs12
from utils.key_cost import RequestTooCostly
from utils.pkcs12_import import refuse_pkcs12_import
from utils.response import success_response, error_response

from . import tools_bp, csr_to_dict, logger, TOOL_KEY_SCOPES
from .chain import chain_entry, issuance_order, subject_of, unique_by_der

# 256 KiB is plenty for any single cert, CSR, or short chain.
# Caps DoS via large base64-inflated payloads on parser-heavy endpoints.
MAX_DECODE_BYTES = 256 * 1024
# A fullchain or a bundle of trust anchors fits; each certificate is decoded whole and ordered by name
MAX_DECODE_CERTS = 32


def _check_size(*fields, limit=MAX_DECODE_BYTES):
    if sum(len(field) for field in fields) > limit:
        return error_response(f'Input too large (max {limit // 1024} KB)', 413)
    return None


# The two labels pyca reads as a certificate
_PEM_LABELS = ('CERTIFICATE', 'X509 CERTIFICATE')


def _next_begin(text, at):
    """(position, label) of the next certificate BEGIN line from *at*, (-1, None) when none."""
    found = [(text.find(f'-----BEGIN {label}-----', at), label) for label in _PEM_LABELS]
    found = [item for item in found if item[0] >= 0]
    return min(found) if found else (-1, None)


class _TooManyBlocks(ValueError):
    pass


def _pem_certificates(text):
    """(certificates, unread): every CERTIFICATE block that reads, and the 1-based positions of
    those that do not (a cut-off one included), found by plain search, never a regex.
    More than MAX_DECODE_CERTS blocks raises _TooManyBlocks; a BEGIN with no END after it ends the reading."""
    try:
        certs = x509.load_pem_x509_certificates(text.encode())
        # A block never closed is skipped by the loader: every BEGIN must give a certificate
        if len(certs) == sum(text.count(f'-----BEGIN {label}-----') for label in _PEM_LABELS):
            # Copies count toward the ceiling as the slow path counts them: every block given
            if len(certs) > MAX_DECODE_CERTS:
                raise _TooManyBlocks()
            return certs, []
    except ValueError:
        pass
    certs, unread, at, position = [], [], 0, 0
    while True:
        start, label = _next_begin(text, at)
        if start < 0:
            return certs, unread
        position += 1
        if position > MAX_DECODE_CERTS:
            raise _TooManyBlocks()
        begin, end_line = f'-----BEGIN {label}-----', f'-----END {label}-----'
        end = text.find(end_line, start + len(begin))
        if end < 0:
            # No END of its label after it: this block never closes. A block of the other label
            # may still follow: the reading goes on there, otherwise it stops
            unread.append(position)
            other = next(name for name in _PEM_LABELS if name != label)
            following = text.find(f'-----BEGIN {other}-----', start + len(begin))
            if following < 0:
                return certs, unread
            at = following
            continue
        # A BEGIN before this block's END: this block was never closed
        following, _ = _next_begin(text, start + len(begin))
        if 0 <= following < end:
            unread.append(position)
            at = following
            continue
        at = end + len(end_line)
        try:
            certs.append(x509.load_pem_x509_certificate(text[start:at].encode()))
        except ValueError:
            unread.append(position)


def _completes_pending_request(cert):
    """Whether importing *cert* as a CA takes the key of a request waiting for it (cert_import).
    Said only to an account with write:cas, the one that may import it: no one else learns of the request."""
    from flask import g
    from auth.unified import has_permission
    from services.import_service import (
        extract_cert_info, find_existing_ca, find_pending_csr_for_certificate, is_ca_certificate)
    if not has_permission('write:cas', getattr(g, 'permissions', None) or []) or not is_ca_certificate(cert):
        return False
    # A CA already stored is updated in place (or refused): the request's key is not taken
    try:
        if find_existing_ca(extract_cert_info(cert), cert, any_validity=True) is not None:
            return False
        pending = find_pending_csr_for_certificate(cert)
    except Exception:
        return False
    return bool(pending is not None and pending.prv)


@tools_bp.route('/decode-csr', methods=['POST'])
@require_auth(key_scopes=TOOL_KEY_SCOPES)
def decode_csr():
    """Decode a CSR and return its contents"""
    data = request.get_json() or {}
    pem_data = data.get('pem', '').strip()

    if not pem_data:
        return error_response('CSR data is required', 400)
    err = _check_size(pem_data)
    if err:
        return err

    try:
        csr = None

        # Check for BASE64-encoded binary (DER)
        if pem_data.startswith('BASE64:'):
            raw_bytes = base64.b64decode(pem_data[7:])
            csr = x509.load_der_x509_csr(raw_bytes, default_backend())
        else:
            # Try to load as PEM
            if '-----BEGIN' not in pem_data:
                pem_data = f"-----BEGIN CERTIFICATE REQUEST-----\n{pem_data}\n-----END CERTIFICATE REQUEST-----"
            csr = x509.load_pem_x509_csr(pem_data.encode(), default_backend())

        result = csr_to_dict(csr)
        return success_response(data=result)

    except Exception as e:
        logger.error(f'Failed to decode CSR: {e}')
        return error_response('Failed to decode CSR', 400)


@tools_bp.route('/decode-cert', methods=['POST'])
@require_auth(key_scopes=TOOL_KEY_SCOPES)
def decode_cert():
    """Decode a certificate and return its contents"""
    data = request.get_json() or {}
    pem_data = data.get('pem', '').strip()

    if not pem_data:
        return error_response('Certificate data is required', 400)
    err = _check_size(pem_data)
    if err:
        return err

    try:
        certs = []
        unread = []
        input_format = None

        # Check for BASE64-encoded binary (DER)
        if pem_data.startswith('BASE64:'):
            raw_bytes = base64.b64decode(pem_data[7:])
            # Try DER certificate first
            try:
                certs = [x509.load_der_x509_certificate(raw_bytes, default_backend())]
                input_format = 'der'
            except Exception:
                pass
            # Try PKCS7 DER
            if not certs:
                try:
                    from cryptography.hazmat.primitives.serialization import pkcs7
                    certs = pkcs7.load_der_pkcs7_certificates(raw_bytes)
                    input_format = 'pkcs7'
                except Exception:
                    pass
            # Try PKCS12
            if not certs:
                refuse_pkcs12_import(raw_bytes)
                try:
                    # Even without a password, the MAC and the layers derive keys: costed first
                    _, cert, chain = open_pkcs12(raw_bytes, None)
                    if cert:
                        certs = [cert]
                    if chain:
                        certs.extend(chain)
                    input_format = 'pkcs12'
                except FipsRestricted:
                    raise
                except PasswordNotTried as e:
                    return error_response(str(e), 400)
                except RequestTooCostly as e:
                    return error_response(str(e), 413)
                except Exception:
                    pass
        else:
            # Try PEM certificate
            try:
                if any(f'-----BEGIN {label}-----' in pem_data for label in _PEM_LABELS):
                    # Every CERTIFICATE block, other blocks (a key) skipped; an unreadable one named
                    certs, unread = _pem_certificates(pem_data)
                    input_format = 'pem'
                elif '-----BEGIN PKCS7-----' in pem_data:
                    from cryptography.hazmat.primitives.serialization import pkcs7
                    certs = pkcs7.load_pem_pkcs7_certificates(pem_data.encode())
                    input_format = 'pkcs7'
                else:
                    # Try wrapping as PEM cert
                    wrapped = f"-----BEGIN CERTIFICATE-----\n{pem_data}\n-----END CERTIFICATE-----"
                    certs = [x509.load_pem_x509_certificate(wrapped.encode(), default_backend())]
                    input_format = 'pem'
            except _TooManyBlocks:
                return error_response(f'Too many certificates: the decoder reads at most {MAX_DECODE_CERTS} certificates', 400)
            except Exception:
                pass

        if not certs:
            return error_response('Failed to decode certificate. Supported formats: PEM, DER, PKCS7, PKCS12', 400)

        items = unique_by_der(certs)
        if len(items) > MAX_DECODE_CERTS:
            return error_response(f'Too many certificates: the decoder reads at most {MAX_DECODE_CERTS} certificates', 400)

        # The certificate that issues none of the others, then its issuance path, then the rest
        subject = subject_of(items)
        path, rest = issuance_order(subject, [item for item in items if item is not subject])
        result = chain_entry(subject[1], subject[0], True, fields=None)
        result.update(input_format=input_format, certificate_count=len(items), unread_blocks=unread,
                      completes_pending_request=_completes_pending_request(subject[1]))
        if len(items) > 1:
            result['chain'] = ([chain_entry(cert, index, True, fields=None) for index, cert in path[1:]]
                               + [chain_entry(cert, index, False, fields=None) for index, cert in rest])
        return success_response(data=result)

    except FipsRestricted:
        raise  # the app handler answers 400 with the FIPS problem type
    except Exception as e:
        logger.error(f'Failed to decode certificate: {e}')
        return error_response('Failed to decode certificate', 400)
