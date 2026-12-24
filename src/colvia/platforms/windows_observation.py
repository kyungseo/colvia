"""Local NTFS observation port; project ACLs are never rewritten or made private.

Native handles pin ancestors and inspected leaves. Symlink leaves are opaque;
ordinary snapshots can also record junction leaves. Reparse ancestors refuse. Tests with a POSIX API double
check the algorithm only, not native Windows handle/filesystem qualification.
"""
from pathlib import Path
from contextlib import ExitStack, contextmanager
import os,stat,hashlib,base64,sys
from ..binding import NativeLocation
from ..codec import require,RecordError,canonical_bytes
from ..tree import logical_path,canonical_entries
from ..storage.windows import WINDOWS_SYNC_PLACEHOLDER, WindowsFiles, require_local_content
from .posix import Snapshot,NativeStamp
from .windows_directory import DirectoryObservationUnavailable, WindowsStamp, directory_stamps


class Observer:
    def __init__(self,*,files=None):self.files=files or WindowsFiles();self.api=self.files.api

    @staticmethod
    def identity(info):
        volume,file_id,creation=info['identity']
        return str(volume),str(file_id)+':'+str(creation)

    def stamp(self,name,info,attributes=None):
        mode=stat.S_IFLNK if info.get('symlink') else (stat.S_IFDIR if info['directory'] else stat.S_IFREG)
        fields = (name,*self.identity(info),mode,info['size'],info['write'],info['change'])
        return NativeStamp(*fields) if attributes is None else WindowsStamp(*fields,attributes)

    def location(self,path):
        path=Path(path);a=self.api
        with a.ancestors(path),a.opened(path,share=3) as h:
            info=a.state(h,path);require(info['directory'],'workspace-not-directory')
            return NativeLocation(str(path),*self.identity(info))

    @contextmanager
    def opened(self,path,*,read=False,opaque=False,spellings=None,attributes=None,extended=False,listing=False,drift=None):
        a=self.api
        spelling_options = {} if spellings is None else {'path_spelling': spellings}
        ancestor_options = {} if spellings is None else {'spellings': spellings}
        opening = spelling_options
        if extended:
            ancestor_options['extended'] = True
            opening = dict(spelling_options, extended=True)
        with a.ancestors(path,**ancestor_options),a.opened(
                path,access=0x80000080 if read else 0x80,share=1,**opening) as h:
            if attributes is None:
                info=a.state(h,path,opaque_symlink=opaque,**spelling_options)
            else:
                info=a.state(h,path,opaque_symlink=opaque,observed_attributes=attributes,**spelling_options)
            yield h,info
            final = a.state(h,path,opaque_symlink=opaque,**spelling_options)
            if listing and info['directory'] and not info.get('symlink'):
                final = dict(final,write=info['write'],change=info['change'])
            if final!=info and drift is not None and not info['directory'] and not info.get('symlink'):
                drift(info,final)
            else:
                require(final==info,'file-observation-changed')

    def names(self,path,limit,*,selected=None,regular_names=None):
        names=[];aliases=set()
        with os.scandir(path) as scan:
            for entry in scan:
                require(len(names)<limit,'observation-entry-limit')
                name=logical_path(entry.name)
                require('/' not in name and name.casefold() not in aliases,'path-collision')
                if sys.platform == 'win32' and (selected is None or name == selected):
                    # Windows DirEntry uses its enumeration metadata with link following off.
                    require_local_content(entry.stat(follow_symlinks=False).st_file_attributes)
                if regular_names is not None and entry.is_file(follow_symlinks=False):
                    regular_names.add(entry.name)
                aliases.add(name.casefold());names.append(entry.name)
        return sorted(names,key=lambda x:x.encode('utf-8'))

    def regular(self,path,info,*,limit,cancelled,algorithm=None,mode='100644',spellings=None):
        used=0;digest=hashlib.sha256();blob=hashlib.new(algorithm) if algorithm else None
        require(not info.get('symlink') and not info['directory'] and info['size']<=limit,'observation-byte-limit')
        if blob is not None:blob.update(b'blob '+str(info['size']).encode()+b'\0')
        with self.opened(path,read=True,spellings=spellings) as (h,current):
            require(current==info,'file-observation-changed')
            with self.files._stream_handle(h) as stream:
                while raw:=stream.read(1024*1024):
                    require(not cancelled(),'observation-cancelled');used+=len(raw)
                    require(used<=limit,'observation-byte-limit');digest.update(raw)
                    if blob is not None:blob.update(raw)
        require(used==info['size'],'file-observation-changed')
        return dict(kind='regular',mode=mode,size=used,sha256=digest.hexdigest()),blob.hexdigest() if blob else None

    def read_file(self,path,limit,*,spellings=None,extended=False):
        require(type(limit) is int and 0<=limit<=128*1024*1024,'metadata-file-limit')
        with self.opened(Path(path),read=True,spellings=spellings,extended=extended) as (h,info):
            require(not info['directory'] and info['links']==1 and info['size']<=limit,'unsafe-metadata-file')
            with self.files._stream_handle(h) as stream:raw=stream.read(limit+1)
            require(len(raw)==info['size'] and len(raw)<=limit,'metadata-file-limit')
            return raw

    @contextmanager
    def opened_git_executable(self, path):
        """Read the caller-selected Windows Git executable under a read-share-only handle."""
        path = Path(path)
        require(path.suffix.lower() == '.exe', 'git-not-executable')
        with ExitStack() as stack:
            try:
                handle, info = stack.enter_context(self.opened(path, read=True))
            except RecordError as error:
                # Scope the diagnosis to opening Git. Errors raised by callers
                # inside the guard must keep their own path and refusal type.
                if error.code in ('windows-final-path-mismatch', 'windows-final-path-query-unavailable',
                                  'windows-final-path-response-invalid'):
                    raise RecordError('managed-git-' + error.code.removeprefix('windows-')) from error
                raise
            require(not info['directory'] and 1 <= info['links'] and
                    64 <= info['size'] <= 128 * 1024**2, 'git-not-executable')
            with self.files._stream_handle(handle) as stream:
                raw = stream.read(info['size'] + 1)
            require(len(raw) == info['size'], 'git-executable-changed')
            offset = int.from_bytes(raw[60:64], 'little')
            require(raw.startswith(b'MZ') and 64 <= offset <= len(raw) - 24 and
                    raw[offset:offset + 4] == b'PE\x00\x00', 'git-not-executable')
            observed = self.stamp('', info)
            digest = hashlib.sha256(raw).hexdigest()
            del raw
            yield observed, digest

    def symlink(self,path,*,algorithm=None):
        # The caller holds the reparse-point handle without FILE_SHARE_DELETE.
        raw=os.readlink(path).encode('utf-8',errors='strict')
        entry=dict(kind='symlink',mode='120000',target=base64.b64encode(raw).decode('ascii'))
        blob=None
        if algorithm:
            h=hashlib.new(algorithm);h.update(b'blob '+str(len(raw)).encode()+b'\0'+raw);blob=h.hexdigest()
        return entry,blob

    def _directory_stamps(self, path, native, info, limit, spellings, *, listing_handle=None):
        # A separate directory guard stays open for the whole visit.
        options = {} if spellings is None else {'path_spelling':spellings}
        try:
            if listing_handle is not None:
                return directory_stamps(self.api,listing_handle,native,self.identity(info)[0],limit)
            with self.api.opened(path,access=1,share=1,**options) as handle:
                if self.api.state(handle,path,**options) != info:
                    raise DirectoryObservationUnavailable('directory-identity')
                return directory_stamps(self.api,handle,native,self.identity(info)[0],limit)
        except RecordError as exc:
            if exc.code in ('observation-entry-limit', 'path-collision', WINDOWS_SYNC_PLACEHOLDER):
                raise
            raise DirectoryObservationUnavailable('directory-state') from exc
        except OSError as exc:
            raise DirectoryObservationUnavailable('directory-read') from exc

    @contextmanager
    def _visit_directory(self, path, native, limit, spellings, held, scoped=False):
        if held is not None:
            options = {} if spellings is None else {'path_spelling':spellings}
            ancestors = (self.api.ancestors(path) if spellings is None else
                         self.api.ancestors(path, spellings=spellings))
            with ancestors:
                with ExitStack() as opening:
                    try:
                        combined = opening.enter_context(self.api.opened(path,access=0x81,share=1,**options))
                    except OSError:
                        # Let the original access and listing requests decide this case.
                        combined = None
                    if combined is not None:
                        info = self.api.state(combined,path,**options)
                        require(info['directory'],'workspace-not-directory')
                        listed = self._directory_stamps(path,native,info,limit,spellings,listing_handle=combined)
                if combined is not None:
                    yield info,listed
                    final=self.api.state(held,path,**options)
                    if final!=info and dict(final,write=info['write'],change=info['change'])==info:
                        raise DirectoryObservationUnavailable()
                    require(final==info,'file-observation-changed')
                    return
        with self.opened(path,spellings=spellings,listing=scoped) as (_,info):
            yield info,None

    def _shared_leaf(self, path, spellings):
        # Metadata only. Never read bytes through a handle that permits writers.
        options = {} if spellings is None else {'path_spelling':spellings}
        ancestors = {} if spellings is None else {'spellings':spellings}
        with self.api.ancestors(path,**ancestors), self.api.opened(
                path,access=0x80,share=3,**options) as handle:
            info = self.api.state(handle,path,**options)
            require(not info['directory'] and not info.get('symlink') and
                    info['links']==1,'file-observation-changed')
            return info

    def snapshot(self,root,budget,*,admit=lambda _:True,protected=frozenset(),boundaries=None,
                 cancelled=lambda:False,reject_nested_git=False,reject_nested_colvia=False,git_algorithm=None,opaque_entries=None,modes=None,
                 remember_inventory=False,plan_inventory=None,boundary_policy=None,repositories=None):
        require(type(budget.entries) is int and 0<budget.entries<=1000000 and type(budget.read_bytes) is int and budget.read_bytes>=0,'invalid-observation-budget')
        require(git_algorithm in (None,'sha1','sha256'),'unsupported-git-object-format')
        root=Path(root);root_location=self.location(root);boundaries=dict(boundaries or {});opaque_entries=dict(opaque_entries or {});modes=dict(modes or {})
        require(all(logical_path(p)==p and type(pair) is tuple and len(pair)==2 for p,pair in boundaries.items()),'invalid-boundary')
        require(all(logical_path(p)==p and mode in ('100644','100755') for p,mode in modes.items()),'invalid-file-mode')
        entries=[];stamps=[];inventory=[];blobs=[];visited=0;used=0;metadata=0;aliases=set()
        if plan_inventory is not None and (git_algorithm is not None or opaque_entries or root_location != plan_inventory.root):
            raise DirectoryObservationUnavailable('root-or-observation-mode')
        record_attributes = remember_inventory or plan_inventory is not None

        def append(entry, itemstamp, blob=None):
            nonlocal metadata
            metadata += len(canonical_bytes(entry))
            require(metadata <= 512*1024*1024,'observation-metadata-limit')
            entries.append(entry);stamps.append(itemstamp)
            if blob is not None:
                blobs.append((entry['path'],blob))

        def visit(directory,parts,depth,*,held=None):
            nonlocal visited,used,metadata
            require(depth<=128,'observation-depth-limit')
            native_directory = '/'.join(parts) if plan_inventory is not None else ''
            limit = budget.entries-visited
            scoped = boundary_policy is not None and plan_inventory is None
            regular = set()
            missing = set()
            with self._visit_directory(directory,native_directory,limit,spellings,held,scoped) as (dinfo,listed):
                require(dinfo['directory'],'workspace-not-directory')
                if plan_inventory is not None:
                    if listed is None:
                        listed = self._directory_stamps(directory,native_directory,dinfo,limit,spellings)
                    names = sorted(listed,key=lambda name:name.encode('utf-8'))
                else:
                    listed_files=set() if scoped else None
                    names = self.names(directory,limit,regular_names=listed_files) if scoped else self.names(directory,limit)
                if repositories is not None and reject_nested_git and parts:
                    def marker(member):
                        marker_path = directory/'.git'
                        with self.opened(marker_path) as (_,meta):
                            require(not meta.get('symlink'),'unsafe-git-marker')
                            if member is not None:
                                require(not meta['directory'] and meta['links']==1 and
                                        (member.volume,member.file_id)==self.identity(dinfo),
                                        'structural-boundary-changed')
                            else:
                                require(meta['directory'],'unsafe-git-marker')
                                for leaf in ('HEAD','objects','refs'):
                                    with self.opened(marker_path/leaf) as (_,child):
                                        require(not child.get('symlink') and child['directory']==(leaf!='HEAD'),
                                                'unsafe-git-marker')
                            return self.identity(meta)
                    if repositories.skip(parts,names,self.identity(dinfo),marker):
                        return
                for name in names:
                    require(not cancelled(),'observation-cancelled')
                    native='/'.join((*parts,name));path=directory/name;logical=logical_path(native)
                    folded=logical.casefold()
                    require(folded not in aliases,'path-collision');aliases.add(folded)
                    visited+=1;require(visited<=budget.entries,'observation-entry-limit')
                    git_marker=reject_nested_git and (folded=='.git' or folded.endswith('/.git'))
                    root_git_marker=git_marker and not parts
                    boundary='.git' if root_git_marker and native not in boundaries else native
                    if listed is not None:
                        seen = listed[name]
                        require_local_content(seen.attributes)
                        prior = plan_inventory.stamps.get(native)
                        candidate = plan_inventory.entries.get(logical)
                        structural = (boundary in boundaries or git_marker or
                                      folded.endswith('/.colvia-link.json') or
                                      name.casefold() in ('.colvia-link.json','.gitignore','.gitattributes','colvia.cmd'))
                        # A reparse point or a new/replaced directory needs the original traversal.
                        if (stat.S_ISLNK(seen.mode) or
                                (stat.S_ISDIR(seen.mode) and not structural and
                                 (prior is None or (seen.mode,seen.file_id,seen.attributes) !=
                                                  (prior.mode,prior.file_id,prior.attributes)))):
                            raise DirectoryObservationUnavailable('structure-or-reparse')
                        included = logical in protected or admit(logical)
                        reusable_entry = (candidate is not None and candidate['kind']=='regular' and
                                          candidate['size']==seen.size and
                                          candidate['mode']==modes.get(logical,'100644'))
                        if (not structural and stat.S_ISREG(seen.mode) and prior == seen and
                                logical not in plan_inventory.direct and (not included or reusable_entry)):
                            inventory.append(seen)
                            if included:
                                used += seen.size
                                require(used <= budget.read_bytes,'observation-byte-limit')
                                append(candidate,seen)
                            continue
                    attributes = [] if record_attributes else None
                    def late_write(first,last):
                        # Only an unchanged single-link identity with a changed
                        # length or write time can be treated as an active writer.
                        require(first['links']==1 and
                                (first['size'],first['write'])!=(last['size'],last['write']) and
                                dict(first,size=last['size'],write=last['write'],change=last['change'])==last,
                                'file-observation-changed')
                        if listed is not None:
                            raise DirectoryObservationUnavailable()
                        boundary_policy.mark(logical)
                        if stamps and stamps[-1].native_path==native:
                            stamps.pop()
                            entries.pop()
                    drift = late_write if (boundary_policy is not None and git_algorithm is None
                            and boundary not in boundaries and boundary_policy.independent(logical)) else None
                    structural_path = (boundary in boundaries or git_marker or boundary_policy is None
                                       or not boundary_policy.independent(logical))
                    with ExitStack() as opening:
                        try:
                            handle,info = opening.enter_context(self.opened(
                                path,opaque=('ordinary-leaf' if boundary_policy is not None and not structural_path else True),
                                spellings=spellings,attributes=attributes,listing=scoped,drift=drift))
                        except OSError as error:
                            if boundary_policy is not None and listed is not None and isinstance(error,FileNotFoundError):
                                raise DirectoryObservationUnavailable() from error
                            if (scoped and isinstance(error,FileNotFoundError) and name in listed_files
                                    and boundary not in boundaries):
                                boundary_policy.gone(logical)
                                missing.add(name)
                                regular.add(name)
                                continue
                            if getattr(error,'winerror',None)!=32 or boundary in boundaries:
                                raise
                            if boundary_policy is not None and listed is not None:
                                raise DirectoryObservationUnavailable() from error
                            if not scoped or not boundary_policy.independent(logical):
                                raise
                            try:
                                info = self._shared_leaf(path,spellings)
                            except FileNotFoundError:
                                if name not in listed_files:
                                    raise
                                boundary_policy.gone(logical)
                                missing.add(name)
                                regular.add(name)
                                continue
                            regular.add(name)
                            inventory.append(self.stamp(native,info))
                            if admit(logical) or logical in protected:
                                boundary_policy.mark(logical)
                            continue
                        if (listed is not None and boundary_policy is not None and not info['directory']
                                and not info.get('symlink') and info['links']!=1):
                            raise DirectoryObservationUnavailable()
                        if scoped and not info['directory'] and not info.get('symlink'):
                            if info['links']==1:
                                regular.add(name)
                            else:
                                boundary_policy.linked.add(logical)
                        if boundary in boundaries:
                            require(not any(p==logical or p.startswith(logical+'/') or
                                            (root_git_marker and p.partition('/')[0].casefold()=='.git')
                                            for p in protected),'boundary-swallows-protected')
                            require(not info.get('symlink') and self.identity(info)==boundaries[boundary],
                                    'structural-boundary-changed')
                            continue
                        if git_marker:
                            from ..connection_boundary import ConnectionBoundaryError
                            raise ConnectionBoundaryError('unregistered-nested-git',str(root.joinpath(*parts)),str(root))
                        if reject_nested_colvia and name.casefold()=='.colvia-link.json' and (parts or name!='.colvia-link.json'):
                            from ..connection_boundary import ConnectionBoundaryError
                            raise ConnectionBoundaryError('workspace-nested-project',str(root.joinpath(*parts)),str(root))
                        itemstamp=self.stamp(native,info,attributes[0] if attributes else None)
                        if listed is not None:
                            comparable = ((seen.volume,seen.file_id,seen.mode,seen.attributes) ==
                                          (itemstamp.volume,itemstamp.file_id,itemstamp.mode,itemstamp.attributes))
                            if not comparable:
                                raise DirectoryObservationUnavailable('listing-handle-mismatch')
                        inventory.append(itemstamp)
                        if native in opaque_entries:
                            pair,entry=opaque_entries[native]
                            require(info['directory'] and not info.get('symlink') and self.identity(info)==pair,'opaque-entry-changed')
                            require(entry['path']==logical and entry['kind']=='gitlink','invalid-opaque-entry');canonical_entries([entry]);blob=None
                        elif info.get('symlink'):
                            if not (admit(logical) or logical in protected):continue
                            entry,blob=self.symlink(path,algorithm=git_algorithm);entry=dict(path=logical,**entry)
                        elif info['directory']:
                            held_child = handle if listed is not None and not structural else None
                            visit(path,(*parts,name),depth+1,held=held_child)
                            continue
                        else:
                            if not (admit(logical) or logical in protected):continue
                            try:
                                entry,blob=self.regular(path,info,limit=budget.read_bytes-used,cancelled=cancelled,
                                    algorithm=git_algorithm,mode=modes.get(logical,'100644'),spellings=spellings)
                            except OSError as exc:
                                if drift is None or getattr(exc,'winerror',None)!=32:
                                    raise
                                if listed is not None:
                                    raise DirectoryObservationUnavailable() from exc
                                current=self._shared_leaf(path,spellings)
                                require(info['links']==1 and current['identity']==info['identity'],
                                        'file-observation-changed')
                                boundary_policy.mark(logical)
                                used+=info['size']
                                require(used<=budget.read_bytes,'observation-byte-limit')
                                continue
                            except RecordError as exc:
                                if drift is None or exc.code!='file-observation-changed':
                                    raise
                                drift(info,self._shared_leaf(path,spellings))
                                used+=info['size']
                                require(used<=budget.read_bytes,'observation-byte-limit')
                                continue
                            used+=entry['size'];entry=dict(path=logical,**entry)
                        append(entry,itemstamp,blob)
                if scoped:
                    last=self.names(directory,len(names)+budget.entries-visited)
                    # A missing stat followed by a same-name save has no listing delta.
                    revived={n for n in missing if n in last}
                    for name in (set(names)^set(last)) | revived:
                        logical=logical_path('/'.join((*parts,name)))
                        if name in last:
                            if name in revived:
                                boundary_policy.mark(logical)
                            else:
                                require(logical.casefold() not in aliases,'path-collision')
                                aliases.add(logical.casefold())
                                visited+=1
                            require(boundary_policy.independent(logical),'directory-observation-changed')
                            try:
                                added = self._shared_leaf(directory/name,spellings)
                                inventory.append(self.stamp('/'.join((*parts,name)), added))
                                boundary_policy.mark(logical)
                            except FileNotFoundError:
                                boundary_policy.gone(logical)
                        else:
                            require(name in regular,'directory-observation-changed')
                            boundary_policy.gone(logical)
                elif listed is None:
                    require(names==self.names(directory,len(names)),'directory-observation-changed')
                else:
                    final_listing = self._directory_stamps(directory,native_directory,dinfo,limit,spellings)
                    if boundary_policy is not None and listed != final_listing:
                        raise DirectoryObservationUnavailable()
                    require(listed.keys() == final_listing.keys(), 'directory-observation-changed')
                    if listed != final_listing:
                        raise DirectoryObservationUnavailable('listing-changed')
        factory = getattr(type(self.api), 'observation_spellings', None)
        spellings = self.api.observation_spellings() if factory is not None else None
        try:
            visit(root,(),0);require(self.location(root)==root_location,'root-observation-changed')
            if plan_inventory is not None:
                directories = {s.native_path for s in inventory if stat.S_ISDIR(s.mode)}
                if any(stat.S_ISDIR(s.mode) and path not in directories for path,s in plan_inventory.stamps.items()):
                    raise DirectoryObservationUnavailable('directory-missing')
            return Snapshot(root_location,tuple(canonical_entries(entries)),tuple(stamps),used,tuple(inventory),tuple(blobs))
        finally:
            if spellings is not None:
                spellings.clear()

    def resolve_selected(self,root,path,*,verify_path=False):
        require(logical_path(path)==path,'invalid-scope-path');directory=Path(root)
        parts=path.split('/')
        for i,part in enumerate(parts):
            with self.opened(directory) as (_,info):
                require(info['directory'] and not info.get('symlink'),'unsafe-scope-ancestor')
                names={logical_path(name):name for name in self.names(directory,1000000,selected=part)}
                if verify_path and i:
                    require({n.casefold() for n in names}.isdisjoint({'.git', '.colvia-link.json'}), 'progress-nested-project')
                if part not in names:return None
                directory=directory/names[part]
        return directory

    def selected(self,root,paths,*,byte_limit,modes=None,verify_path=False,stamps=None):
        entries=[];used=0;modes=dict(modes or {})
        for path in sorted(paths):
            native=self.resolve_selected(root,path,verify_path=verify_path)
            if native is None:
                if verify_path:
                    require(self.resolve_selected(root,path,verify_path=True) is None, 'file-observation-changed')
                continue
            with self.opened(native,opaque=True) as (_,info):
                if info.get('symlink'):entry,_=self.symlink(native)
                else:
                    require(not info['directory'],'scope-entry-not-regular')
                    entry,_=self.regular(native,info,limit=byte_limit-used,cancelled=lambda:False,mode=modes.get(path,'100644'));used+=entry['size']
                if verify_path:
                    again = self.resolve_selected(root, path, verify_path=True)
                    require(again == native, 'file-observation-changed')
                    with self.opened(again, opaque=True) as (_, live):
                        require(self.stamp('', live) == self.stamp('', info), 'file-observation-changed')
                if stamps is not None and not info.get('symlink'):
                    require(verify_path and info['links']==1, 'file-observation-changed')
                    stamps[path] = self.stamp(path,info)
                entries.append(dict(path=path,**entry))
        return tuple(entries)

    def capture(self,root,path,expected,store,import_id):
        from ..bodies import ingest_body
        require(expected['kind']=='regular','opaque-edit-not-supported')
        native=self.resolve_selected(root,path);require(native is not None,'body-observation-changed')
        with self.opened(native,read=True) as (h,info):
            require(not info['directory'] and not info.get('symlink'),'body-observation-changed')
            with self.files._stream_handle(h) as stream:
                return ingest_body(stream,store,import_id,expected_size=expected['size'],expected_sha256=expected['sha256'])
