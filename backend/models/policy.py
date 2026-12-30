"""
Certificate Policy Model - UCM Pro
Defines certificate policies and approval workflows for compliance.
"""
from datetime import datetime
from models import db
import json
import math
import logging
from utils.datetime_utils import utc_now, utc_isoformat

logger = logging.getLogger(__name__)

# Operations a policy can govern
OPERATIONS = ('issuance', 'renewal', 'revocation')

# Names of the policies the journal of this process already named as unreadable
_told_unreadable = set()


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


class CertificatePolicy(db.Model):
    """
    Certificate Policy defines rules for certificate issuance.
    Enforces organizational compliance requirements.
    """
    __tablename__ = "certificate_policies"
    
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
        if not isinstance(ops, list):
            # A column that does not read governs everything rather than nothing
            if self.name not in _told_unreadable:
                _told_unreadable.add(self.name)
                logger.warning('Policy %s (id %s): its operations cannot be read, it governs %s until it is saved again',
                               _scalar(self.name), self.id, ', '.join(OPERATIONS))
            return list(OPERATIONS)
        return [op for op in OPERATIONS if op in ops]

    def set_operations(self, operations):
        ops = [op for op in OPERATIONS if op in operations]
        self.operations = json.dumps(ops)
        self.policy_type = ops[0] if ops else self.policy_type

    def applies_to(self, operation):
        return operation in self.get_operations()
    
    def to_dict(self):
        return {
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
            'notify_on_violation': self.notify_on_violation,
            'notification_emails': json.loads(self.notification_emails) if self.notification_emails else [],
            'is_active': self.is_active,
            'priority': self.priority,
            'created_at': utc_isoformat(self.created_at),
            'created_by': self.created_by,
        }


