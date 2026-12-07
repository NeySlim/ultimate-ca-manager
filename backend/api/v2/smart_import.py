"""
Smart Import API - Intelligent certificate/key import endpoint

Endpoints:
- POST /api/v2/import/analyze - Analyze content without importing
- POST /api/v2/import/execute - Execute the import
"""

from flask import Blueprint, request, g
from auth.unified import require_auth, has_permission
from fips_mode import FipsRestricted
from services.smart_import import SmartImporter
from services.smart_import.parser import ImportParts
from services.audit_service import AuditService
from utils.response import success_response, error_response
from utils.certificate_readability import UnreadableCertificate
import logging

logger = logging.getLogger(__name__)

bp = Blueprint('smart_import', __name__)

# The parser runs several full-content regex passes plus per-block crypto
# parsing, so unbounded content is a CPU/memory DoS amplifier even under the
# 50 MB global cap. A real certificate bundle is far smaller; 5 MB matches the
# CSV-upload ceiling and is generous for any legitimate PEM/PKCS12 blob.
MAX_IMPORT_CONTENT_BYTES = 5 * 1024 * 1024
# Each password costs a key derivation per encrypted object
MAX_IMPORT_PASSWORDS = 32
# Files of one import form; each is parsed apart, under the request's one password budget
MAX_IMPORT_PARTS = 1000
MAX_PART_NAME = 255


def _passwords(data):
    """`password` then the `file_passwords` the import form sends per file, tried in turn on each
    encrypted object of every part: a password is not tied to the part of its file."""
    passwords = [data.get('password')]
    per_file = data.get('file_passwords')
    if isinstance(per_file, dict):
        passwords.extend(per_file[k] for k in sorted(per_file, key=str))
    elif isinstance(per_file, list):
        passwords.extend(per_file)
    return [p for p in passwords if isinstance(p, str) and p]


def _content_too_large(content) -> bool:
    """True if content exceeds the smart-import size cap (measured in bytes)."""
    if isinstance(content, ImportParts):
        return sum(len(text.encode('utf-8', errors='ignore')) for _name, text in content) > MAX_IMPORT_CONTENT_BYTES
    if isinstance(content, str):
        return len(content.encode('utf-8', errors='ignore')) > MAX_IMPORT_CONTENT_BYTES
    return len(content) > MAX_IMPORT_CONTENT_BYTES


def _content(data, missing):
    """(content, error response): `content` as one string, or `parts` as an ImportParts of
    (file name or None, text). The import form sends one part per file, so what a file gave
    no object of is named."""
    parts = data.get('parts')
    if parts is None:
        content = data.get('content')
        if not content:
            return None, error_response(missing, 400)
        if not isinstance(content, str):
            return None, error_response('content must be a string', 400)
    else:
        if 'content' in data:
            return None, error_response('Give content or parts, not both', 400)
        if not isinstance(parts, list) or not parts or len(parts) > MAX_IMPORT_PARTS:
            return None, error_response(f'parts must list 1 to {MAX_IMPORT_PARTS} files', 400)
        content = []
        for part in parts:
            name = part.get('name') if isinstance(part, dict) else None
            text = part.get('content') if isinstance(part, dict) else None
            if not isinstance(text, str) or not text or (name is not None and (
                    not isinstance(name, str) or len(name) > MAX_PART_NAME)):
                return None, error_response(
                    f'Each part needs a content and a name of at most {MAX_PART_NAME} characters, or none', 400)
            content.append((name or None, text))
        content = ImportParts(content)
    if _content_too_large(content):
        return None, error_response("Content exceeds maximum import size", 413)
    return content, None


