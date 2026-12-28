"""
API Key Model
Simple and secure API key storage
"""

from datetime import datetime
import json
from utils.datetime_utils import utc_now, utc_isoformat

try:
    from models import db
except ImportError:
    # For testing
    db = None


class APIKey(db.Model if db else object):
    """API Key for automation and external access"""
    
    __tablename__ = 'api_keys'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    # Hashed key (SHA256) - NEVER store plaintext!
    key_hash = db.Column(db.String(255), nullable=False, unique=True, index=True)

    # First ~12 chars of the plaintext key (e.g. 'ucm_ak_AbC1') so the
    # list view can identify a key without revealing it. Nullable for keys
    # created before migration 026.
    key_prefix = db.Column(db.String(20), nullable=True)

    # Friendly name
    name = db.Column(db.String(100), nullable=False)
    
    # Permissions as JSON string
    # Example: ["read:cas", "write:certificates", "read:*"]
    permissions = db.Column(db.Text, nullable=False)
    
    # Timestamps
    created_at = db.Column(db.DateTime, default=utc_now)
    expires_at = db.Column(db.DateTime, nullable=True)
    last_used_at = db.Column(db.DateTime, nullable=True)
    
    # Active flag
    is_active = db.Column(db.Boolean, default=True)

    # JSON list of canonical networks the key is used from (upgrade step 178); NULL admits any
    allowed_networks = db.Column(db.Text, nullable=True)

    # Hash of the key that created or regenerated it (upgrade step 185); NULL: made by a session.
    # The key works only while every ancestor is present, active and unexpired.
    parent_key_hash = db.Column(db.String(255), nullable=True, index=True)

    # Ancestors read at each request; a longer chain is refused
    MAX_LINEAGE_DEPTH = 16

    # Relationship to User
    user = db.relationship('User', backref='api_keys')

    @property
    def is_expired(self):
        """Expiry is derived live from expires_at, never persisted - same
        approach as certificate expiry (see Certificate.valid_to)."""
        return bool(self.expires_at and self.expires_at < utc_now())

    # Stands for a restriction nobody can read: no address is in it
    UNREADABLE_NETWORKS = 'invalid'

    @property
    def networks(self) -> list:
        """The source networks; an unreadable list admits nobody rather than everybody."""
        if self.allowed_networks is None:
            return []
        try:
            value = json.loads(self.allowed_networks)
        except (TypeError, ValueError):
            return [self.UNREADABLE_NETWORKS]
        if not isinstance(value, list) or not all(isinstance(entry, str) for entry in value):
            return [self.UNREADABLE_NETWORKS]
        return value

    def ancestors(self):
        """Its ancestors, nearest first; None when one is missing, the chain loops or is too long."""
        chain, seen, parent = [], {self.key_hash}, self.parent_key_hash
        while parent:
            if parent in seen or len(chain) >= self.MAX_LINEAGE_DEPTH:
                return None
            row = APIKey.query.filter_by(key_hash=parent).first()
            if row is None:
                return None
            chain.append(row)
            seen.add(parent)
            parent = row.parent_key_hash
        return chain

    def lineage_alive(self):
        """Every ancestor present, active and unexpired: a key stops with the key it came from."""
        chain = self.ancestors()
        return chain is not None and all(a.is_active and not a.is_expired for a in chain)

    def to_dict(self):
        """
        Convert to dict for API response
        NEVER expose key_hash!
        """
        return {
            'id': self.id,
            'name': self.name,
            'key_prefix': self.key_prefix,
            'permissions': json.loads(self.permissions),
            'created_at': utc_isoformat(self.created_at),
            'expires_at': utc_isoformat(self.expires_at),
            'last_used_at': utc_isoformat(self.last_used_at),
            'is_active': self.is_active,
            'is_expired': self.is_expired,
            'allowed_networks': self.networks,
        }
    
    def __repr__(self):
        return f'<APIKey {self.name} (user_id={self.user_id})>'
