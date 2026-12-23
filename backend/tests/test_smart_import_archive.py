"""Smart Import of a ZIP, TAR or TAR.GZ (#502): each file it holds is read as an attached file, in
memory, under bounds checked on the bytes unpacked; what cannot be read is refused or named."""
import base64
import bz2
import datetime as dt
import gzip
import io
import json
import lzma
import os
import stat
import struct
import tarfile
import time
import tracemalloc
import uuid
import zipfile

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import PrivateFormat, pkcs12
from cryptography.x509.oid import NameOID

from api.v2 import smart_import as api
from models import CA, AuditLog, Certificate, db
from services.smart_import import archive as archive_mod
from services.smart_import.archive import MAX_ARCHIVE_ENTRIES, ArchiveOpener, ArchiveRefused, archive_kind
from services.smart_import.file_kind import IMPORT_EXTENSIONS, import_text
from tests.conftest import get_json
from tests.test_related_certificates_pair import _pair
from utils import key_algorithms

ANALYZE = '/api/v2/import/analyze'
EXECUTE = '/api/v2/import/execute'
MB = 1024 * 1024
_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pytestmark = pytest.mark.usefixtures('drop_new_cas_and_certificates')


def _contract(name):
    with open(os.path.join(_REPO, 'contracts', name), encoding='utf-8') as fh:
        return json.load(fh)


# ---- material --------------------------------------------------------------------

def _issue(cn, issuer=None, ca=False):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    issuer_key, issuer_name = (issuer[0], issuer[1].subject) if issuer else (key, name)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer_name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=300))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .sign(issuer_key, hashes.SHA256()))
    return key, cert


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def _der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def _key(key, password=None):
    sealed = serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
    return key.private_bytes(serialization.Encoding.PEM, PrivateFormat.PKCS8, sealed)


@pytest.fixture(scope='module')
def leaf():
    return _issue(f'archive-{uuid.uuid4().hex[:8]}.example.com')


@pytest.fixture(scope='module')
def pem(leaf):
    return _pem(leaf[1])


def _zip(files, method=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            z.writestr(info, data, method)
    return buffer.getvalue()


def _tar(files, mode='w', fmt=tarfile.PAX_FORMAT, extra=()):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode, format=fmt) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            if name.endswith('/'):
                info.type = tarfile.DIRTYPE
                t.addfile(info)
                continue
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        for info in extra:
            t.addfile(info)
    return buffer.getvalue()


def _tgz(files, **kw):
    return _tar(files, 'w:gz', **kw)


BUILDERS = [('a.zip', _zip), ('a.tar', _tar), ('a.tar.gz', _tgz)]
each_format = pytest.mark.parametrize('name,build', BUILDERS, ids=['zip', 'tar', 'tgz'])


def _part(name, data):
    return {'name': name, 'archive': base64.b64encode(data).decode()}


def _analyze(client, *parts, **body):
    r = client.post(ANALYZE, json={'parts': list(parts), **body})
    assert r.status_code == 200, r.data
    return get_json(r)['data']


def _refused(client, status, *parts):
    """The message both routes give, the same, nothing having been imported."""
    messages = []
    for url in (ANALYZE, EXECUTE):
        r = client.post(url, json={'parts': list(parts)})
        assert r.status_code == status, (url, r.status_code, r.data)
        messages.append(get_json(r)['message'])
    assert messages[0] == messages[1]
    return messages[0]


# ---- what is read ----------------------------------------------------------------

@each_format
def test_the_files_are_read_as_attached_files_are(auth_client, name, build):
    root = _issue(f'Archive Root {uuid.uuid4().hex[:8]}', ca=True)
    key, cert = _issue('folder.example.com', root)
    p12_key, p12_cert = _issue('p12.example.com', root)
    files = {
        'certs/leaf.crt': _pem(cert),
        'certs/LEAF.KEY': _key(key, b'key-pass'),
        'root.der': _der(root[1]),
        'store/one.p12': pkcs12.serialize_key_and_certificates(
            b'x', p12_key, p12_cert, None, serialization.BestAvailableEncryption(b'p12-pass')),
        'certs/broken.cer': b'\x30\x03\x02\x01\x01',
    }
    passwords = {'0': 'key-pass', '1': 'p12-pass'}
    got = _analyze(auth_client, _part(name, build({'certs/': b'', **files})), file_passwords=passwords)
    attached = [{'name': f'{name}/{path}', 'content': import_text(os.path.splitext(path)[1].lower(), data)}
                for path, data in files.items()]
    assert got == _analyze(auth_client, *attached, file_passwords=passwords)
    assert [o['type'] for o in got['objects']] == ['certificate', 'private_key', 'certificate', 'certificate', 'private_key']
    assert got['summary']['matched_key_pairs'] == 2
    assert got['validation']['errors'][0].startswith(f'{name}/certs/broken.cer could not be read')


@each_format
def test_execute_imports_what_the_archive_holds(app, auth_client, name, build):
    key, cert = _issue(f'exec-{uuid.uuid4().hex[:8]}.example.com')
    r = auth_client.post(EXECUTE, json={'parts': [
        _part(name, build({'x/leaf.pem': _pem(cert), 'x/leaf.key': _key(key), 'README.md': b'secret note'}))]})
    assert r.status_code == 200, r.data
    data = get_json(r)['data']
    assert (data['certificates_imported'], data['keys_matched'], data['errors']) == (1, 1, [])
    assert data['warnings'][0].startswith(f'{name}/README.md is not imported')
    with app.app_context():
        row = db.session.get(Certificate, data['imported_ids']['certificates'][0])
        assert x509.load_pem_x509_certificate(base64.b64decode(row.crt)) == cert and row.prv
        last = AuditLog.query.filter_by(action='smart_import').order_by(AuditLog.id.desc()).first()
        assert 'BEGIN' not in (last.details or '') and 'secret note' not in (last.details or '')


