"""Bounded status hints while an admitted provider is still running."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import re
import sys
import time

from ..codec import RecordError, canonical_bytes, decode_canonical
from ..ui_language import ui_text

_RECORDER = ContextVar('provider_activity_recorder', default=None)
_KEY = re.compile(r'[a-f0-9-]{32,64}\Z')
_STATUS_AFTER = (5 * 60, 30 * 60, 2 * 60 * 60)


@contextmanager
def record_provider_activity(files, directory, marker):
    """Keep a single advisory record, bound to one start or dispatch lane."""
    if type(marker) is not str or not _KEY.fullmatch(marker):
        yield
        return
    path = directory / ('provider-status-' + marker + '.json')
    started = time.time_ns()
    last = 0
    saved = None

    def observe():
        nonlocal last, saved
        now = time.time_ns()
        if now < started or (last and now-last < 30*10**9):
            return
        raw = canonical_bytes({'marker':marker,'started_ns':started,'last_verified_ns':now})
        try:
            if saved is None:
                files.create(path, raw)
            else:
                files.replace(path, raw, saved, limit=1024)
        except (OSError, RecordError):
            # Status storage cannot approve or stop an execution.
            return
        saved, last = raw, now

    token = _RECORDER.set(observe)
    try:
        yield
    finally:
        _RECORDER.reset(token)


def read_provider_activity(files, directory, marker):
    if type(marker) is not str or not _KEY.fullmatch(marker):
        return None
    try:
        data = decode_canonical(files.read(directory / ('provider-status-'+marker+'.json'),1024))
        started, verified = data['started_ns'], data['last_verified_ns']
        now = time.time_ns()
        if (data['marker']==marker and type(started) is type(verified) is int
                and 0 < started <= verified <= now):
            return dict(last_verified_utc=datetime.fromtimestamp(verified//10**9,timezone.utc).isoformat(),
                        seconds_since_verified=(now-verified)//10**9,
                        elapsed_seconds=(now-started)//10**9)
    except (OSError, RecordError, KeyError, TypeError, ValueError, OverflowError):
        pass
    return None


class ProviderWait:
    def __init__(self, label_ko, label_en, *, clock=None):
        self._clock = time.monotonic if clock is None else clock
        self._label_ko, self._label_en = label_ko, label_en
        self._last = self._clock()
        self._sent = 0
        self._record = _RECORDER.get()
        if self._record is not None:
            self._record()

    def note(self):
        self._last = self._clock()
        if self._record is not None:
            self._record()

    def poll(self):
        # Emit at most three lines over the process lifetime. No transcript or
        # provider output is read into the report, and no response is required.
        if self._sent == len(_STATUS_AFTER):
            return
        seconds = max(0, int(self._clock() - self._last))
        if seconds < _STATUS_AFTER[self._sent]:
            return
        self._sent = sum(seconds >= threshold for threshold in _STATUS_AFTER)
        minutes = seconds // 60
        try:
            print(ui_text(
                f'{self._label_ko} 실행 중 (마지막으로 확인한 상태 이후 {minutes}분). 계속 기다리거나 직접 중단할 수 있습니다.',
                f'{self._label_en} is running ({minutes} min since the last verified activity). You can keep waiting or cancel.',
            ), file=sys.stderr, flush=True)
        except (OSError, ValueError):
            # A closed status sink does not settle the provider's state.
            self._sent = len(_STATUS_AFTER)
