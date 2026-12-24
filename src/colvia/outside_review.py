"""Ordinary Work only. Never adopt bytes from unrelated paths."""
from .codec import RecordError, require
from . import work_impact, outside_observation as movement
from .credentials import protected_git_path
from .maps import scan_map
from .observation import verify_scope
from .records import link
from .rework import PathIndex, boundary_error, changes, eligible_path
from .tree import read_tree


def git_basis(workspace):
    return workspace.git.review_basis(workspace.root)


def check_basis(workspace, payload):
    scoped = 'managed_guides' in payload
    if scoped:
        if work_impact.managed_guides(workspace.root) != payload['managed_guides']:
            boundary_error('guides')
    if 'git_basis' in payload:
        if payload.get('git_origin') is not None:
            from .git_registration import registered_origin
            require(registered_origin(workspace.git) == payload['git_origin'],'managed-git-source-unverified')
        digest = work_impact.git_basis(workspace,payload['scope'],ordinary=True) if scoped else git_basis(workspace)
        require(digest == payload['git_basis'], 'ordinary-git-basis-changed')


def pending_review(peer, items, *, starting=False, paused=False):
    from .rework import SubmissionBlocked
    from .ui_language import ui_text
    action = (ui_text('일시정지한 Work를 재개해 먼저 검토한 뒤 다시 시도하세요.',
                      'Resume and review the paused Work before retrying.') if paused else
              ui_text('해당 Work를 먼저 검토하세요. 결과를 수락하거나 수정을 요청한 뒤 다시 시도하세요.',
                      'Review that Work first. Retry after accepting it or requesting changes.'))
    raise SubmissionBlocked('plan-baseline-changed' if starting else 'outside-scope-change',
        items, ui_text(f'검토 중인 Work “{peer}”의 파일이 변경 목록에 있습니다.',
                       f'The changes include files from “{peer}”, which is awaiting review.'),
        action, localized=True)


def independent(service, plan, outside, *, starting=False, first=False, stable=None, waiting=None):
    """Pin the heads checked here until publication. Never replace peer proof."""
    index = PathIndex(item['path'] for item in outside)
    root = service.store.root()
    from .maps import map_get
    from .group_records import member_key
    if map_get(root.heads, member_key(plan.payload['work']), service.store.load) is not None:
        return None
    for key, ref in scan_map(root.heads, service.store.load):
        if not key.startswith('work:') or key == 'work:' + plan.payload['work']:
            continue
        other = service._object(ref)
        if other.payload['workspace'] == plan.payload['workspace']:
            # Historical scope is not a permanent reservation. Keep the
            # proof path for pending reviews and managed groups. The root
            # comparison at publication also covers changes of peer phase.
            phase = other.payload['phase']
            paused_review = phase == 'paused' and other.payload.get('origin') == 'review'
            pending = phase == 'review' or paused_review
            if plan.ref.version == 4 and not pending:
                if phase == 'discarded':
                    continue
                if phase == 'completed':
                    # A possible source of revision evidence must not race
                    # publication. Its historical content need not match.
                    if stable is not None and not first:
                        prior = service._object(link(other, 'plan'))
                        stable.update(p for p in prior.payload['scope'] if index.overlaps(p))
                    continue
                if map_get(root.heads, member_key(other.payload['work']), service.store.load) is None:
                    continue
            other_plan = service._object(link(other, 'plan'))
            if any(index.overlaps(path) for path in other_plan.payload['scope']):
                peer_scope = PathIndex(other_plan.payload['scope'])
                cannot_attribute = (starting or first or paused_review or
                                    any(peer_scope.overlaps(i['path']) and
                                        (i['change'] != 'addition' or not eligible_path(i['path']))
                                        for i in outside))
                if pending and plan.ref.version == 4:
                    peer = other.payload['work']
                    if cannot_attribute:
                        pending_review(peer, outside, starting=starting, paused=paused_review)
                    if waiting is not None:
                        waiting.update({i['path']: peer for i in outside if peer_scope.overlaps(i['path'])})
                return None
    return root.ref


def supports_separation(plan, approval):
    """Later grants change the allowed paths, not the kind of Work."""
    return approval.version == 1 or (plan.ref.version == 4 and approval.version in (2, 3))


def can_separate(plan, head, baseline, current):
    from dataclasses import asdict
    return (supports_separation(plan, link(head, 'approval')) and link(head,'context') is None
            and baseline.payload['root'] == asdict(current.topology.root)
            and (baseline.payload['kind']=='plain' or 'git_basis' in plan.payload))


def ordinary_path(path):
    parts = path.casefold().split('/')
    return (eligible_path(path) and not protected_git_path(path)
            and not parts[-1].endswith(('.pem', '.key'))
            and parts[-1] not in ('colvia', 'colvia.cmd', 'colvia.md'))


