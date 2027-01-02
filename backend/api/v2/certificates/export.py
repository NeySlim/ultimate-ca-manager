"""
Certificates Export Routes
/api/v2/certificates/export - Export all or single certificate
"""

import base64
import io
import json
import logging
import zipfile
from flask import Response, request
from auth.ca_scope import (NOT_IN_SCOPE, RELATED_OUT_OF_SCOPE, certificate_for, covers_certificate,
                           scope_of)
from auth.unified import require_auth
from cryptography import x509
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, ec
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.serialization import pkcs12
from sqlalchemy import select
from utils.pkcs12_export import legacy_flag, pkcs12_encryption
from utils.algorithm_refusal import refuse_unexportable_key
from utils.dn_parse import most_specific_common_name
from utils.kept_keys import refuse_kept_key
from utils.p7b import p7b_from_pems
from utils.export_pems import readable_pems, skipped_headers, nothing_readable
from utils.export_slices import RestoredWhileRead, in_slices, one_database
from utils.delivered_chain import chain_gap, complete_chain, deliver_chain, not_built, without_chain
import fips_mode
from fips_mode import FipsRestricted

from models import db, Certificate, CA
from utils.cert_status import issued_condition
from models.truststore import TrustedCertificate
from utils.response import success_response, error_response
from utils.export_password import (export_password_policy,
                                   validate_export_password)
from utils.sanitize import content_disposition
from utils.key_codec import load_pem_bytes
from utils.cert_issuer import (
    authority_key_identifier_hex, certificate_signed_by, is_self_signed,
)
from utils.export_options import (
    BOOL, FORMAT, PASSWORD, TEXT, json_boolean, read_export_options)
from services.key_export_audit import audit_key_export, encrypt_key_pem
from services.cert.related_pair import row_certificate
from utils import related_cert
from . import bp

logger = logging.getLogger(__name__)


def _split_pem_certs(pem_bytes):
    """Return every PEM certificate block found in *pem_bytes* as x509 objects."""
    certs = []
    marker = b'-----END CERTIFICATE-----'
    for chunk in pem_bytes.split(marker):
        if b'-----BEGIN CERTIFICATE-----' not in chunk:
            continue
        block = chunk[chunk.index(b'-----BEGIN CERTIFICATE-----'):] + marker + b'\n'
        try:
            certs.append(x509.load_pem_x509_certificate(block, default_backend()))
        except Exception:
            continue
    return certs


def _hybrid_bundle(certificate, include_key, password):
    """Zip of both members of a related pair: each certificate, and each key when asked."""
    partner = (db.session.get(Certificate, certificate.related_certificate_id)
               if certificate.related_certificate_id else None)
    if partner is None or not partner.crt:
        return error_response('This certificate has no related certificate to bundle with', 400)
    # Both members within the caller's reach, keys included when asked
    if not covers_certificate(partner, 'read:certificates') or (
            include_key and not covers_certificate(partner, 'read:private_keys')):
        return error_response(RELATED_OUT_OF_SCOPE, 403)
    cert, other = row_certificate(certificate), row_certificate(partner)
    if not (related_cert.references(cert, other) or related_cert.references(other, cert)):
        return error_response(
            'This certificate and its related certificate no longer form a pair: neither names the other', 400)
    members = [certificate, partner]
    if include_key:
        kept = refuse_kept_key(certificate) or refuse_kept_key(partner)
        if kept:
            return kept
        missing = [row.id for row in members if not row.prv]
        if missing:
            return error_response(
                f'Certificate {missing[0]} has no private key; export the bundle without keys', 400)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for row in members:
            name = f'{row.hybrid_role or "certificate"}-{row.id}'
            stored = _split_pem_certs(base64.b64decode(row.crt))
            bundle.writestr(f'{name}.crt', stored[0].public_bytes(serialization.Encoding.PEM)
                            if stored else base64.b64decode(row.crt))
            if include_key:
                key_pem = load_pem_bytes(row.prv, context=f"certificate {row.id}")
                key_pem = encrypt_key_pem(key_pem, password)
                bundle.writestr(f'{name}.key', key_pem)
    if include_key:
        for row in members:
            audit_key_export('certificate', row.id, row.descr or row.refid, 'hybrid-bundle', password)
    return Response(buffer.getvalue(), mimetype='application/zip',
                    headers={'Content-Disposition': content_disposition(certificate.descr or certificate.refid, '_hybrid.zip', fallback=certificate.refid)})


