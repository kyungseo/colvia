
"""Chat excludes Work evidence until every eligible accepted body has been screened."""
import json
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.knowledge_ui import agent_notice
from colvia.knowledge_work import WorkSearch
import test_knowledge_agent_work_history as helpers
from test_knowledge_portable import marker

MIB = 1 << 20
WORD = 'Accepted reviewer note.\r\n'


def body_of_size(size, ending, *, separator='\r\n'):
    line = WORD.replace('\r\n',separator)
    length = size-len(ending)
    return line*(length//len(line)) + (' '*(length%len(line))) + ending


class LargeAcceptedEvidenceTests(TestCase):
    def setUp(self):
        sample = helpers.AcceptanceHistoryTests()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.sample, self.root = sample, sample.root
        sample.grant_work()

    def search(self,query):
        return self.sample.sample.cli('search','--agent',query)

    def test_late_credential_withholds_work_on_both_sides_of_one_mib(self):
        for index,size in enumerate((MIB,MIB+1)):
            with self.subTest(size=size):
                tag = 'LateAuthBoundary' + str(index)
                name = 'auth-boundary-' + str(index)
                secret = 'q' * 30
                later = body_of_size(size,'\rapi_key: '+secret+'\r',separator='\r')
                self.assertEqual(size,len(later.encode()))
                self.sample.accepted(name,{name+'-a.md': tag+'\n',name+'-z.md':later})
                result = self.search(tag)
                self.assertEqual(('partial',[]),(result['status'],result['results']))
                self.assertIn('agent-credential-evidence-withheld',result['incomplete'])
                self.assertNotIn(secret,json.dumps(result))

    def test_screened_large_file_stays_local_with_clean_early_evidence(self):
        later = body_of_size(MIB+1,'\r\nLargeTailKeptLocal is the end of the accepted file.\n')
        self.sample.accepted('clean',{'a.md':'AllowedEarlyOrbit phrase.\n','z.md':later})
        early = self.search('AllowedEarlyOrbit')
        self.assertEqual(['Retry decision clean'],[row['title'] for row in early['results']])
        self.assertEqual(['accepted-text-limit'],early['incomplete'])
        self.assertFalse(self.search('LargeTailKeptLocal')['results'])
        local = self.sample.sample.cli('search','LargeTailKeptLocal')
        self.assertTrue(local['results'])
        self.assertIn('로컬 포털',early['notice'])

    def test_unfinished_work_link_is_withheld_and_other_evidence_remains(self):
        term = 'DependencyProofOrbit'
        later = body_of_size(MIB+1,'\r\nA safe but unchecked final line.\n')
        self.sample.accepted('blocked',{'b-a.md':f'{term} first result.\n','b-z.md':later})
        accepted = self.sample.command('ordinary','accepted','blocked')
        # Keep a native, exact proof in the document. The document is still available.
        doc = self.sample.sample.docs/'Plan.md'
        doc.write_text(f'# Independent plan\n\n{term} is discussed here.\n\n'+marker(accepted,'b-a.md').replace('beta','blocked')+'\n',encoding='utf-8')
        select = ('select','--file',str(doc),'--agent')
        offer = self.sample.sample.cli(*select)
        self.sample.sample.cli(*select,'--receipt',offer['receipt'])
        self.sample.accepted('safe',{'safe.md':f'{term} separate evidence.\n'})
        with patch.object(WorkSearch,'screen_large_agent_body',side_effect=RecordError('knowledge-segment-read-limit')):
            result = self.search(term)
        self.assertIn('agent-work-body-unverified',result['incomplete'])
        self.assertCountEqual(['Independent plan','Retry decision safe'],[item['title'] for item in result['results']])
        plan = next(item for item in result['results'] if item['title']=='Independent plan')
        self.assertEqual('적용 확인 필요',plan['relationship'])
        self.assertNotIn('work_links',plan)
        self.assertTrue(any(link['state']=='verified' for item in
                            self.sample.sample.cli('search',term)['results'] for link in item.get('work_links',())))
        with patch('colvia.ui_language.ui_language',return_value='en'):
            self.assertIn('unchecked accepted files',agent_notice(result))

        from colvia.knowledge_work import accepted_knowledge

        def refuse_selection(service,work,root):
            if work=='blocked':
                raise RecordError('accepted-result-changed')
            return accepted_knowledge(service,work,root)

        with patch('colvia.knowledge_work.accepted_knowledge',side_effect=refuse_selection):
            result = self.search(term)
        self.assertIn('work-record-unavailable',result['incomplete'])
        plan = next(item for item in result['results'] if item['title']=='Independent plan')
        self.assertNotIn('work_links',plan)

    def test_share_revoked_while_checking_large_body(self):
        term = 'BeforeRevocationOrbit'
        later = body_of_size(MIB+1,'\r\nOther valid evidence.\n')
        self.sample.accepted('revoked-large',{'a.md':f'{term} early result.\n','z.md':later})
        offer = self.sample.sample.cli('select','--agent-clear')
        original = WorkSearch.screen_large_agent_body
        called = []

        def revoked(search,*args):
            self.sample.sample.cli('select','--agent-clear','--receipt',offer['receipt'])
            called.append(True)
            return original(search,*args)

        with patch.object(WorkSearch,'screen_large_agent_body',revoked):
            result = self.search(term)
        self.assertEqual([True],called)
        self.assertEqual(('partial',[]),(result['status'],result['results']))
        self.assertIn('agent-scope-changed',result['incomplete'])


    def test_crlf_crosses_storage_chunk_and_protected_digest_stays_blocked(self):
        from hashlib import sha256
        from colvia.bodies import CHUNK_LIMIT
        from colvia.knowledge import Snapshot

        term = 'BeforeProtectedOrbit'
        prefix = body_of_size(CHUNK_LIMIT,"\r")
        size = CHUNK_LIMIT + 4096
        later = prefix + "\n" + body_of_size(size-len(prefix)-1,"\r\na verified line.\r\n")
        self.assertEqual(size,len(later.encode()))
        self.sample.accepted('protected-transform',{'a.md':f'{term} linked evidence.\n','z.md':later})
        digest = sha256(later.replace("\r\n","\n").encode()).hexdigest()
        lookup = Snapshot.lookup

        def protect(snapshot,*args,**kwargs):
            snapshot.boundary.digests.add(digest)
            return lookup(snapshot,*args,**kwargs)

        with patch.object(Snapshot,'lookup',protect):
            result = self.search(term)
        self.assertEqual(('partial',[]),(result['status'],result['results']))
        self.assertIn('agent-work-body-unverified',result['incomplete'])
