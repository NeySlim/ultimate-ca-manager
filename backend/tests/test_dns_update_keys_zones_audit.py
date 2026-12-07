"""Key store, zone index and audit sink of the DNS UPDATE listener.

Test names start with an ID: the letter says what is tested (M message, E EDNS,
T transport, S TSIG, U UPDATE, Q query and SOA discovery, R expected values,
K keys, N server, logs and security, F regression of a fixed defect). The
scenarios are in docs/testing/ACME-PROXY-DNS-UPDATE.md.
Test names have the form ``test_<ID>_<what>_pos`` and ``_neg``.
"""
import base64
import json
import logging
import uuid
from datetime import datetime
from tests.own_thread import on_this_thread
from tests.seeded_rows import delete_client_accounts

import dns.name
import pytest
from sqlalchemy import event

RAW_SECRET = bytes(range(1, 33))
B64_SECRET = base64.b64encode(RAW_SECRET).decode('ascii')


@pytest.fixture
def env(app):
    from models import db
    from models.acme_client_account import AcmeClientAccount
    from models.acme_dns_update import AcmeDnsUpdateKey
    from models.acme_models import AcmeEabCredential, AcmeDomain, DnsProvider

    with app.app_context():
        for model in (AcmeDnsUpdateKey, AcmeDomain):
            model.query.delete()
        db.session.commit()
        created = {'accounts': [], 'creds': [], 'acme_accounts': []}

        class Env:
            pass

        e = Env()
        e.db = db
        e.app = app

        def make_account(enabled=True):
            a = AcmeClientAccount(directory_url='https://u.example/dir', label=f't-{uuid.uuid4().hex[:8]}',
                                  email='t@example.com', proxy_enabled=enabled)
            db.session.add(a)
            db.session.commit()
            created['accounts'].append(a.id)
            return a.id

        def make_key(account_id, name=None, status='active', algorithm='hmac-sha256',
                     eab_credential_id=None, eab_bound=False):
            k = AcmeDnsUpdateKey(acme_client_account_id=account_id,
                                 eab_credential_id=eab_credential_id,
                                 eab_bound=eab_bound,
                                 name=name or f'k{uuid.uuid4().hex[:8]}.example.',
                                 algorithm=algorithm, status=status)
            k.secret = B64_SECRET
            db.session.add(k)
            db.session.commit()
            return k

        def make_cred(status='used', used_by='acct-1'):
            c = AcmeEabCredential(kid=f'kid-{uuid.uuid4().hex[:8]}', status=status,
                                  used_by_account_id=used_by)
            c.hmac_key_b64 = B64_SECRET
            db.session.add(c)
            db.session.commit()
            created['creds'].append(c.id)
            return c.id

        def make_domain(name):
            p = DnsProvider.query.first()
            if p is None:
                p = DnsProvider(name=f'dnsupd-test-provider-{uuid.uuid4().hex[:8]}', provider_type='cloudflare')
                db.session.add(p)
                db.session.commit()
            db.session.add(AcmeDomain(domain=name, dns_provider_id=p.id))
            db.session.commit()

        class SqlCounter:
            def __init__(self):
                self.n = 0

            def __enter__(self):
                self._spy = on_this_thread(self._hit)
                event.listen(db.engine, 'before_cursor_execute', self._spy)
                return self

            def __exit__(self, *a):
                event.remove(db.engine, 'before_cursor_execute', self._spy)

            def _hit(self, conn, cursor, statement, *args, **kw):
                self.last = statement
                self.n += 1

        e.make_account, e.make_key, e.make_cred = make_account, make_key, make_cred
        e.make_domain, e.SqlCounter = make_domain, SqlCounter
        yield e
        db.session.rollback()
        AcmeDnsUpdateKey.query.delete()
        AcmeDomain.query.delete()
        AcmeEabCredential.query.filter(AcmeEabCredential.id.in_(created['creds'])).delete(
            synchronize_session=False)
        delete_client_accounts(AcmeClientAccount.query.filter(AcmeClientAccount.id.in_(created['accounts'])), synchronize_session=False)
        db.session.commit()


def _n(text):
    return dns.name.from_text(text)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ---------------------------------------------------------------- key material

def test_K7_valid_secret_gives_material_pos(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account())
    m = KeyStore().lookup(_n(k.name))
    assert m is not None and m.secret == RAW_SECRET and m.key_id == k.id


def test_K7_corrupt_secret_is_skipped_neg(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account())
    k._secret = 'gAAAAA-not-a-valid-fernet-token'
    env.db.session.commit()
    assert KeyStore().lookup(_n(k.name)) is None


def test_K7_non_base64_secret_is_skipped_neg(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account())
    k.secret = '!!!not base64!!!'
    env.db.session.commit()
    assert KeyStore().lookup(_n(k.name)) is None


def test_K7_disallowed_algorithm_is_skipped_neg(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account(), algorithm='hmac-md5.sig-alg.reg.int')
    assert KeyStore().lookup(_n(k.name)) is None


# ---------------------------------------------------------------- credential scope

def _scope_for(env, cred_id):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account(), eab_credential_id=cred_id)
    store = KeyStore()
    assert store.lookup(_n(k.name)) is not None  # still valid for TSIG
    return k, store.scope(k.id)


def test_K8_used_credential_scope_allows_pos(env):
    k, scope = _scope_for(env, env.make_cred('used', 'acct-1'))
    assert scope.allows(k.acme_client_account_id, 'acct-1')