def test_a_ca_in_an_archive_still_needs_write_cas(app, auth_client):
    r = auth_client.post('/api/v2/account/apikeys', json={
        'password': 'changeme123', 'name': f'archive-{uuid.uuid4().hex[:8]}',
        'permissions': ['read:certificates', 'write:certificates']})
    assert r.status_code == 201, r.data
    root = _issue(f'Archive Denied {uuid.uuid4().hex[:8]}', ca=True)
    r = app.test_client().post(EXECUTE, json={'parts': [_part('a.zip', _zip({'root.pem': _pem(root[1])}))]},
                               headers={'X-API-Key': get_json(r)['data']['key']})
    assert r.status_code == 403 and 'write:cas' in get_json(r)['message']


def test_archives_and_files_mix_in_the_order_given(auth_client, leaf, pem):
    data = _analyze(auth_client, {'name': None, 'content': _key(leaf[0]).decode()},
                    _part('one.zip', _zip({'a.pem': pem})), {'name': 'z.pem', 'content': 'nothing'},
                    _part(None, _tgz({'b.pem': b'nothing', 'c.pem': _key(leaf[0])})))
    assert [o['type'] for o in data['objects']] == ['private_key', 'certificate', 'private_key']
    assert data['validation']['errors'] == [
        'archive/b.pem: no certificate, private key, CSR, PKCS#7 or PKCS#12 found',
        'z.pem: no certificate, private key, CSR, PKCS#7 or PKCS#12 found']


@pytest.mark.parametrize('case', _contract('import_file_kinds.json')['cases'], ids=lambda c: c['case'])
def test_a_file_is_told_as_the_form_tells_it(case):
    data = base64.b64decode(case['base64'])
    kind = archive_kind(data)
    assert (kind is not None) == (case['kind'] == 'archive')
    if case['kind'] == 'archive':
        return
    text = import_text(os.path.splitext(case['name'])[1], data)
    if case['kind'] == 'binary':
        label = 'PKCS12' if case['name'].endswith('.p12') else 'BINARY DATA'
        assert text == f"-----BEGIN {label}-----\n{case['data']}\n-----END {label}-----"
    else:
        assert text == case.get('data')


def test_the_extensions_are_those_of_the_form(auth_client):
    contract = _contract('import_file_kinds.json')
    assert list(IMPORT_EXTENSIONS) == contract['extensions']
    formats = get_json(auth_client.get('/api/v2/import/formats'))['data']['formats']
    assert formats[-1]['extensions'] == contract['archive_extensions']


# ---- the type is the content's ---------------------------------------------------

def test_the_type_is_decided_by_the_content(auth_client, pem):
    assert _analyze(auth_client, _part('certs.pem', _zip({'a.pem': pem})))['summary']['total_objects'] == 1
    assert _analyze(auth_client, _part('certs.zip', _tar({'0.pem': pem})))['summary']['total_objects'] == 1


def test_what_is_no_archive_is_refused(auth_client, leaf, pem):
    p12 = pkcs12.serialize_key_and_certificates(b'x', *leaf, None, serialization.NoEncryption())
    for data in (pem, _der(leaf[1]), p12, b'\xfe\xed\xfe\xed' + bytes(600)):
        assert _refused(auth_client, 400, _part('x.zip', data)) == 'x.zip is not a ZIP, TAR or TAR.GZ archive'
    assert _refused(auth_client, 400, _part('x.tgz', gzip.compress(pem))) == 'x.tgz is a gzip file that holds no TAR archive'


OTHERS = {'RAR': b'Rar!\x1a\x07\x01\x00' + bytes(20), '7z': b'7z\xbc\xaf\x27\x1c' + bytes(20),
          'xz': lzma.compress(b'x'), 'bzip2': bz2.compress(b'x')}


@pytest.mark.parametrize('kind', OTHERS)
def test_another_archive_format_is_refused_by_its_name(auth_client, kind):
    assert _refused(auth_client, 400, _part('x.bin', OTHERS[kind])) == (
        f'x.bin is a {kind} archive: only ZIP, TAR and TAR.GZ are read')


# ---- what is left out ------------------------------------------------------------

JUNK = {'__MACOSX/certs/a.pem': b'\0', 'certs/.DS_Store': b'\0', 'Thumbs.db': b'\0', 'certs/._b.pem': b'\0'}


@each_format
def test_file_manager_leftovers_are_ignored_in_silence(auth_client, pem, name, build):
    data = _analyze(auth_client, _part(name, build({'certs/': b'', **JUNK, 'certs/a.pem': pem})))
    assert len(data['objects']) == 1
    assert data['validation'] == _analyze(auth_client, {'name': 'a.pem', 'content': pem.decode()})['validation']


@each_format
def test_a_file_the_import_does_not_read_is_a_named_warning(auth_client, pem, name, build):
    data = _analyze(auth_client, _part(name, build(
        {'README': b'hello', 'notes.txt': pem, 'logo.png': b'\x89PNG' + bytes(2000), 'a.pem': pem})))
    assert len(data['objects']) == 1 and data['validation']['errors'] == []
    assert [w.split(' is not imported')[0] for w in data['validation']['warnings'][:3]] == [
        f'{name}/README', f'{name}/notes.txt', f'{name}/logo.png']


@each_format
def test_an_archive_with_nothing_to_import_is_refused(auth_client, name, build):
    for files in ({}, JUNK, {'README': b'hello', 'empty.pem': b''}):
        if name != 'a.zip' and not files:
            continue  # an empty TAR is zeros only: no signature
        assert _refused(auth_client, 400, _part(name, build(files))).startswith(f'{name} holds no file to import')


