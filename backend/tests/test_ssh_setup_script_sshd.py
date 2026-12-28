"""The SSH trust script run as a server runs it, under a prefix (UCM_SETUP_ROOT) in the test's own folder:
it adds a CA to those sshd trusts, for every user, and leaves the server as it was when sshd refuses.
Against a stand-in for sshd, and against the real one where the host has it."""
import getpass
import json
import os
import shutil
import subprocess
import textwrap
from types import SimpleNamespace

import pytest

from api.v2.ssh.setup_scripts import _generate_setup_script

SSHD = shutil.which('sshd') or ('/usr/sbin/sshd' if os.path.exists('/usr/sbin/sshd') else None)
KEYS = {n: f'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI{c * 43} {n}@ucm' for n, c in (('first', 'A'), ('second', 'B'), ('corp', 'C'))}
MATCH = 'Match User partner\n    PasswordAuthentication no\n'

# sshd -t and -T of a configuration: the first value of a keyword before any Match block, "none" by default
FAKE_SSHD = textwrap.dedent('''\
    #!/bin/sh
    while [ $# -gt 0 ]; do case "$1" in -t|-T) mode=$1 ;; -f) cfg=$2; shift ;; esac; shift; done
    if grep -q '^Nonsense' "$cfg"; then echo "Bad configuration option: Nonsense" >&2; exit 255; fi
    [ "$mode" = -T ] || exit 0
    for k in trustedusercakeys authorizedprincipalsfile hostcertificate; do
        awk -v k="$k" 'tolower($1) == "match" { exit } tolower($1) == k { print k " " $2; f = 1; exit }' "$cfg" | grep . \\
            || { [ "$k" = hostcertificate ] || echo "$k none"; }
    done
''')


class Server:
    """A server's /etc/ssh under *root*; no command of the machine that acts on a service is reachable."""

    def __init__(self, tmp_path, kind):
        self.root, self.bin, self.kind = tmp_path / 'server', tmp_path / 'bin', kind
        self.ssh = self.root / 'etc' / 'ssh'
        self.config, self.keys = self.ssh / 'sshd_config', self.ssh / 'ssh_ca_keys' / 'user_ca.pub'
        self.ssh.mkdir(parents=True)
        self.bin.mkdir()
        self.called = tmp_path / 'called'
        for name in ('systemctl', 'service', 'rc-service'):
            self._tool(name, f'#!/bin/sh\necho "{name} $*" >> "{self.called}"\nexit 1\n')
        self._tool('id', '#!/bin/sh\necho 0\n')
        self.sshd(None)
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(self.ssh / 'ssh_host_ed25519_key')], check=True)
        self.write('')

    def _tool(self, name, body):
        (self.bin / name).write_text(body)
        (self.bin / name).chmod(0o755)

    def sshd(self, before):
        """sshd, preceded by the shell lines *before* ($* holds its arguments)."""
        inner = f'exec {SSHD} "$@"\n' if self.kind == 'real' else FAKE_SSHD.split('\n', 1)[1]
        self._tool('sshd', f'#!/bin/sh\n{before or ""}\n{inner}')

    def write(self, more):
        self.config.write_text(f"Port 2222\nHostKey {self.ssh / 'ssh_host_ed25519_key'}\n{more}")
        self.config.chmod(0o600)

    def run(self, ca, *args, ca_type='user'):
        script = _generate_setup_script(SimpleNamespace(descr=f'{ca} CA', id=1), KEYS.get(ca, ca), ca_type, 'web.test', 'unix')
        # Every path of the script is under the prefix: /etc/ssh of this machine is never in reach
        assert 'ROOT=${UCM_SETUP_ROOT:-}' in script and '="/etc' not in script and ' /etc' not in script.split('set -eu')[1]
        out = subprocess.run(['sh', '-c', script, 'setup', *args], capture_output=True, text=True, timeout=60,
                             env={'PATH': f'{self.bin}:/usr/bin:/bin', 'UCM_SETUP_ROOT': str(self.root), 'HOME': str(self.root)})
        assert not self.called.exists(), self.called.read_text()
        return out

    def value(self, keyword, *spec):
        """What sshd reads: for every user, or for one (*spec*: -C user=…)."""
        out = subprocess.run([str(self.bin / 'sshd'), '-T', '-f', str(self.config), *spec], capture_output=True, text=True)
        return next((line.split(' ', 1)[1] for line in out.stdout.splitlines() if line.startswith(keyword + ' ')), None)

    def files(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.ssh.rglob('*') if p.is_file()}


