"""Shared Git candidate semantics with platform-owned process and file effects.

The caller supplies native identity, index mode, hook and durability operations.
This layer does not select a platform or make an OS permission decision.
"""
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path, PurePosixPath
import json
import hashlib,os,stat
from .owned_install_files import present
from ..adapters.git import PENDING_OPERATIONS,read_file,_absolute
from ..codec import RecordError,canonical_bytes,decode_canonical,require
from ..credentials import GitContentRefusal, asset_review_prefix, inspect_chunks, opaque_review_path, protected_git_path, screen_candidate
from ..git_index import Entry,Index,parse,emit,integrate,LIMIT
from .observation_port import location,selected
from ..storage.sqlite import _token

def digest(raw):return hashlib.sha256(raw).hexdigest()
def absent(path):return not present(path)

def validate_git_author(identity):
    require(type(identity) is dict and set(identity)=={'name','email','date'},'git-author-required')
    for value in identity.values():
        require(type(value) is str and 0<len(value)<=256 and not any(c in value for c in '\0\n\r'),'invalid-git-author')
    require(not any(c in identity['name']+identity['email'] for c in '<>'),'invalid-git-author')

def validate_candidate_input(message, identity):
    require(type(message) is str and 0<len(message.encode())<=65536 and '\0' not in message,'invalid-git-message')
    validate_git_author(identity)


EOL_ERROR = 'git-line-ending-conversion-required'


def crlf_count(chunks, entry, *, allow_lf):
    """Verify the original, including a CRLF split between retained chunks."""
    sha = hashlib.sha256()
    size = cr = lf = pairs = 0
    pending = False
    for part in chunks:
        require(type(part) is bytes, 'invalid-git-body')
        if not part:
            continue
        sha.update(part)
        size += len(part)
        cr += part.count(b'\r')
        lf += part.count(b'\n')
        pairs += part.count(b'\r\n') + int(pending and part.startswith(b'\n'))
        pending = part.endswith(b'\r')
    require(size == entry['size'] and sha.hexdigest() == entry['sha256'], 'git-body-mismatch')
    require((not cr and (allow_lf or not lf)) or cr == lf == pairs, EOL_ERROR)
    return pairs


def lf_chunks(chunks):
    pending = b''
    for chunk in chunks:
        data = pending + chunk
        pending = b'\r' if data.endswith(b'\r') else b''
        if pending:
            data = data[:-1]
        if data:
            yield data.replace(b'\r\n', b'\n')
    require(not pending, EOL_ERROR)


def conversion_record(path, entry, chunks, count, algorithm):
    size = entry['size'] - count
    oid = hashlib.new(algorithm, ('blob %d\0' % size).encode())
    original, converted = hashlib.sha256(), hashlib.sha256()
    remaining = count

    def verified():
        nonlocal remaining
        for part in lf_chunks(chunks):
            remaining -= part.count(b'\n')
            require(b'\r' not in part, EOL_ERROR)
            original.update(part.replace(b'\n', b'\r\n'))
            converted.update(part)
            oid.update(part)
            yield part
    inspect_chunks(verified(), path)
    require(remaining == 0 and original.hexdigest() == entry['sha256'], EOL_ERROR)
    return dict(crlf_count=count, accepted_sha256=entry['sha256'],
                git_sha256=converted.hexdigest(), oid=oid.hexdigest())


