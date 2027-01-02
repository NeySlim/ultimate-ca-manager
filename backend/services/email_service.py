"""
Email Service for sending notifications via SMTP
"""
import base64
import re
import smtplib
import uuid
import ssl
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from typing import List, Optional, Dict
from datetime import datetime
from models import db
from models.email_notification import SMTPConfig, NotificationLog
from utils.cooperative import give_turn
from utils.datetime_utils import utc_now
from services import smtp_oauth

logger = logging.getLogger(__name__)


def _sanitize_header_value(value) -> str:
    """Strip CR/LF to prevent SMTP header injection (subjects may embed cert CNs)."""
    return str(value).replace('\r', ' ').replace('\n', ' ').strip()


def _log_instant(log_clock):
    """The log rows' date: an unreadable caller clock never turns a sent mail into a failure.
    The clock gets the engine, never the caller's session, so a failed read cannot end it."""
    if log_clock is not None:
        try:
            return log_clock(db.engine)
        except Exception as exc:
            logger.warning("Mail log dated on this host's clock: %s", type(exc).__name__)
    return utc_now()


# 57 bytes make one base64 line: whole lines per chunk
ATTACHMENT_CHUNK = 57 * 4096


def _wire(msg, files):
    """*msg* as ``sendmail`` takes it. With files, CRLF bytes, each file encoded in place of its
    marker with a turn between chunks: writing them as one string held the worker."""
    if not files:
        return msg.as_string()
    rest = re.sub(r'(?:\r\n|\n|\r(?!\n))', '\r\n', msg.as_string()).encode('ascii')
    parts = []
    for marker, content in files:
        head, rest = rest.split(marker.encode() + b'\r\n', 1)
        parts.append(head)
        for start in range(0, len(content), ATTACHMENT_CHUNK):
            parts.append(base64.encodebytes(content[start:start + ATTACHMENT_CHUNK]).replace(b'\n', b'\r\n'))
            give_turn()
    parts.append(rest)
    return b''.join(parts)


def _smtp_connect(config: SMTPConfig, timeout: int) -> smtplib.SMTP:
    """Open the SMTP session: implicit TLS (port 465 style) wins over STARTTLS.
    Both check the relay's certificate and name against the system store: the
    password, the OAuth2 token and the reset links go through this channel."""
    if config.smtp_use_ssl:
        return smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=timeout,
                                context=ssl.create_default_context())
    server = smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=timeout)
    if config.smtp_use_tls:
        try:
            server.starttls(context=ssl.create_default_context())
        except Exception:
            server.close()
            raise
    return server


def _smtp_authenticate(server: smtplib.SMTP, config: SMTPConfig) -> None:
    """Authenticate against SMTP using either password or XOAUTH2.

    Raises ``smtplib.SMTPAuthenticationError`` (or ``smtplib.SMTPException``)
    on failure — caller catches and reports.
    """
    if getattr(config, 'smtp_auth', True) is False:
        return  # "No authentication" is stored as smtp_auth off
    if (config.smtp_auth_method or 'password') == 'oauth2':
        if not config.smtp_user:
            raise smtplib.SMTPAuthenticationError(535, b'OAuth2 requires smtp_user (mailbox)')
        access_token = smtp_oauth.get_access_token(config)
        xoauth2 = smtp_oauth.build_xoauth2_string(config.smtp_user, access_token)
        # Outlook/M365 require EHLO before AUTH (smtplib.login() does this
        # automatically; docmd() does NOT). Re-EHLO here to be safe — also
        # needed after STARTTLS so the server advertises AUTH XOAUTH2.
        server.ehlo_or_helo_if_needed()
        code, resp = server.docmd('AUTH', 'XOAUTH2 ' + xoauth2)
        if code != 235:
            # Token may have been revoked by user — drop cache so next
            # attempt mints a fresh one.
            smtp_oauth.invalidate_cache(config.id)
            raise smtplib.SMTPAuthenticationError(code, resp)
    else:
        password = smtp_login_password(config)
        if password:
            server.login(config.smtp_user, password)


