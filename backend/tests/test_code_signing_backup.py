"""Code signing profiles, their keys and the journal through a backup and a restore (#537)."""
import pytest

from models import APIKey, db
from models.code_signing import CodeSignature, CodeSigningProfile, CodeSigningProfileKey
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


def _profile(name, certificate, key):
    row = profiles.new_profile({'name': name, 'certificate_refid': certificate.refid}, 'admin')
    db.session.add(row)
    db.session.flush()
    db.session.add(CodeSigningProfileKey(profile_id=row.id, key_hash=key.key_hash, key_reference=f'reference-{name}'))
    db.session.add(CodeSignature(refid=f'signature-{name}', key_reference=f'reference-{name}', requested_at=utc_now(), profile_id=row.id,
                                 profile_name=name, file_type='pe', digest_algorithm='sha256', digest='11' * 32))
    db.session.commit()
    return row


@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_a_restore_brings_back_the_profile_its_key_and_its_journal(target, mode):  # noqa: F811
    owner, issuer = _user('cs-admin'), _authority_row('cs-ca')
    key = _key(owner, 'ci')
    kept = _profile('kept', _certificate_row('cs-cert', issuer), key)
    blob = _snapshot()
    profiles.delete(kept)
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
