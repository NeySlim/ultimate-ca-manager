"""A deployment UCM gave up on: one webhook event each, one e-mail for all those of a pass."""
import logging

from models import CA, Certificate, CRLDeployBinding, DeployBinding, DeployDelivery, db
from services.notification._constants import DEPLOY_FAILED
from services.notification.recipients import alert_recipients

logger = logging.getLogger(__name__)

KIND = DEPLOY_FAILED


def _failure(delivery):
    """What *delivery* was to send and where; None once its deployment is removed or switched off."""
    crl = delivery.binding_type == DeployDelivery.BINDING_CRL
    binding = db.session.get(CRLDeployBinding if crl else DeployBinding, delivery.binding_id)
    if binding is None or not binding.enabled or binding.target is None or not binding.target.enabled:
        return None
    sent = db.session.get(CA, binding.ca_id) if crl else db.session.get(Certificate, binding.certificate_id)
    if sent is None:
        return None
    name = (sent.descr if crl else sent.common_name or sent.descr) or sent.refid
    payload = {
        'ca' if crl else 'certificate': {'id': sent.id, 'refid': sent.refid, 'descr': sent.descr,
                                         **({} if crl else {'common_name': sent.common_name,
                                                            'serial_number': sent.serial_number})},
        'target': {'id': binding.target_id, 'name': binding.target.name},
        'delivery_id': delivery.id, 'attempts': delivery.attempts, 'error': delivery.last_error,
    }
    return {'payload': payload, 'scope': sent.refid if crl else sent.caref, 'name': f'CRL of {name}' if crl else name,
            'path': f'/crl-ocsp?ca={sent.id}' if crl else f'/certificates/{sent.id}'}


def announce(delivery_ids) -> None:
    """Tell the deliveries *delivery_ids*, just given up; never raises."""
    from services.webhook_service import emit_deployment_failed
    try:
        found = [f for f in map(_failure, DeployDelivery.query.filter(
            DeployDelivery.id.in_(delivery_ids)).order_by(DeployDelivery.id)) if f]
        # The rows are read: a subscriber commits
        for failure in found:
            emit_deployment_failed(failure['payload'], ca_refid=failure['scope'])
        if found:
            _mail(found)
    except Exception:
        db.session.rollback()
        logger.exception('Failed deployments not announced')


def _mail(found) -> None:
    from services.email_service import EmailService
    from services.notification.listing import listing_message
    recipients = alert_recipients(KIND)
    if not recipients:
        return
    rows = [(f['name'], [f"Server: {f['payload']['target']['name']}",
                         f"After {f['payload']['attempts']} attempt(s): {f['payload']['error']}"], f['path'])
            for f in found]
    subject = (f"UCM Alert: deployment failed - {rows[0][0]}" if len(rows) == 1
               else f'UCM Alert: {len(rows)} deployments failed')
    html, text = listing_message('Deployment Failed', rows, 'The server still has its previous files. UCM no longer '
                                 'tries: fix the cause, then retry from the Overview or from the deployment.')
    sent, message = EmailService.send_email(recipients=recipients, subject=subject, body_html=html, body_text=text,
                                            notification_type=KIND)
    if not sent:
        logger.error(f'Failed deployments not told by e-mail: {message}')
