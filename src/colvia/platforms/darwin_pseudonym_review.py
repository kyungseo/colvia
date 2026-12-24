"""A bounded masking-review dialog on the Colvia owner's Mac desktop."""

import ctypes
import json
from secrets import token_hex
import subprocess
from time import monotonic, sleep

from ..codec import require
from ..darwin_ui_brand import icon_prelude
from ..ui_language import ui_text

ERROR = 'scoped-git-pseudonym-copy-unproven'

def window_owners():
    """Return PIDs that own an on-screen window. Window titles are not read."""
    cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    cg = ctypes.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')
    cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    cg.CGWindowListCopyWindowInfo.argtypes = (ctypes.c_uint32, ctypes.c_uint32)
    cf.CFArrayGetCount.restype = ctypes.c_long
    cf.CFArrayGetCount.argtypes = (ctypes.c_void_p,)
    cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    cf.CFArrayGetValueAtIndex.argtypes = (ctypes.c_void_p, ctypes.c_long)
    cf.CFDictionaryGetValue.restype = ctypes.c_void_p
    cf.CFDictionaryGetValue.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    cf.CFNumberGetValue.restype = ctypes.c_bool
    cf.CFNumberGetValue.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
    cf.CFRelease.argtypes = (ctypes.c_void_p,)
    key = ctypes.c_void_p.in_dll(cg, 'kCGWindowOwnerPID')
    windows = cg.CGWindowListCopyWindowInfo(1, 0)  # on-screen windows only
    require(bool(windows), ERROR)
    owners = set()
    try:
        for index in range(cf.CFArrayGetCount(windows)):
            number = cf.CFDictionaryGetValue(cf.CFArrayGetValueAtIndex(windows, index), key)
            pid = ctypes.c_int32()
            if number and cf.CFNumberGetValue(number, 3, ctypes.byref(pid)):  # kCFNumberSInt32Type
                owners.add(pid.value)
    finally:
        cf.CFRelease(windows)
    return owners


class MacReview:
    """Mac counterpart of the Windows review: asynchronous, closed with the Work."""

    def __init__(self, title, guard, *, owners=window_owners, spawn=subprocess.Popen):
        self.title, self.guard, self.owners, self.spawn = title, guard, owners, spawn
        self.process = None
        self.answer = None
        self._continue_label = None
        self.closed_by_colvia = False

    def open(self, passages):
        require(self.process is None and 0 < len(passages) <= 12, ERROR)
        cancel = ui_text('취소', 'Cancel')
        self._continue_label = ui_text('계속', 'Continue')
        text = ui_text('아래 항목을 가리고 계속할까요?\n\n',
                       'Mask these items and continue?\n\n') + '\n\n'.join(passages)
        require(len(text) <= 4096, ERROR)
        script = (icon_prelude() + 'var application = $.NSApplication.sharedApplication;'
                  'application.setActivationPolicy(1); var alert = $.NSAlert.alloc.init;'
                  'alert.icon = colviaAlertIcon(); alert.messageText = ' + json.dumps(self.title) +
                  '; alert.informativeText = ' + json.dumps(text) +
                  '; alert.addButtonWithTitle(' + json.dumps(cancel) + ');'
                  'alert.addButtonWithTitle(' + json.dumps(self._continue_label) + ');'
                  'alert.buttons.objectAtIndex(0).keyEquivalent = "\\u001b";'
                  'application.activateIgnoringOtherApps(true);'
                  'JSON.stringify(Number(alert.runModal) === 1001 ? ' + json.dumps(self._continue_label) + ' : "")')
        self.process = self.spawn(
            ['/usr/bin/osascript', '-l', 'JavaScript', '-'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
            env={'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'})
        self.process.stdin.write(script.encode('utf-8'))
        self.process.stdin.close()
        until = monotonic() + 10
        while self.process.pid not in self.owners():
            self.guard()
            require(self.process.poll() is None and monotonic() < until, ERROR)
            sleep(.05)

    def approved(self):
        if self.process is None or self.process.poll() is None:
            return False
        if self.answer is None:
            self.answer = self.process.stdout.read(64).decode('utf-8', 'replace').strip().strip('"')
        return self.process.returncode == 0 and self.answer == self._continue_label

    def state(self):
        if self.process is None:
            return 'not-shown'
        if self.process.poll() is None:
            return 'waiting'
        if self.closed_by_colvia:
            return 'closed'
        return 'approved' if self.approved() else 'declined'

    def close(self):
        if self.process is None or self.process.poll() is not None:
            return
        self.closed_by_colvia = True
        self.process.terminate()
        try:
            self.process.wait(1)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(1)
        require(self.process.poll() is not None, ERROR)

    @classmethod
    def create(cls, guard):
        return cls(ui_text('Colvia 가림 확인 ', 'Colvia · Review masks ') + token_hex(12), guard)
