"""Which database an archive was taken from, so its row numbers are compared only there.

A random id in `system_config`, never exported as a setting nor overwritten by a restore.
"""
import logging
import uuid
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from models import db
from models.hsm import PIN_REFUSED_PREFIX

from security.master_key_bootstrap import OPT_OUT_KEY
from auth.session_epoch import EPOCH_KEY as SESSION_EPOCH_KEY
from utils.certificate_dates import DONE_KEY as DATES_KEY

from .errors import BackupExportError

logger = logging.getLogger(__name__)

CONFIG_KEY = 'backup_installation_id'
METADATA_KEY = 'installation_id'
# Settings about this installation itself (the session epoch a restore advances
# included): never exported, never restored
LOCAL_SETTINGS = frozenset((CONFIG_KEY, OPT_OUT_KEY, SESSION_EPOCH_KEY, DATES_KEY))


def is_local_setting(key: str) -> bool:
    return key in LOCAL_SETTINGS or key.startswith(PIN_REFUSED_PREFIX)


def installation_id(create: bool = False) -> Optional[str]:
    """This database's id; created on first use when `create` is set."""
    from models import SystemConfig

    row = SystemConfig.query.filter_by(key=CONFIG_KEY).first()
    if row is not None and row.value:
        return row.value
    if not create:
        return None
    value = uuid.uuid4().hex
    try:
        if row is None:
            db.session.add(SystemConfig(key=CONFIG_KEY, value=value,
                                        description='Identifies this database in its backups'))
        else:
            row.value = value
        db.session.commit()
    except IntegrityError:
        # Another export created it first: that one is the id
        db.session.rollback()
        row = SystemConfig.query.filter_by(key=CONFIG_KEY).first()
        return row.value if row is not None else None
    except SQLAlchemyError as exc:
        db.session.rollback()
        logger.error("Could not store the backup installation id: %s", type(exc).__name__)
        raise BackupExportError(
            "Could not record this installation's identifier, which every archive "
            "carries; check that the database accepts writes") from exc
    return value


def same_installation(backup_data: Dict[str, Any]) -> bool:
    """Whether the archive was taken from this very database."""
    metadata = backup_data.get('metadata')
    carried = metadata.get(METADATA_KEY) if isinstance(metadata, dict) else None
    if not isinstance(carried, str) or not carried:
        return False
    return carried == installation_id()
