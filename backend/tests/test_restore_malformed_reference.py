"""An archive whose reference (the identity beside a number naming another row) has not the shape an export
writes is refused by name, before any write."""
import pytest

from services.backup.manifest import SECTIONS
from services.backup.restore import RestoreValidationError
from services.backup.restore.apply import refuse_containers_in_columns
from tests.fresh_app import fresh_app_fixtures
from tests.test_backup_hostile_corpus import (_assert_refused_cleanly, _census, _forged, _message, _restore,
                                              installation_identified)  # noqa: F401 (fixture)

app, auth_client, create_ca, create_cert, create_user = fresh_app_fixtures()

BAD = ['text', 7, True, ['refid'], {'refid': ['x']}, {'refid': {'x': 1}}]
REFERENCES = [(name, column) for name, section in SECTIONS.items() for column in section.references]


@pytest.mark.parametrize('section, column', REFERENCES)
def test_every_reference_of_every_section_is_checked(app, section, column):
    with app.app_context():
        for bad in BAD:
            with pytest.raises(RestoreValidationError) as refused:
                refuse_containers_in_columns({section: [{column: 1, f'{column}_ref': bad}]})
            assert f'{section}.{column}_ref' in str(refused.value)
        for good in (None, {}, {'refid': 'x', 'n': 1, 'at': None}):
            refuse_containers_in_columns({section: [{column: 1, f'{column}_ref': good}]})


def _binding(**reference):
    return {'deploy_bindings': [{'target_id': 1, 'certificate_id': 1, 'cert_path': '/c.pem', 'enabled': True,
                                 'target_id_ref': {'name': 'x'}, 'certificate_id_ref': {'refid': 'x'}, **reference}]}


def _setting(refs):
    def mutate(data):
        data['configuration']['settings_refs'] = refs
    return mutate


ENTRY = {'key': 'k', 'part': 'value', 'table': 'certificate_authorities', 'identity': {'refid': 'x'}}


@pytest.mark.parametrize('sections, rows, mutate, named', [
    (('deploy_targets', 'deploy_bindings'), _binding(target_id_ref='text'), None, 'deploy_bindings.target_id_ref'),
    (('deploy_targets', 'deploy_bindings'), _binding(certificate_id_ref=['x']), None, 'deploy_bindings.certificate_id_ref'),
    (('deploy_targets', 'deploy_bindings'), _binding(certificate_id_ref={'refid': ['x']}), None,
     'deploy_bindings.certificate_id_ref'),
    # A 3.x archive older than the attachments: the provider beside the account
    (('users',), {'users': [{'username': 'malformed-ref', 'email': 'm@example.test', 'role': 'viewer',
                             'password_hash': 'x', 'sso_provider_id': 1, 'sso_provider_id_ref': 'text'}]}, None,
     'users.sso_provider_id_ref'),
    (('configuration',), {}, _setting('text'), 'configuration.settings_refs'),
    (('configuration',), {}, _setting(['text']), 'configuration.settings_refs'),
    (('configuration',), {}, _setting([{**ENTRY, 'table': ['x']}]), 'configuration.settings_refs'),
    (('configuration',), {}, _setting([{**ENTRY, 'key': {'x': 1}}]), 'configuration.settings_refs'),
    (('configuration',), {}, _setting([{**ENTRY, 'identity': 'text'}]), 'configuration.settings_refs'),
    (('configuration',), {}, _setting([{**ENTRY, 'identity': {'refid': ['x']}}]), 'configuration.settings_refs'),
])
def test_the_restore_is_refused_and_nothing_moves(app, auth_client, sections, rows, mutate, named):
    with app.app_context():
        blob = _forged(sections, mutate, **rows)
        before = _census()
    response = _restore(auth_client, blob)
    with app.app_context():
        after = _census()
    _assert_refused_cleanly(response, before, after)
    assert response.status_code == 400, response.data
    assert named in _message(response), _message(response)


def test_the_reference_an_export_writes_passes(app, auth_client):
    with app.app_context():
        blob = _forged(('configuration', 'deploy_targets', 'deploy_bindings'), _setting([ENTRY, {**ENTRY, 'identity': None}]))
    assert _restore(auth_client, blob).status_code == 200