@bp.route('/api/v2/import/analyze', methods=['POST'])
@require_auth(['read:certificates'])
def analyze_import():
    """
    Analyze content for import without actually importing.

    Request body: `content` (one string, PEM/PKCS#12/JKS text or base64), or
    `parts` (not both), a list of `name` (a file name, or null) and `content`
    read one after the other, so an error names the file that gave no object; an optional
    `password` for encrypted content and optional `file_passwords` (an object
    or a list of passwords, each tried in turn on every encrypted object), and
    `include_pem` (true: each certificate and private key object also carries its `pem`).

    Response `data` carries `objects`, `chains`, `matching`, `validation`
    and `summary`. A block or a file that gave no object is an entry of
    `validation.errors`, one of a type the import does not read (a public
    key, EC parameters) one of `validation.warnings`.

    Written as prose, without a PEM header or a JSON example. flasgger
    builds /api/docs/apispec.json by treating a run of three dashes in a
    route docstring as the start of a YAML block, and a PEM header is such
    a run. What followed was not a YAML mapping, and the whole served API
    description answered 500. tests/test_one_api_description.py keeps it
    answering 200.
    """
    data = request.get_json()
    
    if not data:
        return error_response("No data provided", 400)
    
    content, refusal = _content(data, "No content to analyze")
    if refusal:
        return refusal

    password = _passwords(data)
    if len(password) > MAX_IMPORT_PASSWORDS:
        return error_response(f'At most {MAX_IMPORT_PASSWORDS} passwords per import', 400)
    
    try:
        importer = SmartImporter()
        result = importer.analyze(content, password, include_pem=data.get('include_pem') is True)
        
        return success_response(data=result.to_dict())

    except FipsRestricted:
        raise  # the app handler answers 400 with the FIPS problem type
    except UnreadableCertificate as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f'Smart import analysis failed: {e}')
        return error_response('Import analysis failed', 500)


@bp.route('/api/v2/import/execute', methods=['POST'])
@require_auth(['write:certificates'])
def execute_import():
    """
    Execute the smart import.

    Request body: `content` or `parts`, an optional `password` and
    `file_passwords` (as for the analysis), and `options` with
    `import_cas`, `import_certs`, `import_csrs`, `import_keys`, `skip_duplicates`,
    `description_prefix` and `selected_indices` (positions in the analysis
    `objects` list; all of them when absent).

    Response `data` carries the counts (`certificates_imported`,
    `cas_imported`, `keys_matched`, `csrs_imported`), plus `errors`,
    `warnings` (the blocks and files that gave no object come first) and
    `imported_ids`.

    Prose rather than a JSON example, for the reason given on
    `analyze_import` above.
    """
    data = request.get_json()
    
    if not data:
        return error_response("No data provided", 400)
    
    content, refusal = _content(data, "No content to import")
    if refusal:
        return refusal

    password = _passwords(data)
    if len(password) > MAX_IMPORT_PASSWORDS:
        return error_response(f'At most {MAX_IMPORT_PASSWORDS} passwords per import', 400)
    options = data.get('options', {})
    username = g.current_user.username if hasattr(g, 'current_user') else 'system'

    try:
        importer = SmartImporter()
        # Only a CA the import keeps needs write:cas, not one the preview left out
        if (not has_permission('write:cas', g.permissions)
                and importer.imports_cas(content, password, options)):
            return error_response('write:cas permission required to import CAs', 403)

        result = importer.execute(content, password, options, username)
        
        AuditService.log_action(
            action='smart_import',
            resource_type='import',
            resource_name='Smart Import',
            details=f'Smart import by {username}: {result.to_dict().get("summary", "")}',
            success=result.success
        )
        
        return success_response(data=result.to_dict())

    except FipsRestricted:
        raise  # the app handler answers 400 with the FIPS problem type
    except UnreadableCertificate as e:
        return error_response(str(e), 400)
    except Exception as e:
        logger.error(f'Smart import execution failed: {e}')
        return error_response('Import execution failed', 500)


@bp.route('/api/v2/import/formats', methods=['GET'])
@require_auth()
def get_supported_formats():
    """
    Get list of supported import formats.
    """
    return success_response(data={
        "formats": [
            {
                "name": "PEM",
                "extensions": [".pem", ".crt", ".cer", ".key"],
                "description": "Base64 encoded with header/footer markers"
            },
            {
                "name": "DER",
                "extensions": [".der", ".cer"],
                "description": "Binary ASN.1 format"
            },
            {
                "name": "PKCS#12/PFX",
                "extensions": [".p12", ".pfx"],
                "description": "Password-protected bundle (cert + key + chain)"
            },
            {
                "name": "PKCS#7",
                "extensions": [".p7b", ".p7c"],
                "description": "Certificate chain without private key"
            }
        ],
        "object_types": [
            {"type": "certificate", "description": "X.509 Certificate"},
            {"type": "private_key", "description": "RSA, EC, or Ed25519 private key"},
            {"type": "csr", "description": "Certificate Signing Request"},
            {"type": "ca", "description": "Certificate Authority (CA certificate)"}
        ],
        "features": [
            "Automatic format detection",
            "Multi-object parsing (cert + key + chain)",
            "Chain reconstruction",
            "Key-to-certificate matching",
            "Duplicate detection",
            "Validation (signatures, dates, chains)"
        ]
    })
