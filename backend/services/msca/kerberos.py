"""Kerberos sign-in of a Microsoft CA connection, on certsrv and on the WinRM channel.

A saved connection acquires its initiator credential from its own keytab into an in-memory
ticket cache of its own, kept while the keytab file and the principal stay the same: no
process-wide ticket cache, environment variable or lock. GSSAPI comes from python-gssapi,
which ``pyspnego[kerberos]`` installs.
"""
import base64
import ctypes
import itertools
import logging
import os
import re
import threading
from typing import NamedTuple, Optional
from urllib.parse import urlparse

from requests.auth import AuthBase
from requests.cookies import extract_cookies_to_jar

logger = logging.getLogger(__name__)

KRB5_MECH = '1.2.840.113554.1.2.2'
MISSING_LIBRARY = ('Kerberos sign-in needs the gssapi library of pyspnego[kerberos] '
                   '(pip install "pyspnego[kerberos]")')
_FILE_TYPES = ('FILE', 'WRFILE')
# KRB5_FCC_NOFILE: a readable client keytab gave MIT no initial credential for the name
_NO_INITIAL_CREDENTIAL = 2529639107
_NEGOTIATE = re.compile(r'(?:^|,)\s*Negotiate(?:\s+([^,\s]+))?\s*(?=,|$)', re.I)


class MSCAKerberosError(Exception):
    """A Kerberos sign-in to the CA failed: the message names the cause, never a secret."""


class MSCAKerberosUnverifiedAnswer(MSCAKerberosError):
    """The server answered the request but failed mutual authentication: it may have acted on it."""


class KerberosFipsRefused(MSCAKerberosError):
    """FIPS mode refuses Kerberos on the Kerberos library this process loaded (fips_crypto_problem)."""


def gssapi_available():
    try:
        import gssapi  # noqa: F401
    except ImportError:
        return False
    return True


def _gssapi():
    try:
        import gssapi
    except ImportError:
        raise MSCAKerberosError(MISSING_LIBRARY) from None
    return gssapi


_PROC_MAPS = '/proc/self/maps'


class _Transient(str):
    """A verdict met on a file that could not be read, or before the extension loads: not kept."""


class FipsVerdict(NamedTuple):
    """What the Kerberos library this process loaded gives FIPS mode. ``problem`` refuses it in
    any environment; ``krb5kdf`` is how its OpenSSL serves KRB5KDF: 'approved', 'unapproved' (by
    the fips provider, without fips=yes), 'outside' (only by another provider), 'unjudged' (its
    OpenSSL is not in FIPS mode, so FIPS mode's providers are not measured), None unmeasured."""
    problem: Optional[str] = None
    krb5kdf: Optional[str] = None


_kept_verdict = ()  # (FipsVerdict,) once judged on the mapped files: the code they hold no longer changes

# MIT krb5 t_cksums.c: hmac-sha1-96-aes256 (cksumtype 16) of "fourteen" under an aes256-cts-hmac-sha1-96
# key (enctype 18), key usage 4; its key Kc is derived as RFC 3961 says, through KRB5KDF
_MIT_VECTOR = (16, 18, 4,
               bytes.fromhex('B1AE4CD8462AFF1677053CC9279AAC30B796FB81CE21474DD3DDBCFEA4EC76D7'),
               b'fourteen', bytes.fromhex('E08739E3279E2903EC8E3836'))
_NO_AD_KEYS = ('the Kerberos library cannot derive the keys of the AES-SHA1 encryption types '
               'Active Directory uses: ')
# fetch queries under the global default properties (fips=yes in FIPS mode); -fips drops that clause
_KRB5KDF_QUERIES = (('approved', b'provider=fips,fips=yes'), ('unapproved', b'provider=fips,-fips'),
                    ('outside', b'provider!=fips,-fips'))


def forget_fips_verdict():
    global _kept_verdict
    _kept_verdict = ()


def _gssapi_extension():
    """The file of python-gssapi's compiled extension that acquires credentials, or None."""
    try:
        from gssapi.raw import creds
    except ImportError:
        return None
    return getattr(creds, '__file__', None)


