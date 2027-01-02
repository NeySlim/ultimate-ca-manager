"""One line per code signature: written before the signature leaves, counted against the quota (#537)."""
import hashlib
import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event, text

import services.code_signing.journal as journal
from models import AuditLog, Certificate, db
from models.code_signing import CodeSignature, CodeSigningProfile
from services import code_signing
from tests.ca_scope_support import world  # noqa: F401  (fixture)
from tests.code_signing_support import BASE, Api, clear, request_of
from tests.test_approval_revoke_renew import scoped  # noqa: F401  (fixture)
from tests.test_code_signing import _configure, _row, pki  # noqa: F401  (fixture)
from tests.test_code_signing_profiles import _reason, tsa  # noqa: F401  (fixture)
from utils.datetime_utils import utc_now

pytestmark = pytest.mark.usefixtures('drop_new_users', 'drop_new_cas_and_certificates')


@pytest.fixture
def api(app, auth_client, tsa):  # noqa: F811
    clear(app)
    journal.forget_refusals()
    yield Api(app, auth_client)
    clear(app)


@pytest.fixture
def signer(api, tsa):  # noqa: F811
    made = api.profile(tsa['p256'])
    return made, api.key(made)['key']


def test_a_signature_leaves_a_whole_line(app, api, signer, tsa):  # noqa: F811
    made, key = signer
    data = api.sign(key, made, file_name='setup.exe').get_json()['data']
    line, = api.journal()
    assert line['id'] == data['id'] and line['state'] == 'signed'
    assert (line['digest'], line['digest_algorithm'], line['file_type']) == ('11' * 32, 'sha256', 'pe')
    assert line['file_name'] == 'setup.exe' and line['file_name_verified'] is False
    assert (line['profile_name'], line['key_name']) == ('Profile', 'CI')
    assert line['certificate_serial'] == data['certificate_serial'] and len(line['certificate_sha256']) == 64
    assert line['timestamp_serial'] == data['timestamp_serial'] and line['timestamp_time'] and line['client_ip']
    assert api.call('GET', f"{BASE}/signatures/{line['id']}").get_json()['data'] == line
    assert api.call('GET', f'{BASE}/signatures/999999').status_code == 404
    with app.app_context():
        assert AuditLog.query.filter_by(action='code_signed', resource_id=str(line['id'])).count() == 1


def test_the_journal_is_searched(api, tsa):  # noqa: F811
    one, two = api.profile(tsa['p256'], 'One'), api.profile(tsa['p384'], 'Two')
    first = api.sign(api.key(one, 'ci-one')['key'], one, request_of(value=b'\x22' * 32)).get_json()['data']
    second = api.sign(api.key(two, 'ci-two')['key'], two).get_json()['data']
    def found(**filters):
        return [row['id'] for row in api.journal(**filters)]
    assert found() == [second['id'], first['id']]
    assert found(digest='22' * 32) == found(digest=':'.join(['22'] * 32).upper()) == [first['id']]
    assert found(profile='Two') == found(key='ci-two') == [second['id']]
    assert found(certificate=tsa['p256']) == found(certificate=first['certificate_serial']) == [first['id']]
    assert found(certificate=first['certificate_sha256']) == [first['id']]
    assert found(since='2100-01-01T00:00:00Z') == [] == found(until='2000-01-01')
    assert found(state='pending') == []
    assert found(per_page=1, page=2) == [first['id']]
    r = api.call('GET', f'{BASE}/signatures', query_string={'per_page': 1})
    assert r.get_json()['meta']['total'] == 2


@pytest.mark.parametrize('filters', [{'digest': 'zz'}, {'since': 'yesterday'}, {'state': 'x'}, {'profil': 'One'}])
def test_a_filter_it_cannot_read_is_refused(api, filters):
    assert api.call('GET', f'{BASE}/signatures', query_string=filters).status_code == 400


def test_names_outlive_the_profile_and_the_key(app, api, signer):
    made, key = signer
    assert api.sign(key, made).status_code == 200
    api.call('DELETE', f"{BASE}/profiles/{made['id']}")
    again = api.profile(made['certificate']['refid'], 'Profile')
    line, = api.journal()
    assert (line['profile_name'], line['key_name'], line['profile_id']) == ('Profile', 'CI', None)
    assert again['quota_used'] == 0


def test_the_audit_retention_never_empties_it(app, api, signer):
    from services.retention_service import cleanup_audit_logs
    made, key = signer
    assert api.sign(key, made).status_code == 200
    with app.app_context():
        CodeSignature.query.update({'requested_at': utc_now() - timedelta(days=4000)})
        db.session.commit()
        cleanup_audit_logs(30)
        assert CodeSignature.query.count() == 1


