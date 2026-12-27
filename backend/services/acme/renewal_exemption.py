"""ACME renewals a policy need not hold for approval (#514).

A policy with ``acme_renewal_without_approval`` that governs issuance and not renewals no longer
holds an order renewing the newest certificate this ACME account got for the same names, CA and
profile, while that certificate nears its end. One certificate exempts one order: the claim is a
compare-and-set on the order that obtained it, given back only when nothing was issued.
"""
import base64
import ipaddress
import json
import logging
from datetime import timedelta
from types import SimpleNamespace
from typing import Optional

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import NameOID

from models import Certificate, db
from models.acme_models import AcmeAccount, AcmeOrder
from services.policy_service import APPROVAL_REQUEST_LIFETIME
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

AUDIT_ACTION = 'acme.order.approval_waived'


def waives_renewals(policy) -> bool:
    """Whether *policy* lets a qualifying ACME renewal through: one that governs renewals never does."""
    return policy.acme_renewal_without_approval is True and not policy.applies_to('renewal')


def _names(identifiers: str) -> frozenset:
    """The identifiers of an order as an unordered set, DNS without case nor root dot (RFC 4343)."""
    names = set()
    for item in json.loads(identifiers):
        kind, value = item['type'], item['value']
        names.add((kind, str(ipaddress.ip_address(value)) if kind == 'ip' else value.lower().rstrip('.')))
    return frozenset(names)


def _attested_subject(csr) -> list:
    """The RDNs of a CSR's subject in order, without CN: finalize only takes one that is an
    identifier of the order. The rest reaches the certificate and only an approval vouches for it."""
    rdns = [frozenset(a for a in rdn if a.oid != NameOID.COMMON_NAME) for rdn in csr.subject.rdns]
    return [rdn for rdn in rdns if rdn]


def _applied_template(template_id):
    """The template issuance applies: one that no longer exists is not."""
    from models.certificate_template import CertificateTemplate
    return db.session.get(CertificateTemplate, template_id) if template_id else None


def _asks_for_more(csr, prior_csr, ca, template) -> bool:
    """Whether *csr* obtains a usage *prior_csr* did not. CSR against CSR: the certificate's own
    Key Usage was trimmed to its key, which a renewal may change."""
    from services.template_service import template_extensions
    from services.trust_store.csr_operations_mixin import server_leaf_usages
    bound = dict(template_ext=template_extensions(template), cabf_leaf=bool(ca.cabf_mode))
    return not server_leaf_usages(csr, **bound).within(server_leaf_usages(prior_csr, **bound))


def _held(order, reason, *args) -> None:
    """Say in the log why *order* waits for approval under a policy that exempts renewals."""
    logger.info("ACME order %s is not exempt from approval as a renewal: " + reason, order.order_id, *args)


def _newest(order, ca) -> Optional[AcmeOrder]:
    """The order of the newest certificate of *order*'s account, names and profile under *ca*. None
    without one, or when an order that lost its certificate may have issued it later: orders are
    not issued in the order of their ids, and what that certificate was is unknown."""
    rows = (db.session.query(AcmeOrder.id, AcmeOrder.identifiers, AcmeOrder.profile, AcmeOrder.expires,
                             Certificate.id.label('cert_id'), Certificate.caref,
                             Certificate.created_at.label('issued'))
            .outerjoin(Certificate, Certificate.id == AcmeOrder.certificate_id)
            .filter(AcmeOrder.account_id == order.account_id, AcmeOrder.status == 'valid',
                    AcmeOrder.id != order.id).all())
    wanted = _names(order.identifiers)
    same = [row for row in rows
            if (row.profile or None) == (order.profile or None) and _names(row.identifiers) == wanted]
    # Certificate ids follow issuance and are never reused; the dates may be the client's
    found = max((row for row in same if row.cert_id is not None and row.caref == ca.refid),
                key=lambda row: row.cert_id, default=None)
    if found is None:
        return _held(order, "no earlier certificate of this account for the same names, CA and profile")
    # An order is finalized before it expires, and issued within the lifetime of its approval request
    if any(row.cert_id is None and row.expires + APPROVAL_REQUEST_LIFETIME >= found.issued for row in same):
        return _held(order, "a certificate of the same names that may have been the newest was deleted")
    return db.session.get(AcmeOrder, found.id)


