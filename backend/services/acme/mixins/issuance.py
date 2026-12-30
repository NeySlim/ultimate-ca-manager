"""Certificate issuance mixin for ACME service"""
import functools
import ipaddress
import json
import logging
from typing import Optional, Tuple, List

from models import db
from models.acme_models import AcmeOrder
from services.approval_names import names_of, posed_entries
from services.acme.devices import config as device_config
from services.acme.devices import issuance as device_orders
from utils.datetime_utils import utc_now
from utils.dn_parse import most_specific_common_name
from utils.csr_extensions import csr_extensions, requested_extensions
from utils.signing_ca import chain_refusal, hold_refusal
from utils import caa_checker

logger = logging.getLogger(__name__)

# Refusals of the CA/Browser Forum mode that an order's notBefore or notAfter alone causes
_ORDER_DATE_CODES = frozenset({'cabf.validity_period', 'cabf.not_before_window'})

# What a client reads of a failure on the server; the cause stays in the logs and the audit
SERVER_FAILURE_DETAIL = 'Certificate signing failed on the server; retry later'


def _is_ip_text(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


class IssuingCAUnusable(Exception):
    """An issuing CA was chosen (domain or default) but cannot sign: the order is refused."""


def _limits_server_names(cert) -> bool:
    """Whether a CA certificate carries name constraints, an EKU that covers no server, or
    extensions that do not read: what they limit is not known."""
    from cryptography import x509
    from cryptography.x509.oid import ExtendedKeyUsageOID as Eku
    try:
        extensions = list(cert.extensions)
    except Exception:  # noqa: BLE001 - malformed, repeated or unsupported
        return True
    for ext in extensions:
        if isinstance(ext.value, x509.NameConstraints):
            return True
        if isinstance(ext.value, x509.ExtendedKeyUsage) and not {Eku.SERVER_AUTH, Eku.ANY_EXTENDED_KEY_USAGE} & set(ext.value):
            return True
    return False


class IssuanceMixin:
    def _caa_request_context(self, order):
        """Return the RFC 8657 account URL and validation method per DNS authz."""
        account_url = f"{self.base_url}/acme/acct/{order.account_id}"
        validation_methods = {}

        for authorization in order.authorizations:
            identifier = authorization.identifier_obj
            if identifier.get('type') != 'dns':
                continue

            domain = identifier.get('value', '')
            if authorization.wildcard and not domain.startswith('*.'):
                domain = f"*.{domain}"

            valid_methods = {
                challenge.type.lower()
                for challenge in authorization.challenges
                if challenge.status == 'valid' and challenge.type
            }
            # One method as a string, several (concurrent validations) as a sorted
            # tuple, none (auto-approved) as None: CAA checks each one used.
            if len(valid_methods) == 1:
                validation_methods[domain] = next(iter(valid_methods))
            elif valid_methods:
                validation_methods[domain] = tuple(sorted(valid_methods))
            else:
                validation_methods[domain] = None
                logger.info("No validated ACME challenge for %s", domain)

        return account_url, validation_methods

    def finalize_order(
        self,
        order_id: str,
        csr_pem: str,
        ca_refid: str = None,
        approval=None,
    ) -> Tuple[bool, Optional[str]]:
        """Finalize order and issue certificate
        
        Args:
            order_id: Order identifier
            csr_pem: PEM-encoded Certificate Signing Request
            ca_refid: CA to sign with (optional, resolved from domain config → global default → _select_signing_ca)
            approval: the approved request this issuance carries out (the
                approval gate is then passed)
            
        Returns:
            Tuple of (success, error_message); success with
            ``self._pending_approval`` set when a policy holds the order for
            approval (it stays ``processing``).
        """
        self._pending_approval = None
        self._names_refused = False  # by the approval gate, for good
        self._renewal_exemption = None
        # badCSR unless a step below names another type
        self._last_finalize_error_type = None
        # Seconds a rateLimited refusal tells the client to wait (RFC 8555 §6.6)
        self._last_finalize_retry_after = None
        order = self.get_order(order_id)

        if not order:
            return False, "Order not found"

        if order.status != "ready":
            return False, f"Order status is {order.status}, must be 'ready'"

        # Parse CSR
        try:
            from cryptography import x509
            from cryptography.hazmat.backends import default_backend

            csr = x509.load_pem_x509_csr(csr_pem.encode(), default_backend())
        except Exception as e:
            return False, f"Invalid CSR: {str(e)}"

        refusal = self.csr_refusal(order, csr)
        if refusal:
            return False, refusal
        refusal = self.order_refusal(order)
        if refusal:
            return self._refuse_order(order, 'rejectedIdentifier', refusal, approval)
        refusal = self.withdrawn_auto_approval(order)  # since finalize began, or while held for approval
        if refusal:
            return self._refuse_order(order, 'unauthorized', refusal, approval)
        if approval is not None and order.device_identifier is not None and self._changed_since_request(order, approval):
            return self._refuse_order(order, 'unauthorized', device_orders.CHANGED_SINCE_REQUEST, approval)

        order_domains = [i['value'] for i in json.loads(order.identifiers) if i.get('type') == 'dns']
        # A CA in CA/Browser Forum mode never takes a failed CAA lookup for a permission (BR 4.2.2.1)
        cabf_ca = self.order_issuing_ca(json.loads(order.identifiers), ca_refid)
        cabf_mode = bool(cabf_ca is not None and cabf_ca.cabf_mode)
        caa_passed = []

        # CAA record check (RFC 6844 + RFC 8555 §8.1) - only for DNS identifiers
        if order_domains:
            caa_enforce = cabf_mode
            try:
                from utils.caa_checker import check_caa_for_domains
                from models import SystemConfig

                from services.acme.caa_identities import caa_identities, configured_caa_identities
                # In CA/Browser Forum mode the CA's own names only, never the request's Host (BR 4.2.2.1)
                caa_identifiers = configured_caa_identities() if cabf_mode else caa_identities()
                if cabf_mode and not caa_identifiers:
                    logger.warning(f"CAA check failed for order {order_id}: no CAA identity configured")
                    return self._caa_refusal('CAA check failed: no CAA issuer domain name is configured '
                                             '(acme_caa_identifiers or acme_public_vhost)')

                # DNS lookup errors are soft-fail by default (pre-2.200
                # behaviour): air-gapped/split-horizon deployments cannot
                # resolve CAA and were fully broken by fail-closed. Setting
                # acme_caa_enforce=true restores strict semantics.
                try:
                    enforce_cfg = SystemConfig.query.filter_by(key='acme_caa_enforce').first()
                    caa_enforce = cabf_mode or bool(enforce_cfg and str(enforce_cfg.value).lower() == 'true')
                except Exception:
                    pass

                account_url, validation_methods = self._caa_request_context(order)
                caa_allowed, caa_reason = check_caa_for_domains(
                    order_domains,
                    caa_identifiers,
                    account_url=account_url,
                    validation_methods=validation_methods,
                    fail_hard=caa_enforce,
                )
                if not caa_allowed:
                    logger.warning(f"CAA check failed for order {order_id}: {caa_reason}")
                    return self._caa_refusal(f"CAA check failed: {caa_reason}")
                logger.debug(f"CAA check passed for {order_domains}: {caa_reason}")
                if caa_enforce:
                    caa_passed = order_domains
            except ImportError:
                if caa_enforce:
                    logger.error("CAA check unavailable: dns.resolver import failed")
                    return self._caa_refusal(
                        f"CAA check failed ({caa_checker.DNS_ERROR_MARKER}): resolver unavailable")
                logger.error(
                    "CAA check unavailable (dns.resolver import failed); "
                    "proceeding without CAA check (soft-fail)"
                )
            except Exception as e:
                if caa_enforce:
                    logger.warning(f"CAA check error: {e}")
                    return self._caa_refusal(
                        f"CAA check failed ({caa_checker.DNS_ERROR_MARKER}): lookup error")
                logger.warning(f"CAA check error (non-blocking): {e}")

        # Resolve CA: domain-specific → global default; first available only when nothing was chosen
        # IP-only orders have no domains: skips the per-domain mappings and
        # resolves straight to the global default (acme.issuing_ca_id)
        if not ca_refid:
            # A chosen CA that is gone, offline, revoked or keyless refuses the order: never another CA instead
            try:
                ca_refid = (self._device_ca_refid() if order.device_identifier is not None
                            else self._resolve_ca_for_domains(order_domains))
            except IssuingCAUnusable as e:
                logger.error("ACME order %s refused: %s", order_id, e)
                self._last_finalize_error_type = 'serverInternal'
                return False, str(e)

        if order.device_identifier is not None:
            # Judged again on an approval, which names the CA of its request
            problem = device_config.ca_problem(self._select_signing_ca(ca_refid)) or \
                device_config.profile_problem(order.profile)
            if problem:
                logger.error("ACME device order %s refused: %s", order_id, problem)
                self._last_finalize_error_type = 'serverInternal'
                return False, problem

        # The EAB of the account (#491): its types and profiles first, its quotas once nothing else can refuse
        from services.acme import eab_limits
        eab_cred = self.get_bound_eab_credential(order.account_id)
        eab_kind = None
        if eab_cred is not None:
            eab_kind = eab_limits.order_validation_type(order.profile, self._select_signing_ca(ca_refid, warn=False))
            refusal = eab_limits.restriction_refusal(eab_cred, order.profile, eab_kind)
            if refusal:
                return self._refuse_order(order, 'unauthorized', refusal, approval)

        if approval is None and eab_cred is not None:
            # A quota already reached opens no approval request; reserve() at approval stays the authority
            quota = eab_limits.quota_refusal(eab_cred, eab_kind)
            if quota is not None:
                self._last_finalize_error_type = 'rateLimited'
                self._last_finalize_retry_after = quota.retry_after
                return False, quota.detail

        if approval is None:
            held, gate_error = self._approval_gate(order, csr, csr_pem, ca_refid)
            if gate_error and self._names_refused:  # any CSR of the order carries these names
                return self._refuse_order(order, 'unauthorized', gate_error, approval)
            if gate_error:
                self._last_finalize_error_type = 'serverInternal'
                return False, gate_error
            if held is not None:
                self._pending_approval = held
                return True, None

        # Sign certificate with UCM CA
        self._last_signing_exception = None
        # CAA checked strictly above, with the account and methods (RFC 8657): the gate does not redo it
        from services.cabf import CabfRefused
        from services.cabf.context import caa_checked
        reservation = None
        try:
            if eab_cred is not None:
                reservation, quota = eab_limits.reserve(
                    eab_cred.id, order.order_id, eab_kind, commit=approval is None)
                if quota is not None:
                    self._release_renewal_exemption()
                    self._last_finalize_error_type = 'rateLimited'
                    self._last_finalize_retry_after = quota.retry_after
                    return False, quota.detail
            with caa_checked(*caa_passed):
                success, cert_id, error = self._sign_certificate_with_ca(
                    order=order,
                    csr_pem=csr_pem,
                    ca_refid=ca_refid
                )
        except BaseException:
            db.session.rollback()
            eab_limits.release(reservation, commit=approval is None)
            self._release_renewal_exemption()
            raise

        if not success:
            # Not issued: the quota does not count it
            eab_limits.release(reservation, commit=approval is None)
            self._release_renewal_exemption()
            exc = getattr(self, '_last_signing_exception', None)
            if order.device_identifier is not None and self._refused_by_device_entry(exc):
                return self._refuse_order(order, 'rejectedIdentifier', error, approval)
            if isinstance(exc, CabfRefused):
                from services.cabf.acme import error_type
                kind = error_type(exc)
                if kind == 'rejectedIdentifier':  # the order's own names: no CSR can be issued on it
                    return self._refuse_order(order, kind, error, approval)
                if (order.not_before or order.not_after) and {v.code for v in exc.violations} & _ORDER_DATE_CODES:
                    return self._refuse_order(order, 'malformed', error, approval)  # the order's own dates
                self._last_finalize_error_type = kind
                return False, error
            if not self._is_request_failure(exc):
                # Nothing wrong with the request (CA offline or outside its
                # window, signing key unavailable...): the caller invalidates
                # the order (RFC 8555 §7.1.6) and answers serverInternal
                self._last_finalize_error_type = 'serverInternal'
                return False, error
            from services.acme.requested_validity import RequestedValidityError
            from services.policy_service import DnsNameCountRefused, RequestedValidityRefused
            if isinstance(exc, (RequestedValidityError, RequestedValidityRefused)):
                # The order's own dates: no other CSR can be issued on it
                return self._refuse_order(order, 'malformed', error, approval)
            if isinstance(exc, DnsNameCountRefused) and self._order_dns_count_refused(order, exc.policies):
                # The order's own distinct names exceed the limit: every CSR carries each
                # in its CN or SAN, counted alike (RFC 8555 §7.4, §6.7 rejectedIdentifier);
                # a repeated SAN is badCSR
                return self._refuse_order(order, 'rejectedIdentifier', error, approval)
            self._last_finalize_error_type = 'badCSR'
            return False, error

        # Update order status
        order.status = "valid"
        order.csr = csr_pem
        order.certificate_id = cert_id
        order.certificate_url = f"{self.base_url}/acme/cert/{order.order_id}"
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"DB commit failed: {e}")
            self._release_renewal_exemption()
            raise
        if self._renewal_exemption is not None:
            self._renewal_exemption.issued(cert_id)

        # Auto-supersede: revoke previous certs for same domains if enabled
        self._auto_supersede(order, cert_id)

        # The certificate.issued webhook was emitted by the certificate
        # service when it stored the row (a second emission from here sent
        # every ACME issuance twice)

        return True, None

    @staticmethod
    def _order_dns_count_refused(order, policies) -> bool:
        """Whether *policies* refuse the count of the order's distinct DNS names."""
        from services.policy_service import PolicyEvaluationService
        names = {i['value'].lower().rstrip('.') for i in json.loads(order.identifiers)
                 if i.get('type') == 'dns'}
        return bool(PolicyEvaluationService.dns_name_count_violations(policies, len(names)))

    def _caa_refusal(self, error):
        """A CAA denial refuses the order (caa); a lookup failure is the server's (serverInternal)."""
        self._last_finalize_error_type = (
            'serverInternal' if caa_checker.is_transient_caa_failure(error) else 'caa')
        return False, error

    def _refuse_order(self, order, error_type, detail, approval):
        """A refusal of the order itself: invalid with *error_type* (RFC 8555
        §7.1.6), unless an approval's caller closes the request first."""
        self._last_finalize_error_type = error_type
        if approval is None:
            order.status = "invalid"
            order.error = json.dumps({
                "type": f"urn:ietf:params:acme:error:{error_type}",
                "detail": detail,
            })
            try:
                db.session.commit()
            except Exception as e:
                db.session.rollback()
                logger.error(f"DB commit failed: {e}")
                raise
        return False, detail

    def order_refusal(self, order) -> Optional[str]:
        """Why no CSR can be issued on *order*: its profile's template refuses
        the types of its identifiers. None when it may be."""
        if order.device_identifier is not None:
            return device_orders.order_refusal(order)
        identifiers = json.loads(order.identifiers)
        from services.acme import profiles as acme_profiles
        from models.certificate_template import CertificateTemplate
        from services.template_service import allowed_san_types, san_type_refusal
        tpl_id = acme_profiles.issuance_params(getattr(order, 'profile', None)).get('template_id')
        template = db.session.get(CertificateTemplate, tpl_id) if tpl_id else None
        if template is None:
            return None
        types = {i.get('type') for i in identifiers}
        return san_type_refusal(
            allowed_san_types(template), ['dns'] * ('dns' in types) + ['ip'] * ('ip' in types),
            template.name)

    def csr_refusal(self, order, csr) -> Optional[str]:
        """Why *csr* cannot be issued on *order*, judged without signing
        (RFC 8555 §7.4 badCSR); None when it may be."""
        from services.compromised_keys import COMPROMISED_CSR, key_revoked_as_compromised
        if key_revoked_as_compromised(csr.public_key()):  # badPublicKey is the account key's (§6.7)
            return COMPROMISED_CSR
        if order.device_identifier is not None:
            return device_orders.csr_refusal(order, csr)
        # Validate CSR matches order identifiers (RFC 4343: DNS names case-insensitive, RFC 8738: IP identifiers)
        csr_domains = self._extract_domains_from_csr(csr)
        csr_ips = self._extract_ips_from_csr(csr)
        order_identifiers = json.loads(order.identifiers)
        order_domains = [id['value'] for id in order_identifiers if id.get('type') == 'dns']
        order_ips = [id['value'] for id in order_identifiers if id.get('type') == 'ip']

        # Validate DNS identifiers
        csr_domains_norm = {d.lower().rstrip('.') for d in csr_domains}
        order_domains_norm = {d.lower().rstrip('.') for d in order_domains}
        if csr_domains_norm != order_domains_norm:
            return f"CSR domains {sorted(csr_domains_norm)} don't match order domains {sorted(order_domains_norm)}"

        # Validate IP identifiers (RFC 8738)
        csr_ips_norm = {ip for ip in csr_ips}
        order_ips_norm = {ip for ip in order_ips}
        if csr_ips_norm != order_ips_norm:
            return f"CSR IPs {sorted(csr_ips_norm)} don't match order IPs {sorted(order_ips_norm)}"

        # Reject any SAN entry that is not one of the validated identifiers.
        # The per-type extractors above only look at DNSName/IPAddress, so an
        # rfc822Name, otherName/UPN, URI or dirName would otherwise sail past
        # validation and be copied verbatim into the signed certificate by
        # sign_csr — letting a client that only proved control of a DNS name
        # obtain a cert asserting an email address or a Windows UPN it never
        # proved. ACME only ever proves DNS/IP control, so anything else is
        # unauthorized by construction.
        san_ok, san_err = self._validate_csr_san_types(
            csr, order_domains_norm, order_ips_norm
        )
        if not san_ok:
            return san_err

        # The SAN check above does not cover the subject, but two subject
        # attributes still reach the issued certificate: sign_csr SYNTHESIZES a
        # SAN from the CN/emailAddress when the CSR carries no SAN extension, and
        # the whole subject is copied verbatim onto the leaf while finalize only
        # ever validated the FIRST CN. Require every CN to be a validated order
        # identifier and forbid any emailAddress RDN.
        subject_ok, subject_err = self._validate_csr_subject(
            csr, order_domains_norm, order_ips_norm
        )
        if not subject_ok:
            return subject_err
        return None

    def _approval_gate(self, order, csr, csr_pem, ca_refid):
        """``(approval, None)`` when a policy holds the order for approval
        (its CSR kept on it, the order left ``processing``), ``(None, None)``
        to issue now, ``(None, error)`` when the policies cannot be read."""
        from services import protocol_approval
        ca = self._select_signing_ca(ca_refid, warn=False)
        if ca is None:
            return None, None  # the signer reports the missing CA
        if order.device_identifier is not None:
            return self._device_approval_gate(order, csr_pem, ca)
        from services.acme import profiles as acme_profiles
        template_id = acme_profiles.issuance_params(getattr(order, 'profile', None)).get('template_id')
        from models.certificate_template import CertificateTemplate
        issued = protocol_approval.issued_names(
            csr, 'server_cert', san_template=db.session.get(CertificateTemplate, template_id) if template_id else None)
        from services.acme.renewal_exemption import RenewalExemption, held_certificate
        self._renewal_exemption = RenewalExemption(order, csr, ca, template_id)
        try:
            approval = protocol_approval.gate_protocol_issuance(
                'acme', ca=ca, template_id=template_id, cn=issued.cn, san_list=issued.dns, names=issued.shown, csr_pem=csr_pem,
                identity=f'account {order.account_id}', protocol_ref=order.order_id,
                extra={'order_id': order.order_id, 'account_id': order.account_id,
                       'base_url': self.base_url, **issued.organization,
                       'unproven_names': self.unproven_names(order),
                       'identifiers': json.loads(order.identifiers)},
                still_holding=self._renewal_exemption.still_holding, renewed=lambda: held_certificate(order, ca),
                subject=issued.subject)
        except protocol_approval.ApprovalsNotCombined as e:
            self._names_refused = True
            return None, str(e)
        except protocol_approval.ApprovalGateUnavailable as e:
            return None, str(e)
        if approval is None:
            return None, None
        db.session.refresh(order)
        order.csr = csr_pem
        db.session.commit()
        logger.info("ACME order %s held for approval #%s", order.order_id, approval.id)
        return approval, None

    def _release_renewal_exemption(self):
        if self._renewal_exemption is not None:
            self._renewal_exemption.release()

    def _device_approval_gate(self, order, csr_pem, ca):
        """``_approval_gate`` of a device order, judged and shown by the names UCM sets."""
        from services import protocol_approval
        from services.acme.renewal_exemption import held_certificate
        try:
            _device, names = device_orders.order_names(order)
        except device_orders.DeviceWithdrawn:
            return None, None  # the signer refuses it
        try:
            approval = protocol_approval.gate_protocol_issuance(
                'acme', ca=ca, template_id=device_config.issuance_params(order.profile).get('template_id'),
                cn=names.cn, san_list=names.dns, csr_pem=csr_pem,
                identity=f'account {order.account_id}', protocol_ref=order.order_id,
                extra={'order_id': order.order_id, 'account_id': order.account_id,
                       'base_url': self.base_url, 'identifiers': json.loads(order.identifiers),
                       'posed_names': names.described()},
                names=posed_entries(names.described()), renewed=lambda: held_certificate(order, ca),
                issued=names_of(*names), subject=names[0])
        except protocol_approval.ApprovalsNotCombined as e:
            self._names_refused = True
            return None, str(e)
        except protocol_approval.ApprovalGateUnavailable as e:
            return None, str(e)
        if approval is None:
            return None, None
        db.session.refresh(order)
        order.csr = csr_pem
        db.session.commit()
        logger.info("ACME device order %s held for approval #%s", order.order_id, approval.id)
        return approval, None

    def _changed_since_request(self, order, approval) -> bool:
        """Whether the names of a device order are no longer those its approver read."""
        from services.protocol_approval import request_data
        try:
            names = device_orders.order_names(order)[1].described()
        except device_orders.DeviceWithdrawn:
            return True
        return request_data(approval).get('posed_names') != names

    def order_issuing_ca(self, identifiers, ca_refid=None):
        """The CA that would sign an order for *identifiers*; None when none could."""
        if not ca_refid:
            try:
                ca_refid = self._device_ca_refid() if device_orders.names_a_device(identifiers) else \
                    self._resolve_ca_for_domains(
                    [i.get('value') for i in identifiers if i.get('type') == 'dns'])
            except Exception:  # noqa: BLE001 - an unusable CA refuses the order at finalize
                return None
        return self._select_signing_ca(ca_refid, warn=False)

    def _device_ca_refid(self) -> str:
        """The CA of device certificates; IssuingCAUnusable rather than any other CA."""
        ca = device_config.load().ca
        problem = device_config.ca_problem(ca)
        if problem:
            raise IssuingCAUnusable(f'ACME device attestation: {problem}')
        return ca.refid

    @staticmethod
    def _refused_by_device_entry(exc) -> bool:
        """Whether the signature was refused for the device's entry, which no other CSR changes."""
        from services.cert.unique_subject import SubjectTaken
        return isinstance(exc, (device_orders.DeviceWithdrawn, SubjectTaken))

    def _select_signing_ca(self, ca_refid, warn=True):
        """The CA *ca_refid* names, else the first able to sign: one that is neither a root (CA/Browser
        Forum BR 6.1.7) nor hidden from the issuance pickers when there is one, any CA otherwise."""
        from models import CA
        if ca_refid:
            return CA.query.filter_by(refid=ca_refid).first()
        from services.trust_store.constraints_mixin import ca_certificates_by_subject
        # No issuing CA configured: the fallback must be a CA able to
        # sign (a key that is not an empty sentinel, not offline), chosen
        # deterministically rather than in database order
        candidates = CA.query.filter(
            ((CA.prv.isnot(None) & (CA.prv != '')) | CA.hsm_key_id.isnot(None)),
            CA.crt.isnot(None), CA.crt != '',
            CA.offline.is_(False),
        ).order_by(CA.id.asc()).all()
        stored = functools.cache(ca_certificates_by_subject)  # read once, and only when a chain is needed
        ca = (next((c for c in candidates if self._issues_by_default(c, stored) and not c.revoked_in_chain), None)
              or next((c for c in candidates if not c.revoked_in_chain), None))
        if ca is not None and warn:
            logger.warning(
                "ACME: no issuing CA configured, falling back to CA %s (%s)",
                ca.id, ca.descr,
            )
        return ca

    @staticmethod
    def _issues_by_default(ca, stored) -> bool:
        """Whether *ca* is listed, holds no root's key (a root's cross-certificate included) and signs
        any server certificate the root would: inside its validity, out of CA/Browser Forum mode, and
        without name constraints nor a usage other than servers, on it or on an intermediate above
        (found in *stored*, a reader of the CA certificates)."""
        import base64
        from cryptography import x509
        from models import CA
        from services.trust_store.constraints_mixin import _chain_certs_above
        from utils.ca_signing_window import check_issuer_window
        from utils.cert_issuer import same_key_refids
        if ca.issuance_hidden or ca.cabf_mode:
            return False
        try:
            cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
            check_issuer_window(cert)
            if cert.subject != cert.issuer and _limits_server_names(cert):
                return False
        except ValueError:  # IssuerWindowError, or a certificate that cannot be read
            return False
        if any(c.is_root for c in CA.query.filter(CA.refid.in_(same_key_refids(ca)))):
            return False
        return not any(_limits_server_names(c) for c in _chain_certs_above(cert, stored()) if c.subject != c.issuer)

    def _auto_supersede(self, new_order, new_cert_id: int):
        """Revoke previous certificates for the same domains if revoke_on_renewal is enabled."""
        if new_order.device_identifier is not None:
            return  # a device may hold several certificates at once, one per ACME payload
        try:
            from models import SystemConfig, Certificate
            from models.acme_models import AcmeOrder
            
            setting = SystemConfig.query.filter_by(key='acme.revoke_on_renewal').first()
            if not setting or setting.value != 'true':
                return
            
            # Find previous orders with same identifiers and account
            previous_orders = AcmeOrder.query.filter(
                AcmeOrder.account_id == new_order.account_id,
                AcmeOrder.identifiers == new_order.identifiers,
                AcmeOrder.certificate_id.isnot(None),
                AcmeOrder.certificate_id != new_cert_id,
                AcmeOrder.status == 'valid'
            ).all()
            
            if not previous_orders:
                return
            
            from services.cert_service import CertificateService
            from services.cert.issued_lookup import row_revoked
            for prev_order in previous_orders:
                cert = db.session.get(Certificate, prev_order.certificate_id)
                if cert and not row_revoked(cert):  # by its row or by its CA's record
                    try:
                        # The replaced certificate only: its pair partner may be the new one
                        CertificateService.revoke_certificate(
                            cert_id=cert.id,
                            reason='superseded',
                            username='system',
                            revoke_related=False,
                        )
                        logger.info(f"Auto-superseded certificate {cert.id} (replaced by {new_cert_id})")
                    except Exception as e:
                        logger.warning(f"Failed to supersede certificate {cert.id}: {e}")
        except Exception as e:
            logger.warning(f"Auto-supersede check failed: {e}")
    
    @staticmethod
    def _validate_csr_san_types(
        csr, allowed_domains: set, allowed_ips: set
    ) -> Tuple[bool, Optional[str]]:
        """Reject SAN entries the ACME order never authorized.

        ``allowed_domains`` / ``allowed_ips`` are the already-validated,
        normalized order identifiers. Every general name in the CSR's SAN must
        be a DNSName or IPAddress drawn from those sets; any other general-name
        type (rfc822Name, otherName/UPN, URI, dirName, registeredID, ...) is
        rejected outright because no ACME challenge can prove control of it.

        Returns (True, None) when the SAN is acceptable, else (False, reason).
        """
        from cryptography import x509

        from utils.request_names import RequestRejected
        try:
            san_ext = requested_extensions(csr).get_extension_for_oid(
                x509.oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME
            )
        except x509.ExtensionNotFound:
            return True, None
        except RequestRejected as exc:  # an empty SAN, an extension that cannot be read
            return False, str(exc)
        except Exception as exc:
            return False, f"Unable to parse CSR SubjectAlternativeName: {exc}"

        for name in san_ext.value:
            if isinstance(name, x509.DNSName):
                if name.value.lower().rstrip('.') not in allowed_domains:
                    return False, (
                        f"CSR SAN dNSName {name.value!r} is not an authorized "
                        "order identifier"
                    )
            elif isinstance(name, x509.IPAddress):
                if str(name.value) not in allowed_ips:
                    return False, (
                        f"CSR SAN iPAddress {name.value} is not an authorized "
                        "order identifier"
                    )
            else:
                # otherName (incl. UPN), rfc822Name, URI, dirName, ...
                type_name = type(name).__name__
                detail = ''
                if isinstance(name, x509.OtherName):
                    detail = f" (type-id {name.type_id.dotted_string})"
                return False, (
                    f"CSR SAN contains unauthorized general name type "
                    f"{type_name}{detail}; ACME may only certify the DNS and IP "
                    "identifiers validated by the order"
                )

        return True, None

    @staticmethod
    def _validate_csr_subject(
        csr, allowed_domains: set, allowed_ips: set
    ) -> Tuple[bool, Optional[str]]:
        """Reject subject Distinguished-Name identities the order never proved.

        ``_validate_csr_san_types`` guards the SAN extension, but two subject
        attributes leak into the issued certificate independently of it:

        * ``sign_csr`` SYNTHESIZES a SAN from the subject when the CSR carries no
          SAN extension — a DNSName/IPAddress/RFC822Name from the CN, plus an
          rfc822Name for every ``emailAddress`` RDN — so a CSR with no SAN and
          ``emailAddress=ceo@victim.com`` still yields a leaf asserting that
          address, which email-based client-certificate identity mapping
          (mTLS, EAP-TLS, VPN) keys on.
        * The subject is copied VERBATIM onto the leaf, and finalize only ever
          compared the FIRST CN to the order, so a second ``CN=admin.victim.com``
          rode along unvalidated — and because the stored ``subject_cn`` is the
          first CN of the RFC 4514 (reversed) DN, it even became the
          certificate's displayed identity.

        CN and emailAddress are the only two subject attribute types ``sign_csr``
        turns into SAN general names, so the check is scoped to them: every CN
        must be a validated order identifier and no ``emailAddress`` may appear.
        Other DN attributes (O, OU, L, ST, C, ...) are never synthesized into
        SANs and are not treated as validated identities, so they are left
        untouched to avoid breaking legitimate OV-style subjects.

        Returns (True, None) when the subject is acceptable, else (False, reason).
        """
        from cryptography import x509

        subject = csr.subject

        # No ACME challenge proves control of an e-mail address; an emailAddress
        # RDN is synthesized into an rfc822Name SAN on a no-SAN CSR and is copied
        # onto the leaf subject regardless.
        email_attrs = subject.get_attributes_for_oid(
            x509.oid.NameOID.EMAIL_ADDRESS
        )
        if email_attrs:
            return False, (
                f"CSR subject contains an emailAddress attribute "
                f"({str(email_attrs[0].value)!r}); ACME may only certify the DNS "
                "and IP identifiers validated by the order"
            )

        # Every commonName — not just the first — must be a validated order
        # identifier (a DNS name or, for RFC 8738 orders, an IP).
        for attr in subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME):
            cn = str(attr.value)
            cn_norm = cn.lower().rstrip('.')
            if _is_ip_text(cn):
                cn_norm = str(ipaddress.ip_address(cn))
            if (
                cn_norm in allowed_domains
                or cn_norm in allowed_ips
                or cn in allowed_ips
            ):
                continue
            return False, (
                f"CSR subject commonName {cn!r} is not an authorized order "
                "identifier"
            )

        return True, None

    def _extract_ips_from_csr(self, csr) -> List[str]:
        """Extract IP addresses from CSR Subject Alternative Names (RFC 8738)
        
        Args:
            csr: x509.CertificateSigningRequest object
            
        Returns:
            List of IP address strings
        """
        from utils.acme_ip import extract_ip_from_csr_san
        return extract_ip_from_csr_san(csr)
    
    def _extract_domains_from_csr(self, csr) -> List[str]:
        """Extract domain names from CSR
        
        Args:
            csr: x509.CertificateSigningRequest object
            
        Returns:
            List of domain names
        """
        from cryptography import x509
        
        domains = []
        
        # Get CN from subject; an IP in the CN is an IP identifier, judged by
        # _validate_csr_subject (RFC 8738 orders, lego v4 puts it there)
        try:
            cn = csr.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)[0].value
            if not _is_ip_text(cn):
                domains.append(cn)
        except Exception:
            pass
        
        # Get SANs
        try:
            san_ext = csr_extensions(csr).get_extension_for_oid(x509.oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
            for name in san_ext.value:
                if isinstance(name, x509.DNSName):
                    if name.value not in domains:
                        domains.append(name.value)
        except Exception:
            pass
        
        return domains
    
    def _resolve_ca_for_domains(self, domains: list) -> Optional[str]:
        """Resolve which CA should sign for the given domains.

        Resolution order, the first choice found decides:
        1. Local ACME domain mapping (acme_local_domains table)
        2. DNS domain-specific CA (acme_domains.issuing_ca_id)
        3. Global default from acme.issuing_ca_id config
        4. None: nothing chosen, _select_signing_ca takes an issuing CA able to sign, else a root

        Raises IssuingCAUnusable when the chosen CA is gone, offline (with or
        without its key), revoked (itself or an ancestor) or has no private key.
        """
        from api.v2.acme_local_domains import find_local_domain_ca
        from api.v2.acme_domains import find_provider_for_domain
        from models import SystemConfig, CA
        from services.deletion_blockers import _int_or_none

        # Check local ACME domain mapping first
        for domain in domains:
            ca_id = find_local_domain_ca(domain)
            if ca_id:
                return self._chosen_ca_refid(db.session.get(CA, ca_id), f'for the ACME domain {domain}',
                                             'the ACME local domain settings')

        # Check DNS domain-specific CA
        for domain in domains:
            result = find_provider_for_domain(domain)
            if result and result.get('issuing_ca_id'):
                return self._chosen_ca_refid(db.session.get(CA, result['issuing_ca_id']),
                                             f'for the ACME domain {domain}', 'the ACME domain settings')

        # Global default, read as the deletion blocker reads it (refid, else what int() takes)
        cfg = SystemConfig.query.filter_by(key='acme.issuing_ca_id').first()
        value = str(cfg.value or '').strip() if cfg else ''
        if value:
            ca = CA.query.filter_by(refid=value).first()
            number = _int_or_none(value)
            if ca is None and number is not None:
                ca = db.session.get(CA, number)
            return self._chosen_ca_refid(ca, 'in the ACME settings', 'the ACME settings')

        return None

    @staticmethod
    def _chosen_ca_refid(ca, chosen, where) -> str:
        """The refid of a chosen CA that can sign; IssuingCAUnusable otherwise."""
        if ca is None:
            raise IssuingCAUnusable(f'The ACME issuing CA chosen {chosen} no longer exists: '
                                    f'choose another one in {where}')
        # Offline, with or without its key: the remedy is the CA itself, and signing never starts
        if ca.offline:
            raise IssuingCAUnusable(f'The ACME issuing CA chosen {chosen} is offline: bring it '
                                    f'back online, or choose a CA able to sign in {where}')
        refusal = chain_refusal(ca, f'The ACME issuing CA chosen {chosen} is revoked and can no longer sign',
                                f'The ACME issuing CA chosen {chosen}: {hold_refusal(ca)}')
        if refusal:
            raise IssuingCAUnusable(f'{refusal}: choose a CA able to sign in {where}')
        if not ca.has_private_key:
            raise IssuingCAUnusable(f'The ACME issuing CA chosen {chosen} has no private key: '
                                    f'choose a CA able to sign in {where}')
        return ca.refid

    @staticmethod
    def _is_request_failure(exc) -> bool:
        """Whether a signing failure is the request's fault (badCSR, order
        ready) rather than the server's (serverInternal, order invalid)."""
        if exc is None:
            return True
        from services.policy_service import PolicyViolation
        from services.cert.unique_subject import SubjectTaken
        if isinstance(exc, (PolicyViolation, SubjectTaken)):  # SubjectTaken: RFC 8555 §7.4 badCSR
            return True
        from utils.ca_signing_window import IssuerWindowError
        try:
            from services.ca.ca_signing import CAOfflineError
        except Exception:  # pragma: no cover - defensive import
            CAOfflineError = ()
        from utils.custom_extensions import TemplateConfigError
        if isinstance(exc, (IssuerWindowError, CAOfflineError, TemplateConfigError)):
            return False
        # Only messages our own CA/key code emits, never a name or a subject
        # the client chose (a name constraint refusal quoting "hsm.example")
        text = str(exc)
        if any(word in text for word in ('signing key', 'HSM', 'No CA available',
                                         'awaiting its certificate', 'has no private key',
                                         'KEY_ENCRYPTION_KEY', 'CA is offline',
                                         'can no longer sign')):
            return False
        return isinstance(exc, ValueError)

    def _sign_certificate_with_ca(
        self,
        order: AcmeOrder,
        csr_pem: str,
        ca_refid: str = None
    ) -> Tuple[bool, Optional[int], Optional[str]]:
        """Sign CSR with UCM CA
        
        Args:
            order: AcmeOrder object
            csr_pem: PEM-encoded CSR
            ca_refid: CA refid (optional)
            
        Returns:
            Tuple of (success, certificate_id, error_message)
        """
        from models import CA, Certificate
        from cryptography import x509
        import secrets
        import base64
        
        # Get CA (use first available if not specified)
        ca = self._select_signing_ca(ca_refid)
        
        if not ca:
            self._last_signing_exception = RuntimeError("No CA available for signing")
            return False, None, "No CA available for signing"
        
        if not ca.has_private_key:
            self._last_signing_exception = RuntimeError("CA has no private key")
            return False, None, f"CA {ca.refid} has no private key"
        
        if not ca.crt:
            self._last_signing_exception = RuntimeError("CA is awaiting its certificate")
            return False, None, f"CA {ca.refid} is awaiting its certificate"
        
        from services.acme import profiles as acme_profiles
        device = posed = None
        if order.device_identifier is None:
            params = acme_profiles.issuance_params(getattr(order, 'profile', None))
        else:
            params = device_config.issuance_params(order.profile)

        # RFC 8555 §7.4: the order's dates, within the profile and the CA, or no certificate
        not_before = getattr(order, 'not_before', None)
        not_after = getattr(order, 'not_after', None)
        if not_before or not_after:
            from services.acme.requested_validity import RequestedValidityError, window_error
            from utils.ca_signing_window import issuer_window
            try:
                ca_cert = x509.load_pem_x509_certificate(base64.b64decode(ca.crt))
            except Exception:
                ca_cert = None
            refusal = window_error(
                not_before, not_after, params['validity_seconds'],
                ca_window=issuer_window(ca_cert) if ca_cert is not None else None)
            if refusal:
                self._last_signing_exception = RequestedValidityError(refusal)
                return False, None, refusal

        # Extract CN from CSR for better description
        descr = f"ACME Certificate - Order {order.order_id}"
        subject_dns = []
        try:
            from cryptography.hazmat.backends import default_backend
            from cryptography import x509
            csr_bytes = csr_pem.encode() if isinstance(csr_pem, str) else csr_pem
            csr = x509.load_pem_x509_csr(csr_bytes, default_backend())
            # Every CN is an order identifier (_validate_csr_subject): its DNS names are requested
            subject_dns = [a.value for a in csr.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)
                           if not _is_ip_text(a.value)]

            # Try to get CN from subject
            cn = most_specific_common_name(csr.subject)
            
            # If no CN, try first DNS name from SAN
            if not cn:
                try:
                    san_ext = csr_extensions(csr).get_extension_for_oid(x509.oid.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
                    for name in san_ext.value:
                        if isinstance(name, x509.DNSName):
                            cn = name.value
                            break
                except Exception:
                    pass
            
            # Use CN as description if found
            if cn:
                descr = cn
        except Exception as e:
            # Keep default description if extraction fails
            pass
        cert_type, holder = 'server_cert', f'acme:{order.account_id}'
        if order.device_identifier is not None:
            try:
                device, posed = device_orders.claim_for_issuance(order)
            except device_orders.DeviceWithdrawn as e:
                db.session.rollback()
                self._last_signing_exception = e
                return False, None, str(e)
            descr, subject_dns = device.name, []
            cert_type, holder = device_orders.CERT_TYPE, device.subject_holder
        
        # The certificate record with its CSR, stored once signed
        def new_row():
            return Certificate(
                refid=secrets.token_urlsafe(16),
                descr=descr,
                caref=ca.refid,
                csr=base64.b64encode(csr_pem.encode()).decode('utf-8'),
                cert_type=cert_type,
                source='acme',
                created_by='acme'
            )

        # Sign CSR using existing CertificateService
        try:
            from services.cert_service import CertificateService
            
            # Issuance parameters come from the order's selected ACME profile
            # (draft-ietf-acme-profiles); with no profile these are UCM's
            # historical ACME defaults (90 days, sha256, no template). A
            # profile may bind a certificate template whose KU/EKU then
            # govern the leaf (#327 follow-up).
            signed_cert = CertificateService.sign_csr(
                cert_id=None, new_row=new_row,
                caref=ca.refid,
                cert_type=cert_type,
                validity_days=params['validity_days'],
                validity_seconds=params['validity_seconds'],
                # No digest configured: the CA key's
                digest=params['digest'] if params.get('digest_explicit', True) else None,
                digest_explicit=params.get('digest_explicit', True),
                username='acme',
                template_id=params.get('template_id'),
                not_before=not_before,
                not_after=not_after,
                subject_holder=holder, source='acme',
                subject_dns=subject_dns,
                posed_names=posed,
            )
            
            return True, signed_cert.id, None
            
        except Exception as e:
            db.session.rollback()
            self._last_signing_exception = e
            from utils.custom_extensions import TemplateConfigError
            if isinstance(e, TemplateConfigError):
                # The template's name stays in the log, not in the client's error
                logger.error("ACME: order %s not signed: %s", order.order_id, e)
                return False, None, f"Certificate signing failed: {e.public_message}"
            return False, None, f"Certificate signing failed: {str(e)}"