# ---- The quota --------------------------------------------------------------------

def test_the_quota_answers_429_and_when_to_come_back(app, api, signer):
    made, key = signer
    api.update(made, hourly_quota=2)
    assert [api.sign(key, made).status_code for _ in range(3)] == [200, 200, 429]
    r = api.sign(key, made)
    assert _reason(r) == 'quota' and 3500 <= int(r.headers['Retry-After']) <= 3600
    assert len(api.journal()) == 2
    with app.app_context():
        oldest = CodeSignature.query.order_by(CodeSignature.id).first()
        oldest.requested_at = utc_now() - timedelta(minutes=59)
        db.session.commit()
    assert int(api.sign(key, made).headers['Retry-After']) <= 60
    with app.app_context():
        CodeSignature.query.order_by(CodeSignature.id).first().requested_at = utc_now() - timedelta(minutes=61)
        db.session.commit()
    assert api.sign(key, made).status_code == 200


def test_a_refusal_costs_nothing(app, api, signer, monkeypatch):
    made, key = signer
    api.update(made, hourly_quota=1)
    assert api.sign(key, made, request_of('pe', 'sha512')).status_code == 403
    with app.app_context():
        _configure(tsa_enabled='false')
    # Known in advance: no line is opened, which another request would count meanwhile
    with monkeypatch.context() as patch:
        patch.setattr(journal, 'reserve', lambda *a, **k: pytest.fail('a line was opened'))
        assert api.sign(key, made).status_code == 503
    with app.app_context():
        _configure(tsa_enabled='true')
    assert api.sign(key, made).status_code == 200


def _lines(**rows):
    """{file: (signed, pending)} lines, written straight in the journal."""
    for name, counts in rows.items():
        for state, count in zip(('signed', 'pending'), counts, strict=True):
            db.session.add_all(CodeSignature(
                refid=str(uuid.uuid4()), state=state, requested_at=utc_now(), profile_name=name, key_name=f'key {name}',
                file_type='pe', digest_algorithm='sha256', digest='ab' * 32) for _ in range(count))
    db.session.commit()


def test_the_journal_counts_what_was_signed_and_what_may_have_been(app, api, signer):
    """Over every line the filters keep, not the page; for one read more, whatever their number."""
    with app.app_context():
        _lines(one=(4, 2), two=(1, 0), three=(0, 3))
    for filters, wanted in (({}, (5, 5)), ({'profile': 'one'}, (4, 2)), ({'key': 'key two'}, (1, 0)),
                            ({'profile': 'three'}, (0, 3)), ({'state': 'signed'}, (5, 0)),
                            ({'state': 'pending', 'profile': 'one'}, (0, 2)), ({'profile': 'nobody'}, (0, 0))):
        asked = []
        with app.app_context():
            engine = db.engine

        def note(_conn, _cursor, statement, parameters, *_):
            if 'FROM code_signatures' in statement:
                asked.append((statement, parameters))
        event.listen(engine, 'before_cursor_execute', note)
        try:
            r = api.call('GET', f'{BASE}/signatures', query_string={**filters, 'per_page': 1}).get_json()
        finally:
            event.remove(engine, 'before_cursor_execute', note)
        meta = r['meta']
        assert (meta['signed'], meta['pending'], meta['total']) == (*wanted, sum(wanted)), filters
        assert len(asked) <= 3, asked  # the total, the page, and the unfinished lines
        if engine.dialect.name == 'sqlite':
            statement, parameters = asked[-1]
            with engine.connect() as conn:
                plan = ' '.join(row[3] for row in conn.exec_driver_sql(f'EXPLAIN QUERY PLAN {statement}', parameters))
            assert 'USING INDEX' in plan or 'USING COVERING INDEX' in plan, plan


