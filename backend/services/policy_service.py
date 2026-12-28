"""
Policy Evaluation Service
Evaluates certificate requests against active policies to determine
if approval is required before issuance.
"""
import json
import logging
from typing import Optional, Tuple
from models import User, db
from models.policy import CertificatePolicy, ApprovalRequest
from datetime import date, timedelta
from utils.datetime_utils import utc_now
from utils.validity import SECONDS_PER_DAY as _DAY
from utils import key_algorithms
from utils.request_fields import CHECKED, Body, nullable, number, whole_number
import copy
import compliance_profiles
import fips_mode

logger = logging.getLogger(__name__)

# A renewal an operator performs re-issues the certificate: issuance
# policies have bound it since 2.228, renewal policies bind it too. The
# scheduler is held by renewal policies only.
RENEWAL_OPERATIONS = ('issuance', 'renewal')

# A request waits this long for a decision (a stored request without an
# expiry, from a restored backup, is given the same lifetime)
APPROVAL_REQUEST_LIFETIME = timedelta(days=7)


_REQUEST_LABELS = {'renewal': 'Renewal', 'revocation': 'Revocation',
                   'ca_revocation': 'CA revocation', 'cross_revocation': 'Cross-certificate revocation',
                   'ca_creation': 'CA creation', 'cross_signing': 'Cross-signing'}


class PolicyViolation(ValueError):
    """A request breaks a policy Rule (#335); the message names the rule."""


class RequestedValidityRefused(PolicyViolation):
    """A policy refuses the notAfter the requester fixed: no other key or CSR lifts it."""


class DnsNameCountRefused(PolicyViolation):
    """A policy refuses the number of DNS names; *policies* judge another count, such as an
    ACME order's own names, which a CSR repeating a name exceeds without them doing so."""

    def __init__(self, message, policies=()):
        super().__init__(message)
        self.policies = list(policies)


def _dns_count_violation(rules, policy_name, dns_name_count):
    """The refusal of *dns_name_count* by ``san_restrictions.max_dns_names``, or None."""
    san_rules = rules.get('san_restrictions') or {}
    max_dns = san_rules.get('max_dns_names') if isinstance(san_rules, dict) else None
    if (dns_name_count is not None and isinstance(max_dns, int)
            and not isinstance(max_dns, bool) and max_dns > 0
            and dns_name_count > max_dns):
        return f'{dns_name_count} DNS names exceed the {max_dns} allowed by policy "{policy_name}"'
    return None


# Signature hashes a policy can allow, weakest first
POLICY_DIGESTS = ('sha256', 'sha384', 'sha512')


def normalize_digest(value):
    """'sha384', 'SHA-384' or a cryptography hash -> 'sha384'; None if not a policy digest."""
    name = getattr(value, 'name', value)
    name = str(name or '').strip().lower().replace('-', '')
    return name if name in POLICY_DIGESTS else None


def _rule_digests(rules):
    """The ``allowed_digests`` of one policy's rules, weakest first ([] when unset)."""
    allowed = rules.get('allowed_digests')
    if not isinstance(allowed, list):
        return []
    names = {normalize_digest(d) for d in allowed} - {None}
    return [d for d in POLICY_DIGESTS if d in names]


# Signature schemes a policy rule can name
SIGNATURE_SCHEMES = ('rsa_pkcs1v15', 'rsa_pss', 'ecdsa', 'eddsa', 'ml_dsa', 'slh_dsa')
_PQ_PREFIXES = ('ML-DSA', 'SLH-DSA')


def parse_rule_date(value):
    """``date`` from a ``YYYY-MM-DD`` string; None when it is anything else."""
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _label_map(mapping):
    """``{normalised label: date}`` of a ``key_type_horizons`` / ``key_type_issue_until`` rule."""
    from services.template_service import _normalize_key_type_label
    out = {}
    if isinstance(mapping, dict):
        for label, when in mapping.items():
            norm, day = _normalize_key_type_label(label), parse_rule_date(when)
            if norm and day:
                out[norm] = day
    return out


def _label_set(values):
    from services.template_service import _normalize_key_type_label
    if not isinstance(values, list):
        return set()
    return {_normalize_key_type_label(v) for v in values} - {None}


def _is_pq_label(key_type):
    return str(key_type or '').strip().upper().startswith(_PQ_PREFIXES)


def _tsa_messages(rules, name, requested, verb='is not allowed by'):
    allowed = _label_set(rules.get('tsa_signer_key_types'))
    if requested and allowed and requested not in allowed:
        ec = all(a.startswith('EC-') for a in allowed)
        return [f'A TSA signer with a {requested} key {verb} policy "{name}" '
                f'(allowed: {", ".join(sorted(allowed))})' + ('; use an EC signer' if ec else '')]
    return []


def _certification_map(mapping):
    """``{certification: last accepted date or None}`` of an ``hsm_certifications``
    rule; an entry whose date cannot be read is dropped, so it accepts nothing."""
    out = {}
    if isinstance(mapping, dict):
        for code, when in mapping.items():
            if when is None:
                out[code] = None
            elif (day := parse_rule_date(when)) is not None:
                out[code] = day
    return out


