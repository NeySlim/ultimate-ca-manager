"""
Certificate Policy Model - UCM Pro
Defines certificate policies and approval workflows for compliance.
"""
from datetime import datetime
from models import db
import json
import logging
import math
from utils.datetime_utils import utc_now, utc_isoformat, utc_iso_text

logger = logging.getLogger(__name__)

# Operations a policy can govern
OPERATIONS = ('issuance', 'renewal', 'revocation')


def legacy_operations(policy_type):
    """The operations a policy of the old single type governed (the backfill
    of migration 099, also applied to rows restored from older backups): a
    renewal or revocation type was never enforced."""
    if policy_type in (None, '', 'issuance'):
        return ['issuance']
    return []


def _scalar(value):
    """*value* when an interface can show it as such, a text on one line and without a hidden character, else None."""
    from services.approval_names import written
    if isinstance(value, str):
        return written(value)
    # A NaN or an Infinity an old request stored is no JSON
    return value if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)) else None


def _texts(value) -> list:
    from services.approval_names import written
    return [written(v) for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _extensions(value) -> list:
    """The custom extensions of a stored request (``utils.custom_extensions``), as an interface reads them."""
    return [{'oid': _scalar(e.get('oid')), 'critical': e.get('critical') is True, 'value': _scalar(e.get('value'))}
            for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def _certificates(value) -> list:
    """The certificates of a CA's key a stored revocation request names."""
    return [{k: _scalar(e.get(k)) for k in ('fingerprint_sha256', 'kind', 'serial_number', 'issuer', 'valid_to',
                                            'action')}
            for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def _earlier(value) -> list:
    """The certificates replaced by renewals a stored revocation request names."""
    return [{k: _scalar(e.get(k)) for k in ('serial_number', 'valid_to')}
            for e in value if isinstance(e, dict)] if isinstance(value, list) else []


def _listed(value) -> list:
    return value if isinstance(value, list) else [value] if value else []


def _template_name(template_id):
    from models.certificate_template import CertificateTemplate
    from utils.row_id import row_of
    template = row_of(CertificateTemplate, template_id)
    return template.name if template is not None else None


def _related(data):
    if not isinstance(data, dict) or not isinstance(data.get('related_names'), list):
        return None
    ca_id = data.get('related_ca_id')
    if data.get('related_ca_refid'):  # an id given again since names another CA
        from models import CA
        ca_id = db.session.query(CA.id).filter_by(refid=str(data['related_ca_refid'])).scalar()
    earlier = _earlier(data.get('related_previous_certificates'))
    return ca_id, {'names': _texts(data['related_names']),
                   'trigger_names': _texts(data.get('related_trigger_names')),
                   **({'previous_certificates': earlier} if earlier else {})}


class CertificatePolicy(db.Model):
    """
    Certificate Policy defines rules for certificate issuance.
    Enforces organizational compliance requirements.
    """
    __tablename__ = "certificate_policies"
    __table_args__ = {'sqlite_autoincrement': True}  # a deleted policy's id is never handed out again
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False, index=True)
    description = db.Column(db.Text)
    
    # Legacy single type, kept in step with ``operations`` for older clients
    policy_type = db.Column(db.String(50), default='issuance')
    # JSON list of the operations governed (OPERATIONS); NULL reads as the
    # legacy type did (see legacy_operations)
    operations = db.Column(db.Text)
    
    # Scope
    ca_id = db.Column(db.Integer, db.ForeignKey('certificate_authorities.id'), nullable=True)
    template_id = db.Column(db.Integer, db.ForeignKey('certificate_templates.id'), nullable=True)
    
    # Rules (JSON)
    # Example: {
    #   "max_validity_days": 397,
    #   "max_validity_seconds": 43200,   (#477: the lower of the two caps binds)
    #   "allowed_key_types": ["RSA-2048", "RSA-4096", "EC-P256"],
    #   "allowed_digests": ["sha256", "sha384"],
    #   "san_restrictions": {
    #     "max_dns_names": 50,
    #     "dns_pattern": "*.company.com"
    #   }
    # }
    rules = db.Column(db.Text, nullable=False, default='{}')
    
    # Approval Requirements
    requires_approval = db.Column(db.Boolean, default=False)
    approval_group_id = db.Column(db.Integer, db.ForeignKey('groups.id'), nullable=True)
    min_approvers = db.Column(db.Integer, default=1)
    # An ACME order renewing a certificate near its end is not held (#514): services/acme/renewal_exemption.py
    acme_renewal_without_approval = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    
    # Notifications
    notify_on_violation = db.Column(db.Boolean, default=True)
    notification_emails = db.Column(db.Text)  # JSON array
    
    # Status
    is_active = db.Column(db.Boolean, default=True)
    priority = db.Column(db.Integer, default=100)  # Lower = higher priority
    
    # Metadata
    created_at = db.Column(db.DateTime, default=utc_now)
    created_by = db.Column(db.String(80))
    updated_at = db.Column(db.DateTime, onupdate=utc_now)
    
    # Relationships
    ca = db.relationship('CA', backref='policies', lazy='joined')
    approval_group = db.relationship('Group', backref='approval_policies')
    
    def get_rules(self):
        """Parse rules JSON"""
        try:
            return json.loads(self.rules) if self.rules else {}
        except Exception:
            return {}
    
    def set_rules(self, rules_dict):
        """Set rules from dict"""
        self.rules = json.dumps(rules_dict)

    def get_operations(self):
        if self.operations is None:
            return legacy_operations(self.policy_type)
        try:
            ops = json.loads(self.operations)
        except (TypeError, ValueError):
            ops = None
        # A column that does not read governs everything rather than nothing
        return [op for op in OPERATIONS if not isinstance(ops, list) or op in ops]

    def set_operations(self, operations):
        ops = [op for op in OPERATIONS if op in operations]
        self.operations = json.dumps(ops)
        self.policy_type = ops[0] if ops else self.policy_type

    def applies_to(self, operation):
        return operation in self.get_operations()
    
    def to_dict(self, pool=None):
        """*pool*: an ``approver_pool()`` already read, for a list."""
        data = {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'policy_type': self.policy_type,
            'operations': self.get_operations(),
            'ca_id': self.ca_id,
            'ca_name': self.ca.common_name if self.ca else None,
            'template_id': self.template_id,
            'rules': self.get_rules(),
            'requires_approval': self.requires_approval,
            'approval_group_id': self.approval_group_id,
            'approval_group_name': self.approval_group.name if self.approval_group else None,
            'min_approvers': self.min_approvers,
            'acme_renewal_without_approval': bool(self.acme_renewal_without_approval),
            'notify_on_violation': self.notify_on_violation,
            'notification_emails': json.loads(self.notification_emails) if self.notification_emails else [],
            'is_active': self.is_active,
            'priority': self.priority,
            'created_at': utc_isoformat(self.created_at),
            'created_by': self.created_by,
        }
        if self.requires_approval:
            # Below min_approvers, no request of this policy can ever be approved
            from services.policy_notifications import eligible_approvers
            data['eligible_approvers'] = eligible_approvers(self.ca_id, self.approval_group_id, pool)
        return data


# Told of the second certificate of a pair to who may not read it
RELATED_REFUSED = 'The second certificate of the pair cannot be issued'


class ApprovalRequest(db.Model):
    """
    Tracks certificate approval requests for workflow compliance.
    """
    __tablename__ = "approval_requests"
    __table_args__ = (
        # The pending requests of a type are looked up on every direct
        # signing, renewal, revocation and deletion (migration 084)
        db.Index('ix_approval_requests_status_type', 'status', 'request_type'),
        {'sqlite_autoincrement': True},
    )

    id = db.Column(db.Integer, primary_key=True)
    # certificate, csr, renewal, revocation, ca_revocation, cross_revocation; the enrolment
    # protocols' acme_order, est_enroll, scep_request, wstep_request (services/protocol_approval.py)
    request_type = db.Column(db.String(50), nullable=False)
    
    # What needs approval (certificate ID, which can be a CSR or issued cert)
    certificate_id = db.Column(db.Integer, db.ForeignKey('certificates.id'), nullable=True)
    
    # Stored request data for deferred issuance (JSON)
    request_data = db.Column(db.Text)
    # The CA stored_ca reads from request_data, kept for filtering by CA scope (step 184)
    ca_id = db.Column(db.Integer, nullable=True, index=True)
    
    # Policy that triggered this
    policy_id = db.Column(db.Integer, db.ForeignKey('certificate_policies.id'), nullable=True)
    
    # Requester
    # None for a request the renewal scheduler queued (migration 099)
    requester_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    requester_comment = db.Column(db.Text)
    
    # Status
    status = db.Column(db.String(20), default='pending')  # pending, approved, rejected, expired, cancelled
    
    # Approvals received (JSON array)
    # Example: [{"user_id": 1, "username": "admin", "action": "approve", "comment": "OK", "timestamp": "..."}]
    approvals = db.Column(db.Text, default='[]')
    required_approvals = db.Column(db.Integer, default=1)
    
    # Timing
    created_at = db.Column(db.DateTime, default=utc_now)
    expires_at = db.Column(db.DateTime)  # Auto-reject after this
    resolved_at = db.Column(db.DateTime)

    # The names of the day: a decided request outlives its account and its policy (step 217)
    requester_username = db.Column(db.String(80))
    policy_name = db.Column(db.String(100))

    # Relationships
    policy = db.relationship('CertificatePolicy', backref='requests')
    requester = db.relationship('User', backref='approval_requests')
    
    def get_approvals(self):
        try:
            return json.loads(self.approvals) if self.approvals else []
        except Exception:
            return []
    
    @staticmethod
    def counts(vote, digest=None):
        """Whether *vote* is an approval that counts for the terms *digest*, among ``votes_now()``."""
        return vote.get('action') == 'approve' and not vote.get('void') and not ApprovalRequest.outdated(vote, digest)

    def votes_now(self) -> list:
        """The votes; while the request is pending, each that no longer counts says why (``void``)."""
        from services.approval_votes import votes_now
        return votes_now(self)

    @staticmethod
    def outdated(vote, digest=None):
        """Whether *vote* approved other terms than *digest*: it does not count for them."""
        if vote.get('action') != 'approve':
            return False
        return bool(vote.get('outdated')) or (digest is not None and 'terms' in vote and vote['terms'] != digest)

    def add_approval(self, user_id, username, action, comment=None, terms=None):
        """Add an approval/rejection. *terms*: the digest of what was approved; the approvals given to
        others no longer count, and may be given again. Nor do those whose author may no longer vote."""
        approvals = [{**v, 'outdated': True} if self.outdated(v, terms) else v for v in self.votes_now()]
        approvals.append({
            'terms': terms,
            'user_id': user_id,
            'username': username,
            'action': action,  # 'approve' or 'reject'
            'comment': comment,
            'timestamp': utc_isoformat(utc_now())
        })
        self.approvals = json.dumps(approvals)
        
        # Check if enough approvals
        approve_count = sum(1 for a in approvals if self.counts(a))
        reject_count = sum(1 for a in approvals if a['action'] == 'reject')
        
        if approve_count >= self.required_approvals:
            self.status = 'approved'
            self.resolved_at = utc_now()
        elif reject_count > 0:  # Any rejection stops the request
            self.status = 'rejected'
            self.resolved_at = utc_now()
    
    def naming(self):
        """What names the request (its object and who asked), in the shape of ``to_dict``."""
        from services import approval_names
        stored = self._stored()
        try:
            label = approval_names.of_request(self.request_type, stored)[2]
        except Exception as e:  # noqa: BLE001 - named by what it holds; unreadable() keeps it from being approved
            logger.warning('Names of approval request %s not read: %s', self.id, e)
            label = approval_names.told_names(self.request_type, stored)[1]
        stored = approval_names.shown_fields(self.request_type, stored)
        return {
            'id': self.id, 'request_type': self.request_type,
            'requester_username': self.requester_name() or stored.get('requested_by') or None,
            'request_summary': {'cn': _scalar(stored.get('cn')), 'label': label,
                                'reason_only': stored.get('reason_only') is True, 'trigger': _scalar(stored.get('trigger'))},
            'created_at': utc_isoformat(self.created_at),
        }

    def requester_name(self):
        """The account that asked, by the name it had then; None for a client or the scheduler."""
        return self.requester_username or (self.requester.username if self.requester else None)

    def _stored(self):
        """The stored request, None when it is not a JSON object."""
        try:
            stored = json.loads(self.request_data or '{}')
        except ValueError:
            return None
        return stored if isinstance(stored, dict) else None

    @staticmethod
    def templates_named(requests) -> list:
        """The templates *requests* name, read in one query: a list held by the caller keeps them in the session."""
        from models.certificate_template import CertificateTemplate
        from utils.row_id import row_id
        ids = {row_id((r._stored() or {}).get('template_id')) for r in requests} - {None}
        return CertificateTemplate.query.filter(CertificateTemplate.id.in_(ids)).all() if ids else []

    def _terms_told(self, outcome, related, alone) -> dict:
        """``terms`` of the certificate: those issued now while pending, else those of the decision.
        ``terms_error``: why they cannot be told; ``terms_changed``: what differs from the request made."""
        from services import approval_terms
        asked = approval_terms.stored(self)
        told = {'terms': asked, 'terms_error': None, 'terms_changed': []}
        if self.status != 'pending':
            told['terms'] = asked or (approval_terms.of_issued(self) if alone else None)  # decided before the terms were kept
        elif outcome is not None and (outcome.terms or outcome.error):
            told.update(terms=outcome.terms, terms_error=outcome.error if related or not outcome.of_related else RELATED_REFUSED,
                        terms_changed=approval_terms.changes(asked, outcome.terms))
        return told

    def _summary(self) -> dict:
        """``request_summary``, always with ``names`` and ``label``: these alone, and ``unreadable``, when the rest fails."""
        from services import approval_names
        stored = self._stored()
        try:
            if stored is None:
                raise ValueError('it is not a JSON object')
            return {**self._summary_of(stored), 'unreadable': False}
        except Exception as e:  # noqa: BLE001 - told to the approvers, and never approved
            logger.error('Approval request %s cannot be read: %s', self.id, e, exc_info=True)
            names, label = approval_names.told_names(self.request_type, stored)
            return {'cn': _scalar((stored or {}).get('cn')), 'names': names, 'trigger_names': [], 'label': label,
                    'unreadable': True}

    def unreadable(self) -> bool:
        """Whether an approver cannot read what the stored request asks for."""
        return bool(self.request_data) and self._summary()['unreadable']

    def related_names(self):
        """``(ca_id, {'names', 'trigger_names'})`` of the second certificate ``to_dict`` tells without its names, or None."""
        return _related(self._stored())

    def to_dict(self, outcome=None, related=False, alone=False):
        """*alone*: a request read by itself, with *outcome*, what approving would issue now
        (``services.approval_terms``), or the certificate a request decided without its terms issued.
        *related*: its reader may read the second certificate too, whose terms are left out otherwise."""
        result = {
            'id': self.id,
            'request_type': self.request_type,
            'certificate_id': self.certificate_id,
            'policy_id': self.policy_id,
            'policy_name': self.policy_name or (self.policy.name if self.policy else None),
            'requester_id': self.requester_id,
            'requester_username': self.requester_name(),
            'requester_comment': self.requester_comment,
            'status': self.status,
            # A vote stored before its 'Z' was written is UTC all the same
            'approvals': [{**v, 'timestamp': utc_iso_text(v['timestamp'])} if isinstance(v, dict) and v.get('timestamp')
                          else v for v in self.votes_now()],
            'required_approvals': self.required_approvals,
            'created_at': utc_isoformat(self.created_at),
            'expires_at': utc_isoformat(self.expires_at),
            'resolved_at': utc_isoformat(self.resolved_at),
        }
        if outcome is not None and outcome.digest:  # an approval of other terms than those of now no longer counts
            result['approvals'] = [{**v, 'outdated': True} if self.outdated(v, outcome.digest) else v
                                   for v in result['approvals']]
        # Include certificate request summary if available
        if self.request_data:
            summary = self._summary()
            result['request_summary'] = {**summary, **self._terms_told(outcome, related, alone)}
            if not related and result['request_summary']['terms']:
                result['request_summary']['terms'] = {
                    k: v for k, v in result['request_summary']['terms'].items() if k != 'related'}
            decided = result['request_summary']['terms'] if self.status != 'pending' else None
            if decided and not summary['unreadable']:  # never the names or the template of the day
                result['request_summary'].update(names=decided['names'], template_name=decided.get(
                    'template_name', summary['template_name']))
            # {serial_number, name} of the certificate it issued, renewed or revoked, once deleted
            result['deleted_certificate'] = (self._stored() or {}).get('deleted_certificate')
            asked_by = (self._stored() or {}).get('requested_by')
            if self.requester_name() is None and self.request_type != 'certificate' and asked_by:
                result['requester_username'] = asked_by
        return result

    def _summary_of(self, stored) -> dict:
        from services import approval_names
        rd = approval_names.shown_fields(self.request_type, stored)
        names, brought, label = approval_names.of_request(self.request_type, stored)
        # Without expiry (#497): the approver reads that, not the probe duration stored
        no_expiry = rd.get('no_expiry') is True
        return {
            'cn': _scalar(rd.get('cn')),
            # Every name asked for, "TYPE:value", CNs first; those the policy covers; its short name
            'names': names,
            'trigger_names': brought,
            'label': label,
            'ca_id': _scalar(rd.get('ca_id')),
            'cert_type': _scalar(rd.get('cert_type')),
            'no_expiry': no_expiry,
            'validity_days': None if no_expiry else _scalar(rd.get('validity_days')),
            # The exact duration asked when not whole days (#477), else None
            'validity_seconds': None if no_expiry else _scalar(rd.get('validity_seconds')),
            'csr_id': _scalar(rd.get('csr_id')),
            'certificate_id': _scalar(rd.get('certificate_id')),
            'extra_ekus': _texts(rd.get('extra_ekus')),
            # The key usage the approval will grant, as requested (#474)
            'key_usage': _texts(rd.get('key_usage')),
            # Names the requester added to a CSR's own (#389)
            'extra_san': _texts([v for vs in rd['extra_san'].values() for v in vs or []])
            if isinstance(rd.get('extra_san'), dict) else [],
            # Revocations: what is revoked, why, from when
            'serial_number': _scalar(rd.get('serial_number')),
            'target_ca_id': _scalar(rd.get('target_ca_id')),
            # A CA to create or to cross-sign: its name here, and where the key it certifies is
            'description': _scalar(rd.get('description')),
            'key_origin': _scalar(rd.get('key_origin')),
            'hsm': {k: _scalar(rd['hsm'].get(k)) for k in ('provider', 'key')} if isinstance(rd.get('hsm'), dict) else None,
            'reason': _scalar(rd.get('reason')),
            # A reason for a CA or cross-certificate already revoked, nothing revoked anew
            'reason_only': rd.get('reason_only') is True,
            'invalidity_at': _scalar(rd.get('invalidity_at')),
            # A CA revocation: the other certificates of its key revoked with it, those left valid
            'others_only': rd.get('others_only') is True,
            'other_certificates': _certificates(rd.get('other_certificates')),
            'certificates_left': _certificates(rd.get('certificates_left')),
            # A certificate revocation: the earlier certificates of its renewals revoked with it
            'previous_certificates': _earlier(rd.get('previous_certificates')),
            'trigger': _scalar(rd.get('trigger')),
            # Enrolment protocols: who asked, through which protocol, with which CSR
            'protocol': _scalar(rd.get('protocol')),
            'identity': _scalar(rd.get('identity')),
            'operation': _scalar(rd.get('operation')),
            'csr': rd['csr'] if isinstance(rd.get('csr'), str) else None,
            # Attested device: every name of the certificate; the CSR gives its key alone (#515)
            'posed_names': _texts(rd.get('posed_names')),
            # ACME: the names auto-approved, whose control no challenge proved
            'unproven_names': _texts(rd.get('unproven_names')),
            # What else the certificate would be: the template, the key named, the organisation of the subject
            'template_id': _scalar(rd.get('template_id')),
            'template_name': _template_name(rd.get('template_id')),
            'key_type': _scalar(approval_names.requested_key(rd)) if self.request_type == 'certificate' else None,
            'organization': _texts(_listed(rd.get('organization'))),
            'organizational_unit': _texts(_listed(rd.get('organizational_unit'))),
            'custom_extensions': _extensions(rd.get('custom_extensions')),
            'ocsp_must_staple': rd.get('ocsp_must_staple') is True,
            'override_unique_subject': rd.get('override_unique_subject') is True,
            # A second certificate of another CA, renewed or revoked with the first: named by the
            # route to those who may read it (``related_names``), told to the others
            'related_certificate': {'names': None, 'trigger_names': []} if _related(rd) else None,
        }
