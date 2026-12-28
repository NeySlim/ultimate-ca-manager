"""The body of a message that lists objects: a name, what is said of it and a link to it."""
from html import escape

from .templates import NotificationTemplatesMixin


def _origin():
    """The admin origin, None without a Base URL or FQDN: a request's Host is never a link target."""
    try:
        from utils.public_endpoints import get_admin_canonical_origin
        return get_admin_canonical_origin()
    except Exception:
        return None


def listing_message(title, rows, advice) -> tuple:
    """``(html, text)`` of *rows*, each ``(name, lines, path)``; every value is written as text."""
    origin = _origin()
    said, plain = [], []
    for name, lines, path in rows:
        link = f'{origin}{path}' if origin and path else None
        shown = escape(str(name))
        said.append('<li style="margin:0 0 12px;"><strong>'
                    + (f'<a href="{escape(link)}">{shown}</a>' if link else shown) + '</strong><br>'
                    + '<br>'.join(escape(str(line)) for line in lines) + '</li>')
        plain.append('\n  '.join([f'- {name}', *map(str, lines), *([link] if link else [])]))
    html = f'<ul style="padding-left:18px;">{"".join(said)}</ul><p>{escape(advice)}</p>'
    return NotificationTemplatesMixin._base_template(title, '#ef4444', html), '\n'.join([*plain, '', advice])