@pytest.fixture(params=['stand-in', pytest.param('real', marks=pytest.mark.skipif(not SSHD, reason='no sshd here'))])
def server(tmp_path, request):
    return Server(tmp_path, request.param)


def test_the_ca_is_trusted_for_every_user_whatever_ends_the_file(server):
    server.write(MATCH)
    before = server.config.read_text()
    out = server.run('first')
    assert out.returncode == 0, out.stdout + out.stderr
    assert server.value('trustedusercakeys') == str(server.keys)
    assert server.value('authorizedprincipalsfile') == f"{server.ssh / 'auth_principals'}/%u"
    assert server.keys.read_text() == KEYS['first'] + '\n'
    assert server.config.read_text().endswith(before) and server.config.stat().st_mode & 0o777 == 0o600
    assert [p.read_text() for p in server.ssh.glob('sshd_config.bak.*')] == [before]


def test_a_second_ca_joins_the_first_and_a_second_run_changes_nothing(server):
    server.write(MATCH)
    server.run('first')
    config = server.config.read_bytes()
    out = server.run('second')
    assert out.returncode == 0, out.stdout + out.stderr
    assert server.keys.read_text().splitlines() == [KEYS['first'], KEYS['second']] and server.config.read_bytes() == config
    files = server.files()
    assert [server.run(ca).returncode for ca in ('first', 'second')] == [0, 0] and server.files() == files


def test_a_trust_set_by_someone_else_is_joined_not_replaced(server):
    """Its file may lack a final line break; users who log in under their own name go on doing so."""
    corp = server.ssh / 'corp.pub'
    corp.write_text('# ours\n' + KEYS['corp'])
    server.write(f'TrustedUserCAKeys {corp}\n{MATCH}')
    config = server.config.read_bytes()
    assert server.run('first').returncode == 0
    assert corp.read_text().splitlines() == ['# ours', KEYS['corp'], KEYS['first']]
    assert server.config.read_bytes() == config and not server.keys.exists()
    assert server.value('authorizedprincipalsfile') == 'none'


def test_a_server_set_up_by_the_former_script_is_repaired(server):
    """Its lines were in the Match block that ended the file."""
    server.keys.parent.mkdir()
    server.keys.write_text(KEYS['first'] + '\n')
    server.write(f"{MATCH}\nTrustedUserCAKeys {server.keys}\nAuthorizedPrincipalsFile {server.ssh / 'auth_principals'}/%u\n")
    assert server.value('trustedusercakeys') == 'none'
    assert server.run('second').returncode == 0
    assert server.value('trustedusercakeys') == str(server.keys)
    assert server.keys.read_text().splitlines() == [KEYS['first'], KEYS['second']]


REFUSED = 'if grep -q "{what}" "{path}" 2>/dev/null; then case "$*" in *{mode}*) {answer} ;; esac; fi'


@pytest.mark.parametrize('mode, answer', [('-t', 'echo "sshd says no" >&2; exit 255'), ('-T', 'echo "trustedusercakeys none"; exit 0')])
@pytest.mark.parametrize('trusted', [False, True])
def test_a_refusal_puts_every_file_back_and_fails(server, mode, answer, trusted):
    server.write(MATCH)
    if trusted:
        assert server.run('first').returncode == 0
    before = server.files()
    ca, what, path = ('second', 'second@ucm', server.keys) if trusted else ('first', '^TrustedUserCAKeys', server.config)
    server.sshd(REFUSED.format(what=what, path=path, mode=mode, answer=answer))
    out = server.run(ca)
    assert out.returncode == 1 and 'the previous files are back' in out.stderr and 'Setup complete' not in out.stdout
    assert mode == '-T' or 'sshd says no' in out.stderr
    after = {k: v for k, v in server.files().items() if '.bak.' not in k or k in before}
    assert after == before