def test_K8_other_account_denied_neg(env):
    k, scope = _scope_for(env, env.make_cred('used', 'acct-1'))
    assert not scope.allows(k.acme_client_account_id, 'acct-2')
    assert not scope.allows(k.acme_client_account_id + 1, 'acct-1')


def test_K8_unused_credential_matches_nothing_neg(env):
    k, scope = _scope_for(env, env.make_cred('active', None))
    assert scope.eab_bound and scope.eab_account_id is None
    assert not scope.allows(k.acme_client_account_id, 'acct-1')


def test_K8_active_credential_with_account_matches_nothing_neg(env):
    k, scope = _scope_for(env, env.make_cred('active', 'acct-1'))
    assert not scope.allows(k.acme_client_account_id, 'acct-1')


def test_K8_used_credential_without_account_matches_nothing_neg(env):
    k, scope = _scope_for(env, env.make_cred('used', None))
    assert not scope.allows(k.acme_client_account_id, 'acct-1')
    assert not scope.allows(k.acme_client_account_id, None)


@pytest.mark.sqlite_only(reason='leaves a dangling credential id with PRAGMA foreign_keys=OFF')
def test_K8_deleted_credential_matches_nothing_neg(env):
    from models.acme_models import AcmeEabCredential
    from sqlalchemy import text
    cred_id = env.make_cred('used', 'acct-1')
    k = env.make_key(env.make_account(), eab_credential_id=cred_id)
    env.db.session.execute(text('PRAGMA foreign_keys=OFF'))
    env.db.session.execute(text('DELETE FROM acme_eab_credentials WHERE id=:i'), {'i': cred_id})
    env.db.session.commit()
    from services.acme.dns_update.keys import KeyStore
    store = KeyStore()
    assert store.lookup(_n(k.name)) is not None
    scope = store.scope(k.id)
    assert not scope.allows(k.acme_client_account_id, 'acct-1')
    assert AcmeEabCredential.query.get(cred_id) is None


def test_K8_row_without_account_never_allowed_neg(env):
    k, scope = _scope_for(env, env.make_cred('used', 'acct-1'))
    assert not scope.allows(k.acme_client_account_id, None)
    assert not scope.allows(k.acme_client_account_id, '')
    assert not scope.allows(None, 'acct-1')


def test_K8_unbound_key_allows_any_client_account_of_proxy_account_pos(env):
    from services.acme.dns_update.keys import KeyScope
    s = KeyScope(5, False, None)
    assert s.allows(5, None) and s.allows(5, 'x')
    assert not s.allows(6, 'x')


# ---------------------------------------------------------------- active keys

def test_K9_active_key_of_enabled_account_pos(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account(True))
    assert KeyStore().lookup(_n(k.name)) is not None


def test_K9_proxy_disabled_account_neg(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account(False))
    assert KeyStore().lookup(_n(k.name)) is None


def test_K9_deleted_account_row_neg(env):
    from services.acme.dns_update.keys import KeyStore
    from sqlalchemy import text
    acc = env.make_account(True)
    k = env.make_key(acc)
    name = k.name  # PostgreSQL cascades the delete to the key row
    env.db.session.execute(text('DELETE FROM acme_client_accounts WHERE id=:i'), {'i': acc})
    env.db.session.commit()
    assert KeyStore().lookup(_n(name)) is None


def test_K9_revoked_key_neg(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account(True), status='revoked')
    assert KeyStore().lookup(_n(k.name)) is None


def test_S13_lookup_is_case_insensitive_pos(env):
    from services.acme.dns_update.keys import KeyStore
    k = env.make_key(env.make_account(), name='key1.example.')
    assert KeyStore().lookup(_n('KEY1.Example.')).key_id == k.id


def test_S13_other_name_not_found_neg(env):
    from services.acme.dns_update.keys import KeyStore
    env.make_key(env.make_account(), name='key1.example.')
    assert KeyStore().lookup(_n('key2.example.')) is None


# ---------------------------------------------------------------- cache

def test_F1_warm_cache_runs_no_sql_pos(env):
    from services.acme.dns_update.keys import KeyStore
    from services.acme.dns_update.zones import ZoneIndex
    k = env.make_key(env.make_account(), name='warm.example.')
    env.make_domain('example.com')
    kid = k.id
    store, zi = KeyStore(), ZoneIndex()
    assert store.lookup(_n(k.name)) and zi.is_authoritative(_n('example.com.'))
    with env.SqlCounter() as c:
        for i in range(1000):
            store.lookup(_n('warm.example.'))
            store.lookup(_n(f'unknown{i}.example.'))
            zi.is_authoritative(_n('example.com.'))
            zi.is_authoritative(_n(f'x{i}.example.com.'))
        store.scope(kid)
    assert c.n == 0, c.last


def test_F1_cold_cache_runs_sql_neg(env):
    from services.acme.dns_update.keys import KeyStore
    env.make_key(env.make_account(), name='cold.example.')
    with env.SqlCounter() as c:
        KeyStore().lookup(_n('cold.example.'))
    assert c.n > 0


def test_F2_invalidate_reloads_pos(env):
    from services.acme.dns_update.keys import KeyStore
    store = KeyStore()
    assert store.lookup(_n('late.example.')) is None
    env.make_key(env.make_account(), name='late.example.')
    assert store.lookup(_n('late.example.')) is None  # still cached
    store.invalidate()
    assert store.lookup(_n('late.example.')) is not None