@each_format
def test_the_refusal_names_the_first_files_that_could_not_be_read(auth_client, name, build):
    one = {'README': b'hello', 'certs/bad.pem': b'x'}
    assert _refused(auth_client, 400, _part(name, build(one))).endswith(f'. Could not be read: {name}/certs/bad.pem')
    assert _refused(auth_client, 400, _part(name, build({f'{i}.pem': b'x' for i in range(5)}))).endswith(
        f'. Could not be read: {name}/0.pem, {name}/1.pem, {name}/2.pem and 2 more')
    assert _refused(auth_client, 400, _part(name, build({'README': b'x'}))).endswith('.p12, .pfx')


def test_the_files_left_out_are_named_up_to_a_bound(auth_client, pem):
    files = {f'{i}.txt': b'x' for i in range(archive_mod.MAX_NAMED_WARNINGS + 7)}
    found = _analyze(auth_client, _part('a.zip', _zip({**files, 'bad.pem': b'x', 'a.pem': pem})))['validation']
    assert found['warnings'][archive_mod.MAX_NAMED_WARNINGS] == 'a.zip: more files not imported: 7'
    # A file that should have been read is named however many others are not
    assert found['errors'] == ['a.zip/bad.pem: no certificate, private key, CSR, PKCS#7 or PKCS#12 found']


def _special(kind, name='certs/s.pem', target='a.pem'):
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info


@pytest.mark.parametrize('kind,why', [
    (tarfile.SYMTYPE, 'is a link: it is not followed'), (tarfile.LNKTYPE, 'is a link: it is not followed'),
    (tarfile.FIFOTYPE, 'is not a regular file: it is not read'), (tarfile.CHRTYPE, 'is not a regular file: it is not read')])
def test_a_link_or_a_device_of_a_tar_is_named_not_read(auth_client, pem, kind, why):
    data = _analyze(auth_client, _part('a.tar', _tar({'a.pem': pem}, extra=[_special(kind)])))
    assert len(data['objects']) == 1
    assert data['validation']['warnings'][0] == f'a.tar/certs/s.pem {why}'


def test_a_link_of_a_zip_is_named_not_read(auth_client, pem):
    buffer = io.BytesIO(_zip({'a.pem': pem}))
    with zipfile.ZipFile(buffer, 'a') as z:
        info = zipfile.ZipInfo('s.pem')
        info.create_system, info.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, '/etc/ssl/private/server.pem')
    data = _analyze(auth_client, _part('a.zip', buffer.getvalue()))
    assert len(data['objects']) == 1
    assert data['validation']['warnings'][0] == 'a.zip/s.pem is a link: it is not followed'


# ---- names are text --------------------------------------------------------------

@each_format
@pytest.mark.parametrize('entry,shown', [
    ('../../etc/cron.d/x.pem', 'etc/cron.d/x.pem'),
    ('/abs/x.pem', 'abs/x.pem'),
    ('dir\\sub\\x.pem', 'dir/sub/x.pem'),
    ('a\nb\x1b[31m\u202egnp.pem', 'a\ufffdb\ufffd[31m\ufffdgnp.pem'),
    ('d' * 300 + '/end-of-name.pem', None),
], ids=['parent folders', 'absolute', 'backslashes', 'control characters', 'long'])
def test_a_hostile_name_is_only_a_bounded_text(auth_client, name, build, entry, shown):
    error = _analyze(auth_client, _part(name, build({entry: b'-----BEGIN nothing', 'ok.pem': b'-----BEGIN x'})))
    first = error['validation']['errors'][0]
    label = first.removesuffix(': no certificate, private key, CSR, PKCS#7 or PKCS#12 found')
    if shown:
        assert label == f'{name}/{shown}'
    else:
        assert len(label) == api.MAX_PART_NAME
        assert label.startswith(f'{name}/ddd') and label.endswith('ddd/end-of-name.pem') and '…' in label


def test_a_name_in_another_charset_reaches_the_answer(auth_client):
    data = _tar({'caf\udce9.pem': b'-----BEGIN x'}, fmt=tarfile.GNU_FORMAT)
    assert _analyze(auth_client, _part('a.tar', data))['validation']['errors'][0].startswith('a.tar/caf\ufffd.pem:')


# ---- refusals --------------------------------------------------------------------

@each_format
@pytest.mark.parametrize('inner', ['zip', 'tar', 'tgz', *OTHERS])
@pytest.mark.parametrize('entry', ['in/inner.pem', 'in/inner.zip', 'in/inner.TAR.GZ'])
def test_an_archive_inside_the_archive_is_refused(auth_client, pem, name, build, inner, entry):
    data = {'zip': _zip, 'tar': _tar, 'tgz': _tgz}[inner]({'a.pem': pem}) if inner not in OTHERS else OTHERS[inner]
    message = _refused(auth_client, 400, _part(name, build({'a.pem': pem, entry: data})))
    assert message.startswith(f'{name}/{entry} is an archive (') and message.endswith('extract it before the import')


@each_format
def test_a_document_that_is_a_zip_inside_is_left_out_as_any_other_file(auth_client, pem, name, build):
    inner = _zip({'word/document.xml': b'x'})
    entries = ['a.docx', 'b.xlsx', 'c.jar', 'd.odt', 'e.bin', 'noextension']
    data = _analyze(auth_client, _part(name, build({**{e: inner for e in entries}, 'ok.pem': pem})))
    assert len(data['objects']) == 1 and data['validation']['errors'] == []
    assert [w.split(' is not imported')[0] for w in data['validation']['warnings'][:6]] == [f'{name}/{e}' for e in entries]


