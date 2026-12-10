"""
Profiles mixin — scan profile CRUD operations.
"""
import json
import logging
from datetime import timedelta
from typing import List, Dict, Optional

from models import db, ScanProfile
from utils.datetime_utils import utc_now

from services.tls_starttls import normalize_protocol

from .helpers import _validate_port


def _stored_protocol(value):
    """The column value of a protocol choice: NULL for auto."""
    protocol = normalize_protocol(value)
    return None if protocol == 'auto' else protocol

logger = logging.getLogger(__name__)


class ProfilesMixin:

    def get_profiles(self) -> List[Dict]:
        rows = ScanProfile.query.order_by(ScanProfile.name).all()
        return [r.to_dict() for r in rows]

    def get_profile(self, profile_id: int) -> Optional[Dict]:
        row = db.session.get(ScanProfile, profile_id)
        return row.to_dict() if row else None

    def create_profile(self, data: Dict) -> Dict:
        raw_ports = data.get('ports', [443])
        valid_ports = [_validate_port(p) for p in raw_ports]
        valid_ports = [p for p in valid_ports if p > 0] or [443]
        profile = ScanProfile(
            name=data['name'].strip()[:200],
            description=data.get('description', '').strip()[:1000],
            targets=json.dumps(data.get('targets', [])),
            ports=json.dumps(valid_ports),
            schedule_enabled=data.get('schedule_enabled', False),
            schedule_interval_minutes=data.get('schedule_interval_minutes', 1440),
            notify_on_new=data.get('notify_on_new', True),
            notify_on_change=data.get('notify_on_change', True),
            notify_on_expiry=data.get('notify_on_expiry', True),
            notify_email=(data.get('notify_email') or '').strip() or None,
            timeout=min(max(int(data.get('timeout', 5)), 1), 30),
            max_workers=min(max(int(data.get('max_workers', 20)), 1), 50),
            resolve_dns=bool(data.get('resolve_dns', False)),
            protocol=_stored_protocol(data.get('protocol')),
        )
        if profile.schedule_enabled:
            profile.next_scan_at = utc_now() + timedelta(
                minutes=profile.schedule_interval_minutes)
        db.session.add(profile)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/discovery/profiles.py:48: {_commit_err}", exc_info=True)
            raise
        return profile.to_dict()

    def update_profile(self, profile_id: int, data: Dict) -> Optional[Dict]:
        profile = db.session.get(ScanProfile, profile_id)
        if not profile:
            return None
        was_scheduled = profile.schedule_enabled
        was_interval = profile.schedule_interval_minutes
        if 'name' in data:
            profile.name = data['name'].strip()[:200]
        if 'description' in data:
            profile.description = data['description'].strip()[:1000]
        if 'targets' in data:
            profile.targets = json.dumps(data['targets'])
        if 'ports' in data:
            valid_ports = [_validate_port(p) for p in data['ports']]
            valid_ports = [p for p in valid_ports if p > 0] or [443]
            profile.ports = json.dumps(valid_ports)
        if 'schedule_enabled' in data:
            profile.schedule_enabled = data['schedule_enabled']
        if 'schedule_interval_minutes' in data:
            profile.schedule_interval_minutes = data['schedule_interval_minutes']
        if 'notify_on_new' in data:
            profile.notify_on_new = data['notify_on_new']
        if 'notify_on_change' in data:
            profile.notify_on_change = data['notify_on_change']
        if 'notify_on_expiry' in data:
            profile.notify_on_expiry = data['notify_on_expiry']
        if 'notify_email' in data:
            profile.notify_email = (data['notify_email'] or '').strip() or None
        if 'timeout' in data:
            profile.timeout = min(max(int(data['timeout']), 1), 30)
        if 'max_workers' in data:
            profile.max_workers = min(max(int(data['max_workers']), 1), 50)
        if 'resolve_dns' in data:
            profile.resolve_dns = bool(data['resolve_dns'])
        if 'protocol' in data:
            profile.protocol = _stored_protocol(data['protocol'])
        profile.updated_at = utc_now()
        # A new interval, or a schedule switched on again, restarts the wait as creation does
        rescheduled = (profile.schedule_enabled and not was_scheduled) or (
            profile.schedule_enabled and profile.schedule_interval_minutes != was_interval)
        if profile.schedule_enabled and (rescheduled or not profile.next_scan_at):
            profile.next_scan_at = utc_now() + timedelta(
                minutes=profile.schedule_interval_minutes)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/discovery/profiles.py:85: {_commit_err}", exc_info=True)
            raise
        return profile.to_dict()

    def delete_profile(self, profile_id: int) -> bool:
        profile = db.session.get(ScanProfile, profile_id)
        if not profile:
            return False
        db.session.delete(profile)
        try:
            db.session.commit()
        except Exception as _commit_err:
            db.session.rollback()
            logger.error(f"Commit failed in services/discovery/profiles.py:93: {_commit_err}", exc_info=True)
            raise
        return True
