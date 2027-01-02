"""
Report API - UCM
Endpoints for generating and scheduling reports.
"""
from flask import Blueprint, request, Response
from auth import ca_scope
from auth.unified import require_auth
from utils.export_slices import RestoredWhileRead
from utils.json_body import optional_json_object
from utils.request_fields import BOOL, CHECKED, OBJECT, Body
from utils.response import success_response, error_response, test_passed_response, test_verdict_response
from utils.db_transaction import safe_commit
from utils.sanitize import content_disposition
from services.report_service import (
    ReportService, is_pdf_report, report_formats, schedulable_reports, send_report, sent_format)
from models import db, SystemConfig
import json
import re
import logging

logger = logging.getLogger(__name__)

EMAIL_RE = re.compile(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$')
TIME_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')

bp = Blueprint('reports_pro', __name__)


DEFAULT_SCHEDULE = {
    'enabled': False,
    'frequency': 'weekly',
    'time': '08:00',
    'day_of_week': 1,  # Monday
    'day_of_month': 1,
    'recipients': [],
    'format': 'csv',
}


CERTIFICATES_REQUIRED = 'This report lists certificates: it also requires the read:certificates permission'


def _scope_where():
    """``(where, ca_where)``: the conditions keeping a report to what the caller reads (#464)."""
    where = () if ca_scope.scope_of('read:certificates') is ca_scope.ALL else (
        ca_scope.certificate_filter('read:certificates'),)
    ca_where = () if ca_scope.scope_of('read:cas') is ca_scope.ALL else (ca_scope.ca_filter('read:cas'),)
    return where, ca_where


def _certificates_refused(report_type=None):
    """403 when a report of certificates is asked without read:certificates on any CA, else None."""
    if report_type is not None and report_type not in ReportService.CERTIFICATE_REPORTS:
        return None
    if ca_scope.scope_of('read:certificates'):
        return None
    return error_response(CERTIFICATES_REQUIRED, 403)


@bp.route('/api/v2/reports/types', methods=['GET'])
@require_auth(['read:audit'])
def list_report_types():
    """List available report types"""
    return success_response(data=ReportService.REPORT_TYPES)


@bp.route('/api/v2/reports/generate', methods=['POST'])
@require_auth(['read:audit', 'export:audit'], ca_scoped=True)
def generate_report():
    """Generate a report on-demand"""
    data = request.get_json() or {}
    
    report_type = data.get('report_type')
    if not report_type:
        return error_response("report_type is required", 400)
    
    if report_type not in ReportService.REPORT_TYPES:
        return error_response("Unknown report type", 400)
    refused = _certificates_refused(report_type)
    if refused:
        return refused
    
    params = data.get('params', {})
    if params and not isinstance(params, dict):
        return error_response('Params must be an object', 400)
    if isinstance(params, dict) and len(params) > 50:
        return error_response('Too many parameters (max 50)', 400)
    
    try:
        where, ca_where = _scope_where()
        report = ReportService.generate_report(report_type, params, where=where, ca_where=ca_where)
        return success_response(data=report)
    except RestoredWhileRead:
        raise
    except Exception as e:
        logger.error(f'Report generation failed: {e}')
        return error_response("Report generation failed", 500)


@bp.route('/api/v2/reports/download/<report_type>', methods=['GET'])
@require_auth(['read:audit', 'export:audit'], ca_scoped=True)
def download_report(report_type):
    """Download a report as CSV"""
    if report_type not in ReportService.REPORT_TYPES:
        return error_response("Unknown report type", 400)
    refused = _certificates_refused(report_type)
    if refused:
        return refused
    
    format_val = request.args.get('format', 'csv')
    if format_val not in ('csv', 'json'):
        return error_response("Format must be 'csv' or 'json'", 400)
    
    try:
        days = int(request.args.get('days', 30))
        if not (1 <= days <= 3650):
            return error_response("days must be between 1 and 3650", 400)
    except (ValueError, TypeError):
        return error_response("days must be a valid integer", 400)
    
    params = {'format': format_val, 'days': days}
    
    try:
        where, ca_where = _scope_where()
        report = ReportService.generate_report(report_type, params, where=where, ca_where=ca_where)
        
        if params['format'] == 'csv':
            return Response(
                report['content'],
                mimetype='text/csv',
                headers={
                    'Content-Disposition': content_disposition(report_type, '.csv', prefix='ucm-report-')
                }
            )
        else:
            return Response(
                report['content'],
                mimetype='application/json',
                headers={
                    'Content-Disposition': content_disposition(report_type, '.json', prefix='ucm-report-')
                }
            )
    except RestoredWhileRead:
        raise
    except Exception as e:
        logger.error(f'Report download generation failed: {e}')
        return error_response("Report generation failed", 500)


@bp.route('/api/v2/reports/executive-pdf', methods=['GET'])
@require_auth(['read:audit', 'export:audit'], ca_scoped=True)
def download_executive_pdf():
    """Generate and download executive PDF report with charts."""
    refused = _certificates_refused()
    if refused:
        return refused
    try:
        from services.pdf_report_service import PDFReportService
        where, ca_where = _scope_where()
        pdf_bytes = PDFReportService.generate_executive_report(where=where, ca_where=ca_where)
        return Response(
            pdf_bytes,
            mimetype='application/pdf',
            headers={
                'Content-Disposition': f'attachment; filename=ucm-executive-report.pdf'
            }
        )
    except RestoredWhileRead:
        raise
    except ImportError as e:
        logger.error(f'PDF dependencies missing: {e}')
        return error_response("PDF generation is not available", 500)
    except Exception as e:
        logger.error(f'Executive PDF generation failed: {e}', exc_info=True)
        return error_response("Failed to generate executive report", 500)


@bp.route('/api/v2/reports/pdf/templates', methods=['GET'])
@require_auth(['read:audit'])
def get_pdf_templates():
    """Get available PDF report templates and sections."""
    from services.reporting.templates import ALL_SECTIONS, TEMPLATES
    return success_response(data={
        'templates': TEMPLATES,
        'sections': ALL_SECTIONS,
    })


@bp.route('/api/v2/reports/pdf/generate', methods=['POST'])
@require_auth(['read:audit', 'export:audit'], ca_scoped=True)
def generate_custom_pdf():
    """Generate a custom PDF report with selected sections."""
    refused = _certificates_refused()
    if refused:
        return refused
    try:
        from services.pdf_report_service import PDFReportService

        data, refused = optional_json_object()
        if refused:
            return refused
        template = data.get('template')
        sections = data.get('sections')

        # If template is specified, use its sections
        if template and template in PDFReportService.TEMPLATES:
            sections = PDFReportService.TEMPLATES[template]['sections']
        elif sections:
            # Validate sections
            valid = set(PDFReportService.ALL_SECTIONS)
            sections = [s for s in sections if s in valid]
            if not sections:
                return error_response("No valid sections specified", 400)
        else:
            # Default to all sections
            sections = None

        where, ca_where = _scope_where()
        pdf_bytes = PDFReportService.generate_executive_report(sections=sections, where=where, ca_where=ca_where)
        filename = f'ucm-report-{template or "custom"}-{__import__("datetime").date.today().isoformat()}.pdf'
        return Response(
            pdf_bytes,
            mimetype='application/pdf',
            headers={
                'Content-Disposition': content_disposition(filename)
            }
        )
    except RestoredWhileRead:
        raise
    except ImportError as e:
        logger.error(f'PDF dependencies missing: {e}')
        return error_response("PDF generation is not available", 500)
    except Exception as e:
        logger.error(f'PDF generation failed: {e}', exc_info=True)
        return error_response("Failed to generate PDF report", 500)


@bp.route('/api/v2/reports/schedule', methods=['GET'])
@require_auth(['read:audit'])
def get_schedule_settings():
    """Get report schedule settings for all report types"""
    schedules = {}
    keys = schedulable_reports()
    stored = _get_configs([f'report_schedule_{k}' for k in keys])
    for report_key in keys:
        try:
            sched = json.loads(stored.get(f'report_schedule_{report_key}') or 'null')
        except ValueError:
            sched = None
        if not isinstance(sched, dict):
            sched = dict(DEFAULT_SCHEDULE)
            if is_pdf_report(report_key):
                sched['frequency'] = 'monthly'
        # A row saved with a format its report cannot take shows the one that is sent
        schedules[report_key] = {**sched, 'format': sent_format(report_key, sched.get('format'))}
    
    return success_response(data=schedules)


_SCHEDULE_BODY = Body({'enabled': BOOL, **{key: CHECKED for key in (
    'frequency', 'time', 'day_of_week', 'day_of_month', 'recipients', 'format')}})


@bp.route('/api/v2/reports/schedule', methods=['PUT'])
@require_auth(['write:settings'])
def update_schedule_settings():
    """Update report schedule settings"""
    data, refused = optional_json_object()
    if refused:
        return refused
    
    refused = Body({key: OBJECT for key in schedulable_reports()}).refuse(data)
    if refused:
        return refused
    accepted = {}  # written once every entry has been checked
    for report_key in schedulable_reports():
        if report_key in data:
            sched = data[report_key]
            refused = _SCHEDULE_BODY.refuse(sched, prefix=f'{report_key}.')
            if refused:
                return refused
            # Validate frequency
            freq = sched.get('frequency', 'weekly')
            if freq not in ('daily', 'weekly', 'monthly'):
                return error_response(f"Invalid frequency for {report_key}", 400)
            
            # Validate time format
            time_val = sched.get('time', '08:00')
            if not TIME_RE.match(str(time_val)):
                return error_response(f"Invalid time format for {report_key}: use HH:MM", 400)
            
            # Validate day_of_week / day_of_month
            try:
                dow = int(sched.get('day_of_week', 1))
                dom = int(sched.get('day_of_month', 1))
            except (ValueError, TypeError):
                return error_response(f"Invalid day value for {report_key}", 400)
            if not (0 <= dow <= 6):
                return error_response(f"day_of_week must be 0-6 for {report_key}", 400)
            if not (1 <= dom <= 28):
                return error_response(f"day_of_month must be 1-28 for {report_key}", 400)
            
            # Validate recipients
            recipients = sched.get('recipients', [])
            if not isinstance(recipients, list) or len(recipients) > 50:
                return error_response(f"recipients must be a list (max 50) for {report_key}", 400)
            for email in recipients:
                if not isinstance(email, str) or not EMAIL_RE.match(email):
                    return error_response(f"Invalid email in recipients for {report_key}", 400)
            
            fmt = sched.get('format')
            refused = _format_refused(report_key, fmt)
            if refused:
                return refused
            
            accepted[report_key] = {
                'enabled': sched.get('enabled', False),
                'frequency': freq,
                'time': time_val,
                'day_of_week': dow,
                'day_of_month': dom,
                'recipients': recipients,
                'format': sent_format(report_key, fmt),
            }
    
    for report_key, config_val in accepted.items():
        _set_config(f'report_schedule_{report_key}', json.dumps(config_val))
    
    ok, _err = safe_commit(logger, "Failed to save report schedule settings")
    if not ok:
        return _err
    return get_schedule_settings()


@bp.route('/api/v2/reports/send-test', methods=['POST'])
@require_auth(['write:settings'])
def send_test_report():
    """Send a test report to verify email configuration"""
    data, refused = optional_json_object()
    if refused:
        return refused
    
    report_type = data.get('report_type', 'expiring_certificates')
    if report_type not in schedulable_reports():
        return error_response("Invalid report type", 400)
    
    recipient = data.get('recipient')
    recipient = recipient.strip() if isinstance(recipient, str) else ''
    if not recipient or not EMAIL_RE.match(recipient):
        return error_response("A valid recipient email is required", 400)

    # The test sends what the schedule would: its saved format unless one is given.
    fmt = data.get('format')
    refused = _format_refused(report_type, fmt)
    if refused:
        return refused
    if fmt is None:
        try:
            fmt = json.loads(_get_config(f'report_schedule_{report_type}', '') or '{}').get('format')
        except (json.JSONDecodeError, ValueError, AttributeError):
            fmt = None
    fmt = sent_format(report_type, fmt)

    from services.email_service import unreadable_smtp_secret
    unreadable = unreadable_smtp_secret()
    if unreadable:
        return test_verdict_response(unreadable, reason='secret_unreadable')

    try:
        if not send_report(report_type, [recipient], fmt):
            from services.email_service import EmailService, SMTP_NOT_CONFIGURED
            smtp = EmailService.get_smtp_config()
            if not smtp or not smtp.enabled:
                return test_verdict_response(SMTP_NOT_CONFIGURED, reason='not_configured')
            return test_verdict_response("Failed to send test report")
        return test_passed_response("Test report sent successfully")
    except RestoredWhileRead:
        raise
    except Exception as e:
        logger.error(f'Failed to send test report: {e}')
        return error_response("Failed to send test report", 500)


def _format_refused(report_key: str, fmt):
    """400 for a format this report cannot be sent in, else None; None (left out) takes the default."""
    allowed = report_formats(report_key)
    if fmt is None or fmt in allowed:
        return None
    return error_response(f"Invalid format for {report_key}: use {' or '.join(allowed)}", 400,
                          details={'allowed_formats': list(allowed)})


def _get_config(key: str, default: str = '') -> str:
    """Get config value from database"""
    config = SystemConfig.query.filter_by(key=key).first()
    return config.value if config else default


def _get_configs(keys) -> dict:
    """{key: value} of the stored keys, in one query."""
    return {r.key: r.value for r in SystemConfig.query.filter(SystemConfig.key.in_(list(keys))).all()}


def _set_config(key: str, value: str):
    """Set config value in database"""
    config = SystemConfig.query.filter_by(key=key).first()
    if config:
        config.value = value
    else:
        config = SystemConfig(key=key, value=value)
        db.session.add(config)
