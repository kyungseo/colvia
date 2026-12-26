"""Build the narrow MXC request and independently project its effective policy."""
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
from pathlib import PureWindowsPath
import os
import socket
import ssl

from ..codec import RecordError, require
from ..execution.guards import wire_bytes
from ..storage.windows import local_path
from .claude_extensions import windows_feature_environment
from .windows_codex_mxc_check import _BASE_UI, _LIFECYCLE, _UI
from .windows_job import command_line

ERROR = 'scoped-git-claude-mxc-policy-unproven'
_NETWORK = 'scoped-git-claude-mxc-network-unproven'
_HOST = 'api.anthropic.com'
# Admission filter for Anthropic's public inbound ranges. Never grant a range.
_INBOUND = (IPv4Network('160.79.104.0/23'), IPv4Network('153.61.224.0/22'))
_SECONDS = {'auth': 45, 'sdk': 1800}


def _addresses():
    """Verify the peer at the actual IPv4 address, with no HTTP or login data."""
    # Do not allow a host override to inject trust roots or open a key log.
    require(not any(key in os.environ for key in ('SSL_CERT_FILE', 'SSL_CERT_DIR', 'SSLKEYLOGFILE')),
            'scoped-git-claude-mxc-tls-environment')
    try:
        records = socket.getaddrinfo(_HOST, 443, socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        peers = sorted({IPv4Address(row[4][0]) for row in records})
        require(0 < len(peers) <= 4 and all(ip.is_global and any(ip in net for net in _INBOUND)
                                           for ip in peers), _NETWORK)
        context = ssl.create_default_context()
        for peer in peers:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as stream:
                stream.settimeout(5)
                stream.connect((str(peer), 443))
                with context.wrap_socket(stream, server_hostname=_HOST) as tls:
                    require(tls.getpeername()[:2] == (str(peer), 443) and tls.getpeercert(), _NETWORK)
        return tuple(map(str, peers))
    except (OSError, ValueError, IndexError, TypeError):
        raise RecordError(_NETWORK) from None


def _path(value):
    raw = local_path(value)
    path = PureWindowsPath(raw)
    require(len(path.parts) > 1 and str(path) == raw and all(ord(c) >= 32 for c in raw), ERROR)
    return path


def _overlap(left, right):
    return left.is_relative_to(right) or right.is_relative_to(left)


def layout(directory, profile, denied, tools):
    directory, profile = _path(directory), _path(profile)
    agent, mxc = (_path(tools[name]['path']) for name in ('agent', 'mxc'))
    require(profile.name == 'claude-home' and agent.name.lower() == 'claude.exe'
            and mxc.name.lower() == 'wxc-exec.exe', ERROR)
    paths = (directory, profile, agent, mxc)
    require(all(not _overlap(a, b) for i, a in enumerate(paths) for b in paths[i+1:]), ERROR)
    require(type(denied) in (tuple, list) and 2 <= len(denied) <= 32, ERROR)
    blocked = tuple(dict.fromkeys(_path(p) for p in denied))
    require(len(blocked) >= 2 and all(not _overlap(p, q) for p in paths for q in blocked), ERROR)
    return directory, profile, agent, blocked


def system_environment(system, architecture):
    system = _path(system)
    require(architecture in ('x64', 'arm64'), ERROR)
    return {'SystemRoot': str(system), 'WINDIR': str(system),
            'COMSPEC': str(system / 'System32' / 'cmd.exe'), 'PATH': str(system / 'System32'),
            'PATHEXT': '.COM;.EXE;.BAT;.CMD',
            'PROCESSOR_ARCHITECTURE': 'AMD64' if architecture == 'x64' else 'ARM64'}


def request(kind, paths, argv, system):
    directory, profile, agent, blocked = paths
    executable, line = command_line(argv)
    require(executable == str(agent) and kind in _SECONDS, ERROR)
    work, scratch = directory / 'work', directory / 'scratch'
    env = windows_feature_environment(system)
    env.update({name: str(scratch) for name in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA',
                                                'TEMP', 'TMP', 'CLAUDE_CODE_TMPDIR')})
    env.update(CLAUDE_CONFIG_DIR=str(profile), CLAUDE_CODE_DISABLE_CLAUDE_MDS='1',
               CLAUDE_CODE_DISABLE_FILE_MENTIONS='1', CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS='1',
               ENABLE_CLAUDEAI_MCP_SERVERS='false')
    # The native mechanism enforces address and port, not a hostname filter.
    allow = [{'to': [{'cidr': peer + '/32'}], 'ports': [{'protocol': 'tcp', 'port': 443}]}
             for peer in _addresses()]
    return {
        'version': '1.0.0', 'containment': 'processcontainer', 'lifecycle': _LIFECYCLE,
        'network': {'egress': {'default': 'deny', 'allow': allow},
                    'ingress': {'default': 'deny', 'hostLoopback': 'deny'}},
        'ui': _UI, 'processContainer': {'ui': _BASE_UI},
        'process': {'cwd': str(work), 'timeout': _SECONDS[kind] * 1000, 'commandLine': line,
                    'env': [f'{k}={v}' for k, v in env.items()]},
        'filesystem': {'readonlyPaths': [str(work), str(agent)],
                       'readwritePaths': [str(scratch), str(profile)],
                       'deniedPaths': list(map(str, blocked))},
    }


def effective_sha256(config):
    """MXC 1.1 hashes a parsed policy. The full pinned request also binds argv and env."""
    fs, process = config['filesystem'], config['process']
    allow = []
    for rule in config['network']['egress']['allow']:
        target, = rule['to']
        address, suffix = target['cidr'].split('/')
        require(suffix == '32' and str(IPv4Address(address)) == address and
                rule['ports'] == [{'protocol': 'tcp', 'port': 443}], ERROR)
        allow.append({'to': [{'cidr': {'address': address, 'prefix_length': 32}, 'except': []}],
                      'ports': [{'port': 443, 'protocol': 'tcp', 'end_port': None}]})
    projection = {
        'containment': 'processcontainer', 'containerId': '', 'workingDirectory': process['cwd'],
        'scriptTimeout': process['timeout'], 'lifecycle': {'destroy_on_exit': True, 'preserve_policy': False},
        'policy': {'least_privilege_mode': False, 'capabilities': [],
                   'readwrite_paths': fs['readwritePaths'], 'readonly_paths': fs['readonlyPaths'],
                   'enumerate_paths': [], 'denied_paths': fs['deniedPaths'],
                   'network_egress': {'default': 'deny', 'allow': allow, 'deny': []},
                   'network_ingress': {'default': 'deny', 'host_loopback': 'deny'},
                   'allowed_proxy_peer': None, 'ui': _UI, 'base_process_ui': _BASE_UI, 'capture_denials': None},
        'proxy': {'enabled': False, 'address': None, 'port': None},
        'lxc': {'distribution': '', 'release': ''}, 'seatbelt': None, 'wslc': None, 'windowsSandbox': None,
    }
    return sha256(wire_bytes(projection)).hexdigest()
