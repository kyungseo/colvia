import hashlib,struct,unittest
from dataclasses import replace
from colvia.codec import RecordError
from colvia.git_index import Entry,Index,parse,emit,integrate
from test_foundation_git import GitFixture

class CodecTests(unittest.TestCase):
    def entry(self,path='a',value=b'a',mode=0o100644):return Entry(path.encode(),mode,hashlib.sha1(value).digest())
    def test_flags_unrelated_preserved_selected_zeroes_stat(self):
        a=self.entry();b=replace(self.entry('b'),assume=True,extended=0x4000,stat=(0,1,2,3,4,5,0o100644,7,8,9))
        after=replace(a,oid=b'1'*20)
        raw,tree=integrate(Index('sha1',(a,b)),{'a':a},{'a':after})
        parsed=parse(raw);self.assertEqual(3,parsed.version);self.assertEqual(b.content,parsed.by_path()['b'].content);self.assertEqual((b.assume,b.extended),(parsed.by_path()['b'].assume,parsed.by_path()['b'].extended))
        self.assertEqual((0,0,0,0,0,0,0o100644,0,0,0),parsed.by_path()['a'].stat)
        self.assertEqual(['a'],list(parse(tree).by_path()))
        self.assertEqual((0,0,0,0,0,0,0o100644,0,0,0),parsed.by_path()['b'].stat)
    def test_selected_partial_flags_and_opaque_refuse(self):
        a=self.entry();after=replace(a,oid=b'2'*20)
        for changed,code in [(replace(a,oid=b'3'*20),'partial-staging'),(replace(a,mode=0o100755),'partial-staging'),(replace(a,assume=True),'flags'),
                             (replace(a,extended=0x2000),'flags'),(replace(a,mode=0o120000),'opaque')]:
            with self.assertRaisesRegex(RecordError,code):integrate(Index('sha1',(changed,)),{'a':a},{'a':after})
    def test_checksums_extensions_and_padding(self):
        raw=emit(Index('sha1',(self.entry(),)))
        with self.assertRaisesRegex(RecordError,'checksum'):parse(raw[:-1]+b'x')
        body=raw[:-20]+b'TREE'+struct.pack('!I',3)+b'abc';valid=body+hashlib.sha1(body).digest()
        self.assertEqual(raw,emit(parse(valid)))
        for sig in (b'link',b'sdir',b'ABCD'):
            body=raw[:-20]+sig+struct.pack('!I',0)
            with self.assertRaisesRegex(RecordError,'extension'):parse(body+hashlib.sha1(body).digest())
        with self.assertRaisesRegex(RecordError,'index-checksum-missing'):
            parse(raw[:-20]+b'\0'*20)

    def test_resolve_undo_keeps_exact_bytes_in_live_index_only(self):
        entry=self.entry()
        history=b'a\0' + b'100644\0' + b'0\0' + b'100755\0' + b'k'*40
        original=Index('sha1',(entry,),4,history)
        live,tree=integrate(parse(emit(original)),{'a':entry},{'a':None})
        self.assertEqual(parse(live),Index('sha1',(),4,history))
        self.assertIsNone(parse(tree).resolve_undo)
        self.assertEqual(parse(tree).version,2)
        for bad in (history[:-1],history+history,history.replace(b'100755',b'800755'),history[:-20]+b'\0'*20):
            body=emit(Index('sha1',(entry,)))[:-20]+b'REUC'+struct.pack('!I',len(bad))+bad
            with self.assertRaisesRegex(RecordError,'invalid-index-resolve-undo'):
                parse(body+hashlib.sha1(body).digest())

    def test_v4_paths_and_extended_flags_are_lossless(self):
        prefix='긴 이름/'+'a'*170
        entries=[replace(self.entry(prefix+'/one'),extended=0x2000),
                 replace(self.entry(prefix+'/two'),assume=True,extended=0x4000),
                 self.entry('후속')]
        index=Index('sha1',tuple(entries),4)
        result=parse(emit(index))
        self.assertEqual(result.version,4)
        self.assertEqual([(e.native,e.content,e.assume,e.extended) for e in result.entries],
                         [(e.native,e.content,e.assume,e.extended) for e in entries])
        raw=emit(index)
        bad=raw[:76]+b'\x7f'+raw[77:-20]
        with self.assertRaisesRegex(RecordError,'invalid-index-path-compression'):
            parse(bad+hashlib.sha1(bad).digest())
    def test_v4_larger_than_the_uncompressed_budget_is_refused(self):
        from unittest.mock import patch

        prefix='long' * 60
        index=Index('sha1',tuple(self.entry(prefix+'/item'+str(i)) for i in range(7)),4)
        raw=emit(index)
        self.assertLess(len(raw),1200)
        with patch('colvia.git_index.LIMIT',1200):
            with self.assertRaisesRegex(RecordError,'index-expanded-size-limit'):
                parse(raw)
            with self.assertRaisesRegex(RecordError,'index-expanded-size-limit'):
                emit(index)

    def test_sha256_long_unicode_and_deletion(self):
        a=Entry(('긴이름/'+'a'*200+'/next').encode(),0o100755,b'1'*32)
        raw=emit(Index('sha256',(a,)));self.assertEqual(a.content,parse(raw,'sha256').entries[0].content)
        i,t=integrate(parse(raw,'sha256'),{a.logical:a},{a.logical:None})
        self.assertEqual((),parse(i,'sha256').entries);self.assertEqual(i,t)
    def test_collision_and_parent_entry(self):
        for entries in [(self.entry('a'),self.entry('a/b')),(self.entry('A'),self.entry('a'))]:
            with self.assertRaisesRegex(RecordError,'collision'):emit(Index('sha1',entries))

