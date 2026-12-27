"""
Certificate Template Service
Manages certificate templates for pre-configured certificate profiles
"""
import json
import uuid
from typing import Dict, List, Optional, Any
from datetime import datetime

from models import db, CertificateTemplate, CA, CATemplatePin
from utils.datetime_utils import utc_now
from utils import key_algorithms
from utils.issuance_defaults import BASELINE_ISSUE_KEY, default_issue_key_type
from utils.validity import SECONDS_PER_DAY, stored_validity
import logging

logger = logging.getLogger(__name__)

# Key types a template may ask for: those issuance generates (TrustStore id), no Edwards key.
TEMPLATE_KEY_TYPES = tuple(a.label for a in key_algorithms.algorithms() if a.trust_store_id)


def template_key_type_label(value) -> Optional[str]:
    """Canonical label ('EC-P384') for any registered spelling of a template
    key type ('ec:p384', 'EC P-384'), None when a template cannot use it."""
    label = key_algorithms.normalize_label(value)
    return label if label in TEMPLATE_KEY_TYPES else None


def _required_template_key_type(value) -> str:
    label = template_key_type_label(value)
    if label is None:
        raise ValueError(f"Unsupported key_type: {value}")
    return label


class TemplateService:
    """Service for Certificate Template operations"""
    
    # System template definitions
    SYSTEM_TEMPLATES = [
        {
            "name": "Web Server (TLS/SSL)",
            "description": "SSL/TLS certificate for web servers (HTTPS). Compatible with Apache, Nginx, IIS. Validity: 397 days (Apple/Chrome limit).",
            "template_type": "web_server",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 397,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{hostname}",
                "O": "",
                "OU": "IT",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature", "keyEncipherment"],
                "extended_key_usage": ["serverAuth"],
                "basic_constraints": {"ca": False},
                "san_types": ["dns", "ip"]
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        },
        {
            "name": "Email Certificate (S/MIME)",
            "description": "S/MIME certificate for email encryption and digital signatures. Compatible with Outlook, Thunderbird, Apple Mail.",
            "template_type": "email",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 397,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{email}",
                "O": "",
                "OU": "Users",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature", "keyEncipherment", "dataEncipherment"],
                "extended_key_usage": ["emailProtection"],
                "basic_constraints": {"ca": False},
                "san_types": ["email"]
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        },
        {
            "name": "VPN Server",
            "description": "VPN server certificate for OpenVPN, IPsec, WireGuard. Includes serverAuth and ipsecEndSystem extended key usage.",
            "template_type": "vpn_server",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 825,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{hostname}",
                "O": "",
                "OU": "VPN",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature", "keyEncipherment"],
                "extended_key_usage": ["serverAuth", "ipsecEndSystem"],
                "basic_constraints": {"ca": False},
                "san_types": ["dns", "ip"]
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        },
        {
            "name": "VPN Client",
            "description": "VPN client certificate for user authentication. Compatible with OpenVPN, IPsec clients.",
            "template_type": "vpn_client",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 397,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{username}",
                "O": "",
                "OU": "VPN Users",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature", "keyEncipherment"],
                "extended_key_usage": ["clientAuth", "ipsecUser"],
                "basic_constraints": {"ca": False},
                "san_types": ["dns", "email", "upn"]
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        },
        {
            "name": "Code Signing",
            "description": "Code signing certificate for software developers. Sign executables, scripts, packages. Validity: 3 years max.",
            "template_type": "code_signing",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 1095,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{username}",
                "O": "",
                "OU": "Development",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature"],
                "extended_key_usage": ["codeSigning"],
                "basic_constraints": {"ca": False},
                "san_types": []
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        },
        {
            "name": "OCSP Signing",
            "description": "Delegated OCSP responder signing certificate (RFC 6960). Short validity recommended; issue from the CA whose responses it signs.",
            "template_type": "ocsp_signing",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 90,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{hostname}",
                "O": "",
                "OU": "PKI",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature"],
                "extended_key_usage": ["OCSPSigning"],
                "basic_constraints": {"ca": False},
                "san_types": []
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        },
        {
            "name": "Client Authentication",
            "description": "Client authentication certificate for user/device authentication. Compatible with 802.1X, RADIUS, mTLS.",
            "template_type": "client_auth",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 397,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{username}",
                "O": "",
                "OU": "Users",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature", "keyEncipherment"],
                "extended_key_usage": ["clientAuth"],
                "basic_constraints": {"ca": False},
                "san_types": ["dns", "email", "upn"]
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        },
        {
            "name": "Smartcard Logon",
            "description": "Windows smartcard / PKINIT logon certificate for Active Directory. Pairs clientAuth with the Microsoft Smartcard Logon EKU and carries the user's UPN as an otherName SAN.",
            "template_type": "smartcard_logon",
            "key_type": BASELINE_ISSUE_KEY,
            "validity_days": 397,
            "digest": "sha256",
            "dn_template": json.dumps({
                "CN": "{username}",
                "O": "",
                "OU": "Users",
                "C": "",
                "ST": "",
                "L": ""
            }),
            "extensions_template": json.dumps({
                "key_usage": ["digitalSignature", "keyEncipherment"],
                "extended_key_usage": ["clientAuth", "msSmartcardLogin"],
                "basic_constraints": {"ca": False},
                "san_types": ["upn", "email"]
            }),
            "is_system": True,
            "is_active": True,
            "enforce_san_types": False
        }
    ]
    
    @staticmethod
    def get_all_templates(active_only: bool = True) -> List[CertificateTemplate]:
        """
        Get all certificate templates
        
        Args:
            active_only: Only return active templates
            
        Returns:
            List of CertificateTemplate objects
        """
        query = CertificateTemplate.query
        if active_only:
            query = query.filter_by(is_active=True)
        return query.order_by(CertificateTemplate.is_system.desc(), CertificateTemplate.name).all()
    
    @staticmethod
    def get_template(template_id: int) -> Optional[CertificateTemplate]:
        """
        Get a template by ID
        
        Args:
            template_id: Template ID
            
        Returns:
            CertificateTemplate object or None
        """
        return db.session.get(CertificateTemplate, template_id)
    
    @staticmethod
    def get_template_by_name(name: str) -> Optional[CertificateTemplate]:
        """
        Get a template by name
        
        Args:
            name: Template name
            
        Returns:
            CertificateTemplate object or None
        """
        return CertificateTemplate.query.filter_by(name=name).first()
    
    @staticmethod
    def create_template(data: Dict[str, Any], username: str) -> CertificateTemplate:
        """
        Create a new custom template
        
        Args:
            data: Template data
            username: Creator username
            
        Returns:
            Created CertificateTemplate
        """
        template = CertificateTemplate(
            name=data['name'],
            description=data.get('description', ''),
            template_type=data.get('template_type', 'custom'),
            key_type=_required_template_key_type(data.get('key_type') or default_issue_key_type()),
            validity_days=data.get('validity_days', 397),
            digest=data.get('digest', 'sha256'),
            dn_template=json.dumps(data.get('dn_template', {})),
            extensions_template=json.dumps(data.get('extensions_template', {})),
            is_system=False,  # Custom templates are never system
            is_active=True,
            enforce_san_types=bool(data.get('enforce_san_types', True)),
            created_by=username,
            created_at=utc_now()
        )
        
        db.session.add(template)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/template_service.py:238: {_commit_err}", exc_info=True)
            raise

        from services.webhook_service import emit_template_created
        emit_template_created(template.to_dict())

        return template

    @staticmethod
    def update_template(template_id: int, data: Dict[str, Any], username: str) -> CertificateTemplate:
        """
        Update an existing template (custom only)
        
        Args:
            template_id: Template ID
            data: Updated data
            username: Editor username
            
        Returns:
            Updated CertificateTemplate
            
        Raises:
            ValueError: If template is system template
        """
        template = db.session.get(CertificateTemplate, template_id)
        if not template:
            raise ValueError("Template not found")
        
        if template.is_system:
            raise ValueError("Cannot modify system templates")
        key_type = _required_template_key_type(data['key_type']) if data.get('key_type') else None

        # Update fields
        if 'name' in data:
            template.name = data['name']
        if 'description' in data:
            template.description = data['description']
        if 'template_type' in data:
            template.template_type = data['template_type']
        if key_type:
            template.key_type = key_type
        if 'validity_days' in data:
            template.validity_days = data['validity_days']
        if 'digest' in data:
            template.digest = data['digest']
        if 'dn_template' in data:
            template.dn_template = json.dumps(data['dn_template'])
        if 'extensions_template' in data:
            template.extensions_template = json.dumps(data['extensions_template'])
        if 'is_active' in data:
            template.is_active = data['is_active']
        if 'enforce_san_types' in data:
            template.enforce_san_types = bool(data['enforce_san_types'])
        
        template.updated_by = username
        template.updated_at = utc_now()
        
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/template_service.py:288: {_commit_err}", exc_info=True)
            raise

        from services.webhook_service import emit_template_updated
        emit_template_updated(template.to_dict())

        return template

    @staticmethod
    def delete_template(template_id: int) -> bool:
        """
        Delete a template (custom only)
        
        Args:
            template_id: Template ID
            
        Returns:
            True if deleted
            
        Raises:
            ValueError: If template is system template or in use
        """
        template = db.session.get(CertificateTemplate, template_id)
        if not template:
            raise ValueError("Template not found")
        
        if template.is_system:
            raise ValueError("Cannot delete system templates")
        
        # Check if template is in use
        from models import Certificate
        in_use = Certificate.query.filter_by(template_id=template_id).count()
        if in_use > 0:
            raise ValueError(f"Cannot delete template: {in_use} certificate(s) using this template")
        
        db.session.delete(template)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/template_service.py:320: {_commit_err}", exc_info=True)
            raise
        
        return True
    
    @staticmethod
    def render_template(template_id: int, variables: Dict[str, str]) -> Dict[str, Any]:
        """
        Render a template with provided variables
        
        Args:
            template_id: Template ID
            variables: Variables to substitute (e.g. {"hostname": "www.example.com"})
            
        Returns:
            Dict with rendered dn, extensions, and other template data
        """
        template = db.session.get(CertificateTemplate, template_id)
        if not template:
            raise ValueError("Template not found")
        
        # Parse JSON
        dn_template = json.loads(template.dn_template) if template.dn_template else {}
        extensions = json.loads(template.extensions_template) if template.extensions_template else {}
        
        # Render DN fields with variables
        rendered_dn = {}
        for key, value in dn_template.items():
            if isinstance(value, str):
                # Replace {variable} placeholders
                for var_name, var_value in variables.items():
                    value = value.replace(f"{{{var_name}}}", var_value)
            rendered_dn[key] = value
        
        return {
            "name": template.name,
            "template_type": template.template_type,
            "key_type": template.key_type,
            "validity_days": template.validity_days,
            "validity_seconds": stored_validity(template),
            "digest": template.digest,
            "dn": rendered_dn,
            "extensions": extensions
        }
    
    @staticmethod
    def pin_template_to_ca(ca_id: int, template_id: int, username: str) -> CATemplatePin:
        """
        Pin a template to a specific CA
        
        Args:
            ca_id: CA ID
            template_id: Template ID
            username: User creating the pin
            
        Returns:
            Created CATemplatePin object
            
        Raises:
            ValueError: If CA or template not found, or already pinned
        """
        # Verify CA exists
        ca = db.session.get(CA, ca_id)
        if not ca:
            raise ValueError(f"CA with id {ca_id} not found")
        
        # Verify template exists
        template = db.session.get(CertificateTemplate, template_id)
        if not template:
            raise ValueError(f"Template with id {template_id} not found")
        # A disabled pin offers nothing, and as the CA's only pin narrows it to nothing
        if not template.is_active:
            raise ValueError(f"Template '{template.name}' is disabled")
        
        # Check if already pinned
        existing = CATemplatePin.query.filter_by(ca_id=ca_id, template_id=template_id).first()
        if existing:
            raise ValueError(f"Template {template_id} is already pinned to CA {ca_id}")
        
        # Create pin
        pin = CATemplatePin(
            ca_id=ca_id,
            template_id=template_id,
            created_by=username,
            created_at=utc_now()
        )
        
        db.session.add(pin)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in pin_template_to_ca: {_commit_err}", exc_info=True)
            raise
        
        logger.info(f"Pinned template {template_id} to CA {ca_id} by {username}")
        return pin
    
    @staticmethod
    def unpin_template_from_ca(ca_id: int, template_id: int) -> bool:
        """
        Unpin a template from a CA
        
        Args:
            ca_id: CA ID
            template_id: Template ID
            
        Returns:
            True if unpinned, False if pin didn't exist
        """
        pin = CATemplatePin.query.filter_by(ca_id=ca_id, template_id=template_id).first()
        if not pin:
            return False
        
        db.session.delete(pin)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in unpin_template_from_ca: {_commit_err}", exc_info=True)
            raise
        
        logger.info(f"Unpinned template {template_id} from CA {ca_id}")
        return True
    
    @staticmethod
    def get_pinned_templates_for_ca(ca_id: int, active_only: bool = True) -> List[CertificateTemplate]:
        """
        Get all templates pinned to a specific CA
        
        Args:
            ca_id: CA ID
            active_only: Only return active templates
            
        Returns:
            List of CertificateTemplate objects
        """
        query = db.session.query(CertificateTemplate).join(
            CATemplatePin,
            CertificateTemplate.id == CATemplatePin.template_id
        ).filter(CATemplatePin.ca_id == ca_id)
        
        if active_only:
            query = query.filter(CertificateTemplate.is_active == True)
        
        return query.order_by(CertificateTemplate.name).all()
    
    @staticmethod
    def get_templates_with_pin_status(ca_id: int, active_only: bool = True) -> List[Dict[str, Any]]:
        """
        Get all templates with pin status for a specific CA
        
        Args:
            ca_id: CA ID
            active_only: Only return active templates
            
        Returns:
            List of dicts with template data and is_pinned flag
        """
        # Get all templates
        templates_query = CertificateTemplate.query
        if active_only:
            templates_query = templates_query.filter_by(is_active=True)
        
        templates = templates_query.order_by(
            CertificateTemplate.is_system.desc(),
            CertificateTemplate.name
        ).all()
        
        # Get pinned template IDs for this CA
        pinned_ids = set(
            pin.template_id for pin in CATemplatePin.query.filter_by(ca_id=ca_id).all()
        )
        
        # Build result with is_pinned flag
        result = []
        for template in templates:
            template_dict = template.to_dict()
            template_dict['is_pinned'] = template.id in pinned_ids
            result.append(template_dict)
        
        return result
    
    @staticmethod
    def seed_system_templates() -> int:
        """
        Seed system templates into database
        
        Returns:
            Number of templates created
        """
        count = 0
        for template_data in TemplateService.SYSTEM_TEMPLATES:
            # Check if template already exists
            existing = CertificateTemplate.query.filter_by(name=template_data['name']).first()
            if not existing:
                template = CertificateTemplate(**template_data)
                template.created_at = utc_now()
                template.created_by = 'system'
                db.session.add(template)
                count += 1
        
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/template_service.py:382: {_commit_err}", exc_info=True)
            raise
        return count


