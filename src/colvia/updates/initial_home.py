"""Publish a fully initialized home; preserve every interrupted staging attempt."""
from ..platforms.owned_install_files import present
from pathlib import Path
import hashlib,os,uuid
from ..codec import RecordError,canonical_bytes,decode_canonical,require
from ..management import ManagerHome
from ..storage.sqlite import _token
from .trust import Trust
from .release_targets import latest_name


def home_pin(files, path, live):
    from ..platforms.owned_install_files import directory_pin
    return directory_pin(files, path, live, 'initial-install-identity-changed')


def matches_home(files, path, identity):
    current = files.directory_identity(path)
    if identity == current:
        return True
    return identity == home_pin(files, path, current)


def initial_intent(operation,target):
    return dict(version=1,operation=operation,target=target)


def initial_target(trust, config):
    return getattr(trust, 'initial_name', None) or config['target']


def release_trust(base, ordinary):
    """Keep a post-bridge first-install intent distinct during recovery."""
    name = latest_name(ordinary)
    require(name != ordinary, 'installation-release-description-changed')

    class ReleaseTrust(base):
        initial_name = name
        release_target = name
    return ReleaseTrust


def _catalog_pin(home, config, marker):
    from .winget_target import install_name
    require(type(marker) is dict and type(marker.get('version')) is int
            and marker['version'] in (1, 2, 3), 'initial-install-identity-changed')
    if marker['version'] == 3:
        name = latest_name(config['target'])
        require(name != config['target'] and marker.get('release_target') == name
                and 'winget' not in marker, 'initial-install-identity-changed')
        return None
    require('release_target' not in marker, 'initial-install-identity-changed')
    if marker['version'] == 1:
        require('winget' not in marker, 'initial-install-identity-changed')
        return None
    pin = marker.get('winget')
    install_name(pin)
    require(home.os_name == 'windows' and home.architecture == pin['architecture']
            and config['target'] == pin['name'] and config['channel'] == pin['channel'],
            'initial-install-identity-changed')
    return pin


def recovery_trust_type(home, config, *, default=Trust):
    # Only explicit first-install recovery may reopen a catalog pin. Neither
    # the installed updater nor repair/reinstallation inherits that selection.
    from .winget_target import pinned_trust
    path = home.root / 'initial-install.json'
    if not home.files.exists(path):
        return default
    marker = decode_canonical(home.files.read(path))
    pin = _catalog_pin(home, config, marker)
    if marker['version'] == 3:
        return release_trust(default, config['target'])
    return default if pin is None else pinned_trust(pin)


def check_initial_download(trust, config, download):
    require(download.get('path') == initial_target(trust, config),
            'installation-release-description-changed')
    pin = getattr(trust, 'initial_pin', None)
    if pin is not None:
        from .winget_target import require_target
        require_target(pin, config['target'], download.get('length'), download.get('sha256'),
                       download.get('custom'))


def initialize_home(root,*,os_name,architecture,files,config,anchor,payload_digest,fetcher,
                    checkpoint=lambda _:None,trust_type=Trust):
    root=Path(root);operation='install-'+uuid.uuid4().hex
    stage=root.with_name(root.name+'.initial-'+uuid.uuid4().hex)
    marker=None
    try:
        home=ManagerHome.create(stage,os_name=os_name,architecture=architecture,files=files)
        # Only the fresh installer publishes this intent. Never infer it on update.
        from ..notice_defaults import MODE_FILE, PENDING
        files.create(stage / MODE_FILE, PENDING)
        checkpoint('home-created')
        saved={k:config[k] for k in ('version','channel','metadata_url','target_url','target')}
        files.create(stage/'updates.json',canonical_bytes(saved));checkpoint('configuration-saved')
        live = files.directory_identity(stage)
        marker=dict(version=1,operation=operation,final_root=str(root),identity=home_pin(files, stage, live),
                    payload_sha256=payload_digest,config=saved,anchor_sha256=hashlib.sha256(anchor).hexdigest())
        pin = getattr(trust_type, 'initial_pin', None)
        if pin is not None:
            marker.update(version=2, winget=pin)
            _catalog_pin(home, config, marker)
        elif getattr(trust_type, 'release_target', None) is not None:
            marker.update(version=3, release_target=trust_type.release_target)
            _catalog_pin(home, config, marker)
        files.create(stage/'initial-install.json',canonical_bytes(marker));checkpoint('identity-saved')
        area=stage/'operations'/operation;files.create_directory(area)
        files.create(area/'install-intent.json',canonical_bytes(initial_intent(operation,initial_target(trust_type,config))))
        checkpoint('intent-saved')
        trust_type.initialize(stage/'trust',anchor=anchor,anchor_sha256=marker['anchor_sha256'],
            metadata_url=config['metadata_url'],target_url=config['target_url'],fetcher=fetcher,files=files)
        checkpoint('trust-initialized')
        files.publish_directory(stage,root,live);checkpoint('home-published')
        # Never carry a path-bound staging object into the final installation.
        home=ManagerHome(root,os_name=os_name,architecture=architecture,files=files)
        trust=trust_type(root/'trust',metadata_url=config['metadata_url'],target_url=config['target_url'],fetcher=fetcher,files=files)
        return home,trust,operation
    except Exception as exc:
        exc.operation=operation
        # Classification is read-only; unknown identity never becomes adoption.
        try:
            if present(stage) and not present(root):exc.publication='unpublished'
            elif marker is not None and not present(stage) and matches_home(files,root,marker['identity']):exc.publication='published'
            else:exc.publication='unknown'
        except (OSError,ValueError,RecordError):exc.publication='unknown'
        raise


