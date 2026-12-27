"""Certificate create route"""
import logging
import base64
import uuid
import json
from datetime import timedelta
from ipaddress import ip_address
from flask import request, g
from auth.ca_scope import ca_for
from auth.unified import require_auth
from fips_mode import FipsRestricted
from utils.encryption import SecretUnreadable
from utils.response import success_response, error_response, created_response
from utils import notices as notices_mod
from utils.dn_validation import validate_dn_field
from utils.eku_validation import normalize_extra_ekus, to_object_identifiers, merge_eku_lists
from utils.eku_validation import add_ocsp_nocheck_if_responder
from utils.cert_profiles import profile_for
from utils.leaf_key_usage import (key_usage_for_key, key_usage_notice, requested_key_usage,
                                  requested_key_usage_names, template_key_usage_flags)
from utils.signing_ca import chain_refusal
from utils.signing_hash import rsa_padding_for
from models import Certificate, CertificateTemplate, CA, db
from services.approval_gate import PairApprovalConflict, new_request_conflict
from services.trust_store.constraints_mixin import validate_name_constraints
from services.template_service import compute_template_overrides
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID, ExtensionOID
from services.audit_service import AuditService
from services.notification_service import NotificationService
from websocket.emitters import on_certificate_issued
from utils.datetime_utils import utc_now, utc_isoformat, cert_not_before
from security.encryption import encrypt_private_key
from utils.ca_serial_counter import next_ca_serial
from services.ca.ca_signing import IssuerWithdrawn
from services.cert.unique_subject import (
    SubjectTaken, audit_override, lineage, override_requested, refuse_taken_subject, taken_response)
from utils.db_transaction import safe_commit
from . import bp
from utils.qc_statements import add_certificate_policies, add_qc_statements, template_policy_oids
from utils.custom_extensions import (TemplateConfigError, add_custom_extensions, merge_custom_extensions,
                                     template_custom_extensions, validate_custom_extensions)
from utils import key_algorithms
from utils.key_codec import private_key_to_pem
from utils.x509_aki import authority_key_identifier_from_issuer

logger = logging.getLogger(__name__)


def _hybrid_labels(hybrid):
    """``((classical label, post-quantum label), error)`` of a ``hybrid`` request member."""
    if not isinstance(hybrid, dict):
        return None, 'hybrid must be an object {classical, pq}'
    labels = []
    for role, post_quantum in (('classical', False), ('pq', True)):
        alg = key_algorithms.get(hybrid.get(role)) if isinstance(hybrid.get(role), str) else None
        if alg is None:
            return None, f'hybrid.{role} names no key type this instance can generate'
        if key_algorithms.is_post_quantum(alg.label) != post_quantum:
            kind = 'a post-quantum' if post_quantum else 'a classical'
            return None, f'hybrid.{role} must name {kind} key type, not {alg.label}'
        labels.append(alg.label)
    return tuple(labels), None


