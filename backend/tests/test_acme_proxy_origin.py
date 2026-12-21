"""A proxy ID and a redirect hop are judged on the origin (RFC 6454 §4): scheme, host
and the effective port, the scheme's default when the URL names none."""
import base64
import logging

import pytest

from utils import ssrf_protection


def _encode(url):
    return base64.urlsafe_b64encode(url.encode()).rstrip(b'=').decode()


@pytest.fixture
def svc(app):
    from services.acme.acme_proxy_service import AcmeProxyService
    with app.app_context():
        service = AcmeProxyService('https://ucm.example/acme/proxy')
    service.upstream_directory_url = 'https://ca.example.test/dir'
    return service


class TestOrigin:
    @pytest.mark.parametrize('first,second', [
        ('https://ca.example.test/a', 'https://ca.example.test:443/b'),
        ('https://CA.example.test:443/a', 'https://ca.example.test/b'),
        ('http://ca.example.test/a', 'http://ca.example.test:80/b'),
    ])
    def test_the_default_port_is_the_same_origin(self, first, second):
        assert ssrf_protection.request_origin(first) == ssrf_protection.request_origin(second)
        assert ssrf_protection._same_origin(first, second)

    @pytest.mark.parametrize('first,second', [
        ('https://ca.example.test/a', 'https://ca.example.test:8443/b'),
        ('https://ca.example.test/a', 'http://ca.example.test:443/b'),
        ('http://ca.example.test/a', 'https://ca.example.test/b'),
    ])
    def test_another_port_or_scheme_is_another_origin(self, first, second):
        assert not ssrf_protection._same_origin(first, second)


class TestProxyId:
    def test_an_explicit_default_port_is_the_upstream(self, svc):
        url = 'https://ca.example.test:443/order/1'
        assert svc._decode_proxy_id(_encode(url)) == url

    def test_an_upstream_with_an_explicit_default_port_takes_an_id_without(self, svc):
        svc.upstream_directory_url = 'https://ca.example.test:443/dir'
        url = 'https://ca.example.test/order/1'
        assert svc._decode_proxy_id(_encode(url)) == url

    def test_another_port_is_refused_and_both_are_logged(self, svc, caplog):
        with caplog.at_level(logging.WARNING), pytest.raises(ValueError, match='upstream ACME server'):
            svc._decode_proxy_id(_encode('https://ca.example.test:8443/order/1'))
        assert '8443' in caplog.text and '443' in caplog.text.replace('8443', '')

    def test_another_host_is_still_refused(self, svc):
        with pytest.raises(ValueError):
            svc._decode_proxy_id(_encode('https://evil.example.test/order/1'))
