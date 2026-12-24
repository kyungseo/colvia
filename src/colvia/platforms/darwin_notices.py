"""Fixed per-user macOS receiver composition, never a terminal notification."""
from pathlib import Path
import errno,json,os,pwd
from ..ui_language import ui_text
from ..codec import RecordError,canonical_bytes,decode_canonical,require
from ..updates.notice_app import MacNoticeFiles,APP
from .process import run


def standard_root():return Path(pwd.getpwuid(os.getuid()).pw_dir)/'Library/Application Support/Colvia'

def _display_settings(result):
    value = json.loads(result.stdout)
    expected_codes = {'authorized': 0, 'provisional': 0, 'denied': 5, 'not-determined': 7}
    setting_names = ('enabled', 'disabled', 'not-supported', 'unknown')
    require(type(value) is dict and set(value) == {'version', 'authorization', 'alert_setting',
            'alert_style', 'notification_center_setting'} and type(value['version']) is int
            and value['version'] == 1, 'notice-macos-authorization-unconfirmed')
    authorization = value['authorization']
    style = value['alert_style']
    alert = value['alert_setting']
    center = value['notification_center_setting']
    require(type(authorization) is str and expected_codes.get(authorization) == result.code
            and alert in setting_names and center in setting_names
            and style in ('none', 'banner', 'alert', 'unknown'), 'notice-macos-authorization-unconfirmed')
    popup = 'none'
    if authorization == 'authorized':
        if alert == 'enabled':
            popup = style
        elif alert == 'unknown' and style != 'none':
            popup = 'unknown'
    return dict(authorization=authorization, popup=popup, notification_center=center)


def _display_hint(display):
    popup, center = display['popup'], display['notification_center']
    summary = {
        'banner': ui_text('배너 표시가 설정돼 있습니다.', 'Banners are configured.'),
        'alert': ui_text('지속 알림 표시가 설정돼 있습니다.', 'Persistent alerts are configured.'),
        'none': ui_text('화면 배너나 지속 알림이 표시되도록 설정돼 있지 않습니다.',
                        'On-screen banners and alerts are not configured.'),
        'unknown': ui_text('배너 설정을 확인하지 못했습니다.', 'Banner settings could not be confirmed.'),
    }[popup]
    center_summary = {
        'enabled': ui_text('알림 센터 표시가 켜져 있습니다.', 'Notification Center display is enabled.'),
        'disabled': ui_text('알림 센터 표시가 꺼져 있습니다.', 'Notification Center display is off.'),
        'not-supported': ui_text('알림 센터 표시를 사용할 수 없습니다.', 'Notification Center display is unavailable.'),
        'unknown': ui_text('알림 센터 설정을 확인하지 못했습니다.', 'Notification Center settings could not be confirmed.'),
    }[center]
    if popup not in ('banner', 'alert') or center != 'enabled':
        action = ui_text('표시를 바꾸려면 시스템 설정의 알림에서 Colvia를 확인하세요.',
                         'To change where alerts appear, open Colvia in System Settings › Notifications.')
    else:
        action = ui_text('집중 모드 등으로 알림이 보이지 않으면 프로젝트 채팅에서 검토판을 열어 주세요.',
                         'If Focus or another setting hides an alert, open the review in the project chat.')
    permission = (ui_text('macOS에서 임시 알림 권한을 허용했습니다.', 'macOS granted provisional permission.')
                  if display['authorization'] == 'provisional' else
                  ui_text('macOS에서 알림 권한을 허용했습니다.', 'macOS granted notification permission.'))
    return ' '.join((permission, summary, center_summary, action))


