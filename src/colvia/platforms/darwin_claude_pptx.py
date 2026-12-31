"""Standard managed Mac Claude PPTX Work with owner-side edits."""

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import pwd
from secrets import token_hex

from ..codec import canonical_bytes, require
from ..scoped_git_records import pseudonym_target
from ..release_protected_tools import mac_pptx_in_place
from .darwin_claude_installed import DarwinClaudeInstalledPort
from .darwin_claude_pptx_backend import Backend
from .darwin_pptx_sealed import BUILTIN_POLICY, POLICY as CHECKER_POLICY
from .darwin_pseudonym_review import MacReview
from .darwin_scoped_goal import ApprovedGoal
from .darwin_scoped_native import NativePolicy
from .darwin_work_processes import DarwinCommandlessProcesses
from .pptx_pseudonym_driver import PagedReview, PptxDriver
from ..pseudonym_limits import NAMES_LIMIT
from .windows_pseudonym_work import ERROR, PSEUDONYM_RESULT_LIMIT, READ_RESULT, SOURCE_LIMIT, inspect_grant, open_pseudonym_work

PROFILE='colvia-mac-claude-pptx'
HOST_TOOLS=('mcp__colvia__prepare_copy','mcp__colvia__edit_copy','mcp__colvia__'+READ_RESULT)
READ_DENY=('/Users','/Volumes')
_EDITOR=canonical_bytes({'profile':PROFILE,'provider':'claude-code','builtins':['Read'],
                         'host_tools':list(HOST_TOOLS),'deny_read':list(READ_DENY)})
EDITOR_POLICY=NativePolicy(sha256(_EDITOR).hexdigest(),
                           sha256(b'colvia-mac-pptx-owner-edit/v1\n'+_EDITOR).hexdigest())


def approved_pseudonym_goal_v1(goal, target, *, result_limit):
    """The exact prompt used by the r149/r150 Mac pseudonym release policy."""
    require(type(goal) is ApprovedGoal and type(result_limit) is int and
            result_limit>0 and result_limit%1024==0, ERROR)
    pseudonym_target([target])
    safe_path='../editing/'+target
    instructions=(goal.text+'\n가명 사본은 prepare_copy로 받으세요. '
                  'pending_review이면 작업을 종료하세요. ready 뒤에는 prepare_copy의 part로 원본 쪽이나 '
                  '슬라이드가 속한 승인 구간을 다시 확인할 수 있습니다. ready 뒤에만 edit_copy로 '
                  f'승인된 사본 {safe_path}를 편집하세요. 긴 문서는 첫 구간 뒤에 유일한 이어쓰기 표지를 넣고 '
                  '다음 호출부터 old_text에 그 표지와 before_sha256에 직전 응답의 after_sha256을 사용하세요. '
                  '구간당 UTF-8 20 KiB 이내로 보내고 마지막 교체에서는 표지를 제거하세요. '
                  f'완성 Markdown의 한도는 {result_limit // 1024} KiB입니다. '
                  '작성 결과는 편집 응답의 최신 after_sha256을 read_result의 sha256으로 전달해 검토하세요. '
                  '검토가 끝나면 Colvia가 검토판을 발행할 수 있게 턴을 종료하세요. '
                  '가림 창이 닫히거나 취소되면 편집하지 마세요.')
    return ApprovedGoal(goal.plan_sha256,goal.approval_sha256,goal.revision_sha256,instructions)


def environment(scratch):
    account=pwd.getpwuid(os.getuid())
    env={'PATH':'/usr/bin:/bin','HOME':account.pw_dir,'USER':account.pw_name,'LOGNAME':account.pw_name,
         'LANG':'en_US.UTF-8','TMPDIR':str(scratch),'CLAUDE_CODE_TMPDIR':str(scratch),
         'NO_COLOR':'1','DISABLE_AUTOUPDATER':'1',
         'DISABLE_TELEMETRY':'1','DISABLE_ERROR_REPORTING':'1','CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC':'1'}
    return env


@contextmanager
def new_provider(source,names,checkpoint,*,source_type='.pptx',csv_headings=False):
    class Review:
        def __init__(self):
            self.review = MacReview.create(checkpoint)
        def open(self, passages):
            self.review.open(passages)
        def decision(self):
            return 'confirmed' if self.review.approved() else self.review.state()
        def close(self):
            self.review.close()
    review = PagedReview(Review)
    try:
        yield PptxDriver(source,names,checkpoint,review,source_type=source_type,csv_headings=csv_headings)
    finally:
        review.close()


