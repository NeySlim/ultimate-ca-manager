"""ACME device attestation: the authorized devices and the settings of their certificates."""
from dataclasses import replace

from flask import g, request

from auth.unified import require_auth
from models import CA, db
from models.acme_device import AcmeDevice
from services.acme.devices import config as device_config
from services.acme.devices import registry
from services.audit_service import AuditService
from utils.acme_public_url import get_acme_public_base
from utils.datetime_utils import utc_isoformat
from utils.db_transaction import safe_commit
from utils.request_fields import BOOL, CHECKED, Body, accepts
from utils.export_options import json_boolean
from utils.pagination import parse_request_pagination, parse_request_sort
from utils.response import created_response, error_response, success_response

from . import bp, logger

ALREADY_LISTED = 'This device is already on the list'


def _refused(exc):
    return error_response(str(exc), 400, details={'field': exc.field})


def _json_object():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def _username():
    user = getattr(g, 'current_user', None)
    return user.username if user is not None else None


def _audit(action, device, details):
    AuditService.log_action(action=action, resource_type='acme_device', resource_id=str(device['id']),
                            resource_name=device['name'], details=details, success=True)


def _settings_payload(config):
    ca = config.ca
    return {
        'enabled': config.enabled,
        'issuing_ca_id': ca.id if ca else None,
        'issuing_ca_name': (ca.descr or ca.common_name) if ca else None,
        'profile': config.profile or '',
        'identifier_in_san': config.identifier_in_san,
        'directory_url': f'{get_acme_public_base(request)}/device/directory',
        # Why no certificate can be issued now, whether or not the service is on
        'problem': device_config.problem(config),
        'warnings': device_config.warnings(config),
    }


@bp.route('/api/v2/acme/devices/settings', methods=['GET'])
@require_auth(['read:acme'])
def get_device_settings():
    return success_response(data=_settings_payload(device_config.load()))


@bp.route('/api/v2/acme/devices/settings', methods=['PATCH'])
@require_auth(['write:acme'])
@accepts(Body({
    'enabled': BOOL, 'issuing_ca_id': CHECKED, 'profile': CHECKED, 'identifier_in_san': BOOL,
}, read_only=('issuing_ca_name', 'directory_url', 'problem', 'warnings')))
def update_device_settings():
    """Change the fields given; the CA and the profile must be able to issue when they are
    chosen and when the service is turned on."""
    data = _json_object()
    if data is None:
        return error_response('Request body must be a JSON object', 400)
    before = device_config.load()
    try:
        wanted = replace(before, enabled=json_boolean(data, 'enabled', before.enabled),
                         identifier_in_san=json_boolean(data, 'identifier_in_san', before.identifier_in_san))
    except ValueError as e:
        return error_response(str(e), 400)
    if 'issuing_ca_id' in data:
        chosen = data['issuing_ca_id']
        if chosen in (None, ''):
            wanted = replace(wanted, ca_refid=None)
        else:
            ca = CA.query.filter_by(refid=str(chosen)).first()
            if ca is None and not isinstance(chosen, bool) and str(chosen).isdecimal():
                ca = db.session.get(CA, int(chosen))
            if ca is None:
                return error_response('CA not found', 404)
            wanted = replace(wanted, ca_refid=ca.refid)
    if 'profile' in data:
        profile = data['profile'] or ''
        if not isinstance(profile, str):
            return error_response('profile must be the name of an ACME profile', 400)
        wanted = replace(wanted, profile=profile or None)
    turned_on = wanted.enabled and not before.enabled
    behind = device_config.older_nodes() if turned_on else []
    if behind:
        return error_response(
            f'Device attestation can be turned on only once every node runs {device_config.MIN_NODE_VERSION} or '
            f'later; still on an older version: {", ".join(behind)}. Turn it on once the upgrade is complete.',
            409, details={'nodes': behind, 'version': device_config.MIN_NODE_VERSION})
    if wanted.ca_refid != before.ca_refid or turned_on:
        problem = device_config.ca_problem(wanted.ca) if wanted.ca_refid or wanted.enabled else None
        if problem:
            return error_response(problem, 400, details={'field': 'issuing_ca_id'})
    if wanted.profile != before.profile or turned_on:
        problem = device_config.profile_problem(wanted.profile)
        if problem:
            return error_response(problem, 400, details={'field': 'profile'})
    device_config.store(wanted)
    ok, err = safe_commit(logger, 'Failed to update the ACME device settings')
    if not ok:
        return err
    AuditService.log_action(
        action='acme.device.settings', resource_type='acme', resource_name='ACME device attestation',
        details=(f"enabled={wanted.enabled} ca={wanted.ca.descr if wanted.ca else '(none)'} "
                 f"profile={wanted.profile or '(none)'} identifier_in_san={wanted.identifier_in_san}"), success=True)
    return success_response(data=_settings_payload(wanted), message='Device settings updated')


