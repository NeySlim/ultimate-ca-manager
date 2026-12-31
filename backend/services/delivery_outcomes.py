"""The outcome of a delivery already sent, kept until the database takes it.

A webhook or a deployment is sent first and recorded after. When that write meets a busy or lost
database the row still reads pending, and would be sent again once its lease ends. The outcome is
kept in the process that sent it, which writes it before it sends anything else.
"""
import logging

from sqlalchemy.exc import InterfaceError, OperationalError

from models import db

logger = logging.getLogger(__name__)

# The database did not take the write now: locked, or its connection lost
UNAVAILABLE = (OperationalError, InterfaceError)


class DeliveryOutcomes:
    """The outcomes of one queue, whose rows have an id, a status and a count of attempts."""

    def __init__(self, model, label):
        self.model, self.label = model, label
        self._kept = {}

    def settle(self, delivery, write, then=lambda recorded: None) -> bool:
        """Commit ``write(row)`` for the attempt just made on *delivery*, then call ``then(recorded)``.
        False when it is not written: kept for ``flush`` if the database is unavailable, else given up."""
        delivery_id = delivery.id
        self._kept[delivery_id] = (delivery.attempts, write, then)
        try:
            return self._write(delivery_id)
        except UNAVAILABLE as e:
            logger.warning(f'{self.label} {delivery_id} was sent, its outcome is written at the next pass: {e.orig}')
            return False

    def flush(self, each=lambda row: None):
        """Write the outcomes kept, ``each(row)`` after each one. Raises while the database is
        unavailable: nothing may be sent before they are written."""
        for delivery_id in list(self._kept):
            self._write(delivery_id)
            row = db.session.get(self.model, delivery_id)
            if row is not None:
                each(row)

    def _write(self, delivery_id) -> bool:
        attempts, write, then = self._kept[delivery_id]
        recorded = False
        try:
            row = db.session.get(self.model, delivery_id)
            # Claimed again elsewhere since, or gone: this attempt is no longer the row's
            if row is not None and row.status == self.model.STATUS_PENDING and row.attempts == attempts:
                write(row)
                db.session.commit()
                recorded = True
        except UNAVAILABLE:
            db.session.rollback()
            raise
        except Exception as e:
            db.session.rollback()
            logger.error(f'{self.label} {delivery_id}: its outcome could not be written: {e}')
        del self._kept[delivery_id]
        then(recorded)
        return recorded