class PptxPort(DarwinClaudeInstalledPort):
    pseudonym_documents=True

    def __init__(self, entry, service, *, provider=new_provider, processes=None):
        self.entry,self.service,self.provider=entry,service,provider
        self.processes=DarwinCommandlessProcesses() if processes is None else processes
        backend=Backend(self.processes,service.authority.files)
        super().__init__(backend,editor_policy=EDITOR_POLICY,checker_policy=CHECKER_POLICY,
                         processes=self.processes)

    @contextmanager
    def bind_approved(self,directory,plan,goal,checkpoint):
        require(type(goal) is ApprovedGoal and callable(checkpoint),ERROR)
        checkpoint()
        head, chain=self.service.get(plan['work'])
        revision = chain.get('revision')
        previous = revision if revision is not None else chain['approval']
        from ..records import link

        require(head is chain.get('start') and chain['plan'].payload == plan
                and chain['plan'].ref.sha256 == goal.plan_sha256
                and chain['approval'].ref.sha256 == goal.approval_sha256
                and (revision.ref.sha256 if revision is not None else None) == goal.revision_sha256
                and link(head,'previous') == previous.ref,ERROR)
        target,=pseudonym_target(plan['preimages'])
        path=directory/'editing'/target
        scratch=directory/'scratch'
        with open_pseudonym_work(self.service,chain['plan'],checkpoint,
                                 lambda: self.service.authority.files.read(path,PSEUDONYM_RESULT_LIMIT),self.provider) as owner:
            require(any(owner.root.is_relative_to(root) for root in READ_DENY)
                    and not owner.root.is_relative_to(directory)
                    and not directory.is_relative_to(owner.root),ERROR)
            from ..protected_tools import ProtectedTools

            env = environment(scratch)
            in_place = mac_pptx_in_place(plan['tools'])
            if not in_place and getattr(self.entry,'home',None) is not None:
                selected = ProtectedTools(self.entry,'claude-code',True)
                selected.verify_selected(plan['tools'])
                provisioned = selected.claude_config(plan['tools']['agent']['path'])
                if provisioned is not None:
                    env['CLAUDE_CONFIG_DIR'] = str(provisioned)
            self.backend.bind(owner, path, env, in_place=in_place, project=self.service.ws.root)
            try:
                bound_goal = approved_pseudonym_goal_v1(goal,target,result_limit=PSEUDONYM_RESULT_LIMIT)
                require(owner.driver.safe_for_agent(bound_goal.text),ERROR)
                yield {'tools':HOST_TOOLS,'deny_read':(*READ_DENY,path.parent),'allow_read':(scratch,),'in_place':in_place}, bound_goal
            finally:
                self.backend.close()

    def start_approved(self,launch,goal,tools):
        require(tuple(launch.tools)==HOST_TOOLS and tuple(launch.writes)==(self.backend.target,),ERROR)
        result=super().start_approved(launch,goal,tools)
        if not result.get('pre_goal_refused') and not result.get('post_goal_refused'):
            result['pseudonym']=self.backend.receipt
            result['review_pending']=self.backend.receipt is None
        return result

    def prepare_check(self,plan):
        head,chain=self.service.get(plan['work'])
        require(head is chain.get('session') and chain['plan'].payload==plan,ERROR)
        root, grant=inspect_grant(self.service,plan['pseudonym_grant'],plan['work'],
                                 pseudonym_target(plan['preimages'])[0])
        inputs = (('source.pptx','source_sha256',SOURCE_LIMIT),('names.json','names_sha256',NAMES_LIMIT))
        for name,pin,limit in inputs:
            require(sha256(self.backend.files.read(root/name,limit)).hexdigest()==grant[pin],ERROR)
        self.backend.checker.prepare(root, plan['preimages'], plan)
        self.checker_policy=BUILTIN_POLICY if self.backend.checker.builtin else CHECKER_POLICY


def port(entry, service, scope):
    require(scope['agent']=='claude-code' and scope['profile']==PROFILE,ERROR)
    return PptxPort(entry,service)
