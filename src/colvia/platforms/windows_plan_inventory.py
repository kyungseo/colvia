"""One optional Windows observation hint per private authority generation."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import stat

from ..binding import NativeLocation
from ..codec import RecordError
from ..storage.windows import WindowsFiles
from .windows_directory import WindowsStamp, report_full_fallback


_LIMIT = 32 * 1024 * 1024
_VERSION = 3


def topology_key(topology):
    return {role:asdict(value) if (value := getattr(topology,role)) is not None else None
            for role in ('root','common','gitdir')} | {"kind":topology.kind}


def _path(store):
    return Path(store.path).parent / "plan-inventory"


@dataclass(frozen=True)
class PlanInventory:
    root: NativeLocation
    topology: dict
    workspace: object
    boundaries: dict
    policy_digest: str
    stamps: dict
    entries: dict
    direct: frozenset


def for_plan_recheck(workspace, observation, scope):
    snapshot = observation.snapshot
    if snapshot.changing or snapshot.linked:
        return None
    inventory = snapshot.inventory
    if any(type(stamp) is not WindowsStamp or stamp.volume != snapshot.root.volume
           for stamp in inventory):
        report_full_fallback("baseline-stamps-unusable")
        return None
    stamps = {stamp.native_path: stamp for stamp in inventory}
    if len(stamps) != len(inventory):
        report_full_fallback("duplicate-baseline-name")
        return None
    return PlanInventory(snapshot.root, topology_key(observation.topology), workspace,
                         observation.structural.boundaries, observation.policy.digest, stamps,
                         {entry["path"]: entry for entry in snapshot.entries}, scope)


def remember(store, plan, baseline, observation):
    if observation.snapshot.changing or observation.snapshot.linked:
        return
    inventory = observation.snapshot.inventory
    if any(type(stamp) is not WindowsStamp for stamp in inventory):
        return
    try:
        contents = json.dumps({
            "version": _VERSION, "plan": plan.sha256, "baseline": baseline.sha256,
            "topology": topology_key(observation.topology), "policy": observation.policy.digest,
            "boundaries": {path:list(identity) for path,identity in observation.structural.boundaries.items()},
            "stamps": [(s.native_path, s.volume, s.file_id, s.mode, s.size, s.mtime_ns, s.ctime_ns, s.attributes)
                       for s in inventory],
        }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        raw = sha256(contents).hexdigest().encode("ascii") + b"\n" + contents
        if len(raw) > _LIMIT:
            return
        path = _path(store)
        files = WindowsFiles()
        files.private_directory(path.parent)
        try:
            previous = files.read(path, _LIMIT)
        except FileNotFoundError:
            files.create(path, raw)
        else:
            if previous != raw:
                files.replace(path, raw, previous, limit=_LIMIT)
    except (OSError, RecordError, ValueError, TypeError, AttributeError):
        # Failure to retain the hint leaves the recorded plan usable in full mode.
        return


def load(store, plan, baseline, workspace, entries, scope):
    if baseline.payload.get('changing'):
        return None
    path = _path(store)
    try:
        files = WindowsFiles()
        files.private_directory(path.parent)
        raw = files.read(path, _LIMIT)
        digest, separator, contents = raw.partition(b"\n")
        if not separator or digest != sha256(contents).hexdigest().encode("ascii"):
            report_full_fallback("hint-checksum")
            return None
        value = json.loads(contents)
        if (type(value["version"]) is not int or value["version"] != _VERSION or value["plan"] != plan.sha256 or
                value["baseline"] != baseline.ref.sha256 or
                value["topology"]["root"] != baseline.payload["root"] or
                type(value["policy"]) is not str or len(value["policy"]) != 64):
            report_full_fallback("hint-identity-or-format")
            return None
        root = NativeLocation(**value["topology"]["root"])
        boundaries = {path:tuple(identity) for path,identity in value["boundaries"].items()}
        stamps = {}
        for row in value["stamps"]:
            s = WindowsStamp(*row)
            if (type(s.native_path) is not str or not s.native_path or s.native_path in stamps or
                    s.volume != root.volume or type(s.file_id) is not str or
                    s.mode not in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK) or
                    not all(type(x) is int and x >= 0 for x in (s.size, s.mtime_ns, s.ctime_ns, s.attributes))):
                report_full_fallback("hint-stamp-invalid")
                return None
            stamps[s.native_path] = s
    except FileNotFoundError:
        report_full_fallback("hint-missing")
        return None
    except (OSError, RecordError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        report_full_fallback("hint-unreadable-or-invalid")
        return None
    return PlanInventory(root, value["topology"], workspace, boundaries, value["policy"], stamps,
                         {e["path"]:e for e in entries}, frozenset(scope))