def test_an_encrypted_entry_is_refused(auth_client, pem):
    data = bytearray(_zip({'a.pem': pem, 'b.pem': pem}))
    second = data.rindex(b'PK\x01\x02')
    data[second + 8] |= 1  # general purpose flag of its central directory entry
    message = _refused(auth_client, 400, _part('a.zip', bytes(data)))
    assert message.startswith('a.zip/b.pem is encrypted in the archive: extract it before the import')


@pytest.mark.parametrize('method,named', [(zipfile.ZIP_BZIP2, 'bzip2'), (zipfile.ZIP_LZMA, 'lzma')])
def test_another_compression_method_is_refused(auth_client, pem, method, named):
    message = _refused(auth_client, 400, _part('a.zip', _zip({'b.pem': pem}, method)))
    assert message.startswith(f'a.zip/b.pem uses an unsupported compression method ({named})')


def _damaged(pem):
    tar = _tar({'a.pem': pem, 'b.pem': pem}, fmt=tarfile.USTAR_FORMAT)
    second = tar.index(b'b.pem')
    broken_header = bytearray(tar)
    broken_header[second + 150] ^= 1
    flipped = bytearray(_zip({'a.pem': pem}, zipfile.ZIP_STORED))
    flipped[flipped.index(b'BEGIN') + 40] ^= 1
    tgz = _tgz({'a.pem': pem})
    negative = bytearray(tar[:512])
    negative[124:136] = b'\xff' * 10 + (0x10000 - 512).to_bytes(2, 'big')  # -512 in base-256
    negative[148:156] = b' ' * 8
    negative[148:156] = b'%06o\0 ' % sum(negative)
    loop = tarfile.TarInfo('x')
    loop.type, loop.size = tarfile.GNUTYPE_LONGNAME, 1
    return {
        'zip cut': _zip({'a.pem': pem})[:-30],
        'zip header only': b'PK\x03\x04',
        'zip content changed': bytes(flipped),
        'tar cut in a file': tar[:512 + 100],
        'tar cut in a header': tar[:second + 100],
        'tar cut between two files': tar[:second],
        'tar header changed': bytes(broken_header),
        'tar negative size': tar[:second] + bytes(negative) + bytes(1024),  # sends the reader back to itself
        'tar chained headers': (loop.tobuf(tarfile.GNU_FORMAT) + b'y' + bytes(511)) * 1500,
        'tgz cut': tgz[:-20],
        'tgz changed': tgz[:-6] + bytes([tgz[-6] ^ 1]) + tgz[-5:],
    }


@pytest.mark.parametrize('damage', list(_damaged(b'-----BEGIN x' * 60)))
def test_a_damaged_archive_is_refused(auth_client, pem, damage):
    started = time.monotonic()
    assert _refused(auth_client, 400, _part('a.bin', _damaged(pem)[damage])) == 'a.bin is damaged or truncated'
    assert time.monotonic() - started < 10


@pytest.mark.parametrize('error,status,message', [
    (MemoryError, 413, 'a.bin needs more memory than the server has free'),
    (RecursionError, 400, 'a.bin is damaged or truncated')])
@pytest.mark.parametrize('build,reader', [(_zip, zipfile.ZipFile), (_tar, tarfile.TarFile), (_tgz, gzip.GzipFile)],
                         ids=['zip', 'tar', 'tgz'])
def test_an_archive_that_exhausts_the_server_is_refused(auth_client, pem, monkeypatch, build, reader, error, status, message):
    part = _part('a.bin', build({'a.pem': pem}))

    def exhausted(*args, **kwargs):
        raise error
    monkeypatch.setattr(reader, '__init__', exhausted)
    monkeypatch.setattr(reader, '__del__', lambda self: None, raising=False)
    assert _refused(auth_client, status, part) == message


