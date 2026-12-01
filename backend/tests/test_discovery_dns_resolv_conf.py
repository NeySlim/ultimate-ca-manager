"""The DNS servers of the PTR confirmation follow resolv.conf: a change of the file is seen by
the next lookup, without a restart, and an unchanged file is not read again for each address."""
import os
import time

import dns.resolver
import pytest

from services.discovery import reverse_dns


@pytest.fixture
def resolv_conf(tmp_path, monkeypatch):
    """A resolv.conf of the test's own, read by every Resolver built without a file named; the
    servers each PTR query was sent to, and the number of times the file was read."""
    conf = tmp_path / 'resolv.conf'
    conf.write_text('nameserver 192.0.2.53\n')
    asked, reads = [], []
    real_read = dns.resolver.Resolver.read_resolv_conf

    def read(self, f):
        reads.append(str(f))
        return real_read(self, f)

    def ptr(self, address, *args, **kwargs):
        asked.append(list(self.nameservers))
        raise dns.resolver.NXDOMAIN

    monkeypatch.setattr(dns.resolver.Resolver.__init__, '__defaults__', (str(conf), True))
    monkeypatch.setattr(dns.resolver.Resolver, 'read_resolv_conf', read)
    monkeypatch.setattr(dns.resolver.Resolver, 'resolve_address', ptr)
    monkeypatch.setattr(dns.resolver, 'default_resolver', None)
    monkeypatch.setattr(reverse_dns, 'RESOLV_CONF', str(conf), raising=False)
    monkeypatch.setattr(reverse_dns, '_resolv_seen', None, raising=False)
    return conf, asked, reads


def _confirm(address):
    return reverse_dns._confirmed_absent(address, time.monotonic() + 2)


def test_a_change_of_resolv_conf_is_seen_by_the_next_lookup(resolv_conf):
    conf, asked, _ = resolv_conf
    assert _confirm('192.0.2.10') == (reverse_dns.ABSENT, None)
    conf.write_text('nameserver 198.51.100.53\n')
    later = time.time() + 5
    os.utime(conf, (later, later))
    assert _confirm('192.0.2.11') == (reverse_dns.ABSENT, None)
    assert asked == [['192.0.2.53'], ['198.51.100.53']]


def test_an_unchanged_resolv_conf_is_read_once(resolv_conf):
    _, asked, reads = resolv_conf
    for n in range(5):
        _confirm(f'192.0.2.{20 + n}')
    assert len(asked) == 5 and len(reads) == 1
