"""The CAs a custom role or a group limits its ``scoped_permissions`` to (issue #464, step 184).

One row per (holder, CA). A CA deleted takes its rows with it: a limited permission then covers
the CAs left, never every CA. The surrogate id is what the backup applies rows by.
"""
from models import db


class CustomRoleCAScope(db.Model):
    __tablename__ = 'custom_role_ca_scopes'
    __table_args__ = (db.UniqueConstraint('role_id', 'ca_id', name='uq_custom_role_ca_scopes'),)

    id = db.Column(db.Integer, primary_key=True)
    role_id = db.Column(db.Integer, db.ForeignKey('pro_custom_roles.id', ondelete='CASCADE'), nullable=False)
    ca_id = db.Column(db.Integer, db.ForeignKey('certificate_authorities.id', ondelete='CASCADE'),
                      nullable=False, index=True)


class GroupCAScope(db.Model):
    __tablename__ = 'group_ca_scopes'
    __table_args__ = (db.UniqueConstraint('group_id', 'ca_id', name='uq_group_ca_scopes'),)

    id = db.Column(db.Integer, primary_key=True)
    group_id = db.Column(db.Integer, db.ForeignKey('groups.id', ondelete='CASCADE'), nullable=False)
    ca_id = db.Column(db.Integer, db.ForeignKey('certificate_authorities.id', ondelete='CASCADE'),
                      nullable=False, index=True)