# ---------------------------------------------------------------------------
# Template divergence tracking (issue #258)
# ---------------------------------------------------------------------------

# Fields a request is allowed to override while keeping the template link;
# the link is kept and the divergences are recorded instead (option 2 of
# #258: "keep the link, flag it"). A requested key usage is one (#474); EKUs
# stay the template's (#226).
_TEMPLATE_OVERRIDABLE_FIELDS = ('key_type', 'validity_days', 'digest', 'key_usage')


def disabled_template_error(template_id):
    """Refusal for a disabled template, None otherwise (a missing one is the caller's case)."""
    template = db.session.get(CertificateTemplate, template_id) if template_id else None
    if template is not None and not template.is_active:
        return f"Template '{template.name}' is disabled"
    return None


def requested_template(data):
    """``(template, refusal)`` of the template *data* names, whose ``template_id`` becomes the row's own id
    (None without one): the policies scoped to it are found by that id."""
    from utils.row_id import row_of
    if data.get('template_id') in (None, '', 0):
        data['template_id'] = None
        return None, None
    template = row_of(CertificateTemplate, data['template_id'])
    if template is None:
        return None, 'Template not found'
    data['template_id'] = template.id
    return template, disabled_template_error(template.id)


def template_extensions(template):
    """A template's ``extensions_template`` as a dict ({} when unset or unusable).

    Tolerates the double-encoded JSON older import payloads stored, like the
    issuance paths that parse the column inline.
    """
    raw = getattr(template, 'extensions_template', None)
    try:
        for _ in range(2):
            if isinstance(raw, str):
                raw = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return raw if isinstance(raw, dict) else {}