class GitCandidate:
    child_pending=False
    @contextmanager
    def exclusion(self):
        require(not self.locked,'git-integration-lock-reentry')
        lock=self.scratch/'integration.lock'
        try:self.files.create(lock,b'')
        except FileExistsError:require(self.files.read(lock)==b'','invalid-git-integration-lock')
        with self.files.exclusion(lock):
            self.locked=True
            try:yield
            finally:self.locked=False

    def child_options(self,args):
        return {}

    def command(self,args,*,input_bytes=b'',input_path=None,index=None,identity=None,allowed=(0,),event=lambda *_:None,invocation=lambda *_:None):
        require(asdict(location(self.root))==self.root_identity,'git-workspace-moved')
        require(not any((self.scratch/'hooks').iterdir()),'git-hooks-staging-not-empty')
        env=dict(self.env)
        if index is not None:
            require(Path(index).is_relative_to(self.scratch),'git-private-index-required');env['GIT_INDEX_FILE']=str(index)
        if identity is not None:
            validate_git_author(identity)
            for prefix in ('GIT_AUTHOR_','GIT_COMMITTER_'):
                env.update({prefix+'NAME':identity['name'],prefix+'EMAIL':identity['email'],prefix+'DATE':identity['date']})
        command=[str(self.git.executable),'--no-optional-locks','-c','core.fsmonitor=false',
            '-c','core.untrackedCache=false','-c','core.hooksPath='+str(self.scratch/'hooks'),
            '-c','gc.auto=0','-c','maintenance.auto=false','-c','core.fsync=all','-c','core.fsyncMethod=fsync','-C',str(self.root),*args]
        with self.git.guard_executable():
            invocation(command,env)
            # Both native runners return only after verifying child closure.
            require(not self.child_pending,'git-child-outcome-unknown')
            self.child_pending=True
            result=self.children.run(command,cwd=self.root,env=env,input_bytes=input_bytes,input_path=input_path,event=event,
                                     **self.child_options(args))
            self.child_pending=False
        require(result.code in allowed,'git-integration-command-failed')
        return result

    def _check_attributes(self,paths,*source,index=None,text_values=None):
        names=('filter','text','eol','working-tree-encoding','ident')
        request=b''.join(path.encode()+b'\0' for path in paths)
        unavailable='git-attributes-unavailable'
        try:
            result=self.command(['check-attr','-z','--stdin',*source,*names],
                                input_bytes=request,index=index)
        except RecordError as exc:
            if exc.code!='git-integration-command-failed':raise
            raise RecordError(unavailable) from None
        require(not result.stderr,unavailable)
        parts=result.stdout.split(b'\0')
        require(parts[-1]==b'' and len(parts)==1+3*len(paths)*len(names),unavailable)
        offset=0
        for path in paths:
            attributes = {}
            for name in names:
                require(parts[offset]==path.encode() and parts[offset+1]==name.encode(),unavailable)
                value=parts[offset+2]
                attributes[name] = value
                require(value in (b'unspecified',b'unset') or
                        (name=='text' and value in (b'auto',b'set')) or
                        (name=='eol' and value in (b'crlf',b'lf')),'git-transform-not-supported')
                offset+=3
            if text_values is not None:
                text_values[path] = (attributes['text'], attributes['eol'])
        return result.stdout

    @staticmethod
    def _line_endings(conf,attributes):
        # Preserve the exact accepted bytes. Never run a clean driver or
        # change user configuration to prove that a conversion is harmless.
        off={'false','no','off','0'}
        on={'true','yes','on','1'}
        def setting(key,default,allowed):
            values=[v.lower() for v in conf.get(key,[default])]
            require(all(v in allowed for v in values),'git-transform-not-supported')
            return values[-1]
        auto=setting('core.autocrlf','false',on | off | {'input'})
        eol=setting('core.eol','native',{'lf','crlf','native'})
        safe=setting('core.safecrlf','false',on | off | {'warn'})
        checkout_crlf=auto in on or (auto in off and
            (eol=='crlf' or (eol=='native' and os.name=='nt')))
        policy = {}
        for path, (text, ending) in attributes.items():
            explicit = ending in (b'crlf', b'lf')
            if text == b'unset' or (text == b'unspecified' and auto in off and not explicit):
                continue
            target = ending == b'crlf' if explicit else checkout_crlf
            policy[path] = (target, target and (safe not in off or explicit))
        return policy

    @staticmethod
    def _literal_batches(paths):
        # Bound the command line, including Windows quoting and long names.
        remaining = list(paths)
        while remaining:
            batch, size = {}, 0
            while remaining and size < 12000:
                path = remaining.pop()
                batch[path.encode()] = path
                size += 2 * len(path.encode()) + 3
            yield batch

    def _confirm_crlf(self, paths):
        # Ask Git for its classification without running a clean/smudge driver.
        for batch in self._literal_batches(paths):
            result = self.git._run(self.root, ['--literal-pathspecs', 'ls-files', '--eol',
                                   '--cached', '--others', '-z', '--', *batch.values()])
            require(not result.stderr and result.stdout.endswith(b'\0'), EOL_ERROR)
            for row in result.stdout[:-1].split(b'\0'):
                meta, sep, name = row.partition(b'\t')
                require(sep and name in batch, EOL_ERROR)
                del batch[name]
                fields = meta.split(None, 2)
                require(len(fields) == 3 and fields[0] in (b'i/', b'i/lf', b'i/none')
                        and fields[1] == b'w/crlf' and fields[2].strip() in (
                            b'attr/', b'attr/text', b'attr/text=auto',
                            b'attr/text eol=crlf', b'attr/text=auto eol=crlf'), EOL_ERROR)
            require(not batch, EOL_ERROR)

    def _converted(self, policy, changes, body, assets, context):
        selected = {entry['path']: entry for entry in context['selected']}
        conversions = {}
        for path, (target, guarded) in policy.items():
            entry = changes[path]
            if entry is None:
                continue
            count = crlf_count(body(path), entry, allow_lf=not guarded)
            if count:
                require(target and path not in assets, EOL_ERROR)
                require(entry == selected.get(path), 'git-accepted-files-changed')
                conversions[path] = conversion_record(path, entry, body(path), count, context['algorithm'])
        if conversions:
            self._confirm_crlf(conversions)
        return conversions

    def observe_config(self,top,paths,branch,algorithm,*,line_endings=None):
        # Use the original read port so configured hook paths remain visible.
        raw=self.git._run(self.root,('config','--null','--list','--show-origin'),limit=4*1024*1024).stdout
        values=self.git._run(self.root,('config','--null','--list'),limit=4*1024*1024).stdout
        conf={}
        for entry in values.split(b'\0'):
            if not entry:continue
            key,sep,value=entry.partition(b'\n');key=key.decode('utf-8');value=value.decode('utf-8') if sep else 'true'
            conf.setdefault(key,[]).append(value)
        disabled=lambda v:v.lower() in ('false','no','off','0')
        for key,values in conf.items():
            if key in ('core.sparsecheckout','core.sparsecheckoutcone','index.sparse'):
                require(all(disabled(v) for v in values),'git-index-sparse-extension')
            if key=='core.splitindex':
                require(all(disabled(v) for v in values),'git-index-split-extension')
            if key=='index.skiphash':
                require(all(disabled(v) for v in values),'git-index-checksum-disabled')
            if key=='commit.gpgsign':
                require(all(disabled(v) for v in values),'git-config-requires-manual-integration')
            if key=='core.sharedrepository':require(all(v in ('0','false','umask') for v in values),'git-shared-repository-manual-integration')
            if key.startswith('extensions.'):
                require(key in ('extensions.objectformat','extensions.worktreeconfig','extensions.refstorage'),'git-extension-not-supported')
                if key=='extensions.refstorage':require(values==['files'],'git-ref-storage-not-supported')
            require(not key.endswith('.promisor') or all(disabled(v) for v in values),'git-promisor-not-supported')
        # A registered driver alone does not transform a path. Refuse driver
        # names indistinguishable from check-attr's two inactive markers.
        drivers={key[7:].rpartition('.')[0] for key in conf if key.startswith('filter.')}
        require(not drivers.intersection({'unset','unspecified'}),'git-transform-not-supported')
        require('attr.tree' not in conf and 'GIT_ATTR_SOURCE' not in self.env,'git-attributes-unavailable')
        common=Path(top.common.path)
        for name in PENDING_OPERATIONS:
            require(absent(Path(top.gitdir.path)/name),'git-operation-in-progress')
        for name in ('info/grafts','shallow','objects/info/alternates','objects/info/http-alternates'):
            require(absent(common/name),'git-alternate-history-not-supported')
        pack=common/'objects/pack'
        if not absent(pack):require(not any(p.name.endswith('.promisor') for p in pack.iterdir()),'git-promisor-not-supported')
        require(not self.command(['for-each-ref','--format=%(refname)','refs/replace/']).stdout,'git-replacement-history-not-supported')
        result=self.git._run(self.root,('config','--path','--get','core.hooksPath'),allowed=(0,1),limit=32768)
        hooks=_absolute(self.root,result.stdout.rstrip(b'\n')) if result.code==0 else common/'hooks'
        if not absent(hooks):
            location(hooks)
            for child in hooks.iterdir():
                if child.name.endswith('.sample'):continue
                self.require_inactive_hook(child)
        ref=self.ref(branch,algorithm)
        attributes={}
        attrs=self._check_attributes(paths,text_values=attributes)
        policy=self._line_endings(conf,attributes)
        if line_endings is not None:
            line_endings.update(policy)
        if policy:
            require(not any(PurePosixPath(p).name.casefold()=='.gitattributes' for p in paths),
                    'git-transform-not-supported')
        if drivers or policy:
            # A local edit must not hide a filter still in the index or HEAD.
            # These views are gates. Their identities are bound separately
            # and can change during our own approved ref/index transition.
            for source in (['--cached'] if ref is None else ['--cached', '--source='+ref]):
                view = {}
                self._check_attributes(paths, source, text_values=view)
                if line_endings is not None:
                    for path in policy:
                        if view[path] != attributes[path]:
                            # A local override must never authorize conversion.
                            line_endings[path] = (False, policy[path][1])
        return digest(raw+attrs),str(hooks),ref

    def ref(self,branch,algorithm):
        result=self.command(['show-ref','--verify','--hash',branch],allowed=(0,1,128))
        if result.code==0:
            value=result.stdout.strip().decode('ascii');require(len(value)==hashlib.new(algorithm).digest_size*2 and all(c in '0123456789abcdef' for c in value),'invalid-git-ref');return value
        require(not result.stdout,'git-ref-unavailable')
        # Absence is checked by rev-parse as well; malformed/broken loose refs
        # must not be confused with an unborn branch.
        top=self.git.topology(self.root);loose=Path(top.common.path)/branch
        require(absent(loose),'git-ref-unavailable')
        listed=self.command(['for-each-ref','--format=%(refname)',branch])
        require(not listed.stdout and not listed.stderr,'git-ref-unavailable')
        return None

    def index_id(self, path, previous):
        return self.file_id(path)

    def snapshot(self,paths,*,line_endings=None,previous_index=None):
        require(self.locked,'git-integration-lock-required')
        top=self.git.topology(self.root);require(top.root.path==str(self.root),'git-root-required')
        algorithm=self.command(['rev-parse','--show-object-format']).stdout.strip().decode('ascii')
        require(algorithm in ('sha1','sha256'),'unsupported-git-object-format')
        rawhead=read_file(Path(top.gitdir.path)/'HEAD',4096)
        require(rawhead.startswith(b'ref: refs/heads/') and rawhead.endswith(b'\n') and rawhead.count(b'\n')==1,'attached-git-branch-required')
        branch=rawhead[5:-1].decode('utf-8')
        inspect_chunks([branch.encode()], 'branch')
        self.command(['check-ref-format',branch])
        require(self.command(['symbolic-ref','-q',branch],allowed=(0,1)).code==1,'symbolic-target-branch-not-supported')
        for target in (Path(top.common.path)/branch,Path(top.common.path)/'packed-refs'):
            for parent in target.parents:
                if not absent(parent):location(parent)
            if not absent(target):read_file(target,64*1024*1024)
        members=self.git._run(self.root,('worktree','list','--porcelain','-z')).stdout
        require(members.split(b'\0').count(b'branch '+branch.encode())==1,'git-branch-in-another-worktree')
        config,hooks,ref=self.observe_config(top,paths,branch,algorithm,line_endings=line_endings);index=Path(top.gitdir.path)/'index'
        i0=None if absent(index) else read_file(index,LIMIT)
        parsed=Index(algorithm,()) if i0 is None else parse(i0,algorithm)
        topology=asdict(top);topology['members']=list(topology['members'])
        from ..git_registration import captured_git
        return dict(topology=topology,algorithm=algorithm,branch=branch,head=rawhead.hex(),
            ref=ref,index=None if i0 is None else digest(i0),
            index_native=None if i0 is None else self.index_id(index, previous_index),index_mode=None if i0 is None else self.index_mode(index),config=config,hooks=hooks,
            selected=list(selected(self.root,paths,byte_limit=2*1024*1024*1024,
                modes={path:format(e.mode,'o') for path,e in parsed.by_path().items()})),**captured_git(self.git)),i0,parsed

    def tree(self,oid,algorithm,*,paths=None):
        if oid is None:return {}
        args = ['ls-tree','-r','-z','--full-tree',oid]
        if paths is not None:
            args = ['--literal-pathspecs', *args, '--', *paths]
        raw=self.read_objects(args);entries=[]
        for row in raw.split(b'\0'):
            if not row:continue
            header,name=row.split(b'\t',1);mode,kind,sha=header.split(b' ')
            require(kind in (b'blob',b'commit'),'unsupported-git-tree-entry')
            entries.append(Entry(name,int(mode,8),bytes.fromhex(sha.decode('ascii'))))
        value=parse(emit(Index(algorithm,tuple(entries))),algorithm)
        return value.by_path()

    def read_objects(self, args, limit=16*1024*1024):
        # Read-only commands use bounded pipes on both platforms. Raw object
        # bodies, patch bytes and errors must never enter effect-child receipts.
        require(asdict(location(self.root))==self.root_identity, 'git-workspace-moved')
        return self.git._run(self.root, ['--no-replace-objects', *args], limit=limit).stdout

    def protected_old_paths(self, paths, head):
        protected = []
        for path in paths:
            previous = head.get(path)
            if previous is None:
                continue
            oid = previous.oid.hex()
            if protected_git_path(path) or opaque_review_path(path) or previous.mode not in (0o100644, 0o100755):
                protected.append(path)
                continue
            size = int(self.read_objects(['cat-file', '-s', oid], limit=64))
            if size > 16*1024*1024:
                protected.append(path)
                continue
            raw = self.read_objects(['cat-file', 'blob', oid])
            try:
                inspect_chunks((raw[i:i+65536] for i in range(0, len(raw), 65536)), path)
            except GitContentRefusal:
                protected.append(path)
        return protected

    def review_diff(self, oldtree, tree, head, after, body, assets=None):
        assets = assets or {}
        limit = 16*1024*1024
        protected = self.protected_old_paths(sorted(after), head)
        # Only non-sensitive preimages are eligible for a native patch.
        # A literal exclude also covers deleted paths and avoids rename pairs.
        # Excluding an old file also excludes additions beneath its former
        # pathname. Display each of those replacements explicitly.
        hidden = set(protected) | set(assets)
        descendants = [p for p in after if any(str(parent) in hidden for parent in PurePosixPath(p).parents)]
        excludes = [':(top,exclude,literal)' + (head.get(p) or after[p]).native.decode('utf-8') for p in sorted(hidden)]
        args = ['diff-tree', '--no-commit-id', '--no-ext-diff', '--no-textconv',
                '--no-renames', '--no-color', '--text', '-r', '-p', oldtree, tree, '--', *excludes]
        patch = bytearray(asset_review_prefix(assets))
        require(len(patch) < limit, 'git-review-output-limit')
        patch.extend(self.read_objects(args, limit - len(patch)))
        for path in sorted((set(protected) | set(descendants)) - set(assets)):
            note = 'previous content withheld; ' if path in hidden else ''
            patch.extend(('\n' + json.dumps(path, ensure_ascii=False) + ' — ' + note).encode())
            entry = after[path]
            if entry is None:
                patch.extend(b'file deleted.\n')
            else:
                patch.extend(('new file content (mode %o):\n' % entry.mode).encode())
                patch.extend(b'+')
                for chunk in body(path):
                    shown = chunk.replace(b'\n', b'\n+')
                    require(len(patch) + len(shown) <= limit, 'git-review-output-limit')
                    patch.extend(shown)
            require(len(patch) <= limit, 'git-review-output-limit')
        return bytes(patch)

    def check_legacy_display(self, manifest):
        # Old receipts bind the original raw diff. Never silently repurpose a
        # receipt if the view needs redaction. A new operation can prepare it.
        context = manifest['context']
        head = self.tree(context['ref'], context['algorithm'])
        require(not self.protected_old_paths(manifest['paths'], head),
                'git-credential-new-preview-required')

    def prepare(self, operation, changes, body, *, message, identity):
        validate_candidate_input(message, identity)
        assets = screen_candidate(changes, body, message, identity, operation)
        return self._prepare_screened(operation, changes, body, message=message, identity=identity, assets=assets)

    def _prepare_screened(self,operation,changes,body,*,message,identity,assets):
        """Called with pinned body references already inspected before taking the effect lock."""
        require(self.locked,'git-integration-lock-required');_token(operation)
        validate_candidate_input(message, identity)
        paths=sorted(changes);require(0<len(paths)<=100000,'git-selection-limit')
        line_endings={}
        context,i0,index=self.snapshot(paths,line_endings=line_endings);head=self.tree(context['ref'],context['algorithm'])
        # Reject an exact, nonempty copy of a removed or replaced sensitive blob in
        # another selected path before writing any candidate body or object.
        sensitive_oids = {head[p].oid for p in paths if changes[p] is None and p in head and protected_git_path(p)}
        old_npm = [p for p in paths if p in head and p.rsplit('/', 1)[-1].lower() == '.npmrc']
        if old_npm and len(paths) > 1:
            sensitive_oids.update(head[p].oid for p in self.protected_old_paths(old_npm, head))
        if sensitive_oids:
            for path, entry in changes.items():
                if entry is None or not entry['size']:
                    continue
                oid = hashlib.new(context['algorithm'], b'blob ' + str(entry['size']).encode() + b'\0')
                for chunk in body(path):
                    oid.update(chunk)
                if oid.digest() in sensitive_oids:
                    raise GitContentRefusal('protected-copy', path, None)
        conversions = self._converted(line_endings, changes, body, assets, context)
        if conversions:
            original = body
            changes = changes.copy()
            for path, row in conversions.items():
                if bytes.fromhex(row['oid']) in sensitive_oids:
                    raise GitContentRefusal('protected-copy', path, None)
                changes[path] = dict(changes[path], size=changes[path]['size']-row['crlf_count'],
                                     sha256=row['git_sha256'])

            def body(path):
                return lf_chunks(original(path)) if path in conversions else original(path)
        area=self.scratch/operation;self.files.create_directory(area);after={}
        staged=index.by_path()
        for n,path in enumerate(paths):
            entry=changes[path]
            if entry is None:after[path]=None;continue
            source=area/('body-'+str(n));count=0;sha=hashlib.sha256()
            gitsha=hashlib.new(context['algorithm']);gitsha.update(('blob '+str(entry['size'])+'\0').encode())
            with self.files.create_stream(source) as stream:
                for chunk in body(path):
                    require(type(chunk) is bytes,'invalid-git-body');count+=len(chunk);sha.update(chunk);gitsha.update(chunk)
                    require(count<=entry['size'],'git-body-size-mismatch')
                    require(stream.write(chunk)==len(chunk),'git-body-short-write')
            require(count==entry['size'] and sha.hexdigest()==entry['sha256'],'git-body-mismatch')
            oid=self.command(['hash-object','-w','--no-filters','--stdin'],input_path=source).stdout.strip()
            require(oid.decode()==gitsha.hexdigest(),'git-blob-body-mismatch')
            native=(staged.get(path) or head.get(path))
            after[path]=Entry(native.native if native else path.encode(),int(entry['mode'],8),bytes.fromhex(oid.decode()))
        i1,tree_index=integrate(index,head,after)
        for name,raw in [('i0',i0 or b''),('i1',i1),('candidate-index',tree_index)]:self.files.create(area/name,raw)
        tree=self.command(['write-tree'],index=area/'candidate-index').stdout.strip().decode()
        if any(PurePosixPath(p).name.casefold()=='.gitattributes' for p in paths):
            # The commit index excludes unrelated staging. The replacement
            # index retains it, so their inherited attributes may differ.
            for view in ('candidate-index','i1'):
                attributes={}
                self._check_attributes(paths,'--cached',index=area/view,text_values=attributes)
                require(not any(v in (b'set',b'auto') or e in (b'lf',b'crlf') for v,e in attributes.values()),
                        'git-transform-not-supported')
        args=['commit-tree','--no-gpg-sign',tree]
        if context['ref'] is not None:args+=['-p',context['ref']]
        commit=self.command(args,input_bytes=message.encode(),identity=identity).stdout.strip().decode()
        # An empty tree is an object, not a ref. This is safe for an unborn HEAD.
        oldtree=context['ref'] or self.command(['hash-object','-t','tree','-w','--stdin']).stdout.strip().decode()
        require(not context['ref'] or tree!=self.command(['rev-parse',context['ref']+'^{tree}']).stdout.strip().decode(),'git-no-candidate-change')
        patch=self.review_diff(oldtree, tree, head, after, body, assets)
        self.files.create(area/'diff',patch)
        now,_,_=self.snapshot(paths);require(now==context,'git-candidate-context-changed')
        manifest=dict(operation=operation,context=context,paths=paths,new=commit,tree=tree,i1=digest(i1),diff=digest(patch),message=message,author=identity)
        if conversions:
            manifest['line_endings'] = conversions
            updated = parse(i1, context['algorithm']).by_path()
            for batch in self._literal_batches(conversions):
                stored = self.tree(tree, context['algorithm'], paths=batch.values())
                for path in batch.values():
                    require(path in stored and path in updated and
                            stored[path].content == updated[path].content == after[path].content
                            and stored[path].oid.hex() == conversions[path]['oid'], EOL_ERROR)
        self.files.create(area/'manifest',canonical_bytes(manifest));return manifest

    def verify_manifest(self,m,*,objects=True):
        _token(m['operation']);area=self.scratch/m['operation']
        require(decode_canonical(self.files.read(area/'manifest',4*1024*1024))==m,'git-manifest-changed')
        require(digest(self.files.read(area/'i1',LIMIT))==m['i1'] and digest(self.files.read(area/'diff',16*1024*1024))==m['diff'],'git-staging-changed')
        require(self.files.read(area/'i0',LIMIT)==b'' if m['context']['index'] is None else
                digest(self.files.read(area/'i0',LIMIT))==m['context']['index'],'git-staging-changed')
        if not objects:return area
        # Verify the stored commit still names the prepared tree and parent.
        commit=self.read_objects(['cat-file','commit',m['new']])
        object_bytes = b'commit ' + str(len(commit)).encode() + b'\0' + commit
        require(hashlib.new(m['context']['algorithm'],object_bytes).hexdigest()==m['new'],'git-candidate-object-changed')
        headers,separator,body=commit.partition(b'\n\n');require(separator,'git-candidate-object-invalid')
        lines=headers.split(b'\n');require(lines[0]==('tree '+m['tree']).encode(),'git-candidate-tree-changed')
        parents=[line[7:].decode() for line in lines if line.startswith(b'parent ')]
        require(parents==([] if m['context']['ref'] is None else [m['context']['ref']]),'git-candidate-parent-changed')
        require(body==m['message'].encode() or body==m['message'].encode()+b'\n','git-candidate-message-changed')
        self.verify_objects(m)
        return area

    def check(self,m,*,index='old',ref='old'):
        self.verify_manifest(m)
        expected = dict(m['context'])
        now, _, _ = self.snapshot(m['paths'], previous_index=expected['index_native'])
        expected['ref']=m['new'] if ref=='new' else expected['ref']
        if index=='new':
            expected['index']=m['i1'];expected['index_mode']=expected['index_mode'] if expected['index_mode'] is not None else 0o600
            now.pop('index_native');expected.pop('index_native')
        from ..git_registration import same_context
        require(same_context(self.git,now,expected),'git-integration-context-changed')

    def locks(self,m):
        c=m['context']['topology'];gitdir=Path(c['gitdir']['path']);common=Path(c['common']['path'])
        return [gitdir/'HEAD.lock',common/'packed-refs.lock',common/(m['context']['branch']+'.lock')]

    def lock_path(self,m):return Path(m['context']['topology']['gitdir']['path'])/'index.lock'

    def update_ref(self,m,owner,*,live,event):
        self.owned_lock(m,owner);self.check(m);require(all(absent(p) for p in self.locks(m)),'git-child-lock-present');live()
        old=m['context']['ref'] or '0'*(hashlib.new(m['context']['algorithm']).digest_size*2)
        return self.command(['update-ref','--no-deref',m['context']['branch'],m['new'],old],event=event,allowed=(0,1,128))

    def placement(self,m):
        # Completion never reinterprets later user edits as accepted bytes.
        # It only finishes the already approved index transition. Recheck the
        # destination identity and attached branch without admitting a new ref.
        c=m['context'];top=self.git.topology(self.root)
        for name in ('root','common','gitdir'):
            require(asdict(getattr(top,name))==c['topology'][name],'git-destination-changed')
        require(read_file(Path(top.gitdir.path)/'HEAD',4096).hex()==c['head'],'git-head-changed')
        members=self.git._run(self.root,('worktree','list','--porcelain','-z')).stdout
        require(members.split(b'\0').count(b'branch '+c['branch'].encode())==1,'git-branch-in-another-worktree')
        require(self.command(['symbolic-ref','-q',c['branch']],allowed=(0,1)).code==1,'symbolic-target-branch-not-supported')
        return top

    def inspect_outcome(self,m):
        self.verify_manifest(m,objects=False);top=self.placement(m);old=m['context']
        actual_ref=self.ref(old['branch'],old['algorithm']);path=Path(top.gitdir.path)/'index'
        raw=None if absent(path) else read_file(path,LIMIT)
        index=None if raw is None else digest(raw);native=None if raw is None else self.index_id(path, old['index_native'])
        mode=None if raw is None else self.index_mode(path)
        r='old' if actual_ref==old['ref'] else 'new' if actual_ref==m['new'] else 'other'
        i='old' if index==old['index'] and native==old['index_native'] and mode==old['index_mode'] else 'new' if index==m['i1'] and mode==(old['index_mode'] if old['index_mode'] is not None else 0o600) else 'other'
        return r,i

    def check_post(self,m):
        require(self.inspect_outcome(m)==('new','new'),'git-integration-postcondition-unconfirmed')
        self.verify_objects(m);self.flush_ref(m)

    def object_inventory(self,m):
        args=['rev-list','--objects','--no-object-names','--missing=error',m['new']]
        if m['context']['ref'] is not None:args+=['--not',m['context']['ref']]
        raw=self.command(args).stdout;oids=raw.splitlines();size=hashlib.new(m['context']['algorithm']).digest_size*2
        require(oids and len(oids)<=100000 and all(len(o)==size and all(c in b'0123456789abcdef' for c in o) for o in oids),'git-object-walk-unavailable')
        result=self.command(['cat-file','--batch-check'],input_bytes=raw).stdout.splitlines()
        require(len(result)==len(oids),'git-object-walk-unavailable')
        for oid,line in zip(oids,result,strict=True):
            parts=line.split();require(len(parts)==3 and parts[0]==oid and parts[1] in (b'commit',b'tree',b'blob',b'tag') and parts[2].isdigit(),'git-candidate-object-missing')
        return raw,result

    def verify_objects(self,m):
        raw,_=self.object_inventory(m);oids=raw.splitlines()
        common=Path(m['context']['topology']['common']['path']);packed=False
        for oid in oids:
            value=oid.decode();path=common/'objects'/value[:2]/value[2:]
            if absent(path):packed=True;continue
            self.flush_native(path)
        if packed:
            paths=list((common/'objects/pack').iterdir());require(len(paths)<=10000,'git-pack-count-limit')
            for path in paths:
                if path.suffix in ('.pack','.idx','.rev'):self.flush_native(path)
        self.files.sync_directory(common/'objects')

    def flush_ref(self,m):
        c=m['context'];common=Path(c['topology']['common']['path']);branch=common/c['branch']
        require(self.ref(c['branch'],c['algorithm'])==m['new'],'git-ref-update-unconfirmed')
        if not absent(branch):self.flush_native(branch)
        elif not absent(common/'packed-refs'):self.flush_native(common/'packed-refs')
        else:raise RecordError('git-ref-durability-unavailable')
        for path in (common/'logs'/c['branch'],Path(c['topology']['gitdir']['path'])/'logs/HEAD'):
            if not absent(path):self.flush_native(path)
        for parent in branch.parents:
            if not absent(parent):self.files.sync_directory(parent)
            if parent==common:break

    def lock_absent(self,m):return absent(self.lock_path(m))