@bp.route('/api/v2/certificates', methods=['POST'])
@require_auth(['write:certificates'], ca_scoped=True)
def create_certificate():
    """Create certificate - Real implementation"""

    data = request.json

    if not data:
        return error_response('Common Name (cn) is required', 400)
    from services import approval_names
    refused = approval_names.form_error(data)
    if refused:
        return error_response(refused, 400)
    if not data.get('cn'):
        return error_response('Common Name (cn) is required', 400)

    if not data.get('ca_id'):
        return error_response('CA ID is required', 400)
    override = override_requested(data)

    # SECURITY: Validate DN fields
    dn_validations = [
        ('CN', data.get('cn')),
        ('O', data.get('organization')),
        ('OU', data.get('organizational_unit')),
        ('C', (data.get('country') or '').upper() or None),
        ('ST', data.get('state')),
        ('L', data.get('locality')),
    ]
    for field_name, value in dn_validations:
        is_valid, error = validate_dn_field(field_name, value)
        if not is_valid:
            return error_response(error, 400)

    # emailAddress is an IA5String: refused here, before an approval is queued
    from utils.request_names import ia5_email_error
    email_err = ia5_email_error(data.get('email'))
    if email_err:
        return error_response(email_err, 400)

    from utils.san_parse import cn_dns_name_error, parse_cert_san_payload

    san_buckets, san_err = parse_cert_san_payload(data)
    if san_err:
        return error_response(san_err, 400)
    for key, values in san_buckets.items():
        if values:
            data[key] = values

    # RFC 9763 pair: A with the classical key, B with the post-quantum one naming A
    pair = None
    if data.get('hybrid') is not None:
        pair, pair_err = _hybrid_labels(data['hybrid'])
        if pair_err:
            return error_response(pair_err, 400)

    # Get the CA
    ca_ref = data['ca_id']
    ca = (db.session.get(CA, int(ca_ref)) if isinstance(ca_ref, int) or str(ca_ref).isdecimal()
          else CA.query.filter_by(refid=str(ca_ref)).first())
    # A CA outside the caller's scope is not found, or refused when it can read it
    ca = ca_for(ca, 'write:certificates')
    # The stored request (approval workflow) replays the numeric id, checked by the refid
    data['ca_id'], data['ca_refid'] = ca.id, ca.refid

    # Resolve template: its digest is honored at signing and the link is
    # persisted on the issued row (usage counting, "template used" display)
    template = None
    if data.get('template_id'):
        template = db.session.get(CertificateTemplate, data['template_id'])
        if not template:
            return error_response('Template not found', 404)
        if not template.is_active:
            return error_response(f"Template '{template.name}' is disabled", 400)
        from services.template_service import bucket_san_refusal
        san_refusal = bucket_san_refusal(template, data)
        if san_refusal:
            return error_response(san_refusal, 400)
    cn_err = cn_dns_name_error(data.get('cn'), data.get('cert_type', 'server'), san_buckets, template)
    if cn_err:
        return error_response(cn_err, 400)

    # The request's own extensions win over the template's for the same OID;
    # the approval workflow stores the request's alone
    requested_ext, ext_err = validate_custom_extensions(data.get('custom_extensions'))
    if ext_err:
        return error_response(ext_err, 400)
    data['custom_extensions'] = requested_ext
    try:
        custom_ext = merge_custom_extensions(template_custom_extensions(template), requested_ext)
    except TemplateConfigError as e:
        return error_response(str(e), 400)
    # Without expiry (#497): asked for, or the template's when the request names no duration
    from utils import no_expiry as no_expiry_mod
    no_expiry, no_expiry_err = no_expiry_mod.requested(data)
    if no_expiry_err:
        return error_response(no_expiry_err, 400)
    if (data.get('no_expiry') is None and template is not None and template.no_expiry
            and all(data.get(f) in (None, '') for f in ('validity_days', 'validity_seconds'))):
        no_expiry = True
    if no_expiry:
        data['no_expiry'] = True  # the approval replay issues what was checked here
    # The exact duration (#477) is refused before an approval is queued, and stored checked
    from utils.validity import coerce_validity_days, requested_seconds
    if data.get('validity_seconds') not in (None, ''):
        early_days = coerce_validity_days(data.get('validity_days'))
        if early_days is not None or data.get('validity_days') in (None, ''):  # else refused below
            early_seconds, early_err = requested_seconds(data, early_days)
            if early_err:
                return error_response(early_err, 400)
            data['validity_seconds'] = early_seconds
    # Refused before an approval is queued; stored by its canonical names for the replay
    try:
        requested_ku = requested_key_usage(data.get('key_usage'))
    except ValueError as e:
        return error_response(str(e), 400)
    data['key_usage'] = requested_key_usage_names(requested_ku) if requested_ku else None

    # Same: what the approval would refuse, or read as absent, is never queued
    _oids, eku_err = normalize_extra_ekus(data.get('extra_ekus'))
    if eku_err:
        return error_response(f'Invalid extra_ekus: {eku_err}', 400)
    if data.get('validity_days') not in (None, ''):
        from utils.validity import days_rule, validity_days_in_range
        asked_days = coerce_validity_days(data['validity_days'])
        if asked_days is None:
            return error_response(f'validity_days must be an integer ({days_rule()})', 400)
        if not validity_days_in_range(asked_days):
            return error_response(f'validity_days must be {days_rule()}', 400)

    if not ca.has_private_key:
        return error_response('CA private key not available', 400)

    if not ca.crt:
        return error_response('CA is awaiting its certificate', 400)

    if ca.offline:
        return error_response('CA is offline; restore it before issuing', 400)

    refusal = chain_refusal(ca, 'CA is revoked and can no longer issue certificates')
    if refusal:
        return error_response(refusal, 400)
    # The CA must be inside its own validity window, refused here with the
    # other state checks rather than after the approval workflow queued a
    # request no CA can honour
    from utils.ca_signing_window import check_issuer_window
    ca_cert_pem = base64.b64decode(ca.crt)
    ca_cert = x509.load_pem_x509_certificate(ca_cert_pem, default_backend())
    try:
        check_issuer_window(ca_cert)
    except ValueError as e:
        return error_response(str(e), 400)
    if no_expiry:
        refusal = no_expiry_mod.issuer_refusal(ca_cert.not_valid_after_utc, ca)
        if refusal:
            return error_response(refusal, 400)

    # The key, refused before an approval is queued as the rest
    from utils.key_type import parse_issue_key_type, fill_key_params_from_template
    from utils.issuance_defaults import complete_issue_key

    key_type_in = data.get('key_type') or data.get('keyType')
    key_size_in = data.get('key_size') or data.get('keySize')
    # Template key params ("EC-P384", "RSA-3072") are the default when the
    # request leaves them unset, for API parity with the UI prefill (issue
    # #226 follow-up); key_size only inherits when the algorithm still
    # matches (#318).
    from services.policy_service import PolicyViolation
    template_id = template.id if template else None
    try:
        if template and not pair:
            key_type_in, key_size_in = fill_key_params_from_template(
                key_type_in, key_size_in, template.key_type)
        if not pair:
            key_type_in, key_size_in = complete_issue_key(
                key_type_in, key_size_in, ca.id, template_id, curve=data.get('curve'))
    except PolicyViolation as exc:
        return error_response(str(exc), 400)
    try:
        # A pair names its two keys; key_type and key_size do not apply to it
        normalized_key = pair[0] if pair else parse_issue_key_type(
            key_type_in,
            key_size_in,
            curve=data.get('curve'),
        )
    except ValueError as exc:
        return error_response(str(exc), 400)

    # Policy evaluation — check if approval is required (admins bypass).
    # Fail closed: an error while evaluating the policies must never turn
    # into an issuance without approval. A malformed `san` was enough to
    # raise inside the evaluation and skip the approval workflow.
    raw_san = data.get('san')
    if raw_san is None or isinstance(raw_san, str):
        raw_san = []
    if not isinstance(raw_san, list) or not all(isinstance(s, str) for s in raw_san):
        return error_response('san must be a list of names', 400)
    try:
        user_role = getattr(g.current_user, 'role', None) if hasattr(g, 'current_user') else None
        if user_role != 'admin':
            from services.policy_service import PolicyEvaluationService
            # The names issued, a dns_pattern policy sees them (#335)
            san_list = list(san_buckets.get('san_dns') or [])
            policy = PolicyEvaluationService.check_approval_required(
                ca_id=ca.id,
                template_id=data.get('template_id'),
                cn=data.get('cn'),
                san_list=san_list,
                others=approval_names.others_of(approval_names.form_names(data)),
            )
            if policy and pair:
                # The approval replay issues one certificate: refused before anything is queued
                return error_response(
                    f'Policy "{policy.name}" requires approval, and a hybrid pair cannot be '
                    'issued through the approval workflow yet', 400)
            if policy:
                refused_key, _, _ = PolicyEvaluationService.enforce_rules(
                    PolicyEvaluationService.applicable_policies(ca.id, data.get('template_id'), data.get('cn'), san_list),
                    key_type=normalized_key, context={'operation': 'issuance', 'subject': data.get('cn'), 'ca_id': ca.id})
                if refused_key:
                    return error_response('Policy violation: ' + '; '.join(refused_key), 400)
                user_id = g.current_user.id if hasattr(g, 'current_user') else None
                if not user_id:
                    return error_response('Authentication required for approval workflow', 401)
                approval = PolicyEvaluationService.create_approval_request(
                    policy=policy,
                    request_data=approval_names.shown_fields('certificate', data),
                    requester_id=user_id,
                    comment=data.get('approval_comment')
                )
                return success_response(
                    data={
                        'approval_required': True,
                        'approval_id': approval.id,
                        'policy_name': policy.name,
                        'status': 'pending_approval',
                        'message': f'Certificate request requires approval per policy "{policy.name}"'
                    },
                    message='Certificate request submitted for approval'
                )
    except PairApprovalConflict as e:
        return new_request_conflict(e)
    except Exception as e:
        logger.error(f"Policy evaluation failed; refusing to issue: {e}", exc_info=True)
        return error_response(
            'Policy evaluation failed; the certificate was not issued', 500
        )

    try:
        # Load the CA key (its certificate was parsed with the state checks)
        from services.hsm.ca_key_loader import get_ca_signing_key
        ca_key = get_ca_signing_key(ca)

        new_key = key_algorithms.generate(normalized_key)
        pq_key = key_algorithms.generate(pair[1]) if pair else None

        # Build subject
        subject_attrs = [x509.NameAttribute(NameOID.COMMON_NAME, data['cn'])]
        if data.get('organization'):
            subject_attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, data['organization']))
        if data.get('organizational_unit'):
            subject_attrs.append(x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, data['organizational_unit']))
        if data.get('country'):
            subject_attrs.append(x509.NameAttribute(NameOID.COUNTRY_NAME, data['country'].upper()))
        if data.get('state'):
            subject_attrs.append(x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, data['state']))
        if data.get('locality'):
            subject_attrs.append(x509.NameAttribute(NameOID.LOCALITY_NAME, data['locality']))
        if data.get('email'):
            subject_attrs.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, data['email']))

        subject = x509.Name(subject_attrs)

        # Validity: the shared bound, rejecting 0/negative/non-int
        from utils.validity import (ValidityOutOfRange, coerce_validity_days, days_rule, end_after,
                                    stored_validity, validity_days_in_range)
        # Template validity is the default when the request doesn't set one
        # (same rationale as key_type above); an explicit value still wins.
        raw_validity = data.get('validity_days')
        if no_expiry:
            raw_validity = 1  # unused: the policies see the longest finite duration below
        elif raw_validity in (None, ''):
            raw_validity = (template.validity_days if template and template.validity_days
                            else 365)
        validity_days = coerce_validity_days(raw_validity)
        if validity_days is None:
            return error_response(f"validity_days must be an integer ({days_rule()})", 400)
        if not validity_days_in_range(validity_days):
            return error_response(f"validity_days must be {days_rule()}", 400)
        # In seconds from here (#477): the template's exact duration when nothing is asked
        validity_seconds, validity_err = requested_seconds(
            data, validity_days, stored_validity(template) if template else None)
        if validity_err:
            return error_response(validity_err, 400)
        if no_expiry:
            validity_seconds = no_expiry_mod.policy_probe_seconds()

        # Policy Rules (#335): allowed key types, DNS SAN cap and validity cap,
        # for every role. What administrators bypass above is the approval
        # workflow, not the issuance rules an operator configured for the CA.
        from services.policy_service import PolicyEvaluationService
        from utils.san_parse import auto_san_buckets_from_cn
        from services.template_service import allowed_implicit_buckets
        requested_dns = list(data.get('san_dns') or [])
        implicit_dns = allowed_implicit_buckets(template, auto_san_buckets_from_cn(
            data.get('cn') or '', data.get('cert_type', 'server'),
            subject_email=data.get('email'),
        )).get('san_dns') or []
        policies = PolicyEvaluationService.applicable_policies(
            ca.id, data.get('template_id'), data.get('cn'), requested_dns)
        requested_validity = validity_seconds
        rule_context = {'operation': 'issuance', 'subject': data.get('cn'), 'ca_id': ca.id}
        advisories = []
        violations, validity_seconds, capped_by = PolicyEvaluationService.enforce_rules(
            policies, key_type=normalized_key,
            dns_name_count=len(set(requested_dns) | set(implicit_dns)),
            validity_seconds=validity_seconds, context=rule_context, notices=advisories,
        )
        if pair:
            # B is the post-quantum half of a pair: pq_standalone does not refuse it
            pq_violations, validity_seconds, pq_capped_by = PolicyEvaluationService.enforce_rules(
                policies, key_type=pair[1],
                dns_name_count=len(set(requested_dns) | set(implicit_dns)),
                validity_seconds=validity_seconds, context=rule_context, notices=advisories,
                pq_hybrid=True,
            )
            violations = list(dict.fromkeys(list(violations) + list(pq_violations)))
            capped_by = pq_capped_by or capped_by
        # The template's digest, floored at the CA key's, yields to the policies
        from utils.issuance_defaults import digest_replaced_notice, template_digest
        preferred_digest = template_digest(template, ca_key)
        sign_hash, digest_violations = PolicyEvaluationService.checked_signing_hash(
            policies, ca_key, preferred_digest, explicit=False,
            context=rule_context, notices=advisories)
        violations += digest_violations
        if violations:
            return error_response('Policy violation: ' + '; '.join(violations), 400)
        if no_expiry and capped_by:
            return error_response(no_expiry_mod.policy_refusal(capped_by), 400)
        notices = []
        if capped_by and validity_seconds < requested_validity:
            notices.append(notices_mod.duration_shortened(
                requested_validity, validity_seconds,
                notices_mod.policy_duration_reason(capped_by, validity_seconds)))
        notices += notices_mod.collect(digest_replaced_notice(policies, preferred_digest, sign_hash))
        notices += advisories

        now = utc_now()
        not_before = cert_not_before(now)  # one clock: the span is exact
        try:
            not_after = no_expiry_mod.NO_EXPIRY_NOT_AFTER if no_expiry else end_after(now, validity_seconds)
        except ValidityOutOfRange as e:
            return error_response(str(e), 400)

        # Cert validity must not exceed CA cert validity
        ca_not_after = ca_cert.not_valid_after_utc.replace(tzinfo=None)
        if not_after > ca_not_after:
            return error_response(
                f"validity_days exceeds CA expiration ({ca_not_after.isoformat()})", 400)

        # Build certificate
        builder = x509.CertificateBuilder()
        builder = builder.subject_name(subject)
        builder = builder.issuer_name(ca_cert.subject)
        builder = builder.public_key(new_key.public_key())
        builder = builder.serial_number(x509.random_serial_number())
        builder = builder.not_valid_before(not_before)
        builder = builder.not_valid_after(not_after)

        # Basic Constraints (not a CA)
        builder = builder.add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True
        )

        # Key Usage & Extended Key Usage based on cert_type
        cert_type = data.get('cert_type', 'server')

        profile = profile_for(cert_type)

        # A template's extensions_template overrides the cert_type profile for
        # KU/EKU (#226); a requested key_usage overrides both, extra_ekus are merged on top.
        tpl_ext = {}
        if template and template.extensions_template:
            try:
                tpl_ext = template.extensions_template
                # tolerate double-encoded JSON from older/import payloads
                for _ in range(2):
                    if isinstance(tpl_ext, str):
                        tpl_ext = json.loads(tpl_ext)
                if not isinstance(tpl_ext, dict):
                    tpl_ext = {}
            except (ValueError, TypeError):
                tpl_ext = {}

        # Requested bits win over the template's, which win over the type's (#474)
        inherited_ku = template_key_usage_flags(profile['ku'], tpl_ext)
        ku_flags = requested_ku or inherited_ku
        base_ekus = profile['eku']
        tpl_eku = tpl_ext.get('extended_key_usage')
        if isinstance(tpl_eku, list) and tpl_eku:
            tpl_oid_strs, tpl_err = normalize_extra_ekus(tpl_eku)
            if tpl_err:
                return error_response(f'Invalid template EKUs: {tpl_err}', 400)
            base_ekus = to_object_identifiers(tpl_oid_strs)

        # Custom Extended Key Usage OIDs (RFC 5280 §4.2.1.12)
        extra_ekus_input = data.get('extra_ekus')
        extra_oid_strs, extra_err = normalize_extra_ekus(extra_ekus_input)
        if extra_err:
            return error_response(f'Invalid extra_ekus: {extra_err}', 400)
        eku_oids = merge_eku_lists(base_ekus, to_object_identifiers(extra_oid_strs))
        if x509.ExtendedKeyUsageOID.TIME_STAMPING in eku_oids:
            tsa_violations = PolicyEvaluationService.tsa_signer_violations(
                ca.id, new_key.public_key())
            if pq_key is not None:
                tsa_violations += PolicyEvaluationService.tsa_signer_violations(
                    ca.id, pq_key.public_key())
            if tsa_violations:
                return error_response('Policy violation: ' + '; '.join(tsa_violations), 400)
        # The profile / template KU is written for RSA; bits the generated
        # key cannot honour (keyEncipherment on EC) are cleared (#327). Added
        # after the EKU is known because an S/MIME EC leaf keeps keyAgreement.
        asked_ku = x509.KeyUsage(**ku_flags)
        granted_ku = key_usage_for_key(new_key.public_key(), asked_ku, eku_oids)
        builder = builder.add_extension(granted_ku, critical=True)
        # Record which inherited values the request explicitly diverged from
        # (#258): the template link is kept and the divergence flagged. The
        # digest is not compared here: the request cannot choose one (the
        # template's or the CA key's, as the policies allow).
        template_overrides = compute_template_overrides(
            template,
            key_type=normalized_key,
            validity_seconds=None if no_expiry else validity_seconds,
            key_usage=requested_ku, inherited_key_usage=inherited_ku,
            public_key=new_key.public_key(), ekus=eku_oids,
        )
        # The template asked for these bits: dropping one is said, the profile's is not
        ku_notice = (key_usage_notice(new_key.public_key(), asked_ku, granted_ku)
                     if ku_flags is not profile['ku'] else None)
        if ku_notice:
            notices.append(ku_notice)
        # EKU is SEQUENCE SIZE (1..MAX) — omit the extension entirely when empty
        if eku_oids:
            builder = builder.add_extension(x509.ExtendedKeyUsage(eku_oids), critical=False)
        builder = add_ocsp_nocheck_if_responder(builder, eku_oids)

        # Subject Alternative Names
        san_list = []
        if data.get('san_dns'):
            for dns in data['san_dns']:
                san_list.append(x509.DNSName(dns))
        if data.get('san_ip'):
            for ip in data['san_ip']:
                san_list.append(x509.IPAddress(ip_address(ip)))
        if data.get('san_email'):
            for email in data['san_email']:
                san_list.append(x509.RFC822Name(email))
        if data.get('san_uri'):
            for uri in data['san_uri']:
                san_list.append(x509.UniformResourceIdentifier(uri))
        if data.get('san_upn'):
            from utils.upn_san import build_upn_other_name, is_valid_upn
            for upn in data['san_upn']:
                if not is_valid_upn(upn):
                    return error_response(f'Invalid UPN format: {upn}', 400)
                san_list.append(build_upn_other_name(upn))

        # Auto-add CN as SAN based on cert type
        from utils.san_parse import auto_san_buckets_from_cn

        cn = data['cn']
        from services.template_service import allowed_implicit_buckets
        implicit = allowed_implicit_buckets(template, auto_san_buckets_from_cn(
            cn,
            cert_type,
            subject_email=data.get('email'),
        ))
        for key in ('san_dns', 'san_ip', 'san_email'):
            existing = set(data.get(key) or [])
            for val in implicit.get(key) or []:
                if val in existing:
                    continue
                if key == 'san_dns' and any(
                    isinstance(s, x509.DNSName) and s.value == val for s in san_list
                ):
                    continue
                if key == 'san_ip' and any(
                    isinstance(s, x509.IPAddress) and str(s.value) == val for s in san_list
                ):
                    continue
                if key == 'san_email' and any(
                    isinstance(s, x509.RFC822Name) and s.value == val for s in san_list
                ):
                    continue
                if key == 'san_dns':
                    san_list.insert(0, x509.DNSName(val))
                elif key == 'san_ip':
                    san_list.insert(0, x509.IPAddress(ip_address(val)))
                elif key == 'san_email':
                    san_list.insert(0, x509.RFC822Name(val))

        # Derive final SAN lists from san_list so auto-added entries are
        # reflected in the DB columns, not just the X.509 extension.
        final_san_dns = [s.value for s in san_list if isinstance(s, x509.DNSName)]
        final_san_ip = [str(s.value) for s in san_list if isinstance(s, x509.IPAddress)]
        final_san_email = [s.value for s in san_list if isinstance(s, x509.RFC822Name)]
        final_san_uri = [s.value for s in san_list if isinstance(s, x509.UniformResourceIdentifier)]
        from utils.upn_san import extract_upns_from_san_list
        final_san_upn = extract_upns_from_san_list(san_list)

        try:
            from utils.request_names import cn_may_name_host
            validate_name_constraints(ca_cert, subject, san_list or None,
                                      cn_may_name_host=cn_may_name_host(cert_type, eku_oids))
        except ValueError as exc:
            logger.info(f"Certificate rejected by CA NameConstraints: {exc}")
            return error_response(str(exc), 400)

        if san_list:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(san_list),
                critical=False
            )

        # Subject Key Identifier
        builder = builder.add_extension(
            x509.SubjectKeyIdentifier.from_public_key(new_key.public_key()),
            critical=False
        )

        # Authority Key Identifier: the issuer's own SKI (RFC 5280 §4.2.1.1)
        builder = builder.add_extension(
            authority_key_identifier_from_issuer(ca_cert),
            critical=False
        )

        # CRL Distribution Points — embed CA's CDP URLs if enabled
        if ca.cdp_enabled:
            cdp_urls = [url.replace('{ca_refid}', ca.url_ref) for url in ca.get_cdp_urls()]
            if cdp_urls:
                dist_points = [
                    x509.DistributionPoint(
                        full_name=[x509.UniformResourceIdentifier(url)],
                        relative_name=None,
                        reasons=None,
                        crl_issuer=None
                    )
                    for url in cdp_urls
                ]
                builder = builder.add_extension(
                    x509.CRLDistributionPoints(dist_points),
                    critical=False
                )

        # Authority Information Access — embed OCSP/AIA URLs if enabled
        aia_descriptions = []
        if ca.ocsp_enabled:
            for uri in ca.get_ocsp_urls():
                aia_descriptions.append(
                    x509.AccessDescription(
                        x509.oid.AuthorityInformationAccessOID.OCSP,
                        x509.UniformResourceIdentifier(uri)
                    )
                )
        if ca.aia_ca_issuers_enabled:
            for url in ca.get_aia_urls():
                aia_descriptions.append(
                    x509.AccessDescription(
                        x509.oid.AuthorityInformationAccessOID.CA_ISSUERS,
                        x509.UniformResourceIdentifier(url.replace('{ca_refid}', ca.url_ref))
                    )
                )
        if aia_descriptions:
            builder = builder.add_extension(
                x509.AuthorityInformationAccess(aia_descriptions),
                critical=False
            )

        # Certificate Policies / CPS
        builder = add_certificate_policies(
            builder, ca.cps_uri if ca.cps_enabled else None, ca.cps_oid,
            template_policy_oids(tpl_ext))
        builder = add_qc_statements(builder, tpl_ext)
        builder = add_custom_extensions(builder, custom_ext)

        # OCSP Must-Staple / TLS Feature (RFC 6066)
        if data.get('ocsp_must_staple'):
            builder = builder.add_extension(
                x509.TLSFeature([x509.TLSFeatureType.status_request]),
                critical=False,
            )

        # RFC 9608 on the window actually signed (#477)
        from utils.ca_pointer_extensions import ShortLivedMustStaple, apply_short_lived
        try:
            builder = apply_short_lived(builder, ca)
        except ShortLivedMustStaple as e:
            return error_response(str(e), 400)

        # Keys UCM generated: a CA in CA/Browser Forum mode refuses them for TLS (BR 6.1.1.3)
        from services.cabf import ucm_generated_keys
        with ucm_generated_keys(new_key.public_key(), pq_key.public_key() if pq_key else None):
            # Sign with the digest resolved against the policies above
            new_cert = builder.sign(ca_key, sign_hash, default_backend(),
                                    rsa_padding=rsa_padding_for(ca_key, sign_hash))
            # The CT policy (embed SCTs, ct_required) applies to this builder as
            # it does to the CSR trunk and the lifecycle service
            from utils.ct_client import apply_ct_policy
            if not override:  # refused before the CT logs see a pre-certificate, again under the lock
                refuse_taken_subject(ca, new_cert, source='manual', locked=False, requester=(
                    g.current_user.username if hasattr(g, 'current_user') else None))
            try:
                new_cert, _ = apply_ct_policy(new_cert, ca_cert, ca_key)
            except ValueError as e:
                return error_response(str(e), 400)

            # B is built from A once A exists: its extension holds A's hash
            pq_cert = None
            if pair:
                from services.cert.related_pair import RelatedCertificateRefused, pq_builder_from
                try:
                    pq_builder = pq_builder_from(new_cert, pq_key.public_key())
                except RelatedCertificateRefused as e:
                    return error_response(str(e), 400)
                pq_cert = pq_builder.sign(ca_key, sign_hash, default_backend(),
                                          rsa_padding=rsa_padding_for(ca_key, sign_hash))
                try:
                    pq_cert, _ = apply_ct_policy(pq_cert, ca_cert, ca_key)
                except ValueError as e:
                    return error_response(str(e), 400)

        def _row(issued, private_key, descr, overrides):
            cert_pem = issued.public_bytes(serialization.Encoding.PEM).decode('utf-8')
            key_pem = private_key_to_pem(private_key).decode('utf-8')
            # Extract SKI/AKI from issued cert
            cert_ski = None
            cert_aki = None
            try:
                ext = issued.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_KEY_IDENTIFIER)
                cert_ski = ext.value.key_identifier.hex(':').upper()
            except Exception:
                pass
            try:
                ext = issued.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_KEY_IDENTIFIER)
                if ext.value.key_identifier:
                    cert_aki = ext.value.key_identifier.hex(':').upper()
            except Exception:
                pass
            return Certificate(
                refid=str(uuid.uuid4())[:8],
                descr=descr,
                caref=ca.refid,
                crt=base64.b64encode(cert_pem.encode()).decode(),
                prv=encrypt_private_key(base64.b64encode(key_pem.encode()).decode()),
                cert_type=cert_type,
                subject=issued.subject.rfc4514_string(),
                issuer=issued.issuer.rfc4514_string(),
                serial_number=issued.serial_number,
                aki=cert_aki,
                ski=cert_ski,
                valid_from=not_before,
                valid_to=not_after,
                san_dns=json.dumps(final_san_dns),
                san_ip=json.dumps(final_san_ip),
                san_email=json.dumps(final_san_email),
                san_uri=json.dumps(final_san_uri),
                san_upn=json.dumps(final_san_upn) if final_san_upn else None,
                ocsp_must_staple=bool(data.get('ocsp_must_staple')),
                template_id=template.id if template else None,
                template_overrides=overrides,
                created_by=g.current_user.username if hasattr(g, 'current_user') else None
            )

        descr = data.get('description') or data['cn'] or (final_san_dns[0] if final_san_dns else '')
        db_cert = _row(new_cert, new_key, descr, template_overrides)
        db.session.add(db_cert)
        db_pq = None
        if pair:
            # A takes its id first: B names it, then A names B back, in one commit
            db.session.flush()
            db_pq = _row(pq_cert, pq_key, f'{descr} ({pair[1]})', compute_template_overrides(
                template, key_type=pair[1], validity_seconds=None if no_expiry else validity_seconds,
                key_usage=requested_ku, inherited_key_usage=inherited_ku,
                public_key=pq_key.public_key(), ekus=eku_oids))
            db_pq.related_certificate_id, db_pq.hybrid_role = db_cert.id, 'pq'
            db_pq.subject_holder = lineage(db_cert)  # one entity: B is issued with A
            db.session.add(db_pq)
            db.session.flush()
            db_cert.related_certificate_id, db_cert.hybrid_role = db_pq.id, 'classical'
        # One count per certificate issued, committed with the certificates
        for _issued in filter(None, (db_cert, db_pq)):
            next_ca_serial(ca)
        overridden = refuse_taken_subject(
            ca, new_cert, own=[db_cert, db_pq], override=override, source='manual',
            requester=g.current_user.username if hasattr(g, 'current_user') else None)
        ok, err = safe_commit(logger, "Failed to create certificate")
        if not ok:
            return err
        if overridden is not None:
            audit_override(ca, db_cert, overridden,
                           g.current_user.username if hasattr(g, 'current_user') else 'system')

        # Audit log
        for row in [db_cert] + ([db_pq] if db_pq is not None else []):
            try:
                AuditService.log_action(
                    action='certificate_created',
                    resource_type='certificate',
                    resource_id=str(row.id),
                    resource_name=data['cn'],
                    details=f"CA: {ca.id}, CN: {data['cn']}"
                            + (f", hybrid pair ({row.hybrid_role})" if row.hybrid_role else ''),
                    user_id=g.current_user.id if hasattr(g, 'current_user') else None
                )
            except Exception:
                pass

        # Serialize once, before emitting. The bus fans out to webhook (async),
        # email and WebSocket subscribers, some of which commit the session and
        # thus expire ORM instances — re-reading db_cert afterwards could raise
        # ObjectDeletedError. Reuse this snapshot for the response.
        cert_dict = db_cert.to_dict()
        pq_dict = db_pq.to_dict() if db_pq is not None else None
        ca_refid = ca.refid

        # Single lifecycle event — the bus fans out to webhook (async),
        # email and WebSocket subscribers.
        username = g.current_user.username if hasattr(g, 'current_user') else 'system'
        from services.webhook_service import emit_cert_issued
        emit_cert_issued(cert_dict, ca_refid=ca_refid, actor=username)
        if pq_dict is not None:
            emit_cert_issued(pq_dict, ca_refid=ca_refid, actor=username)
            return created_response(
                data={'certificate': cert_dict, 'related': pq_dict},
                message='Hybrid certificate pair created successfully',
                meta=notices_mod.meta_with_notices(notices),
            )

        return created_response(
            data=cert_dict,
            message='Certificate created successfully',
            meta=notices_mod.meta_with_notices(notices),
        )

    except SubjectTaken as e:
        return taken_response(e)
    except IssuerWithdrawn as e:
        db.session.rollback()
        return error_response(str(e), 409)
    except FipsRestricted:
        db.session.rollback()
        raise  # the app handler answers 400 with the FIPS problem type
    except SecretUnreadable as e:
        # The message names the secret, never its value: the operator knows what to restore
        db.session.rollback()
        logger.error(f"Failed to create certificate: {e}")
        return error_response(str(e), 500)
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to create certificate: {e}")
        return error_response('Failed to create certificate', 500)