# Template SAN types, keyed by the issue form's buckets
SAN_TYPE_BUCKETS = {'dns': 'san_dns', 'ip': 'san_ip', 'email': 'san_email',
                    'uri': 'san_uri', 'upn': 'san_upn'}
SAN_TYPE_LABELS = {'dns': 'DNS', 'ip': 'IP', 'email': 'email', 'uri': 'URI', 'upn': 'UPN'}


def allowed_san_types(template):
    """The SAN types a template (or its extensions dict) allows, None when it restricts none."""
    if not isinstance(template, dict) and not getattr(template, 'enforce_san_types', False):
        return None
    ext = template if isinstance(template, dict) else template_extensions(template)
    types = ext.get('san_types')
    if not isinstance(types, list) or not types:
        return None
    return frozenset(str(t).strip().lower() for t in types)


def san_type_of(name):
    """Template SAN type of an x509 GeneralName; other kinds get their class name."""
    from cryptography import x509
    from utils.upn_san import UPN_OID
    if isinstance(name, x509.DNSName):
        return 'dns'
    if isinstance(name, x509.IPAddress):
        return 'ip'
    if isinstance(name, x509.RFC822Name):
        return 'email'
    if isinstance(name, x509.UniformResourceIdentifier):
        return 'uri'
    if isinstance(name, x509.OtherName) and name.type_id == UPN_OID:
        return 'upn'
    return type(name).__name__