def test_an_account_limited_to_some_cas_counts_the_whole_journal(app, api, signer, tsa, world):  # noqa: F811
    """read:code_signing is given whole or not at all (#464): limits on other permissions cut nothing here."""
    made, key = signer
    assert api.sign(key, made).status_code == 200
    with app.app_context():
        _lines(one=(2, 1), two=(0, 2))
    elsewhere = world.ca()
    role = world.role(['read:code_signing'], ['read:certificates', 'read:cas'], [elsewhere])
    client, held = world.login(world.user(custom_role=role))
    assert 'read:certificates' not in held['permissions'] and held['permissions'].count('read:code_signing') == 1
    for filters, wanted in (({}, (3, 3)), ({'profile': 'one'}, (2, 1)), ({'state': 'pending'}, (0, 3)),
                            ({'certificate': tsa['p256']}, (1, 0))):
        seen, whole = (c.get(f'{BASE}/signatures', query_string=filters).get_json() for c in (client, api.admin))
        assert seen == whole, filters
        assert (seen['meta']['signed'], seen['meta']['pending'], len(seen['data'])) == (*wanted, sum(wanted)), filters
    role = world.role([], ['read:certificates', 'read:cas'], [elsewhere])
    client, _held = world.login(world.user(custom_role=role))
    assert client.get(f'{BASE}/signatures').status_code == 403


@pytest.mark.parametrize('change', ['enabled', 'certificate_refid'])
def test_a_profile_changed_since_it_was_read_signs_nothing(app, api, signer, tsa, monkeypatch, change):  # noqa: F811
    """Each guard under the lock: the request read the profile before the change, and would sign after it."""
    made, key = signer
    value = {'enabled': False, 'certificate_refid': tsa['p384']}[change]
    checked = code_signing.timestamp_authority

    def then_changed():
        with db.engine.connect() as other:
            other.execute(CodeSigningProfile.__table__.update().values({change: value}))
            other.commit()
        return checked()
    monkeypatch.setattr(code_signing, 'timestamp_authority', then_changed)
    monkeypatch.setattr(code_signing, 'sign_code', lambda *a, **k: pytest.fail('it signed'))
    r = api.sign(key, made)
    assert r.status_code == 409 and _reason(r) == 'profile_changed'
    assert api.journal() == []


def test_a_timestamp_that_fails_after_the_signature_gives_the_place_back(api, signer, monkeypatch):
    made, key = signer
    api.update(made, hourly_quota=1)

    def fails(*_args, **_options):
        raise code_signing.TimestampFailed('failed', 'The timestamp service did not issue a timestamp')
    with monkeypatch.context() as patch:
        patch.setattr(code_signing, 'timestamp_signature', fails)
        r = api.sign(key, made)
    assert r.status_code == 503 and 'signature' not in (r.get_json().get('data') or {})
    assert api.journal() == []
    assert api.sign(key, made).status_code == 200


@pytest.fixture
def two_connections(app, tmp_path, monkeypatch):
    """The journal on a database where each thread has its own connection: PostgreSQL, or a SQLite file in
    WAL as installed (the one of the suite is in memory, on a single connection). Returns a new profile's id."""
    from types import SimpleNamespace
    from sqlalchemy import create_engine
    from sqlalchemy.orm import scoped_session, sessionmaker
    values = dict(name='Race', certificate_refid='race', digest_algorithms='[]', file_types='[]', hourly_quota=1)
    with app.app_context():
        clear(app)
        if db.engine.dialect.name == 'postgresql':
            db.session.add(CodeSigningProfile(**values))
            db.session.commit()
            yield db
            clear(app)
            return
        engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}")
        with engine.begin() as conn:
            conn.execute(text('PRAGMA journal_mode=WAL'))
            for model in (CodeSigningProfile, CodeSignature):
                model.__table__.create(conn)
        session = scoped_session(sessionmaker(engine))
        session.add(CodeSigningProfile(**values))
        session.commit()
        monkeypatch.setattr(journal, 'db', SimpleNamespace(engine=engine, session=session))
        yield journal.db
        session.remove()
        engine.dispose()


