"""
Settings - the instance's default theme (#485), read before sign-in.

The sign-in page and every account that chose no theme of its own take it;
the two values are written through PATCH /api/v2/settings/general.
"""
from services.settings_registry import effective
from utils.response import success_response

from . import bp


def instance_theme():
    """The default family and mode, each one of the interface's own."""
    return {
        'theme_family': effective('instance_theme_family'),
        'theme_mode': effective('instance_theme_mode'),
    }


@bp.route('/api/v2/instance-theme', methods=['GET'])
def get_instance_theme():
    """Public: these two values only, nothing else of the configuration."""
    return success_response(data=instance_theme())
