"""Per-user registry protocol double; no OS registration, consent or toast."""
import copy,unittest
from colvia.codec import RecordError
from colvia.platforms.windows_notices import WindowsNotices
from test_foundation_installation import InstallationTests

class RegistryDouble:
    def __init__(self):self.values={};self.fail=False;self.writes=0
    def read(self,key):return copy.deepcopy(self.values.get(key))
    def write(self,key,value):
        self.writes+=1
        if value is None:
            self.values.pop(key,None)
            parent=key.rsplit('\\',1)[0]
            if parent in self.values:self.values[parent]['children']=[]
        else:
            old=self.values.get(key,dict(children=[]));self.values[key]=dict(children=old['children'],values=copy.deepcopy(value))
            if key.endswith('\\LocalServer32'):
                self.values[key.rsplit('\\',1)[0]]['children']=['LocalServer32']
                if self.fail:self.fail=False;raise OSError('synthetic registry interruption')

class WindowsNoticeTests(unittest.TestCase):
    setUp=InstallationTests.setUp
    tearDown=InstallationTests.tearDown
    archive=InstallationTests.archive
    slot=InstallationTests.slot
    install=InstallationTests.install
    def port(self):
        self.install();self.registry=RegistryDouble();self.notices=WindowsNotices(self.home,registry=self.registry);return self.notices
    def test_orphan_registration_is_inspectable_but_not_adopted_or_deleted(self):
        port=self.port();self.registry.values[port.keys[0]]=dict(children=[],values={'DisplayName':['old installation',1]})
        before=copy.deepcopy(self.registry.values);writes=self.registry.writes
        result=port.inspect();self.assertEqual('ownership-unconfirmed',result['state'])
        self.assertEqual(writes,self.registry.writes);self.assertEqual(before,self.registry.values)
        self.assertFalse(result['automatic_cleanup'])
        with self.assertRaisesRegex(RecordError,'foreign'):port.change(enable=True)
    def test_enable_retains_callback_binary_and_exact_identity(self):
        port=self.port();self.assertEqual('enabled',port.change(enable=True)['state'])
        target=port.current();path=port.executable(target)
        self.assertEqual(self.content['bin/colvia'],path.read_bytes());self.assertEqual(port.app,port.identity(path)['app'])
        before=self.registry.writes;self.assertFalse(port.change(enable=True)['changed']);self.assertEqual(before,self.registry.writes)
        command=port.state()[2]['values'][''][0];self.assertIn('notice-activate',command);self.assertIn('--management-root',command)
    def test_interruption_keeps_journal_and_only_explicit_resume_continues(self):
        port=self.port();self.registry.fail=True
        with self.assertRaisesRegex(OSError,'synthetic registry'):port.change(enable=True)
        self.assertTrue((self.home.root/'notice-registration.pending').exists());writes=self.registry.writes
        with self.assertRaisesRegex(RecordError,'pending'):port.change(enable=True)
        self.assertEqual(writes,self.registry.writes);self.assertEqual('enabled',port.resume()['state'])
        self.assertFalse((self.home.root/'notice-registration.pending').exists());self.assertIsNotNone(port.current())
    def test_foreign_value_during_partial_transition_is_preserved(self):
        port=self.port();self.registry.fail=True
        with self.assertRaises(OSError):port.change(enable=True)
        self.registry.values[port.keys[2]]['values']['']=['foreign command',1];writes=self.registry.writes
        with self.assertRaisesRegex(RecordError,'foreign'):port.resume()
        self.assertEqual(writes,self.registry.writes);self.assertEqual(['foreign command',1],self.registry.values[port.keys[2]]['values'][''])
    def test_disable_removes_only_owned_keys_retains_evidence_binary(self):
        port=self.port();port.change(enable=True);path=port.executable(port.current())
        self.assertEqual('disabled',port.change(enable=False)['state']);self.assertIsNone(port.current());self.assertTrue(path.exists())
        self.assertEqual([None,None,None],port.state());self.assertEqual(2,len(list((self.home.root/'operations').glob('notice-*'))))
    def test_uninstall_disable_is_bound_to_its_operation_and_preserves_foreign_keys(self):
        port=self.port()
        port.change(enable=True)
        target=port.current()
        self.registry.values['foreign-key']=dict(children=[],values={'foreign':['keep',1]})
        with self.home.files.exclusion(self.home.root/'management.lock'):
            port.disable_for_uninstall('remove-test',target)
            before=self.registry.writes
            port.disable_for_uninstall('remove-test',target)
            self.assertEqual(before,self.registry.writes)
        self.assertIsNone(port.current())
        self.assertEqual(['keep',1],self.registry.values['foreign-key']['values']['foreign'])

    def test_changed_receiver_or_foreign_source_never_opens_identity(self):
        port=self.port();port.change(enable=True);path=port.executable(port.current())
        with self.assertRaisesRegex(RecordError,'source-mismatch'):port.identity(self.base/'foreign.exe')
        path.write_bytes(b'changed')
        with self.assertRaisesRegex(RecordError,'file-changed'):port.identity(path)

    def test_emission_uses_fixed_script_and_unknown_exit_never_retries(self):
        from types import SimpleNamespace
        port=self.port();port.change(enable=True);calls=[]
        def runner(args,**kwargs):calls.append((args,kwargs));return SimpleNamespace(code=1)
        self.assertEqual('unknown',port.emit('a'*32,runner=runner,system_directory=self.base/'system'))
        self.assertEqual(1,len(calls));self.assertIn('-NoProfile',calls[0][0]);self.assertIn('b:'+'a'*32,calls[0][0][-1])
        with self.assertRaisesRegex(RecordError,'event-id-invalid'):port.emit("'; bad",runner=runner,system_directory=self.base/'system')
        self.assertEqual(1,len(calls));self.assertFalse(port.check(port.receiver_identity)['os_consent_verified'])

    def test_banner_uses_localized_fixed_copy_and_only_opens_details(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from xml.etree import ElementTree

        port = self.port()
        port.change(enable=True)
        self.assertEqual(['Colvia', 1], port.state()[0]['values']['DisplayName'])
        event, digest = 'a' * 32, 'b' * 64
        for language, title, body, button in (
            ('ko', '맡긴 작업을 확인해 주세요',
             '알림을 열면 작업 상태와 다음에 할 일을 볼 수 있어요.', '보기'),
            ('en', 'Review your Work',
             'Open this notification to see the status and next steps.', 'View'),
        ):
            with self.subTest(language=language):
                commands = []
                def run(args, **_):
                    commands.append(args[-1])
                    return SimpleNamespace(code=0)

                with (patch('colvia.ui_language.language_status', return_value={'language': language}),
                      patch.object(port, 'check', return_value=True)):
                    self.assertEqual('emitted', port.emit(event, route_digest=digest, runner=run,
                                                          system_directory=self.base/'system'))
                self.assertEqual(1, len(commands))
                xml = commands[0].split("$doc.LoadXml('", 1)[1].split("');", 1)[0]
                toast = ElementTree.fromstring(xml)
                self.assertEqual('b:' + event + ':' + digest, toast.attrib['launch'])
                self.assertEqual([title, body], [node.text for node in toast.findall('./visual/binding/text')])
                actions = toast.findall('./actions/action')
                self.assertEqual([{'content': button, 'arguments': 'v:' + event + ':' + digest,
                                   'activationType': 'foreground'}], [node.attrib for node in actions])
                self.assertIn("CreateToastNotifier('" + port.app + "')", commands[0])

    def brand(self, port):
        from pathlib import Path
        raw = (Path(__file__).resolve().parents[1] / 'assets/brand/png/icon-256.png').read_bytes()
        candidate = port.candidate_bytes
        def chosen(*, with_format=False, with_icon=False):
            data, binding = candidate(with_format=True)
            return (data, binding, raw) if with_icon else ((data, binding) if with_format else data)
        port.candidate_bytes = chosen
        return raw, candidate

    def test_legacy_same_receiver_icon_migration_and_exact_rollback(self):
        port = self.port()
        port.change(enable=True)
        target = port.current()
        metadata = (self.home.root/'notice-registration.json').read_bytes()
        legacy = port.state()
        image, original = self.brand(port)
        # Ordinary checks never mutate a registration.
        port.check(port.receiver_identity)
        self.assertEqual(legacy, port.state())
        self.assertTrue(port.change(enable=True)['changed'])
        self.assertEqual(port.expected(target, True), port.state())
        self.assertEqual(image, port.icon.read_bytes())
        self.assertEqual(metadata, (self.home.root/'notice-registration.json').read_bytes())
        self.assertEqual(port.app, port.identity(port.executable(target))['app'])
        self.assertFalse(port.change(enable=True)['changed'])
        # Selecting a verified slot that supplies no icon restores the
        # exact legacy registration, with the same AUMID and callback.
        port.candidate_bytes = original
        self.assertTrue(port.change(enable=True)['changed'])
        self.assertEqual(legacy, port.state())
        self.assertEqual(metadata, (self.home.root/'notice-registration.json').read_bytes())

    def test_first_authorized_emission_migrates_and_icon_interrupt_resumes(self):
        port = self.port()
        port.change(enable=True)
        image, _ = self.brand(port)
        target = port.current()
        write = self.registry.write
        def interrupted(key, value):
            write(key, value)
            if key == port.keys[0]:
                raise OSError('interrupted icon record')
        port.prepare_branded_emission = True
        self.registry.write = interrupted
        with self.assertRaisesRegex(OSError, 'interrupted icon'):
            port.check(port.receiver_identity)
        with self.assertRaisesRegex(RecordError, 'pending'):
            port.check(port.receiver_identity)
        self.registry.write = write
        self.assertEqual('enabled', port.resume()['state'])
        self.assertEqual(port.expected(target, True), port.state())
        self.assertEqual(image, port.icon.read_bytes())
        port.check(port.receiver_identity)
        self.assertFalse(port.prepare_branded_emission)
        with self.home.files.exclusion(self.home.root/'management.lock'):
            port.disable_for_uninstall('remove-branded', target)
            port.disable_for_uninstall('remove-branded', target)
        self.assertEqual([None, None, None], port.state())

    def test_foreign_icon_and_unregistered_emit_are_refused(self):
        port = self.port()
        self.brand(port)
        port.prepare_branded_emission = True
        with self.assertRaisesRegex(RecordError, 'required'):
            port.check(port.receiver_identity)
        self.assertEqual(0, self.registry.writes)
        port.change(enable=True)
        self.registry.values[port.keys[0]]['values']['IconUri'] = ['C:/foreign.png', 1]
        before = port.state()
        with self.assertRaisesRegex(RecordError, 'registration-changed'):
            port.change(enable=False)
        self.assertEqual(before, port.state())

    def test_modified_private_icon_keeps_owned_registration_for_review(self):
        port = self.port()
        self.brand(port)
        port.change(enable=True)
        port.icon.write_bytes(b'changed')
        with self.assertRaisesRegex(RecordError, 'icon-changed'):
            port.current()
        self.assertEqual('ownership-unconfirmed', port.inspect()['state'])

    def test_automatic_send_honors_disable_after_registration_check(self):
        from unittest.mock import Mock, patch
        port = self.port()
        port.change(enable=True)
        runner = Mock()
        with patch.object(port, 'check', wraps=port.check) as check:
            result = port.emit('a'*32, runner=runner, system_directory=self.base/'system',
                               route_digest='b'*64, before_post=lambda:False)
        self.assertEqual('skipped', result)
        check.assert_called_once_with(port.receiver_identity, activation_format=True)
        runner.assert_not_called()

    def test_old_receiver_still_gets_its_supported_activation_format(self):
        from types import SimpleNamespace
        port = self.port()
        port.change(enable=True)
        scripts = []
        def capture(args, **kwargs):
            scripts.append(args[-1])
            return SimpleNamespace(code=0)
        event, digest = 'a' * 32, 'b' * 64
        self.assertEqual('emitted', port.emit(event, route_digest=digest, runner=capture, system_directory=self.base/'system'))
        self.assertIn('b:' + event, scripts[0])
        self.assertNotIn(digest, scripts[0])

if __name__=='__main__':unittest.main()

