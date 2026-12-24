"""Selected local restoration and the protection proof across partial saves."""

from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import unittest

from colvia import pseudonym_review_restore as restore
from colvia.codec import RecordError, canonical_bytes
from colvia.scoped_git_records import PSEUDONYM_PLANS


class SaveInterrupted(BaseException):
    pass


class MemoryFiles:
    """Inject failures at the private file publication boundary."""

    def __init__(self):
        self.saved = {}
        self.published = []
        self.before_publish = lambda _path: None
        self.after_publish = lambda _path: None

    def read(self, path, limit):
        if path not in self.saved:
            raise FileNotFoundError
        body = self.saved[path]
        if len(body) > limit:
            raise RecordError('synthetic-read-limit')
        return body

    def create(self, path, body):
        self.before_publish(path)
        if path in self.saved:
            raise FileExistsError
        self.saved[path] = body
        self.published.append(path)
        self.after_publish(path)

    create_private_output = create

    def empty_lock(self, _path):
        return nullcontext()


class PseudonymRetentionTests(unittest.TestCase):
    def setUp(self):
        self.files = MemoryFiles()
        self.work = 'requirements'
        self.target = 'requirements.md'
        self.owner = Path.cwd() / 'synthetic-owner'
        self.registration = SimpleNamespace(sha256='a'*64)
        names = canonical_bytes({'업체 A':'가상청연상점'})
        self.grant = dict(project_id='project-test',document_id='document-test',copy_id='copy-test',
                          result_id='result-test',work=self.work,target=self.target,
                          registration_sha256=self.registration.sha256,
                          source_sha256='b'*64,names_sha256=sha256(names).hexdigest())
        raw = canonical_bytes(self.grant)
        commitment = sha256(raw).hexdigest()
        self.grant_root = self.owner/'pseudonym-work'/commitment
        self.files.create(self.grant_root/'grant.json',raw)
        self.files.create(self.grant_root/'names.json',names)
        self.plan = dict(work=self.work,pseudonym_grant=commitment,preimages={self.target:{}})
        plan = SimpleNamespace(ref=SimpleNamespace(version=min(PSEUDONYM_PLANS)),payload=self.plan)
        self.reviewed = {}
        for revision in (1,2):
            self.reviewed[revision] = dict(state='submission',revision=revision,submission=str(revision)*64,
                                           submission_version=4,reviewed={self.target:f'업체 A · {revision}판 · 〔가림〕\n'})
        self.service = SimpleNamespace(
            authority=SimpleNamespace(root=self.owner,files=self.files),
            current_binding=lambda:(self.registration,None),
            get=lambda _work:(None,{'plan':plan}),
            view=lambda _work,revision:self.reviewed[revision],
        )
        self.files.published.clear()

    def paths(self, revision=1):
        key = restore._restore_key(self.grant,revision,self.reviewed[revision]['submission'])
        leaf = self.grant_root/('v4-'+key+'.md')
        return leaf,leaf.with_suffix('.sha')

    def body(self, revision=1):
        return f'가상청연상점 · {revision}판 · 〔가림〕\n'.encode()

    def restore(self, revision=1, *, approved=True, submission=None):
        selected=self.reviewed[revision]['submission'] if submission is None else submission
        return restore.restore_review(self.service,self.work,revision,selected,confirm=lambda *_:approved)

    def status(self, revision=1):
        return restore.review_restoration_status(self.service,self.plan,self.reviewed[revision])['status']

    def test_cancel_wrong_revision_and_independent_restore_proofs(self):
        self.assertEqual(self.restore(approved=False),{'status':'closed','result_id':None})
        self.assertEqual(self.restore(submission='2'*64),{'status':'denied','result_id':None})
        self.assertEqual(self.files.published,[])
        self.assertEqual(self.status(1),'not-saved')
        self.assertEqual(self.status(2),'not-saved')
        second=self.restore(2)
        self.assertEqual(second['status'],'saved')
        path,proof=self.paths(2)
        self.assertEqual(self.files.published,[proof,path])
        self.assertEqual(self.status(1),'not-saved')
        self.assertEqual(self.status(2),'saved')
        first=self.restore()
        self.assertNotEqual(first['result_id'],second['result_id'])
        leaf,marker=self.paths()
        self.assertEqual(self.files.published,[proof,path,marker,leaf])
        self.assertEqual(self.files.saved[leaf],self.body())
        self.assertEqual(self.files.saved[marker],sha256(self.body()).hexdigest().encode('ascii'))

    def test_known_file_conflict_does_not_publish_a_new_proof(self):
        leaf,marker=self.paths()
        self.files.saved[leaf]=b'an existing unrelated file'
        self.assertEqual(self.restore().get('reason'),'restore-file-conflict')
        self.assertEqual(self.files.published,[])
        self.assertEqual(self.files.saved[leaf],b'an existing unrelated file')
        self.assertNotIn(marker,self.files.saved)
        self.assertEqual(self.status(),'unknown')

    def test_cancelled_retry_after_interrupt_preserves_protection(self):
        leaf,marker=self.paths()
        def interrupt(path):
            if path==leaf:
                raise SaveInterrupted
        self.files.before_publish=interrupt
        with self.assertRaises(SaveInterrupted):
            self.restore()
        self.assertEqual(self.files.published,[marker])
        self.assertNotIn(leaf,self.files.saved)
        self.assertEqual(self.status(),'not-saved')
        self.assertEqual(self.restore(approved=False)['status'],'closed')
        self.files.before_publish=lambda _path: None
        self.assertEqual(self.restore()['status'],'saved')
        self.assertEqual(self.files.published,[marker,leaf])

    def test_failed_proof_prevents_body_publication_and_retry_recovers(self):
        leaf,marker=self.paths()
        def fail(path):
            if path==marker:
                raise OSError
        self.files.before_publish=fail
        self.assertEqual(self.restore().get('reason'),'restore-save-unavailable')
        self.assertNotIn(marker,self.files.saved)
        self.assertNotIn(leaf,self.files.saved)
        self.files.before_publish=lambda _path: None
        self.assertEqual(self.restore()['status'],'saved')
        self.assertEqual(self.files.published,[marker,leaf])

    def test_ambiguous_write_can_be_rechecked_without_another_publish(self):
        leaf,marker=self.paths()
        def uncertain(path):
            if path==leaf:
                raise RecordError('lifecycle-create-outcome-unknown')
        self.files.after_publish=uncertain
        self.assertEqual(self.restore()['status'],'denied')
        self.assertEqual(self.status(),'saved')
        self.assertEqual(self.restore()['status'],'saved')
        self.assertEqual(self.files.published,[marker,leaf])

    def test_legacy_output_is_read_only_until_confirmed_restore(self):
        leaf,marker=self.paths()
        self.files.saved[leaf]=self.body()
        self.assertEqual(self.status(),'saved')
        self.assertNotIn(marker,self.files.saved)
        self.assertEqual(self.restore(approved=False)['status'],'closed')
        self.assertNotIn(marker,self.files.saved)
        self.assertEqual(self.restore()['status'],'saved')
        self.assertEqual(self.files.published,[marker])

    def test_conflicting_proof_never_looks_like_a_verified_saved_result(self):
        leaf,marker=self.paths()
        self.files.saved[leaf]=self.body()
        for proof in (b'f'*64,b'wrong',b'a'*65):
            with self.subTest(length=len(proof)):
                self.files.saved[marker]=proof
                self.assertEqual(self.status(),'unknown')
                self.assertEqual(self.restore()['status'],'denied')
                self.assertEqual(self.files.saved[marker],proof)
                self.assertEqual(self.files.saved[leaf],self.body())
        self.assertEqual(self.files.published,[])

    def test_moved_or_edited_output_keeps_original_proof(self):
        self.assertEqual(self.restore()['status'],'saved')
        leaf,marker=self.paths()
        fingerprint=self.files.saved[marker]
        self.files.saved[leaf] += b'edited content'
        self.assertEqual(self.status(),'unknown')
        self.assertEqual(self.restore().get('reason'),'restore-file-conflict')
        self.files.saved[self.owner/'moved.md']=self.files.saved.pop(leaf)
        self.assertEqual(self.status(),'not-saved')
        self.assertEqual(self.files.saved[marker],fingerprint)
        self.assertEqual(self.restore()['status'],'saved')
        self.assertEqual(self.files.saved[marker],fingerprint)
        self.assertEqual(self.files.saved[leaf],self.body())
