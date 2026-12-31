"""A proven ACME authorization, without answering a challenge over the network."""
import json
import uuid
from datetime import timedelta

from models import db
from models.acme_models import AcmeAuthorization, AcmeChallenge
from utils.datetime_utils import utc_now


def prove(authorization, kind='http-01', validated=None):
    """Leave *authorization* valid as a validated challenge does: that challenge alone, offered then validated."""
    AcmeChallenge.query.filter_by(authorization_id=authorization.authorization_id).delete()
    validated = validated or utc_now()
    db.session.add(AcmeChallenge(
        authorization_id=authorization.authorization_id, type=kind, status='valid',
        url=f'http://localhost/acme/challenge/{uuid.uuid4().hex}',
        created_at=validated - timedelta(seconds=2), validated=validated))
    authorization.status = 'valid'


def proven_authorization(account_id, identifier, *, expires=None, wildcard=False, validated=None):
    """A standalone authorization of the account, proven by http-01."""
    authorization = AcmeAuthorization(
        account_id=account_id, wildcard=wildcard, identifier=json.dumps(identifier),
        expires=expires or utc_now() + timedelta(days=6))
    db.session.add(authorization)
    db.session.flush()
    prove(authorization, validated=validated)
    db.session.flush()
    return authorization