def _mapped_files():
    """The paths of the files mapped in this process, in map order; None when unreadable."""
    files = {}
    try:
        with open(_PROC_MAPS, encoding='utf-8', errors='replace') as handle:
            for line in handle:
                fields = line.rstrip('\n').split(maxsplit=5)
                if len(fields) == 6 and fields[5].startswith('/'):
                    files.setdefault(fields[5])
    except OSError:
        return None
    return list(files)


def _resolve(soname, mapped):
    """(the mapped file whose DT_SONAME is ``soname``, None), else (None, why it is unknown)."""
    from utils.elf_needed import dynamic_names
    stem = soname.split('.so', 1)[0]
    found = []
    for path in mapped:
        if not os.path.basename(path).startswith(stem):
            continue
        try:
            if dynamic_names(path)[0] == soname:
                found.append(path)
        except (OSError, ValueError) as e:
            return None, _Transient(f'{path} cannot be read ({e})')
    if len(found) != 1:
        return None, f'{soname} is not loaded' if not found else f'several files of {soname} are loaded'
    return found[0], None


def _needed(path):
    from utils.elf_needed import needed_libraries
    try:
        return needed_libraries(path), None
    except (OSError, ValueError) as e:
        return None, _Transient(f'{path} cannot be read ({e})')


def _soname_needed(needed, stem):
    # a wheel's bundled copy is renamed <stem>-<hash>.so.N by auditwheel
    return next((n for n in needed if n.startswith((stem + '.so', stem + '-'))), None)


def _reached(path, stem, mapped):
    """((file, soname), None) of the library ``path`` needs whose name starts with ``stem``,
    resolved by soname among the mapped files; else (None, why not)."""
    needed, problem = _needed(path)
    if problem:
        return None, problem
    soname = _soname_needed(needed, stem)
    if soname is None:
        return None, f'{path} needs no {stem}'
    found, problem = _resolve(soname, mapped)
    return (None, problem) if problem else ((found, soname), None)


def _loaded_libraries():
    """({'libgssapi_krb5', 'libk5crypto', 'libkrb5': (file, soname), 'mapped': files}, None) that
    python-gssapi's extension reaches through its libgssapi_krb5, each resolved by soname among
    the mapped files; else (None, why not)."""
    extension = _gssapi_extension()
    if not extension:
        return None, _Transient('the gssapi extension module is not found')
    mapped = _mapped_files()
    if mapped is None:
        return None, _Transient(f'{_PROC_MAPS} cannot be read')
    real = {os.path.realpath(p): p for p in mapped}
    if os.path.realpath(extension) not in real:
        # replaced on disk since it was loaded: the next call judges again
        if any(p.endswith(' (deleted)') and os.path.realpath(p[:-len(' (deleted)')]) == os.path.realpath(extension)
               for p in mapped):
            return None, _Transient(f'the gssapi extension {extension} was replaced on disk')
        return None, f'the gssapi extension {extension} is not loaded'
    gssapi_krb5, problem = _reached(real[os.path.realpath(extension)], 'libgssapi_krb5', mapped)
    if problem:
        return None, problem
    libraries = {'mapped': mapped, 'libgssapi_krb5': gssapi_krb5}
    for stem in ('libk5crypto', 'libkrb5'):
        libraries[stem], problem = _reached(gssapi_krb5[0], stem, mapped)
        if problem:
            return None, problem
    return libraries, None


def _loaded_k5crypto():
    """(path, None) of the libk5crypto python-gssapi's extension reaches, else (None, why not)."""
    libraries, problem = _loaded_libraries()
    return (None, problem) if problem else (libraries['libk5crypto'][0], None)


def _opened(soname):
    """The library of ``soname`` this process has loaded: RTLD_NOLOAD never maps another file."""
    return ctypes.CDLL(soname, mode=os.RTLD_NOLOAD)


def _openssl_fips_mode(soname):
    """Whether the libcrypto of ``soname`` fetches with fips=yes by default (FIPS mode)."""
    lib = _opened(soname)
    lib.EVP_default_properties_is_fips_enabled.restype = ctypes.c_int
    lib.EVP_default_properties_is_fips_enabled.argtypes = [ctypes.c_void_p]
    return bool(lib.EVP_default_properties_is_fips_enabled(None))


