"""Order management mixin for ACME service"""
import secrets
import json
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

from sqlalchemy.orm.attributes import set_committed_value

from models import db
from models.acme_models import AcmeOrder, AcmeAuthorization, AcmeChallenge
from services.acme.devices.identifier import TYPE as PERMANENT_IDENTIFIER
from utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)

# Problem detail written on every pending challenge of an authorization that
# expired unanswered. Distinguishes those rows from a challenge the client
# actually attempted and failed (see api/v2/acme/orders.py, #338).
EXPIRED_AUTHORIZATION_DETAIL = 'Authorization has expired'


class OrderMixin:
    def create_order(
        self,
        account_id: str,
        identifiers: List[Dict[str, str]],
        not_before: Optional[datetime] = None,
        not_after: Optional[datetime] = None,
        replaces: Optional[str] = None,
        profile: Optional[str] = None,
    ) -> AcmeOrder:
        """Create a new certificate order

        Args:
            account_id: ACME account ID
            identifiers: List of identifiers [{"type": "dns", "value": "example.com"}]
            not_before: Requested validity start (optional)
            not_after: Requested validity end (optional)
            replaces: RFC 9773 CertID replaced by this order (optional)
            profile: Selected ACME certificate profile name (optional)

        Returns:
            AcmeOrder object
        """
        order = AcmeOrder(
            account_id=account_id,
            status="pending",
            identifiers=json.dumps(identifiers),
            not_before=not_before,
            not_after=not_after,
            replaces=replaces,
            profile=profile,
            expires=utc_now() + timedelta(days=7)
        )
        
        db.session.add(order)
        db.session.flush()  # Get order.order_id
        
        # Create authorizations for each identifier
        for identifier in identifiers:
            auth = self._create_authorization(
                order_id=order.order_id,
                identifier=identifier,
                account_id=account_id
            )
            order.authorizations.append(auth)
        
        # Check if all authorizations are already valid (reuse case)
        # If so, set order to "ready" immediately
        if order.authorizations and all(a.status == "valid" for a in order.authorizations):
            order.status = "ready"
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"DB commit failed: {e}")
            raise
        
        return order
    
    @staticmethod
    def _normalize_authorization_identifier(
        identifier: Dict[str, str]
    ) -> tuple[Dict[str, str], bool]:
        """Return the RFC 8555 authorization identifier and wildcard flag."""
        value = identifier.get('value', '')
        is_wildcard = (
            identifier.get('type') == 'dns'
            and isinstance(value, str)
            and value.startswith('*.')
        )
        normalized = {
            **identifier,
            'value': value[2:] if is_wildcard else value,
        }
        return normalized, is_wildcard

    def _create_authorization(
        self,
        order_id: str,
        identifier: Dict[str, str],
        account_id: str = None
    ) -> AcmeAuthorization:
        """Create authorization with challenges (checking for reuse)
        
        Args:
            order_id: Parent order ID
            identifier: Identifier dict {"type": "dns", "value": "example.com"}
            account_id: Account ID for authorization reuse lookup
            
        Returns:
            AcmeAuthorization object
        """
        authorization_identifier, is_wildcard = self._normalize_authorization_identifier(
            identifier
        )
        identifier_json = json.dumps(authorization_identifier)

        # A device proves its key anew for each order: the attested key is the only one signed
        attested = identifier.get('type') == PERMANENT_IDENTIFIER

        # Check for existing valid authorization for this account/identifier (Authorization Reuse)
        if account_id and not attested:
            try:
                
                valid_auth = self._reusable_authorization(account_id, identifier, identifier_json, is_wildcard)

                if valid_auth:
                    # Reuse found. One authorization row belongs to one order,
                    # so the reuse is a new object, but the proof of control it
                    # records is the source's: same expiry (reuse never extends
                    # a validation) and the challenge(s) the client actually
                    # completed, dated when they were validated (#338).
                    auth = AcmeAuthorization(
                        order_id=order_id,
                        account_id=account_id,
                        status="valid",
                        identifier=identifier_json,
                        wildcard=is_wildcard,
                        expires=valid_auth.expires
                    )
                    
                    db.session.add(auth)
                    db.session.flush()
                    
                    copied = self._copy_validated_challenges(auth, valid_auth)
                    logger.info(
                        "ACME authorization reuse: %s for order %s carries "
                        "%s from authorization %s",
                        authorization_identifier.get('value'), order_id,
                        ', '.join(
                            f"{c.type} validated {c.validated.isoformat()}Z"
                            if c.validated else c.type for c in copied
                        ) or 'no validated challenge',
                        valid_auth.authorization_id,
                    )
                    
                    return auth
            except Exception as e:
                # Log but continue with new auth
                logger.error(f"Error checking auth reuse: {e}")

        # Check if this identifier is auto-approved (issue #69)
        # Admin-configured domains with auto_approve=True skip challenges:
        # the authorization is created directly in `valid` state and the
        # order will move straight to `ready`. Only applies to dns-typed
        # identifiers and only when UCM issues locally.
        if identifier.get('type') == 'dns':
            domain_value = identifier.get('value', '')
            if self._is_domain_auto_approved(domain_value):
                logger.warning(
                    "ACME auto-approve: skipping challenge validation for "
                    f"{domain_value} (account={account_id}, order={order_id})"
                )
                auth = AcmeAuthorization(
                    order_id=order_id,
                    account_id=account_id,
                    status='valid',
                    identifier=identifier_json,
                    wildcard=is_wildcard,
                    expires=utc_now() + timedelta(days=7),
                )
                # No challenge was performed, so none is listed (RFC 8555
                # §7.1.4) and CAA validationmethods cannot match it (RFC 8657 §4).
                db.session.add(auth)
                db.session.flush()
                try:
                    db.session.commit()
                except Exception as e:
                    db.session.rollback()
                    logger.error(f"DB commit failed: {e}")
                    raise

                # Recorded once the authorization is committed. Written before
                # it, this call decided the outcome for everything the
                # transaction still held, an authorization reused a few lines
                # above included: it commits the session it is given and rolls
                # all of it back when its own entry cannot be written.
                # Guarded: the authorization is already committed, so a
                # raise here would turn work the client owns into a retry.
                try:
                    from services.audit_service import AuditService
                    AuditService.log_action(
                        username='acme',
                        action='acme_auto_approve',
                        resource_type='acme_authorization',
                        resource_id=domain_value,
                        details={
                            'domain': domain_value,
                            'account_id': account_id,
                            'order_id': order_id,
                        },
                        success=True
                    )
                except Exception as audit_err:
                    logger.warning(
                        f"Failed to record auto-approval for {domain_value}: "
                        f"{audit_err}")
                return auth

        # No reuse - create new pending authorization
        auth = AcmeAuthorization(
            order_id=order_id,
            account_id=account_id,
            status="pending",
            identifier=identifier_json,
            wildcard=is_wildcard,
            expires=utc_now() + timedelta(days=7)
        )
        
        db.session.add(auth)
        db.session.flush()  # Get auth.authorization_id
        
        # Create pending challenges
        self._create_challenges(auth, status="pending")
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"DB commit failed: {e}")
            raise
        
        return auth
    
    def create_pre_authorization(
        self,
        account_id: str,
        identifier: Dict[str, str]
    ) -> AcmeAuthorization:
        """Create standalone pre-authorization (RFC 8555 §7.4.1)
        
        Pre-authorizations are created via newAuthz endpoint before
        placing an order. They can be reused when the order is created.
        
        Args:
            account_id: Account ID requesting pre-authorization
            identifier: Identifier dict {"type": "dns", "value": "example.com"}
            
        Returns:
            AcmeAuthorization object
        """
        # Check for existing valid authorization
        authorization_identifier, is_wildcard = self._normalize_authorization_identifier(
            identifier
        )
        identifier_json = json.dumps(authorization_identifier)
        
        existing = self._reusable_authorization(account_id, identifier, identifier_json, is_wildcard)
        if existing:
            return existing
        
        # Create new pending authorization (no order_id)
        # Issue #69: honor auto_approve on admin-configured domains (dns type only)
        domain_value = identifier.get('value', '')
        skip_challenges = (
            identifier.get('type') == 'dns'
            and domain_value
            and self._is_domain_auto_approved(domain_value)
        )
        initial_status = 'valid' if skip_challenges else 'pending'

        auth = AcmeAuthorization(
            order_id=None,
            account_id=account_id,
            status=initial_status,
            identifier=identifier_json,
            wildcard=is_wildcard,
            expires=utc_now() + timedelta(days=7)
        )
        
        db.session.add(auth)
        db.session.flush()
        
        # Auto-approved: no challenge was performed, so none is listed (RFC 8555
        # §7.1.4) and an order reusing it claims no CAA validation method (RFC 8657 §4).
        if not skip_challenges:
            self._create_challenges(auth, status="pending")
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f"DB commit failed: {e}")
            raise

        if skip_challenges:
            # Recorded once the authorization is committed. Written before it,
            # this call decided the outcome: it commits the session it is
            # given and rolls all of it back when its own entry cannot be
            # written, so an audit failure undid the authorization and its
            # challenges, the commit that followed committed nothing, and this
            # returned an object describing an authorization the client would
            # then be sent to and never find.
            from services.audit_service import AuditService
            AuditService.log_action(
                username='acme',
                action='acme_auto_approve',
                resource_type='acme_authorization',
                resource_id=str(auth.id),
                details={
                    'domain': domain_value,
                    'account_id': account_id,
                    'flow': 'pre_authorization',
                },
            )
        
        return auth

    def _reusable_authorization(self, account_id, identifier, identifier_json, is_wildcard):
        """The valid authorization of the account a new order or pre-authorization may rest on (RFC 8555
        §7.1.4, §7.4.1): one a challenge proved, until it expires; else an auto-approved one, only
        while its domain still is. The wildcard flag matches: a base domain's proof is none (§8.4)."""
        held = AcmeAuthorization.query.filter(
            AcmeAuthorization.account_id == account_id,
            AcmeAuthorization.identifier == identifier_json,
            AcmeAuthorization.wildcard == is_wildcard,
            AcmeAuthorization.status == 'valid',
            AcmeAuthorization.expires > utc_now(),
        ).order_by(AcmeAuthorization.expires.desc())
        proven = held.filter(AcmeAuthorization.proven()).first()
        if proven is not None:
            return proven
        if identifier.get('type') == 'dns' and self._is_domain_auto_approved(identifier.get('value', '')):
            return held.first()
        return None

    @staticmethod
    def _is_proven(authorization: AcmeAuthorization) -> bool:
        """Whether a challenge proved *authorization*: a reused copy shares its source's expiry, and its proof."""
        same_proof = AcmeAuthorization.query.filter(
            db.or_(AcmeAuthorization.id == authorization.id,
                   db.and_(AcmeAuthorization.account_id == authorization.account_id,
                           AcmeAuthorization.identifier == authorization.identifier,
                           AcmeAuthorization.wildcard == authorization.wildcard,
                           AcmeAuthorization.expires == authorization.expires)))
        return same_proof.filter(AcmeAuthorization.proven()).first() is not None

    def _auto_approval_withdrawn(self, authorization: AcmeAuthorization) -> bool:
        """Whether a valid authorization rests on an auto-approval its domain no longer has.
        Raises when the domains cannot be read."""
        if authorization.status != 'valid' or authorization.identifier_type != 'dns' or self._is_proven(authorization):
            return False
        return not self._domain_auto_approval(authorization.identifier_value)

    def unproven_names(self, order: AcmeOrder) -> List[str]:
        """The names of *order* granted by auto-approval, no challenge having proved their control."""
        return [f"DNS:{'*.' if a.wildcard else ''}{a.identifier_value}" for a in order.authorizations
                if a.identifier_type == 'dns' and not self._is_proven(a)]

    def withdrawn_auto_approval(self, order: AcmeOrder) -> Optional[str]:
        """Why *order* may not issue: one of its names was auto-approved and no longer is. None otherwise."""
        for authorization in order.authorizations:
            if self._auto_approval_withdrawn(authorization):
                return self._withdrawn_detail(authorization)
        return None

    @staticmethod
    def _withdrawn_detail(authorization) -> str:
        return (f'{authorization.identifier_value} is no longer approved without a challenge: '
                'open a new order and answer one of its challenges')

    def _revoke_withdrawn(self, authorizations) -> bool:
        """Revoke those whose auto-approval was withdrawn; their open order becomes invalid
        (RFC 8555 §7.1.6)."""
        withdrawn = [a for a in authorizations if self._auto_approval_withdrawn(a)]
        for authorization in withdrawn:
            authorization.status = 'revoked'
            order = authorization.order
            if order is not None and order.status in ('pending', 'ready'):
                order.status = 'invalid'
                order.error = self._problem('unauthorized', self._withdrawn_detail(authorization))
        if withdrawn:
            self._commit_state_change('revoke ACME authorization')
        return bool(withdrawn)

    @staticmethod
    def _domain_auto_approval(domain: str) -> bool:
        """Whether the most specific entry covering *domain*, in either table, is auto-approved."""
        from models.acme_models import AcmeDomain, AcmeLocalDomain
        from services.acme import domain_match

        # Either spelling of each level: an entry registered as
        # "*.custom" used to match nothing at all, so its identifiers
        # kept being challenged whatever the operator had ticked (#352).
        entries = (domain_match.find(model, domain) for model in (AcmeLocalDomain, AcmeDomain))
        return any(entry is not None and entry.auto_approve for entry in entries)

    @classmethod
    def _is_domain_auto_approved(cls, domain: str) -> bool:
        """Check whether an identifier should skip ACME challenges (issue #69).

        An identifier is auto-approved when either table matches the domain
        (exact or parent, case-insensitive, either wildcard spelling) AND the
        matching entry has ``auto_approve=True``. The match is the most
        specific one, so a subdomain entry decides for itself rather than
        inheriting a parent's answer.

        - ``AcmeLocalDomain`` — internal ACME issuance
        - ``AcmeDomain`` — DNS-provider-mapped issuance

        Returns False on any error so the default stays "require challenge".
        """
        if not domain:
            return False
        try:
            return cls._domain_auto_approval(domain)
        except Exception as exc:
            logger.error(f"auto_approve lookup failed for {domain}: {exc}")
            return False

    def _copy_validated_challenges(
        self, auth: AcmeAuthorization, source: AcmeAuthorization
    ) -> List[AcmeChallenge]:
        """Carry the validated challenge(s) of a reused authorization over.

        RFC 8555 §7.1.4: on a valid authorization the challenges array lists
        the challenge(s) that were used. A reused authorization therefore
        repeats the source's validated rows, type and ``validated`` timestamp
        included, under fresh challenge URLs. Types the client never performed
        are not listed, and nothing is dated to the reuse (#338). The copy of a
        proof stands without its source, whose order may be deleted.
        """
        proven = self._is_proven(source)
        copied = []
        for challenge in source.challenges:
            if challenge.status != 'valid':
                continue
            created_at = challenge.created_at
            if proven and challenge.validated:
                created_at = min(created_at, challenge.validated - timedelta(microseconds=1))
            copy = AcmeChallenge(
                authorization_id=auth.authorization_id,
                created_at=created_at,
                type=challenge.type,
                status='valid',
                token=challenge.token,
                url=f"{self.base_url}/acme/challenge/{secrets.token_urlsafe(16)}",
                validated=challenge.validated,
            )
            auth.challenges.append(copy)
            copied.append(copy)
        return copied

    def _create_challenges(self, auth: AcmeAuthorization, status: str):
        """Helper to create standard challenges for an authorization.

        RFC 8555 §7.1.3 / §8.4: wildcard identifiers (``*.example.com``)
        MUST NOT be validated via HTTP-01 or TLS-ALPN-01 — only DNS-01.
        Offering the others would let an attacker who controls a single host
        under the apex obtain a wildcard cert covering the entire zone.
        
        RFC 8738: IP identifiers MUST NOT be validated via DNS-01 — only
        HTTP-01 and TLS-ALPN-01.
        """
        # Detect identifier type and wildcard status
        identifier_type = auth.identifier_type
        if identifier_type == PERMANENT_IDENTIFIER:
            # The one challenge that proves a device (draft-ietf-acme-device-attest §5)
            auth.challenges.append(AcmeChallenge(
                authorization_id=auth.authorization_id,
                type="device-attest-01",
                status=status,
                token=secrets.token_urlsafe(32),
                url=f"{self.base_url}/acme/challenge/{secrets.token_urlsafe(16)}",
            ))
            return
        value = auth.identifier_value
        is_wildcard = auth.wildcard is True or (
            isinstance(value, str) and value.startswith('*.')
        )
        is_ip = identifier_type == 'ip'

        # DNS-01 Challenge — DNS identifiers only (RFC 8738 forbids DNS-01 for IPs)
        if not is_ip:
            dns_token = secrets.token_urlsafe(32)
            dns_challenge = AcmeChallenge(
                authorization_id=auth.authorization_id,
                type="dns-01",
                status=status,
                token=dns_token,
                url=f"{self.base_url}/acme/challenge/{secrets.token_urlsafe(16)}",
            )
            auth.challenges.append(dns_challenge)

            # DNS-PERSIST-01 (draft-ietf-acme-dns-persist) — opt-in challenge
            # type authorizing via a persistent _validation-persist TXT record
            # bound to this account. No DNS writes needed at renewal time, so
            # it suits on-prem DNS zones without write APIs.
            if status != 'valid':
                from services.acme import dns_persist
                if dns_persist.is_enabled():
                    persist_challenge = AcmeChallenge(
                        authorization_id=auth.authorization_id,
                        type="dns-persist-01",
                        status=status,
                        token=secrets.token_urlsafe(32),
                        url=f"{self.base_url}/acme/challenge/{secrets.token_urlsafe(16)}",
                    )
                    auth.challenges.append(persist_challenge)

        if is_wildcard:
            # Per RFC 8555 §8.4 — wildcard MUST be DNS-01 only
            # Note: wildcards are only valid for DNS identifiers, not IPs
            return

        # HTTP-01 Challenge (DNS non-wildcard + IP identifiers)
        http_token = secrets.token_urlsafe(32)
        http_challenge = AcmeChallenge(
            authorization_id=auth.authorization_id,
            type="http-01",
            status=status,
            token=http_token,
            url=f"{self.base_url}/acme/challenge/{secrets.token_urlsafe(16)}",
        )
        auth.challenges.append(http_challenge)

        # TLS-ALPN-01 Challenge (RFC 8737/8738) — DNS non-wildcard + IP identifiers
        tls_token = secrets.token_urlsafe(32)
        tls_challenge = AcmeChallenge(
            authorization_id=auth.authorization_id,
            type="tls-alpn-01",
            status=status,
            token=tls_token,
            url=f"{self.base_url}/acme/challenge/{secrets.token_urlsafe(16)}",
        )
        auth.challenges.append(tls_challenge)
    
    @staticmethod
    def _problem_data(error_type: str, detail: str) -> Dict[str, Any]:
        return {
            'type': f'urn:ietf:params:acme:error:{error_type}',
            'detail': detail,
        }

    @classmethod
    def _problem(cls, error_type: str, detail: str) -> str:
        return json.dumps(cls._problem_data(error_type, detail))

    @staticmethod
    def _challenge_problem(challenge: AcmeChallenge) -> Dict[str, Any]:
        try:
            problem = (
                json.loads(challenge.error)
                if isinstance(challenge.error, str)
                else challenge.error
            )
        except (TypeError, ValueError):
            problem = None
        if not isinstance(problem, dict):
            return {
                'type': 'urn:ietf:params:acme:error:malformed',
                'detail': 'Authorization failed',
            }
        return {
            'type': problem.get(
                'type', 'urn:ietf:params:acme:error:malformed'
            ),
            'detail': problem.get('detail', 'Authorization failed'),
        }

    def _set_order_authorization_error(
        self,
        order: AcmeOrder,
        fallback: Dict[str, Any],
    ) -> None:
        """Store a compound problem when multiple authorizations failed."""
        failed_authorizations = order.authorizations.filter_by(
            status='invalid'
        ).order_by(AcmeAuthorization.id).all()
        subproblems = []
        for authorization in failed_authorizations:
            challenge = authorization.challenges.filter_by(
                status='invalid'
            ).order_by(AcmeChallenge.id).first()
            problem = (
                self._challenge_problem(challenge)
                if challenge is not None
                else {
                    'type': 'urn:ietf:params:acme:error:malformed',
                    'detail': 'Authorization failed',
                }
            )
            subproblems.append({
                **problem,
                'identifier': dict(authorization.identifier_obj),
            })

        if len(subproblems) > 1:
            order.error = json.dumps({
                'type': 'urn:ietf:params:acme:error:compound',
                'detail': 'Multiple authorization failures',
                'subproblems': subproblems,
            })
        else:
            order.error = json.dumps(fallback)

    def expire_order_if_needed(self, order: AcmeOrder) -> bool:
        """Lazily invalidate a non-final order that expired, or whose valid authorization
        did or lost its auto-approval (RFC 8555 §7.1.6: the order then becomes invalid)."""
        if order.status not in ('pending', 'ready'):
            return False
        now = utc_now()
        lapsed = [a for a in order.authorizations if a.status == 'valid' and a.expires < now]
        if order.expires >= now and not lapsed:
            return self._revoke_withdrawn(order.authorizations)

        order.status = 'invalid'
        detail = 'Order has expired' if order.expires < now else \
            f'Authorization for {lapsed[0].identifier_value} has expired'
        problem = self._problem_data('malformed', detail)
        order.error = json.dumps(problem)
        for authorization in order.authorizations:
            if authorization.status == 'pending':
                self._expire_authorization(authorization, update_order=False)
        for authorization in lapsed:
            authorization.status = 'expired'
        self._set_order_authorization_error(order, problem)
        self._commit_state_change('expire ACME order')
        return True

    def deactivate_authorization(self, authorization: AcmeAuthorization) -> None:
        """RFC 8555 §7.5.2: the account relinquishes a pending or valid authorization.

        A reused authorization is a copy carrying its source's expiry (#338), so the
        account's other valid copies of the same proof go with it; the open orders
        of every deactivated row become invalid."""
        if authorization.status == 'deactivated':
            return
        rows = [authorization]
        if authorization.status == 'valid' and authorization.account_id:
            rows += AcmeAuthorization.query.filter(
                AcmeAuthorization.id != authorization.id,
                AcmeAuthorization.account_id == authorization.account_id,
                AcmeAuthorization.identifier == authorization.identifier,
                AcmeAuthorization.wildcard == authorization.wildcard,
                AcmeAuthorization.status == 'valid',
                AcmeAuthorization.expires == authorization.expires,
            ).all()
        for row in rows:
            row.status = 'deactivated'
            order = row.order
            if order is not None and order.status in ('pending', 'ready'):
                order.status = 'invalid'
                order.error = self._problem(
                    'unauthorized',
                    f'Authorization for {row.identifier_value} was deactivated')
        self._commit_state_change('deactivate ACME authorization')

    def expire_authorization_if_needed(self, authorization: AcmeAuthorization) -> bool:
        """Lazily invalidate an expired pending authorization; a valid one becomes ``expired``,
        or ``revoked`` once its auto-approval is withdrawn, and takes its open order with it
        (RFC 8555 §7.1.6)."""
        if authorization.status not in ('pending', 'valid'):
            return False
        if authorization.expires >= utc_now():
            return self._revoke_withdrawn([authorization])

        if authorization.status == 'valid':
            authorization.status = 'expired'
            order = authorization.order
            if order is not None and order.status in ('pending', 'ready'):
                order.status = 'invalid'
                order.error = self._problem(
                    'malformed', f'Authorization for {authorization.identifier_value} has expired')
        else:
            self._expire_authorization(authorization, update_order=True)
        self._commit_state_change('expire ACME authorization')
        return True

    def _expire_authorization(
        self,
        authorization: AcmeAuthorization,
        *,
        update_order: bool,
    ) -> None:
        problem = self._problem_data('malformed', EXPIRED_AUTHORIZATION_DETAIL)
        authorization.status = 'invalid'
        for challenge in authorization.challenges:
            if challenge.status in ('pending', 'processing'):
                challenge.status = 'invalid'
                challenge.error = json.dumps(problem)

        order = authorization.order
        if update_order and order:
            if order.status in ('pending', 'ready'):
                order.status = 'invalid'
            if order.status == 'invalid':
                self._set_order_authorization_error(order, problem)

    @staticmethod
    def _commit_state_change(context: str) -> None:
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            logger.error(f'Failed to {context}: {e}')
            raise

    def begin_order_processing(self, order: AcmeOrder) -> bool:
        """Persist the ready-to-processing transition before issuance.

        Returns False when another request took the order first: only the
        one that flips `ready` to `processing` may finalize it."""
        claimed = db.session.query(AcmeOrder).filter(
            AcmeOrder.id == order.id, AcmeOrder.status == 'ready',
        ).update({AcmeOrder.status: 'processing'}, synchronize_session=False)
        if claimed != 1:
            db.session.rollback()
            db.session.refresh(order)
            return False
        order.status = 'processing'
        self._commit_state_change('mark ACME order processing')
        return True

    def reopen_order_after_bad_csr(self, order_id: str) -> None:
        """Put a processing order back to ready after a badCSR refusal (RFC 8555 §7.4) or an
        EAB quota reached before signing (§6.6); any other failure invalidates it."""
        order = AcmeOrder.query.filter_by(order_id=order_id).first()
        if order is None:
            return
        db.session.refresh(order)
        if order.status == 'processing':
            order.status = 'ready'
            self._commit_state_change('reopen ACME order after badCSR')

    def refuse_ready_order(self, order: AcmeOrder, error_type: str, detail: str) -> bool:
        """Make a ready order that no CSR can satisfy invalid (RFC 8555 §7.1.6).
        False when another request took it first."""
        refused = db.session.query(AcmeOrder).filter(
            AcmeOrder.id == order.id, AcmeOrder.status == 'ready',
        ).update({AcmeOrder.status: 'invalid', AcmeOrder.error: self._problem(error_type, detail)},
                 synchronize_session=False)
        if refused != 1:
            db.session.rollback()
            db.session.refresh(order)
            return False
        self._commit_state_change('mark ACME order invalid')
        db.session.refresh(order)
        return True

    def invalidate_processing_order(
        self,
        order_id: str,
        error_type: str,
        detail: str,
    ) -> None:
        """Finish a processing order as invalid with an ACME problem."""
        order = AcmeOrder.query.filter_by(order_id=order_id).first()
        if order is None:
            return
        db.session.refresh(order)
        if order.status == 'processing':
            order.status = 'invalid'
            order.error = self._problem(error_type, detail)
            self._commit_state_change('mark ACME order invalid')

    def get_order(self, order_id: str) -> Optional[AcmeOrder]:
        """Get order by ID.

        IssuanceMixin still validates its input as ``ready``. During the
        synchronous finalize call the persisted RFC state is ``processing``;
        expose ``ready`` only to that internal compatibility check.
        """
        order = AcmeOrder.query.filter_by(order_id=order_id).first()
        if (
            order is not None
            and order.status == 'processing'
            and getattr(self, '_finalizing_order_id', None) == order_id
        ):
            set_committed_value(order, 'status', 'ready')
        return order
    
    def get_challenge(self, challenge_id: str) -> Optional[AcmeChallenge]:
        """Get challenge by ID
        
        Args:
            challenge_id: Challenge identifier
            
        Returns:
            AcmeChallenge or None
        """
        return AcmeChallenge.query.filter_by(challenge_id=challenge_id).first()
