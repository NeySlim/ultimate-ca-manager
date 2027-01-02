"""Profiles, linked keys and signatures of the code signing API, for the tests that drive it."""
import base64
import json

from models import APIKey, db
from models.code_signing import CodeSignature, CodeSigningProfile, CodeSigningProfileKey
from services.code_signing import authenticode

BASE = '/api/v2/code-signing'
JSON = 'application/json'
PASSWORD = 'changeme123'


def request_of(kind='pe', name='sha256', value=None):
    size = authenticode.DIGESTS[name][1]
    return authenticode.signing_request(authenticode.FileDigest(kind, name, value or b'\x11' * size))


class Api:
    """The admin's session, and API keys used from clients without a cookie."""

    def __init__(self, app, admin):
        self.app, self.admin = app, admin

    def call(self, method, path, body=None, key=None, **options):
        client = self.app.test_client() if key else self.admin
        headers = {'X-API-Key': key} if key else {}
        if body is not None:
            options.update(data=json.dumps(body), content_type=JSON)
        return client.open(path, method=method, headers=headers, **options)

    def profile(self, refid, name='Profile', expect=201, **fields):
        r = self.call('POST', f'{BASE}/profiles', {'name': name, 'certificate_refid': refid, **fields})
        assert r.status_code == expect, r.data
        return r.get_json()['data'] if expect == 201 else r.get_json()

    def key(self, profile, name='CI', expect=201, **fields):
        r = self.call('POST', f"{BASE}/profiles/{profile['id']}/keys",
                      {'name': name, 'expires_days': 30, 'password': PASSWORD, **fields})
        assert r.status_code == expect, r.data
        return r.get_json()['data'] if expect == 201 else r.get_json()

    def sign(self, key, profile, request=None, **fields):
        """The answer of POST /sign; ``key`` None asks with the admin's session."""
        data = request_of() if request is None else request
        named = profile['id'] if isinstance(profile, dict) else profile
        return self.call('POST', f'{BASE}/sign', {
            'profile': named, 'request': base64.b64encode(data).decode(), **fields}, key=key)

    def journal(self, **filters):
        r = self.call('GET', f'{BASE}/signatures', query_string=filters)
        assert r.status_code == 200, r.data
        return r.get_json()['data']

    def update(self, profile, expect=200, **fields):
        r = self.call('PUT', f"{BASE}/profiles/{profile['id']}", fields)
        assert r.status_code == expect, r.data
        return r.get_json()


def clear(app):
    with app.app_context():
        db.session.rollback()
        hashes = [h for (h,) in db.session.query(CodeSigningProfileKey.key_hash)]
        CodeSigningProfileKey.query.delete()
        CodeSignature.query.delete()
        CodeSigningProfile.query.delete()
        if hashes:
            APIKey.query.filter(APIKey.key_hash.in_(hashes)).delete(synchronize_session=False)
        # What a regeneration leaves, and the keys a test made itself
        APIKey.query.filter(APIKey.permissions.like('%sign:code_signing%')).delete(synchronize_session=False)
        db.session.commit()