def smtp_login_password(config: SMTPConfig) -> Optional[str]:
    """The password _smtp_authenticate logs in with, None without password authentication.
    A password this node cannot open raises SecretUnreadable: the mail is never sent unauthenticated."""
    if getattr(config, 'smtp_auth', True) is False or (config.smtp_auth_method or 'password') == 'oauth2':
        return None
    if not (config.smtp_user and config._smtp_password):
        return None
    from utils.encryption import decrypt_required
    return decrypt_required(config._smtp_password, 'SMTP password')


def unreadable_smtp_secret() -> Optional[str]:
    """Why the enabled SMTP server's saved password cannot be read, or None: a test names it."""
    from utils.encryption import SecretUnreadable
    config = EmailService.get_smtp_config()
    if not config or not config.enabled:
        return None
    try:
        smtp_login_password(config)
    except SecretUnreadable as e:
        return str(e)
    return None


# What send_email answers when there is no enabled SMTP server: callers name that case
SMTP_NOT_CONFIGURED = "SMTP is not configured or disabled"
SMTP_INCOMPLETE = "SMTP configuration incomplete (host, port, from required)"
# Starts the log line of an address the mail server refused while it took the message for others
ADDRESS_REFUSED = "Address refused: "


class SendResult(tuple):
    """``(success, message)`` of a mail; ``refused`` maps each address not served to the reason."""
    def __new__(cls, success, message, refused=None):
        self = super().__new__(cls, (success, message))
        self.refused = dict(refused or {})
        return self


def undelivered(result, recipients) -> dict:
    """``{address: reason}`` of a send_email answer: a failed mail reached none of *recipients*."""
    success, message = result
    return getattr(result, 'refused', None) or ({} if success else {r: str(message) for r in recipients})


def _refusals(answer) -> dict:
    """The addresses smtplib reports refused, ``{address: (code, text)}``, each with its reason."""
    if not isinstance(answer, dict):
        return {}
    said = {}
    for address, reply in answer.items():
        code, text = reply if isinstance(reply, tuple) and len(reply) == 2 else ('', reply)
        text = text.decode('utf-8', 'replace') if isinstance(text, bytes) else str(text)
        said[address] = ADDRESS_REFUSED + ' '.join(f'{code} {text}'.split())
    return said


def _log_send(recipients, refused, *, subject, body_html, log_clock, notification_type, resources):
    """One log row per address and object, sent or failed with its reason; never raises."""
    logged_at = _log_instant(log_clock)
    for recipient in recipients:
        why = refused.get(recipient)
        for resource_type, resource_id, threshold_days in resources:
            db.session.add(NotificationLog(
                type=notification_type, recipient=recipient, subject=subject,
                body_preview=body_html[:500] if body_html else "",
                status='failed' if why else 'sent', error_message=why,
                resource_type=resource_type, resource_id=resource_id,
                threshold_days=threshold_days, sent_at=logged_at))
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.warning(f"Failed to persist EmailLog: {e}", exc_info=True)


