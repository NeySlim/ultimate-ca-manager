"""Regression tests: XSS in the public /acme/terms page.

The server-side renderer escaped only ``& < >`` before interpolating
autolinked URLs into a double-quoted ``href`` attribute, and its URL
character class admitted ``"`` — the same missing-quote-escape flaw the
admin ToS preview had (PR #247). A quote inside a stored ToS URL therefore
broke out of the attribute and injected arbitrary attributes (for example
``onmouseover``) into an unauthenticated, public page.

The body is admin-supplied via the ACME settings, so this is defence in
depth against a hostile or compromised operator account, mirroring the
frontend fix.
"""
import json
from html.parser import HTMLParser

import pytest


TOS_KEY = 'acme.terms_of_service'


class _AttrCollector(HTMLParser):
    """Collect every (tag, attribute-name) pair in a document."""

    def __init__(self):
        super().__init__()
        self.attrs = []

    def handle_starttag(self, tag, attrs):
        for name, _ in attrs:
            self.attrs.append((tag, name.lower()))


def _set_tos(app, body, title='Terms'):
    from models import db, SystemConfig
    with app.app_context():
        row = SystemConfig.query.filter_by(key=TOS_KEY).first()
        value = json.dumps({'title': title, 'body': body})
        if row:
            row.value = value
        else:
            db.session.add(SystemConfig(key=TOS_KEY, value=value))
        db.session.commit()


@pytest.fixture(autouse=True)
def _clean_tos(app):
    yield
    from models import db, SystemConfig
    with app.app_context():
        SystemConfig.query.filter_by(key=TOS_KEY).delete()
        db.session.commit()


def _page_attrs(client):
    r = client.get('/acme/terms')
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    parser = _AttrCollector()
    parser.feed(html)
    return html, parser.attrs


def test_quote_in_url_cannot_break_out_of_href(app, client):
    _set_tos(app, 'Read https://a"onmouseover=alert(1)//x first')
    html, attrs = _page_attrs(client)
    # No element anywhere in the page may carry an event-handler attribute.
    for tag, name in attrs:
        assert not name.startswith('on'), f'injected attribute {name} on <{tag}>'
    # The quote survives only in escaped form.
    assert '&quot;' in html


def test_quote_in_plain_text_is_escaped(app, client):
    _set_tos(app, 'A "quoted" sentence with no URL.')
    html, attrs = _page_attrs(client)
    for tag, name in attrs:
        assert not name.startswith('on'), f'injected attribute {name} on <{tag}>'
    assert '&quot;quoted&quot;' in html


def test_html_in_body_stays_inert(app, client):
    _set_tos(app, '<img src=x onerror=alert(1)> and <script>alert(2)</script>')
    html, attrs = _page_attrs(client)
    tags = {tag for tag, _ in attrs}
    assert 'img' not in tags
    assert '<script>alert' not in html
    assert '&lt;script&gt;' in html


def test_legitimate_url_still_autolinks(app, client):
    _set_tos(app, 'See https://example.com/tos for details.\n\nSecond paragraph.')
    html, _ = _page_attrs(client)
    assert '<a href="https://example.com/tos"' in html
    assert 'rel="noopener"' in html
    # Paragraph split still works.
    assert html.count('<p>') == 2


def test_the_terms_of_the_settings_are_the_terms_served(auth_client, client):
    """Before any save too: what the settings show is what a client is asked to agree to."""
    url = '/api/v2/acme/settings'
    shown = auth_client.get(url).get_json()['data']['terms_of_service']
    first = shown['body'].split('\n')[0]
    page = client.get('/acme/terms').get_data(as_text=True)
    assert shown['title'] and shown['title'] in page
    assert first and first in page
    # Emptied, both are empty: the default text does not come back
    r = auth_client.patch(url, data=json.dumps({'terms_of_service': {'title': '', 'body': ''}}),
                          content_type='application/json')
    assert r.status_code == 200
    assert auth_client.get(url).get_json()['data']['terms_of_service'] == {'title': '', 'body': ''}
    assert first not in client.get('/acme/terms').get_data(as_text=True)


DIRECTORIES = ['/acme/directory', '/acme/device/directory']


@pytest.fixture
def device_directory_on(monkeypatch):
    from api.acme import device_api
    monkeypatch.setattr(device_api, 'disabled_problem', lambda: None)


@pytest.mark.parametrize('path', DIRECTORIES)
def test_the_directory_names_terms_only_when_there_are_some(app, client, device_directory_on, path):
    """RFC 8555 §7.1.1: termsOfService is optional, and an empty page is no terms to agree to."""
    def announced():
        r = client.get(path)
        assert r.status_code == 200, r.data
        return r.get_json()['meta'].get('termsOfService')

    assert announced().endswith('/acme/terms')
    _set_tos(app, '', title='')
    assert announced() is None
    _set_tos(app, ' \n', title=' ')
    assert announced() is None
    _set_tos(app, 'Be kind.', title='')
    assert announced().endswith('/acme/terms')
    _set_tos(app, '', title='Terms')
    assert announced().endswith('/acme/terms')


@pytest.mark.parametrize('path', ['/acme/new-account', '/acme/device/new-account'])
@pytest.mark.parametrize('body', ['', 'Be kind.'], ids=['no terms', 'terms'])
def test_an_account_that_agrees_to_nothing_is_not_refused_for_it(app, client, device_directory_on, path, body):
    """RFC 8555 §7.3: agreement is the server's to require, and without terms there is none to give."""
    from tests.test_acme_account_requests import _key, _post
    _set_tos(app, body, title='')
    key, jwk = _key()
    r = _post(client, path, {}, key, jwk=jwk)
    assert r.status_code == 201, r.data
    assert r.get_json()['status'] == 'valid'
