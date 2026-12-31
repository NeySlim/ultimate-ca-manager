"""Certificate get route"""
import base64
import logging
import json

from cryptography import x509
from flask import g, request
from auth.ca_scope import ALL, certificate_for, covers_certificate, scope_of
from auth.unified import require_auth
from utils.response import success_response
from models import CA, Certificate, db
from models.truststore import TrustedCertificate
from services.compliance_service import calculate_compliance_score
from services.cert.related_pair import revocation_partner
from utils.cert_issuer import signing_ca_for
from . import bp

logger = logging.getLogger(__name__)


@bp.route('/api/v2/certificates/<int:cert_id>', methods=['GET'])
@require_auth(['read:certificates'], ca_scoped=True)
def get_certificate(cert_id):
    """Get certificate details with chain validation status"""

    cert = certificate_for(cert_id, 'read:certificates')
    return success_response(data=certificate_detail(cert))


def certificate_detail(cert):
    """What GET /api/v2/certificates/<id> answers for *cert*; a PATCH answers the same."""
    # The revocation a record of its CA makes counts as OCSP and the CRL answer it
    from services.cert.issued_lookup import row_persisted_revocation, show_effective_revocation
    data = show_effective_revocation(cert.to_dict(), cert, row_persisted_revocation(cert))
    # The certificate an unhold would lift with this one, so the client announces only that
    from services.cert.related_pair import unhold_partner
    partner = unhold_partner(cert)
    # Named only when the caller may read it: the pair may span two CAs
    data['related_on_hold_id'] = (partner.id if partner is not None
                                  and covers_certificate(partner, 'read:certificates') else None)
    # The pair's other member likewise; a holder on every CA sees the number as before
    if cert.related_certificate_id is not None and scope_of('read:certificates') is not ALL:
        related = db.session.get(Certificate, cert.related_certificate_id)
        if related is None or not covers_certificate(related, 'read:certificates'):
            data['related_certificate_id'] = None
    # Whether a revocation reaches relying parties, and what an administrator may lift (#450)
    from services.cert.local_revocation import issuer_publishes, local_lift_state, responder_answers
    data['revocation_published'] = issuer_publishes(cert)
    # A noRevAvail revocation reaches no CRL, but the responder of a CA UCM signs for answers it
    data['ocsp_answers_revocation'] = responder_answers(cert)
    data['local_revocation_lift'] = local_lift_state(cert)
    # Where the revocation stands now: published, or what stops it and what to do
    from services.revocation_publication import as_data, publication_of_certificate
    data['revocation_publication'] = as_data(publication_of_certificate(cert))

    data.update(_versions_view(cert))

    # Its client keeps the key and renews it (ACME, the ACME proxy, SCEP, EST, WSTEP); what replaced it
    from services.dashboard_aggregates import client_renews, replacement_of
    # A previous version is renewed by nobody, and names its current certificate (current_version)
    data['client_renews'] = not cert.version_of_id and client_renews(cert)
    newer = None if cert.version_of_id else replacement_of(cert)
    data['replaced_by_id'] = newer.id if newer is not None and covers_certificate(newer, 'read:certificates') else None

    from utils.cert_extensions import load_certificate
    data.update(certificate_content(load_certificate(cert.crt)))

    # Build chain validation status
    chain_status = _validate_cert_chain(cert)
    data['chain_status'] = chain_status

    # Full compliance breakdown for detail view
    compliance = calculate_compliance_score(data)
    data['compliance'] = compliance

    # CT SCT info
    from models import SystemConfig
    sct_config = SystemConfig.query.filter_by(key=f'cert_scts_{cert.id}').first()
    if sct_config and sct_config.value:
        try:
            data['ct_scts'] = json.loads(sct_config.value)
        except Exception:
            data['ct_scts'] = None
    else:
        data['ct_scts'] = None
    return data


# Keys of the detail that describe a stored row rather than its certificate (null for a file's prefill)
RECORD_FIELDS = ('related_on_hold_id', 'revocation_published', 'revocation_publication', 'ocsp_answers_revocation',
                 'local_revocation_lift', 'client_renews', 'replaced_by_id', 'chain_status', 'ct_scts',
                 'current_version', 'previous_versions', 'old_certificate_default')


def _versions_view(cert):
    """The certificate that replaced this one, how many earlier ones it has (and how many still valid),
    and what its next renewal does with it unless told otherwise."""
    from services.cert import versions
    current = db.session.get(Certificate, cert.version_of_id) if cert.version_of_id else None
    if current is not None and not covers_certificate(current, 'read:certificates'):
        current = None
    return {
        'current_version': current and {'id': current.id, 'descr': current.descr,
                                        'common_name': current.common_name},
        'previous_versions': {'total': len(versions.versions_of(cert.id)), 'valid': len(versions.live_versions(cert.id))},
        'old_certificate_default': None if cert.version_of_id else _renewal_default(cert),
    }