def _krb5kdf_fetch(soname):
    """fetch(query): whether the libcrypto of ``soname`` fetches KRB5KDF under ``query``."""
    lib = _opened(soname)
    lib.EVP_KDF_fetch.restype = ctypes.c_void_p
    lib.EVP_KDF_fetch.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lib.EVP_KDF_free.argtypes = [ctypes.c_void_p]

    def fetch(query):
        kdf = lib.EVP_KDF_fetch(None, b'KRB5KDF', query)
        if kdf:
            lib.EVP_KDF_free(kdf)
        lib.ERR_clear_error()  # a failed fetch leaves its error on the thread's queue
        return bool(kdf)
    return fetch


def _krb5kdf_served(fetch):
    """'approved', 'unapproved' or 'outside' (FipsVerdict.krb5kdf), None when no provider serves it."""
    return next((state for state, query in _KRB5KDF_QUERIES if fetch(query)), None)


class _Data(ctypes.Structure):
    _fields_ = [('magic', ctypes.c_int32), ('length', ctypes.c_uint), ('data', ctypes.c_char_p)]


class _KeyBlock(ctypes.Structure):
    _fields_ = [('magic', ctypes.c_int32), ('enctype', ctypes.c_int32), ('length', ctypes.c_uint),
                ('contents', ctypes.c_char_p)]


class _Checksum(ctypes.Structure):
    _fields_ = [('magic', ctypes.c_int32), ('checksum_type', ctypes.c_int32), ('length', ctypes.c_uint),
                ('contents', ctypes.c_void_p)]


def _derivation_problem(k5crypto, krb5, crypto=None, vector=_MIT_VECTOR):
    """None when the loaded krb5 computes ``vector`` (cksumtype, enctype, usage, key, data, checksum)
    with krb5_c_make_checksum, in this process's OpenSSL and configuration; else why not.
    ``crypto``: the libcrypto soname libk5crypto runs on, whose error queue a failure leaves clean."""
    cksumtype, enctype, usage, key, data, expected = vector
    k5, kr = _opened(k5crypto), _opened(krb5)
    kr.krb5_init_context.argtypes = [ctypes.c_void_p]
    kr.krb5_free_context.argtypes = [ctypes.c_void_p]
    kr.krb5_get_error_message.restype = ctypes.c_void_p
    kr.krb5_get_error_message.argtypes = [ctypes.c_void_p, ctypes.c_int32]
    kr.krb5_free_error_message.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kr.krb5_free_checksum_contents.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k5.krb5_c_make_checksum.restype = ctypes.c_int32
    k5.krb5_c_make_checksum.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p, ctypes.c_int32,
                                        ctypes.c_void_p, ctypes.c_void_p]
    context = ctypes.c_void_p()
    code = kr.krb5_init_context(ctypes.byref(context))
    if code:
        return _Transient(f'the Kerberos library cannot start a context (error {code})')
    try:
        keyblock = _KeyBlock(0, enctype, len(key), key)
        text = _Data(0, len(data), data)
        checksum = _Checksum()
        code = k5.krb5_c_make_checksum(context, cksumtype, ctypes.byref(keyblock), usage,
                                       ctypes.byref(text), ctypes.byref(checksum))
        if code:
            if crypto:
                _opened(crypto).ERR_clear_error()  # a failed fetch leaves its error on the thread's queue
            message = kr.krb5_get_error_message(context, code)
            try:
                why = ctypes.string_at(message).decode('utf-8', 'replace') if message else f'error {code}'
            finally:
                if message:
                    kr.krb5_free_error_message(context, message)
            return f'{_NO_AD_KEYS}KRB5KDF (RFC 3961) is not reachable ({why})'
        try:
            value = ctypes.string_at(checksum.contents, checksum.length)
        finally:
            kr.krb5_free_checksum_contents(context, ctypes.byref(checksum))
        return None if value == expected else f'{_NO_AD_KEYS}its checksum of a known test vector is wrong'
    finally:
        kr.krb5_free_context(context)


