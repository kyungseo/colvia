import io
import json
import tarfile
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.platforms.windows_codex_search import (
    MEMBER, PROOF_PATH, VERIFICATION_PROOF_PATH, admissible_acl, hold_verified_search_member,
    member_from_proof, package_proof, verified_search_origin, verify_search_origin,
)
from colvia.protected_tools import ProtectedTools
from colvia.release_protected_tools import installed_codex_packages, x64_codex_verification_package
from colvia.storage.files import PosixFiles


class SearchMember(unittest.TestCase):
    def archive(self, directory, names):
        path = Path(directory)/'vendor.tar.gz'
        with tarfile.open(path,'w:gz') as archive:
            for name in names:
                row = tarfile.TarInfo(name)
                row.size = 4
                archive.addfile(row,io.BytesIO(b'test'))
        raw = path.read_bytes()
        package = SimpleNamespace(name='codex',format='tar.gz',bytes=len(raw),sha256=sha256(raw).hexdigest())
        return path, package

    def test_official_tag_companion_archive_is_checked_before_installed_bytes(self):
        payload = b'fixture'
        asset = 'ripgrep-16.0.0-aarch64-pc-windows-msvc'
        archive = io.BytesIO()
        with ZipFile(archive, 'w') as zipped:
            zipped.writestr(asset+'/rg.exe', payload)
        raw = archive.getvalue()
        entry = {'size': len(raw), 'digest': sha256(raw).hexdigest(), 'path': asset+'/rg.exe',
                 'format': 'zip', 'hash': 'sha256', 'providers': [{
                    'url': 'https://github.com/BurntSushi/ripgrep/releases/download/16.0.0/'+asset+'.zip',
                 }]}
        descriptor = Mock(side_effect=lambda version: b'#!/usr/bin/env dotslash\n' + json.dumps(
            {'name': 'rg', 'platforms': {'windows-aarch64': entry}}).encode())
        download = Mock(return_value=(raw,))
        member = (len(payload), sha256(payload).hexdigest())
        proof = verify_search_origin('0.175.0', 'arm64', member,
                                     descriptor=descriptor, download_archive=download)
        descriptor.assert_called_once_with('0.175.0')
        self.assertEqual(download.call_args.args[0].url, entry['providers'][0]['url'])
        self.assertEqual(proof['archive_sha256'], entry['digest'])
        with self.assertRaisesRegex(RecordError, 'rg-content-mismatch'):
            verify_search_origin('0.175.0', 'arm64', (len(payload), 'a'*64),
                                 descriptor=descriptor, download_archive=download)
        with self.assertRaisesRegex(RecordError, 'rg-source-unverified'):
            verify_search_origin('0.175.0', 'arm64', member, descriptor=descriptor,
                                 download_archive=lambda _: (raw[:-1] + bytes([raw[-1] ^ 1]),))
        with self.assertRaisesRegex(RecordError, 'rg-source-unverified'):
            verify_search_origin('0.175.0', 'x64', member, descriptor=descriptor, download_archive=download)

    def test_verified_helper_is_reused_across_codex_versions_without_download(self):
        with TemporaryDirectory() as directory:
            files = PosixFiles()
            cache = Path(directory)/'rg'
            member = (123, 'a'*64)
            proof = {'tag': 'rust-v0.175.0', 'archive_bytes': 122, 'archive_sha256': 'b'*64}
            with patch('colvia.platforms.windows_codex_search.verify_search_origin', return_value=proof) as fetch:
                for version in ('0.175.0', '0.176.0'):
                    self.assertEqual(verified_search_origin(files, cache, version, 'x64', member), member)
                fetch.assert_called_once_with('0.175.0', 'x64', member)
            with patch('colvia.platforms.windows_codex_search.verify_search_origin',
                       side_effect=RecordError('protected-tool-codex-rg-source-unverified')):
                with self.assertRaisesRegex(RecordError, 'rg-source-unverified'):
                    verified_search_origin(files, cache, '0.177.0', 'x64', (124, 'c'*64))

    def test_member_is_derived_only_from_matched_whole_archive(self):
        with TemporaryDirectory() as directory:
            path, package = self.archive(directory,[MEMBER])
            raw = package_proof(path,package)
            self.assertEqual(member_from_proof(raw,package),(4,sha256(b'test').hexdigest()))
            package.sha256 = '0'*64
            with self.assertRaises(RecordError):
                package_proof(path,package)
            with self.assertRaises(RecordError):
                member_from_proof(raw,package)

    def test_duplicate_alias_and_missing_member_are_refused(self):
        for names in ([MEMBER,MEMBER], [MEMBER,'./codex-path/RG.EXE'], ['bin/codex.exe']):
            with self.subTest(names=names), TemporaryDirectory() as directory:
                path, package = self.archive(directory,names)
                with self.assertRaises(RecordError):
                    package_proof(path,package)

    def test_only_slot_manifest_can_admit_member_and_missing_member_fails(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            slot = root/'slots'/'active'
            slot.mkdir(parents=True)
            package, = installed_codex_packages('x64')
            member = canonical_bytes(dict(version=1,archive_sha256=package.sha256,
                                         archive_bytes=package.bytes,path=MEMBER,size=4,sha256='a'*64))
            inventory = [{'path':PROOF_PATH,'size':len(member),'sha256':sha256(member).hexdigest()}]
            raw = canonical_bytes({'inventory':inventory})
            manifest = slot/'manifest.json'
            PosixFiles().create(manifest,raw)
            proof = slot/PROOF_PATH
            proof.parent.mkdir(parents=True)
            entry = SimpleNamespace(home=SimpleNamespace(root=root,os_name='windows',architecture='x64',
                                    files=PosixFiles(),slots=SimpleNamespace(root=root)),
                                    lease=SimpleNamespace(verified=SimpleNamespace(slot='active',
                                                          manifest_sha256=sha256(raw).hexdigest()),check=Mock()))
            service = ProtectedTools(entry,'codex',False)
            agent = package.images[0].sha256
            with self.assertRaises(FileNotFoundError):
                service.codex_search_member(agent)
            PosixFiles().create(proof,member)
            self.assertEqual(service.codex_search_member(agent),(4,'a'*64))
            proof.write_bytes(canonical_bytes(dict(decode_canonical(member),sha256='b'*64)))
            with self.assertRaisesRegex(RecordError,'protected-tool-release-pins-changed'):
                service.codex_search_member(agent)

    def test_x64_verification_holds_supplier_images_and_search_member_without_qualifying_work(self):
        from colvia.platforms.windows_codex_versions import build

        package = x64_codex_verification_package()
        self.assertEqual([row.version for row in installed_codex_packages('x64')], ['0.172.0'])
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-version-unqualified'):
            build('x64', package.version)

        root = PureWindowsPath('C:/한글 설치 경로/Codex/releases/0.175.0-x86_64-pc-windows-msvc')
        records = canonical_bytes(dict(version=1, archive_sha256=package.sha256, archive_bytes=package.bytes,
                                       path=MEMBER, size=4, sha256='a'*64))
        held = []

        @contextmanager
        def hold(name):
            held.append(name)
            try:
                yield name
            finally:
                held.remove(name)

        service = ProtectedTools.__new__(ProtectedTools)
        service.entry = SimpleNamespace(lease=SimpleNamespace(check=Mock()))
        service.key = ('windows', 'x64', 'codex', False)
        service.files = object()
        service._verify_signature = Mock()
        service._release_catalog = Mock()
        service._read_codex_search_proof = Mock(return_value=records)
        service._installed_source = Mock(return_value=root)
        with (
            patch('colvia.platforms.windows_protected_tool_sources.hold_package', return_value=hold('package')) as images,
            patch('colvia.platforms.windows_codex_native_inputs.hold_package_search_path',
                  return_value=hold('search')) as search,
        ):
            with service.hold_x64_codex_verification_inputs() as inputs:
                self.assertEqual(inputs, (package, root, (4, 'a'*64), 'search'))
                self.assertEqual(held, ['package', 'search'])
            self.assertEqual(held, [])
            images.assert_called_once_with(service.files, root, package, 'x64', service._verify_signature)
            search.assert_called_once_with(service.files, root/'codex-path', search_member=(4, 'a'*64))
            service._read_codex_search_proof.assert_called_once_with(VERIFICATION_PROOF_PATH)
            service.entry.lease.check.assert_called_once()

        service._read_codex_search_proof.return_value = canonical_bytes(dict(
            decode_canonical(records), archive_sha256=installed_codex_packages('x64')[0].sha256))
        with self.assertRaises(RecordError):
            with service.hold_x64_codex_verification_inputs():
                self.fail('0.172.0 proof accepted on 0.175.0')

    def test_only_unprivileged_read_and_execute_are_admitted(self):
        self.assertTrue(admissible_acl('owner','owner',[(0,'other',0x1200a9)]))
        for granted in (0x2,0x4,0x40,0x10000,0x40000,0x80000,0x10000000):
            with self.subTest(granted=granted):
                self.assertFalse(admissible_acl('owner','owner',[(0,'other',granted)]))
        self.assertFalse(admissible_acl('owner','other',[(0,'owner',0x1200a9)]))

    def test_lease_keeps_read_only_handles_and_refuses_changed_identity(self):
        directory = PureWindowsPath('C:/Codex/codex-path')
        identity = 11
        held = set()

        @contextmanager
        def opened(path, *, access, share):
            self.assertEqual(share,1)
            self.assertEqual(access,0x80020000 if path.name == 'rg.exe' else 0x20081)
            held.add(path)
            try:
                yield path
            finally:
                held.remove(path)

        def state(_handle, path):
            leaf = path.name == 'rg.exe'
            return {'directory':not leaf,'symlink':False,'links':1,'size':4,
                    'identity':(1,hex(identity if leaf else 1),2)}

        api = SimpleNamespace(ancestors=lambda _:nullcontext(),opened=opened,state=state,
                              check_final_path=Mock())
        files = SimpleNamespace(api=api,_stream_handle=lambda _:io.BytesIO(b'test'))
        observer = SimpleNamespace(names=Mock(return_value=['rg.exe']))
        with (patch('colvia.platforms.windows_observation.Observer',return_value=observer),
              patch('colvia.platforms.windows_codex_search.observe_acl',return_value=('owner',())),
              patch('colvia.platforms.windows_codex_native_inputs.checked_content') as checked):
            with hold_verified_search_member(files,directory,(4,sha256(b'test').hexdigest())) as binding:
                self.assertEqual(len(binding),64)
                self.assertEqual(len(held),3)
            self.assertFalse(held)
            self.assertEqual(checked.call_count,2)
            with self.assertRaises(RecordError):
                with hold_verified_search_member(files,directory,(4,sha256(b'test').hexdigest())):
                    identity += 1
            self.assertFalse(held)
            observer.names.return_value.append('other.exe')
            with self.assertRaises(RecordError), hold_verified_search_member(
                    files,directory,(4,sha256(b'test').hexdigest())):
                self.fail('An extra executable was admitted')

    def test_census_requires_two_protected_searches_and_full_job_coverage(self):
        from colvia.platforms.windows_codex_search import confirm_owned_search_census
        from colvia.platforms.windows_job import JobMemberIdentity

        exe = PureWindowsPath('C:/Codex/bin/codex.exe')
        launch = SimpleNamespace(architecture="x64", executable=exe)
        name = str(exe.parent.parent/MEMBER)
        image = sha256(name.encode('utf-16-le')).hexdigest()
        matches = (JobMemberIdentity(12,40,image),JobMemberIdentity(13,50,image))
        def token(elevated=False):
            return SimpleNamespace(app_container=True,elevated=elevated)
        channel = SimpleNamespace(owned_search=dict.fromkeys(matches,token()),work_progress={})
        coverage = {'after_cleanup':SimpleNamespace(total=5,retained=5)}
        confirm_owned_search_census(launch,channel,(),matches,coverage)
        self.assertEqual(channel.work_progress['search_census']['failed'], [])
        with self.assertRaises(RecordError):
            confirm_owned_search_census(launch,channel,matches[:1],matches,coverage)
        self.assertEqual(channel.work_progress['search_census']['failed'], ['no-startup-search'])
        with self.assertRaises(RecordError):
            confirm_owned_search_census(launch,channel,(),matches[:1],coverage)
        self.assertEqual(channel.work_progress['search_census']['failed'], ['same-search-members'])
        with self.assertRaises(RecordError):
            confirm_owned_search_census(launch,channel,(),matches,{'after_cleanup':
                SimpleNamespace(total=5,retained=4)})
        self.assertEqual(channel.work_progress['search_census'],
                         dict(expected=2,observed=2,startup=0,total=5,retained=4,
                              same_members=True,container_tokens=True,failed=['full-job-coverage']))
        channel.owned_search[matches[0]] = token(elevated=True)
        with self.assertRaises(RecordError):
            confirm_owned_search_census(launch,channel,(),matches,coverage)
        self.assertEqual(channel.work_progress['search_census']['failed'], ['appcontainer-search-tokens'])
        channel.owned_search = {}
        with self.assertRaises(RecordError):
            confirm_owned_search_census(launch,channel,(),(),coverage)
        self.assertEqual(channel.work_progress['search_census']['failed'], ['two-owned-searches'])

    def test_arm64_file_worker_accounts_for_zero_searches(self):
        from pathlib import PureWindowsPath
        from colvia.platforms.windows_codex_search import MEMBER, confirm_owned_search_census

        engine = PureWindowsPath(r"C:\Codex\bin\codex.exe")
        image = str(engine.parent.parent / MEMBER)
        launch = SimpleNamespace(architecture='arm64', executable=engine)
        channel = SimpleNamespace(work_progress={})
        coverage = {'after_cleanup':SimpleNamespace(total=2, retained=2)}
        confirm_owned_search_census(launch, channel, (), (), coverage)
        self.assertEqual(channel.work_progress['search_census']['failed'], [])
        from colvia.platforms.windows_job import JobMemberIdentity

        child = JobMemberIdentity(12, 40, sha256(image.encode('utf-16-le')).hexdigest())
        with self.assertRaises(RecordError):
            confirm_owned_search_census(launch, channel, (), [child], coverage)
        self.assertEqual(channel.work_progress['search_census']['failed'], ['same-search-members'])