def _normalized_key_identifier(value):
    """Normalize a persisted AKI/SKI regardless of case or separators."""
    if not value:
        return None
    return str(value).replace(':', '').replace('-', '').replace(' ', '').lower()


def _resolve_issuer_cert(cert):
    """Find the issuer certificate of *cert* among locally known sources.

    Looks up managed CAs (by AKI→SKI, then issuer DN) and then the Trust Store
    (by issuer DN). Returns the issuer x509.Certificate or None. Used to fill in
    a missing chain when it is neither stored inline nor reachable via `caref`.
    Among several whose key signed it (a root and its cross-certificates): one in its
    validity period, then a self-signed one, then the first of the order above.
    """
    from datetime import datetime, timezone
    from utils.cert_issuer import self_signed_first
    issuer_dn = cert.issuer.rfc4514_string()
    aki = authority_key_identifier_hex(cert)
    candidates = []
    seen = set()

    def add_managed(rows):
        # The root before a cross or link certificate of its key, on any engine
        for row in self_signed_first(sorted(rows, key=lambda r: r.id)):
            identity = ('ca', row.id)
            if row.crt and identity not in seen:
                seen.add(identity)
                candidates.append(('managed', row))

    # Imported identifiers are not guaranteed to use UCM's usual upper-case,
    # colon-separated representation. Normalize them before shortlisting. Even
    # an identifier match is only a shortlist: the signature remains decisive.
    if aki:
        normalized_aki = _normalized_key_identifier(aki)
        add_managed(
            row for row in CA.query.filter(CA.ski.isnot(None)).all()
            if _normalized_key_identifier(row.ski) == normalized_aki
        )
    add_managed(CA.query.filter(CA.subject == issuer_dn).all())

    for row in TrustedCertificate.query.filter_by(subject=issuer_dn).order_by(TrustedCertificate.id):
        identity = ('trust', row.id)
        if row.certificate_pem and identity not in seen:
            seen.add(identity)
            candidates.append(('trust', row))

    signers = []
    for source, row in candidates:
        try:
            pem = base64.b64decode(row.crt) if source == 'managed' else row.certificate_pem.encode()
            candidate = x509.load_pem_x509_certificate(pem, default_backend())
            if candidate.subject == cert.issuer and certificate_signed_by(cert, candidate):
                signers.append(candidate)
        except Exception:
            continue
    now = datetime.now(timezone.utc)
    return min(signers, default=None, key=lambda c: (
        not c.not_valid_before_utc <= now <= c.not_valid_after_utc, not is_self_signed(c)))


def _build_ca_chain(certificate, cert_pem, include_root=True, variant='auto'):
    """The certificates of ``chain_and_gap``, for a caller that has nowhere to tell the gap."""
    return chain_and_gap(certificate, cert_pem, include_root, variant)[0]


def chain_and_gap(certificate, cert_pem, include_root=True, variant='auto'):
    """``(issuing CA chain, its ChainGap or None)``, preserving the historical full-chain default.

    Order of preference:
      1. The chain already stored inline with the certificate (ACME certificates and
         mTLS enrolments store leaf + intermediates in `crt`; an import stores the leaf alone).
      2. The managed CA chain walked via `certificate.caref`.
      3. If the chain is still missing or incomplete, reconstruct it from locally
         known issuers (managed CAs + Trust Store) by walking issuer DNs up to a
         self-signed root.
    """
    inline = _split_pem_certs(cert_pem)
    leaf = inline[0] if inline else None
    chain = inline[1:] if len(inline) > 1 else []

    # 2. Managed CA walk via caref (only when nothing came inline)
    if not chain and certificate.caref:
        from utils.ca_chain import issuer_chain
        start = CA.query.filter_by(refid=certificate.caref).first()
        for link in issuer_chain(start, variant):
            try:
                chain.append(x509.load_pem_x509_certificate(link.pem, default_backend()))
            except Exception:
                pass

    # 3. Extend/complete the chain using locally known issuers until we reach a
    #    self-signed root (or can no longer resolve the next issuer).
    complete_chain(chain, leaf, _resolve_issuer_cert)
    # Judged with the root, before it is left out below
    gap = chain_gap(leaf, chain, issuer=certificate.issuer if leaf is None else None)

    # TLS servers normally send the leaf plus intermediate CA certificates.
    # The self-signed trust anchor belongs in the client's trust store and is
    # excluded by default. Keep an explicit opt-in for packaging/import uses.
    if not include_root and chain:
        top = chain[-1]
        if is_self_signed(top):
            chain.pop()

    return chain, gap