def _earlier(a, b):
    """The earlier of two last-accepted dates, None meaning no end."""
    return b if a is None else a if b is None else min(a, b)


def _certification_messages(rules, name, req, verb):
    """Why the certification declared for the HSM holding the CA key breaks the
    ``hsm_certifications`` rule of one policy."""
    mapping = rules.get('hsm_certifications')
    if not isinstance(mapping, dict) or not mapping:
        return []
    accepted = _certification_map(mapping)
    listed = ', '.join(sorted(accepted)) or 'none'
    certification = req.get('signer_certification')
    if not certification:
        return [f'The HSM holding the CA key has no declared certification (accepted: {listed}): '
                f'that {verb} policy "{name}"; declare the certification of the HSM provider']
    if certification not in accepted:
        return [f'HSM certification {certification} {verb} policy "{name}" (accepted: {listed})']
    last = accepted[certification]
    if last is not None and req['today'] > last:
        return [f'HSM certification {certification} {verb} policy "{name}" '
                f'after {last.isoformat()}']
    return []


def _rule_messages(rules, name, req, advisory=False, key_rule=None, key_rule_rsa=None):
    """Why the request *req* breaks the key, hash, scheme, date, HSM and TSA
    rules of one policy; with *advisory* the wording is a recommendation."""
    from services.template_service import _normalize_key_type_label
    out = []
    verb = 'is not recommended by' if advisory else 'is not allowed by'
    key_type = req.get('key_type')
    requested = _normalize_key_type_label(key_type) if key_type is not None else None

    allowed = rules.get('allowed_key_types')
    if key_type is not None and isinstance(allowed, list) and allowed:
        labels = _label_set(allowed)
        if not labels:
            if not advisory:  # unknown labels only allow nothing: fail closed
                out.append(
                    f'Policy "{name}" lists no known key type in allowed_key_types '
                    f'({", ".join(str(a) for a in allowed)}): issuance is refused until it is corrected')
        elif not (key_rule(requested) if key_rule else requested in labels):
            shown = sorted(labels)
            if key_rule_rsa:  # the rule admits RSA sizes no list holds: say the rule instead
                shown = [key_rule_rsa] + [label for label in shown if not label.startswith('RSA-')]
            out.append(f'Key type {requested or key_type} {verb} policy "{name}" '
                       f'(allowed: {", ".join(shown)})')

    allowed_digests = _rule_digests(rules)
    digest = req.get('digest')
    if digest is not None and allowed_digests and normalize_digest(digest) not in allowed_digests:
        out.append(f'Signature hash {(normalize_digest(digest) or str(digest)).upper()} {verb} '
                   f'policy "{name}" (allowed: {", ".join(d.upper() for d in allowed_digests)})')

    schemes = rules.get('allowed_signature_schemes')
    scheme = req.get('signer_scheme')
    if scheme and isinstance(schemes, list) and schemes and scheme not in schemes:
        hint = ('; switch the CA to RSA-PSS' if scheme == 'rsa_pkcs1v15' and 'rsa_pss' in schemes
                else '')
        out.append(f'Signature scheme {scheme} {verb} policy "{name}" '
                   f'(allowed: {", ".join(schemes)}){hint}')

    # The registry reads every spelling; the prefix still catches SLH-DSA, which it lacks
    pq = key_type if (key_algorithms.is_post_quantum(key_type) or _is_pq_label(key_type)) else (scheme if scheme in ('ml_dsa', 'slh_dsa') else None)
    if rules.get('pq_standalone') is True and pq and not advisory and not req.get('pq_hybrid'):
        out.append(f'A post-quantum key or signature ({pq}) alone {verb} policy "{name}": '
                   f'pair it with a classical certificate')

    if requested:
        horizon = _label_map(rules.get('key_type_horizons')).get(requested)
        end = req.get('not_after')
        if horizon and end and end > horizon:
            out.append(f'A {requested} certificate valid until {end.isoformat()} {verb} '
                       f'policy "{name}" beyond {horizon.isoformat()}')
        until = _label_map(rules.get('key_type_issue_until')).get(requested)
        if until and req['today'] > until:
            out.append(f'{requested} certificates {verb} policy "{name}" '
                       f'after {until.isoformat()}')

    storage = req.get('signer_storage')
    if rules.get('require_hsm_ca_key') is True and storage in ('software', 'softhsm'):
        out.append(f'Policy "{name}" requires the CA key to be held in an HSM; this one is '
                   f'{"on SoftHSM" if storage == "softhsm" else "a software key"}')

    if storage == 'hsm':
        out += _certification_messages(rules, name, req, verb)

    if req.get('tsa_signer'):
        out += _tsa_messages(rules, name, requested, verb)
    return out


class SystemPolicy:
    """A policy that lives in code, not in the database: global, read only."""
    id = None
    ca_id = None
    template_id = None
    priority = 0
    requires_approval = False

    def __init__(self, name, rules, kind=None, key_rule=None, key_rule_rsa=None):
        self.name = name
        self._rules = rules
        self.kind = kind  # 'profile' for a compliance profile
        # Predicate on a requested label, in place of membership in allowed_key_types,
        # and the RSA sizes it admits as a refusal states them
        self.key_rule = key_rule
        self.key_rule_rsa = key_rule_rsa

    def get_rules(self):
        return copy.deepcopy(self._rules)


