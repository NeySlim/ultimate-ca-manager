"""
ACME Domains API Routes
Manages domain-to-DNS-provider mappings for ACME Proxy functionality.
"""
from utils.signing_ca import signing_ca_problem
import json
import logging
from flask import Blueprint, request, g
from auth.unified import require_auth
from utils.response import (success_response, error_response, test_passed_response, test_verdict_response,
                            connection_failure_reason)
from utils.db_transaction import safe_commit
from utils.request_fields import BOOL, OPTIONAL_ID, Body, accepts, text
from utils.encryption import SecretUnreadable
from models import db, AcmeDomain, DnsProvider, CA
from services.acme import domain_match
from utils.san_parse import strip_wildcard
from services.audit_service import AuditService

logger = logging.getLogger(__name__)

bp = Blueprint('acme_domains', __name__)


# =============================================================================
# Domain CRUD
# =============================================================================

def _invalidate_zone_index():
    """The DNS UPDATE listener must see ACME Domains changes at once."""
    from services.acme.dns_update.zones import zone_index
    zone_index.invalidate()


@bp.route('/api/v2/acme/domains', methods=['GET'])
@require_auth(['read:acme'])
def list_domains():
    """List all registered ACME domains"""
    domains = AcmeDomain.query.order_by(AcmeDomain.domain).all()
    return success_response(data=[d.to_dict() for d in domains])


@bp.route('/api/v2/acme/domains/<int:domain_id>', methods=['GET'])
@require_auth(['read:acme'])
def get_domain(domain_id):
    """Get a specific domain"""
    domain = db.get_or_404(AcmeDomain, domain_id)
    return success_response(data=domain.to_dict())


@bp.route('/api/v2/acme/domains', methods=['POST'])
@require_auth(['write:acme'])
@accepts(Body({
    'domain': text(), 'dns_provider_id': OPTIONAL_ID, 'is_wildcard_allowed': BOOL, 'issuing_ca_id': OPTIONAL_ID, 'auto_approve': BOOL}))
def create_domain():
    """Register a new domain for ACME Proxy"""
    data = request.json
    if not data:
        return error_response('Request body required', 400)
    
    # Validate required fields
    domain_name = data.get('domain', '').strip().lower()
    if not domain_name:
        return error_response('Domain is required', 400)
    
    dns_provider_id = data.get('dns_provider_id')
    if not dns_provider_id:
        return error_response('DNS provider is required', 400)
    
    # Check provider exists
    provider = db.session.get(DnsProvider, dns_provider_id)
    if not provider:
        return error_response('DNS provider not found', 404)
    
    # Validate domain format
    if not _is_valid_domain(domain_name):
        return error_response('Invalid domain format', 400)

    # `example.com` and `*.example.com` name the same zone, so they cannot be
    # two entries: only one of the two would ever be reached, and the operator
    # could not tell which. The local-domain table is guarded the same way.
    bare = domain_match.normalize(domain_name)
    existing = AcmeDomain.query.filter(
        AcmeDomain.domain.in_([bare, f'*.{bare}'])).first()
    if existing:
        return error_response(
            f'Domain {existing.domain} is already registered', 409)
    
    # Validate issuing CA if specified
    issuing_ca_id = data.get('issuing_ca_id')
    if issuing_ca_id:
        ca = db.session.get(CA, issuing_ca_id)
        if not ca:
            return error_response('Issuing CA not found', 404)
        problem = signing_ca_problem(ca)
        if problem:
            return error_response(f'Selected CA cannot sign: {problem}', 400)
    
    # Create domain
    domain = AcmeDomain(
        domain=domain_name,
        dns_provider_id=dns_provider_id,
        issuing_ca_id=issuing_ca_id,
        is_wildcard_allowed=data.get('is_wildcard_allowed', True),
        auto_approve=data.get('auto_approve', False),
        created_by=g.user.username if hasattr(g, 'user') and g.user else None
    )
    
    db.session.add(domain)
    ok, _err = safe_commit(logger, "Failed to create ACME domain")
    if not ok:
        return _err
    _invalidate_zone_index()
    
    AuditService.log_action(
        action='acme_domain_create',
        resource_type='acme_domain',
        resource_id=str(domain.id),
        resource_name=domain_name,
        details=f'Registered ACME domain: {domain_name}',
        success=True
    )
    
    return success_response(
        data=domain.to_dict(),
        message=f'Domain {domain_name} registered successfully',
        status=201
    )