def gap_of(certificate, variant='auto'):
    """What the chain of a stored certificate lacks, as the details show it before an export; None when
    complete or when *variant* is not presented, position ``not-built`` when it cannot be judged."""
    from utils.ca_chain import ChainVariantError
    if not certificate.crt:
        return None
    try:
        gap = chain_and_gap(certificate, base64.b64decode(certificate.crt), variant=variant)[1]
    except ChainVariantError:
        return None
    except Exception as e:  # noqa: BLE001  # the details are still shown
        gap = not_built(certificate.issuer, e, logger)
    return gap.as_data() if gap else None


def certificate_chain(certificate, opts, include_chain, variant='auto', carried=True):
    """The ``deliver_chain`` answer of a route exporting *certificate* with the options *opts*."""
    return deliver_chain(
        lambda: chain_and_gap(certificate, base64.b64decode(certificate.crt),
                              include_root=opts.get('include_root', False), variant=variant),
        include_chain, required=opts.get('require_chain', False), carried=carried)


def requested_chain_variant(source, certificate):
    """``(variant, None)`` from ``chain_variant`` in *source*, or ``(None, 400 response)`` when the chain cannot present it."""
    from utils.ca_chain import AUTO, ChainVariantError, check_variant
    value = source.get('chain_variant') or AUTO
    try:
        start = CA.query.filter_by(refid=certificate.caref).first() if certificate.caref else None
        check_variant(start, value, 'certificate')
    except ChainVariantError as exc:
        return None, error_response(str(exc), 400)
    return value, None


def _named_cas(ca_certs):
    """Wrap CA certs as PKCS12Certificate objects carrying a friendlyName.

    Without an explicit friendlyName, keystore tools (XCA, keytool, certmgr)
    auto-label intermediate/root entries as ``<leaf>_ca_0``, ``_ca_1``, ...
    Tagging each CA with its Common Name (falling back to the full subject DN)
    makes them display under their real name.
    """
    if not ca_certs:
        return None
    named = []
    for c in ca_certs:
        try:
            fname = most_specific_common_name(c.subject)
            fname = c.subject.rfc4514_string() if fname is None else fname
        except Exception:
            fname = c.subject.rfc4514_string()
        named.append(pkcs12.PKCS12Certificate(c, fname.encode()))
    return named


def key_only_response(certificate, password, audit_type, audit_name, download_name):
    """The private key alone, PKCS#8 encrypted when a password is given; audited."""
    if not certificate.prv:
        return error_response('Certificate has no private key', 400)
    key_pem = load_pem_bytes(certificate.prv, context=f"certificate {certificate.id}")
    key_pem = encrypt_key_pem(key_pem, password)
    audit_key_export(audit_type, certificate.id, audit_name, 'key', password)
    return Response(
        key_pem,
        mimetype='application/x-pem-file',
        headers={'Content-Disposition': content_disposition(download_name, '.key', fallback=certificate.refid)}
    )


def der_response(cert_pem, download_name, fallback):
    cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
    return Response(
        cert.public_bytes(serialization.Encoding.DER),
        mimetype='application/x-x509-ca-cert',
        headers={'Content-Disposition': content_disposition(download_name, '.der', fallback=fallback)}
    )


def p7b_response(pems, download_name, fallback):
    return Response(
        p7b_from_pems(pems),
        mimetype='application/x-pkcs7-certificates',
        headers={'Content-Disposition': content_disposition(download_name, '.p7b', fallback=fallback)}
    )


def inapplicable_option(export_format, include_key, include_chain):
    """Message for a ticked option the format cannot carry (DER holds one
    certificate, P7B no key); None when the combination is possible."""
    if include_key and export_format in ('der', 'pkcs7', 'p7b'):
        return f'include_key cannot be used with the {export_format} format: it holds no private key'
    if include_chain and export_format == 'der':
        return 'include_chain cannot be used with the der format: it holds a single certificate'
    return None