def require_initial_completion(home, target):
    # A first install can publish the runtime selector before it writes the
    # completion receipt. Only the explicit bootstrap resume may close it.
    area = home.root/'operations'/target['slot']
    files = home.files
    if not files.exists(area/'install-intent.json'):
        return
    done = area/'completed.json'
    if not files.exists(done):
        error = RecordError('initial-install-recovery-required')
        error.operation = target['slot']
        raise error
    completed = decode_canonical(files.read(done))
    require(completed['version'] == 1 and completed['selection']['selected'] == target,
            'installation-completion-changed')


def initial_head(home,trust,config,anchor):
    f=home.files;marker=decode_canonical(f.read(home.root/'initial-install.json'))
    saved={k:config[k] for k in ('version','channel','metadata_url','target_url','target')}
    pin = _catalog_pin(home, config, marker)
    fields = {'version','operation','final_root','identity','payload_sha256','config','anchor_sha256'}
    if pin is not None:
        fields.add('winget')
    if marker['version'] == 3:
        fields.add('release_target')
    require(marker.get('release_target') == getattr(trust, 'release_target', None) and
            pin == getattr(trust, 'initial_pin', None) and set(marker) == fields and
            marker['final_root']==str(home.root) and
            matches_home(f,home.root,marker['identity']) and marker['config']==saved,'initial-install-identity-changed')
    require(marker['anchor_sha256']==hashlib.sha256(anchor).hexdigest()==trust.state()[1]['anchor_sha256'],'initial-install-anchor-changed')
    operation=marker['operation'];seen=set()
    if pin is not None:
        _token(operation)
        require(not f.exists(home.root/'operations'/operation/'retry-of.json'),
                'initial-attempt-chain-invalid')
    while True:
        _token(operation);require(operation not in seen and len(seen)<4096,'initial-attempt-chain-invalid');seen.add(operation)
        area=home.root/'operations'/operation;f.private_directory(area)
        require(decode_canonical(f.read(area/'install-intent.json'))==initial_intent(operation,initial_target(trust,config)),'installation-intent-changed')
        if not f.exists(area/'retried-by.json'):return operation
        link=decode_canonical(f.read(area/'retried-by.json'))
        require(type(link) is dict and set(link)=={'version','previous','next'} and link['version']==1 and link['previous']==operation,'initial-attempt-chain-invalid')
        _token(link['next'])
        require(decode_canonical(f.read(home.root/'operations'/link['next']/'retry-of.json'))==link,'initial-attempt-chain-invalid')
        operation=link['next']


def retry_claim(home,trust,config,anchor,*,previous,operation):
    # Caller owns management.lock throughout validation, claim and preparation.
    _token(previous);_token(operation);f=home.files
    require(initial_head(home,trust,config,anchor)==previous,'initial-attempt-not-current')
    require(not present(home.slots.root/'runtime.json') and not home.projects(),'initial-retry-already-active')
    for name in ('bin','entry.json','receiver.json','native-update.json','notice-app.pending','notice-choice.json','notice-registration.json','notice-registration.pending'):
        require(not present(home.root/name),'initial-retry-live-effects')
    old=home.root/'operations'/previous
    require(not f.exists(old/'completed.json'),'initial-retry-already-completed')
    quarantined=f.exists(old/'quarantine-intent.json')
    if quarantined:
        from .initial_quarantine import completed
        require(f.exists(old/'quarantine-complete.json'),'initial-quarantine-incomplete')
        require(completed(home,previous)['successor']==operation,'initial-quarantine-successor-mismatch')
    # A prepared-but-unpublished attempt may be superseded explicitly. All live
    # paths above must still be absent; old preparations/signatures are retained.
    area=home.root/'operations'/operation
    if quarantined and present(area):
        f.private_directory(area)
        require({p.name for p in area.iterdir()}<= {'retry-of.json','install-intent.json'},'initial-retry-area-changed')
    else:f.create_directory(area)
    link=dict(version=1,previous=previous,next=operation)
    for name,value in (('retry-of.json',link),('install-intent.json',initial_intent(operation,initial_target(trust,config)))):
        raw=canonical_bytes(value)
        if f.exists(area/name):require(f.read(area/name)==raw,'initial-retry-area-changed')
        else:f.create(area/name,raw)
    # Unlinked orphan preparation has no effects and remains evidence. Publishing
    # this no-replace edge is the only claim; a previous attempt cannot fork.
    f.create(old/'retried-by.json',canonical_bytes(link))
