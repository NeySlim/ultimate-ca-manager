"""Work queue: what UCM tried and gave up on, one row per object until it succeeds or is dropped."""
from functools import lru_cache

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from models import (AutoRenewalFailure, Certificate, CRLDeployBinding, DeployBinding, DeployDelivery,
                    DeployTarget)
from models.acme_models import AcmeClientOrder

DEPLOYMENTS = {
    'deploy_failed': (DeployDelivery.BINDING_CERTIFICATE, DeployBinding, DeployBinding.certificate_id),
    'crl_deploy_failed': (DeployDelivery.BINDING_CRL, CRLDeployBinding, CRLDeployBinding.ca_id),
}
# Rows an item names one by one; its count covers them all
MAX_NAMED = 20


def failed_renewal_ids(session) -> list:
    """The certificates the scheduler could not renew, under the serial they still carry."""
    return list(session.execute(select(Certificate.id).join(
        AutoRenewalFailure, AutoRenewalFailure.certificate_id == Certificate.id).where(
        AutoRenewalFailure.serial_number.is_not_distinct_from(Certificate.serial_number))).scalars())


@lru_cache(maxsize=None)  # an expression without a value of the call: built once per process
def open_deployments(kind):
    """``(statement, object id)``: the deployments of *kind* whose last word is a failure. A deployment
    switched off, or left on a replaced certificate (its own row), is not listed."""
    binding_type, binding, object_id = DEPLOYMENTS[kind]
    newer, done = aliased(DeployDelivery), aliased(DeployDelivery)
    of = lambda row: and_(row.binding_id == binding.id, row.binding_type == binding_type)  # noqa: E731
    statement = (select(DeployDelivery.id).join(binding, of(DeployDelivery))
                 .join(DeployTarget, DeployTarget.id == binding.target_id)
                 .where(DeployDelivery.status == DeployDelivery.STATUS_FAILED, DeployDelivery.failed_at.isnot(None),
                        binding.enabled.is_(True), DeployTarget.enabled.is_(True),
                        ~select(newer.id).where(of(newer), newer.id > DeployDelivery.id).exists(),
                        # An older delivery retried since: the files are there
                        ~select(done.id).where(of(done), done.delivered_at > DeployDelivery.failed_at).exists()))
    if kind == 'deploy_failed':
        statement = statement.where(DeployBinding.attention_reason.is_(None))
    return statement, object_id


def first_order_conditions(since):
    """A certificate order to a public CA that failed before it ever issued, and that no later order
    for the same names replaced. Deleting the order drops it."""
    newest = select(func.max(AcmeClientOrder.id)).where(AcmeClientOrder.created_at >= since).group_by(
        AcmeClientOrder.domains)
    return [
        or_(AcmeClientOrder.status.in_(('invalid', 'error')),
            and_(AcmeClientOrder.status.in_(('pending', 'ready')), func.coalesce(AcmeClientOrder.error_message, '') != '')),
        AcmeClientOrder.created_at >= since, AcmeClientOrder.certificate_id.is_(None),
        AcmeClientOrder.renewal_of_order_id.is_(None), func.coalesce(AcmeClientOrder.renewal_failures, 0) == 0,
        or_(AcmeClientOrder.is_proxy_order.is_(None), AcmeClientOrder.is_proxy_order.is_(False)),
        AcmeClientOrder.id.in_(newest)]


def name_causes(session, items, deploys_seen) -> None:
    """Add to each failure its ``cause`` as recorded; to a deployment, for who reads the deployments
    (*deploys_seen*), its ``targets`` and the ``deliveries`` to retry."""
    of = lambda *kinds: {i['id']: i for i in items if i['kind'] in kinds}  # noqa: E731
    renewals = of('auto_renewal_failed')
    if renewals:
        for cert_id, error in session.execute(select(AutoRenewalFailure.certificate_id, AutoRenewalFailure.error)
                                              .where(AutoRenewalFailure.certificate_id.in_(list(renewals)))):
            renewals[cert_id]['cause'] = error
    orders = of('acme_client_renewal_failed', 'acme_client_order_failed')
    if orders:
        for order_id, error in session.execute(select(AcmeClientOrder.id, AcmeClientOrder.error_message)
                                               .where(AcmeClientOrder.id.in_(list(orders)))):
            orders[order_id]['cause'] = error
    for kind in DEPLOYMENTS:
        objects = of(kind)
        if not objects or not deploys_seen:
            continue
        statement, object_id = open_deployments(kind)
        for item in objects.values():
            item.update(cause=None, targets=[], deliveries=[])
        for owner, name, error, delivery in session.execute(statement.with_only_columns(
                object_id, DeployTarget.name, DeployDelivery.last_error, DeployDelivery.id)
                .where(object_id.in_(list(objects))).order_by(DeployTarget.name, DeployDelivery.id)):
            item = objects[owner]
            if len(item['deliveries']) < MAX_NAMED:
                item['cause'] = item['cause'] or error
                item['targets'].append(name)
                item['deliveries'].append(delivery)