def san_type_refusal(allowed, types, template_name=None):
    """Refusal naming the SAN types outside *allowed* (None allows all), else None."""
    if allowed is None:
        return None
    refused = sorted({t for t in types if t not in allowed})
    if not refused:
        return None
    labels = ', '.join(SAN_TYPE_LABELS.get(t, t) for t in refused)
    who = f"Template '{template_name}'" if template_name else 'The certificate template'
    return f"{who} does not allow {labels} names in the Subject Alternative Name"


def check_san_types(template, names):
    """Raise PolicyViolation when *names* (GeneralNames) hold a type *template* refuses."""
    if template is None:
        return
    refusal = san_type_refusal(allowed_san_types(template), (san_type_of(n) for n in names or ()),
                               getattr(template, 'name', None))
    if refusal:
        from services.policy_service import PolicyViolation
        raise PolicyViolation(refusal)


def bucket_san_refusal(template, buckets):
    """Refusal for the issue form's SAN buckets (``san_dns``...) against *template*, else None."""
    if template is None:
        return None
    types = [t for t, key in SAN_TYPE_BUCKETS.items() if (buckets or {}).get(key)]
    return san_type_refusal(allowed_san_types(template), types, template.name)


def allowed_implicit_buckets(template, buckets):
    """The CN-implied SAN buckets the template allows: implied names are dropped, not refused."""
    allowed = allowed_san_types(template) if template is not None else None
    if allowed is None:
        return buckets
    return {key: values for key, values in buckets.items()
            if any(SAN_TYPE_BUCKETS[t] == key for t in allowed)}


