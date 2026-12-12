"""Keep local pseudonym source commitments out of every knowledge view."""
from codecs import BOM_UTF8
from hashlib import sha256
import os
from pathlib import Path
import re

from .codec import RecordError, decode_canonical, require

HEX = re.compile(r"[a-f0-9]{64}")
MAX_OWNER_ENTRIES = 8192


class ProtectedSources:
    def __init__(self, home, files):
        self.paths = set()
        self.digests = set()
        if home is None:
            return
        count = 0

        def scan(folder):
            nonlocal count
            if not folder.exists():
                return
            require(not folder.is_symlink(),"knowledge-protection-unavailable")
            with os.scandir(folder) as items:
                for item in items:
                    count += 1
                    require(count <= MAX_OWNER_ENTRIES,"knowledge-protection-unavailable")
                    if item.is_dir(follow_symlinks=False):
                        yield Path(item.path)

        authority_root = Path(home) / "authorities"
        for authority in scan(authority_root):
            for grant_dir in scan(authority / "pseudonym-work"):
                if not HEX.fullmatch(grant_dir.name):
                    continue
                raw = files.read(grant_dir/"grant.json", 16384)
                require(sha256(raw).hexdigest()==grant_dir.name,"knowledge-protection-unavailable")
                grant = decode_canonical(raw)
                digest = grant.get("source_sha256")
                require(isinstance(digest,str) and HEX.fullmatch(digest),"knowledge-protection-unavailable")
                self.digests.add(digest)
                if "source_locator_sha256" in grant:
                    locator = files.read(grant_dir/"source-locator.json", 16384)
                    require(sha256(locator).hexdigest()==grant["source_locator_sha256"],"knowledge-protection-unavailable")
                    path = decode_canonical(locator)
                    require(isinstance(path,str) and Path(path).is_absolute(),"knowledge-protection-unavailable")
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