_SORT = {'name': AcmeDevice.name, 'identifier': AcmeDevice.identifier, 'enabled': AcmeDevice.enabled,
         'created_at': AcmeDevice.created_at, 'last_issued_at': AcmeDevice.last_issued_at}


@bp.route('/api/v2/acme/devices', methods=['GET'])
@require_auth(['read:acme'])
def list_devices():
    """The authorized devices, a page at a time. search: identifier or name contains; enabled: true or false."""
    page, per_page = parse_request_pagination(default_per_page=50)
    sort = parse_request_sort(_SORT, ('created_at', 'desc'), tiebreak=AcmeDevice.id)
    query = AcmeDevice.query
    search = (request.args.get('search') or '').strip()
    if search:
        safe = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        query = query.filter(db.or_(AcmeDevice.identifier.ilike(f'%{safe}%', escape='\\'),
                                    AcmeDevice.name.ilike(f'%{safe}%', escape='\\')))
    states = dict(query.with_entities(AcmeDevice.enabled, db.func.count()).group_by(AcmeDevice.enabled).all())
    wanted = request.args.get('enabled')
    if wanted in ('true', 'false'):
        query = query.filter(AcmeDevice.enabled.is_(wanted == 'true'))
    total = query.count()
    devices = query.order_by(*sort.clauses).offset((page - 1) * per_page).limit(per_page).all()
    last = registry.last_certificates(devices)
    return success_response(data={
        'items': [{**d.to_dict(), 'last_certificate_id': last.get(d.id)} for d in devices],
        'meta': {'page': page, 'per_page': per_page, 'total': total,
                 'states': {'enabled': states.get(True, 0), 'disabled': states.get(False, 0)}},
    })


def _with_certificates(device):
    return {**device.to_dict(), 'valid_certificates': [{
        'id': cert.id, 'serial_number': cert.serial_number, 'subject': cert.subject,
        'valid_from': utc_isoformat(cert.valid_from), 'valid_to': utc_isoformat(cert.valid_to),
    } for cert in registry.valid_certificates(device)]}


@bp.route('/api/v2/acme/devices/<int:device_id>', methods=['GET'])
@require_auth(['read:acme'])
def get_device(device_id):
    """One device with its certificates still valid."""
    device = db.session.get(AcmeDevice, device_id)
    if device is None:
        return error_response('Device not found', 404)
    return success_response(data=_with_certificates(device))


@bp.route('/api/v2/acme/devices', methods=['POST'])
@require_auth(['write:acme'])
@accepts(Body({'identifier': CHECKED, 'name': CHECKED, 'enabled': BOOL, 'san_dns': CHECKED, 'san_email': CHECKED}))
def create_device():
    data = _json_object()
    if data is None:
        return error_response('Request body must be a JSON object', 400)
    try:
        enabled = json_boolean(data, 'enabled', True)
    except ValueError as e:
        return error_response(str(e), 400)
    try:
        device = AcmeDevice(identifier=registry.clean_identifier(data.get('identifier')),
                            name=registry.clean_name(data.get('name')), enabled=enabled,
                            created_by=_username(), **registry.clean_sans(data))
    except registry.InvalidEntry as e:
        return _refused(e)
    if AcmeDevice.query.filter_by(identifier=device.identifier).first() is not None:
        return error_response(ALREADY_LISTED, 409, details={'field': 'identifier'})
    db.session.add(device)
    ok, err = safe_commit(logger, 'Failed to add the device', on_conflict=lambda: error_response(ALREADY_LISTED, 409))
    if not ok:
        return err
    result = device.to_dict()
    _audit('acme.device.create', result, f"Device {result['identifier']} authorized")
    return created_response(data=result, message='Device added')