# Exclusion is never permission to execute, read as agent input, or attribute.
# Only live, independent submissions may use this route. Never relax
# eligible_path(), which is also used for positive peer evidence.
_CONTROL_DIRS = frozenset("""
    .git .github .gitlab .ssh .aws .azure .gnupg .config .docker .kube
    .agents .claude .codex .cursor .gemini .colvia .husky .hooks .devcontainer
    .venv .vscode .idea .run .circleci .secrets .credentials
""".split())
_CONTROL_LEAVES = frozenset("""
    agents.md agents.override.md claude.md claude.local.md gemini.md skill.md
    colvia colvia.cmd colvia.ps1 colvia.md colvia.exe mcp.json tasks.json launch.json
    settings.json settings.local.json permissions.json credentials.json auth.json
    config.toml config.json hooks.json
""".split())
_ACTIVE_SUFFIXES = ('.sh', '.ps1', '.cmd', '.bat', '.com', '.exe', '.dll', '.py', '.js',
                    '.mjs', '.cjs', '.vbs', '.dylib', '.so', '.pem', '.key', '.p12',
                    '.pfx', '.crt', '.cer', '.kdbx', '.ppk', '.token')
_PREFERENCES = ('.idea/workspace.xml', '.vscode/settings.json')


def _outside_role(path):
    """Classify observed names. Unclassified paths remain untrusted, even on acceptance."""
    import unicodedata
    if path in _PREFERENCES:
        return 'inspect'
    if ordinary_path(path):
        return 'ordinary'
    if protected_git_path(path):
        return 'protected'
    parent, _, leaf = path.rpartition('/')
    if leaf == '.DS_Store' and (not parent or ordinary_path(parent)):
        return 'metadata'
    if leaf.startswith('._') and len(leaf) > 2:
        return 'metadata' if ordinary_path(path[:-len(leaf)] + leaf[2:]) else 'protected'
    # Unknown data below a private directory may be excluded. Standalone
    # dotfiles can be policy/credentials and are never inferred to be data.
    parts = path.casefold().split('/')
    if (not any(p.startswith('.') for p in parts[:-1]) or parts[-1].startswith('.')
            or unicodedata.normalize('NFKC', path) != path
            or any(p.startswith('._') or p in _CONTROL_DIRS or p in _CONTROL_LEAVES
                   or p.startswith(('.env', '.git', '.colvia', '.npmrc', '.netrc'))
                   or p.endswith(('.key', '.pem')) for p in parts)
            or parts[-1].endswith(_ACTIVE_SUFFIXES)):
        return 'protected'
    return 'unclassified'


def _live_control_path(path):
    # Evaluate control namespaces at admission only. Updating these rules
    # must never invalidate an already recorded path-only exclusion.
    parts = path.casefold().split('/')
    return (parts[-1] in {'guidelines.md', 'instructions.md', 'config.yaml', 'config.yml'}
            or any(p.split('-', 1)[0] in {'rules', 'instructions', 'hooks', 'hooks.d', 'permissions', 'steering'}
               or (p.startswith('.') and p.endswith(('rules','instructions','hook','hooks')))
               for p in parts[:-1]))


def _preferences(path, raw):
    from .configuration_evidence import projection
    return projection(path, raw) == b'[]'


def _control(path):
    """Vetoes for all outside roles at live admission, never historical replay."""
    import unicodedata
    parts = unicodedata.normalize('NFKC', path).casefold().split('/')
    leaf = parts[-1]
    return (_live_control_path('/'.join(parts))
            or any(part in _CONTROL_DIRS or part in _CONTROL_LEAVES for part in parts)
            or leaf.endswith(_ACTIVE_SUFFIXES + ('.code-workspace', '.instructions.md', '.psm1', '.env', '.lock', '.lockb', '.gradle', '.gradle.kts'))
            or leaf in {'package.json','package-lock.json','pnpm-lock.yaml','npm-shrinkwrap.json','go.sum','bun.lockb','pyproject.toml','setup.cfg','makefile',
                        'dockerfile','cargo.toml','go.mod','pom.xml','gradlew','build.gradle',
                        'build.gradle.kts','settings.gradle','settings.gradle.kts','jenkinsfile',
                        'composer.json','gemfile','rakefile','tox.ini','justfile','pipfile',
                        'cmakelists.txt','build.xml','requirements.txt'})


def _transient(path, role):
    leaf = path.rsplit('/', 1)[-1].casefold()
    return (role == 'metadata'
            or leaf.startswith('~$') and leaf.endswith(('.docx','.xlsx','.pptx','.doc','.xls','.ppt')))


