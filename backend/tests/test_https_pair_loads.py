"""UCM never writes nor records an HTTPS pair its own listener cannot load: an RSA-1024 CA above a sound
certificate stopped the TLS context of gunicorn, at the apply, at a renewal, then at every start."""
import base64
import errno
import json
import os
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import rsa

import boot_config
import services.https_binding as https_binding
from models import AuditLog, Certificate, SystemConfig, db
from models.truststore import TrustedCertificate
from services import shared_files
from tests.chain_pki_support import Pki, dn, key_pem, new_key, pem, sign
from tests.test_https_apply_key_material import https_paths  # noqa: F401  (fixture)
from tests.test_https_apply_tells_the_chain import apply  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _rsa_1024():
    return rsa.generate_private_key(public_exponent=65537, key_size=1024)


class WeakRoot(Pki):
    """A sound certificate and its intermediate under an RSA-1024 root."""

    def __init__(self):
        super().__init__()
        self.root_key = _rsa_1024()
        self.root = sign(f'Root {self.tag}', self.root_key, ca=True)
        self.inter = sign(f'Issuing {self.tag}', self.inter_key, self.root, self.root_key, ca=True)
        self.leaf = sign(f'www-{self.tag}.example.com', self.leaf_key, self.inter, self.inter_key)


@pytest.fixture
def pki(app):
    made = WeakRoot()
    yield made
    with app.app_context():
        db.session.rollback()
        TrustedCertificate.query.filter(TrustedCertificate.name.like(f'%{made.tag}')).delete()
        db.session.commit()


def _listener_loads(paths):
    """What gunicorn does with the two files."""
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(str(paths[0]), str(paths[1]))
    return x509.load_pem_x509_certificates(paths[0].read_bytes())


def _config(key):
    row = SystemConfig.query.filter_by(key=key).first()
    return row.value if row else ''


def _issued_by(pki, where):
    """The certificate stored, its intermediate managed and its root where *where* says."""
    root = pki.hold(pki.root) if where == 'managed' else pki.trust(pki.root) and None
    return pki.store_leaf(pki.hold(pki.inter, parent=root))


@pytest.mark.parametrize('where', ['trust store', 'managed'])
def test_an_apply_leaves_out_the_ca_the_listener_refuses(app, apply, https_paths, pki, where):  # noqa: F811
    with app.app_context():
        cert_id = _issued_by(pki, where)
    r = apply(cert_id)
    assert r.status_code == 200, r.data[:300]
    assert _listener_loads(https_paths) == [pki.leaf, pki.inter]
    body = r.get_json()
    # UCM has the whole chain: nothing is missing, one CA is not served
    assert body['data']['chain_gap'] is None and body['data']['chain_left_out'] == [dn(pki.root)]
    with app.app_context():
        assert _config(https_binding.CHAIN_KEY) == https_paths[0].read_text()
        said = AuditLog.query.filter_by(action='https_apply').order_by(AuditLog.id.desc()).first().details
    assert dn(pki.root) in said


def _weak_leaf(pki):
    """The certificate of an RSA-1024 key: nothing of it can be served."""
    pki.leaf_key = _rsa_1024()
    pki.leaf = sign(f'www-{pki.tag}.example.com', pki.leaf_key, pki.inter, pki.inter_key)


def test_an_apply_of_a_certificate_the_listener_refuses(app, apply, https_paths, pki):  # noqa: F811
    _weak_leaf(pki)
    with app.app_context():
        cert_id, before = pki.store_leaf(), _config(https_binding.BOUND_REFID_KEY)
    files = [p.read_bytes() for p in https_paths if p.exists()]
    r = apply(cert_id)
    assert r.status_code == 400, r.data[:300]
    assert 'key too small' in r.get_json()['message'] and 'were not replaced' in r.get_json()['message']
    assert [p.read_bytes() for p in https_paths if p.exists()] == files
    with app.app_context():
        assert _config(https_binding.BOUND_REFID_KEY) == before


@pytest.fixture
def renew(app, apply, https_paths, pki, monkeypatch):  # noqa: F811
    """The certificate applied while its root was unknown; the call gives it *cert* and *key* as a renewal does."""
    import websocket.emitters
    alerts = []
    monkeypatch.setattr(websocket.emitters, 'on_system_alert', lambda *a, **k: alerts.append(a))
    monkeypatch.setattr(https_binding, 'restart_to_serve', lambda: ('reloading', 'ok'))
    with app.app_context():
        cert_id = pki.store_leaf(pki.hold(pki.inter))
    assert apply(cert_id).status_code == 200

    def run(cert, key):
        with app.app_context():
            row = db.session.get(Certificate, cert_id)
            row.crt, row.prv = (base64.b64encode(t.encode()).decode() for t in (pem(cert), key_pem(key)))
            db.session.commit()
            return https_binding.apply_bound_now(row.refid), alerts
    return run