def _normalize_key_type_label(value):
    """Normalize a key-type value to the template format ('RSA-2048',
    'EC-P256', ...).

    The various issuance entry points pass this differently: the template
    itself uses 'RSA-2048'/'EC-P256', the direct-creation API resolves to
    '2048' (RSA size) or an OpenSSL curve name, the legacy service path
    receives bare sizes. Returns None when the value can't be mapped to a
    comparable label (unknown algorithm — the caller then skips the check
    rather than false-flagging a divergence).
    """
    if value is None:
        return None
    v = str(value).strip()
    if not v:
        return None
    if v.isdigit():
        return f'RSA-{v}'
    by_curve = key_algorithms.label_for_curve_name(v)
    if by_curve:
        return by_curve
    alias = key_algorithms.get(v)
    if alias is not None and (alias.family == 'ML-DSA'
                              or (alias.family == 'EC' and alias.param.startswith('BP'))):
        return alias.label
    uppered = v.upper()
    # Any RSA-/EC- spelling passes through so an unregistered size still compares.
    if uppered.startswith(('RSA-', 'EC-')) or uppered in key_algorithms.labels():
        return uppered
    # legacy lowercase forms the template import accepts ('rsa:2048', 'ec:p256')
    if ':' in uppered:
        algo, _, param = uppered.partition(':')
        if algo == 'RSA' and param.isdigit():
            return f'RSA-{param}'
        if algo == 'EC' and param.startswith('P') and param[1:].isdigit():
            return f'EC-{param}'
    return None