class DarwinNotices:
    receiver_identity=dict(id='macos-user',version=1)
    def __init__(self,home,*,runner=run,root_provider=standard_root):self.home=home;self.files=home.files;self.runner=runner;self.root_provider=root_provider
    def verified(self, *, lease=None):
        require(self.home.root==self.root_provider(),'notice-standard-location-required')
        require(not self.files.exists(self.home.root/'notice-app.pending'),'notice-app-update-pending')
        _,state=self.home.slots.selection();package=MacNoticeFiles(self.home,state['selected'],'notice-check')
        candidate = package.candidate() if lease is None else package.candidate(lease=lease)
        require(candidate is not None,'notice-platform-not-prepared')
        rows,_=candidate;require(self.files.read(self.home.root/'receiver.json')==package.record(rows),'notice-app-description-changed');package.check_files(rows)
        return self.home.root/'bin'/APP/'Contents/MacOS/ColviaWork'
    def command(self,arguments,seconds,*,status_only=False,lease=None,before_post=None):
        app=self.verified() if lease is None else self.verified(lease=lease)
        if before_post is not None and not before_post():
            return None
        env={'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8'}
        if status_only:env['COLVIA_RECEIVER_STATUS_ONLY']='1'
        return self.runner([str(app),*arguments],cwd=self.home.root,env=env,seconds=seconds,output_limit=65536)
    def choice(self):
        path=self.home.root/'notice-choice.json'
        if not self.files.exists(path):return False
        value=decode_canonical(self.files.read(path));require(type(value) is dict and set(value)=={'version','enabled'} and value['version']==1 and type(value['enabled']) is bool,'notice-choice-invalid')
        return value['enabled']
    def inspect(self):
        from ..notice_defaults import macos_authorization_pending
        from ..presentation import macos_notice_failure

        state, reason, display = 'unavailable', None, None
        try:
            if self.choice():
                result = self.command(['--notification-settings'], 10)
                if result.code in (0, 5, 7):
                    display = _display_settings(result)
                    if result.code == 0:
                        if display['popup'] in ('banner', 'alert') or display['notification_center'] == 'enabled':
                            state = 'prepared'
                    else:
                        reason = ('notice-macos-permission-denied' if result.code == 5
                                  else 'notice-macos-authorization-unconfirmed')
                else:
                    reason = ('notice-macos-receiver-unavailable' if result.code == 3
                              else 'notice-macos-authorization-unconfirmed')
            else:
                self.verified()
                state = 'disabled'
                if macos_authorization_pending(self.home):
                    reason = 'notice-macos-authorization-pending'
        except RecordError as error:
            reason = error.code
        except PermissionError:
            reason = 'notice-macos-launch-denied'
        except (OSError, ValueError):
            reason = 'notice-macos-authorization-unconfirmed'
        value = dict(state=state, os_registration_observed=display is not None, automatic_cleanup=False)
        if display is not None:
            value['notification_display'] = display
        if reason:
            value['notice_hint'] = (macos_notice_failure(reason)
                                    or macos_notice_failure('notice-macos-authorization-unconfirmed'))
        elif display is not None:
            value['notice_hint'] = _display_hint(display)
        return value
    def _authorize(self):
        try:
            result = self.command(['--authorize'],35)
        except OSError as error:
            code = ('notice-macos-launch-denied' if error.errno in (errno.EACCES, errno.EPERM)
                    else 'notice-macos-launch-failed')
            raise RecordError(code) from None
        except RecordError as error:
            if error.code == 'process-timeout':
                raise RecordError('notice-macos-authorization-timeout') from None
            raise
        if result.code == 0:
            return
        failures = {
            1: 'notice-macos-authorization-unconfirmed',
            3: 'notice-macos-receiver-unavailable',
            4: 'notice-macos-registration-failed',
            5: 'notice-macos-permission-denied',
            6: 'notice-macos-authorization-timeout',
        }
        raise RecordError(failures.get(result.code, 'notice-macos-launch-failed'))

    def _write_choice(self, enable):
        path = self.home.root / 'notice-choice.json'
        raw = canonical_bytes(dict(version=1, enabled=enable))
        if self.files.exists(path):
            prior = self.files.read(path)
            if prior != raw:
                self.files.replace(path, raw, prior)
        else:
            self.files.create(path, raw)

    def change(self,*,enable,first_connection=False):
        require(type(enable) is bool,'notice-mode-invalid')
        # Do not hold the manager lock while the OS waits for the user's click.
        if enable:
            try:
                self._authorize()
            except RecordError as error:
                if not first_connection or error.code != 'notice-macos-authorization-timeout':
                    raise
                from ..notice_defaults import await_macos_authorization
                if not await_macos_authorization(self.home):
                    return dict(state='superseded')
                raise RecordError('notice-macos-authorization-pending') from None
        with self.files.exclusion(self.home.root/'management.lock'):
            if enable and first_connection:
                from ..notice_defaults import can_register
                if not can_register(self.home):
                    return dict(state='superseded')
            if enable:self.verified()
            self._write_choice(enable)
            if enable and first_connection:
                from ..notice_defaults import registered
                registered(self.home)
        return dict(state='enabled' if enable else 'disabled',os_permission_removed=False)
    def resume(self):require(False,'notice-registration-resume-unavailable')
    def check(self,identity):
        require(identity==self.receiver_identity,'notice-receiver-mismatch');require(self.choice(),'notice-registration-required')
        require(self.command(['--check-receiver'],15,status_only=True).code==0,'notice-registration-changed')
        return dict(state='registered',receiver=self.receiver_identity,os_consent_verified=False)
    def identity(self,source):require(False,'notice-receiver-source-unavailable')
    def _reconcile_first_authorization(self, *, lease, before_post):
        from ..notice_defaults import finish_macos_authorization, macos_authorization_pending

        if not macos_authorization_pending(self.home):
            return True
        result = self.command(['--authorization-status'], 10, lease=lease, before_post=before_post)
        if result is None or result.code not in (0, 5):
            return False
        with self.files.exclusion(self.home.root/'management.lock'):
            if not macos_authorization_pending(self.home):
                # Another delivery or an explicit choice may have won the race.
                return before_post() and self.choice()
            granted = result.code == 0
            if granted:
                if lease is not None:
                    lease.check()
                self._write_choice(True)
            finish_macos_authorization(self.home, granted=granted)
            return granted

    def emit_automatic(self, event, *, lease, before_post):
        if not self._reconcile_first_authorization(lease=lease, before_post=before_post):
            return 'skipped'
        # Native --post checks both receiver selection and current OS permission.
        return self.emit(event, lease=lease, before_post=before_post)

    def emit(self,event,*,lease=None,before_post=None):
        import re
        require(type(event) is str and re.fullmatch('[0-9a-f]{32}',event),'notice-event-id-invalid');require(self.choice(),'notice-registration-required')
        # Leave the established explicit send path unchanged.
        if lease is None and before_post is None:
            result=self.command(['--post',event],35)
        else:
            result=self.command(['--post',event],35,lease=lease,before_post=before_post)
        return 'skipped' if result is None else ('emitted' if result.code==0 else 'unknown')