def test_a_renewal_leaves_out_the_ca_the_listener_refuses(app, renew, https_paths, pki):  # noqa: F811
    with app.app_context():
        pki.trust(pki.root)
    key = new_key()
    leaf = sign(f'www-{pki.tag}.example.com', key, pki.inter, pki.inter_key)
    outcome, alerts = renew(leaf, key)
    assert outcome[0] == 'reloading' and alerts == []
    assert _listener_loads(https_paths) == [leaf, pki.inter]
    with app.app_context():
        assert _config(https_binding.CHAIN_KEY) == https_paths[0].read_text()


def test_a_renewal_the_listener_refuses_keeps_what_is_served(app, renew, https_paths, pki):  # noqa: F811
    files = [p.read_bytes() for p in https_paths]
    with app.app_context():
        chain = _config(https_binding.CHAIN_KEY)
    _weak_leaf(pki)
    outcome, alerts = renew(pki.leaf, pki.leaf_key)
    assert outcome is None and [p.read_bytes() for p in https_paths] == files
    assert [(a[0], a[2]) for a in alerts] == [('https_certificate', 'critical')] and 'too small' in alerts[0][1]
    with app.app_context():
        assert _config(https_binding.CHAIN_KEY) == chain
        last = AuditLog.query.filter_by(action='https_apply').order_by(AuditLog.id.desc()).first()
        assert last.success is False and 'previous one stays' in last.details


def _master_writes(monkeypatch, tmp_path, material):
    """The start of gunicorn: what the database names, written before the socket opens."""
    monkeypatch.setattr(boot_config, 'open_boot_database', lambda data_path: _Opened())
    monkeypatch.setattr(boot_config, 'https_material', lambda database: material)
    paths = tmp_path / 'boot_cert.pem', tmp_path / 'boot_key.pem'
    return paths, lambda: boot_config.materialize_https(str(tmp_path), *paths)


class _Opened:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.mark.parametrize('on_disk', [False, True])
def test_a_start_with_a_refused_chain_recorded_serves_https(monkeypatch, tmp_path, pki, on_disk):
    faulty = pem(pki.leaf) + pem(pki.inter) + pem(pki.root)
    paths, start = _master_writes(monkeypatch, tmp_path, (faulty, key_pem(pki.leaf_key), 'bound certificate x', True))
    if on_disk:
        paths[0].write_text(faulty)
        paths[1].write_text(key_pem(pki.leaf_key))
    assert 'without 1 CA certificate' in start()
    assert _listener_loads(paths) == [pki.leaf, pki.inter]
    assert 'already in place' in start()


def test_a_start_without_a_recorded_chain_replaces_a_refused_file(monkeypatch, tmp_path, pki):
    paths, start = _master_writes(monkeypatch, tmp_path,
                                  (pem(pki.leaf), key_pem(pki.leaf_key), 'bound certificate x', False))
    paths[0].write_text(pem(pki.leaf) + pem(pki.root))
    paths[1].write_text(key_pem(pki.leaf_key))
    start()
    assert _listener_loads(paths) == [pki.leaf]


def test_a_start_keeps_the_files_when_the_certificate_itself_is_refused(monkeypatch, tmp_path, pki):
    sound = pem(pki.leaf), key_pem(pki.leaf_key)
    _weak_leaf(pki)
    paths, start = _master_writes(monkeypatch, tmp_path,
                                  (pem(pki.leaf), key_pem(pki.leaf_key), 'bound certificate x', True))
    for path, text in zip(paths, sound):
        path.write_text(text)
    with pytest.raises(boot_config.HttpsMaterialError, match='bound certificate x: the TLS listener'):
        start()
    assert tuple(p.read_text() for p in paths) == sound


def test_the_chain_recorded_is_repaired_at_start(app, apply, https_paths, pki):  # noqa: F811
    with app.app_context():
        cert_id = _issued_by(pki, 'managed')
    apply(cert_id)
    with app.app_context():
        https_binding.remember_chain(pem(pki.leaf) + pem(pki.inter) + pem(pki.root))
        db.session.commit()
        https_binding.backfill_chain()
        stored = _config(https_binding.CHAIN_KEY)
        assert x509.load_pem_x509_certificates(stored.encode()) == [pki.leaf, pki.inter]
        # Never recorded: what the listener loads is recorded
        https_binding.remember_chain('')
        db.session.commit()
        https_binding.backfill_chain()
        assert _config(https_binding.CHAIN_KEY) == stored


@pytest.mark.parametrize('weak, stored', [('root', 2), ('leaf', None)])
def test_a_restore_records_only_what_the_listener_loads(app, pki, weak, stored):
    from collections import defaultdict
    from types import SimpleNamespace
    from services.backup.restore_extended import RestoreExtendedMixin
    if weak == 'leaf':
        _weak_leaf(pki)
    archive = {'https_server': {'cert_pem': pem(pki.leaf) + pem(pki.inter) + pem(pki.root),
                                'key_pem': key_pem(pki.leaf_key)}}
    plan = SimpleNamespace(warnings=[])
    with app.app_context():
        shared_files.drop_file(shared_files.HTTPS_RESTORED)
        RestoreExtendedMixin._restore_https_files(None, archive, defaultdict(int), plan)
        kept = shared_files.read_file(shared_files.HTTPS_RESTORED)
        db.session.rollback()
    if stored is None:
        assert kept is None and 'too small' in plan.warnings[0] and 'in place is kept' in plan.warnings[0]
    else:
        assert len(x509.load_pem_x509_certificates(json.loads(kept)['crt'].encode())) == stored