class ApprovalRequest(db.Model):
    """
    Tracks certificate approval requests for workflow compliance.
    """
    __tablename__ = "approval_requests"
    __table_args__ = (
        # The pending requests of a type are looked up on every direct
        # signing, renewal, revocation and deletion (migration 084)
        db.Index('ix_approval_requests_status_type', 'status', 'request_type'),
    )

    id = db.Column(db.Integer, primary_key=True)
    request_type = db.Column(db.String(50), nullable=False)  # certificate, csr, renewal, revocation, ca_revocation
    
    # What needs approval (certificate ID, which can be a CSR or issued cert)
    certificate_id = db.Column(db.Integer, db.ForeignKey('certificates.id'), nullable=True)
    
    # Stored request data for deferred issuance (JSON)
    request_data = db.Column(db.Text)
    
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
    
    # Relationships
    policy = db.relationship('CertificatePolicy', backref='requests')
    requester = db.relationship('User', backref='approval_requests')
    
    def get_approvals(self):
        try:
            return json.loads(self.approvals) if self.approvals else []
        except Exception:
            return []
    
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
            'timestamp': utc_now().isoformat()
        })
        self.approvals = json.dumps(approvals)
        
        # Check if enough approvals
        approve_count = sum(1 for a in approvals if a['action'] == 'approve' and not a.get('void') and not self.outdated(a))
        reject_count = sum(1 for a in approvals if a['action'] == 'reject')
        
        if approve_count >= self.required_approvals:
            self.status = 'approved'
            self.resolved_at = utc_now()
        elif reject_count > 0:  # Any rejection stops the request
            self.status = 'rejected'
            self.resolved_at = utc_now()
    
    def to_dict(self, outcome=None, alone=False):
        """*alone*: a request read by itself, with *outcome*, what approving would issue now
        (``services.approval_terms``), or the certificate a request decided without its terms issued."""
        result = {
            'id': self.id,
            'request_type': self.request_type,
            'certificate_id': self.certificate_id,
            'policy_id': self.policy_id,
            'policy_name': self.policy.name if self.policy else None,
            'requester_id': self.requester_id,
            'requester_username': self.requester.username if self.requester else None,
            'requester_comment': self.requester_comment,
            'status': self.status,
            'approvals': self.votes_now(),
            'required_approvals': self.required_approvals,
            'created_at': utc_isoformat(self.created_at),
            'expires_at': utc_isoformat(self.expires_at),
            'resolved_at': utc_isoformat(self.resolved_at),
        }
        # Include certificate request summary if available
        if self.request_data:
            summary = self._summary()
            told = self._terms_told(outcome, alone)
            if not summary['unreadable']:  # what the certificate will be, rather than what was asked
                from services.approval_terms import fields_of
                summary.update(fields_of(told['terms']))
            result['request_summary'] = {**summary, **told}
            if told['terms'] and self.status != 'pending' and not summary['unreadable']:
                # Decided: never the names or the template of the day
                result['request_summary'].update(names=told['terms']['names'], template_name=told['terms'].get(
                    'template_name', summary['template_name']))
            asked_by = (self._stored() or {}).get('requested_by')
            if self.requester is None and self.request_type != 'certificate' and asked_by:
                result['requester_username'] = asked_by
        return result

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

    def _terms_told(self, outcome, alone) -> dict:
        """``terms`` of the certificate: those issued now while pending, else those of the decision.
        ``terms_error``: why they cannot be told; ``terms_changed``: what differs from the request made."""
        from services import approval_terms
        asked = approval_terms.stored(self)
        told = {'terms': asked, 'terms_error': None, 'terms_changed': []}
        if self.status != 'pending':
            told['terms'] = asked or (approval_terms.of_issued(self) if alone else None)  # decided before the terms were kept
        elif outcome is not None and (outcome.terms or outcome.error):
            told.update(terms=outcome.terms, terms_error=outcome.error,
                        terms_changed=approval_terms.changes(asked, outcome.terms))
        return told

    def _summary(self) -> dict:
        """``request_summary``, always with ``names``: these alone, and ``unreadable``, when the rest fails."""
        from services import approval_names
        stored = self._stored()
        try:
            if stored is None:
                raise ValueError('it is not a JSON object')
            return {**self._summary_of(stored), 'unreadable': False}
        except Exception as e:  # noqa: BLE001 - told to the approvers, and never approved
            logger.error('Approval request %s cannot be read: %s', self.id, e, exc_info=True)
            names, label = approval_names.told_names(self.request_type, stored)
            return {'cn': _scalar((stored or {}).get('cn')), 'names': names, 'trigger_names': [],
                    'label': label, 'unreadable': True}

    def unreadable(self) -> bool:
        """Whether an approver cannot read what the stored request asks for."""
        return bool(self.request_data) and self._summary()['unreadable']

    def _summary_of(self, stored) -> dict:
        from services import approval_names
        from services.approval_terms import template_name
        rd = approval_names.shown_fields(self.request_type, stored)
        names, brought, label = approval_names.of_request(self.request_type, stored)
        issues = self.request_type in ('certificate', 'csr')
        asked = rd if issues else {}  # until its terms are known, what was asked
        custom = asked.get('custom_extensions')
        return {
            'cn': _scalar(rd.get('cn')),
            # Every name asked for, "TYPE:value", CNs first; those the policy covers; its short name
            'names': names,
            'trigger_names': brought,
            'label': label,
            'ca_id': _scalar(rd.get('ca_id')),
            'cert_type': _scalar(rd.get('cert_type')),
            'validity_days': _scalar(rd.get('validity_days')),
            'csr_id': _scalar(rd.get('csr_id')),
            'certificate_id': _scalar(rd.get('certificate_id')),
            'extra_ekus': _texts(rd.get('extra_ekus')),
            # Names the requester added to a CSR's own (#389)
            'extra_san': _texts([v for vs in rd['extra_san'].values() for v in vs or []])
            if isinstance(rd.get('extra_san'), dict) else [],
            # Revocations: what is revoked, why, from when
            'serial_number': _scalar(rd.get('serial_number')),
            'target_ca_id': _scalar(rd.get('target_ca_id')),
            'reason': _scalar(rd.get('reason')),
            'invalidity_at': _scalar(rd.get('invalidity_at')),
            'trigger': _scalar(rd.get('trigger')),
            # What else will be issued, as asked; ``fields_of`` its terms once they are read
            'template_id': _scalar(asked.get('template_id') or None),
            'template_name': _scalar(template_name(asked.get('template_id'))),
            'key_type': _scalar(asked.get('key_type') or asked.get('keyType')),
            'organization': _texts([asked['organization']] if asked.get('organization') else []),
            'organizational_unit': _texts([asked['organizational_unit']] if asked.get('organizational_unit') else []),
            'subject_attributes': [],
            'custom_extensions': [
                {'oid': _scalar(e.get('oid')), 'critical': e.get('critical') is True, 'value': _scalar(e.get('value'))}
                for e in (custom if isinstance(custom, list) else []) if isinstance(e, dict)],
            'ocsp_must_staple': bool(asked.get('ocsp_must_staple')),
        }
