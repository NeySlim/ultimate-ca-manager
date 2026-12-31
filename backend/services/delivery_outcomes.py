"""The outcome of a delivery already sent, kept until the database takes it.

A webhook or a deployment is sent first and recorded after. When that write meets a busy or lost
database the row still reads pending, and would be sent again once its lease ends. The outcome is
kept in the process that sent it, which writes it before it sends anything else.
"""
import logging
import time
from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.exc import InterfaceError, OperationalError

from models import db
from services.cluster_maintenance import MaintenanceActive

logger = logging.getLogger(__name__)

# The database did not take the write now: locked, its connection lost, or refused for a restore
UNAVAILABLE = (OperationalError, InterfaceError, MaintenanceActive)


def clock_from(start):
    """A clock that reads *start* now and goes on without the database, which may be lost once the
    delivery is sent: the end of the sending, on the clock the queue is read by."""
    began = time.monotonic()
    return lambda: start + timedelta(seconds=time.monotonic() - began)


class DeliveryOutcomes:
    """The outcomes of one queue, whose rows have an id, a status and the lease of their claim: the
    ``next_attempt_at`` it wrote, which names the attempt. Whoever takes the row over writes another."""

    def __init__(self, model, label):
        self.model, self.label = model, label
        self._kept = {}

    def settle(self, delivery_id, lease, write, then=lambda recorded: None, keep=True) -> bool:
        """Commit ``write(row)`` for the attempt made under *lease*, then call ``then(recorded)``. False when
        it is not written: kept for ``flush`` if the database is unavailable and *keep*, else given up."""
        try:
            return self._write(delivery_id, lease, write, then)
        except UNAVAILABLE as e:
            if keep:
                self._kept[delivery_id] = (lease, write, then)
                logger.warning(f'{self.label} {delivery_id} was sent, its outcome is written at the next pass: '
                               f'{getattr(e, "orig", e)}')
            else:
                logger.warning(f'{self.label} {delivery_id} was sent, its outcome is not recorded: '
                               f'{getattr(e, "orig", e)}')
                then(False)
            return False

    def flush(self):
        """Write the outcomes kept. Raises while the database is unavailable: nothing may be sent
        before they are written."""
        for delivery_id in list(self._kept):
            self._write(delivery_id, *self._kept[delivery_id])
            del self._kept[delivery_id]

    def _write(self, delivery_id, lease, write, then) -> bool:
        recorded = False
        model = self.model
        try:
            # Changes nothing, and locks the row if this attempt is still its last: taken over since, it is not
            held = db.session.execute(
                update(model).where(model.id == delivery_id, model.status == model.STATUS_PENDING,
                                    model.next_attempt_at == lease)
                .values(status=model.STATUS_PENDING).execution_options(synchronize_session=False)).rowcount
            if held:
                write(db.session.get(model, delivery_id))
                recorded = True
            db.session.commit()
        except UNAVAILABLE:
            db.session.rollback()
            raise
        except Exception as e:
            db.session.rollback()
            recorded = False
            logger.error(f'{self.label} {delivery_id}: its outcome could not be written: {e}')
        then(recorded)
        return recorded
