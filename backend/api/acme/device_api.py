"""ACME device attestation endpoints (draft-ietf-acme-device-attest), on the ACME server's blueprint.

A directory and a newAccount of their own: Apple's ACME payload cannot send an external account
binding, and the one the ordinary directory may require is neither lifted nor bypassed. Every
other resource is the ordinary server's; what the account may order depends on its mark.
"""
import logging

from api.acme import acme_api
from api.acme.acme_api import acme_bp, acme_error, acme_response, get_acme_service
from models import db
from models.acme_models import AcmeAccount, AcmeOrder
from services.acme import terms
from services.acme.devices import config as device_config
from services.acme.devices.identifier import TYPE, loggable, order_problem
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

# Open orders of one device account: its client places one per certificate, and anyone may register
MAX_OPEN_ORDERS = 10


def disabled_problem():
    """The 503 of a server whose device attestation is off, or on beside a node too old to know the
    mark of its accounts (a restore, a node brought back); None when it serves."""
    if not device_config.is_enabled():
        return acme_error('serverInternal', device_config.DISABLED, 503)
    behind = device_config.older_nodes()
    if behind:
        logger.error('ACME device attestation refused: node(s) %s run a version older than %s',
                     ', '.join(behind), device_config.MIN_NODE_VERSION)
        return acme_error('serverInternal', device_config.OLDER_NODES, 503)
    return None


@acme_bp.route('/device/directory', methods=['GET'])
def device_directory():
    """Directory of the device accounts: no external account binding, no pre-authorization."""
    refused = disabled_problem()
    if refused is not None:
        return refused
    service = get_acme_service()
    urls = service.get_directory()
    urls['newAccount'] = f'{service.base_url}/acme/device/new-account'
    # RFC 8555 §7.4.1: a server without pre-authorization omits newAuthz
    del urls['newAuthz']
    urls['meta'] = {
        **terms.directory_meta(service.base_url),
        'website': 'https://github.com/NeySlim/ultimate-ca-manager',
        'externalAccountRequired': False,
    }
    return acme_response(urls)


@acme_bp.route('/device/new-account', methods=['POST'])
def device_new_account():
    refused = disabled_problem()
    if refused is not None:
        return refused
    return acme_api.register_account('/acme/device/new-account', device=True)


def _too_many_open_orders(account):
    """The rateLimited answer of an account whose open orders reach the limit (RFC 8555 §6.6), else
    None with the account's row held until the order is stored: two requests at once count in turn."""
    AcmeAccount.query.filter_by(id=account.id).update(
        {'updated_at': AcmeAccount.updated_at}, synchronize_session=False)
    now = utc_now()
    first_end, count = db.session.query(db.func.min(AcmeOrder.expires), db.func.count(AcmeOrder.id)).filter(
        AcmeOrder.account_id == account.account_id, AcmeOrder.expires > now,
        AcmeOrder.status.in_(('pending', 'ready', 'processing'))).one()
    if count < MAX_OPEN_ORDERS:
        return None
    db.session.rollback()
    return acme_api.rate_limited(f'This account already has {MAX_OPEN_ORDERS} open orders: finish them first',
                                 max(1, int((first_end - now).total_seconds())))


def new_device_order(service, account, payload):
    """newOrder of a device account: one permanent-identifier, judged on its syntax only. The list of
    authorized devices is consulted once the device is attested, never here: an anonymous client
    would otherwise learn which serial numbers it holds."""
    from services.acme.requested_validity import RequestedValidityError, parse_order_time, window_error
    refused = disabled_problem()
    if refused is not None:
        return refused
    identifiers = payload.get('identifiers')
    problem = order_problem(identifiers)
    if problem is not None:
        error_type, detail = problem
        acme_api._audit_acme('acme.order.rejected_device_identifier', resource_type='acme_account',
                             resource_id=account.account_id, success=False,
                             details=f'{detail}: {loggable(identifiers)}')
        return acme_error(error_type, detail, subproblems=[
            acme_api._identifier_subproblem(i, error_type, detail) for i in identifiers
        ] if error_type != 'malformed' else None)
    identifier = identifiers[0]['value']

    # RFC 8555 §7.4 and draft-ietf-acme-profiles: this directory advertises no profile
    if payload.get('profile') is not None:
        return acme_error('invalidProfile', 'The requested certificate profile is not offered by this server')
    config = device_config.load()
    problem = device_config.problem(config)
    if problem:
        logger.error('ACME device order of account %s refused: %s', account.account_id, problem)
        return acme_error('serverInternal', 'Device certificates cannot be issued on this server at present', 500)

    replaces, refused = acme_api.accepted_replaces(payload, account.account_id)
    if refused is not None:
        return refused
    try:
        not_before = parse_order_time(payload.get('notBefore'), 'notBefore')
        not_after = parse_order_time(payload.get('notAfter'), 'notAfter')
    except RequestedValidityError as e:
        return acme_error('malformed', str(e))
    refusal = window_error(not_before, not_after,
                           device_config.issuance_params(config.profile)['validity_seconds'], at_order=True)
    if refusal:
        return acme_error('malformed', refusal)

    refused = _too_many_open_orders(account)
    if refused is not None:
        return refused
    order = service.create_order(
        account_id=account.account_id, identifiers=[{'type': TYPE, 'value': identifier}],
        not_before=not_before, not_after=not_after, replaces=replaces, profile=config.profile)
    response = acme_response(acme_api._order_wire_dict(service, order), 201)
    response.headers['Location'] = f'{service.base_url}/acme/order/{order.order_id}'
    acme_api._audit_acme('acme.order.create', resource_type='acme_order', resource_id=order.order_id,
                         details=f'account={account.account_id} device={loggable(identifier)}')
    return response