class EmailService:
    """Service for sending email notifications"""
    
    @staticmethod
    def get_smtp_config() -> Optional[SMTPConfig]:
        """Get SMTP configuration from database"""
        return SMTPConfig.query.first()
    
    @staticmethod
    def test_connection(config: SMTPConfig = None) -> tuple[bool, str]:
        """
        Test SMTP connection
        Returns: (success: bool, message: str)
        """
        if not config:
            config = EmailService.get_smtp_config()
        
        if not config:
            return False, "SMTP configuration not found"
        
        if not config.enabled:
            return False, "SMTP is disabled"
        
        if config.delivery_state != 'ready':
            return False, SMTP_INCOMPLETE
        
        server = None
        try:
            # Try to connect
            server = _smtp_connect(config, timeout=10)

            # Login if credentials provided
            _smtp_authenticate(server, config)

            return True, "SMTP connection successful"

        except smtplib.SMTPAuthenticationError as e:
            return False, f"SMTP authentication failed: {str(e)}"
        except smtplib.SMTPConnectError as e:
            return False, f"SMTP connection failed: {str(e)}"
        except Exception as e:
            return False, f"SMTP error: {str(e)}"
        finally:
            if server:
                try:
                    server.quit()
                except Exception:
                    pass
    
    @staticmethod
    def _is_valid_address(addr: str) -> bool:
        """Cheap mailbox shape check (#303): something@domain.

        Deliberately loose (no full RFC 5322): the goal is only to skip
        obviously undeliverable values ("tag only" account contacts, typos)
        at SEND time instead of bouncing. Dotless internal SMTP domains and
        address literals remain valid for on-prem deployments.
        """
        if not addr or len(addr) > 320:
            return False
        return re.match(r'^[^@\s]+@[^@\s]+$', addr) is not None

    @staticmethod
    def send_email(
        recipients: List[str],
        subject: str,
        body_html: str,
        body_text: Optional[str] = None,
        notification_type: str = "general",
        resource_type: Optional[str] = None,
        resource_id: Optional[str] = None,
        threshold_days: Optional[int] = None,
        release_session: bool = False,
        attachments: Optional[List[tuple]] = None,
        log_clock=None,
        resources: Optional[List[tuple]] = None,
    ) -> tuple[bool, str]:
        """
        Send email to recipients
        
        Args:
            recipients: List of email addresses
            subject: Email subject
            body_html: HTML body content
            body_text: Plain text body (optional, will be generated from HTML if not provided)
            notification_type: Type of notification for logging
            resource_type: Type of resource (certificate, ca, crl)
            resource_id: ID of resource
            release_session: return the session's connection to the pool before
                the SMTP exchange (callers that own their session only)
            attachments: (filename, bytes, mimetype) tuples
            log_clock: dates the log rows (default this host's utc_now), called with
                db.engine, never the session; a caller whose window is read on another
                clock passes that clock (cluster_utc_now)
            resources: ``(resource_type, resource_id, threshold_days)`` of each object a grouped
                message is about, each logged; default the one named above

        Returns:
            SendResult: (success, message), success when one address at least was served;
            ``refused`` names the others, each logged as a failure of its own
        """
        config = EmailService.get_smtp_config()
        
        if not config or not config.enabled:
            return False, SMTP_NOT_CONFIGURED
        # Without a port smtplib would take its own, 25 or 465
        if config.delivery_state == 'incomplete':
            return False, SMTP_INCOMPLETE

        recipients = [r for r in (_sanitize_header_value(r) for r in recipients) if r]
        if not recipients:
            return False, "No recipients specified"

        # Skip invalid addresses at send time instead of letting them bounce
        # (#303). Input-side entry stays unrestricted on purpose.
        invalid = [r for r in recipients if not EmailService._is_valid_address(r)]
        if invalid:
            logger.info(
                "Skipping %d invalid email recipient(s) for %s notification: %s",
                len(invalid), notification_type, ', '.join(invalid),
            )
            recipients = [r for r in recipients if r not in invalid]
        if not recipients:
            return False, "No valid recipient address"

        subject = _sanitize_header_value(subject)
        if release_session:
            # A caller that owns its session hands the pool connection back
            # for the SMTP exchange; the loaded settings stay readable
            db.session.expunge(config)
            db.session.remove()

        try:
            # Determine content type from config
            content_type = getattr(config, 'smtp_content_type', 'html') or 'html'
            
            if content_type == 'text':
                # Plain text only
                plain = body_text or body_html.replace('<br>', '\n').replace('</p>', '\n')
                import re
                plain = re.sub(r'<[^>]+>', '', plain)
                msg = MIMEText(plain, 'plain', 'utf-8')
            elif content_type == 'both':
                # Multipart: text + HTML
                msg = MIMEMultipart('alternative')
                if body_text:
                    msg.attach(MIMEText(body_text, 'plain', 'utf-8'))
                msg.attach(MIMEText(body_html, 'html', 'utf-8'))
            else:
                # HTML only (default)
                msg = MIMEMultipart('alternative')
                if body_text:
                    msg.attach(MIMEText(body_text, 'plain', 'utf-8'))
                msg.attach(MIMEText(body_html, 'html', 'utf-8'))

            files = []  # (marker, content): encoded a chunk at a time once the message is written
            if attachments:
                body_part, msg = msg, MIMEMultipart('mixed')
                msg.attach(body_part)
                for filename, content, mimetype in attachments:
                    part = MIMEApplication(b'', _subtype=mimetype.split('/', 1)[1])
                    if content:
                        files.append((f'ucm-attachment-{uuid.uuid4().hex}', content))
                        part.set_payload(files[-1][0] + '\n')
                    part.replace_header('Content-Type', mimetype)
                    part.add_header('Content-Disposition', 'attachment',
                                    filename=_sanitize_header_value(filename))
                    msg.attach(part)
            
            msg['Subject'] = subject
            from_name = _sanitize_header_value(config.smtp_from_name) if config.smtp_from_name else ''
            msg['From'] = f"{from_name} <{config.smtp_from}>" if from_name else config.smtp_from
            msg['To'] = ", ".join(recipients)
            msg['Date'] = utc_now().strftime('%a, %d %b %Y %H:%M:%S +0000')
            data = _wire(msg, files)

            # Connect and send
            server = None
            try:
                server = _smtp_connect(config, timeout=30)

                # Login if credentials provided
                _smtp_authenticate(server, config)

                # Send to all recipients; the answer names those the server refused
                refused = _refusals(server.sendmail(config.smtp_from, recipients, data))
            finally:
                if server:
                    try:
                        server.quit()
                    except Exception:
                        pass

            # The mail did go out: a logging failure must not flip the result
            _log_send(recipients, refused, subject=subject, body_html=body_html, log_clock=log_clock,
                      notification_type=notification_type,
                      resources=resources or [(resource_type, resource_id, threshold_days)])

            served = len(recipients) - len(refused)
            message = f"Email sent to {served} recipient(s)"
            if refused:
                message += '; not delivered to ' + ', '.join(f'{r} ({why})' for r, why in refused.items())
                logger.error(f"Email refused for {len(refused)} recipient(s): {subject}: {refused}")
            logger.info(f"Email sent successfully to {served} recipient(s): {subject}")
            return SendResult(True, message, refused)
            
        except Exception as e:
            # Every address refused: each has its own reason, else the relay failed for all
            refused = _refusals(e.recipients) if isinstance(e, smtplib.SMTPRecipientsRefused) else {}
            failed = {r: refused.get(r) or str(e) for r in recipients}
            error_msg = '; '.join(dict.fromkeys(failed.values()))
            logger.error(f"Failed to send email: {error_msg}")

            _log_send(recipients, failed, subject=subject, body_html=body_html, log_clock=log_clock,
                      notification_type=notification_type,
                      resources=resources or [(resource_type, resource_id, threshold_days)])
            return SendResult(False, f"Failed to send email: {error_msg}", failed)
    
    @staticmethod
    def send_test_email(recipient: str) -> tuple[bool, str]:
        """Send a test email"""
        from services.email_templates import render_template, render_text_template
        from models.email_notification import SMTPConfig
        
        smtp = SMTPConfig.query.first()
        custom_template = smtp.email_template if smtp else None
        custom_text_template = smtp.email_text_template if smtp else None
        
        subject = "UCM Test Email"
        content = """
        <p style="font-size:15px;color:#374151;line-height:1.7;margin:0 0 16px;">This is a test email from your UCM instance.</p>
        <p style="font-size:15px;color:#374151;line-height:1.7;margin:0 0 16px;">If you received this email, your SMTP configuration is working correctly! ✅</p>
        <div style="background-color:#f0fdf4;border:1px solid #bbf7d0;border-radius:8px;padding:16px;margin:20px 0;">
            <p style="margin:0;font-size:14px;color:#166534;font-weight:500;">🎉 Your email notifications are ready to use.</p>
        </div>
        """
        
        body_html = render_template(custom_template, "Test Email", "#3b82f6", content)
        body_text = render_text_template(custom_text_template, "Test Email",
            "This is a test email from your UCM instance.\nIf you received this email, your SMTP configuration is working correctly!")
        
        return EmailService.send_email(
            recipients=[recipient],
            subject=subject,
            body_html=body_html,
            body_text=body_text,
            notification_type='test'
        )
