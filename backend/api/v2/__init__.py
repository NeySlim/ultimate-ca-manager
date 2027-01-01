"""
API v2 - Unified API
All routes use @require_auth() decorator
"""

import logging
from flask import Blueprint

logger = logging.getLogger(__name__)

# Import all route blueprints
from api.v2.auth import bp as auth_bp
from api.v2.auth_methods import bp as auth_methods_bp  # Multi-method auth
from api.v2 import auth_unlock  # noqa: F401  (unlock routes on auth_methods_bp)
from api.v2.account import bp as account_bp
# CAs: import package (creates bp) then all route modules
from api.v2.cas import bp as cas_bp
from api.v2.cas import crud  # noqa: F401
from api.v2.cas import import_  # noqa: F401
from api.v2.cas import export  # noqa: F401
from api.v2.cas import bulk  # noqa: F401
from api.v2.cas import ocsp  # noqa: F401
from api.v2.cas import certificates  # noqa: F401
from api.v2.cas import external  # noqa: F401
from api.v2.cas import key  # noqa: F401
from api.v2.cas import cross_certificates  # noqa: F401
from api.v2.cas import parent  # noqa: F401
from api.v2.cas import cross_repair  # noqa: F401
from api.v2.cas import serial_reissue  # noqa: F401
# Certificates: import package (creates bp) then all route modules
from api.v2.certificates import bp as certificates_bp
from api.v2.certificates import crud  # noqa: F401
from api.v2.certificates import eku  # noqa: F401
from api.v2.certificates import ct  # noqa: F401
from api.v2.certificates import stats  # noqa: F401
from api.v2.certificates import export  # noqa: F401
from api.v2.certificates import bulk  # noqa: F401

from api.v2.acme import bp as acme_bp
from api.v2.scep import bp as scep_bp
from api.v2.est import bp as est_bp
from api.v2.ad_connectors import bp as ad_connectors_bp
from api.v2.windows_profiles import bp as windows_profiles_bp
from api.v2.tsa import bp as tsa_bp
# Settings: import package (creates bp) then all route modules
from api.v2.settings import bp as settings_bp
from api.v2.settings import general  # noqa: F401
from api.v2.settings import backup  # noqa: F401
from api.v2.settings import email  # noqa: F401
from api.v2.settings import notifications  # noqa: F401
from api.v2.settings import auto_renewal  # noqa: F401
from api.v2.settings import public_endpoints  # noqa: F401
from api.v2.settings import appearance  # noqa: F401
# System: import package (creates bp) then all route modules
from api.v2.system import bp as system_bp
from api.v2.system import database  # noqa: F401
from api.v2.system import https  # noqa: F401
from api.v2.system import backup  # noqa: F401
from api.v2.system import security  # noqa: F401
from api.v2.system import audit  # noqa: F401
from api.v2.system import jobs  # noqa: F401
from api.v2.system import alerts  # noqa: F401
from api.v2.system import updates  # noqa: F401
from api.v2.system import service  # noqa: F401
from api.v2.system import logs  # noqa: F401
from api.v2.system import maintenance  # noqa: F401
from api.v2.system import instance  # noqa: F401
from api.v2.dashboard import bp as dashboard_bp
from api.v2.dashboard_overview import bp as dashboard_overview_bp
from api.v2.crl import bp as crl_bp
from api.v2.csrs import bp as csrs_bp
# Users: import package (creates bp) then all route modules
from api.v2.users import bp as users_bp
from api.v2.users import password  # noqa: F401
from api.v2.users import crud  # noqa: F401
from api.v2.users import management  # noqa: F401
from api.v2.users import mtls  # noqa: F401
from api.v2.users import apikeys  # noqa: F401
from api.v2.templates import bp as templates_bp
from api.v2.truststore import bp as truststore_bp
from api.v2.import_opnsense import bp as import_opnsense_bp
from api.v2.rbac import bp as rbac_bp
from api.v2.webauthn import bp as webauthn_bp
from api.v2.mtls import bp as mtls_bp
from api.v2.user_certificates import bp as user_certificates_bp
from api.v2.audit import bp as audit_bp
from api.v2.key_recovery import bp as key_recovery_bp
from api.v2.websocket import websocket_bp
from api.v2.groups import bp as groups_bp
from api.v2.search import bp as search_bp
from api.v2.smart_import import bp as smart_import_bp
from api.v2.tools import tools_bp
from api.v2.prefill import bp as prefill_bp
from api.v2.dns_providers import bp as dns_providers_bp
from api.v2.acme_client import bp as acme_client_bp
from api.v2.acme_client import settings as acme_client_settings  # noqa: F401
from api.v2.acme_client import proxy as acme_client_proxy  # noqa: F401
from api.v2.acme_client import orders as acme_client_orders  # noqa: F401
from api.v2.acme_client import account as acme_client_account  # noqa: F401
from api.v2.acme_client import accounts as acme_client_accounts  # noqa: F401
from api.v2.acme_client import dns_update_keys as acme_client_dns_update_keys  # noqa: F401
from api.v2.acme_domains import bp as acme_domains_bp
from api.v2.acme_local_domains import bp as acme_local_domains_bp
from api.v2.hsm import bp as hsm_bp
from api.v2.sso import bp as sso_bp
from api.v2.policies import bp as policies_bp
from api.v2.reports import bp as reports_bp
from api.v2.webhooks import bp as webhooks_bp
from api.v2.discovery import bp as discovery_bp
from api.v2.msca import bp as msca_bp
from api.v2.deploy import bp as deploy_bp
from api.v2.database import bp as database_bp
from api.v2.code_signing import bp as code_signing_bp
from api.v2.ssh_cas import bp as ssh_cas_bp
from api.v2.ssh_certificates import bp as ssh_certificates_bp
from api.v2.ssh_hosts import bp as ssh_hosts_bp

# All API v2 blueprints
API_V2_BLUEPRINTS = [
    auth_bp,
    auth_methods_bp,
    account_bp,
    cas_bp,
    certificates_bp,
    csrs_bp,
    acme_bp,
    scep_bp,
    est_bp,
    ad_connectors_bp,
    windows_profiles_bp,
    tsa_bp,
    code_signing_bp,
    settings_bp,
    system_bp,
    dashboard_bp,
    dashboard_overview_bp,
    crl_bp,
    users_bp,
    templates_bp,
    truststore_bp,
    import_opnsense_bp,
    rbac_bp,
    webauthn_bp,
    mtls_bp,
    user_certificates_bp,
    audit_bp,
    websocket_bp,
    groups_bp,
    search_bp,
    smart_import_bp,
    tools_bp,
    prefill_bp,
    dns_providers_bp,
    acme_client_bp,
    acme_domains_bp,
    acme_local_domains_bp,
    hsm_bp,
    sso_bp,
    policies_bp,
    reports_bp,
    webhooks_bp,
    discovery_bp,
    msca_bp,
    database_bp,
    ssh_cas_bp,
    ssh_certificates_bp,
    ssh_hosts_bp,
    key_recovery_bp,
    deploy_bp,
]


def register_api_v2(app):
    """Register all API v2 blueprints"""
    for blueprint in API_V2_BLUEPRINTS:
        app.register_blueprint(blueprint)

    logger.info(f"Registered {len(API_V2_BLUEPRINTS)} API v2 blueprints")