def close_exemptions_beside(order) -> None:
    """*order* is about to be deleted, in the caller's transaction: no order of the same account and
    names exempts a renewal any more, since nothing will tell that its certificate was the newest."""
    def names(identifiers):
        try:
            return _names(identifiers)
        except (KeyError, TypeError, ValueError):
            return None  # an unreadable order exempts nothing, and is still deletable
    wanted = names(order.identifiers)
    if order.status != 'valid' or wanted is None:
        return
    ids = [oid for oid, identifiers in db.session.query(AcmeOrder.id, AcmeOrder.identifiers).filter(
        AcmeOrder.account_id == order.account_id, AcmeOrder.status == 'valid', AcmeOrder.id != order.id)
        if names(identifiers) == wanted]
    db.session.query(AcmeOrder).filter(
        AcmeOrder.id.in_(ids), AcmeOrder.renewal_exempted_order.is_(None),
    ).update({AcmeOrder.renewal_exempted_order: order.order_id}, synchronize_session=False)


def window_opens(not_before, not_after):
    """When renewing a certificate starts to be exempt: the earlier of its last third and of the
    window the server's ARI announces for it (RFC 9773), so a client following it is not held."""
    from services.acme import ari
    announced, _end = ari.suggested_window(
        SimpleNamespace(valid_from=not_before, valid_to=not_after, revoked=False),
        ari.configured_renew_before_days())
    # Announced to the second
    return min(not_after - (not_after - not_before) / 3, announced.replace(microsecond=0))


def renewed_order(order, csr, ca, template_id) -> Optional[AcmeOrder]:
    """The order whose certificate *order* renews in every respect, None otherwise."""
    from services.cert.issued_lookup import row_revoked
    account = AcmeAccount.query.filter_by(account_id=order.account_id).first()
    if account is None or account.status != 'valid':
        return _held(order, "its account is not active")
    prior = _newest(order, ca)
    if prior is None:
        return None
    cert_id = prior.certificate_id
    if prior.renewal_exempted_order is not None:
        return _held(order, "previous certificate #%s exempts no other order", cert_id)
    # Dates the client asks for would open the window themselves, one certificate after another
    if any((order.not_before, order.not_after, prior.not_before, prior.not_after)):
        return _held(order, "it or the order of previous certificate #%s asks for its own dates", cert_id)
    row, template = prior.certificate, _applied_template(template_id)
    if row_revoked(row):
        return _held(order, "previous certificate #%s is revoked or on hold", cert_id)
    if (row.template_id or None) != (template.id if template else None):
        return _held(order, "previous certificate #%s was issued with another template", cert_id)
    prior_csr = x509.load_pem_x509_csr(prior.csr.encode())
    if _attested_subject(prior_csr) != _attested_subject(csr):
        return _held(order, "its CSR asks for another subject than that of previous certificate #%s", cert_id)
    if _asks_for_more(csr, prior_csr, ca, template):
        return _held(order, "its CSR asks for more usages than that of previous certificate #%s", cert_id)
    cert = x509.load_pem_x509_certificate(base64.b64decode(row.crt))
    if cert.public_key() != prior_csr.public_key():  # not the certificate that order obtained
        return _held(order, "previous certificate #%s is not the one its order obtained", cert_id)
    not_before = cert.not_valid_before_utc.replace(tzinfo=None)
    not_after = cert.not_valid_after_utc.replace(tzinfo=None)
    now = utc_now()
    if not_after - not_before <= timedelta(0) or now >= not_after:
        return _held(order, "previous certificate #%s is no longer valid", cert_id)
    opens = window_opens(not_before, not_after)
    if now < opens:
        return _held(order, "too early, previous certificate #%s ends on %sZ and its renewal is exempt from %sZ",
                     cert_id, not_after.isoformat(), opens.isoformat(timespec='seconds'))
    return prior


