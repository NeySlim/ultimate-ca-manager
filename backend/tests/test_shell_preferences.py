"""What the shell keeps per user in the preferences: the folded side menu and the bell's read marks."""
import pytest


def _put(client, prefs):
    r = client.put('/api/v2/account/preferences', json=prefs)
    assert r.status_code == 200, r.data
    return client.get('/api/v2/account/preferences').get_json()['data']


def test_the_folded_menu_is_kept_and_the_former_pins_are_dropped(auth_client):
    # An account saved by an earlier version may still send its pins: ignored, the rest is stored
    assert _put(auth_client, {'sidebar_collapsed': True, 'pins': ['cas']}) == {'sidebar_collapsed': True}
    assert _put(auth_client, {'sidebar_collapsed': 'yes', 'language': 'fr'}) == {'language': 'fr'}
    _put(auth_client, {})


# notifications_read: the bell's read marks, bounded list of item keys.
def _put_read(client, marks):
    return client.put('/api/v2/account/preferences', json={'notifications_read': marks})


def test_notifications_read_roundtrip(auth_client):
    marks = ['approval_pending:12', 'audit:345', 'crl_due:3']
    r = _put_read(auth_client, marks)
    assert r.status_code == 200
    assert r.get_json()['data']['notifications_read'] == marks
    r = auth_client.get('/api/v2/account/preferences')
    assert r.get_json()['data']['notifications_read'] == marks
    _put_read(auth_client, [])


@pytest.mark.parametrize('bad', [
    ['k:%d' % i for i in range(201)],   # over the cap
    ['a:1', 'a:1'],                     # duplicate
    'a:1',                              # not a list
    [1],                                # not a string
    [[1]],                              # unhashable element
    ['a b'],                            # outside the key alphabet
    ['a\n'],                            # trailing newline
    ['x' * 121],                        # too long
    [''],
    {'a': 1},
])
def test_notifications_read_invalid_is_refused(auth_client, bad):
    assert _put_read(auth_client, bad).status_code == 400
