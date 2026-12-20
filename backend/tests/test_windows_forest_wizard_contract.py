"""The forest wizard's half of the Windows SPN contract, held against the server.

The wizard composes ``<service>/<host>@<REALM>`` from the shared SPN as ``parseSpn`` reads it, and
its commands make a keytab for that principal. ``contracts/windows_spn_contract.json`` holds what
``_parse_spn`` answers; ``frontend/src/lib/__tests__/windowsSpnContract.test.js`` holds the browser
to the same rows. Here: the server gives those answers, and accepts the principal the wizard composes.
"""
import io
import json
import os

import pytest

from models import WindowsEnrollmentProfile, db
from services.kerberos import negotiate_auth
from tests.keytab_support import keytab
# The fixture builds the default profile (ONE.TEST), a second one (TWO.TEST) and the node file in tmp_path
from tests.test_keytab_composed import profiles  # noqa: F401

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(_REPO, 'contracts', 'windows_spn_contract.json')) as fh:
    CONTRACT = json.load(fh)


@pytest.mark.parametrize('row', CONTRACT['parse_spn'], ids=lambda r: r['spn'] or '<empty>')
def test_parse_spn_follows_the_shared_contract(row):
    parsed = negotiate_auth._parse_spn(row['spn'])
    assert (list(parsed) if parsed else None) == row['parsed']


def _dry_run(client, profile_id, principal):
    r = client.post(f'/api/v2/windows-profiles/{profile_id}/keytab',
                    data={'file': (io.BytesIO(keytab(principal)), 'k.keytab'), 'dry_run': '1'},
                    content_type='multipart/form-data')
    assert r.status_code == 200, r.data
    return r.get_json()['data']['foreign_entries']


@pytest.mark.parametrize('row', CONTRACT['principals'], ids=lambda r: r['spn'])
def test_the_principal_the_wizard_composes_is_accepted_by_the_keytab_upload(app, auth_client, profiles,  # noqa: F811
                                                                             monkeypatch, row):
    monkeypatch.setattr(negotiate_auth, 'get_spn', lambda: row['spn'])
    with app.app_context():
        db.session.get(WindowsEnrollmentProfile, profiles.two).realm = row['realm']
        db.session.commit()
    service, _, rest = row['principal'].partition('/')
    host = rest.split('@', 1)[0]
    assert _dry_run(auth_client, profiles.two, row['principal']) == []
    # Another realm or another host is refused
    assert _dry_run(auth_client, profiles.two, f'{service}/{host}@ONE.TEST') == [f'{service}/{host}@ONE.TEST']
    other = f"{service}/other.example.com@{row['realm']}"
    assert _dry_run(auth_client, profiles.two, other) == [other]
