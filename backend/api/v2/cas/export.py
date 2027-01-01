"""
CAs Export Operations
"""

from . import bp
from flask import request, Response, g
import base64
import logging

from auth import ca_scope
from auth.unified import require_auth, has_permission
from utils.response import success_response, error_response
from utils.kept_keys import refuse_kept_key
from utils.sanitize import content_disposition
from utils.datetime_utils import utc_isoformat
from models import CA, Certificate, db
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from utils.pkcs12_export import pkcs12_encryption
from utils.algorithm_refusal import refuse_unexportable_key
from utils.p7b import p7b_from_pems
from utils.delivered_chain import chain_gap, complete_chain, deliver_chain, not_built, without_chain
from utils.export_pems import readable_pems, skipped_headers, nothing_readable
import fips_mode
from fips_mode import FipsRestricted
from utils.key_codec import load_pem_bytes

from utils.export_password import validate_export_password
from utils.export_options import BOOL, FORMAT, PASSWORD, TEXT, read_export_options
from services.key_export_audit import audit_key_export, encrypt_key_pem

logger = logging.getLogger(__name__)


def _own_certificate(ca, variant, explicit):
    """*ca*'s certificate PEM: its cross-certificate only when the caller named a variant."""
    from utils.ca_chain import issuer_chain
    return issuer_chain(ca, variant)[0].pem if explicit else base64.b64decode(ca.crt)


def chain_and_gap(ca, variant='auto', explicit=False):
    """``(certificates above *ca*, their ChainGap or None)``, the root included. The CAs above follow the
    served rule, then the known issuers complete them as they do for a certificate."""
    from api.v2.certificates.export import _resolve_issuer_cert
    from utils.ca_chain import issuer_chain

    def load(pem):
        try:
            return x509.load_pem_x509_certificate(pem, default_backend())
        except Exception:
            return None
    own, *above = [load(link.pem) for link in issuer_chain(ca, variant, substitute_start=explicit)]
    chain = complete_chain([c for c in above if c is not None], own, _resolve_issuer_cert)
    return chain, chain_gap(own, chain, issuer=ca.issuer, is_ca=True)


def gap_of(ca, variant):
    """What the export of *ca* with *variant* lacks, as its variants show it; None when complete."""
    from utils.ca_chain import ChainVariantError
    if not ca.crt:
        return None
    try:
        gap = chain_and_gap(ca, variant, explicit=variant != 'auto')[1]
    except ChainVariantError:
        return None
    except Exception as e:  # noqa: BLE001  # the variants are still listed
        gap = not_built(ca.issuer, e, logger)
    return gap.as_data() if gap else None


def _requested_variant(source, ca):
    """``(variant, None)``, or ``(None, 400 response)`` when the chain of *ca* cannot present it."""
    from utils.ca_chain import AUTO, ChainVariantError, check_variant
    value = source.get('chain_variant') or AUTO
    try:
        check_variant(ca, value)
    except ChainVariantError as exc:
        return None, error_response(str(exc), 400)
    return value, None


def _bulk_pems(cas, option):
    """The CA certificates of a bulk export, each followed by the cross-certificates *option* adds.

    ``primary`` (default) adds none, ``auto`` the served ones, ``all`` every attached one, ``cross:<id>`` that one.
    Returns ``(pems, skipped)``: an unreadable certificate is skipped and named (a cross-certificate as ``cross:<id>``).
    Raises ChainVariantError for any other value."""
    from services.ca import cross_certs
    from utils.ca_chain import ChainVariantError, parse_variant
    value = option or 'primary'
    wanted = parse_variant(value) if value != 'all' else 'all'
    entries, found = [], False
    for ca in cas:
        entries.append((ca.id, ca.crt))
        if wanted == 'primary':
            continue
        if wanted == 'auto':
            rows = [r for r in [cross_certs.served_for(ca)] if r is not None]
        elif wanted == 'all':
            rows = list(ca.cross_certificates)
        else:
            rows = [r for r in ca.cross_certificates if r.id == wanted[1]]
            found = found or bool(rows)
        entries.extend((f'cross:{r.id}', r.crt) for r in rows)
    if isinstance(wanted, tuple) and not found:
        raise ChainVariantError(f'Cross-certificate {value} does not exist')
    return readable_pems(entries, 'CA')


