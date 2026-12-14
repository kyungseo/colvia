"""Initial local preference, consumed once on a confirmed connection."""
from .codec import RecordError, canonical_bytes, decode_canonical, require
from .ui_language import ui_text

MODE_FILE = 'notice-mode.json'
MODES = ('auto', 'requested', 'off')
PENDING = canonical_bytes(dict(version=2, setup='first-connection'))
CLAIMED = canonical_bytes(dict(version=2, setup='attempted'))
MACOS_AWAITING = canonical_bytes(dict(version=2, setup='macos-awaiting-permission'))


def _mode(raw):
    if raw in (PENDING, MACOS_AWAITING):
        return 'auto'
    if raw == CLAIMED:
        return 'requested'
    data = decode_canonical(raw)
    require(type(data) is dict and set(data) == {'version', 'mode'}
            and type(data['version']) is int and data['version'] == 1
            and data['mode'] in MODES, 'notice-mode-invalid')
    return data['mode']


def _read(home):
    home.files.private_directory(home.root)
    try:
        return home.files.read(home.root / MODE_FILE, 256)
    except FileNotFoundError:
        return None


def preference(home):
    raw = _read(home)
    # No file is the legacy contract even when there are no projects left.
    return 'requested' if raw is None else _mode(raw)


def set_mode(home, mode):
    require(mode in MODES, 'notice-mode-invalid')
    path = home.root / MODE_FILE
    files = home.files
    with files.exclusion(home.root / 'management.lock'):
        old = _read(home)
        raw = canonical_bytes(dict(version=1, mode=mode))
        if old is None:
            files.create(path, raw)
        elif old != raw:
            _mode(old)  # Only replace recognized bytes, including a first-run intent.
            files.replace(path, raw, old, limit=256)
    return dict(mode=mode)


def _claim(home):
    try:
        if _read(home) != PENDING:
            return False
    except (ValueError, OSError):
        # No positive evidence of a fresh installation. Leave it untouched.
        return False
    files = home.files
    with files.exclusion(home.root / 'management.lock'):
        if _read(home) != PENDING:
            return False
        # Never re-prompt on resume after an interrupted OS request.
        fresh = _unregistered(home)
        # A pre-existing receiver is not an interrupted setup attempt.
        state = CLAIMED if fresh else canonical_bytes(dict(version=1, mode='requested'))
        files.replace(home.root / MODE_FILE, state, PENDING, limit=256)
        return fresh


def _unregistered(home):
    return not any(home.files.exists(home.root / name) for name in (
        'notice-choice.json', 'notice-registration.json', 'notice-registration.pending'))


def can_register(home):
    # Called inside the receiver's management lock, after any OS prompt.
    return _read(home) == CLAIMED and _unregistered(home)


def registered(home):
    # Called by the receiver under the same lock as its registration write.
    home.files.replace(home.root / MODE_FILE, canonical_bytes(dict(version=1, mode='auto')),
                       CLAIMED, limit=256)


def await_macos_authorization(home):
    with home.files.exclusion(home.root / 'management.lock'):
        if not can_register(home):
            return False
        home.files.replace(home.root / MODE_FILE, MACOS_AWAITING, CLAIMED, limit=256)
    return True


def macos_authorization_pending(home):
    return _read(home) == MACOS_AWAITING


def finish_macos_authorization(home, *, granted):
    # The caller holds the manager lock and has reconfirmed the pending intent.
    mode = 'auto' if granted else 'requested'
    home.files.replace(home.root / MODE_FILE, canonical_bytes(dict(version=1, mode=mode)),
                       MACOS_AWAITING, limit=256)


def preference_status(home):
    raw = _read(home)
    if raw == MACOS_AWAITING:
        from .presentation import macos_notice_failure
        return dict(mode='requested', notice_setup='waiting',
                    notice_hint=macos_notice_failure('notice-macos-authorization-pending'))
    if raw == CLAIMED:
        if home.os_name == 'macos':
            from .presentation import failure
            return dict(mode='requested', notice_setup='unconfirmed',
                        notice_hint=failure('notice-macos-authorization-unconfirmed'))
        return dict(mode='requested', notice_setup='unconfirmed', notice_hint=ui_text(
            '자동 알림 설정이 완료되지 않았습니다. 기기에서 알림을 허용한 뒤 “Colvia 자동 알림 켜줘”라고 말씀하세요.',
            'Automatic notification setup is incomplete. Allow notifications in system settings and say “Turn on automatic Colvia notifications.”'))
    return dict(mode='requested' if raw is None else _mode(raw))


def on_connection(home, result):
    if result.get('state') != 'connected':
        return result
    try:
        if not _claim(home):
            return result
        # Darwin can wait for permission. Neither OS may run under our manager lock.
        from .notice_manager import receiver
        port = receiver(home)
        if _read(home) != CLAIMED:
            return result
        status = port.change(enable=True, first_connection=True)['state']
        if status == 'superseded':
            return result
        require(status == 'enabled', 'notice-setup-unconfirmed')
        if preference(home) != 'auto':
            return result
    except Exception as error:
        # Connection was already committed. Never repeat it or return OS details.
        if home.os_name == 'macos':
            from .presentation import macos_notice_failure
            hint = macos_notice_failure(error.code) if isinstance(error, RecordError) else None
            setup = 'waiting' if hint and error.code == 'notice-macos-authorization-pending' else 'unconfirmed'
            return dict(result, notice_setup=setup, notice_hint=ui_text(
                '프로젝트를 연결했습니다. ', 'Project connected. ') +
                (hint or macos_notice_failure('notice-macos-authorization-unconfirmed')))
        return dict(result, notice_setup='unconfirmed', notice_hint=ui_text(
            '프로젝트를 연결했습니다. 알림을 켰는지 확인할 수 없습니다. 기기 설정에서 알림을 허용한 뒤 “Colvia 자동 알림 켜줘”라고 말씀하세요.',
            'Project connected. Notifications could not be confirmed. Allow notifications in system settings, then say “Turn on automatic Colvia notifications.”'))
    return dict(result, notice_setup='prepared', notice_hint=ui_text(
        '검토할 결과가 나오거나 확인이 필요하면 알려드릴게요. 알림이 방해되면, 언제든 ‘Colvia 알림 꺼줘’라고 말씀하시면 됩니다.',
        'I’ll let you know when a review is ready or something needs your attention. If alerts get in the way, just say “Turn off Colvia notifications.”'))