def test_a_tar_header_that_sends_the_reader_back_ends(auth_client, pem, monkeypatch):
    """On a Python before the fix of CVE-2025-8194 a negative size makes tarfile read a header for ever."""
    monkeypatch.setattr(tarfile.TarInfo, '_block', lambda self, count: -(-count // 512) * 512)
    message = _refused(auth_client, 413, _part('a.tar', _damaged(pem)['tar negative size']))
    assert 'too many entries' in message


def test_a_tar_without_its_last_padding_is_read(auth_client, pem):
    tar = _tar({'a.pem': pem}, fmt=tarfile.USTAR_FORMAT)
    end = 512 + (len(pem) + 511) // 512 * 512
    assert _analyze(auth_client, _part('a.tar', tar[:end + 512]))['summary']['total_objects'] == 1


@pytest.mark.parametrize('archive', ['not base64!', 'QUJ', 'é' * 8])
def test_an_archive_that_is_not_base64_is_refused(auth_client, archive):
    assert _refused(auth_client, 400, {'name': 'a.zip', 'archive': archive}) == 'a.zip: the archive is not valid base64'


def test_a_stray_character_in_the_base64_is_not_skipped(auth_client, pem):
    part = _part('a.zip', _zip({'a.pem': pem}))
    part['archive'] = part['archive'][:8] + '*' + part['archive'][8:]
    assert _refused(auth_client, 400, part) == 'a.zip: the archive is not valid base64'


def test_base64_folded_in_lines_is_read(auth_client, pem):
    part = {'name': 'a.zip', 'archive': base64.encodebytes(_zip({'a.pem': pem})).decode()}
    assert _analyze(auth_client, part)['summary']['total_objects'] == 1


def test_a_part_is_a_content_or_an_archive(auth_client, pem):
    both = {**_part('a.zip', _zip({'a.pem': pem})), 'content': pem.decode()}
    assert _refused(auth_client, 400, both) == 'Each part takes a content or an archive, not both'
    for archive in ('', None, 3, ['x'], {}):
        assert 'needs a content or an archive' in _refused(auth_client, 400, {'name': 'a.zip', 'archive': archive})


# ---- ZIP entries over the same bytes ------------------------------------------------

def _zip_entries(entries, body=b''):
    """A ZIP of *body* then one central directory entry per (offset, compressed size), all named a.txt."""
    directory = b''.join(struct.pack('<4s6H3I5H2I', b'PK\x01\x02', 20, 20, 0, 8, 0, 33, 0, size, 0, 5, 0, 0, 0, 0, 0, at)
                         + b'a.txt' for at, size in entries)
    return body + directory + struct.pack('<4s4H2IH', b'PK\x05\x06', 0, 0, len(entries), len(entries),
                                          len(directory), len(body), 0)


def _deflated(blocks):
    """A local header and *blocks* empty deflate blocks: much to read, nothing unpacked."""
    packed = b'\x00\x00\x00\xff\xff' * blocks + b'\x03\x00'
    return struct.pack('<4s5H3I2H', b'PK\x03\x04', 20, 0, 8, 0, 33, 0, len(packed), 0, 5, 0) + b'a.txt' + packed


def test_zip_entries_over_the_same_bytes_are_refused(auth_client, monkeypatch):
    monkeypatch.setattr(zipfile.ZipFile, 'open', lambda *a, **k: pytest.fail('read'))
    one = _deflated(1000)
    same_offset = _zip_entries([(0, 0), (0, 0)], one)
    more_than_sent = _zip_entries([(0, 8000), (len(one), 8000)], one * 2)
    assert 8000 < len(more_than_sent) < 16000  # each size alone is plausible, not their sum
    for data in (same_offset, more_than_sent):
        assert _refused(auth_client, 400, _part('a.zip', data)) == 'a.zip is damaged or truncated'


def test_an_entry_is_never_read_past_its_compressed_size():
    """What the sum of the sizes bounds holds only if zipfile stops at the size of each entry."""
    data = _zip_entries([(0, 5000)], _deflated(4000))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        with archive.open(archive.infolist()[0]) as entry:
            raw, read = entry._fileobj, []
            entry._fileobj = type('Counted', (), {'read': lambda self, n: read.append(n) or raw.read(n),
                                                  'close': lambda self: raw.close()})()
            entry._left = entry._orig_file_size = 1
            entry.read(MB)
    assert sum(read) == 5000


def test_an_oversized_extra_field_is_refused_before_the_zip_is_opened(auth_client, pem, monkeypatch):
    def with_extra(size):
        info = zipfile.ZipInfo('a.pem')
        info.extra = struct.pack('<HH', 0xcafe, size - 4) + bytes(size - 4)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as z:
            z.writestr(info, pem)
        return _part('a.zip', buffer.getvalue())
    largest, larger = with_extra(archive_mod.MAX_ZIP_EXTRA), with_extra(archive_mod.MAX_ZIP_EXTRA + 1)
    assert _analyze(auth_client, largest)['summary']['total_objects'] == 1
    monkeypatch.setattr(archive_mod.zipfile, 'ZipFile', lambda *a, **k: pytest.fail('opened'))
    assert _refused(auth_client, 400, larger) == (
        'a.zip is damaged or its headers are oversized')


# ---- TAR extension headers ---------------------------------------------------------

def _block(data):
    return data + bytes(-len(data) % 512)


def _header(name, kind=tarfile.REGTYPE, payload=b'', size=None):
    info = tarfile.TarInfo(name)
    info.type, info.size = kind, len(payload) if size is None else size
    return info.tobuf(tarfile.USTAR_FORMAT) + _block(payload)


def _records(**values):
    out = b''
    for key, value in values.items():
        record = f' {key.replace("__", ".")}={value}\n'.encode()
        length = len(record) + 1
        while length != len(str(length)) + len(record):
            length += 1
        out += str(length).encode() + record
    return out


END = bytes(1024)
OVERSIZED = 'a.tar is damaged or its headers are oversized'


@pytest.mark.parametrize('kind', [tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.SOLARIS_XHDTYPE,
                                  tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK])
def test_an_oversized_extension_header_is_refused_before_it_is_read(auth_client, pem, monkeypatch, kind):
    payload = {tarfile.GNUTYPE_LONGNAME: b'n' * 9000, tarfile.GNUTYPE_LONGLINK: b'n' * 9000}.get(
        kind, _records(comment='c' * 9000))
    tar = _header('h', kind, payload) + _header('a.pem', payload=pem) + END
    monkeypatch.setattr(tarfile.TarInfo, '_proc_gnulong', lambda *a: pytest.fail('read'))
    monkeypatch.setattr(tarfile.TarInfo, '_proc_pax', lambda *a: pytest.fail('read'))
    assert _refused(auth_client, 400, _part('a.tar', tar)) == OVERSIZED


@pytest.mark.parametrize('fmt', [tarfile.GNU_FORMAT, tarfile.PAX_FORMAT], ids=['gnu', 'pax'])
def test_the_longest_path_of_a_system_is_read(auth_client, pem, fmt):
    tar = _tar({'d/' * 2040 + 'end.pem': pem}, fmt=fmt)
    assert _analyze(auth_client, _part('a.tar', tar))['summary']['total_objects'] == 1


def test_the_global_headers_of_a_tar_are_bounded_together(auth_client, pem):
    commit = _header('pax_global_header', tarfile.XGLTYPE, _records(comment='0123456789' * 4))
    file = _header('a.pem', payload=pem)
    assert _analyze(auth_client, _part('a.tar', commit + file + END))['summary']['total_objects'] == 1
    half = _header('g', tarfile.XGLTYPE, _records(comment='c' * 1100))
    assert _analyze(auth_client, _part('a.tar', half + file + END))['summary']['total_objects'] == 1
    assert _refused(auth_client, 400, _part('a.tar', half + file + half + file + END)) == OVERSIZED


def test_the_records_past_the_announced_size_of_a_header_count(auth_client, pem, monkeypatch):
    """tarfile reads the records of the whole block, whatever part of it the header announces."""
    file = _header('a.pem', payload=pem)
    records = _records(**{f'k{i}': i for i in range(40)})
    short = _header('g', tarfile.XGLTYPE, size=1) + _block(records)
    assert _analyze(auth_client, _part('a.tar', short * 4 + file + END))['summary']['total_objects'] == 1
    assert _refused(auth_client, 400, _part('a.tar', short * 5 + file + END)) == OVERSIZED
    monkeypatch.setattr(archive_mod, 'MAX_PAX_RECORDS', 39)
    assert _refused(auth_client, 400, _part('a.tar', _header('x', tarfile.XHDTYPE, size=1) + _block(records) + file + END)) == OVERSIZED


@pytest.mark.parametrize('kind', [tarfile.XGLTYPE, tarfile.GNUTYPE_LONGNAME])
def test_an_extension_header_of_negative_size_is_refused(auth_client, pem, kind):
    header = bytearray(_header('h', kind))
    header[124:136] = b'\xff' * 10 + (0x10000 - 4096).to_bytes(2, 'big')
    header[148:156] = b' ' * 8
    header[148:156] = b'%06o\0 ' % sum(header)
    assert _refused(auth_client, 400, _part('a.tar', bytes(header) + _header('a.pem', payload=pem) + END)) == OVERSIZED


def test_the_records_of_the_entries_are_bounded_for_the_import(auth_client, pem, monkeypatch):
    tar = _header('x', tarfile.XHDTYPE, _records(a=1, b=2, c=3)) + _header('a.pem', payload=pem) + END
    monkeypatch.setattr(archive_mod, 'MAX_PAX_RECORDS', 6)
    assert _analyze(auth_client, _part('a.tar', tar), _part('b.tar', tar))['summary']['total_objects']
    assert 'headers are oversized' in _refused(auth_client, 400, *[_part('a.tar', tar)] * 3)


def test_a_long_run_of_digits_in_a_pax_header_is_refused_before_tarfile_searches_it(auth_client, pem, monkeypatch):
    def with_digits(count):
        records = _records(comment='7' * count)
        return _part('a.tar', _header('x', tarfile.XHDTYPE, records) + _header('a.pem', payload=pem) + END)
    assert _analyze(auth_client, with_digits(100))['summary']['total_objects'] == 1
    monkeypatch.setattr(tarfile.TarInfo, '_proc_pax', lambda *a: pytest.fail('read'))
    assert _refused(auth_client, 400, with_digits(101)) == OVERSIZED


def _gnu_sparse(blocks):
    """The header of a GNU sparse file whose map goes on over *blocks* blocks."""
    header = bytearray(_header('s.pem', tarfile.GNUTYPE_SPARSE))
    header[482] = 1
    header[148:156] = b' ' * 8
    header[148:156] = b'%06o\0 ' % sum(header)
    return bytes(header) + b''.join(bytes(504) + bytes([i < blocks - 1]) + bytes(7) for i in range(blocks))


def test_a_sparse_file_is_named_and_its_map_is_not_followed(auth_client, pem):
    # PAX sparse 1.0: the map opens the content; here it announces more numbers than the file holds
    marks = _records(GNU__sparse__major=1, GNU__sparse__minor=0, GNU__sparse__name='s.pem')
    pax = _header('x', tarfile.XHDTYPE, marks) + _header('GNUSparseFile.0/s.pem', payload=b'999999999\n1\n')
    for sparse in (_gnu_sparse(3), pax):
        data = _analyze(auth_client, _part('a.tar', sparse * 2 + _header('a.pem', payload=pem) + END))
        assert len(data['objects']) == 1
        assert data['validation']['warnings'][:2] == ['a.tar/s.pem is not a regular file: it is not read'] * 2
    assert _refused(auth_client, 400, _part('a.tar', _gnu_sparse(17) + END)) == OVERSIZED


def test_extension_headers_in_a_chain_count_as_entries(auth_client, pem, monkeypatch):
    link = _header('l', tarfile.GNUTYPE_LONGNAME, b'n.pem\0')
    file = _header('a.pem', payload=pem)
    monkeypatch.setattr(archive_mod, 'MAX_ARCHIVE_ENTRIES', 8)
    _analyze(auth_client, _part('a.tar', (link * 4 + file) * 8 + END))
    assert 'too many entries' in _refused(auth_client, 413, _part('a.tar', link * 13 + file + END))


def test_the_entries_of_a_tar_are_not_kept(pem):
    """Each entry holds a copy of the global records."""
    records = _records(**{f'k{i}': i for i in range(180)})
    tar = _header('g', tarfile.XGLTYPE, records) + _header('a.txt') * 4000 + END
    refusal, peak = _peak(lambda: _open(tar))
    assert 'holds no file to import' in str(refusal)
    assert peak < 24 * MB


@pytest.mark.parametrize('build', [
    lambda name: _header('l', tarfile.GNUTYPE_LONGNAME, name) + _header('a') + END,
    lambda name: _header('x', tarfile.XHDTYPE, _records(path=name.decode())) + _header('a') + END,
    lambda name: _zip({name.decode(): b''})], ids=['gnu', 'pax', 'zip'])
def test_a_long_name_is_cut_before_it_is_cleaned(monkeypatch, build):
    cleaned = []
    monkeypatch.setattr(archive_mod, 'clean_text', lambda text: cleaned.append(len(text)) or text)
    opener = ArchiveOpener(api.MAX_IMPORT_CONTENT_BYTES, api.MAX_IMPORT_PARTS, api.MAX_PART_NAME)
    with pytest.raises(ArchiveRefused):
        opener.open('a.bin', base64.b64encode(build(b'x/' * 4000 + b'the-end.txt')).decode())
    assert sum(cleaned) <= 2 * api.MAX_PART_NAME + 1 and len(cleaned) <= 2 * api.MAX_PART_NAME
    (kind, message), = opener._problems
    assert '/x/the-end.txt is not imported' in message


# ---- bounds ----------------------------------------------------------------------

def _peak(call):
    tracemalloc.start()
    try:
        return call(), tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def _open(data, **kw):
    opener = ArchiveOpener(**{'max_bytes': api.MAX_IMPORT_CONTENT_BYTES, 'max_parts': api.MAX_IMPORT_PARTS,
                              'max_name': api.MAX_PART_NAME, **kw})
    encoded = base64.b64encode(data).decode()
    with pytest.raises(ArchiveRefused) as refusal:
        opener.open('a.bin', encoded)
    return refusal.value


BOMB = bytes(96 * MB)


@pytest.mark.parametrize('build,entry', [(_zip, 'a.pem'), (_tgz, 'a.pem'), (_tgz, 'README'), (_tgz, '.DS_Store')],
                         ids=['zip', 'tgz', 'tgz not read', 'tgz ignored'])
def test_a_bomb_stops_at_the_bound(auth_client, pem, build, entry):
    """Read or skipped by the import, what unpacks past the bound is never held whole."""
    data = build({'ok.pem': pem, entry: BOMB})
    assert len(data) < MB
    refusal, peak = _peak(lambda: _open(data))
    assert refusal.status == 413 and 'exceeds the maximum import size' in str(refusal)
    assert peak < 64 * MB
    assert 'exceeds the maximum import size' in _refused(auth_client, 413, _part('a.bin', data))


def _announce(data, size):
    """The ZIP *data* of one entry, its unpacked size announced as *size* in both of its headers."""
    data = bytearray(data)
    for magic, at in ((b'PK\x03\x04', 22), (b'PK\x01\x02', 24)):
        struct.pack_into('<I', data, data.index(magic) + at, size)
    return bytes(data)


@pytest.mark.parametrize('content,size', [(BOMB, 100), (BOMB, 0), (b'-----BEGIN x', 3 * 1024 * MB), (b'-----BEGIN x', 13)],
                         ids=['bomb said small', 'bomb said empty', 'small said huge', 'one byte more'])
def test_a_size_the_zip_announces_wrongly_is_a_damage_whatever_it_says(auth_client, content, size):
    data = _announce(_zip({'a.pem': content}), size)
    refusal, peak = _peak(lambda: _open(data))
    assert (refusal.status, str(refusal)) == (400, 'a.bin is damaged or truncated')
    assert peak < 16 * MB
    assert _refused(auth_client, 400, _part('a.zip', data)) == 'a.zip is damaged or truncated'


def test_a_large_file_the_import_skips_does_not_count_as_content(auth_client, pem):
    files = {'manual.pdf': bytes(api.MAX_IMPORT_CONTENT_BYTES + MB), 'a.pem': pem}
    for name, build in (('a.zip', _zip), ('a.tar.gz', _tgz)):
        assert _analyze(auth_client, _part(name, build(files)))['summary']['total_objects'] == 1


@each_format
def test_too_many_entries_are_refused(auth_client, pem, name, build):
    files = {f'{i}/': b'' for i in range(MAX_ARCHIVE_ENTRIES)}
    assert _refused(auth_client, 413, _part(name, build({'a.pem': pem, **files}))) == (
        f'{name} holds too many entries: at most {MAX_ARCHIVE_ENTRIES} per import, folders included')


def test_the_entries_of_a_zip_are_counted_before_it_is_opened(monkeypatch):
    data = bytearray(_zip({f'{i}/': b'' for i in range(MAX_ARCHIVE_ENTRIES + 1)}))
    data[-14:-10] = struct.pack('<HH', 1, 1)  # the end record announces a single entry
    monkeypatch.setattr(archive_mod.zipfile, 'ZipFile', lambda *a, **k: pytest.fail('opened'))
    assert _open(bytes(data)).status == 413


def test_the_gzip_members_of_an_import_are_counted_before_they_are_read(auth_client, pem, monkeypatch):
    tar = _tar({'a.pem': pem})
    split = _part('a.tgz', b''.join(gzip.compress(tar[i:i + 1024]) for i in range(0, len(tar), 1024)))
    assert _analyze(auth_client, split)['summary']['total_objects'] == 1
    empty = _part('a.tgz', gzip.compress(b'') * (archive_mod.MAX_GZIP_MEMBERS // 2) + gzip.compress(tar))
    assert _analyze(auth_client, empty)['summary']['total_objects'] == 1
    message = 'a.tgz holds too many gzip members: at most 2000 per import'
    assert _refused(auth_client, 413, empty, empty) == message
    monkeypatch.setattr(archive_mod.gzip, 'GzipFile', lambda *a, **k: pytest.fail('read'))
    assert _refused(auth_client, 413, _part('a.tgz', gzip.compress(b'') * 2001)) == message


def test_the_archives_of_one_import_share_its_bounds(auth_client, monkeypatch):
    pem_like = b'-----BEGIN x' + b'x' * 1000
    monkeypatch.setattr(api, 'MAX_IMPORT_CONTENT_BYTES', 2500)
    one, plain = _part('a.zip', _zip({'a.pem': pem_like})), {'name': 'p.pem', 'content': pem_like.decode()}
    _analyze(auth_client, one, plain)
    _analyze(auth_client, one, one)
    for parts in ([one, one, one], [one, plain, plain], [plain, one, one]):
        assert _refused(auth_client, 413, *parts).startswith('a.zip exceeds the maximum import size')
    monkeypatch.setattr(archive_mod, 'MAX_ARCHIVE_ENTRIES', 1)
    assert 'too many entries' in _refused(auth_client, 413, one, one)
    # Skipped bytes of a TAR.GZ: 4 times the cap, for all of them
    skipping = _part('a.tgz', _tgz({'a.pem': b'-----BEGIN x'}, fmt=tarfile.USTAR_FORMAT))
    monkeypatch.setattr(archive_mod, 'MAX_ARCHIVE_ENTRIES', 100)
    monkeypatch.setattr(api, 'MAX_IMPORT_CONTENT_BYTES', 4000)  # one tar unpacks to 10240 bytes
    _analyze(auth_client, skipping)
    assert 'files not imported included' in _refused(auth_client, 413, skipping, skipping)


@each_format
def test_a_binary_file_is_measured_as_the_form_sends_it(auth_client, monkeypatch, name, build):
    der = b'\x30\x82' + (1500).to_bytes(2, 'big') + b'\x02\x82' + (1496).to_bytes(2, 'big') + bytes(1496)
    sent = len(import_text('.der', der))
    assert len(der) < 1600 < 2000 < sent
    monkeypatch.setattr(archive_mod, 'TAR_STREAM_FACTOR', 100)
    monkeypatch.setattr(ArchiveOpener, '_decode', lambda self, encoded: base64.b64decode(encoded))
    monkeypatch.setattr(api, 'MAX_IMPORT_CONTENT_BYTES', sent)
    _analyze(auth_client, _part(name, build({'a.der': der})))
    monkeypatch.setattr(api, 'MAX_IMPORT_CONTENT_BYTES', sent - 1)
    assert 'exceeds the maximum import size' in _refused(auth_client, 413, _part(name, build({'a.der': der})))


@each_format
def test_the_blanks_of_a_file_count_as_unpacked(auth_client, monkeypatch, name, build):
    """Base64 folded with blanks is sent without them, but each file is read whole: they pack to nothing."""
    blanks = b'QUJD' * 10 + b' \n' * 1000
    monkeypatch.setattr(api, 'MAX_IMPORT_CONTENT_BYTES', 5000)
    monkeypatch.setattr(archive_mod, 'TAR_STREAM_FACTOR', 100)
    monkeypatch.setattr(ArchiveOpener, '_decode', lambda self, encoded: base64.b64decode(encoded))
    _analyze(auth_client, _part(name, build({'0.pem': blanks, '1.pem': blanks})))
    assert 'exceeds the maximum import size' in _refused(
        auth_client, 413, _part(name, build({f'{i}.pem': blanks for i in range(3)})))


def test_the_packed_archives_are_bounded_before_they_are_decoded(auth_client, monkeypatch):
    monkeypatch.setattr(api, 'MAX_IMPORT_CONTENT_BYTES', 3000)
    half = _zip({'a.pem': b'-----BEGIN x', 'junk.txt': os.urandom(1500)})
    _analyze(auth_client, _part('a.zip', half))
    assert 'of archives)' in _refused(auth_client, 413, _part('a.zip', half), _part('b.zip', half))
    monkeypatch.setattr(archive_mod.base64, 'b64decode', lambda *a, **k: pytest.fail('decoded'))
    assert 'of archives)' in _refused(auth_client, 413, {'name': 'a.zip', 'archive': 'A' * 4004})


def test_the_files_of_the_archives_count_as_parts(auth_client, monkeypatch):
    monkeypatch.setattr(api, 'MAX_IMPORT_PARTS', 3)
    two = _part('a.zip', _zip({'a.pem': b'-----BEGIN x', 'b.pem': b'-----BEGIN x', 'c.txt': b'x'}))
    plain = {'name': 'p.pem', 'content': 'x'}
    _analyze(auth_client, two, plain)
    for parts in ([two, two], [two, plain, plain], [plain, plain, two]):
        assert _refused(auth_client, 413, *parts) == 'a.zip holds too many files: at most 3 per import'


# ---- the archives UCM makes ------------------------------------------------------

@pytest.mark.skipif(not key_algorithms.mldsa_supported(), reason='this build has no ML-DSA')
@pytest.mark.parametrize('password', [None, 'BundlePass123!'])
def test_the_hybrid_bundle_imports_back_with_its_keys(app, auth_client, create_ca, password):
    a, b = _pair(auth_client, create_ca, f'bundle-{uuid.uuid4().hex[:8]}.example.com')
    bundle = auth_client.post(f"/api/v2/certificates/{a['id']}/export", json={
        'format': 'hybrid-bundle', 'include_key': True, **({'password': password} if password else {})})
    assert bundle.mimetype == 'application/zip', bundle.data
    from services.cert_service import CertificateService
    with app.app_context():
        for row in (b, a):
            CertificateService.delete_certificate(row['id'], username='test')
    part = _part('pair_hybrid.zip', bundle.data)
    found = _analyze(auth_client, part, password=password)
    assert found['validation']['errors'] == [] and found['summary']['matched_key_pairs'] == 2
    r = auth_client.post(EXECUTE, json={'parts': [part], 'password': password})
    data = get_json(r)['data']
    assert (data['certificates_imported'], data['keys_matched'], data['errors']) == (2, 2, []), data


def test_the_zip_of_the_ssl_checker_imports_back(auth_client):
    zipped = _contract('ssl_batch_zip.json')['zip']  # built by sslBatchZip.js, as its vitest checks
    data = _analyze(auth_client, {'name': 'ssl-certificates.zip', 'archive': zipped})
    assert data['validation']['errors'] == []
    assert not [w for w in data['validation']['warnings'] if w.startswith('ssl-certificates.zip')]
    assert [o['is_ca'] for o in data['objects']] == [False, True, False, True]