def fips_policy():
    """The policy FIPS mode puts ahead of all others, None outside FIPS mode."""
    if not fips_mode.enabled():
        return None
    # allowed_key_types is what forms offer; issuance admits every RSA size the FIPS rule does
    return SystemPolicy('FIPS mode', {
        'allowed_key_types': list(key_algorithms.fips_approved_labels()),
        'allowed_digests': list(POLICY_DIGESTS),
    }, key_rule=key_algorithms.fips_approved_key_label,
        key_rule_rsa=f'RSA of an even length from {key_algorithms.FIPS_RSA_MIN_BITS} to '
                     f'{key_algorithms.FIPS_RSA_MAX_BITS} bits')


def with_system_policies(policies, ca_id=None):
    """*policies* headed by the system policies they do not already hold: FIPS
    mode, then the compliance profile of CA *ca_id* (one id or several)."""
    policies = list(policies or [])
    system = []
    if not any(isinstance(p, SystemPolicy) and p.kind != 'profile' for p in policies):
        system.append(fips_policy())
    if not any(isinstance(p, SystemPolicy) and p.kind == 'profile' for p in policies):
        ids = ca_id if isinstance(ca_id, (tuple, list)) else (ca_id,)
        for name in dict.fromkeys(compliance_profiles.profile_of_ca(i) for i in ids):
            if name:
                system.append(compliance_profiles.profile_policy(name))
    return [p for p in system if p is not None] + policies


def key_label_for_public_key(public_key):
    """Policy label of a public key (RSA-2048, EC-P256, ED25519), whatever issued it.

    An algorithm outside the vocabulary gets a label no policy lists, so a
    non-empty ``allowed_key_types`` refuses it rather than skipping the check.
    """
    label = key_algorithms.label_for_public_key(public_key)
    if label:
        return label
    family = key_algorithms.family_for_public_key(public_key)
    if family == 'RSA':
        return f'RSA-{public_key.key_size}'
    if family == 'EC':
        return f'EC-{public_key.curve.name}'
    return type(public_key).__name__


# Rule keys nothing ever enforced: dropped on save and by migration 102.
DEAD_RULE_KEYS = ('required_extensions', 'forbidden_extensions')
DEAD_SAN_RULE_KEYS = ('require_approval_for_external',)


_SAN_RULES = Body({'max_dns_names': nullable(number(1, text=False)), 'dns_pattern': CHECKED})
_RULES = Body({
    'max_validity_days': nullable(number(1, text=False)),
    **{key: CHECKED for key in (
        'max_validity_seconds', 'allowed_key_types', 'allowed_digests', 'allowed_signature_schemes',
        'key_type_horizons', 'key_type_issue_until', 'tsa_signer_key_types', 'hsm_certifications',
        'require_hsm_ca_key', 'pq_standalone', 'advisories', 'san_restrictions')},
})


def rules_refusal(rules):
    """``(message, details)`` of the first rule no evaluation would apply as written, else None."""
    san = rules.get('san_restrictions')
    return _RULES.refusal(rules, 'rules.') or (
        _SAN_RULES.refusal(san, 'rules.san_restrictions.') if isinstance(san, dict) else None)


def without_unknown_rules(rules, stored):
    """*rules* less the rules nobody knows that *stored* already holds unchanged: a client that sends
    the policy back must not be blocked by a rule it never showed. A limit stored as text ("60")
    and sent back becomes the number it shows."""
    def known(new, old, body):
        old = old if isinstance(old, dict) else {}
        kept = {k: v for k, v in new.items() if k in body.fields or k not in old or old[k] != v}
        for key in ('max_validity_days', 'max_dns_names'):
            if isinstance(kept.get(key), str) and kept[key] == old.get(key):
                kept[key] = whole_number(kept[key]) or kept[key]
        return kept
    rules = known(rules, stored, _RULES)
    if isinstance(rules.get('san_restrictions'), dict):
        rules['san_restrictions'] = known(
            rules['san_restrictions'], stored.get('san_restrictions') if isinstance(stored, dict) else None, _SAN_RULES)
    return rules


def strip_dead_rules(rules):
    """A copy of *rules* without the keys no evaluation reads."""
    rules = {k: v for k, v in rules.items() if k not in DEAD_RULE_KEYS}
    san = rules.get('san_restrictions')
    if isinstance(san, dict):
        rules['san_restrictions'] = {k: v for k, v in san.items() if k not in DEAD_SAN_RULE_KEYS}
    return rules


def _cn_list(cn) -> list:
    """The non-empty common names of *cn*, one name or a list of them."""
    return [name for name in ([cn] if isinstance(cn, str) else cn or []) if name]


def _scope_id(value):
    """The id a request names a CA or a template by, None without one. Raises ValueError for anything
    else: a policy scoped to it could not be told to apply."""
    from utils.row_id import row_id
    if value is None:
        return None
    found = row_id(value)
    if found is None:
        raise ValueError(f'{value!r} is not the id of a CA or of a template')
    return found