@bp.route('/api/v2/certificates/export', methods=['GET', 'POST'])
@require_auth(['read:certificates'], ca_scoped=True)
def export_all_certificates():
    """Export all certificates in various formats"""

    # Support both GET (query params) and POST (body) for security
    if request.method == 'POST' and request.is_json:
        data = request.get_json()
        export_format = data.get('format', 'pem').lower()
        try:
            told, refused = without_chain(data)
            legacy_value = json_boolean(data, 'legacy', False)
        except ValueError as exc:
            return error_response(str(exc), 400)
        password = data.get('password')
        legacy = legacy_flag(legacy_value)  # 3DES/SHA-1 profile (#331)
    else:
        export_format = request.args.get('format', 'pem').lower()
        try:
            told, refused = without_chain(request.args)
        except ValueError as exc:
            return error_response(str(exc), 400)
        password = request.args.get('password')
        legacy = False
    if refused:
        return refused

    # The ids first, in the order of the whole rows (a column no index covers), then their PEM alone
    conditions = issued_condition(scope=scope_of('read:certificates'))
    try:
        with one_database():
            listed = db.session.execute(select(Certificate.id, Certificate.crt.is_(None)).where(conditions)).all()
            ids = [row.id for row in listed]
            if not ids:
                return error_response('No certificates to export', 404)

            if export_format in ('pem', 'pkcs7', 'p7b'):
                rows = (row for chunk in in_slices(ids, lambda part: db.session.execute(
                    select(Certificate.id, Certificate.crt).where(conditions, Certificate.id.in_(part))).all())
                    for row in chunk)
                pems, skipped = readable_pems(((c.id, c.crt) for c in rows))
                if not pems:  # every row read is in one of the two: neither, none was left to read
                    return nothing_readable(skipped) if skipped else error_response('No certificates to export', 404)
                headers = {**skipped_headers(skipped), **told}
                if export_format == 'pem':
                    headers['Content-Disposition'] = 'attachment; filename="certificates.pem"'
                    return Response(b''.join(pem if pem.endswith(b'\n') else pem + b'\n' for pem in pems),
                                    mimetype='application/x-pem-file', headers=headers)
                headers['Content-Disposition'] = 'attachment; filename="certificates.p7b"'
                return Response(p7b_from_pems(pems), mimetype='application/x-pkcs7-certificates', headers=headers)

            else:
                return error_response(f'Bulk export only supports PEM and P7B formats. Use individual export for DER/PKCS12/PFX', 400)

    except RestoredWhileRead:
        raise
    except Exception as e:
        logger.error(f"Bulk export failed: {e}")
        return error_response('Export failed', 500)


EXPORT_FORMATS = ('pem', 'der', 'pkcs7', 'p7b', 'key', 'pkcs12', 'pfx', 'jks', 'hybrid-bundle')
KEY_FORMATS = ('pkcs12', 'pfx', 'jks', 'key')
EXPORT_OPTIONS = {
    'format': FORMAT, 'include_key': BOOL, 'include_chain': BOOL, 'include_root': BOOL,
    'password': PASSWORD, 'legacy': BOOL, 'chain_variant': TEXT, 'require_chain': BOOL,
}