def compute_template_overrides(template, key_type=None, validity_days=None,
                               digest=None, key_usage=None, inherited_key_usage=None,
                               public_key=None, ekus=None, validity_seconds=None):
    """Compare effective issuance values against a template's declared defaults.

    Only the parameters actually provided are compared — pass None for any
    value the issuance path does not let the requester influence (e.g. the
    digest in the direct-creation path, which is always the template's).

    Returns a JSON-encoded list of divergent field names (subset of
    _TEMPLATE_OVERRIDABLE_FIELDS), or None when nothing diverges. Store the
    result verbatim in Certificate.template_overrides: NULL means "in sync
    with the template at issuance time" and is never recomputed, so editing
    the template later cannot retroactively rewrite history.
    """
    if template is None:
        return None

    divergent = []

    tpl_key = _normalize_key_type_label(template.key_type)
    eff_key = _normalize_key_type_label(key_type) if key_type is not None else None
    if eff_key and tpl_key and eff_key != tpl_key:
        divergent.append('key_type')

    # The effective durations in seconds (#477); the field keeps its name
    try:
        effective = (int(validity_seconds) if validity_seconds is not None
                     else None if validity_days is None else int(validity_days) * SECONDS_PER_DAY)
        declared = stored_validity(template)
    except (TypeError, ValueError):
        effective = declared = None
    if effective is not None and declared is not None and effective != declared:
        divergent.append('validity_days')

    if digest is not None and template.digest:
        if str(digest).lower() != str(template.digest).lower():
            divergent.append('digest')

    # A requested KeyUsage (flags) against the one the template would have given,
    # both fitted to *public_key* when known: only bits the certificate would carry count
    if key_usage is not None and inherited_key_usage is not None:
        if public_key is not None:
            from cryptography import x509
            from utils.leaf_key_usage import key_usage_for_key, no_key_usage_bits

            def _fitted(flags):
                usage = x509.KeyUsage(**{**no_key_usage_bits(), **{k: bool(v) for k, v in flags.items()}})
                return key_usage_for_key(public_key, usage, ekus)
            if _fitted(key_usage) != _fitted(inherited_key_usage):
                divergent.append('key_usage')
        elif {k for k, v in key_usage.items() if v} != {k for k, v in inherited_key_usage.items() if v}:
            divergent.append('key_usage')

    return json.dumps(divergent) if divergent else None