def test_two_connections_never_pass_the_quota(app, two_connections, monkeypatch):
    """The second one waits for the first one's line, or both count zero and both sign."""
    base = two_connections
    profile_id = base.session.query(CodeSigningProfile.id).scalar()
    base.session.remove()
    both_counted = threading.Barrier(2)
    counted = journal._signed_since

    def count_then_wait(*args):
        rows = counted(*args)
        try:
            both_counted.wait(timeout=1.5)
        except threading.BrokenBarrierError:
            pass
        return rows
    monkeypatch.setattr(journal, '_signed_since', count_then_wait)
    answers = []

    def ask():
        with app.app_context():
            try:
                journal.reserve(profile_id, file_type='pe', digest_algorithm='sha256', digest='ab' * 32)
                answers.append('reserved')
            except journal.QuotaReached:
                answers.append('refused')
            finally:
                base.session.remove()
    threads = [threading.Thread(target=ask) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(answers) == ['refused', 'reserved']
    assert base.session.query(CodeSignature).count() == 1


# ---- No signature without its line ------------------------------------------------

def test_nothing_is_locked_while_it_signs(app, api, signer, monkeypatch):
    made, key = signer
    signed = code_signing.sign_code
    written = []

    def sign_while_another_writes(*args, **options):
        with db.engine.connect() as other:
            if other.dialect.name == 'postgresql':
                other.execute(text("SET LOCAL lock_timeout = '1s'"))
            else:
                other.execute(text('PRAGMA busy_timeout = 1000'))
            written.append(other.execute(text('UPDATE code_signing_profiles SET updated_by = NULL')).rowcount)
            written.append(other.execute(text("SELECT state FROM code_signatures")).scalar())
            other.commit()
        return signed(*args, **options)
    monkeypatch.setattr(code_signing, 'sign_code', sign_while_another_writes)
    assert api.sign(key, made).status_code == 200
    assert written == [1, 'pending']


class _DatabaseGone(Exception):
    pass


def _fails_on(app, statement):
    """Make the database refuse the statements starting with *statement*; returns the undo."""
    def refuse(_conn, _cursor, sql, *_rest):
        if sql.strip().upper().startswith(statement):
            raise _DatabaseGone(sql)
    with app.app_context():
        engine = db.engine
    event.listen(engine, 'before_cursor_execute', refuse)
    return lambda: event.remove(engine, 'before_cursor_execute', refuse)


def test_a_database_lost_before_the_answer_gives_no_signature(app, api, signer):
    made, key = signer
    undo = _fails_on(app, 'UPDATE CODE_SIGNATURES')
    try:
        r = api.sign(key, made, file_name='lost.exe')
    finally:
        undo()
    assert r.status_code == 503 and _reason(r) == 'journal'
    assert 'signature' not in (r.get_json().get('data') or {})
    line, = api.journal()
    assert (line['state'], line['file_name']) == ('pending', 'lost.exe')
    assert line['certificate_sha256'] and line['completed_at'] is None
    assert [row['id'] for row in api.journal(state='pending')] == [line['id']]


def test_a_line_that_cannot_be_opened_means_no_signature_is_made(app, api, signer, monkeypatch):
    made, key = signer
    asked = []
    monkeypatch.setattr(code_signing, 'sign_code', lambda *a, **k: asked.append(a))
    undo = _fails_on(app, 'INSERT INTO CODE_SIGNATURES')
    try:
        r = api.sign(key, made)
    finally:
        undo()
    assert r.status_code == 503 and asked == [] and api.journal() == []


def test_an_unexpected_failure_keeps_the_line_open(app, api, signer, monkeypatch):
    made, key = signer

    def breaks(*_args, **_options):
        raise RuntimeError('secret detail')
    monkeypatch.setattr(code_signing, 'sign_code', breaks)
    r = api.sign(key, made)
    assert r.status_code == 500 and 'secret' not in r.get_data(as_text=True)
    assert [row['state'] for row in api.journal()] == ['pending']


# ---- Refusals in the audit --------------------------------------------------------

def _refusals(app):
    with app.app_context():
        return [row.details for row in AuditLog.query.filter_by(action='code_signing_refused').order_by(AuditLog.id)]


def test_a_refusal_is_audited_once_for_a_key_that_insists(app, api, tsa, monkeypatch):  # noqa: F811
    made = api.profile(tsa['p256'])
    created = api.key(made)
    key = created['key']
    api.update(made, enabled=False)
    start = len(_refusals(app))
    for number in range(6):
        assert api.sign(key, made).status_code == 403
        # Limited by the reference of the key: another name is not another key
        api.call('PATCH', f"/api/v2/account/apikeys/{created['id']}", {'name': f'name {number}'})
    new = _refusals(app)[start:]
    assert len(new) == 1 and 'profile_disabled' in new[0] and created['key_reference'] in new[0]
    # Another reason is another entry; later, the same one is written again with what was left out
    api.sign(key, 'Nobody')
    assert 'not_linked' in _refusals(app)[-1]
    clock = journal._clock
    monkeypatch.setattr(journal, '_clock', lambda: clock() + journal.REFUSAL_INTERVAL + 1)
    api.sign(key, made)
    assert '5 more' in _refusals(app)[-1]
    assert len(_refusals(app)) == start + 3


# ---- What a revocation reaches ----------------------------------------------------

def test_a_revocation_says_how_many_files_it_reaches(app, api, tsa):  # noqa: F811
    with app.app_context():
        refid = _row(tsa)
        cert_id = Certificate.query.filter_by(refid=refid).one().id
    made = api.profile(refid)
    key = api.key(made)['key']
    for value in (b'\x01', b'\x02'):
        assert api.sign(key, made, request_of(value=value * 32)).status_code == 200
    with app.app_context():
        first = CodeSignature.query.order_by(CodeSignature.id).first()
        first.timestamp_time = first.requested_at = utc_now() - timedelta(days=3)
        db.session.commit()
    r = api.call('POST', f'/api/v2/certificates/{cert_id}/revoke', {'reason': 'keyCompromise'})
    assert r.status_code == 200, r.data
    told = r.get_json()['data']['code_signatures']
    assert (told['count'], told['pending']) == (2, 0) and told['first_at'] < told['last_at']
    assert '2 files were signed with it since' in r.get_json()['message'] and 'may' not in r.get_json()['message']


@pytest.mark.parametrize('signed, maybe, said', [
    (1, 1, '1 file was signed with it, and 1 more may have been, since'),
    (0, 2, '2 files may have been signed with it since')])
def test_an_unfinished_line_is_not_a_signed_file(app, api, tsa, signed, maybe, said):  # noqa: F811
    with app.app_context():
        refid = _row(tsa)
        cert_id = Certificate.query.filter_by(refid=refid).one().id
    made = api.profile(refid)
    key = api.key(made)['key']
    for number in range(signed + maybe):
        undo = _fails_on(app, 'UPDATE CODE_SIGNATURES') if number >= signed else lambda: None
        try:
            api.sign(key, made)
        finally:
            undo()
    assert api.call('GET', f"{BASE}/profiles/{made['id']}").get_json()['data']['quota_used'] == signed + maybe
    r = api.call('POST', f'/api/v2/certificates/{cert_id}/revoke', {'reason': 'superseded'}).get_json()
    assert (r['data']['code_signatures']['count'], r['data']['code_signatures']['pending']) == (signed, maybe)
    assert said in r['message'], r['message']


def test_an_approved_revocation_says_it_too(app, api, tsa, create_user, scoped):  # noqa: F811
    from models import CA
    from tests.test_approval_revoke_renew import _json, _login, _policy
    with app.app_context():
        refid = _row(tsa)
        cert_id = Certificate.query.filter_by(refid=refid).one().id
        ca_id = CA.query.filter_by(refid=tsa['cas']['issuing']).one().id
    made = api.profile(refid)
    assert api.sign(api.key(made)['key'], made).status_code == 200
    scoped.policies.append(_policy(app, ca_id, 'cs-approved', ['revocation']))
    operator, _user = _login(app, create_user)
    asked = _json(operator, 'post', f'/api/v2/certificates/{cert_id}/revoke', {'reason': 'superseded'}).get_json()
    r = api.call('POST', f"/api/v2/approvals/{asked['data']['approval_id']}/approve", {'comment': 'ok'})
    assert r.status_code == 200 and r.get_json()['data']['certificate']['code_signatures']['count'] == 1, r.data


def test_a_certificate_that_signed_nothing_says_nothing(app, api, tsa):  # noqa: F811
    with app.app_context():
        cert_id = Certificate.query.filter_by(refid=_row(tsa)).one().id
    r = api.call('POST', f'/api/v2/certificates/{cert_id}/revoke', {'reason': 'superseded'})
    assert r.get_json()['data']['code_signatures'] is None and 'signed with it' not in r.get_json()['message']


def test_the_bulk_revocation_says_it_too(app, api, tsa):  # noqa: F811
    with app.app_context():
        refid = _row(tsa)
        cert_id = Certificate.query.filter_by(refid=refid).one().id
    made = api.profile(refid)
    assert api.sign(api.key(made)['key'], made).status_code == 200
    r = api.call('POST', '/api/v2/certificates/bulk/revoke', {'ids': [cert_id], 'reason': 'superseded'})
    assert r.status_code == 200 and r.get_json()['data']['code_signatures']['count'] == 1, r.data


def test_the_digest_of_the_certificate_is_the_one_shown_by_tools(app, api, signer, tsa):  # noqa: F811
    import base64
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    made, key = signer
    api.sign(key, made)
    with app.app_context():
        crt = Certificate.query.filter_by(refid=tsa['p256']).one().crt
    der = x509.load_pem_x509_certificate(base64.b64decode(crt)).public_bytes(Encoding.DER)
    assert api.journal()[0]['certificate_sha256'] == hashlib.sha256(der).hexdigest()