@bp.route('/api/v2/certificates/<int:cert_id>/export', methods=['GET', 'POST'])
@require_auth(['read:certificates'], ca_scoped=True)
def export_certificate(cert_id):
    """
    Export certificate in various formats

    Query params:
        format: pem (default), der, pkcs12, jks, hybrid-bundle (zip of a related pair)
        include_key: bool - Include private key (PEM and hybrid-bundle)
        include_chain: bool - Include CA chain (PEM, PKCS#7, PKCS#12, JKS); X-Chain-Incomplete tells what it lacks
        require_chain: bool - 409 instead of an incomplete chain
        include_root: bool - Include self-signed Root CA (default: false)
        password: string - Required for PKCS12 and JKS
    """

    certificate = certificate_for(cert_id, 'read:certificates')

    if not certificate.crt:
        return error_response('Certificate data not available', 400)

    opts, refused = read_export_options(EXPORT_OPTIONS, EXPORT_FORMATS, 'certificate')
    if refused:
        return refused
    export_format = opts.get('format', 'pem')
    include_key = opts.get('include_key', False)
    include_chain = opts.get('include_chain', False)
    password = opts.get('password')
    # PKCS#12 compatibility profile (3DES/SHA-1) for importers that
    # reject the AES-256/SHA-256 default (#331)
    legacy = opts.get('legacy', False)
    variant, variant_err = requested_chain_variant(opts, certificate)
    # A GET reads no password, so it serves no key
    if request.method != 'POST' and (include_key or export_format in KEY_FORMATS):
        return error_response(
            'Password and private key exports must use POST with a JSON body, '
            'not the query string', 400)

    if variant_err:
        return variant_err

    option_err = inapplicable_option(export_format, include_key, include_chain)
    if option_err:
        return error_response(option_err, 400)

    # One rule for the password that encrypts the bundle (utils/export_password).
    # This route used to check presence only, so a one-character password
    # produced a PKCS#12 and a 200 while the export dialog refused anything
    # under eight -- the server was the permissive one, and only a script
    # could reach it.
    if export_format in ('pkcs12', 'pfx', 'jks', 'key') or password:
        pw_err = validate_export_password(
            password, allow_empty=(export_format == 'key'))
        if pw_err:
            return error_response(pw_err, 400)

    # Direct private-key export is gated behind the admin-only read:private_keys
    # scope (not write:certificates, which operators hold): otherwise the
    # approval-gated Key Recovery flow would be pointless, since anyone who could
    # request a recovery could just export the key here without approval (#232).
    if include_key or export_format in ('pkcs12', 'pfx', 'key', 'jks'):
        if not scope_of('read:private_keys'):
            return error_response(
                'Private key export requires the read:private_keys permission; '
                'roles without it must use the Key Recovery approval flow', 403
            )
        # Held on some CAs: the key of a certificate of one of them only
        if not covers_certificate(certificate, 'read:private_keys'):
            return error_response(NOT_IN_SCOPE, 403)
        kept = refuse_kept_key(certificate)
        if kept:
            return kept

    try:
        cert_pem = base64.b64decode(certificate.crt)
        stored_certs = _split_pem_certs(cert_pem)
        leaf_pem = (
            stored_certs[0].public_bytes(serialization.Encoding.PEM)
            if stored_certs else cert_pem
        )

        chain, chain_err = certificate_chain(certificate, opts, include_chain, variant,
                                             carried=export_format not in ('der', 'key', 'hybrid-bundle'))
        if chain_err:
            return chain_err

        if export_format == 'hybrid-bundle':
            answer = _hybrid_bundle(certificate, include_key, password)
            return chain.tell(answer) if isinstance(answer, Response) else answer

        # Private key only export
        if export_format == 'key':
            answer = key_only_response(certificate, password, 'certificate', certificate.descr or certificate.refid,
                                       certificate.descr or certificate.refid)
            return chain.tell(answer) if isinstance(answer, Response) else answer

        if export_format == 'pem':
            # A stored certificate may already contain an inline full chain.
            # Start with the leaf only so include_chain/include_root are honored.
            result = leaf_pem
            content_type = 'application/x-pem-file'
            suffix = '.crt'

            # Include private key if requested
            if include_key and certificate.prv:
                key_pem = encrypt_key_pem(
                    load_pem_bytes(certificate.prv, context=f"certificate {certificate.id}"), password)
                if not result.endswith(b'\n'):
                    result += b'\n'
                result += key_pem
                suffix = '_with_key.pem'

            # Include CA chain if requested
            if include_chain:
                for ca_cert in chain.certs:
                    if not result.endswith(b'\n'):
                        result += b'\n'
                    result += ca_cert.public_bytes(serialization.Encoding.PEM)
                if include_key:
                    suffix = '_full_chain.pem'
                else:
                    suffix = '_chain.pem'

            if include_key and certificate.prv:
                audit_key_export('certificate', certificate.id, certificate.descr or certificate.refid,
                                 export_format, password)
            return chain.tell(Response(
                result,
                mimetype=content_type,
                headers={'Content-Disposition': content_disposition(certificate.descr or certificate.refid, suffix, fallback=certificate.refid)}
            ))

        elif export_format == 'der':
            return der_response(cert_pem, certificate.descr or certificate.refid, certificate.refid)

        elif export_format == 'pkcs12':
            if not password:
                return error_response('Password required for PKCS12 export', 400)
            if not certificate.prv:
                return error_response('Certificate has no private key for PKCS12 export', 400)

            cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
            key_pem = load_pem_bytes(certificate.prv, context=f"certificate {certificate.id}")
            private_key = serialization.load_pem_private_key(key_pem, password=None, backend=default_backend())
            refuse_unexportable_key(private_key, export_format)

            p12_bytes = pkcs12.serialize_key_and_certificates(
                name=(certificate.descr or certificate.refid).encode(),
                key=private_key,
                cert=cert,
                cas=_named_cas(chain.certs),
                encryption_algorithm=pkcs12_encryption(password, legacy, caref=certificate.caref),
            )

            audit_key_export('certificate', certificate.id, certificate.descr or certificate.refid,
                             export_format, password)
            return chain.tell(Response(
                p12_bytes,
                mimetype='application/x-pkcs12',
                headers={'Content-Disposition': content_disposition(certificate.descr or certificate.refid, '.p12', fallback=certificate.refid)}
            ))

        elif export_format == 'pkcs7' or export_format == 'p7b':
            pems = [leaf_pem, *(ca_cert.public_bytes(serialization.Encoding.PEM) for ca_cert in chain.certs)]
            return chain.tell(p7b_response(pems, certificate.descr or certificate.refid, certificate.refid))

        elif export_format == 'pfx':
            # PFX is same as PKCS12
            if not password:
                return error_response('Password required for PFX export', 400)
            if not certificate.prv:
                return error_response('Certificate has no private key for PFX export', 400)

            cert = x509.load_pem_x509_certificate(cert_pem, default_backend())
            key_pem = load_pem_bytes(certificate.prv, context=f"certificate {certificate.id}")
            private_key = serialization.load_pem_private_key(key_pem, password=None, backend=default_backend())
            refuse_unexportable_key(private_key, export_format)

            p12_bytes = pkcs12.serialize_key_and_certificates(
                name=(certificate.descr or certificate.refid).encode(),
                key=private_key,
                cert=cert,
                cas=_named_cas(chain.certs),
                encryption_algorithm=pkcs12_encryption(password, legacy, caref=certificate.caref),
            )

            audit_key_export('certificate', certificate.id, certificate.descr or certificate.refid,
                             export_format, password)
            return chain.tell(Response(
                p12_bytes,
                mimetype='application/x-pkcs12',
                headers={'Content-Disposition': content_disposition(certificate.descr or certificate.refid, '.pfx', fallback=certificate.refid)}
            ))

        elif export_format == 'jks':
            if not password:
                return error_response('Password required for JKS export', 400)
            if not certificate.prv:
                return error_response('Certificate has no private key for JKS export', 400)
            fips_mode.refuse('JKS export')

            import jks as pyjks
            import time

            cert_obj = x509.load_pem_x509_certificate(cert_pem, default_backend())
            key_pem_data = load_pem_bytes(certificate.prv, context=f"certificate {certificate.id}")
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
                alias=(certificate.descr or certificate.refid).lower().replace(' ', '-'),
                cert_chain=cert_chain,
                pkey_pkcs8=key_pkcs8,
                timestamp=ts,
            )

            keystore = pyjks.KeyStore.new("jks", [pke])
            jks_bytes = keystore.saves(password)

            audit_key_export('certificate', certificate.id, certificate.descr or certificate.refid,
                             export_format, password)
            return chain.tell(Response(
                jks_bytes,
                mimetype='application/x-java-keystore',
                headers={'Content-Disposition': content_disposition(certificate.descr or certificate.refid, '.jks', fallback=certificate.refid)}
            ))

        else:
            return error_response(f'Unsupported format: {export_format}', 400)

    except FipsRestricted:
        raise  # the app handler answers 400 with the FIPS problem type
    except Exception as e:
        logger.error(f"Certificate export failed: {e}")
        return error_response('Export failed', 500)


@bp.route('/api/v2/export/password-policy', methods=['GET'])
@require_auth()
def get_export_password_policy():
    """The length rule every export route applies to its password.

    Published so the export dialog states the rule instead of restating it.
    It used to carry its own floor of eight and no ceiling, which made it
    stricter than one route and more permissive than another at the same
    time (utils/export_password).
    """
    return success_response(data=export_password_policy())