class PolicyEvaluationService:
    """Evaluates certificate requests against policies"""

    @staticmethod
    def _in_scope(operation, ca_id, template_id, cn, san_list, *, approval: bool) -> list:
        """Active policies governing *operation* (a name or a tuple of them)
        whose CA (*ca_id*, or any of a tuple), template and name pattern
        cover the request, by priority (lower number first)."""
        operations = (operation,) if isinstance(operation, str) else tuple(operation)
        ca_ids = {_scope_id(i) for i in (ca_id if isinstance(ca_id, (tuple, list)) else (ca_id,))}
        template_id = _scope_id(template_id)
        query = CertificatePolicy.query.filter_by(is_active=True)
        if approval:
            query = query.filter_by(requires_approval=True)
        matching = []
        for policy in query.order_by(CertificatePolicy.priority.asc()).all():
            if not any(policy.applies_to(op) for op in operations):
                continue
            if policy.ca_id is not None and policy.ca_id not in ca_ids:
                continue
            if policy.template_id is not None and policy.template_id != template_id:
                continue
            if not PolicyEvaluationService._matches_rules(policy, cn, san_list):
                continue
            matching.append(policy)
        return matching

    @staticmethod
    def check_approval_required(ca_id: int, template_id: int = None,
                                cn: str = None, san_list: list = None,
                                operation='issuance', others=(), no_new_name=None) -> Optional[CertificatePolicy]:
        """The active policy governing *operation* that requires approval for this CA /
        template / names (dns_pattern; *cn* is one common name or a list), None otherwise:
        ``governing_policy`` of those in scope. For a revocation or renewal, *ca_id* is the issuing CA."""
        return PolicyEvaluationService.governing_policy(PolicyEvaluationService.approval_policies(
            ca_id, template_id=template_id, cn=cn, san_list=san_list, operation=operation),
            cn, san_list, others, no_new_name)

    @staticmethod
    def _strictest(policies: list) -> Optional[CertificatePolicy]:
        """The first of *policies* asking for at least as many votes, from the same group, as every other."""
        def covers(one, other):
            return ((one.min_approvers or 1) >= (other.min_approvers or 1)
                    and other.approval_group_id in (None, one.approval_group_id))
        return next((p for p in policies if all(covers(p, other) for other in policies)), None)

    @staticmethod
    def most_demanding(policies: list) -> Optional[CertificatePolicy]:
        """The one of *policies* (by priority) that holds a request never refused: the strictest, else the
        one of the most votes, the first of equal ones; None without any."""
        return PolicyEvaluationService._strictest(policies) or max(
            policies, key=lambda p: p.min_approvers or 1, default=None)

    @staticmethod
    def may_hold(operation, ca_id, template_id, names) -> list:
        """The approval policies that may govern *operation*, by priority, when part of the request or of a
        policy does not read: what cannot be told excludes none (*ca_id* or *names* None: not known)."""
        from utils.row_id import row_id
        ca_ids = ca_id if isinstance(ca_id, (tuple, list)) else (ca_id,)
        template = row_id(template_id)

        def excluded(policy):
            if ca_id is not None and policy.ca_id not in (None, *ca_ids):
                return True
            if policy.template_id not in (None, template) and (template_id is None or template is not None):
                return True
            try:
                return names is not None and not PolicyEvaluationService._matches_rules(policy, None, names)
            except Exception:  # noqa: BLE001 - rules that do not read may cover any name
                return False
        query = CertificatePolicy.query.filter_by(is_active=True, requires_approval=True)
        return [p for p in query.order_by(CertificatePolicy.priority.asc()).all()
                if p.applies_to(operation) and not excluded(p)]

    @staticmethod
    def governing_policy(policies: list, cn=None, san_list: list = None, others=(),
                         no_new_name=None) -> Optional[CertificatePolicy]:
        """The one of *policies* (by priority) whose approval a request needs, or None. Each DNS name, a
        CN that may be one included, falls under the first that covers it; what no pattern covers (a CN
        in free text, or of one label beside a DNS name, *others*: the SANs of the other types) under the
        first without a pattern. The one asking for at least as many votes, from the same group, as every other governs. Names that are
        not DNS never refuse a request: those of its DNS names then govern. When these do not combine:
        NamesApprovalConflict, unless *no_new_name* (called only then) tells that the request renews a
        certificate verified by its caller that has every name already: the most votes, then priority."""
        from utils.request_names import cn_may_be_host, visible_host_text
        patterns = [PolicyEvaluationService.dns_pattern_of(p) for p in policies]
        general = next((i for i, pattern in enumerate(patterns) if not pattern), None)

        def policy_of(name):
            return next((i for i, pattern in enumerate(patterns) if not pattern
                         or PolicyEvaluationService._dns_pattern_covers(pattern, name)), None)
        names = [str(n) for n in san_list or () if n]
        free, beside_dns = any(others or ()), bool(names)
        for name in map(str, _cn_list(cn)):
            index = policy_of(name)
            # A CN of one label (a machine, an account) beside a DNS name is never issued as one
            host = cn_may_be_host(name) and not (beside_dns and '.' not in visible_host_text(name))
            if host or (index is not None and patterns[index]):
                names.append(name)
            else:
                free = True
        found = set()
        for name in dict.fromkeys(names):
            found |= {policy_of(name)} - {None}
            if len(found) == len(policies):
                break
        wider = found | {general} if general is not None and (free or not names) else found

        governing = [policies[i] for i in sorted(wider)]
        strictest = PolicyEvaluationService._strictest(governing)
        if strictest is not None or not governing:
            return strictest
        if no_new_name is not None and no_new_name():
            return PolicyEvaluationService.most_demanding(governing)
        governing = [policies[i] for i in sorted(found)]
        strictest = PolicyEvaluationService._strictest(governing)
        if strictest is not None:
            return strictest
        from services.approval_gate import NamesApprovalConflict
        by_policy = {i: [] for i in sorted(found)}
        for name in dict.fromkeys(names):
            index = policy_of(name)
            if index is not None:
                by_policy[index].append(name)
        raise NamesApprovalConflict(governing, list(by_policy.values()))

    @staticmethod
    def approval_policies(ca_id: int, template_id: int = None, cn: str = None, san_list: list = None,
                          operation='issuance') -> list:
        """Every policy ``check_approval_required`` chooses from, by priority."""
        return PolicyEvaluationService._in_scope(
            operation, ca_id, template_id, cn, san_list, approval=True)

    @staticmethod
    def applicable_policies(ca_id: int, template_id: int = None,
                            cn: str = None, san_list: list = None,
                            operation='issuance') -> list:
        """Active policies governing *operation* whose scope covers this request (#335).

        Same CA / template / dns_pattern scoping as ``check_approval_required``
        but regardless of ``requires_approval``: a policy's Rules bind every
        request in its scope, not only the ones routed through approval.
        Ordered by priority (lower number first), the system policies first.
        """
        return with_system_policies(PolicyEvaluationService._in_scope(
            operation, ca_id, template_id, cn, san_list, approval=False), ca_id)

    @staticmethod
    def enforce_rules(policies: list, *, key_type=None, dns_name_count=None,
                      validity_days=None, validity_seconds=None, digest=None, context=None, notify=True,
                      ca_id=None, signer=None, signer_scheme=None, signer_storage=None,
                      signer_certification=None, not_after=None, not_before=None, tsa_signer=False,
                      pq_hybrid=False, notices=None):
        """Apply the Rules of *policies* to a request (#335).

        Returns ``(violations, validity_days, capped_by)``: the
        human-readable reasons the request must be refused
        (``allowed_key_types``, ``allowed_digests``, ``allowed_signature_schemes``,
        ``key_type_horizons``, ``key_type_issue_until``, ``require_hsm_ca_key``,
        ``hsm_certifications``, ``tsa_signer_key_types``, ``pq_standalone``, ``san_restrictions.max_dns_names``),
        the validity capped by the lowest ``max_validity_days`` or
        ``max_validity_seconds`` among the policies, and the name of the policy
        that set that cap, or ``None`` when nothing was shortened. The validity
        comes back in the unit it was given: *validity_seconds* (#477) wins over
        *validity_days*; a day count capped below one day is refused. Parameters left ``None`` are not
        checked. The system policies (FIPS mode, and the compliance profile of
        *ca_id* when given) apply whatever the list.
        Key types compare in the template label form (RSA-2048,
        EC-P256), whatever spelling the request used; *digest* is the hash the
        signature is computed with (None for Ed25519, Ed448 and ML-DSA signers).

        *signer* (a CA row or its loaded signing key) gives the signature scheme
        and key storage the rules read; *signer_scheme* and *signer_storage*
        say them when no signer exists yet (*signer_certification*: the
        certification declared for its HSM). The end of the certificate is
        *not_after* (a date), else *not_before* (a datetime, default now) plus the
        capped validity. *tsa_signer*
        marks a TSA signing certificate. The ``advisories`` of each policy are
        appended to *notices* (a list) and never refuse anything.

        The caller names the capping policy in a notice: a validity silently
        shortened is the one outcome the requester cannot see. A policy whose
        rules refuse the request notifies its recipients (*context*: operation,
        subject, ca, requester) unless *notify* is False.
        """
        from services import compliance_signer

        if signer is not None:
            scheme, storage = compliance_signer.describe(signer)
            signer_scheme = signer_scheme or scheme
            signer_storage = signer_storage or storage
            signer_certification = signer_certification or compliance_signer.certification_of(signer)
        checked = with_system_policies(policies, ca_id)
        rules_of = [policy.get_rules() or {} for policy in checked]

        in_seconds = validity_seconds is not None
        effective = (int(validity_seconds) if in_seconds
                     else None if validity_days is None else int(validity_days) * _DAY)
        capped_by = None
        for policy, rules in zip(checked, rules_of):
            for key, unit in (('max_validity_days', _DAY), ('max_validity_seconds', 1)):
                cap = rules.get(key)
                if (effective is not None and isinstance(cap, int) and not isinstance(cap, bool)
                        and cap > 0 and effective > cap * unit):
                    effective, capped_by = cap * unit, policy.name
        effective_validity = effective if in_seconds else validity_days
        sub_day = None
        if not in_seconds and capped_by:
            effective_validity = effective // _DAY
            if effective_validity < 1:  # the day paths (CAs, TSA) never issue under a day
                effective_validity = validity_days
                from utils.validity import format_duration
                sub_day = (f'Policy "{capped_by}" caps validity at {format_duration(effective)}, '
                           f'shorter than the one day this certificate allows')

        today = utc_now().date()
        end = not_after
        if end is None and effective is not None:
            from utils.validity import bounded_end
            end = bounded_end(not_before or utc_now(), effective).date()
        req = {'key_type': key_type, 'digest': digest, 'signer_scheme': signer_scheme,
               'signer_storage': signer_storage, 'signer_certification': signer_certification,
               'not_after': end, 'today': today,
               'tsa_signer': tsa_signer, 'pq_hybrid': pq_hybrid}
        violations = [sub_day] if sub_day else []
        by_policy = {}
        for policy, rules in zip(checked, rules_of):
            before = len(violations)
            violations += _rule_messages(rules, policy.name, req, key_rule=getattr(policy, 'key_rule', None),
                                         key_rule_rsa=getattr(policy, 'key_rule_rsa', None))
            advisories = rules.get('advisories')
            if notices is not None and isinstance(advisories, dict):
                for text in _rule_messages(advisories, policy.name, req, advisory=True):
                    if text not in notices:
                        notices.append(text)

            count_refused = _dns_count_violation(rules, policy.name, dns_name_count)
            if count_refused:
                violations.append(count_refused)
            if len(violations) > before:
                by_policy[id(policy)] = violations[before:]
        if by_policy and notify:
            try:
                from services import policy_notifications
                policy_notifications.violation(checked, by_policy, context)
            except Exception as e:  # never turns a refusal into a 500
                logger.warning("Policy violation notification failed: %s", e)
        return violations, effective_validity, capped_by

    @staticmethod
    def dns_name_count_violations(policies: list, dns_name_count, ca_id=None):
        """The messages of enforce_rules that refuse *dns_name_count* alone."""
        return [msg for policy in with_system_policies(policies, ca_id)
                if (msg := _dns_count_violation(policy.get_rules() or {}, policy.name, dns_name_count))]

    @staticmethod
    def allowed_digests(policies: list):
        """Digests every policy with an ``allowed_digests`` rule accepts, weakest
        first; None when no policy restricts the digest."""
        allowed = None
        for policy in policies:
            names = _rule_digests(policy.get_rules() or {})
            if names:
                allowed = names if allowed is None else [d for d in allowed if d in names]
        return allowed

    @staticmethod
    def choose_digest(policies: list, default='sha256'):
        """The digest for a path whose hash nobody chose: *default* when the
        policies accept it, else the weakest they all accept that is at least as
        strong, else the strongest they accept. An explicit choice (template,
        ACME profile, CA form) is checked, never replaced."""
        default = normalize_digest(default) or 'sha256'
        allowed = PolicyEvaluationService.allowed_digests(policies)
        if not allowed or default in allowed:
            return default
        floor = POLICY_DIGESTS.index(default)
        stronger = [d for d in allowed if POLICY_DIGESTS.index(d) > floor]
        return stronger[0] if stronger else allowed[-1]

    @staticmethod
    def checked_signing_hash(policies: list, ca_key, digest=None, *, explicit=True,
                             key_type=None, context=None, validity_days=None, not_after=None,
                             tsa_signer=False, notices=None, ca_id=None, pq_hybrid=False, notify=True,
                             validity_seconds=None, capped=None):
        """``(hash for builder.sign(), violations)``. Without *digest*, the one
        matching the CA key; an implicit *digest* is a preference kept while the
        policies allow it, else the CA key's yields to them. The hash the key really
        signs with (HSM-bound, None for Ed25519, Ed448 and ML-DSA) is then checked
        with *key_type*, and *ca_key* (its scheme and storage) against the signature rules.
        *capped* (a dict) receives the capped ``validity`` and the ``policy`` that capped it."""
        from cryptography.hazmat.primitives import hashes
        from services.trust_store.constants import hash_algorithm
        from utils.issuance_defaults import digest_for_key
        from utils.signing_hash import signing_hash_for
        key_default = digest_for_key(ca_key)  # None: the key takes no digest
        requested = None
        if digest or key_default:
            name = str(digest or key_default).strip().lower()
            if not explicit:
                preferred = normalize_digest(digest)
                allowed = PolicyEvaluationService.allowed_digests(policies)
                name = (preferred if preferred and (not allowed or preferred in allowed)
                        else PolicyEvaluationService.choose_digest(policies, key_default))
            try:
                requested = hash_algorithm(name)
            except ValueError as e:
                return hashes.SHA256(), [str(e)]
        sign_hash = signing_hash_for(ca_key, requested)
        violations, validity, capped_by = PolicyEvaluationService.enforce_rules(
            policies, key_type=key_type,
            digest=sign_hash.name if sign_hash is not None else None, context=context,
            signer=ca_key, validity_days=validity_days, validity_seconds=validity_seconds,
            not_after=not_after, tsa_signer=tsa_signer, notices=notices, ca_id=ca_id,
            pq_hybrid=pq_hybrid, notify=notify)
        if capped is not None:
            capped.update(validity=validity, policy=capped_by)
        return sign_hash, violations

    @staticmethod
    def tsa_signer_violations(ca_id, public_key):
        """Why *public_key* may not sign timestamps for the CA *ca_id* (TSA signer
        rules of its policies alone), as a list of messages."""
        out = []
        for policy in PolicyEvaluationService.applicable_policies(ca_id):
            out += _tsa_messages(policy.get_rules() or {}, policy.name,
                                 key_label_for_public_key(public_key))
        return out

    @staticmethod
    def algorithm_violations(ca_id, template_id=None, *, cn=None, san_list=None,
                             public_key=None, key_type=None, digest=None):
        """Key-type and digest rules alone, for the protocol and internal paths
        (ACME, SCEP, EST, WSTEP, CA creation, TSA, OCSP responder)."""
        if public_key is not None:
            key_type = key_label_for_public_key(public_key)
        policies = PolicyEvaluationService.applicable_policies(ca_id, template_id, cn, san_list)
        violations, _, _ = PolicyEvaluationService.enforce_rules(
            policies, key_type=key_type, digest=digest)
        return violations

    @staticmethod
    def effective_algorithms(ca_id, template_id=None):
        """``(allowed_key_types, allowed_digests)`` every name in this scope must
        meet, each None when unrestricted. Policies narrowed by a DNS pattern
        bind only some names: without a name they do not match, and are left to
        the issuance-time check. A list of unknown labels only allows nothing."""
        return PolicyEvaluationService.algorithms_of(
            PolicyEvaluationService.applicable_policies(ca_id, template_id))

    @staticmethod
    def algorithms_of(policies):
        """``effective_algorithms`` for an explicit list of policies."""
        key_types = None
        for policy in policies:
            allowed = (policy.get_rules() or {}).get('allowed_key_types')
            if isinstance(allowed, list) and allowed:
                labels = _label_set(allowed)
                key_types = labels if key_types is None else key_types & labels
        if key_types is not None:
            key_types = sorted(key_types)
        return key_types, PolicyEvaluationService.allowed_digests(policies)

    @staticmethod
    def effective_signature_rules(ca_id, template_id=None):
        """What the policies in scope leave of the signature rules, for a form:
        ``allowed_signature_schemes`` (intersection, None when unrestricted),
        ``key_type_horizons`` and ``key_type_issue_until`` (earliest date per
        label, ISO strings), ``require_hsm_ca_key``, ``tsa_signer_key_types`` and
        ``pq_standalone`` (a post-quantum key only in a hybrid pair)."""
        return PolicyEvaluationService.signature_rules_of(
            PolicyEvaluationService.applicable_policies(ca_id, template_id))

    @staticmethod
    def signature_rules_of(policies):
        """``effective_signature_rules`` for an explicit list of policies."""
        schemes = None
        horizons, issue_until, tsa = {}, {}, None
        hsm = pq_paired_only = False
        certifications = None
        for policy in policies:
            rules = policy.get_rules() or {}
            pq_paired_only = pq_paired_only or rules.get('pq_standalone') is True
            allowed = rules.get('allowed_signature_schemes')
            if isinstance(allowed, list) and allowed:
                keep = [s for s in SIGNATURE_SCHEMES if s in allowed]
                schemes = keep if schemes is None else [s for s in schemes if s in keep]
            for target, key in ((horizons, 'key_type_horizons'), (issue_until, 'key_type_issue_until')):
                for label, day in _label_map(rules.get(key)).items():
                    if label not in target or day < target[label]:
                        target[label] = day
            hsm = hsm or rules.get('require_hsm_ca_key') is True
            if isinstance(rules.get('hsm_certifications'), dict) and rules['hsm_certifications']:
                accepted = _certification_map(rules['hsm_certifications'])
                certifications = accepted if certifications is None else {
                    code: _earlier(certifications[code], accepted[code])
                    for code in certifications.keys() & accepted.keys()}
            labels = _label_set(rules.get('tsa_signer_key_types'))
            if labels:
                tsa = labels if tsa is None else tsa & labels
        return {
            'allowed_signature_schemes': schemes,
            'key_type_horizons': {k: v.isoformat() for k, v in sorted(horizons.items())},
            'key_type_issue_until': {k: v.isoformat() for k, v in sorted(issue_until.items())},
            'require_hsm_ca_key': hsm,
            'hsm_certifications': ({k: v.isoformat() if v else None for k, v in sorted(certifications.items())}
                                   if certifications is not None else None),
            'tsa_signer_key_types': sorted(tsa) if tsa is not None else None,
            'pq_standalone': pq_paired_only,
        }

    @staticmethod
    def _matches_rules(policy: CertificatePolicy, cn=None, san_list: list = None) -> bool:
        """
        Check if the request matches this policy's rules.
        If the policy has narrowing rules (e.g. dns_pattern), one name of the request must match
        them: any common name (*cn*, one or a list) or SAN.
        If the policy has no narrowing rules, it matches everything in its scope.
        """
        dns_pattern = PolicyEvaluationService.dns_pattern_of(policy)
        if not dns_pattern:
            return True
        
        # Collect all names to check
        names = _cn_list(cn)
        if san_list:
            names.extend(san_list)
        
        if not names:
            return False
        
        return any(PolicyEvaluationService._dns_pattern_covers(dns_pattern, str(name)) for name in names)

    @staticmethod
    def dns_pattern_of(policy) -> str:
        """The name pattern that narrows *policy*, empty when nothing does."""
        rules = (policy.get_rules() if hasattr(policy, 'get_rules') else None) or {}
        return (rules.get('san_restrictions') or {}).get('dns_pattern') or ''

    @staticmethod
    def _dns_pattern_covers(pattern: str, name: str) -> bool:
        """Label match, case and root dot ignored (RFC 4343): ``*.x`` and ``.x`` cover
        the names under x, ``x`` covers x too; ``*.`` covers wildcard names only. A wildcard name
        stands for one label (RFC 9525 §6.3): covered as soon as it can be a covered name."""
        from utils.request_names import a_labels, visible_host_text
        if pattern.strip() in ('*.', '*'):
            return name.strip().startswith('*.')
        name = visible_host_text(name)
        if name.startswith('dns:'):
            name = name[4:].strip()
        name, base = a_labels(name), a_labels(pattern.strip().lower().rstrip('.'))
        subdomains_only = base.startswith(('*.', '.'))
        base = base[2:] if base.startswith('*.') else base.lstrip('.')
        if not base:
            return True
        if name.endswith('.' + base) or (not subdomains_only and name == base):
            return True
        # Every name under x ends with it: what is left for a wildcard to be is x itself
        label, _, parent = name.partition('.')
        own, _, above = base.partition('.')
        head, tail = label.partition('*')[0], label.rpartition('*')[2]
        return ('*' in label and not subdomains_only and bool(parent) and parent == above
                and own.startswith(head) and own.endswith(tail) and len(own) >= len(head) + len(tail))

    @staticmethod
    def create_approval_request(
        policy: CertificatePolicy,
        request_data: dict,
        requester_id: Optional[int],
        comment: str = None,
        request_type: str = 'certificate',
        title: str = None,
    ) -> ApprovalRequest:
        """
        Create an approval request for deferred certificate issuance.
        
        Args:
            policy: The policy that requires approval
            request_data: What the approval replays, its ``names`` included (stored as JSON)
            requester_id: ID of the requesting user
            comment: Optional requester comment
            title: What the default comment calls the request
            
        Returns:
            The created ApprovalRequest
        """
        from services import approval_names
        from services.approval_gate import request_scope_ca
        names, _, _ = approval_names.of_request(request_type, request_data)
        covered = approval_names.names_covered(policy, names)
        request_data = {**request_data, 'trigger_names': covered}
        if request_data.get('related_names'):
            request_data['related_trigger_names'] = approval_names.names_covered(policy, request_data['related_names'])
        if request_type != 'certificate':  # read from the very fields issued, never kept twice
            request_data['names'] = names
        ca = request_scope_ca(request_type, request_data)
        approval = ApprovalRequest(
            request_type=request_type,
            ca_id=ca.id if ca is not None else None,
            policy_id=policy.id,
            policy_name=policy.name,
            requester_id=requester_id,
            requester_username=(db.session.query(User.username).filter_by(id=requester_id).scalar()
                                if requester_id is not None else None),
            requester_comment=comment or (
                f"{title or _REQUEST_LABELS.get(request_type, 'Certificate') + ' request'}: "
                f"{approval_names.label(request_data.get('cn'), names, covered, 'unknown')}"),
            request_data=json.dumps(request_data),
            required_approvals=policy.min_approvers or 1,
            expires_at=utc_now() + APPROVAL_REQUEST_LIFETIME,
        )
        db.session.add(approval)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Failed to queue approval request: {_commit_err}", exc_info=True)
            raise
        
        logger.info(
            f"Approval request #{approval.id} created for CN={request_data.get('cn')} "
            f"by user #{requester_id}, policy={policy.name}"
        )
        from services.approval_gate import audit_entry
        from services.audit_service import AuditService
        AuditService.log_action(**audit_entry(
            approval, 'approval_requested', f'Waiting for {approval.required_approvals} approval(s), policy '
            f'{policy.name}', username=approval.naming()['requester_username'] or 'system'))
        try:
            # Read once the request is stored, before anyone hears of it
            from services import approval_terms
            approval_terms.keep(approval, approval_terms.rehearse(approval).terms)
            db.session.commit()
        except Exception as e:  # noqa: BLE001 - read again when an approver opens it
            db.session.rollback()
            logger.warning("Terms of approval request not kept: %s", e)
        try:
            from services import policy_notifications
            policy_notifications.approval_queued(policy, approval, request_data)
        except Exception as e:  # the request is queued whatever happens to the e-mail
            logger.warning("Approval notification failed: %s", e)
        
        return approval

    @staticmethod
    def get_request_data(approval: ApprovalRequest) -> Optional[dict]:
        """Get the stored certificate request data from an approval"""
        if not approval.request_data:
            return None
        try:
            return json.loads(approval.request_data)
        except Exception:
            return None
