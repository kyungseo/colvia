"""Run a static native program over private pipes, never a document argument."""

from contextlib import ExitStack, contextmanager
import json
import subprocess
import sys

from .codec import RecordError, require
from .pseudonym_owner_selection import _command
from .windows_window_transport import windows_window_transport, write_window_program

WINDOW = 'copy-window-unavailable'
REPLY_LIMIT = 4 * 1024 * 1024


class WindowInterrupted(RecordError):
    """The local window disappeared before it returned an action."""


def launch(language):
    require(language in ('ko','en'), WINDOW)
    if sys.platform == 'darwin':
        from .darwin_ui_brand import EDIT_MENU_PRELUDE, icon_prelude
        from .platforms.darwin_copy_review import MAC
        source = icon_prelude() + EDIT_MENU_PRELUDE + 'var colviaLanguage=' + json.dumps(language) + ';\n' + MAC
        return ['/usr/bin/osascript', '-l', 'JavaScript', '-e', source], {'PATH':'/usr/bin:/bin'}
    from .platforms.windows_copy_review import WINDOWS
    command, _, env = _command('{}')
    program = "$colviaLanguage = '" + language + "'\n" + WINDOWS
    return windows_window_transport(command, program, WINDOW), env


def response(frame, reply):
    require(type(reply) is dict and reply.keys() == {'action', 'start', 'end', 'all', 'text'}
            and type(reply['action']) is str and reply['action'] in dict(frame['actions'])
            and type(reply['all']) is bool and type(reply['start']) is type(reply['end']) is int
            and type(reply['text']) is str and '\0' not in reply['text'], WINDOW)
    route = frame['mode'], reply['action']
    if sys.platform == 'win32' and frame['mode'] == 'recover':
        require(not reply['all'] and reply['start'] == reply['end'] == 0, WINDOW)
    if frame['mode'] == 'choices':
        require(not reply['all'] and reply['start'] == reply['end'] == 0 and not reply['text'], WINDOW)
    elif route == ('review','options'):
        require(not reply['all'] and not reply['text'], WINDOW)
    elif route in (('confirmSave','save'), ('approved','save'), ('restored','save'), ('paste','file')):
        require(0 < len(reply['text']) <= 4096, WINDOW)
    elif route in (('review','search'), ('review','searchOriginal')):
        require(len(reply['text']) <= 1024, WINDOW)
    elif route == ('names','lookUp'):
        require(not reply['all'] and reply['start'] == reply['end'] == 0
                and len(reply['text']) <= 32768
                and all(not 0xd800 <= ord(c) <= 0xdfff for c in reply['text'])
                and len(reply['text'].encode('utf-16-le')) <= 65536, WINDOW)
    elif frame['mode'] in ('names', 'nameHits'):
        require(not reply['text'] and not reply['all'], WINDOW)
    elif route != ('paste','paste'):
        require(not reply['text'], WINDOW)
    return reply


@contextmanager
def window(language):
    # Let the native source picker exit before starting the review app.
    # A cancelled picker should never create a second window or Dock item.
    with ExitStack() as stack:
        client = None
        resumed = False

        def send(frame):
            nonlocal client, resumed
            if client is None:
                if resumed and sys.platform == 'win32':
                    require(frame['mode'] == 'recover', WINDOW)
                client = stack.enter_context(_client(language))
            try:
                return client(frame)
            except WindowInterrupted:
                # Never repeat an action or a write. Only the in-memory editor
                # may ask to reopen, once, after the old process is gone.
                windows_editor = sys.platform == 'win32' and frame['mode'] in ('review', 'choices')
                if resumed or not (sys.platform == 'darwin' or windows_editor):
                    raise RecordError(WINDOW) from None
                stack.close()
                client, resumed = None, True
                raise

        yield send


@contextmanager
def _client(language):
    argv, env = launch(language)
    try:
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env) as child:
            def send(frame):
                raw = json.dumps(frame, ensure_ascii=True, separators=(',', ':')).encode('ascii')
                try:
                    child.stdin.write(raw + b'\n')
                    child.stdin.flush()
                    reply = child.stdout.readline(REPLY_LIMIT + 1)
                except BrokenPipeError:
                    reply = b''
                if not reply:
                    if sys.platform == 'win32' and frame['mode'] in ('review', 'choices'):
                        # The WinForms client exits with 1 on a rejected frame
                        # or rendering error. Neither is a lost review window.
                        try:
                            require(child.wait(3) != 1, WINDOW)
                        except subprocess.TimeoutExpired:
                            raise RecordError(WINDOW) from None
                    raise WindowInterrupted(WINDOW)
                require(len(reply) <= REPLY_LIMIT and reply.endswith(b'\n'), WINDOW)
                try:
                    parsed = json.loads(reply)
                except (ValueError, RecursionError):
                    raise RecordError(WINDOW) from None
                return response(frame, parsed)
            try:
                write_window_program(argv, child.stdin)
                yield send
            finally:
                try:
                    child.stdin.close()
                except BrokenPipeError:
                    pass
                finally:
                    try:
                        child.wait(3)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
    except OSError:
        raise RecordError(WINDOW) from None