# The bounds, and the reason for the ceiling, now live in
# utils/export_password next to the five other routes that hand out an
# encrypted bundle. This one used to allow four characters where the export
# dialog required eight, and was the only route with a ceiling at all.
def _validate_export_password(password):
    """Return error string or None. Empty means "do not encrypt"."""
    return validate_export_password(password, allow_empty=True)


def _audit_key_export(ca, export_format, password):
    # An offline CA's key leaves as stored, encrypted under its offline password
    audit_key_export('ca', ca.id, ca.descr or ca.refid, export_format, password,
                     sealed=bool(ca.offline and ca.prv))


@bp.route('/api/v2/cas/export', methods=['GET', 'POST'])
@require_auth(['read:cas'], ca_scoped=True)
def export_all_cas():
    """Export all CA certificates in various formats"""

    if request.method == 'POST' and request.is_json:
        data = request.get_json()
        export_format = data.get('format', 'pem').lower()
        variant_option = data.get('chain_variant')
    else:
        export_format = request.args.get('format', 'pem').lower()
        variant_option = request.args.get('chain_variant')
    try:
        told, refused = without_chain(data if request.method == 'POST' and request.is_json else request.args)
    except ValueError as exc:
        return error_response(str(exc), 400)
    if refused:
        return refused

    cas = CA.query.filter(CA.crt.isnot(None), CA.crt != '', ca_scope.ca_filter('read:cas')).all()
    if not cas:
        return error_response('No CAs to export', 404)
    if export_format not in ('pem', 'pkcs7', 'p7b'):
        return error_response('Bulk export only supports PEM and P7B formats. Use individual export for DER/PKCS12/PFX', 400)

    from utils.ca_chain import ChainVariantError
    try:
        pems, skipped = _bulk_pems(cas, variant_option)
    except ChainVariantError as exc:
        return error_response(str(exc), 400)
    if not pems:
        return nothing_readable(skipped, 'CA')
    headers = {**skipped_headers(skipped, 'CAs'), **told}

    try:
        if export_format == 'pem':
            pem_data = b''
            for pem_cert in pems:
                pem_data += pem_cert
                if not pem_data.endswith(b'\n'):
                    pem_data += b'\n'

            return Response(
                pem_data,
                mimetype='application/x-pem-file',
                headers={**headers, 'Content-Disposition': 'attachment; filename="ca-certificates.pem"'}
            )

        return Response(
            p7b_from_pems(pems),
            mimetype='application/x-pkcs7-certificates',
            headers={**headers, 'Content-Disposition': 'attachment; filename="ca-certificates.p7b"'}
        )

    except Exception as e:
        logger.error(f"Export failed: {e}")
        return error_response('Export failed', 500)


EXPORT_FORMATS = ('pem', 'der', 'pkcs7', 'p7b', 'key', 'pkcs12', 'pfx', 'jks')
EXPORT_OPTIONS = {
    'format': FORMAT, 'include_key': BOOL, 'include_chain': BOOL,
    'password': PASSWORD, 'legacy': BOOL, 'chain_variant': TEXT, 'require_chain': BOOL,
}