def _renewal_default(cert):
    """What a renewal by the caller does with this certificate unless told otherwise; ``held_by``: the policy
    that submits its revocation to approval, which leaves ``keep`` alone."""
    from services.approval_gate import renewal_choice
    from services.cert import versions
    choice, policy = renewal_choice(getattr(g, 'current_user', None), cert, partner=revocation_partner(cert))
    return {**(choice or versions.default_choice()).as_data(), 'deployment': versions.deployment_proof(cert.id),
            'held_by': policy.name if policy is not None else None}


def certificate_content(parsed):
    """The detail's fields read from the certificate itself (*parsed*, None when unreadable)."""
    from utils.cert_extensions import parse_certificate_extensions
    # dv, ov, iv or ev from the certificate's own reserved policy OID, not from its template
    from utils.qc_statements import certificate_validation_type
    return {
        'extensions': parse_certificate_extensions(parsed) if parsed is not None else {},
        'validation_type': certificate_validation_type(parsed) if parsed is not None else None,
    }


def _validate_cert_chain(cert):
    """Validate certificate chain and return status info"""
    from .export import gap_of

    chain = []
    variants = []
    status = 'unknown'
    trust_source = None
    trust_anchor = None
    # The CA caref names, whose chain decides a revocation (#479), as the list decides it
    issuing = None

    # If cert has a caref, it's linked to a managed CA
    if cert.caref:
        ca = CA.query.filter_by(refid=cert.caref).first()
        if ca:
            issuing = ca
            chain.append(_managed_link(ca))
            # The chain the CA serves, the issuing CA plus ten levels at most; a cross-certificate is
            # not a root, so the walk goes on through its issuer when it is held.
            from utils.ca_chain import chain_variants, issuer_chain
            top_issuer = ca.issuer
            for link in issuer_chain(ca)[:11]:
                node = link.ca
                if node is not ca:
                    chain.append(_managed_link(node))
                elif link.cross is not None:
                    chain[0]['cross_certificate_id'] = link.cross.id
                top_issuer = link.cross.issuer if link.cross is not None else node.issuer
                if link.cross is None and node.is_root:
                    status = 'complete'
                    trust_source = 'managed_ca'
                    trust_anchor = node.common_name or node.descr
                    break
            variants = chain_variants(ca)

            # If chain is not complete, check Trust Store for the top CA's issuer
            if status != 'complete':
                trusted = TrustedCertificate.query.filter_by(subject=top_issuer).first()
                if trusted:
                    chain.append({'name': trusted.name, 'type': 'trust_store', 'revoked': False})
                    status = 'complete'
                    trust_source = 'trust_store'
                    trust_anchor = trusted.name
                else:
                    # A served cross-certificate whose issuer is not held leaves the primary anchor standing.
                    primary = issuer_chain(ca, 'primary')
                    primary_top = primary[-1].ca if primary else None
                    if primary_top is not None and primary_top.is_root:
                        status = 'complete'
                        trust_source = 'managed_ca'
                        trust_anchor = primary_top.common_name or primary_top.descr
                    else:
                        status = 'incomplete'
    elif cert.aki or cert.issuer:
        # Without caref, a stored CA is named only when its key verifies the certificate
        signer = None
        try:
            signer = signing_ca_for(x509.load_pem_x509_certificate(base64.b64decode(cert.crt)))
        except (TypeError, ValueError):
            pass
        if signer:
            # Found by its key for completeness only: without caref the list sees no revocation either
            chain.append(_managed_link(signer))
            status = 'partial'
            trust_source = 'managed_ca'
        else:
            trusted = TrustedCertificate.query.filter_by(subject=cert.issuer).first()
            if trusted:
                chain.append({'name': trusted.name, 'type': 'trust_store', 'revoked': False})
                status = 'complete'
                trust_source = 'trust_store'
                trust_anchor = trusted.name
            else:
                status = 'incomplete'

    # A revoked CA above the certificate fails path validation (RFC 5280 section 6): status says
    # revoked (or broken for a looping chain), completeness keeps what the path itself is
    from services.cert.chain_revocation import ca_chain_revocation
    revocation = ca_chain_revocation(issuing)
    return {
        'status': revocation['status'] if revocation else status,
        'completeness': status,  # complete, incomplete, partial, unknown
        'revoked_ca': revocation['revoked_ca'] if revocation else None,
        'own_chain': bool(revocation and revocation['own_chain']),
        'trust_source': trust_source,
        'trust_anchor': trust_anchor,
        'chain': chain,
        'chain_length': len(chain),
        # What an export with the chain would lack, judged by the code that builds it
        'chain_gap': gap_of(cert),
        'variants': [{**v, 'chain_gap': gap_of(cert, v['id'])} for v in variants],
    }


def _managed_link(ca):
    """A CA of the chain, marked when revoked, with its date and reason then."""
    link = {'name': ca.common_name or ca.descr, 'type': 'managed_ca', 'revoked': ca.is_revoked}
    if link['revoked']:
        from utils.datetime_utils import utc_isoformat
        revoked_at, reason = ca.revocation_facts()
        link.update(revoked_at=utc_isoformat(revoked_at), revoke_reason=reason)
    return link
