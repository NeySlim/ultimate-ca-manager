"""create_app gives the root logger one set of its handlers per process, however many
applications the process builds: a test worker builds hundreds, and each line it logged
was written once per application built before (gigabytes of captured output)."""
import logging
import uuid
from logging.handlers import RotatingFileHandler

import pytest

pytestmark = pytest.mark.usefixtures('root_log_as_it_was')


def test_a_line_is_written_once_after_several_applications_were_built(capfd):
    from app import create_app
    for _ in range(3):
        create_app('testing')
    capfd.readouterr()
    marker = f'once-{uuid.uuid4().hex}'
    logging.getLogger('ucm.handlers.probe').warning(marker)
    assert capfd.readouterr().err.count(marker) == 1


def test_a_handler_the_application_did_not_install_is_kept(capfd):
    from app import create_app
    root = logging.getLogger()
    own = logging.NullHandler()
    root.addHandler(own)
    try:
        create_app('testing')
        create_app('testing')
        assert own in root.handlers
    finally:
        root.removeHandler(own)


@pytest.mark.parametrize('name', ['production', 'development'])
def test_a_served_application_keeps_one_open_log_file(monkeypatch, tmp_path, name):
    """Outside the tests the lines go to a file: built again, the application closes the former
    handler and each line is still written once."""
    import app as app_module
    from utils import app_log, ha

    class Stop(Exception):
        pass

    def stop(config=None):
        raise Stop

    # The log is set up before this check: nothing after it (database, tasks) runs here
    monkeypatch.setattr(ha, 'validate_ha_config', stop)
    monkeypatch.setattr(app_log, 'is_docker', lambda: False)
    monkeypatch.setattr(app_log, '_resolved_path', None)
    monkeypatch.setenv('UCM_LOG_FILE', str(tmp_path / 'ucm.log'))
    root, seen = logging.getLogger(), []
    for _ in range(3):
        with pytest.raises(Stop):
            app_module.create_app(name)
        files = [h for h in root.handlers if isinstance(h, RotatingFileHandler)]
        assert [h.baseFilename for h in files] == [str(tmp_path / 'ucm.log')]
        assert not any(former is files[0] or former.stream for former in seen)
        seen += files
    marker = f'once-{uuid.uuid4().hex}'
    logging.getLogger('ucm.handlers.probe').warning(marker)
    assert (tmp_path / 'ucm.log').read_text().count(marker) == 1
