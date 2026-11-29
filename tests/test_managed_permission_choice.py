"""Exercise choice receipt binding, ledger replay, and read-only rejection."""
import copy
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.managed_work import ManagedWork


class PermissionChoiceTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = dict(path='quote.csv',direction='forward',identity=[1,'a',22],body='a'*64,
                             current='b'*64,planned='c'*64)
        self.port = Mock()
        self.port.exclusion.side_effect = nullcontext
        self.port.permission_snapshot.side_effect = lambda *args: copy.deepcopy(self.snapshot)
        self.service = Mock(spec=ManagedWork)
        self.service.port.return_value = self.port
        self.service.receipt.return_value = 'bound-to-reservation'
        self.reservation = SimpleNamespace(ref='res',payload={'recovery':{}})
        self.chain = {'reservation':self.reservation,
                      'submission':SimpleNamespace(ref=SimpleNamespace(sha256='f'*64)),
                      'plan':SimpleNamespace(payload={'context':{'target':{'metadata':{}}}})}
        self.service.chain.return_value = self.chain
        self.service.store = Mock()
        self.service.store.head.return_value = 'res'
        self.service.obj.return_value = SimpleNamespace(payload={})
        self.enterContext(patch('colvia.managed_work.sys.platform','win32'))
        self.enterContext(patch('colvia.managed_work.link',return_value='manifest'))
        self.enterContext(patch('colvia.managed_work.record',side_effect=lambda k,p,e,version:(k,p)))
        self.service.publish.side_effect=self.publish
        self.preview=self.resolve()
    def resolve(self,choice=None,token=None):
        return ManagedWork.permission_choice(self.service,'op','work',choice,token)
    def publish(self,op,work,previous,pair,*,barrier,extra,validate):
        self.assertEqual(previous,barrier)
        validate(None)
        self.chain['permission-kept']=SimpleNamespace(payload=pair[1])
    def test_keep_replays_before_reading_changed_file(self):
        token=self.preview['receipts']['keep']
        self.resolve('keep',token)
        self.port.permission_snapshot.side_effect=AssertionError('replayed filesystem access')
        for _ in range(2):
            self.resolve('keep',token)
        self.assertEqual(self.service.publish.call_count,1)
        self.assertEqual(self.service.publish.call_args.args[3][0],'managed.permission-kept')
        with self.assertRaisesRegex(RecordError,'stale'):
            self.resolve('restore',token)
    def test_stale_choice_never_publishes(self):
        for field in ('body','identity','current'):
            old=self.snapshot[field]
            self.snapshot[field]='changed'
            for choice,token in self.preview['receipts'].items():
                with self.subTest(field=field,choice=choice), self.assertRaisesRegex(RecordError,'stale'):
                    self.resolve(choice,token)
            self.snapshot[field]=old
        self.service.publish.assert_not_called()
    def test_restore_without_interlock_refuses(self):
        with self.assertRaisesRegex(RecordError,'restore-unsupported'):
            self.resolve('restore',self.preview['receipts']['restore'])
        self.service.publish.assert_not_called()
    def test_change_at_commit_refuses(self):
        newer=dict(self.snapshot,current='altered')
        self.port.permission_snapshot.side_effect=[self.snapshot,newer]
        with self.assertRaisesRegex(RecordError,'stale'):
            self.resolve('keep',self.preview['receipts']['keep'])
        self.assertNotIn('permission-kept',self.chain)