@bp.route('/api/v2/acme/domains/<int:domain_id>', methods=['PUT'])
@require_auth(['write:acme'])
@accepts(Body({
    'dns_provider_id': OPTIONAL_ID, 'is_wildcard_allowed': BOOL, 'issuing_ca_id': OPTIONAL_ID, 'auto_approve': BOOL,
}, read_only=(
    'id', 'domain', 'dns_provider_name', 'dns_provider_type', 'issuing_ca_name', 'created_at', 'updated_at', 'created_by')))
def update_domain(domain_id):
    """Update a domain configuration"""
    domain = db.get_or_404(AcmeDomain, domain_id)
    data = request.json
    
    if not data:
        return error_response('Request body required', 400)
    
    # Update DNS provider if specified
    if 'dns_provider_id' in data:
        provider = db.session.get(DnsProvider, data['dns_provider_id'])
        if not provider:
            return error_response('DNS provider not found', 404)
        domain.dns_provider_id = data['dns_provider_id']
    
    # Update other fields
    if 'is_wildcard_allowed' in data:
        domain.is_wildcard_allowed = bool(data['is_wildcard_allowed'])
    
    if 'auto_approve' in data:
        domain.auto_approve = bool(data['auto_approve'])
    
    if 'issuing_ca_id' in data:
        if data['issuing_ca_id']:
            ca = db.session.get(CA, data['issuing_ca_id'])
            if not ca:
                return error_response('Issuing CA not found', 404)
            problem = signing_ca_problem(ca)
            if problem and str(data['issuing_ca_id']) != str(domain.issuing_ca_id or ''):
                return error_response(f'Selected CA cannot sign: {problem}', 400)
            domain.issuing_ca_id = data['issuing_ca_id']
        else:
            domain.issuing_ca_id = None
    
    ok, _err = safe_commit(logger, "Failed to update ACME domain")
    if not ok:
        return _err
    _invalidate_zone_index()
    
    AuditService.log_action(
        action='acme_domain_update',
        resource_type='acme_domain',
        resource_id=str(domain_id),
        resource_name=domain.domain,
        details=f'Updated ACME domain: {domain.domain}',
        success=True
    )
    
    return success_response(
        data=domain.to_dict(),
        message='Domain updated successfully'
    )


@bp.route('/api/v2/acme/domains/<int:domain_id>', methods=['DELETE'])
@require_auth(['delete:acme'])
def delete_domain(domain_id):
    """Delete a domain registration"""
    domain = db.get_or_404(AcmeDomain, domain_id)
    domain_name = domain.domain
    
    try:
        db.session.delete(domain)
        ok, err = safe_commit(logger, 'Failed to delete domain')
        if not ok:
            return err
        _invalidate_zone_index()

        AuditService.log_action(
            action='acme_domain_delete',
            resource_type='acme_domain',
            resource_id=str(domain_id),
            resource_name=domain_name,
            details=f'Removed ACME domain: {domain_name}',
            success=True
        )

        return success_response(message=f'Domain {domain_name} removed')
    except Exception as e:
        db.session.rollback()
        logger.error(f"Failed to delete ACME domain {domain_name}: {e}")
        return error_response('Failed to delete domain', 500)


# =============================================================================
# Domain Resolution
# =============================================================================

@bp.route('/api/v2/acme/domains/resolve', methods=['GET'])
@require_auth(['read:acme'])
def resolve_domain():
    """
    Resolve which DNS provider handles a given domain.
    Used to test domain resolution before requesting certificates.
    
    Query params:
        domain: The domain to resolve (e.g., "api.example.com")
    """
    domain = request.args.get('domain', '').strip().lower()
    if not domain:
        return error_response('Domain query parameter is required', 400)
    
    result = find_provider_for_domain(domain)
    
    if result:
        return success_response(data={
            'domain': domain,
            'matched_domain': result['matched_domain'],
            'dns_provider_id': result['provider'].id,
            'dns_provider_name': result['provider'].name,
            'dns_provider_type': result['provider'].provider_type,
            'is_wildcard_allowed': result['is_wildcard_allowed'],
            'auto_approve': result['auto_approve'],
            'issuing_ca_id': result.get('issuing_ca_id'),
        })
    else:
        return error_response(
            f'No DNS provider configured for domain: {domain}. '
            'Register this domain or a parent domain first.',
            404
        )


