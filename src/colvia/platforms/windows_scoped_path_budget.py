"""Length check for paths emitted by a Windows approval-scoped Git Work."""
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from ..codec import require
from ..storage.windows import LOCAL_PATH_LIMIT, _path_spelling, prepared_path

TOKEN = '0'*32  # representative UUID token; content does not affect path length


@dataclass(frozen=True)
class PathBudgetIssue:
    area: str
    units: int

    @property
    def shorten_by(self):
        return self.units-LOCAL_PATH_LIMIT


def units(path):
    return len(str(path).encode('utf-16-le'))//2


def prepared(path):
    return prepared_path(path,TOKEN)


def relative(value):
    require(type(value) is str and '\\' not in value, 'scoped-git-unsupported-filename')
    path = PurePosixPath(value)
    require(not path.is_absolute() and path.parts and '..' not in path.parts and path.as_posix()==value,
            'scoped-git-unsupported-filename')
    return path.parts


def sealed_check_directory(scope, token):
    return scope.parent/('check-'+token)


def candidate_paths(project, authority, index, changes, inputs, *, batch):
    # The access validator always keeps its length limit. The spelling-only
    # parser lets us distinguish a long valid root from an invalid name.
    project = PureWindowsPath(_path_spelling(str(project)))
    authority = PureWindowsPath(_path_spelling(str(authority)))
    yield 'workspace', project
    yield 'session', authority
    yield 'workspace', PureWindowsPath(_path_spelling(str(index)))
    selected = {name:relative(name) for name in sorted({*changes,*inputs})}
    for parts in selected.values():
        yield 'workspace', project.joinpath(*parts)

    scope = authority/('scope-'+TOKEN)
    check = sealed_check_directory(scope,TOKEN)
    for name,parts in selected.items():
        yield 'session', (scope/'editing').joinpath(*parts)
        if changes.get(name)!='delete':
            yield 'sealed-check', (check/'inputs').joinpath(*parts)

    for name in ('start-outcome.json','codex-start-steps.json','probe-receipt.json','session.json','settings.json','mcp.json'):
        yield 'session', prepared(scope/name)
    for name in ('approved.txt','outside.txt','probe.cjs'):
        yield 'session', prepared(scope/'probe'/name)
    for name in ('requests','probe-requests'):
        yield 'session', prepared(scope/name/(TOKEN+'.json'))
    for suffix in ('.request','.claim','.receipt'):
        yield 'session', prepared(scope/'shell-audit'/(TOKEN+suffix))
    yield 'session', prepared(scope/'shell-audit'/'transcript')
    yield 'sealed-check', prepared(check/(TOKEN+'.json'))
    yield 'sealed-check', prepared(check/'check-entry.cjs')
    yield 'sealed-check', check/'scratch'/'check-entry'

    stage = authority/'effects'/('scoped-'+TOKEN)
    if any(verb!='add' for verb in changes.values()):
        yield 'effects', stage/'000000.original'
        marker = '000000.original.remove-pre.intent' if batch else 'remove-pre.intent'
        yield 'effects', prepared(stage/marker)
    if any(verb!='delete' for verb in changes.values()):
        candidate = stage/'000000.post'
        yield 'effects', candidate
        yield 'effects', prepared(candidate.with_name(candidate.name+'.permission-prepared'))
        yield 'effects', prepared(candidate.with_name(candidate.name+'.permission-attempt'))
    yield 'effects', stage/'empty-security-check'
    if any(verb=='add' and '/' in name for name,verb in changes.items()):
        yield 'effects', prepared(stage/'parents-creation-attempt')
    yield 'effects', prepared(authority/'effect.lock')


def path_budget(project, authority, index, changes, inputs, *, batch):
    """Report length overruns without exposing paths; retain other validator errors."""
    overhead = {}
    for area,path in candidate_paths(project,authority,index,changes,inputs,batch=batch):
        size = units(_path_spelling(str(path)))
        if size > LOCAL_PATH_LIMIT:
            overhead[area] = max(overhead.get(area,0),size)
    return tuple(PathBudgetIssue(area,overhead[area]) for area in sorted(overhead))


def require_path_budget(project, authority, index, changes, inputs, *, batch):
    issues = path_budget(project,authority,index,changes,inputs,batch=batch)
    require(not any(issue.area=='workspace' for issue in issues),'scoped-git-windows-workspace-path-too-long')
    require(not issues,'scoped-git-windows-private-path-too-long')