def check_live_exclusions(root, before, after, items, evidence=None, *, starting=False):
    """No path category confers authority. Even ordinary paths can carry controls."""
    from .configuration_evidence import family, compare
    old = {e['path']: e for e in before}
    new = {e['path']: e for e in after}
    # Do not merge two names that would resolve to the same target on
    # another filesystem. Historical replay keeps its original checks.
    names = {i['path'].casefold(): i['path'] for i in items}
    require(len(names) == len(items) and all(names.get(p.casefold(), p) == p
            for table in (old, new) for p in table), 'outside-scope-change')
    for item in items:
        path = item['path']
        require(all(table[path].get('mode') == '100644' for table in (old,new) if path in table),
                'outside-scope-change')
        if family(path):
            compare(root, path, old.get(path), new.get(path), evidence or {})
        else:
            role = _outside_role(path)
            require(role != 'protected' and not _control(path), 'outside-scope-change')
            if starting:
                require(_transient(path, role), 'outside-scope-change')


def live_partition(service, plan, baseline, entries, current, *, starting=False):
    from dataclasses import replace
    from .records import decode_policy
    base = decode_policy(link(baseline,'policy'), service.store.load)
    impact = plan.ref.version == 4
    if not impact:
        require(replace(current.policy, tool=base.tool) == base, 'outside-scope-change')
    scope = frozenset(plan.payload['scope'])
    from .outside_observation import file_ids
    targets = None
    if 'source_ids' in baseline.payload:
        targets = file_ids(current.snapshot, scope.intersection(e['path'] for e in current.snapshot.entries))
    changed, items = partition(entries, current.snapshot.entries, scope, starting=starting, impact=impact,
                               earlier=baseline.payload.get('source_ids', baseline.payload.get('changing',())), later=current.snapshot.changing, targets=targets, complete=movement.complete(baseline),
                               root=baseline.payload['root']['path'])
    if impact:
        # A change to the approved policy cannot hide an out-of-scope edit.
        if base.sources != current.policy.sources and any(
                p.split('/')[-1] == '.gitignore' for p in scope):
            require(not service.workspace.git.ignored(service.workspace.root,
                    [item['path'] for item in items]), 'outside-scope-change')
        return changed, items
    check_live_exclusions(service.workspace.root, entries, current.snapshot.entries, items,
                          plan.payload.get('settings_evidence'), starting=starting)
    return changed, items


def review_settings(service, plan, result):
    """Recheck only previously observed settings. Do not enumerate ignored files."""
    from .configuration_evidence import family, compare
    if plan.ref.version == 4:
        # Approval concerns the listed snapshot, never new executable input.
        # Managed boundaries and the scope have separate live rechecks.
        return
    evidence = plan.payload.get('settings_evidence', {})
    if not evidence and not result.payload.get('outside_count'):
        return
    _, entries = service._baseline(plan)
    scope = set(plan.payload['scope'])
    old = {e['path']:e for e in entries if family(e['path']) and e['path'] not in scope}
    watched = set(evidence) - scope
    if result.payload.get('outside_count'):
        observed = service._object(link(result,'observation'))
        for e in read_tree(link(observed,'tree'),service.store.load):
            path = e['path']
            if family(path) and path not in scope and e != old.get(path):
                watched.add(path)
    if watched:
        current = {e['path']:e for e in service.workspace.selected(watched)}
        for path in watched:
            compare(service.workspace.root, path, old.get(path), current.get(path), evidence)