def test_a_configuration_sshd_already_refuses_is_left_alone(server):
    server.write('Nonsense yes\n')
    before = server.files()
    out = server.run('first')
    assert out.returncode == 1 and 'nothing was changed' in out.stderr and server.files() == before


def test_a_dry_run_changes_nothing_and_says_what_would(server):
    server.write(MATCH)
    before = server.files()
    out = server.run('first', '--dry-run')
    assert out.returncode == 0 and server.files() == before
    assert f'TrustedUserCAKeys {server.keys}' in out.stdout and 'Would add the CA key' in out.stdout


def test_a_linked_configuration_stays_a_link(server):
    real = server.root / 'managed_sshd_config'
    server.config.rename(real)
    server.config.symlink_to(real)
    assert server.run('first').returncode == 0
    assert server.config.is_symlink() and server.value('trustedusercakeys') == str(server.keys)


def test_the_host_script_sets_the_certificate_outside_a_match_block(server):
    server.write(MATCH)
    for ca in ('first', 'second'):
        out = server.run(ca, ca_type='host')
        assert out.returncode == 0, out.stdout + out.stderr
    assert server.value('hostcertificate') == str(server.ssh / 'ssh_host_ed25519_key-cert.pub')
    assert (server.ssh / 'ssh_ca_keys' / 'host_ca.pub').read_text().splitlines() == [KEYS['first'], KEYS['second']]


def test_the_command_the_host_script_shows_runs_once_pasted(server):
    """Its line breaks are those of a shell: one curl, with every header and the body."""
    shown = [line.split('[INFO]', 1)[1].split('  ', 1)[1] for line in server.run('first', ca_type='host').stdout.splitlines()
             if '[INFO]' in line]
    start = next(i for i, line in enumerate(shown) if 'curl ' in line)
    end = next(i for i, line in enumerate(shown) if i >= start and ' -d ' in line)
    pasted = '\n'.join(shown[start:end + 1]).replace('\x1b[0m', '')
    for blank, value in (('<ucm-server>', 'ucm.test'), ('<api-key>', 'k'), (f"<contents of {server.ssh}/ssh_host_ed25519_key.pub>", 'pub')):
        pasted = pasted.replace(blank, value)
    out = subprocess.run(['sh', '-ec', 'curl() { printf "%s\\n" "$@"; }\n' + pasted], capture_output=True, text=True)
    assert (out.returncode, out.stderr) == (0, ''), pasted
    args = out.stdout.splitlines()
    assert 'https://ucm.test/api/v2/ssh/certificates' in args and args.count('-H') == 2
    assert json.loads(args[args.index('-d') + 1])['public_key'] == 'pub'


@pytest.mark.skipif(not (os.getenv('UCM_TEST_SSHD') and SSHD and shutil.which('ssh')), reason='needs UCM_TEST_SSHD=1, sshd and ssh')
def test_users_of_both_authorities_log_in(tmp_path):
    from tests.test_ssh_agent_sshd import RealSshd, _login
    server = Server(tmp_path, 'real')
    sshd = RealSshd(SimpleNamespace(ssh=server.ssh), tmp_path, extra=MATCH)

    def keygen(*args):
        subprocess.run(['ssh-keygen', '-q', *map(str, args)], check=True)
    for ca in ('one', 'two'):
        keygen('-t', 'ed25519', '-N', '', '-C', ca, '-f', tmp_path / f'ca_{ca}')
        keygen('-t', 'ed25519', '-N', '', '-f', tmp_path / f'user_{ca}')
        keygen('-s', tmp_path / f'ca_{ca}', '-I', ca, '-n', 'admins', tmp_path / f'user_{ca}.pub')
        out = server.run((tmp_path / f'ca_{ca}.pub').read_text())
        assert out.returncode == 0, out.stdout + out.stderr
    (server.ssh / 'auth_principals' / getpass.getuser()).write_text('admins\n')
    sshd.start()
    try:
        for ca in ('one', 'two'):
            assert _login(sshd.port, tmp_path / f'user_{ca}', tmp_path / f'user_{ca}-cert.pub').returncode == 0, sshd.log.read_text()
    finally:
        sshd.stop()