class NativeIndexTests(GitFixture,unittest.TestCase):
    def test_roundtrip_real_index_tree_and_unrelated_staging(self):
        (self.root/'other').write_bytes(b'unrelated');self.command('add','other')
        original=parse((self.root/'.git/index').read_bytes());old=self.command('write-tree').strip()
        scratch=self.home/'private-index';scratch.write_bytes(emit(original))
        import subprocess
        result=subprocess.run([str(self.git.executable),'-C',str(self.root),'write-tree'],
            env={**self.env,'GIT_INDEX_FILE':str(scratch)},capture_output=True,check=True,timeout=10)
        self.assertEqual(old,result.stdout.strip())
        self.assertIn('other',original.by_path())

    def test_real_version4_with_long_prefix_and_many_files(self):
        from pathlib import Path
        import subprocess

        names=['paths/'+ 'a'*177 + '/한글 1.txt','paths/'+ 'a'*177 + '/한글 2.txt','z.txt']
        for name in names:
            file=self.root/Path(name)
            file.parent.mkdir(parents=True,exist_ok=True)
            file.write_text(name)
        self.command('config','feature.manyFiles','true')
        self.command('config','index.skipHash','false')
        self.command('add','--',*names)
        self.command('update-index','--index-version=4')
        original=parse((self.root/'.git/index').read_bytes())
        self.assertEqual(original.version,4)
        self.assertEqual(set(original.by_path()),{'report.md',*names})
        path=self.home/'v4-index'
        path.write_bytes(emit(original))
        command=[str(self.git.executable),'-C',str(self.root),'ls-files','--stage','-z']
        result=subprocess.run(command,env={**self.env,'GIT_INDEX_FILE':str(path)},
                              capture_output=True,check=True,timeout=10)
        self.assertEqual(result.stdout,self.command('ls-files','--stage','-z'))

    def test_real_split_and_sparse_indexes_are_identified(self):
        index=self.root/'.git/index'
        self.command('update-index','--split-index')
        with self.assertRaisesRegex(RecordError,'git-index-split-extension'):
            parse(index.read_bytes())
        self.command('update-index','--no-split-index')
        for parent in ('inside','outside'):
            (self.root/parent).mkdir()
            (self.root/parent/'file.txt').write_text(parent)
        self.command('add','inside','outside')
        self.command('commit','-qm','Add sparse fixture directories')
        self.command('sparse-checkout','set','--cone','--sparse-index','inside')
        self.assertFalse((self.root/'outside').exists())
        with self.assertRaisesRegex(RecordError,'git-index-sparse-extension'):
            parse(index.read_bytes())

    def test_index_refusals_render_in_both_languages(self):
        from unittest.mock import patch
        from colvia.presentation import failure
        words={
            'git-index-split-extension':('스테이징','split index'),
            'git-index-sparse-extension':('스테이징','sparse'),
            'index-checksum-missing':('체크섬','checksum'),
            'index-checksum-mismatch':('무결성','could not verify'),
            'unmerged-index':('충돌','unresolved conflicts'),
            'selected-partial-staging-conflict':('수락판','accepted review'),
        }
        for code,(ko,en) in words.items():
            for lang,word in [('ko',ko),('en',en)]:
                with self.subTest(code=code,lang=lang), patch('colvia.ui_language.ui_language',return_value=lang):
                    self.assertIn(word,failure(code))

if __name__=='__main__':unittest.main()