def fips_verdict():
    """The FipsVerdict of the Kerberos library python-gssapi runs on, judged on the files mapped
    in this process, not a search path; unknown is a refusal. The first verdict judged on them is
    kept, so an update deleting them changes nothing."""
    global _kept_verdict
    if _kept_verdict:
        return _kept_verdict[0]
    if not gssapi_available():
        return FipsVerdict(MISSING_LIBRARY)
    verdict = _judge()
    if isinstance(verdict.problem, _Transient):
        return FipsVerdict(str(verdict.problem))
    _kept_verdict = (verdict,)
    return verdict


def fips_crypto_problem():
    """None when FIPS mode may run Kerberos on the library this process loaded, else why not."""
    return fips_verdict().problem


def fips_krb5kdf_warning():
    """'not_approved' (the module serves KRB5KDF, unapproved), 'default_provider' (only another
    provider serves it, as on RHEL in FIPS mode) or 'unjudged' (not judged outside FIPS mode)
    where Kerberos runs; else None."""
    if fips_crypto_problem():
        return None
    return {'unapproved': 'not_approved', 'outside': 'default_provider',
            'unjudged': 'unjudged'}.get(fips_verdict().krb5kdf)


def _judge():
    """Its libk5crypto on a libcrypto in FIPS mode, deriving the AES-SHA1 keys of Active Directory,
    with KRB5KDF served by the module; outside a FIPS process only the first two are judged."""
    import fips_mode
    libraries, problem = _loaded_libraries()
    if problem:
        return FipsVerdict(problem)
    k5crypto = libraries['libk5crypto']
    needed, problem = _needed(k5crypto[0])
    if problem:
        return FipsVerdict(problem)
    if _soname_needed(needed, 'libcrypto') is None:
        return FipsVerdict(f'{k5crypto[0]} does its own cryptography, outside the FIPS module')
    crypto, problem = _reached(k5crypto[0], 'libcrypto', libraries['mapped'])
    if problem:
        return FipsVerdict(problem)
    try:
        in_fips_mode = _openssl_fips_mode(crypto[1])
        if not in_fips_mode and fips_mode.provider_active():
            return FipsVerdict(f'the OpenSSL the Kerberos library uses ({crypto[0]}) is not in FIPS mode')
        problem = _derivation_problem(k5crypto[1], libraries['libkrb5'][1], crypto=crypto[1])
        if problem:
            return FipsVerdict(problem)
        if not in_fips_mode:
            # outside FIPS mode, the providers are not those FIPS mode loads: said, not judged
            return FipsVerdict(krb5kdf='unjudged')
        served = _krb5kdf_served(_krb5kdf_fetch(crypto[1]))
    except (OSError, AttributeError) as e:
        return FipsVerdict(f'the Kerberos library cannot be probed ({e})')
    if served is None:
        return FipsVerdict(f'no provider of {crypto[0]} serves KRB5KDF (RFC 3961): where the Kerberos '
                           'library derives its keys is unknown')
    return FipsVerdict(krb5kdf=served)


def refuse_outside_fips_module():
    """In FIPS mode, KerberosFipsRefused unless fips_crypto_problem() lets Kerberos run here."""
    import fips_mode
    if not fips_mode.enabled():
        return
    problem = fips_crypto_problem()
    if problem:
        raise KerberosFipsRefused(f'Kerberos sign-in not available in FIPS mode: {problem}')


def gss_cause(err):
    """The readable part of a GSSAPI error: its mechanism statuses, else its general ones."""
    for code, major in ((getattr(err, 'min_code', 0), False), (getattr(err, 'maj_code', 0), True)):
        if not code:
            continue
        try:
            texts = [t for t in err.get_all_statuses(code, major) if t]
        except Exception:  # noqa: BLE001
            texts = []
        if texts:
            return '; '.join(dict.fromkeys(texts))
    return str(err) or type(err).__name__


