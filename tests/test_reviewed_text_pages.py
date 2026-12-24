"""Page exact retained Work results without reading the checkout."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import json
import os
import unittest
from unittest.mock import patch

from colvia.bodies import CHUNK_LIMIT, TEXT_PAGE_BYTES, ingest_body, reviewed_text_page
from colvia import cli as product_cli
from colvia.cli import main
from colvia.codec import RecordError

import test_foundation_cli as ordinary_fixture
import test_scoped_git_text_auto as protected_fixture


LONG = b'a'*(TEXT_PAGE_BYTES-1) + ('한글 확인\r\n'*13000).encode()
OTHER = LONG + b'Selected only at the end\n'


class RetainedTextPageTests(unittest.TestCase):
    def stored(self, body):
        objects = {}
        def stage(_import, batch):
            objects.update(batch)
        from types import SimpleNamespace
        ref,raw=ingest_body(BytesIO(body),SimpleNamespace(stage=stage),'page-fixture')
        objects[ref]=raw
        return ref,objects

    def test_stream_checks_utf8_and_tail_before_returning_first_page(self):
        data = LONG + b'q'*CHUNK_LIMIT
        ref,objects=self.stored(data)
        first=reviewed_text_page(ref,objects.__getitem__,selection=['project','work','path'])
        self.assertEqual(first['end'],TEXT_PAGE_BYTES-1)
        self.assertEqual(first['text'].encode(),data[:first['end']])
        pieces=[first['text'].encode()]
        page=first
        while page['next']:
            cursor=page['next']
            page=reviewed_text_page(ref,objects.__getitem__,selection=['project','work','path'],cursor=cursor)
            self.assertEqual(page['size'],len(data))
            self.assertEqual(page['sha256'],sha256(data).hexdigest())
            pieces.append(page['text'].encode())
        self.assertEqual(b''.join(pieces),data)

        for tail in (b'\xff',b'\0'):
            binary,stored=self.stored(data+tail)
            refused=reviewed_text_page(binary,stored.__getitem__,selection=['project','work','path'])
            self.assertEqual(('binary',None),(refused['display'],refused['text']))
        last_chunk=tuple(key for key in objects if key.kind=='body.chunk')[-1]
        objects[last_chunk]=objects[last_chunk]+b'damaged'
        with self.assertRaises(RecordError):
            reviewed_text_page(ref,objects.__getitem__,selection=['project','work','path'])

    def test_cursor_can_neither_switch_selection_nor_start_inside_utf8(self):
        ref,objects=self.stored(LONG)
        page=reviewed_text_page(ref,objects.__getitem__,selection=['one','file'])
        token=page['next']
        with self.assertRaisesRegex(RecordError,'reviewed-text-selection-changed'):
            reviewed_text_page(ref,objects.__getitem__,selection=['two','file'],cursor=token)
        broken=token.rsplit(':',1)[0]+':'+str(page['end']+1)
        with self.assertRaisesRegex(RecordError,'reviewed-text-selection-changed'):
            reviewed_text_page(ref,objects.__getitem__,selection=['one','file'],cursor=broken)


@unittest.skipUnless(os.name=='posix','Local Git and CLI fixture require the POSIX host')
class WorkTextJourney(unittest.TestCase):
    def fixture(self, kind):
        sample=kind()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.addCleanup(sample.tearDown)
        return sample

    def read_all(self, read, expected):
        chunks=[]
        page=read()
        first=page
        while True:
            data=page['text'].encode()
            self.assertLessEqual(len(data),TEXT_PAGE_BYTES)
            self.assertEqual(page['sha256'],sha256(expected).hexdigest())
            chunks.append(data)
            if page.get('next') is None:
                break
            page=read(page['next'])
        self.assertEqual(b''.join(chunks),expected)
        self.assertEqual(read(),first)
        return first

    def test_ordinary_revise_submit_accept_and_reopen_exact_long_result(self):
        sample=self.fixture(ordinary_fixture.CLITests)
        # The CLI child must use the same source or exact ZIP as this process.
        sample.prefix[5]=str(Path(product_cli.__file__).parents[1])
        plan=sample.plan()
        sample.call('ordinary','approve','report','--receipt',plan['receipt'],'--statement','Approved')
        sample.call('ordinary','start','report')
        path=sample.root/'report.md'
        def submit(data):
            path.write_bytes(data)
            return sample.call('ordinary','submit','report','--summary','Ready',
                               '--passed','원본 보존::확인','--passed','집계 대조::확인')
        submit(LONG)
        first=sample.call('ordinary','review','report')
        sample.call('ordinary','revise','report','--receipt',first['receipt'],'--statement','Check another requirement')
        submit(OTHER)
        accepted=sample.call('ordinary','review','report')
        sample.call('ordinary','accept','report','--receipt',accepted['receipt'],'--statement','Accept second revision')
        pinned=sample.call('ordinary','accepted','report','--revision','2')
        path.write_bytes(b'Unrelated current file')
        args=('ordinary','accepted','report','--revision','2','--path','report.md')
        page=self.read_all(lambda cursor=None:sample.call(*args,*(['--cursor',cursor] if cursor else []))['content']['after'],OTHER)
        historical=('ordinary','content','report','report.md','--revision','1')
        self.read_all(lambda cursor=None:sample.call(*historical,*(['--cursor',cursor] if cursor else []))['after'],LONG)
        result=sample.call(*historical,'--cursor',page['next'],code=2)
        self.assertEqual('reviewed-text-selection-changed',result['error'])
        selected=sample.call(*args)
        self.assertEqual((2,pinned['submission'],pinned['decision']),
                         (selected['revision'],selected['submission'],selected['decision']))
        self.assertIn('--cursor',sample.call(*args,machine=False))

    def test_protected_review_and_accepted_path_read_the_stored_result(self):
        sample=self.fixture(protected_fixture.TextAutoCases)
        sample.add_eol_fixture()
        sample.approve_plan()
        work=sample.work_name
        base=sample.scoped_args('view')[:-3]
        def command(*args, code=0):
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main([*base,*args]),code,output.getvalue())
            return json.loads(output.getvalue())
        def start(directory,_plan):
            (directory/'editing'/'value.ts').write_bytes(LONG)
            return {'protected':True,'closed':True,'child':'closed','probe_sha256':'a'*64}
        with patch.object(sample.runner,'start',start),patch.object(sample.runner,'check',return_value={
                'exit':0,'stdout':'synthetic verified','stderr':''}):
            sample.cli('start')
            review=sample.cli('submit')
        selected=('scoped-git','view',work,'--revision','1','--submission',review['submission'],'--path','value.ts')
        old_page=self.read_all(lambda cursor=None:command(*selected,*(['--cursor',cursor] if cursor else []))['after'],LONG)
        before=sample.command('rev-parse','HEAD')
        sample.accept(review)
        self.assertEqual(sample.command('rev-parse','HEAD'),before)
        sample.target.write_bytes(b'Current drift\n')
        accepted=('ordinary','accepted',work,'--revision','1','--submission',review['submission'],'--path','value.ts')
        self.read_all(lambda cursor=None:command(*accepted,*(['--cursor',cursor] if cursor else []))['content']['after'],LONG)
        self.assertEqual(command(*accepted,'--cursor',old_page['next'],code=2)['error'],'reviewed-text-selection-changed')
        self.assertEqual(command('scoped-git','view',work,'--revision','1','--path','names.json',code=2)['error'],
                         'path-not-in-accepted-result')