@bp.route('/api/v2/cas/<int:ca_id>/export', methods=['GET', 'POST'])
@require_auth(['read:cas'], ca_scoped=True)
def export_ca(ca_id):
    """
    Export CA certificate in various formats

    Params (query or POST body):
        format: pem (default), der, pkcs12
        include_key: bool - Include private key
        include_chain: bool - Include parent CA chain; X-Chain-Incomplete tells what it lacks
        require_chain: bool - 409 instead of an incomplete chain
        password: string - Required for PKCS12
    """

    ca = ca_scope.usable_ca(ca_id, 'read:cas')

    if not ca.crt:
        return error_response('CA certificate data not available', 400)

    opts, refused = read_export_options(EXPORT_OPTIONS, EXPORT_FORMATS, 'CA')
    if refused:
        return refused
    export_format = opts.get('format', 'pem')
    include_key = opts.get('include_key', False)
    include_chain = opts.get('include_chain', False)
    password = opts.get('password')
    legacy = opts.get('legacy', False)  # 3DES/SHA-1 profile (#331)
    variant, variant_err = _requested_variant(opts, ca)
    # A GET reads no password, so it serves no key
    if request.method != 'POST' and (include_key or export_format in ('pkcs12', 'pfx', 'jks', 'key')):
        return error_response(
            'Password and private key exports must use POST with a JSON body, '
            'not the query string', 400)

    if variant_err:
        return variant_err

    # A CA key leaves UCM only with read:private_keys, as a certificate key does
    if include_key or export_format in ('pkcs12', 'pfx', 'key', 'jks'):
        if not (has_permission('write:cas', g.permissions)
                and has_permission('read:private_keys', g.permissions)):
            return error_response(
                'Private key export requires the write:cas and read:private_keys permissions', 403)

    if include_key and export_format not in ('pem', 'pkcs12', 'p12', 'pfx', 'jks', 'key'):
        return error_response(
            f'include_key is not supported with format {export_format}: it carries no private key', 400)

    # Cap export password length (PKCS12/PFX/JKS or PEM-encrypted key)
    pw_err = _validate_export_password(password)
    if pw_err:
        return error_response(pw_err, 400)

    # The state of the key is judged after the request is: a bad password answers 400 whatever the CA
    if include_key or export_format in ('pkcs12', 'pfx', 'key', 'jks'):
        kept = refuse_kept_key(ca)
        if kept:
            return kept
        # HSM-backed CAs cannot export their private key — it never leaves the HSM
        if ca.uses_hsm:
            return error_response('Cannot export HSM-backed key', 409)
        # An offline CA's stored key is sealed under its offline password: it leaves only
        # as stored, in PEM without a password, never re-encrypted nor bundled
        if ca.offline and ca.prv and (password or export_format not in ('pem', 'key')):
            return error_response(
                'The key of an offline CA is sealed under its offline password; '
                'export it as PEM or KEY without a password', 409)

    try:
        explicit = opts.get('chain_variant') not in (None, '', 'auto')
        cert_pem = _own_certificate(ca, variant, explicit)
        chain, chain_err = deliver_chain(
            lambda: chain_and_gap(ca, variant, explicit), include_chain,
            required=opts.get('require_chain', False), carried=export_format not in ('der', 'key'))
        if chain_err:
            return chain_err
        parent_pems = [c.public_bytes(serialization.Encoding.PEM) for c in chain.certs]

        # Private key only export
        if export_format == 'key':
            if not ca.prv:
                return error_response('CA has no private key', 400)
            key_pem = load_pem_bytes(ca.prv, context=f"CA {ca.id}")
            key_pem = encrypt_key_pem(key_pem, password)
            _audit_key_export(ca, export_format, password)
            return Response(
                key_pem,
                mimetype='application/x-pem-file',
                headers={**chain.headers, 'Content-Disposition': content_disposition(ca.descr or ca.refid, '.key', fallback=ca.refid)}
            )

        if export_format == 'pem':
            result = cert_pem
            content_type = 'application/x-pem-file'
            suffix = '.crt'

            # Include private key if requested
            if include_key and ca.prv:
                key_pem = encrypt_key_pem(
                    load_pem_bytes(ca.prv, context=f"CA {ca.id}"), password)
                if not result.endswith(b'\n'):
                    result += b'\n'
                result += key_pem
                suffix = '_with_key.pem'

            # Include parent CA chain if requested
            if include_chain:
                for parent_cert in parent_pems:
                    if not result.endswith(b'\n'):
                        result += b'\n'
                    result += parent_cert
                if include_key:
                    suffix = '_full_chain.pem'
                else:
                    suffix = '_chain.pem'

            if include_key and ca.prv:
                _audit_key_export(ca, export_format, password)
            return Response(
                result,
                mimetype=content_type,
                headers={**chain.headers, 'Content-Disposition': content_disposition(ca.descr or ca.refid, suffix, fallback=ca.refid)}
            )

        elif export_format == 'der':

            cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
            der_bytes = cert.public_bytes(serialization.Encoding.DER)

            return Response(
                der_bytes,
                mimetype='application/x-x509-ca-cert',
                headers={**chain.headers, 'Content-Disposition': content_disposition(ca.descr or ca.refid, '.der', fallback=ca.refid)}
            )

        elif export_format == 'pkcs12':
            if not password:
                return error_response('Password required for PKCS12 export', 400)
            if not ca.prv:
                return error_response('CA has no private key for PKCS12 export', 400)

            cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
            key_pem = load_pem_bytes(ca.prv, context=f"CA {ca.id}")
            private_key = serialization.load_pem_private_key(key_pem, password=None, backend=default_backend())
            refuse_unexportable_key(private_key, 'pkcs12')

            p12_bytes = pkcs12.serialize_key_and_certificates(
                name=(ca.descr or ca.refid).encode(),
                key=private_key,
                cert=cert,
                cas=chain.certs or None,
                encryption_algorithm=pkcs12_encryption(password, legacy, ca_id=ca.id)
            )

            _audit_key_export(ca, export_format, password)
            return Response(
                p12_bytes,
                mimetype='application/x-pkcs12',
                headers={**chain.headers, 'Content-Disposition': content_disposition(ca.descr or ca.refid, '.p12', fallback=ca.refid)}
            )

        elif export_format == 'pkcs7' or export_format == 'p7b':

            return Response(
                p7b_from_pems([cert_pem, *parent_pems]),
                mimetype='application/x-pkcs7-certificates',
                headers={**chain.headers, 'Content-Disposition': content_disposition(ca.descr or ca.refid, '.p7b', fallback=ca.refid)}
            )

        elif export_format == 'pfx':
            # PFX is same as PKCS12
            if not password:
                return error_response('Password required for PFX export', 400)
            if not ca.prv:
                return error_response('CA has no private key for PFX export', 400)

            cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
            key_pem_data = load_pem_bytes(ca.prv, context=f"CA {ca.id}")
            private_key = serialization.load_pem_private_key(key_pem_data, password=None, backend=default_backend())
            refuse_unexportable_key(private_key, 'pfx')

            p12_bytes = pkcs12.serialize_key_and_certificates(
                name=(ca.descr or ca.refid).encode(),
                key=private_key,
                cert=cert,
                cas=chain.certs or None,
                encryption_algorithm=pkcs12_encryption(password, legacy, ca_id=ca.id)
            )

            _audit_key_export(ca, export_format, password)
            return Response(
                p12_bytes,
                mimetype='application/x-pkcs12',
                headers={**chain.headers, 'Content-Disposition': content_disposition(ca.descr or ca.refid, '.pfx', fallback=ca.refid)}
            )

        elif export_format == 'jks':
            if not password:
                return error_response('Password required for JKS export', 400)
            if not ca.prv:
                return error_response('CA has no private key for JKS export', 400)
            fips_mode.refuse('JKS export')

            import jks as pyjks
            import time

            cert_obj = x509.load_pem_x509_certificate(cert_pem, default_backend())
            key_pem_data = load_pem_bytes(ca.prv, context=f"CA {ca.id}")
            private_key = serialization.load_pem_private_key(key_pem_data, password=None, backend=default_backend())
            refuse_unexportable_key(private_key, 'jks')

            cert_der = cert_obj.public_bytes(serialization.Encoding.DER)
            key_pkcs8 = private_key.private_bytes(
                serialization.Encoding.DER,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()
            )

            cert_chain = [("X.509", cert_der)]
            cert_chain += [("X.509", c.public_bytes(serialization.Encoding.DER)) for c in chain.certs]

            ts = int(time.time() * 1000)
            pke = pyjks.PrivateKeyEntry(
                alias=(ca.descr or ca.refid).lower().replace(' ', '-'),
                cert_chain=cert_chain,
                pkey_pkcs8=key_pkcs8,
                timestamp=ts,
            )

            keystore = pyjks.KeyStore.new("jks", [pke])
            jks_bytes = keystore.saves(password)

            _audit_key_export(ca, export_format, password)
            return Response(
                jks_bytes,
                mimetype='application/x-java-keystore',
                headers={**chain.headers, 'Content-Disposition': content_disposition(ca.descr or ca.refid, '.jks', fallback=ca.refid)}
            )

        else:
            return error_response(f'Unsupported format: {export_format}', 400)

    except FipsRestricted:
        raise  # the app handler answers 400 with the FIPS problem type
    except Exception as e:
        logger.error(f"Export failed: {e}")
        return error_response('Export failed', 500)