@bp.route('/api/v2/acme/domains/test', methods=['POST'])
@require_auth(['write:acme'])
def test_domain_access():
    """
    Test DNS access for a domain by creating and deleting a test TXT record.
    
    Body:
        domain: The domain to test
        dns_provider_id: (optional) Provider to use, or resolve automatically
    """
    data = request.json
    if not data:
        return error_response('Request body required', 400)
    
    domain = data.get('domain', '').strip().lower()
    if not domain:
        return error_response('Domain is required', 400)
    
    # Get or resolve provider
    provider_id = data.get('dns_provider_id')
    if provider_id:
        provider = db.session.get(DnsProvider, provider_id)
        if not provider:
            return error_response('DNS provider not found', 404)
    else:
        result = find_provider_for_domain(domain)
        if not result:
            return error_response(f'No DNS provider configured for {domain}', 404)
        provider = result['provider']
    
    # Test by creating/deleting a TXT record
    try:
        from services.acme.dns_providers import create_provider, saved_credentials

        credentials = saved_credentials(provider)
        dns_client = create_provider(provider.provider_type, credentials)
        base_domain = strip_wildcard(domain)
        test_record = f"_acme-test"
        test_value = "ucm-dns-test-record"
        
        # The provider answers (ok, why): a refused record is a failed test, not a pass
        created, why = dns_client.create_txt_record(base_domain, test_record, test_value)
        if not created:
            # The provider's words travel as they came, beside a reason the interface translates
            return test_verdict_response(f'Could not create the test record: {why}', reason='record_create_failed',
                                         details={'provider_message': why or ''})

        # Wait a moment
        import time
        time.sleep(2)

        deleted, why = dns_client.delete_txt_record(base_domain, test_record, test_value)
        if not deleted:
            return test_verdict_response(f'Could not delete the test record: {why}', reason='record_delete_failed',
                                         details={'provider_message': why or ''})

        return test_passed_response(
            f'DNS access test successful for {domain} via {provider.name}',
            data={'domain': domain, 'provider': provider.name, 'test_record': test_record})

    except SecretUnreadable as e:
        return test_verdict_response(str(e), reason='secret_unreadable')
    except Exception as e:
        logger.error(f"DNS access test failed for domain {domain}: {e}", exc_info=True)
        return test_verdict_response(
            'DNS access test failed. Check DNS provider credentials and network connectivity.',
            reason=connection_failure_reason(e))


# =============================================================================
# Helper Functions
# =============================================================================

def find_provider_for_domain(domain: str) -> dict | None:
    """
    Find the DNS provider for a given domain using hierarchical matching.
    
    Resolution order, most specific first, either spelling of each level:
    1. Exact match: "api.example.com", or "*.api.example.com"
    2. Parent domain: "example.com", or "*.example.com"
    3. Grandparent: "com" (unlikely but possible)

    An entry registered with its wildcard spelling used to match nothing at
    all, so its orders fell through to the default provider and CA (#352).
    
    Args:
        domain: The domain to resolve (e.g., "api.dev.example.com")
    
    Returns:
        dict with 'provider', 'matched_domain', 'is_wildcard_allowed', 'auto_approve', 'issuing_ca_id'
        or None if not found
    """
    acme_domain = domain_match.find(AcmeDomain, domain)
    if not acme_domain:
        return None

    return {
        'provider': acme_domain.dns_provider,
        'matched_domain': acme_domain.domain,
        'is_wildcard_allowed': acme_domain.is_wildcard_allowed,
        'auto_approve': acme_domain.auto_approve,
        'issuing_ca_id': acme_domain.issuing_ca_id,
    }


def _is_valid_domain(domain: str) -> bool:
    """Validate domain format.

    Accepts standard domains, subdomains and wildcards. Bare TLDs ("local",
    "internal") are refused here and accepted by the local-domain table: a
    zone this table answers a challenge in is one a DNS provider hosts, and
    no provider hosts a private TLD.

    Accepted: example.com, foo.example.com, *.example.com
    Rejected: local, *.local, *, ..com, com., single-char or numeric-only TLDs
    """
    return domain_match.is_valid_entry(domain, allow_single_label=False)
