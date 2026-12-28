"""`contracts/setting_bounds.json` is what the settings registry checks; the settings pages are held
to it by `frontend/src/pages/settings/__tests__/settingBounds.contract.test.js`."""
import json
import os

import pytest

from services.settings_registry import SETTINGS

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(_REPO, 'contracts', 'setting_bounds.json')) as _fh:
    BOUNDS = json.load(_fh)['settings']


@pytest.mark.parametrize('key', sorted(BOUNDS))
def test_the_registry_holds_the_shared_bounds(key):
    bounds, setting = BOUNDS[key], SETTINGS[key]
    written = setting.written_as()
    assert written.fits(bounds['min']) and not written.fits(-1)
    if 'max' in bounds:
        assert written.fits(bounds['max']) and not written.fits(bounds['max'] + 1)
    assert written.fits(0) is (bounds['min'] == 0 or bounds.get('zero', False))
    for value in (bounds['min'], bounds.get('max', bounds['min'])):
        assert setting.read(str(value)) == value
    if bounds['min'] > 1:
        assert not written.fits(bounds['min'] - 1)