def managed_keytab_error(path):
    """Why ``path`` cannot be a client keytab, or None.
    A file of UCM's data folder (the acceptor keytab among them) is never one."""
    if not path or not str(path).strip():
        return None
    value = str(path).strip()
    kind, sep, rest = value.partition(':')
    if sep and kind.upper() in _FILE_TYPES:
        value = rest
    elif sep and not os.path.isabs(value):
        return 'kerberos_keytab_path must be a keytab file path'
    from config.settings import DATA_DIR
    resolved = os.path.realpath(value)
    data_dir = os.path.realpath(str(DATA_DIR))
    if os.path.commonpath([resolved, data_dir]) == data_dir:
        return 'kerberos_keytab_path must not point inside the UCM data folder'
    return None


def _keytab_file(keytab):
    kind, sep, rest = keytab.partition(':')
    return rest if sep and kind.upper() in _FILE_TYPES else keytab


def _destroy_ccache(name):
    try:
        import krb5
        ctx = krb5.init_context()
        krb5.cc_destroy(ctx, krb5.cc_resolve(ctx, name.encode()))
    except Exception:  # noqa: BLE001 - best effort: an in-memory cache dies with the process anyway
        pass


class Credential:
    """An initiator credential and the in-memory ticket cache that only it uses (None: the default)."""

    def __init__(self, creds, ccache=None):
        self.creds = creds
        self.ccache = ccache

    def __del__(self):
        # Released last by whoever held it, a sign-in in flight included
        self.creds = None
        try:
            if self.ccache:
                _destroy_ccache(self.ccache)
        except Exception:  # noqa: BLE001 - interpreter shutdown
            pass


_HELD = {}                      # (connection id, channel) -> (fingerprint, Credential)
_HELD_LOCK = threading.Lock()   # guards the dictionary only: no KDC exchange runs under it
_SERIAL = itertools.count(1)


def forget(connection_id):
    """Drop the credentials a deleted connection holds."""
    with _HELD_LOCK:
        for key in [k for k in _HELD if k[0] == connection_id]:
            del _HELD[key]