def partition(before, after, scope, *, starting=False, impact=False, earlier=(), later=(), targets=None, complete=False, root=None):
    """Use identical checks for a live submission and immutable replay."""
    old = {e['path']: e for e in before}
    new = {e['path']: e for e in after}
    outside = [item for item in changes(before, after) if item['path'] not in scope]
    if earlier or later:
        from .outside_observation import ReadBoundary
        unsure = set(earlier).union(later)
        boundary = ReadBoundary(scope)
        require(impact and all(boundary.independent(p) for p in unsure),'outside-scope-change')
        missing = set(earlier) - new.keys() - set(later)
        if complete:
            require(not any(requires_stability(p) for p in missing), 'outside-scope-change')
        elif isinstance(earlier, dict):
            from .outside_observation import check_moves
            require(targets is not None and targets.keys() == scope & new.keys()
                    and not any(requires_stability(p) for p in missing), 'outside-scope-change')
            check_moves(earlier, targets)
        else:
            require(not missing, 'outside-scope-change')
        combined = old.keys() | new.keys() | unsure
        if complete:
            for table in (old, new):
                names = table.keys() | unsure
                require(len({work_impact.key(p) for p in names}) == len(names), 'path-collision')
        else:
            require(len({work_impact.key(p) for p in combined})==len(combined),'path-collision')
        outside = [i for i in outside if i['path'] not in unsure]
        outside.extend(dict(path=p, change='missing-unverified' if p in missing else 'changing')
                       for p in sorted(unsure))
    require(outside, 'outside-scope-change' if starting else 'missing-excluded-changes')
    targets = PathIndex(scope)
    # Only complete observations can distinguish deletion from a move out.
    if not starting and not complete and not scope <= new.keys():
        boundary_error('legacy')
    def protected_path(p):
        role = _outside_role(p)
        if role == 'ordinary':
            return False
        return role == 'protected' or any(
            t[p].get('mode') != '100644' for t in (old, new) if p in t)

    if impact:
        work_impact.check_names(old,new,scope, separate=complete)
        if complete:
            work_impact.check_structure(old, new, scope, root)
        protected = PathIndex(())
    else:
        protected = PathIndex(p for p in old.keys() | new.keys() if protected_path(p))
    removed = PathIndex(old.keys() - new.keys())
    movement.content_boundary(old, new, scope, later, complete=complete)
    unknown = {i['path'] for i in outside if _outside_role(i['path']) == 'unclassified'}
    if unknown:
        # A new private path must not alias another observed or approved name.
        folded = {p.casefold(): p for p in unknown}
        require(len(folded) == len(unknown) and all(
            p.casefold() not in folded or folded[p.casefold()] == p for p in old.keys() | new.keys()),
            'outside-scope-change')
    for item in outside:
        path = item['path']
        require(not targets.overlaps(path) and not protected.overlaps(path)
                and ((impact and complete) or
                     (all(tree[path]['kind'] == 'regular' for tree in (old, new) if path in tree)
                      and not (path not in old and removed.overlaps(path)))), 'outside-scope-change')
    selected = [e for e in after if e['path'] in scope]
    changed = verify_scope([e for e in before if e['path'] in scope], selected, scope)
    if not starting and not changed:
        boundary_error('missing-output')
    require(not starting or not changed, 'outside-scope-change')
    return changed, outside


def requires_stability(path):
    """Independent data can churn. Policy and executable inputs must stay stable."""
    path = work_impact.key(path)
    leaf = path.rsplit('/', 1)[-1]
    if (protected_git_path(path) or any(part.startswith(('.env', '.git', '.npmrc', '.netrc'))
                                     for part in path.split('/'))
            or leaf in {'.bashrc', '.profile', '.zshrc', '.zprofile', '.bash_profile',
                        '.editorconfig', '.yarnrc', '.yarnrc.yml', '.curlrc', '.pypirc'}):
        return True
    # A preferences file outside scope never supplies a tool or agent input.
    if path in _PREFERENCES:
        return False
    return _control(path)


def priority(path):
    """Display order only. No classification grants authority."""
    path = work_impact.key(path)
    *parts, leaf = path.split('/')
    if (leaf in {'agents.md','agents.override.md','claude.md','claude.local.md',
                 'gemini.md','skill.md','permissions.json','mcp.json'}
            or leaf.endswith('.instructions.md')
            or any(p in {'.agents','.claude','.codex','.cursor','.gemini'} for p in parts)
            and leaf in {'settings.local.json','settings.json','config.toml','rules.md'}):
        return 'instructions'
    if (protected_git_path(path) or leaf.startswith('.env') or
            leaf.endswith(('.key','.pem','.token','.kdbx','.ppk')) or
            leaf in {'auth.json','credentials.json'}):
        return 'sensitive'
    if _control(path) or leaf in {'.bashrc','.profile','.zshrc','.zprofile','.editorconfig'}:
        return 'execution'
    return None


def summary(service, plan, result):
    baseline, before = service._baseline(plan)
    observed = service._object(link(result, 'observation'))
    after = read_tree(link(observed, 'tree'), service.store.load)
    _, outside = partition(before, after, frozenset(plan.payload['scope']),impact=plan.ref.version==4,
                           earlier=baseline.payload.get('source_ids', baseline.payload.get('changing',())), later=observed.payload.get('changing',()),
                                targets=observed.payload.get('target_ids'), complete=movement.complete(baseline),
                           root=baseline.payload['root']['path'])
    require(len(outside) == result.payload['outside_count'], 'excluded-changes-mismatch')
    structural = work_impact.structural_names(before, after, outside) if plan.ref.version == 4 else set()
    for item in outside:
        if _outside_role(item['path']) == 'unclassified':
            item['unclassified'] = True
        if plan.ref.version == 4 and (kind := priority(item['path'])):
            item['attention'] = kind
        elif item['path'] in structural:
            item['attention'] = 'structure'
    if plan.ref.version == 4:
        ranks = {'instructions':0, 'sensitive':1, 'execution':2, 'structure':3, None:4}
        outside.sort(key=lambda item: (ranks[item.get('attention')],item['path'].rpartition('/')[0],item['path']))
    return {'count': len(outside), 'items': outside, 'origin': 'unknown'}
