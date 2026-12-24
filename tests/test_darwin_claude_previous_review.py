"""A Mac Claude revision may read only its authorized preceding review."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.darwin_claude_pptx import HOST_TOOLS
from colvia.platforms.darwin_claude_pptx_backend import Backend, HostTools
from colvia.platforms.windows_pseudonym_work import READ_RESULT
from colvia.storage.files import PosixFiles

from test_darwin_claude_turn_progress import Transcript, REQUEST
from test_pseudonym_work_reads import Fixture, IDS, SHORT, THREAD, digest


# Contents are available to the synthetic host fixture. A synthetic caller in
# the stream test must derive its edit anchor from the actual tool response.
PRIOR = '# Prior review\n' + 'Preserve approved section.\n'*420 + '## Change this heading\n'
REPLACEMENT = '## Updated heading\n'


@unittest.skipUnless(os.name=='posix','Mac host fixture uses POSIX file identity')
class MacPreviousReviewTests(unittest.TestCase):
    def fixture(self, prior=PRIOR.encode(), *, approved=True):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        path = root/'result.md'
        files = PosixFiles()
        files.create(path, prior)
        fixture = Fixture(root,path,lambda:files.read(path),source=SHORT)
        fixture.work.initial = digest(prior)
        # Isolate the host from the common review grant/selection policy. This
        # fixture supplies the common interface's already-authorized result SHA.
        fixture.work.previous_result_sha256 = digest(prior) if approved else None
        host = HostTools(fixture.work,files,path,THREAD)
        host.begin_turn(THREAD,REQUEST)
        return fixture,host,path

    def ready(self, host):
        value = host.invoke('prepare_copy', IDS)
        host.response_sent('prepare_copy',value)
        return value

    def rejected(self, host, args, code=None):
        with self.assertRaises(RecordError) as exc:
            host.invoke(READ_RESULT,args)
        if code:
            self.assertEqual(exc.exception.code,'scoped-git-pseudonym-'+code)

    def effects(self, fixture, host, terminal):
        # Exercise the actual post-turn verifier with only synthetic protected
        # inputs and an isolated config path. No real Claude process is involved.
        work=fixture.work
        files=fixture.files
        files.create(work.root/'source.pptx',fixture.document.read_bytes())
        files.create(work.root/'names.json',canonical_bytes({'Vendor A':'Private fixture name'}))
        backend=Backend.__new__(Backend)
        backend.work,backend.host,backend.files,backend.created=work,host,files,{}
        backend.receipt=None
        backend.env={'CLAUDE_CONFIG_DIR': str(fixture.authority/'synthetic-config')}
        backend.server_evidence={}
        backend.managed={}
        backend.in_place=False
        result=backend.confirm_claude_effects(SimpleNamespace(tools=HOST_TOOLS),None,terminal,
                                              lambda:None,monotonic()+10)
        return backend.receipt,result

    def test_stream_reads_previous_pages_before_first_edit_and_latest_after(self):
        fixture,host,path = self.fixture()
        stream = Transcript(host,allow_information_extensions=True)
        observed={}
        def revision():
            ready = yield from stream.call('prepare_copy',IDS)
            previous = ready['previous_result_sha256']
            self.assertEqual(previous,ready['before_sha256'])
            self.assertFalse(ready['target_empty'])
            first = yield from stream.call(READ_RESULT,dict(IDS,sha256=previous,part=1))
            self.assertGreater(first['parts'],1)
            pages = [first['markdown']]
            for part in range(2,first['parts']+1):
                response = yield from stream.call(READ_RESULT,dict(IDS,sha256=previous,part=part))
                pages.append(response['markdown'])
            body = ''.join(pages)
            self.assertIsNone(host.edited)
            # The caller receives the anchor by reading the actual prior result.
            anchor = body.splitlines(keepends=True)[-1]
            edited = yield from stream.call('edit_copy',dict(IDS,old_text=anchor,
                                                    before_sha256=previous,markdown=REPLACEMENT))
            latest = edited['after_sha256']
            response = yield from stream.call(READ_RESULT,dict(IDS,sha256=latest,part=first['parts']))
            observed.update(previous=previous, latest=latest, original=body, final_page=response['markdown'])
        terminal = stream.finish(revision())
        self.assertEqual(terminal.subtype,'success')
        self.assertFalse(terminal.permission_denied)
        self.assertEqual(observed['original'],PRIOR)
        self.assertEqual(path.read_text(),PRIOR.rsplit('##',1)[0]+REPLACEMENT)
        self.assertTrue(observed['final_page'].endswith(REPLACEMENT))
        self.assertEqual(host.edited,observed['latest'])
        receipt, effects = self.effects(fixture,host,terminal)
        self.assertEqual(receipt['edit_sha256'],host.edited)
        self.assertTrue(all(item['pass'] for item in effects.values()))
        self.rejected(host,dict(IDS,sha256=observed['previous']),'result-version')

    def test_prior_read_requires_current_ready_delivery_and_authorized_hash(self):
        fixture,host,path = self.fixture()
        expected = fixture.work.previous_result_sha256
        args = dict(IDS,sha256=expected)
        self.rejected(host,args)
        ready = host.invoke('prepare_copy',IDS)
        self.assertEqual(ready['previous_result_sha256'],expected)
        self.rejected(host,args)
        host.response_sent('prepare_copy',ready)
        self.rejected(host,dict(args,sha256='0'*64),'result-version')
        self.rejected(host,dict(args,copy_id='different'),'identity')
        self.rejected(host,dict(args,part=0),'result-check')
        self.rejected(host,dict(args,part=147),'result-check')
        fixture.work.delivered = ('different-session',REQUEST)
        self.rejected(host,args)
        fixture.work.delivered = (THREAD,'different-turn')
        self.rejected(host,args)
        fixture.work.delivered = (THREAD,REQUEST)
        fixture.revoked = True
        self.rejected(host,args)
        self.assertIsNone(host.edited)
        self.assertEqual(path.read_bytes(),PRIOR.encode())

    def test_initial_nonempty_or_empty_target_is_not_a_previous_review(self):
        for initial in (b'',b'Ordinary preexisting file.'):
            fixture,host,path=self.fixture(initial,approved=False)
            ready=self.ready(host)
            self.assertNotIn('previous_result_sha256',ready)
            self.rejected(host,dict(IDS,sha256=ready['before_sha256']),'result-early')
            self.assertIsNone(host.edited)
            self.assertEqual(path.read_bytes(),initial)

    def test_without_edit_cannot_finish_even_after_reading_prior(self):
        fixture,host,path = self.fixture()
        stream=Transcript(host,allow_information_extensions=True)
        def read_only():
            ready=yield from stream.call('prepare_copy',IDS)
            page=yield from stream.call(READ_RESULT,dict(IDS,sha256=ready['previous_result_sha256']))
            self.assertEqual(page['status'],'result')
        terminal=stream.finish(read_only())
        self.assertEqual(terminal.subtype,'success')
        self.assertIsNone(host.edited)
        with self.assertRaises(RecordError):
            self.effects(fixture,host,terminal)
        self.assertEqual(path.read_bytes(),PRIOR.encode())

    def test_same_previous_read_control_request_cannot_replay(self):
        fixture,host,path=self.fixture()
        stream=Transcript(host,allow_information_extensions=True)
        def replay():
            ready=yield from stream.call('prepare_copy',IDS)
            args=dict(IDS,sha256=ready['previous_result_sha256'])
            yield from stream.call(READ_RESULT,args,request_id='previous-read')
            yield from stream.call(READ_RESULT,args,request_id='previous-read')
        with self.assertRaises(RecordError):
            stream.finish(replay())
        self.assertTrue(stream.wire.closed)
        self.assertIsNone(host.edited)
        self.assertEqual(path.read_bytes(),PRIOR.encode())

    def test_same_content_identity_swap_and_mutation_refuse(self):
        for replace in (True,False):
            fixture,host,path=self.fixture()
            ready=self.ready(host)
            if replace:
                other=path.with_suffix('.replacement')
                other.write_bytes(path.read_bytes())
                other.replace(path)
            else:
                path.write_bytes(b'Modified after approval')
            current=path.read_bytes()
            self.rejected(host,dict(IDS,sha256=ready['previous_result_sha256']),'target')
            self.assertEqual(path.read_bytes(),current)
            self.assertIsNone(host.edited)

    def test_prior_text_still_requires_result_safety(self):
        fixture,host,path=self.fixture(b'FORBIDDEN FIXTURE')
        ready=self.ready(host)
        self.rejected(host,dict(IDS,sha256=ready['previous_result_sha256']),'result-check')
        self.assertIsNone(host.edited)
        self.assertEqual(path.read_bytes(),b'FORBIDDEN FIXTURE')

    def test_pending_review_and_unmatched_previous_hash_refuse(self):
        fixture,host,path=self.fixture()
        fixture.driver.prepare.return_value=None
        ready=self.ready(host)
        self.assertEqual(ready['status'],'pending_review')
        self.rejected(host,dict(IDS,sha256=fixture.work.previous_result_sha256))
        self.assertEqual(path.read_bytes(),PRIOR.encode())
        fixture,host,path=self.fixture()
        self.ready(host)
        fixture.work.previous_result_sha256='f'*64
        self.rejected(host,dict(IDS,sha256='f'*64))
        self.assertIsNone(host.edited)


if __name__=='__main__':
    unittest.main()
