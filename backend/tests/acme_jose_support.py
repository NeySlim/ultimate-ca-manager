"""JOSE for the ACME tests, written from the RFCs and not with UCM's own helpers: account keys that
sign requests (RFC 7518, RFC 9964), and a CA that really verifies what the client and the proxy send."""
import base64
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, mldsa, padding, rsa, utils

MLDSA = ('ML-DSA-44', 'ML-DSA-65', 'ML-DSA-87')
_MLDSA_CLASSES = {
    'ML-DSA-44': (mldsa.MLDSA44PrivateKey, mldsa.MLDSA44PublicKey),
    'ML-DSA-65': (mldsa.MLDSA65PrivateKey, mldsa.MLDSA65PublicKey),
    'ML-DSA-87': (mldsa.MLDSA87PrivateKey, mldsa.MLDSA87PublicKey),
}
_ES = {'ES256': (ec.SECP256R1, 'P-256', 32, hashes.SHA256), 'ES384': (ec.SECP384R1, 'P-384', 48, hashes.SHA384)}
ERROR = 'urn:ietf:params:acme:error:'


def b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def unb64u(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def b64json(obj):
    return b64u(json.dumps(obj).encode())


class AccountKey:
    """A private key and the JWS algorithm it signs with."""

    def __init__(self, alg, key=None):
        self.alg = alg
        if alg in MLDSA:
            self.key = key or _MLDSA_CLASSES[alg][0].generate()
            self.jwk = {'kty': 'AKP', 'alg': alg, 'pub': b64u(self.key.public_key().public_bytes_raw())}
        elif alg in _ES:
            curve, crv, size, _ = _ES[alg]
            self.key = key or ec.generate_private_key(curve())
            point = self.key.public_key().public_numbers()
            self.jwk = {'kty': 'EC', 'crv': crv, 'x': b64u(point.x.to_bytes(size, 'big')),
                        'y': b64u(point.y.to_bytes(size, 'big'))}
        else:
            self.key = key or rsa.generate_private_key(public_exponent=65537, key_size=2048)
            n = self.key.public_key().public_numbers().n
            self.jwk = {'kty': 'RSA', 'e': 'AQAB', 'n': b64u(n.to_bytes((n.bit_length() + 7) // 8, 'big'))}

    @property
    def thumbprint(self):
        members = {'AKP': ('alg', 'kty', 'pub'), 'EC': ('crv', 'kty', 'x', 'y'), 'RSA': ('e', 'kty', 'n')}
        kept = {m: self.jwk[m] for m in members[self.jwk['kty']]}
        return b64u(hashlib.sha256(json.dumps(kept, separators=(',', ':'), sort_keys=True).encode()).digest())

    def sign(self, data, context=None):
        if self.alg in MLDSA:
            return self.key.sign(data, context)
        if self.alg in _ES:
            _, _, size, digest = _ES[self.alg]
            r, s = utils.decode_dss_signature(self.key.sign(data, ec.ECDSA(digest())))
            return r.to_bytes(size, 'big') + s.to_bytes(size, 'big')
        return self.key.sign(data, padding.PKCS1v15(), hashes.SHA256())

    def jws(self, payload, *, sign=None, **header):
        """A flattened JWS; payload None is POST-as-GET, *header* completes or replaces the members."""
        protected = b64json({'alg': self.alg, **header})
        body = '' if payload is None else b64json(payload)
        return {'protected': protected, 'payload': body,
                'signature': b64u((sign or self.sign)(f'{protected}.{body}'.encode()))}


class AcmeCaller:
    """An ACME client of UCM's own server or proxy, over the Flask test client."""

    def __init__(self, http, key, root='/acme'):
        self.http, self.key, self.root, self.kid = http, key, root, None

    def nonce(self):
        return self.http.get('/acme/new-nonce').headers['Replay-Nonce']

    def signed(self, path, payload, *, key=None, **header):
        """The JWS of a request: by the account's kid once there is one, by the jwk before."""
        key = key or self.key
        header.setdefault('nonce', self.nonce())
        header.setdefault('url', f'http://localhost{path}')
        if 'jwk' not in header and 'kid' not in header:
            header.update({'kid': self.kid} if self.kid else {'jwk': key.jwk})
        return key.jws(payload, **header)

    def send(self, path, jws):
        return self.http.post(path, data=json.dumps(jws), content_type='application/jose+json')

    def post(self, path, payload, **options):
        path = path.removeprefix('http://localhost')
        return self.send(path, self.signed(path, payload, **options))

    def register(self, **fields):
        r = self.post(f'{self.root}/new-account', {'termsOfServiceAgreed': True, **fields}, jwk=self.key.jwk)
        if r.status_code in (200, 201):
            self.kid = r.headers['Location']
        return r


class Answer:
    """The parts of a requests.Response the ACME clients read."""

    def __init__(self, body, status=200, headers=None):
        self.status_code, self.headers = status, headers or {}
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.content, self.reason = self.text.encode(), ''

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        assert self.status_code < 400, self.text


class StrictCa:
    """An ACME CA reduced to what UCM asks of one: accounts, orders, dns-01 and a certificate. Each
    request is verified with the library against the key it names; *algs* is what it takes."""

    BASE = 'https://strict-ca.example'

    def __init__(self, algs=('ES256', 'RS256', *MLDSA)):
        self.algs, self.accounts, self.orders, self.seen, self.revoked = algs, {}, {}, [], []
        self.nonces, self.key, self.leaves = set(), ec.generate_private_key(ec.SECP256R1()), {}
        self.offers, self.closed = ['newNonce', 'newAccount', 'newOrder', 'revokeCert', 'keyChange'], set()

    def install(self, monkeypatch):
        from services.acme import outbound
        from utils import ssrf_protection
        monkeypatch.setattr(outbound, 'validate_outbound_acme_url', lambda url: None)
        monkeypatch.setattr(ssrf_protection, 'safe_request_get', lambda url, **_: self.get(url))
        monkeypatch.setattr(ssrf_protection, 'safe_request_head', lambda url, **_: Answer('', 200, self._nonce()))
        monkeypatch.setattr(ssrf_protection, 'safe_request_post', lambda url, json=None, **_: self.post(url, json))
        return self

    def _nonce(self):
        nonce = b64u(uuid.uuid4().bytes)
        self.nonces.add(nonce)
        return {'Replay-Nonce': nonce}

    def _problem(self, kind, detail, **more):
        return Answer({'type': ERROR + kind, 'detail': detail, **more}, 400, self._nonce())

    def get(self, url):
        return Answer({k: f'{self.BASE}/{k}' for k in self.offers} | {'meta': {}})

    @staticmethod
    def _signed(alg, jwk, jws):
        data, signature = f"{jws['protected']}.{jws['payload']}".encode(), unb64u(jws['signature'])
        if jwk['kty'] != {'E': 'EC', 'R': 'RSA', 'M': 'AKP'}[alg[0]]:
            return False
        try:
            if jwk['kty'] == 'AKP':
                assert set(jwk) == {'kty', 'alg', 'pub'}
                if jwk['alg'] != alg:
                    return False
                _MLDSA_CLASSES[jwk['alg']][1].from_public_bytes(unb64u(jwk['pub'])).verify(signature, data)
            elif jwk['kty'] == 'EC':
                curve, _, size, digest = _ES[alg]
                x, y = (int.from_bytes(unb64u(jwk[c]), 'big') for c in 'xy')
                r, s = (int.from_bytes(part, 'big') for part in (signature[:size], signature[size:]))
                ec.EllipticCurvePublicNumbers(x, y, curve()).public_key().verify(
                    utils.encode_dss_signature(r, s), data, ec.ECDSA(digest()))
            else:
                n, e = (int.from_bytes(unb64u(jwk[c]), 'big') for c in 'ne')
                rsa.RSAPublicNumbers(e, n).public_key().verify(signature, data, padding.PKCS1v15(), hashes.SHA256())
        except InvalidSignature:
            return False
        return True

    def _verify(self, url, jws):
        """(header, payload) of a request whose signature holds, or the refusal."""
        header = json.loads(unb64u(jws['protected']))
        assert header['url'] == url
        if header.get('nonce') not in self.nonces:
            return self._problem('badNonce', 'nonce')
        self.nonces.discard(header['nonce'])
        if header['alg'] not in self.algs:
            return self._problem('badSignatureAlgorithm', f"JWS signature alg {header['alg']} is not supported",
                                 algorithms=list(self.algs))
        jwk = header.get('jwk') or self.accounts[header['kid']].jwk
        if not self._signed(header['alg'], jwk, jws):
            return self._problem('malformed', 'JWS verification error')
        if header.get('kid') in self.closed:
            return self._problem('unauthorized', 'Account is not valid, has status "deactivated"')
        self.seen.append((header['alg'], 'jwk' if 'jwk' in header else 'kid', url))
        return SimpleNamespace(jwk=jwk, kid=header.get('kid'),
                               payload=json.loads(unb64u(jws['payload'])) if jws['payload'] else None)

    def _holder(self, jwk):
        return next((kid for kid, account in self.accounts.items() if account.jwk == jwk), None)

    def _change_key(self, url, request, headers):
        """RFC 8555 §7.3.5, each step of the server."""
        inner = request.payload
        header, asked = (json.loads(unb64u(inner[part])) for part in ('protected', 'payload'))
        assert set(header) == {'alg', 'jwk', 'url'} and header['url'] == url, header
        if header['alg'] not in self.algs:
            return self._problem('badSignatureAlgorithm', f"{header['alg']} is not supported", algorithms=list(self.algs))
        assert self._signed(header['alg'], header['jwk'], inner), 'the new key did not sign'
        assert asked == {'account': request.kid, 'oldKey': self.accounts[request.kid].jwk}
        holder = self._holder(header['jwk'])
        if holder:
            return Answer({'type': ERROR + 'malformed', 'detail': 'New key is already in use'}, 409,
                          {**headers, 'Location': holder})
        self.accounts[request.kid].jwk = header['jwk']
        return Answer({'status': 'valid'}, 200, headers)

    def _order(self, ident):
        order = self.orders[ident]
        return {'status': order['status'], 'identifiers': order['identifiers'], 'expires': '2099-01-01T00:00:00Z',
                'authorizations': [f'{self.BASE}/authz/{ident}'], 'finalize': f'{self.BASE}/finalize/{ident}',
                **({'certificate': f'{self.BASE}/cert/{ident}'} if order['status'] == 'valid' else {})}

    def post(self, url, jws):
        request = self._verify(url, jws)
        if isinstance(request, Answer):
            return request
        kind, _, ident = url.removeprefix(f'{self.BASE}/').partition('/')
        status, headers = 200, self._nonce()
        if kind == 'newAccount':
            kid = self._holder(request.jwk)
            if kid:
                return Answer({'status': 'deactivated' if kid in self.closed else 'valid'}, 200, {**headers, 'Location': kid})
            if request.payload.get('onlyReturnExisting'):
                return self._problem('accountDoesNotExist', 'No account has this key')
            kid = f'{self.BASE}/acct/{len(self.accounts) + 1}'
            self.accounts[kid] = request
            return Answer({'status': 'valid'}, 201, {**headers, 'Location': kid})
        if kind == 'keyChange':
            return self._change_key(url, request, headers)
        if kind == 'acct':
            if request.payload == {}:  # as Pebble
                return self._problem('malformed', 'Use POST-as-GET to retrieve account data')
            return Answer({'status': 'valid'}, 200, headers)
        if kind == 'newOrder':
            ident, status = uuid.uuid4().hex, 201
            self.orders[ident] = {'status': 'pending', 'owner': request.kid, **request.payload}
            headers['Location'] = f'{self.BASE}/order/{ident}'
        elif kind == 'revokeCert':
            self.revoked.append((request.kid, request.payload))
            return Answer('', 200, headers)
        elif kind == 'authz':
            order = self.orders[ident]
            return Answer({'status': 'pending', 'identifier': order['identifiers'][0], 'challenges': [
                {'type': kind, 'status': 'pending', 'token': f'token-{ident}', 'url': f'{self.BASE}/chall/{ident}'}
                for kind in ('dns-01', 'http-01')]}, 200, headers)
        elif kind == 'finalize':
            assert self.orders[ident]['status'] == 'ready'
            self.orders[ident]['status'] = 'valid'
            self.leaves[ident] = self._issue(unb64u(request.payload['csr']))
        elif kind == 'cert':
            return Answer(self.leaves[ident].public_bytes(serialization.Encoding.PEM).decode(), 200, headers)
        return Answer(self._order(ident), status, headers)

    def validate_everything(self):
        """Every challenge is answered: the proof is not what these tests are about."""
        for order in self.orders.values():
            order['status'] = 'ready' if order['status'] == 'pending' else order['status']

    def _issue(self, csr_der):
        csr, now = x509.load_der_x509_csr(csr_der), datetime.now(timezone.utc)
        return (x509.CertificateBuilder().subject_name(csr.subject).public_key(csr.public_key())
                .issuer_name(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'Strict CA')]))
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(hours=1)).not_valid_after(now + timedelta(days=90))
                .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key()), False)
                .sign(self.key, hashes.SHA256()))