def test_every_writer_refuses_a_pair_the_listener_cannot_load(tmp_path, pki):
    paths = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    faulty = pem(pki.leaf) + pem(pki.root)
    for cert, key in ((faulty, pki.leaf_key), (pem(pki.leaf), new_key())):  # another certificate's key too
        with pytest.raises(boot_config.HttpsNotLoadable):
            boot_config.write_https_pair(*paths, cert, key_pem(key))
        assert list(tmp_path.iterdir()) == []


def test_the_judge_is_the_context_of_the_listener(monkeypatch):
    """The security level and provider of this process decide, FIPS included: nothing is judged apart."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pair = pem(sign('level.example.test', key)), key_pem(key)
    assert boot_config.loadable_https_text(*pair) == (pair[0], [])
    create = ssl.create_default_context

    def stricter(*args, **kwargs):
        context = create(*args, **kwargs)
        context.set_ciphers('DEFAULT@SECLEVEL=3')
        return context
    monkeypatch.setattr(ssl, 'create_default_context', stricter)
    with pytest.raises(boot_config.HttpsNotLoadable, match='ee key too small'):
        boot_config.loadable_https_text(*pair)


def test_an_encrypted_key_is_refused_without_a_prompt():
    from cryptography.hazmat.primitives import serialization
    key = new_key()
    sealed = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.BestAvailableEncryption(b'x')).decode()
    with pytest.raises(boot_config.HttpsNotLoadable, match='encrypted'):
        boot_config.loadable_https_text(pem(sign('sealed.example.test', key)), sealed)


def _memfd(monkeypatch, error, when):
    """A kernel that answers *error* to memfd_create when *when* holds for its flags; the flags asked."""
    asked, create = [], os.memfd_create

    def fake(name, flags=os.MFD_CLOEXEC):
        asked.append(flags)
        if when(flags):
            raise OSError(error, os.strerror(error))
        return create(name, os.MFD_CLOEXEC)
    monkeypatch.setattr(os, 'memfd_create', fake)
    return asked


NOEXEC_SEAL = 0x8


@pytest.mark.parametrize('error, when', [
    (errno.EACCES, lambda flags: not flags & NOEXEC_SEAL),  # vm.memfd_noexec=2
    (errno.EINVAL, lambda flags: flags & NOEXEC_SEAL)], ids=['noexec only', 'flag unknown before Linux 6.3'])
def test_a_pair_is_judged_whatever_the_kernel_asks_of_a_memory_file(monkeypatch, capsys, tmp_path, pki, error, when):
    asked = _memfd(monkeypatch, error, when)
    paths = tmp_path / 'cert.pem', tmp_path / 'key.pem'
    with pytest.raises(boot_config.HttpsNotLoadable):
        boot_config.write_https_pair(*paths, pem(pki.leaf), key_pem(new_key()))
    assert boot_config.write_https_pair(*paths, pem(pki.leaf), key_pem(pki.leaf_key)) is True
    assert asked and capsys.readouterr().err == ''


def _no_memory_file(monkeypatch):
    _memfd(monkeypatch, errno.EPERM, lambda flags: True)


def _no_proc(monkeypatch):
    import gunicorn.sock

    def missing(conf):
        raise FileNotFoundError(errno.ENOENT, 'No such file or directory')
    monkeypatch.setattr(gunicorn.sock, 'ssl_context', missing)


@pytest.mark.parametrize('broken', [_no_memory_file, _no_proc])
def test_a_pair_that_cannot_be_judged_is_applied_with_one_warning(
        app, apply, https_paths, pki, monkeypatch, capsys, broken):  # noqa: F811
    with app.app_context():
        cert_id = pki.store_leaf(pki.hold(pki.inter))
    broken(monkeypatch)
    r = apply(cert_id)
    assert r.status_code == 200, r.data[:300]
    assert x509.load_pem_x509_certificates(https_paths[0].read_bytes()) == [pki.leaf, pki.inter]
    warned = [line for line in capsys.readouterr().err.splitlines() if 'written without being tried' in line]
    assert len(warned) == 1


def test_an_encrypted_key_is_refused_even_when_nothing_can_be_judged(monkeypatch):
    _no_memory_file(monkeypatch)
    with pytest.raises(boot_config.HttpsNotLoadable, match='encrypted'):
        boot_config.loadable_https_text('x', '-----BEGIN ENCRYPTED PRIVATE KEY-----')
