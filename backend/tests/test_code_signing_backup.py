"""Code signing profiles, their keys and the journal through a backup and a restore (#537)."""
import pytest

from models import APIKey, db
from models.code_signing import CodeSignature, CodeSigningProfile, CodeSigningProfileKey
from services.backup.restore_report import with_restore_warnings
from services.code_signing import profiles
from tests.test_restore_replace_dependents import (  # noqa: F401  (fixtures)
    _authority_row, _certificate_row, _orphans, _restore, _snapshot, _snapshot_without, _user, target,
)
from utils.datetime_utils import utc_now

SECTIONS = ('code_signing_profiles', 'code_signing_profile_keys', 'code_signatures')


def _key(owner, name):
    row = APIKey(user_id=owner.id, key_hash=f'hash-{name}', name=name, permissions='["sign:code_signing"]')
    db.session.add(row)
    db.session.flush()
    return row


def _profile(name, certificate, key, line=None):
    row = profiles.new_profile({'name': name, 'certificate_refid': certificate.refid}, 'admin')
    db.session.add(row)
    db.session.flush()
    db.session.add(CodeSigningProfileKey(profile_id=row.id, key_hash=key.key_hash, key_reference=f'reference-{line or name}'))
    db.session.add(CodeSignature(refid=f'signature-{line or name}', key_reference=f'reference-{line or name}',
                                 requested_at=utc_now(), profile_id=row.id,
                                 profile_name=name, file_type='pe', digest_algorithm='sha256', digest='11' * 32))
    db.session.commit()
    return row


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_restore_brings_back_the_profile_its_key_and_its_journal(target, mode):  # noqa: F811
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    key = _key(owner, 'ci')
    kept = _profile('kept', _certificate_row('cs-cert', issuer), key)
    blob = _snapshot()
    profiles.remove_profile(kept)
    CodeSignature.query.delete()
    db.session.delete(key)
    db.session.commit()
    _restore(blob, mode)
    row, key = CodeSigningProfile.query.one(), APIKey.query.filter_by(name='ci').one()
    assert (row.name, row.certificate_refid, row.hourly_quota, row.algorithms) == ('kept', 'cs-cert', 60, ['sha256'])
    assert profiles.linked_profile_id(key) == row.id
    assert [(s.profile_name, s.profile_id, s.state) for s in CodeSignature.query] == [('kept', row.id, 'pending')]
    assert CodeSigningProfileKey.query.one().key_reference == CodeSignature.query.one().key_reference == 'reference-kept'


def test_a_replacing_restore_drops_later_profiles_and_never_a_signature(target):  # noqa: F811
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    certificate = _certificate_row('cs-cert', issuer)
    blob = _snapshot()
    _profile('later', certificate, _key(owner, 'later'))
    _restore(blob)
    assert CodeSigningProfile.query.count() == CodeSigningProfileKey.query.count() == 0
    assert [(s.profile_name, s.profile_id) for s in CodeSignature.query] == [('later', None)]
    assert _orphans() == []


def test_an_archive_of_3_16_knows_nothing_of_them(target):  # noqa: F811
    """What names a certificate or a key the archive removes goes; the rest stays as it is."""
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    certificate, key = _certificate_row('cs-old', issuer), _key(owner, 'old')
    blob = _snapshot_without(*SECTIONS)
    stays = _profile('stays', certificate, key)
    db.session.add(CodeSigningProfileKey(profile_id=stays.id, key_hash=_key(owner, 'new').key_hash))
    _profile('goes', _certificate_row('cs-new', issuer), _key(owner, 'newer'))
    _restore(blob)
    assert [p.name for p in CodeSigningProfile.query] == ['stays']
    assert [link.key_hash for link in CodeSigningProfileKey.query] == ['hash-old']
    assert sorted((s.profile_name, s.profile_id is None) for s in CodeSignature.query) == [
        ('goes', True), ('stays', False)]
    assert _orphans() == []


