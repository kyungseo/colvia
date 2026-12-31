"""Keep owner-local pseudonym material out of every knowledge view."""
from codecs import BOM_UTF8
from collections import OrderedDict
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
from threading import Lock

from .codec import RecordError, decode_canonical, require

HEX = re.compile(r"[a-f0-9]{64}")
RESTORED_FILE = re.compile(r"(?:restored|v4-[a-f0-9]{32})\.md")
RESTORE_PROOF = re.compile(r"v4-[a-f0-9]{32}\.sha")
MAX_RESTORE_BYTES = 4 * 1024 * 1024
PROTECTION_UNAVAILABLE = "knowledge-protection-unavailable"


def _fingerprint(value):
    require(isinstance(value,str) and HEX.fullmatch(value),PROTECTION_UNAVAILABLE)
    return value


# This budget affects reuse only. Every record is still checked on a cache miss.
_MAX_CACHED_RESTORES = 16384
_verified_restores = OrderedDict()
_cache_lock = Lock()


def protection_message(translate):
    return translate(
        "가명 자료의 보호 기록을 확인할 수 없어 조회를 중단했습니다. 원복이나 복구가 진행 중이면 마친 뒤 다시 시도하세요. 계속되면 보호 기록을 그대로 보존하고 Colvia 지원에 문의하세요.",
        "Colvia paused the lookup because it could not verify the pseudonym protection records. If a restore is in progress, let it finish and try again. If this persists, keep the protection records intact and contact Colvia support.",
    )


@contextmanager
def _directory(folder, *, optional=False):
    def stamp(info):
        require(stat.S_ISDIR(info.st_mode),PROTECTION_UNAVAILABLE)
        return info.st_dev,info.st_ino,info.st_mtime_ns,info.st_ctime_ns,info.st_mode

    try:
        before = stamp(folder.lstat())
    except FileNotFoundError:
        if not optional:
            raise
        yield ()
        return
    with os.scandir(folder) as entries:
        yield entries
    require(stamp(folder.lstat())==before,PROTECTION_UNAVAILABLE)


def _restore_fingerprint(files, path):
    with files.read_stream(path, MAX_RESTORE_BYTES, with_stamp=True) as (stream, stamp):
        with _cache_lock:
            saved = _verified_restores.get(path) if stamp is not None else None
            if saved is not None and saved[0]==stamp:
                _verified_restores.move_to_end(path)
        if saved is not None and saved[0]==stamp:
            return saved[1]
        digest = sha256()
        for part in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(part)
        verified = digest.hexdigest()
    # The pinned adapter verifies the handle again before leaving its context.
    if stamp is not None:
        with _cache_lock:
            _verified_restores[path] = stamp,verified
            _verified_restores.move_to_end(path)
            if len(_verified_restores)>_MAX_CACHED_RESTORES:
                _verified_restores.popitem(last=False)
    return verified


def _restore_fingerprints(files, grant_dir):
    proof, bodies = {}, {}
    with _directory(grant_dir) as entries:
        for item in entries:
            path = Path(item.path)
            stem = path.stem.lower()
            if RESTORE_PROOF.fullmatch(item.name.lower()):
                require(stem not in proof and item.is_file(follow_symlinks=False),PROTECTION_UNAVAILABLE)
                content = files.read(path,64)
                require(re.fullmatch(rb"[a-f0-9]{64}",content),PROTECTION_UNAVAILABLE)
                proof[stem] = content.decode("ascii")
            elif RESTORED_FILE.fullmatch(item.name.lower()):
                require(stem not in bodies and item.is_file(follow_symlinks=False),PROTECTION_UNAVAILABLE)
                bodies[stem] = _restore_fingerprint(files,path)

    # Keep proof-only entries: the owner may already have moved the body.
    # Older body-only entries still need a live, verified digest.
    for stem, digest in bodies.items():
        require(stem not in proof or proof[stem]==digest,PROTECTION_UNAVAILABLE)
    return set(proof.values()) | set(bodies.values())


class ProtectedSources:
    def __init__(self, home, files):
        self.paths = set()
        self.digests = set()
        if home is not None:
            try:
                self._collect(Path(home)/"authorities",files)
            except (OSError, ValueError, RecursionError):
                raise RecordError(PROTECTION_UNAVAILABLE) from None

    def _collect(self, authority_root, files):
        with _directory(authority_root,optional=True) as authorities:
            for authority in authorities:
                require(not authority.is_symlink(),PROTECTION_UNAVAILABLE)
                if not authority.is_dir(follow_symlinks=False):
                    continue
                with _directory(Path(authority.path)/"pseudonym-work",optional=True) as grants:
                    for grant in grants:
                        if HEX.fullmatch(grant.name.lower()):
                            require(grant.is_dir(follow_symlinks=False),PROTECTION_UNAVAILABLE)
                            self._grant(Path(grant.path),files)

    def _grant(self, grant_dir, files):
        raw = files.read(grant_dir/"grant.json",16384)
        require(sha256(raw).hexdigest()==grant_dir.name.lower(),PROTECTION_UNAVAILABLE)
        grant = decode_canonical(raw)
        require(isinstance(grant,dict),PROTECTION_UNAVAILABLE)
        self.digests.add(_fingerprint(grant.get("source_sha256")))
        if "names_sha256" in grant:
            self.digests.add(_fingerprint(grant["names_sha256"]))
        if 'masks_sha256' in grant:
            self.digests.add(_fingerprint(grant['masks_sha256']))
        if 'approved_word_sha256' in grant:
            self.digests.add(_fingerprint(grant['approved_word_sha256']))
        restores = _restore_fingerprints(files,grant_dir)
        self.digests.update(restores)
        if grant.get('format') == 'local-chat-v1':
            # Approval for manual chat is not permission to add the private
            # document, its receipt or a restoration proof to knowledge.
            self.digests.add(grant_dir.name.lower())
            self.digests.add(_fingerprint(grant.get('preview_sha256')))
            self.digests.update(sha256(item.encode('ascii')).hexdigest() for item in restores)
        if "source_locator_sha256" in grant:
            locator = files.read(grant_dir/"source-locator.json",16384)
            require(sha256(locator).hexdigest()==grant["source_locator_sha256"],PROTECTION_UNAVAILABLE)
            self.digests.add(_fingerprint(grant["source_locator_sha256"]))
            path = decode_canonical(locator)
            require(isinstance(path,str) and Path(path).is_absolute(),PROTECTION_UNAVAILABLE)
            self.paths.add(self.path_key(path))

    @staticmethod
    def path_key(path):
        # Conservative on hosts that may use a case-insensitive volume.
        return os.path.normcase(os.fspath(path)).casefold()

    def check(self, path, digest=None):
        require(self.path_key(path) not in self.paths and digest not in self.digests,"knowledge-protected-path")

    def check_contents(self, path, raw, digest=None):
        exact = digest if digest is not None else sha256(raw).hexdigest()
        self.check(path,exact)
        if not self.digests:
            return
        # UTF-8 BOMs and common newline conventions do not change visible text.
        # Keep the actual bytes as the identity used by stored document pins.
        lines = raw.removeprefix(BOM_UTF8).replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        for separator in (b"\n", b"\r\n", b"\r"):
            body = lines.replace(b"\n",separator)
            require(sha256(body).hexdigest() not in self.digests
                    and sha256(BOM_UTF8+body).hexdigest() not in self.digests,"knowledge-protected-path")

    def scrub(self,text):
        for path in self.paths:
            if path:
                text = re.sub(re.escape(path),"[보호 자료]",text,flags=re.IGNORECASE)
        return text
