"""Windows owner confirmation for the local redaction pass."""

from ctypes import WINFUNCTYPE, WinDLL
from ctypes import wintypes
from threading import Event, Thread
from time import monotonic

from ..ui_language import ui_text as _t
from ..codec import RecordError, require

ERROR = 'scoped-git-pseudonym-owner-review-unproven'
_WINDOW_PROC = WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _api(target, name, result, *arguments):
    function = getattr(target, name)
    function.restype = result
    function.argtypes = arguments
    return function


class OwnerReview:
    def __init__(self):
        kernel = WinDLL('kernel32', use_last_error=True)
        user = WinDLL('user32', use_last_error=True)
        self._thread_id = _api(kernel, 'GetCurrentThreadId', wintypes.DWORD)
        self._show = _api(user, 'MessageBoxW', wintypes.INT,
                          wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
        self._enumerate = _api(user, 'EnumThreadWindows', wintypes.BOOL,
                               wintypes.DWORD, _WINDOW_PROC, wintypes.LPARAM)
        self._post = _api(user, 'PostMessageW', wintypes.BOOL,
                          wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self._done = Event()
        self._thread = None
        self._tid = self._action = None
        self._cancel = Event()

    def open(self, passages):
        require(self._thread is None and 0 < len(passages) <= 12, ERROR)
        title = _t('Colvia · 가림 확인', 'Colvia · Review masks')
        message = (_t('아래 항목을 가린 뒤 가명 사본을 전달할까요?\n\n', 'Mask these items and send the pseudonym copy?\n\n')
                   + '\n\n'.join(passages)
                   + _t('\n\n확인을 누르면 가린 사본으로 계속합니다.', '\n\nChoose OK to continue with the masked copy.'))
        require(len(message.encode('utf-16-le')) // 2 <= 4096 and '\0' not in message, ERROR)

        def show():
            try:
                self._tid = self._thread_id()
                if self._cancel.is_set():
                    self._action = 2
                    return
                # OK/Cancel, question icon, and Cancel as the default.
                self._action = self._show(None, message, title, 0x121)
            finally:
                self._done.set()

        self._thread = Thread(target=show, daemon=True)
        self._thread.start()

    def decision(self):
        if not self._done.is_set():
            return 'pending'
        require(self._action in (1, 2), ERROR)
        return 'confirmed' if self._action == 1 and not self._cancel.is_set() else 'dismissed'

    def close(self):
        if self._thread is None:
            return
        self._cancel.set()
        deadline = monotonic() + 1

        @_WINDOW_PROC
        def close_window(window, _):
            # Only enumerate windows on this confirmation's dedicated thread.
            self._post(window, 0x0010, 0, 0)
            return True

        while not self._done.is_set() and monotonic() < deadline:
            if self._tid is not None:
                self._enumerate(self._tid, close_window, 0)
            self._done.wait(.02)
        require(self._done.is_set(), ERROR)
        self._thread.join()