def test_F2_revocation_visible_after_invalidate_pos(env):
    from services.acme.dns_update import keys as keys_mod
    k = env.make_key(env.make_account(), name='rev.example.')
    store = keys_mod.KeyStore()
    assert store.lookup(_n(k.name)) is not None
    k.status = 'revoked'
    env.db.session.commit()
    assert store.lookup(_n(k.name)) is not None  # not yet
    store.invalidate()
    assert store.lookup(_n(k.name)) is None
    assert callable(keys_mod.invalidate_keys)


def test_F2_invalidate_keys_helper_resets_singleton_pos(env):
    from services.acme.dns_update.keys import key_store, invalidate_keys
    k = env.make_key(env.make_account(), name='single.example.')
    key_store.invalidate()
    assert key_store.lookup(_n(k.name)) is not None
    k.status = 'revoked'
    env.db.session.commit()
    invalidate_keys()
    assert key_store.lookup(_n(k.name)) is None
    key_store.invalidate()


def _restore_purge(name):
    # Only the registered purge: invalidate_after_restore() would also revoke
    # every session of the shared test database.
    from services.backup.restore.invalidate import CACHE_PURGES
    return dict(CACHE_PURGES).get(name)


def test_F2_restore_drops_the_listener_caches_pos(env):
    """A key or zone that a restore removed stops working at once (no 30 s wait)."""
    from models.acme_dns_update import AcmeDnsUpdateKey
    from models.acme_models import AcmeDomain
    from services.acme.dns_update.keys import key_store
    from services.acme.dns_update.zones import zone_index
    k = env.make_key(env.make_account(), name='restored-away.example.')
    env.make_domain('restored-away.example')
    key_store.invalidate()
    zone_index.invalidate()
    assert key_store.lookup(_n(k.name)) is not None
    assert zone_index.is_authoritative(_n('restored-away.example.'))
    # What the restore does to the rows: replaced, here simply gone.
    AcmeDnsUpdateKey.query.filter_by(name=k.name).delete()
    AcmeDomain.query.filter_by(domain='restored-away.example').delete()
    env.db.session.commit()
    _restore_purge('acme_dns_update')()
    assert key_store.lookup(_n(k.name)) is None
    assert not zone_index.is_authoritative(_n('restored-away.example.'))


def test_F2_without_the_restore_purge_the_key_cache_survives_neg(env):
    """The purge is what drops the key: without it the warm cache still answers."""
    from models.acme_dns_update import AcmeDnsUpdateKey
    from services.acme.dns_update.keys import key_store
    assert _restore_purge('acme_dns_update') is not None
    k = env.make_key(env.make_account(), name='survives.example.')
    key_store.invalidate()
    assert key_store.lookup(_n(k.name)) is not None
    AcmeDnsUpdateKey.query.filter_by(name=k.name).delete()
    env.db.session.commit()
    assert key_store.lookup(_n(k.name)) is not None  # stale until max age
    key_store.invalidate()


def test_F2_revocation_visible_after_max_age_pos(env):
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account(), name='aged.example.')
    store = KeyStore(max_age_s=30.0, clock=clock)
    assert store.lookup(_n(k.name)) is not None
    k.status = 'revoked'
    env.db.session.commit()
    clock.t += 29
    assert store.lookup(_n(k.name)) is not None
    clock.t += 2
    assert store.lookup(_n(k.name)) is None


def test_F3_db_error_keeps_previous_cache_pos(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account(), name='keep.example.')
    store = KeyStore(max_age_s=30.0, clock=clock)
    assert store.lookup(_n(k.name)) is not None

    def boom():
        raise RuntimeError('db down')
    monkeypatch.setattr(KeyStore, '_load', staticmethod(boom))
    clock.t += 100
    assert store.lookup(_n(k.name)) is not None


