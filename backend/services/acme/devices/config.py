"""Settings of ACME device attestation: off by default, one issuing CA, one ACME profile."""
from dataclasses import dataclass
from typing import Optional

from models import CA, SystemConfig, db

ENABLED_KEY = 'acme.device.enabled'
CA_KEY = 'acme.device.issuing_ca_refid'
PROFILE_KEY = 'acme.device.profile'
SAN_KEY = 'acme.device.identifier_in_san'
_DESCRIPTIONS = {
    ENABLED_KEY: 'ACME device attestation enabled',
    CA_KEY: 'CA issuing the certificates of attested devices (refid)',
    PROFILE_KEY: 'ACME profile of the certificates of attested devices',
    SAN_KEY: 'Put the permanent identifier in the certificates of attested devices',
}

CLIENT_AUTH = '1.3.6.1.5.5.7.3.2'
DISABLED = 'ACME device attestation is disabled on this server'
# The first version whose nodes know the mark of a device account: an older one would let such an
# account, opened without any external account binding, order DNS names
MIN_NODE_VERSION = '3.12'
OLDER_NODES = 'ACME device attestation waits for every node of this server to be updated'


@dataclass(frozen=True)
class DeviceConfig:
    enabled: bool = False
    ca_refid: Optional[str] = None
    profile: Optional[str] = None  # an ACME profile name; None: 90 days, client authentication
    identifier_in_san: bool = False

    @property
    def ca(self):
        return CA.query.filter_by(refid=self.ca_refid).first() if self.ca_refid else None


def load() -> DeviceConfig:
    rows = {r.key: (r.value or '').strip()
            for r in SystemConfig.query.filter(SystemConfig.key.in_(tuple(_DESCRIPTIONS)))}
    return DeviceConfig(enabled=rows.get(ENABLED_KEY) == 'true', ca_refid=rows.get(CA_KEY) or None,
                        profile=rows.get(PROFILE_KEY) or None, identifier_in_san=rows.get(SAN_KEY) == 'true')


def store(config: DeviceConfig) -> None:
    """Write *config* in the caller's transaction."""
    values = {ENABLED_KEY: 'true' if config.enabled else 'false', CA_KEY: config.ca_refid or '',
              PROFILE_KEY: config.profile or '', SAN_KEY: 'true' if config.identifier_in_san else 'false'}
    for key, value in values.items():
        row = SystemConfig.query.filter_by(key=key).first()
        if row is None:
            row = SystemConfig(key=key, description=_DESCRIPTIONS[key])
            db.session.add(row)
        row.value = value


def is_enabled() -> bool:
    row = SystemConfig.query.filter_by(key=ENABLED_KEY).first()
    return bool(row and (row.value or '').strip() == 'true')


def older_nodes() -> list:
    """The running nodes older than the service, by id: no device account nor order while there is one."""
    from services.scheduler_leader import cluster_nodes_below
    return cluster_nodes_below(MIN_NODE_VERSION)


def ca_problem(ca) -> Optional[str]:
    """Why *ca* cannot issue device certificates, or None."""
    from utils.signing_ca import signing_ca_problem
    if ca is None:
        return 'Choose the CA that issues the device certificates'
    problem = signing_ca_problem(ca)
    if problem:
        return f'The issuing CA cannot sign: {problem}'
    if ca.cabf_mode:
        return ('The issuing CA is in CA/Browser Forum mode, which issues TLS server certificates only: '
                'choose another CA')
    return None


def _profile_template(name):
    from models.certificate_template import CertificateTemplate
    from services.acme import profiles as acme_profiles
    spec = acme_profiles.get_profiles().get(name) if name else None
    template_id = (spec or {}).get('template_id')
    return db.session.get(CertificateTemplate, template_id) if template_id else None


def profile_problem(name) -> Optional[str]:
    """Why the ACME profile *name* cannot issue device certificates, or None (no profile: none)."""
    from services.acme import profiles as acme_profiles
    from services.template_service import template_extensions
    from utils.eku_validation import normalize_extra_ekus
    if not name:
        return None
    if not acme_profiles.is_known(name):
        return f"The ACME profile '{name}' does not exist"
    template = _profile_template(name)
    ekus = template_extensions(template).get('extended_key_usage') if template is not None else None
    if ekus:
        oids, err = normalize_extra_ekus(ekus)
        if err or CLIENT_AUTH not in oids:
            return (f"The template of the ACME profile '{name}' does not grant client authentication, "
                    'which a device certificate is for')
    return None


def problem(config: DeviceConfig) -> Optional[str]:
    """Why no device certificate can be issued under *config*, or None."""
    return ca_problem(config.ca) or profile_problem(config.profile)


def issuance_params(profile) -> dict:
    """The issuance parameters of a device order: its own profile's, never the default ACME
    profile's, which is chosen for servers."""
    from services.acme import profiles as acme_profiles
    if profile:
        return acme_profiles.issuance_params(profile)
    from utils.validity import SECONDS_PER_DAY
    return {'validity_days': acme_profiles.DEFAULT_VALIDITY_DAYS,
            'validity_seconds': acme_profiles.DEFAULT_VALIDITY_DAYS * SECONDS_PER_DAY,
            'digest': acme_profiles.get_default_digest(),
            'digest_explicit': acme_profiles.has_configured_default_digest(), 'template_id': None}


def _approval_policy(ca_id, template_id):
    """The first active policy that may hold a device order for approval, whatever names it scopes."""
    from models.policy import CertificatePolicy
    for policy in CertificatePolicy.query.filter_by(is_active=True, requires_approval=True).order_by(
            CertificatePolicy.priority, CertificatePolicy.id):
        if (policy.applies_to('issuance') and policy.ca_id in (None, ca_id)
                and policy.template_id in (None, template_id)):
            return policy
    return None


def warnings(config: DeviceConfig) -> list:
    """What an administrator should know about a working *config*: ``[{'code', ...}]``."""
    from services.settings_registry import effective
    from utils.key_algorithms import is_post_quantum
    found = []
    if not effective('acme.enabled'):
        found.append({'code': 'acme_disabled'})
    behind = older_nodes()
    if behind:
        found.append({'code': 'older_nodes', 'nodes': ', '.join(behind), 'version': MIN_NODE_VERSION})
    ca = config.ca
    if ca is None:
        return found
    if is_post_quantum(ca.key_type):
        found.append({'code': 'ca_post_quantum', 'algorithm': ca.key_type})
    policy = _approval_policy(ca.id, issuance_params(config.profile).get('template_id'))
    if policy is not None:
        found.append({'code': 'approval_policy', 'policy': policy.name})
    return found