def _as_it_is(model):
    return sorted(tuple(getattr(row, c.key) for c in model.__table__.columns) for row in model.query)


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_restore_never_rewrites_a_line_of_the_journal(target, mode):  # noqa: F811
    """A line here is what was signed: an archive that says otherwise, forged or older, adds only its own."""
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    _profile('one', _certificate_row('cs-cert', issuer), _key(owner, 'ci'))
    line = CodeSignature.query.one()
    line.digest, line.file_name, line.profile_id = '22' * 32, 'forged.exe', None
    db.session.add(CodeSignature(refid='signature-lost', requested_at=utc_now(), profile_name='one', file_type='pe',
                                 digest_algorithm='sha256', digest='33' * 32))
    db.session.commit()
    blob = _snapshot()
    CodeSignature.query.filter_by(refid='signature-lost').delete()
    line = CodeSignature.query.one()
    line.digest, line.file_name, line.state = '11' * 32, 'setup.exe', 'signed'
    line.profile_id, line.completed_at = CodeSigningProfile.query.one().id, utc_now()
    db.session.commit()
    before = _as_it_is(CodeSignature)
    _restore(blob, mode)
    assert [row for row in _as_it_is(CodeSignature) if 'signature-lost' not in row] == before
    assert CodeSignature.query.filter_by(refid='signature-lost').one().digest == '33' * 32


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_what_was_stopped_here_stays_so_in_a_merge(target, mode):  # noqa: F811
    """A replacement gives the instance of the archive back: the guide says so."""
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    profile, key = _profile('one', _certificate_row('cs-cert', issuer), _key(owner, 'ci')), APIKey.query.one()
    profile.hourly_quota = 5
    db.session.commit()
    blob = _snapshot()
    profile.enabled, profile.hourly_quota, key.is_active = False, 9, False
    db.session.commit()
    _restore(blob, mode)
    profile, key = CodeSigningProfile.query.one(), APIKey.query.one()
    assert (profile.enabled, key.is_active) == ((False, False) if mode == 'merge' else (True, True))
    assert profile.hourly_quota == 5 and profiles.linked_profile_id(key) == profile.id


def test_a_merge_does_not_bind_the_secret_a_regeneration_retired(target):  # noqa: F811
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    _profile('one', _certificate_row('cs-cert', issuer), _key(owner, 'ci'))
    blob, ref = _snapshot(), CodeSigningProfileKey.query.one().key_reference
    APIKey.query.one().is_active = False
    _key(owner, 'fresh')
    profiles.move_link('hash-ci', 'hash-fresh')
    db.session.commit()
    _restore(blob, 'merge')
    assert [(link.key_hash, link.key_reference) for link in CodeSigningProfileKey.query] == [('hash-fresh', ref)]
    assert {key.name: key.is_active for key in APIKey.query} == {'ci': False, 'fresh': True}
    _restore(blob, 'replace')
    assert [(link.key_hash, link.key_reference) for link in CodeSigningProfileKey.query] == [('hash-ci', ref)]


def _shown():
    return {p.name: (p.enabled, p.hourly_quota) for p in CodeSigningProfile.query}


def _linked():
    """{key: the name of the profile it signs with}"""
    return {key.name: db.session.get(CodeSigningProfile, profiles.linked_profile_id(key)).name
            for key in APIKey.query if profiles.link_of(key)}