def test_F3_db_error_on_first_load_finds_nothing_neg(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore

    def boom():
        raise RuntimeError('db down')
    monkeypatch.setattr(KeyStore, '_load', staticmethod(boom))
    assert KeyStore().lookup(_n('any.example.')) is None


def _failing_load(monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError('db down')
    monkeypatch.setattr(KeyStore, '_load', staticmethod(boom))
    return calls


def test_B1_failing_reload_after_invalidate_fails_closed_pos(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account(), name='revoked-now.example.')
    store = KeyStore(clock=clock)
    assert store.lookup(_n(k.name)) is not None
    _failing_load(monkeypatch)
    store.invalidate()
    assert store.lookup(_n(k.name)) is None
    assert store.scope(k.id) is None


def test_B1_failing_reload_after_expiry_keeps_cache_neg(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account(), name='kept.example.')
    store = KeyStore(max_age_s=30.0, clock=clock)
    assert store.lookup(_n(k.name)) is not None
    _failing_load(monkeypatch)
    clock.t += 31  # expiry only, no invalidate()
    assert store.lookup(_n(k.name)) is not None
    assert store.scope(k.id) is not None


def test_B1_dirty_cache_stays_closed_within_retry_window_pos(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account(), name='dirty.example.')
    store = KeyStore(clock=clock)
    assert store.lookup(_n(k.name)) is not None
    calls = _failing_load(monkeypatch)
    store.invalidate()
    assert store.lookup(_n(k.name)) is None
    store.invalidate()  # a second invalidation clears the retry time (D3a)
    assert store.lookup(_n(k.name)) is None  # still fail closed
    assert len(calls) == 2


def test_B1_dirty_cache_recovers_when_db_is_back_pos(env, monkeypatch):
    from services.acme.dns_update import keys as keys_mod
    clock = Clock()
    k = env.make_key(env.make_account(), name='back.example.')
    store = keys_mod.KeyStore(clock=clock)
    assert store.lookup(_n(k.name)) is not None
    with monkeypatch.context() as m:
        m.setattr(keys_mod.KeyStore, '_load',
                  staticmethod(lambda: (_ for _ in ()).throw(RuntimeError('x'))))
        store.invalidate()
        assert store.lookup(_n(k.name)) is None
    clock.t += keys_mod._RETRY_S + 0.1
    assert store.lookup(_n(k.name)) is not None


def test_B1_retry_is_spaced_by_retry_interval_pos(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore, _RETRY_S
    clock = Clock()
    store = KeyStore(clock=clock)
    store.invalidate()
    calls = _failing_load(monkeypatch)
    store.lookup(_n('a.example.'))
    clock.t += _RETRY_S / 2
    store.lookup(_n('a.example.'))
    assert len(calls) == 1
    clock.t += _RETRY_S
    store.lookup(_n('a.example.'))
    assert len(calls) == 2


def test_B1_retry_after_expiry_uses_retry_interval_not_max_age_pos(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore, _RETRY_S
    clock = Clock()
    k = env.make_key(env.make_account(), name='exp.example.')
    store = KeyStore(max_age_s=30.0, clock=clock)
    assert store.lookup(_n(k.name)) is not None
    calls = _failing_load(monkeypatch)
    clock.t += 31
    store.lookup(_n(k.name))
    clock.t += _RETRY_S + 0.1
    store.lookup(_n(k.name))
    assert len(calls) == 2


def test_B1_first_load_failure_does_not_hit_db_per_lookup_neg(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    store = KeyStore(clock=Clock())
    calls = _failing_load(monkeypatch)
    for i in range(50):
        assert store.lookup(_n(f'x{i}.example.')) is None
    assert len(calls) == 1


def test_B1_one_warning_per_failed_attempt_pos(env, monkeypatch, caplog):
    from services.acme.dns_update.keys import KeyStore, _RETRY_S
    clock = Clock()
    store = KeyStore(clock=clock)
    _failing_load(monkeypatch)
    with caplog.at_level(logging.WARNING):
        for _ in range(20):
            store.lookup(_n('w.example.'))
        clock.t += _RETRY_S + 0.1
        for _ in range(20):
            store.lookup(_n('w.example.'))
    warnings = [r for r in caplog.records if 'key reload failed' in r.getMessage()]
    assert len(warnings) == 2


def test_D3a_invalidate_inside_retry_window_reloads_at_once_pos(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account(), name='d3a.example.')
    store = KeyStore(max_age_s=30.0, clock=clock)
    assert store.lookup(_n(k.name)) is not None
    with monkeypatch.context() as m:
        m.setattr(KeyStore, '_load', staticmethod(
            lambda: (_ for _ in ()).throw(RuntimeError('x'))))
        clock.t += 31  # ordinary expiry: failure, cache kept, not dirty
        assert store.lookup(_n(k.name)) is not None
    clock.t += 0.5  # inside the retry window
    store.invalidate()
    assert store.lookup(_n(k.name)) is not None  # reloaded with a healthy DB


def test_D3a_invalidate_with_failing_db_empties_cache_neg(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account(), name='d3an.example.')
    store = KeyStore(max_age_s=30.0, clock=clock)
    assert store.lookup(_n(k.name)) is not None
    _failing_load(monkeypatch)
    clock.t += 31
    assert store.lookup(_n(k.name)) is not None
    clock.t += 0.5
    store.invalidate()
    assert store.lookup(_n(k.name)) is None
    assert store.scope(k.id) is None


def test_D1_bound_key_without_credential_matches_nothing_pos(env):
    from services.acme.dns_update.keys import KeyStore
    acct = env.make_account()
    k = env.make_key(acct, eab_bound=True, eab_credential_id=None)
    store = KeyStore()
    assert store.lookup(_n(k.name)) is not None
    scope = store.scope(k.id)
    assert scope.eab_bound and scope.eab_account_id is None
    assert not scope.allows(acct, 'acct-1')
    assert not scope.allows(acct, None)


def test_D1_unbound_key_matches_whole_proxy_account_neg(env):
    from services.acme.dns_update.keys import KeyStore
    acct = env.make_account()
    k = env.make_key(acct, eab_bound=False, eab_credential_id=None)
    scope = KeyStore().scope(k.id)
    assert not scope.eab_bound
    assert scope.allows(acct, 'acct-1') and scope.allows(acct, 'acct-2')
    assert not scope.allows(acct + 1, 'acct-1')


def test_D2_mark_eab_used_makes_scope_allow_at_once_pos(env):
    from services.acme.dns_update.keys import key_store
    from services.acme.acme_service import AcmeService
    cred_id = env.make_cred('active', None)
    acct = env.make_account()
    k = env.make_key(acct, eab_credential_id=cred_id, eab_bound=True)
    kid = env.db.session.get(__import__('models.acme_models', fromlist=['x']).AcmeEabCredential,
                             cred_id).kid
    key_store.invalidate()
    assert not key_store.scope(k.id).allows(acct, 'acct-new')  # cached: unused
    assert AcmeService().mark_eab_used(kid, 'acct-new') is True
    assert key_store.scope(k.id).allows(acct, 'acct-new')  # no clock advance
    key_store.invalidate()


def test_D2_failed_mark_eab_used_keeps_return_value_neg(env):
    from services.acme.dns_update.keys import key_store
    from services.acme.acme_service import AcmeService
    from models.acme_models import AcmeEabCredential
    cred_id = env.make_cred('used', 'acct-1')
    acct = env.make_account()
    k = env.make_key(acct, eab_credential_id=cred_id, eab_bound=True)
    kid = env.db.session.get(AcmeEabCredential, cred_id).kid
    key_store.invalidate()
    assert key_store.scope(k.id).allows(acct, 'acct-1')
    assert AcmeService().mark_eab_used(kid, 'acct-other') is False
    assert AcmeService().mark_eab_used(kid, 'acct-1') is True  # idempotent for the owner
    assert not key_store.scope(k.id).allows(acct, 'acct-other')
    key_store.invalidate()


def test_D2_invalidation_error_never_changes_result_neg(env, monkeypatch):
    from services.acme.acme_service import AcmeService
    from services.acme.dns_update import keys as keys_mod
    from models.acme_models import AcmeEabCredential
    cred_id = env.make_cred('active', None)
    kid = env.db.session.get(AcmeEabCredential, cred_id).kid

    def boom():
        raise RuntimeError('x')
    monkeypatch.setattr(keys_mod, 'invalidate_keys', boom)
    assert AcmeService().mark_eab_used(kid, 'acct-z') is True


def _eab_statements(env, fn):
    statements = []

    @on_this_thread
    def hit(conn, cursor, statement, parameters, *a, **kw):
        if 'FROM acme_eab_credentials' in statement:
            statements.append((statement, parameters))
    event.listen(env.db.engine, 'before_cursor_execute', hit)
    try:
        fn()
    finally:
        event.remove(env.db.engine, 'before_cursor_execute', hit)
    return statements


def test_B1_credential_query_selects_only_referenced_pos(env):
    from services.acme.dns_update.keys import KeyStore
    for _ in range(50):
        env.make_cred('used', 'other')
    cred_id = env.make_cred('used', 'acct-x')
    k = env.make_key(env.make_account(), eab_credential_id=cred_id)
    store = KeyStore()
    stmts = _eab_statements(env, lambda: store.lookup(_n(k.name)))
    assert len(stmts) == 1
    assert 'IN' in stmts[0][0]
    params = stmts[0][1]  # a tuple for sqlite3, a dict for psycopg
    assert list(params.values() if isinstance(params, dict) else params) == [cred_id]
    assert store.scope(k.id).allows(k.acme_client_account_id, 'acct-x')
    assert not store.scope(k.id).allows(k.acme_client_account_id, 'other')


def test_B1_no_credential_query_without_bound_keys_neg(env):
    from services.acme.dns_update.keys import KeyStore
    env.make_cred('used', 'acct-x')
    k = env.make_key(env.make_account())
    store = KeyStore()
    stmts = _eab_statements(env, lambda: store.lookup(_n(k.name)))
    assert stmts == []
    assert store.lookup(_n(k.name)) is not None


def test_F4_touch_sets_last_used_and_throttles_pos(env):
    from models.acme_dns_update import AcmeDnsUpdateKey
    from services.acme.dns_update.keys import KeyStore
    clock = Clock()
    k = env.make_key(env.make_account())
    store = KeyStore(clock=clock)
    when = datetime(2026, 1, 2, 3, 4, 5)
    store.touch(k.id, when)
    env.db.session.expire_all()
    assert AcmeDnsUpdateKey.query.get(k.id).last_used_at == when
    clock.t += 59
    with env.SqlCounter() as c:
        store.touch(k.id, datetime(2026, 1, 2, 3, 5, 5))
    assert c.n == 0
    clock.t += 2
    with env.SqlCounter() as c:
        store.touch(k.id, datetime(2026, 1, 2, 3, 6, 5))
    assert c.n > 0


def test_F4_touch_never_raises_neg(env, monkeypatch):
    from services.acme.dns_update.keys import KeyStore
    store = KeyStore()
    with monkeypatch.context() as m:
        m.setattr(env.db.session, 'commit',
                  lambda: (_ for _ in ()).throw(RuntimeError('x')))
        store.touch(1, datetime(2026, 1, 1))  # must not raise


# ---------------------------------------------------------------- U3

@pytest.fixture
def zone_env(env):
    from services.acme.dns_update.zones import ZoneIndex
    env.make_domain('example.com')
    env.make_domain('*.corp.example.net')
    return ZoneIndex()


@pytest.mark.parametrize('name', ['example.com.', 'corp.example.net.', 'example.net.',
                                  'EXAMPLE.com.'])
def test_U3_authoritative_pos(zone_env, name):
    assert zone_env.is_authoritative(_n(name))


@pytest.mark.parametrize('name', ['other.org.', 'net.', 'com.', '.', 'foo.example.net.',
                                  'a.other.org.', 'x.net.', 'org.'])
def test_U3_not_authoritative_neg(zone_env, name):
    assert not zone_env.is_authoritative(_n(name))


@pytest.mark.parametrize('name', ['foo.example.com.', 'a.b.example.com.', 'FOO.Example.com.',
                                  'a.corp.example.net.'])
def test_U16_name_below_an_acme_domains_entry_is_authoritative_pos(zone_env, name):
    assert zone_env.is_authoritative(_n(name))


@pytest.mark.parametrize('name', ['foo.example.net.', 'a.b.example.net.', 'host.other.org.',
                                  'example.org.', 'com.', 'net.'])
def test_U16_name_below_a_name_that_is_no_entry_is_not_authoritative_neg(zone_env, name):
    # example.net is an ancestor of an entry, not an entry; a TLD stays refused.
    assert not zone_env.is_authoritative(_n(name))


def test_U3_zones_are_normalized_pos(zone_env):
    assert zone_env.zones() == frozenset({_n('example.com.'), _n('corp.example.net.')})


def test_U3_invalidate_reloads_pos(zone_env, env):
    assert not zone_env.is_authoritative(_n('new.org.'))
    env.make_domain('new.org')
    assert not zone_env.is_authoritative(_n('new.org.'))
    zone_env.invalidate()
    assert zone_env.is_authoritative(_n('new.org.'))


def test_U3_db_error_keeps_previous_pos(zone_env, monkeypatch):
    from services.acme.dns_update.zones import ZoneIndex
    clock = Clock()
    zi = ZoneIndex(clock=clock)
    assert zi.is_authoritative(_n('example.com.'))

    def boom():
        raise RuntimeError('db')
    monkeypatch.setattr(ZoneIndex, '_load', staticmethod(boom))
    clock.t += 100
    assert zi.is_authoritative(_n('example.com.'))


def test_D3b_zone_failure_retries_after_retry_interval_pos(zone_env, monkeypatch):
    from services.acme.dns_update.zones import ZoneIndex, _RETRY_S
    clock = Clock()
    zi = ZoneIndex(clock=clock)
    assert zi.is_authoritative(_n('example.com.'))
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError('db')
    monkeypatch.setattr(ZoneIndex, '_load', staticmethod(boom))
    clock.t += 100
    for _ in range(5):
        assert zi.is_authoritative(_n('example.com.'))  # previous zones kept
    assert len(calls) == 1
    clock.t += _RETRY_S - 0.5
    zi.zones()
    assert len(calls) == 1


def test_D3b_zone_failure_retries_again_after_interval_neg(zone_env, monkeypatch):
    from services.acme.dns_update.zones import ZoneIndex, _RETRY_S
    clock = Clock()
    zi = ZoneIndex(clock=clock)
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError('db')
    monkeypatch.setattr(ZoneIndex, '_load', staticmethod(boom))
    zi.zones()
    clock.t += _RETRY_S + 0.1
    zi.zones()
    assert len(calls) == 2


def test_D3b_first_failure_does_not_load_on_every_call_neg(zone_env, monkeypatch, caplog):
    from services.acme.dns_update.zones import ZoneIndex
    zi = ZoneIndex(clock=Clock())
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError('db')
    monkeypatch.setattr(ZoneIndex, '_load', staticmethod(boom))
    with caplog.at_level(logging.WARNING):
        for _ in range(30):
            assert not zi.is_authoritative(_n('example.com.'))
    assert len(calls) == 1
    assert len([r for r in caplog.records if 'zone reload failed' in r.getMessage()]) == 1


def test_D3b_invalidate_clears_retry_time_pos(zone_env, monkeypatch):
    from services.acme.dns_update.zones import ZoneIndex
    zi = ZoneIndex(clock=Clock())
    with monkeypatch.context() as m:
        m.setattr(ZoneIndex, '_load', staticmethod(
            lambda: (_ for _ in ()).throw(RuntimeError('x'))))
        assert not zi.is_authoritative(_n('example.com.'))
    zi.invalidate()
    assert zi.is_authoritative(_n('example.com.'))


# ---------------------------------------------------------------- audit

@pytest.fixture
def audit_env(env):
    from models.audit_log import AuditLog
    env.AuditLog = AuditLog
    # Never delete audit rows: the log is a hash chain that later tests verify.
    # Only the rows written after this mark belong to the test.
    env.audit_mark = env.db.session.query(env.db.func.max(AuditLog.id)).scalar() or 0
    yield env


def _rows(env, action=None):
    env.db.session.expire_all()
    q = env.AuditLog.query.filter(env.AuditLog.resource_type == 'acme_dns_update',
                                  env.AuditLog.id > env.audit_mark)
    if action:
        q = q.filter(env.AuditLog.action == action)
    return q.all()


def _rec(sink, ip, reason='badkey', keyname=None, details=None, action='acme.dns_update.rejected'):
    return sink.audit_limited(action=action, reason=reason, peer_ip=ip, keyname=keyname,
                       success=False, details=details or {'reason': reason})


def test_N12_first_call_writes_row_pos(audit_env):
    from services.acme.dns_update.audit import AuditSink
    assert _rec(AuditSink(clock=Clock()), '192.0.2.1') is True
    assert len(_rows(audit_env)) == 1


def test_N12_flood_is_bounded_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    clock = Clock()
    sink = AuditSink(clock=clock)
    written = sum(_rec(sink, f'10.{i // 250}.{i % 250}.{i % 7}') for i in range(1000))
    assert written == 20
    assert len(_rows(audit_env, 'acme.dns_update.rejected')) == 20
    assert len(_rows(audit_env, 'acme.dns_update.suppressed')) == 0
    clock.t += 61
    assert _rec(sink, '203.0.113.9') is True
    summary = _rows(audit_env, 'acme.dns_update.suppressed')
    assert len(summary) == 1
    d = json.loads(summary[0].details)
    assert d == {'reason': 'badkey', 'dropped': 980}
    assert len(_rows(audit_env)) == 22
    # a second window with no drops writes no second summary
    clock.t += 61
    _rec(sink, '203.0.113.10')
    assert len(_rows(audit_env, 'acme.dns_update.suppressed')) == 1


def test_N12_reasons_have_separate_limits_pos(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(clock=Clock())
    for i in range(30):
        _rec(sink, f'10.0.0.{i}', reason='badkey')
    assert _rec(sink, '10.9.9.9', reason='badmac') is True


def test_N7_one_ip_one_row_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    clock = Clock()
    sink = AuditSink(clock=clock)
    results = [_rec(sink, '192.0.2.7') for _ in range(100)]
    assert results.count(True) == 1
    assert len(_rows(audit_env)) == 1
    clock.t += 61
    assert _rec(sink, '192.0.2.7') is True


def test_N7_ip_table_is_bounded_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(max_ips=10, global_per_reason_per_minute=10**6, clock=Clock())
    for i in range(100):
        _rec(sink, f'10.0.0.{i}')
    assert len(sink._ip_hits) <= 10


def test_N13_row_has_peer_ip_and_username_pos(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(clock=Clock())
    _rec(sink, '192.0.2.50', keyname='key1.example.')
    _rec(sink, '192.0.2.51', keyname=None)
    rows = {r.ip_address: r for r in _rows(audit_env)}
    assert rows['192.0.2.50'].username == 'dns-update:key1.example.'
    assert rows['192.0.2.50'].resource_name == 'key1.example.'
    assert rows['192.0.2.51'].username == 'dns-update:unauthenticated'
    assert rows['192.0.2.51'].resource_name == 'unauthenticated'
    assert rows['192.0.2.51'].success is False


def test_N13_reason_is_in_details_pos(audit_env):
    # The refusal reason is what an operator needs first (E2E finding).
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(clock=Clock())
    _rec(sink, '192.0.2.70', keyname='key1.example.', reason='value_mismatch',
         details={'zone': 'example.com.'})
    d = json.loads(_rows(audit_env)[0].details)
    assert d['reason'] == 'value_mismatch' and d['zone'] == 'example.com.'


def test_N13_authenticated_row_has_no_rate_limit_reason_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(clock=Clock())
    sink.audit_authenticated(action='acme.dns_update.accepted', peer_ip='192.0.2.71',
                              keyname='key1.example.', success=True, details={'adds': 1})
    d = json.loads(_rows(audit_env)[0].details)
    assert 'reason' not in d and d['adds'] == 1


def test_N13_attacker_strings_are_sanitized_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    evil = ('ab\r\n\x00\x7fé中' + 'x' * 400)
    sink = AuditSink(clock=Clock())
    _rec(sink, '192.0.2.60', keyname=evil, details={'qname': evil, 'n': 3, 'l': [evil]})
    row = _rows(audit_env)[0]
    expected = ('ab' + '??????' + 'x' * 400)[:255]
    assert row.resource_name == expected
    assert row.username == ('dns-update:' + expected)[:80]
    d = json.loads(row.details)
    assert d['qname'] == expected and d['l'] == [expected] and d['n'] == 3


def test_N13_record_never_raises_neg(audit_env, monkeypatch):
    from services.acme.dns_update.audit import AuditSink
    from services.audit import AuditService
    monkeypatch.setattr(AuditService, 'log_action',
                        staticmethod(lambda **kw: (_ for _ in ()).throw(RuntimeError('x'))))
    assert _rec(AuditSink(clock=Clock()), '192.0.2.70') is not None


def test_N13_log_action_without_ip_keeps_old_behaviour_pos(audit_env, app):
    from services.audit import AuditService
    row = AuditService.log_action(action='dnsupd.test', resource_type='acme_dns_update',
                                  username='u')
    assert row.ip_address is None
    with app.test_request_context('/', environ_base={'REMOTE_ADDR': '198.51.100.4'}):
        row = AuditService.log_action(action='dnsupd.test', resource_type='acme_dns_update',
                                      username='u')
        assert row.ip_address == '198.51.100.4'
        row = AuditService.log_action(action='dnsupd.test', resource_type='acme_dns_update',
                                      username='u', ip_address='192.0.2.99')
        assert row.ip_address == '192.0.2.99'


# ---------------------------------------------------------------- B2

def _acc(sink, key='key1.example.', ip='192.0.2.1'):
    return sink.audit_authenticated(action='acme.dns_update.accepted', peer_ip=ip,
                                    keyname=key, success=True, details={'adds': 1})


def test_B2_per_key_limit_and_summary_pos(audit_env):
    from services.acme.dns_update.audit import AuditSink
    clock = Clock()
    sink = AuditSink(clock=clock)
    results = [_acc(sink) for _ in range(200)]
    assert results.count(True) == 120
    assert len(_rows(audit_env, 'acme.dns_update.accepted')) == 120
    assert len(_rows(audit_env, 'acme.dns_update.suppressed')) == 0
    clock.t += 61
    assert _acc(sink) is True
    summary = _rows(audit_env, 'acme.dns_update.suppressed')
    assert len(summary) == 1
    assert json.loads(summary[0].details) == {'reason': 'accepted', 'keyname': 'key1.example.',
                                             'dropped': 80}
    assert len(_rows(audit_env, 'acme.dns_update.accepted')) == 121
    # a window without drops writes no second summary
    clock.t += 61
    _acc(sink)
    assert len(_rows(audit_env, 'acme.dns_update.suppressed')) == 1


def test_B2_keys_have_separate_budgets_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(per_key_per_minute=3, clock=Clock())
    assert [_acc(sink, 'a.example.') for _ in range(5)].count(True) == 3
    assert [_acc(sink, 'b.example.') for _ in range(5)].count(True) == 3


def test_B2_key_table_is_bounded_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(max_keys=10, clock=Clock())
    for i in range(50):
        _acc(sink, f'k{i}.example.')
    assert len(sink._key_wins) <= 10


def test_B2_per_ip_drops_are_counted_pos(audit_env):
    from services.acme.dns_update.audit import AuditSink
    clock = Clock()
    sink = AuditSink(clock=clock)
    results = [_rec(sink, '192.0.2.5', reason='badsig') for _ in range(10)]
    assert results.count(True) == 1
    assert len(_rows(audit_env, 'acme.dns_update.rejected')) == 1
    clock.t += 61
    _rec(sink, '192.0.2.6', reason='badsig')
    summary = _rows(audit_env, 'acme.dns_update.suppressed')
    assert len(summary) == 1
    assert json.loads(summary[0].details) == {'reason': 'badsig', 'dropped': 9}


def test_B2_other_reason_not_counted_in_summary_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    clock = Clock()
    sink = AuditSink(clock=clock)
    for _ in range(10):
        _rec(sink, '192.0.2.5', reason='badsig')
    assert _rec(sink, '192.0.2.5', reason='badkey') is True  # own window and budget
    clock.t += 61
    _rec(sink, '192.0.2.6', reason='badsig')
    d = json.loads(_rows(audit_env, 'acme.dns_update.suppressed')[0].details)
    assert d == {'reason': 'badsig', 'dropped': 9}


def test_F2_accepted_summary_row_belongs_to_the_key_and_succeeds_pos(audit_env):
    from services.acme.dns_update.audit import AuditSink
    clock = Clock()
    sink = AuditSink(per_key_per_minute=2, clock=clock)
    for _ in range(5):
        _acc(sink)
    clock.t += 61
    _acc(sink)
    summary = _rows(audit_env, 'acme.dns_update.suppressed')
    assert len(summary) == 1
    assert summary[0].username == 'dns-update:key1.example.'
    assert summary[0].resource_name == 'key1.example.'
    assert summary[0].success is True
    assert json.loads(summary[0].details)['dropped'] == 3


def test_F2_refusal_summary_row_stays_unauthenticated_and_failed_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    clock = Clock()
    sink = AuditSink(clock=clock)
    for _ in range(3):
        _rec(sink, '192.0.2.5', reason='badsig')
    clock.t += 61
    _rec(sink, '192.0.2.6', reason='badsig')
    summary = _rows(audit_env, 'acme.dns_update.suppressed')
    assert len(summary) == 1
    assert summary[0].username == 'dns-update:unauthenticated'
    assert summary[0].success is False


def test_B2_failed_write_returns_false_pos(audit_env, monkeypatch):
    from services.acme.dns_update.audit import AuditSink
    from services.audit import AuditService
    monkeypatch.setattr(AuditService, 'log_action', staticmethod(lambda **kw: None))
    assert _acc(AuditSink(clock=Clock())) is False
    assert _rec(AuditSink(clock=Clock()), '192.0.2.8') is False


def test_B2_successful_write_returns_true_neg(audit_env, monkeypatch):
    from services.acme.dns_update.audit import AuditSink
    from services.audit import AuditService
    monkeypatch.setattr(AuditService, 'log_action', staticmethod(lambda **kw: object()))
    assert _acc(AuditSink(clock=Clock())) is True
    assert _rec(AuditSink(clock=Clock()), '192.0.2.8') is True


# ---------------------------------------------------------------- N11

def test_N11_no_secret_in_logs_neg(audit_env, caplog):
    from services.acme.dns_update.keys import KeyStore
    from services.acme.dns_update.audit import AuditSink
    from services.acme.dns_update.zones import ZoneIndex
    caplog.set_level(logging.DEBUG)
    good = audit_env.make_key(audit_env.make_account())
    bad = audit_env.make_key(audit_env.make_account())
    bad._secret = 'gAAAAA-broken'
    audit_env.db.session.commit()
    store = KeyStore()
    store.lookup(_n(good.name))
    store.lookup(_n(bad.name))
    store.touch(good.id, datetime(2026, 1, 1))
    ZoneIndex().zones()
    _rec(AuditSink(clock=Clock()), '192.0.2.80', keyname=good.name)
    text = caplog.text
    assert 'skipped' in text  # the warning was logged, with the name only
    assert bad.name in text
    assert B64_SECRET not in text
    assert RAW_SECRET.hex() not in text
    assert repr(RAW_SECRET) not in text
    assert repr(store.lookup(_n(good.name))).find(B64_SECRET) == -1


# ---------------------------------------------------------------- audit column limits

def test_D5_long_key_name_is_truncated_to_column_limits_pos(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(clock=Clock())
    name = 'k' * 200 + '.example.'
    assert _rec(sink, '192.0.2.77', keyname=name) is True
    rows = [r for r in _rows(audit_env) if r.ip_address == '192.0.2.77']
    assert len(rows) == 1
    assert len(rows[0].username) <= 80 and rows[0].username.startswith('dns-update:')
    assert len(rows[0].resource_name) <= 255
    assert len(rows[0].ip_address) <= 45


def test_D5_short_key_name_is_unchanged_neg(audit_env):
    from services.acme.dns_update.audit import AuditSink
    sink = AuditSink(clock=Clock())
    _rec(sink, '192.0.2.78', keyname='short.example.')
    row = [r for r in _rows(audit_env) if r.ip_address == '192.0.2.78'][0]
    assert row.username == 'dns-update:short.example.'
    assert row.resource_name == 'short.example.'