def initiator_credential(connection_id, principal, keytab, channel='certsrv'):
    """The credential a connection signs in with.

    With a keytab: acquired from that keytab alone into a memory cache of its own, and acquired
    again whenever the keytab file, its path or the principal changes; ``connection_id`` None
    (a form being tested) keeps nothing. Without a keytab: the tickets the process holds.
    """
    gssapi = _gssapi()
    refuse_outside_fips_module()
    error = managed_keytab_error(keytab)
    if error:
        raise ValueError(error)
    mech = gssapi.OID.from_int_seq(KRB5_MECH)
    try:
        name = gssapi.Name(principal, gssapi.NameType.kerberos_principal) if principal else None
        if not keytab:
            if name is None:
                return Credential(None)
            return Credential(gssapi.Credentials(name=name, usage='initiate', mechs=[mech]))
    except gssapi.exceptions.GSSError as e:
        raise MSCAKerberosError(f'Kerberos sign-in failed: {gss_cause(e)}') from None

    key = (connection_id, channel)
    try:
        st = os.stat(_keytab_file(keytab))
        with open(_keytab_file(keytab), 'rb'):
            pass
    except OSError as e:
        if connection_id is not None:
            with _HELD_LOCK:
                _HELD.pop(key, None)
        raise MSCAKerberosError(f'Kerberos sign-in failed: the keytab {keytab} cannot be read '
                                f'({e.strerror or e})') from None
    fingerprint = (principal or '', keytab, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    if connection_id is not None:
        with _HELD_LOCK:
            held = _HELD.get(key)
        if held is not None and held[0] == fingerprint:
            return held[1]

    ccache = f'MEMORY:ucm-msca-{connection_id if connection_id is not None else "unsaved"}-{next(_SERIAL)}'
    try:
        creds = gssapi.Credentials(name=name, usage='initiate', mechs=[mech],
                                   store={'client_keytab': keytab, 'ccache': ccache})
    except gssapi.exceptions.GSSError as e:
        _destroy_ccache(ccache)
        if connection_id is not None:
            with _HELD_LOCK:
                _HELD.pop(key, None)
        if getattr(e, 'min_code', 0) == _NO_INITIAL_CREDENTIAL:
            raise MSCAKerberosError(f'Kerberos sign-in failed: the keytab {keytab} holds no key for '
                                    f'{principal or "a principal"}') from None
        raise MSCAKerberosError(f'Kerberos sign-in failed: {gss_cause(e)}') from None
    credential = Credential(creds, ccache)
    if connection_id is not None:
        with _HELD_LOCK:
            _HELD[key] = (fingerprint, credential)
    return credential


def _negotiate_token(response):
    """The Negotiate token of a response: None without a Negotiate challenge, b'' for a bare one."""
    match = _NEGOTIATE.search(response.headers.get('www-authenticate') or '')
    if match is None:
        return None
    try:
        return base64.b64decode(match.group(1)) if match.group(1) else b''
    except ValueError:
        return b''


def _channel_bindings(response):
    """tls-server-end-point (RFC 5929) of the server certificate, as requests-kerberos sends it."""
    try:
        der = response.raw._fp.fp.raw._sock.getpeercert(True)
    except AttributeError:
        return None
    if not der:
        return None
    from cryptography import x509
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes
    try:
        algorithm = x509.load_der_x509_certificate(der).signature_hash_algorithm
    except (UnsupportedAlgorithm, ValueError):
        return None
    if algorithm is None:
        return None
    if algorithm.name in ('md5', 'sha1'):
        algorithm = hashes.SHA256()
    digest = hashes.Hash(algorithm)
    digest.update(der)
    from gssapi.raw import ChannelBindings
    return ChannelBindings(application_data=b'tls-server-end-point:' + digest.finalize())


class KerberosAuth(AuthBase):
    """HTTP Negotiate with the Kerberos mechanism, for one connection.

    What requests-kerberos does (a token on a Negotiate 401, the request sent again on its
    connection with its cookies and body rewound, mutual authentication of the answer, channel
    binding over TLS, one context per host, optional preemptive token), but a GSSAPI failure or
    a refused token raises MSCAKerberosError instead of handing back the 401.
    """

    def __init__(self, credential, *, mutual_required=False, preemptive=False, service='HTTP',
                 hostname_override=None, delegate=False, send_cbt=True):
        self._acquire = credential      # callable giving a Credential, called at the first token
        self._credential = None
        self.mutual_required = mutual_required
        self.force_preemptive = preemptive
        self.service = service
        self.hostname_override = hostname_override
        self.delegate = delegate
        self.send_cbt = send_cbt
        self.contexts = {}
        self.auth_done = False
        self.pos = None
        self._cbt = None
        self._cbt_tried = False

    def _token(self, host):
        gssapi = _gssapi()
        if self._credential is None:
            self._credential = self._acquire()
        flags = gssapi.RequirementFlag.mutual_authentication | gssapi.RequirementFlag.out_of_sequence_detection
        if self.delegate:
            flags |= gssapi.RequirementFlag.delegate_to_peer
        try:
            target = gssapi.Name(f'{self.service}@{self.hostname_override or host}',
                                 gssapi.NameType.hostbased_service)
            ctx = gssapi.SecurityContext(name=target, creds=self._credential.creds, usage='initiate',
                                         mech=gssapi.OID.from_int_seq(KRB5_MECH), flags=flags,
                                         channel_bindings=self._cbt)
            self.contexts[host] = ctx
            token = ctx.step(None)
        except gssapi.exceptions.GSSError as e:
            raise MSCAKerberosError(f'Kerberos sign-in to {host} failed: {gss_cause(e)}') from None
        return 'Negotiate ' + base64.b64encode(token or b'').decode('ascii')

    def __call__(self, request):
        if self.force_preemptive and not self.auth_done:
            request.headers['Authorization'] = self._token(urlparse(request.url).hostname)
            # Sent before the TLS socket exists: a refusal may be for the missing channel binding
            request.ucm_unbound_preemptive = self.send_cbt and self._cbt is None
        request.register_hook('response', self.handle_response)
        try:
            self.pos = request.body.tell()
        except AttributeError:
            self.pos = None
        return request

    def handle_response(self, response, **kwargs):
        if self.send_cbt and not self._cbt_tried:
            self._cbt = _channel_bindings(response)
            self._cbt_tried = True
        if self.pos is not None:
            response.request.body.seek(self.pos)
        if response.status_code == 401:
            return self._handle_401(response, **kwargs)
        return self._handle_other(response)

    def _handle_401(self, response, **kwargs):
        host = urlparse(response.url).hostname
        offered = _negotiate_token(response)
        sent = (response.request.headers.get('Authorization') or '').startswith('Negotiate ')
        # One bound ticket after a refused unbound preemptive one, as requests-kerberos retried
        if sent and not (getattr(response.request, 'ucm_unbound_preemptive', False) and self._cbt is not None):
            raise MSCAKerberosError(self._refusal(host, offered))
        if offered is None:
            raise MSCAKerberosError(f'Kerberos sign-in to {host} failed: the server does not offer '
                                    'Negotiate authentication')
        header = self._token(host)
        response.content  # noqa: B018 - read, so the connection serves the next request
        response.raw.release_conn()
        prepared = response.request.copy()
        extract_cookies_to_jar(prepared._cookies, response.request, response.raw)
        prepared.prepare_cookies(prepared._cookies)
        prepared.headers['Authorization'] = header
        retry = response.connection.send(prepared, **kwargs)
        retry.history.append(response)
        retry.request = prepared
        return self.handle_response(retry, **kwargs)

    def _refusal(self, host, token):
        ctx = self.contexts.get(host)
        if ctx is not None and token:
            gssapi = _gssapi()
            try:
                ctx.step(token)  # a KRB-ERROR names the cause (clock skew, unknown key version...)
            except gssapi.exceptions.GSSError as e:
                return f'Kerberos sign-in to {host} failed: {gss_cause(e)}'
            except Exception:  # noqa: BLE001
                pass
        return f'Kerberos sign-in to {host} failed: the server refused the ticket (HTTP 401)'

    def _handle_other(self, response):
        if self.auth_done:
            return response
        host = urlparse(response.url).hostname
        token = _negotiate_token(response)
        if token:
            gssapi = _gssapi()
            ctx = self.contexts.get(host)
            try:
                if ctx is None:
                    raise MSCAKerberosError('no context')
                ctx.step(token)
            except (gssapi.exceptions.GSSError, MSCAKerberosError):
                raise MSCAKerberosUnverifiedAnswer(f'Kerberos sign-in to {host} failed: the server could '
                                                   'not be authenticated (mutual authentication)') from None
            self.auth_done = True
            return response
        if response.status_code >= 400 or not self.mutual_required:
            return response
        raise MSCAKerberosUnverifiedAnswer(f'Kerberos sign-in to {host} failed: the server did not '
                                           'authenticate itself (mutual authentication)')

    # --- WinRM message encryption (pywinrm's Encryption calls these on session.auth) ---

    winrm_encryption_available = True

    def wrap_winrm(self, host, message):
        from gssapi.raw import IOV, IOVBuffer, IOVBufferType, wrap_iov
        iov = IOV(IOVBuffer(IOVBufferType.header, True, None), IOVBuffer(IOVBufferType.data, False, message),
                  IOVBuffer(IOVBufferType.padding, True, None), std_layout=False)
        wrap_iov(self.contexts[host], iov, confidential=True)
        header, data, padding = (buffer.value or b'' for buffer in iov)
        return data + padding, header

    def unwrap_winrm(self, host, message, header):
        import gssapi.raw as raw
        ctx = self.contexts[host]
        if _mit_mechanism(ctx):
            iov = raw.IOV(raw.IOVBuffer(raw.IOVBufferType.header, False, header),
                          raw.IOVBuffer(raw.IOVBufferType.data, False, message),
                          raw.IOVBuffer(raw.IOVBufferType.data, False, b''), std_layout=False)
            raw.unwrap_iov(ctx, iov)
            return iov[1].value or b''
        return raw.unwrap(ctx, header + message).message


def _mit_mechanism(ctx):
    """MIT unwraps WinRM's layout by IOV; Heimdal only as one token (as pyspnego decides it)."""
    try:
        from gssapi.raw import inquire_saslname_for_mech
        return inquire_saslname_for_mech(ctx.mech).mech_description == b'Kerberos 5 GSS-API Mechanism'
    except Exception:  # noqa: BLE001
        return True
