"""One native attestation for an unchanged approved project namespace projection."""
from hashlib import sha256
from pathlib import Path

from ..codec import canonical_bytes, require
from ..execution import schema
from .windows_codex_edit_calls import _call_id, callback_fields
from .windows_codex_file_editor import NAMESPACE_TOOL, NamespacePlanBinding, NamespacePlanReceipt
from .windows_codex_startup_channel import mark_work, watch_work

_ERROR = 'scoped-git-codex-namespace-plan-unproven'
_RESULT = [{'type':'inputText','text':'The approved file plan was confirmed for review.'}]


class NamespacePlan:
    def __init__(self, launch, files, verify_projection, postimages):
        self.launch = launch
        self.files = files
        self.verify_projection = verify_projection
        self.postimages = dict(postimages)
        self.marker = Path(str(launch.namespace_marker))
        self.initial = canonical_bytes({'version':1,'state':'pending','plan':launch.namespace_plan_sha256,
                                        'work':launch.work_sha256,'launch':launch.digest()})

    def prepare(self):
        self.verify_projection()
        self.files.create_directory(self.marker.parent)
        self.files.private_directory(self.marker.parent)
        self.files.create(self.marker,self.initial)

    def spec(self):
        return {'type':'function','name':NAMESPACE_TOOL,
                'description':'Confirm the exact approved deletion or unchanged rename for review.',
                'inputSchema':{'type':'object','additionalProperties':False,'required':['plan_id'],
                               'properties':{'plan_id':{'type':'string','enum':[self.launch.namespace_plan_sha256]}}}}

    def instructions(self, *, with_references=False):
        if with_references:
            return ('Read the approved references and wait for their results before confirming the plan. '
                    'Call colvia_confirm_file_plan with the declared plan_id and await its result. '
                    'Do not edit files or run a shell. Use only the declared Colvia tools.')
        return ('The owner approved the file changes declared by this Work. '
                'Call colvia_confirm_file_plan for the declared plan_id and await the result. '
                'Do not edit files, run a shell, or call other tools.')

    def current_marker(self, expected):
        require(self.files.read(self.marker,len(expected)) == expected,_ERROR)


class NamespacePlanCalls:
    def __init__(self, channel, thread, namespace, editor, *, tool_namespace=None):
        self.tool_namespace = tool_namespace
        self.channel, self.thread, self.namespace, self.editor = channel, thread, namespace, editor
        self.arguments = {'plan_id':namespace.launch.namespace_plan_sha256}
        self.pending = self.receipt = self.validated = self.sealed = None

    @property
    def writing(self):
        # Native plan confirmation must not overlap a reference read.
        return self.pending is not None

    active_read_count = 0

    def notification(self, method, item):
        ident = _call_id(item.get('id'))
        require(item.get('tool') == NAMESPACE_TOOL and item.get('namespace') == self.tool_namespace and
                item.get('arguments') == self.arguments, _ERROR)
        if method == 'item/started':
            require(self.pending is None and self.receipt is None and
                    item.get('status') == 'inProgress' and item.get('success') is None,_ERROR)
            self.pending = ident
            return
        require(method == 'item/completed' and self.pending == ident and self.receipt is not None and
                item.get('status') == 'completed' and item.get('success') is True and
                item.get('contentItems') == _RESULT,_ERROR)
        self.pending = None
        mark_work(self.channel,stage='approved-namespace-validated')
        return True

    def request(self, frame, turn):
        watch_work(self.channel,'namespace-plan-request')
        fields = {'id','method','params'}
        require((frame.keys() == fields or (frame.keys() == fields | {'jsonrpc'} and frame['jsonrpc'] == '2.0'))
                and frame.get('method') == 'item/tool/call',_ERROR)
        params, request = frame.get('params'),frame.get('id')
        require((type(request) is int and 0 <= request < 2**53) or
                (type(request) is str and request.isascii() and 0 < len(request) <= 128),_ERROR)
        require(self.receipt is None and self.validated is None and self.pending is not None
                and callback_fields(params,self.tool_namespace) and params['tool'] == NAMESPACE_TOOL
                and params['arguments'] == self.arguments and params['callId'] == self.pending
                and params['threadId'] == self.thread == self.channel.thread_id
                and params['turnId'] == turn == self.channel.work_turn_id,_ERROR)
        proof = self.namespace
        self.sealed = proof.verify_projection()
        before = sha256(proof.initial).hexdigest()
        self.validated = canonical_bytes({'version':1,'state':'validated','plan':proof.launch.namespace_plan_sha256,
                                          'work':proof.launch.work_sha256,'projection':self.sealed,
                                          'thread':schema.digest(self.thread),'turn':schema.digest(turn),
                                          'call':schema.digest(self.pending),'request':schema.digest(request)})
        after = sha256(self.validated).hexdigest()
        binding = NamespacePlanBinding(proof.launch.digest(),proof.launch.work_sha256,self.thread,turn,self.pending,
                                       request,None,str(proof.marker),before,after)

        def authorize():
            require(self.thread == self.channel.thread_id and turn == self.channel.work_turn_id
                    and proof.verify_projection() == self.sealed,_ERROR)
            proof.current_marker(proof.initial)

        watch_work(self.channel,'namespace-plan-native-proof')
        authorize()
        receipt = self.editor.apply(before,self.validated,authorize_input=authorize,binding=binding)
        require(type(receipt) is NamespacePlanReceipt and (receipt.before,receipt.after) == (before,after)
                and receipt.binding_sha256 == binding.digest(),_ERROR)
        proof.current_marker(self.validated)
        self.receipt = receipt
        self.channel._send({'jsonrpc':'2.0','id':request,'result':{'success':True,'contentItems':_RESULT}})

    def postimages(self):
        proof = self.namespace
        require(self.pending is None and self.receipt is not None and
                proof.verify_projection() == self.sealed,_ERROR)
        proof.current_marker(self.validated)
        return dict(proof.postimages)

    def closed_digest(self, members):
        self.postimages()
        require(self.receipt.child in members,_ERROR)
        return schema.digest({'purpose':'colvia-approved-namespace-plan/v1','plan':self.arguments['plan_id'],
                              'projection':self.sealed,'native':self.receipt.record()})
