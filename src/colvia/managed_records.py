"""Records for opt-in, single-target editing under one project authority."""
import re
from .codec import require
from .graph import Schema
from .records import fields, one, text
from .storage.sqlite import _token

PREFIX = 'managed-work:'
ENROLLMENT = 'managed:enrollment'
NOTICE = '이 프로젝트를 관리형 Work에 연결하면 구버전 Colvia에서는 이 프로젝트의 기존 Work도 열 수 없습니다. 다른 프로젝트는 영향을 받지 않습니다.'


def filename(value):
    # The first contract handles existing ASCII files directly under the root.
    require(type(value) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(?:csv|txt)', value)
            and value.partition('.')[0].upper() not in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(10)),*(f'LPT{i}' for i in range(10))},
            'managed-unsupported-filename')
    return value


def schemas():
    def schema(kind, names, edges, check, version=1):
        def validate(payload):
            fields(payload, set(names))
            for name in edges:
                one(payload, name)
            check(payload)
        return Schema(kind,version,{k:role for k,(role,_) in edges.items()},validate,
                      {k:frozenset({target}) for k,(_,target) in edges.items()})

    def enrollment(p):
        text(p['workspace'],128)
        require(p['notice']==1,'managed-notice-required')
        text(p['statement'])

    def plan(p):
        _token(p['work'])
        filename(p['target'])
        filename(p['dependency'])
        require(p['target'].casefold()!=p['dependency'].casefold(),'managed-overlapping-inputs')
        text(p['check'])
        text(p['title'])
        require(isinstance(p['context'],dict),'managed-context-required')

    def active(p):
        require(re.fullmatch(r'edit-[0-9a-f]{32}',p['folder']) is not None,'managed-edit-identity')
        require(isinstance(p['identity'],list),'managed-edit-identity')
        text(p['statement'])

    def windows_reservation(p):
        from .worker_records import native_identity_kind
        text(p['statement'])
        recovery = p['recovery']
        require(isinstance(recovery, dict) and set(recovery) == {'backup','descriptor'} and
                native_identity_kind(recovery['backup']) == 'windows','managed-recovery-invalid')
        text(recovery['descriptor'], 65536)

    return [
        schema('managed.enrollment',('workspace','notice','statement'),
               {'baseline':('integrity','observation.snapshot'),'registration':('decision','workspace.registration')},enrollment),
        schema('managed.plan',('work','target','dependency','check','title','context'),
               {'enrollment':('decision','managed.enrollment'),'before':('integrity','body.complete'),
                'input':('integrity','body.complete')},plan),
        schema('managed.active',('folder','identity','statement'),{'plan':('decision','managed.plan')},active),
        schema('managed.submission',('reported_check',),{'active':('decision','managed.active'),
               'body':('integrity','body.complete')},lambda p:text(p['reported_check'])),
        schema('managed.reservation',('statement',),{'submission':('decision','managed.submission'),
               'manifest':('integrity','worker.manifest')},lambda p:text(p['statement'])),
        schema('managed.reservation',('statement','recovery'),{'submission':('decision','managed.submission'),
               'manifest':('integrity','worker.manifest')},windows_reservation,version=2),
        *[schema('managed.permission-kept',('choice','snapshot'),{'previous':('decision',previous)},
                 lambda p: (text(p['choice'],64), require(isinstance(p['snapshot'],dict),'managed-choice-invalid')),
                 version=version) for version, previous in enumerate(('managed.reservation','managed.restoring'),1)],
        schema('managed.restoring',('reason',),{'reservation':('decision','managed.reservation')},lambda p:text(p['reason'])),
        schema('managed.restored',(),{'restoring':('decision','managed.restoring')},lambda p:None),
        schema('managed.acceptance',(),{'reservation':('decision','managed.reservation')},lambda p:None)]

