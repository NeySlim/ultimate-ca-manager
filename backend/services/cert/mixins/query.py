"""Certificate query helpers mixin — simple DB lookups"""
import logging
from typing import Optional

from models import db, Certificate

logger = logging.getLogger(__name__)


class QueryMixin:

    @staticmethod
    def get_certificate(cert_id: int) -> Optional[Certificate]:
        """Get certificate by ID"""
        return db.session.get(Certificate, cert_id)