@bp.route('/api/v2/acme/devices/<int:device_id>', methods=['PATCH'])
@require_auth(['write:acme'])
@accepts(Body({
    'identifier': CHECKED, 'name': CHECKED, 'enabled': BOOL, 'san_dns': CHECKED, 'san_email': CHECKED,
}, read_only=(
    'id', 'created_at', 'updated_at', 'last_issued_at', 'created_by', 'last_certificate_id', 'valid_certificates')))
def update_device(device_id):
    """Change the name, the SAN or the state; the identifier names the device and never changes."""
    device = db.session.get(AcmeDevice, device_id)
    if device is None:
        return error_response('Device not found', 404)
    data = _json_object()
    if data is None:
        return error_response('Request body must be a JSON object', 400)
    if 'identifier' in data and data['identifier'] != device.identifier:
        return error_response('The identifier of a device does not change: add the other device instead', 400,
                              details={'field': 'identifier'})
    try:
        enabled = json_boolean(data, 'enabled', device.enabled)
    except ValueError as e:
        return error_response(str(e), 400)
    try:
        name = registry.clean_name(data['name']) if 'name' in data else device.name
        sans = registry.clean_sans(data)
    except registry.InvalidEntry as e:
        return _refused(e)
    device.name, device.enabled = name, enabled
    for column, value in sans.items():
        setattr(device, column, value)
    ok, err = safe_commit(logger, 'Failed to update the device')
    if not ok:
        return err
    result = _with_certificates(device)
    _audit('acme.device.update', result, f"Device {result['identifier']} updated: name={result['name']} "
           f"enabled={result['enabled']} dns={','.join(result['san_dns'])} email={','.join(result['san_email'])}")
    return success_response(data=result, message='Device updated')


@bp.route('/api/v2/acme/devices/<int:device_id>', methods=['DELETE'])
@require_auth(['delete:acme'])
def delete_device(device_id):
    """Remove a device from the list. Its certificates stay valid: the answer names them, and
    POST /api/v2/certificates/bulk/revoke revokes them under its own permission and policies."""
    if not registry.hold(device_id):
        db.session.rollback()
        return error_response('Device not found', 404)
    device = AcmeDevice.query.filter_by(id=device_id).populate_existing().one()
    removed = _with_certificates(device)
    db.session.delete(device)
    ok, err = safe_commit(logger, 'Failed to remove the device')
    if not ok:
        return err
    _audit('acme.device.delete', removed, f"Device {removed['identifier']} removed, "
           f"{len(removed['valid_certificates'])} certificate(s) still valid")
    return success_response(data={'valid_certificates': removed['valid_certificates']}, message='Device removed')


@bp.route('/api/v2/acme/devices/import', methods=['POST'])
@require_auth(['write:acme'])
def import_devices():
    """Add the devices of a CSV file (multipart field ``file``)."""
    file = request.files.get('file')
    if file is None or not file.filename:
        return error_response('No file provided', 400)
    try:
        result = registry.parse_csv(file.stream.read(registry.MAX_CSV_BYTES + 1), created_by=_username())
    except registry.InvalidEntry as e:
        return _refused(e)
    db.session.add_all(result.devices)
    ok, err = safe_commit(logger, 'Failed to import the devices', on_conflict=lambda: error_response(
        'A device of the file was added at the same time: nothing was imported', 409))
    if not ok:
        return err
    AuditService.log_action(action='acme.device.import', resource_type='acme_device', resource_id='*',
                            resource_name='CSV import',
                            details=f'{len(result.devices)} device(s) imported, {result.skipped} skipped', success=True)
    return success_response(data={'imported': len(result.devices), 'skipped': result.skipped,
                                  'errors': result.errors[:100]}, message='Import complete')