@pytest.mark.parametrize('mode', ['replace', 'merge'])
@pytest.mark.parametrize('name_taken', [False, True], ids=['name free', 'name taken since'])
def test_a_profile_renamed_here_is_still_the_archived_one(target, mode, name_taken):  # noqa: F811
    """A merge gives it the archive's settings, and leaves it its name and its stop; no second profile opens."""
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    certificate = _certificate_row('cs-cert', issuer)
    profile = _profile('one', certificate, _key(owner, 'ci'))
    blob = _snapshot()
    profile.name, profile.enabled, profile.hourly_quota = 'stopped', False, 9
    db.session.commit()
    if name_taken:
        _profile('one', certificate, _key(owner, 'later'), line='later')
    results = _restore(blob, mode)
    if mode == 'merge':
        later = {'one': (True, 60)} if name_taken else {}
        assert _shown() == {'stopped': (False, 60), **later}
        assert _linked() == {'ci': 'stopped', **({'later': 'one'} if name_taken else {})}
        assert 'code signing profile one as stopped' in with_restore_warnings('Done', results)
    else:
        assert _shown() == {'one': (True, 60)} and _linked() == {'ci': 'one'}
    assert db.session.get(CodeSigningProfile, profile.id) is not None  # the same row, its journal with it
    assert CodeSignature.query.filter_by(refid='signature-one').one().profile_id == profile.id
    assert _orphans() == []


def test_a_replacement_gives_two_profiles_their_names_back(target):  # noqa: F811
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    certificate = _certificate_row('cs-cert', issuer)
    one, two = (_profile(name, certificate, _key(owner, f'ci-{name}')) for name in ('one', 'two'))
    blob, before = _snapshot(), {one.id: 'one', two.id: 'two'}
    one.name = 'aside'
    db.session.commit()
    two.name = 'one'
    db.session.commit()
    one.name = 'two'
    db.session.commit()
    _restore(blob)
    assert {p.id: p.name for p in CodeSigningProfile.query} == before
    assert _linked() == {'ci-one': 'one', 'ci-two': 'two'}


def test_a_profile_deleted_here_comes_back_beside_the_one_that_took_its_name(target):  # noqa: F811
    """Two profiles are never made one: the later one keeps its name, its stop and its key."""
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    certificate = _certificate_row('cs-cert', issuer)
    first = _profile('one', certificate, _key(owner, 'ci'))
    blob = _snapshot()
    profiles.remove_profile(first)
    db.session.commit()
    _profile('one', certificate, _key(owner, 'later'), line='later').enabled = False
    db.session.commit()
    results = _restore(blob, 'merge')
    assert _shown() == {'one': (False, 60), 'one (2)': (True, 60)}
    assert _linked() == {'ci': 'one (2)', 'later': 'one'}
    assert [(r['section'], r['from'], r['to']) for r in results['renamed']] == [
        ('code_signing_profiles', 'one', 'one (2)')]
    assert not APIKey.query.filter_by(name='ci').one().is_active  # revoked with its profile


def test_a_merge_moves_no_link(target):  # noqa: F811
    """A key here keeps signing with its profile, whatever profile the archive binds it to."""
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    certificate = _certificate_row('cs-cert', issuer)
    _profile('one', certificate, _key(owner, 'ci'))
    other = _profile('other', certificate, _key(owner, 'ci-other'))
    blob = _snapshot()
    link = CodeSigningProfileKey.query.filter_by(key_hash='hash-ci').one()
    link.profile_id, link.key_reference = other.id, 'reference-here'
    db.session.commit()
    before = _as_it_is(CodeSigningProfileKey)
    _restore(blob, 'merge')
    assert _as_it_is(CodeSigningProfileKey) == before
    _restore(blob, 'replace')
    assert _linked() == {'ci': 'one', 'ci-other': 'other'}


def test_an_archive_without_the_profiles_binds_its_keys_to_the_right_one(target):  # noqa: F811
    """The link and the journal name the profile by what it is: another one may hold its name here."""
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    certificate = _certificate_row('cs-cert', issuer)
    profile = _profile('one', certificate, _key(owner, 'ci'))
    blob = _snapshot('users', 'api_keys', 'code_signing_profile_keys', 'code_signatures')
    CodeSigningProfileKey.query.delete()
    CodeSignature.query.delete()
    profile.name = 'renamed'
    db.session.commit()
    _profile('one', certificate, _key(owner, 'later'), line='later')
    _restore(blob, 'merge')
    assert _linked() == {'ci': 'renamed', 'later': 'one'}
    assert CodeSignature.query.filter_by(refid='signature-one').one().profile_id == profile.id