def held_certificate(order, ca) -> Optional[x509.Certificate]:
    """The certificate *order* renews: the newest this account got for the same names, CA and profile."""
    prior = _newest(order, ca)
    return x509.load_pem_x509_certificate(base64.b64decode(prior.certificate.crt)) if prior is not None else None


class RenewalExemption:
    """The exemption one finalize may obtain, and give back when it issues nothing."""

    def __init__(self, order, csr, ca, template_id):
        self._order, self._csr, self._ca, self._template_id = order, csr, ca, template_id
        self._claimed = None
        self._waiver = None  # what the audit says of the claim, once a certificate comes out of it

    def still_holding(self, policies: list) -> list:
        """The *policies* that hold the order; the certificate it renews is claimed when none does."""
        remaining = [p for p in policies if not waives_renewals(p)]
        if len(remaining) == len(policies):
            return policies
        prior = renewed_order(self._order, self._csr, self._ca, self._template_id)
        if prior is None:
            return policies
        if remaining:
            _held(self._order, "also held by policy %s, which does not exempt it",
                  ', '.join(f'"{p.name}"' for p in remaining))
            return remaining
        names = ', '.join(f'"{p.name}"' for p in policies)
        order_id, cert_id, serial = self._order.order_id, prior.certificate_id, prior.certificate.serial_number
        if not self._claim(prior.id, order_id, cert_id):
            _held(self._order, "previous certificate #%s has just exempted another order", cert_id)
            return policies
        self._waiver = (f'Renewal passed without approval under policy {names}: '
                        f'previous certificate #{cert_id}, serial {serial}')
        return []

    def _claim(self, prior_id, order_id, cert_id) -> bool:
        """Compare-and-set, committed before signing: of the orders renewing one certificate, one passes."""
        claimed = db.session.query(AcmeOrder).filter(
            AcmeOrder.id == prior_id, AcmeOrder.renewal_exempted_order.is_(None),
        ).update({AcmeOrder.renewal_exempted_order: order_id}, synchronize_session=False)
        if claimed != 1:
            db.session.rollback()
            return False
        db.session.commit()
        self._claimed = (prior_id, order_id, cert_id)
        return True

    def issued(self, cert_id) -> None:
        """Audit the certificate the exemption let through; nothing when the order needed none."""
        if self._claimed is None:
            return
        (_prior_id, order_id, _cert_id), self._claimed = self._claimed, None
        from services.audit_service import AuditService
        AuditService.log_action(action=AUDIT_ACTION, username='acme', resource_type='acme_order',
                                resource_id=order_id, details=f'{self._waiver}; issued certificate #{cert_id}')

    def _stored_since(self, cert_id) -> Optional[int]:
        """The certificate this request stored before a later step failed, if any."""
        csr = self._csr.public_bytes(serialization.Encoding.PEM)
        return db.session.query(db.func.max(Certificate.id)).filter(
            Certificate.id > cert_id, Certificate.crt.isnot(None),
            Certificate.csr == base64.b64encode(csr).decode()).scalar()

    def release(self) -> None:
        """The order failed: the certificate may exempt its renewal again, unless one was stored."""
        if self._claimed is None:
            return
        prior_id, order_id, cert_id = self._claimed
        try:
            stored = self._stored_since(cert_id)
            if stored:
                self.issued(stored)
                return
            self._claimed = None
            db.session.query(AcmeOrder).filter(
                AcmeOrder.id == prior_id, AcmeOrder.renewal_exempted_order == order_id,
            ).update({AcmeOrder.renewal_exempted_order: None}, synchronize_session=False)
            db.session.commit()
        except Exception:  # noqa: BLE001 - a claim left behind only holds the next renewal
            db.session.rollback()
            logger.exception("ACME order %s: renewal exemption not released", order_id)
