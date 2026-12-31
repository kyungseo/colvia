"""Host tools for a Claude pseudonym copy over the launch's own SDK pipe."""
from hashlib import sha256
import re

from ..codec import RecordError, require
from .windows_pseudonym_work import (
    COPY_PART_MAXIMUM, EDIT_SIZE_ERROR, ERROR, PSEUDONYM_EDIT_LIMIT, PSEUDONYM_RESULT_LIMIT,
    READ_RESULT, RESULT_SIZE_ERROR,
)

CLAUDE_SDK_SERVER = 'colvia'
_MAX_EDIT_RETRIES = 2
_ANCHOR_ERROR = 'scoped-git-pseudonym-anchor'
_SAFETY_ERROR = 'scoped-git-pseudonym-safety'


def _sha(raw):
    return sha256(raw).hexdigest()


# The anchor helpers import the Windows runner. Load them only when needed
# so either runner can import this module while it is being initialized.
class HostTools:
    def __init__(self, work, files, target, session):
        self.work,self.files,self.target = work,files,target
        self.session,self.turn = session,None
        self.edited = None
        self.retry_pending = False
        self.edit_retries = 0
        initial, self.target_stamp = self.read_target()
        require(_sha(initial) == work.initial, ERROR)
        self.pending_seen=False
        common=('project_id','document_id','copy_id')
        self.fields={'prepare_copy':common,READ_RESULT:(*common,'sha256'),'edit_copy':(*common,'markdown')}

    def tools(self):
        from .windows_codex_file_editor import EDIT_ANCHOR_BYTES

        identifiers = {field:{'type':'string','enum':[self.work.grant[field]]}
                       for field in self.fields['prepare_copy']}
        options = {
            'prepare_copy': ('Get the authorized pseudonym copy or local review status. Once ready, '
                             'omit part or use part 1 for the beginning. Request any approved part again '
                             'as needed. Cite source page or slide headings and report marked omissions.',
                             {'part':{'type':'integer','minimum':1,'maximum':COPY_PART_MAXIMUM}}),
            READ_RESULT: ('After ready, if previous_result_sha256 is present, read the approved previous '
                          'review using that SHA-256 before the first edit. After an edit, read only the '
                          'result using the latest after_sha256. Request any part of that result as needed.',
                          {'sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'},
                           'part':{'type':'integer','minimum':1,'maximum':COPY_PART_MAXIMUM}}),
            'edit_copy': (f'Edit the approved Work copy after receiving ready. Maximum '
                          f'{PSEUDONYM_EDIT_LIMIT} UTF-8 bytes per request. To replace a unique '
                          'old_text anchor, always give the current before_sha256. Only the first '
                          'edit may replace the whole file. For that edit, omit old_text and omit '
                          'before_sha256 or give the exact hash from ready. Use nonempty Markdown for a '
                          'whole file. For a replacement, the byte limit includes the anchor. '
                          'If denied, correct the edit and call edit_copy again. The file is unchanged.',
                          {'markdown':{'type':'string','maxLength':PSEUDONYM_EDIT_LIMIT},
                           'old_text':{'type':'string','minLength':1,'maxLength':EDIT_ANCHOR_BYTES},
                           'before_sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'}}),
        }
        tools = [{'name':name,'description':description,
                 'inputSchema':{'type':'object','additionalProperties':False,
                                'required':list(self.fields[name]),'properties':identifiers | properties}}
                for name,(description,properties) in options.items()]
        for tool in tools:
            if tool['name'] == 'edit_copy':
                tool['inputSchema']['dependentRequired'] = {'old_text': ['before_sha256']}
        return tools

    def begin_turn(self,session,turn):
        require(session==self.session and self.turn is None and type(turn) is str and bool(turn),ERROR)
        self.turn=turn

    def read_target(self, expected=None):
        with self.files.read_stream(self.target,PSEUDONYM_RESULT_LIMIT,with_stamp=True) as (stream,stamp):
            require(stamp is not None and (expected is None or expected == stamp),
                    'scoped-git-pseudonym-target')
            raw = stream.read(PSEUDONYM_RESULT_LIMIT+1)
            require(len(raw) <= PSEUDONYM_RESULT_LIMIT, ERROR)
        return raw, stamp

    def invoke(self, name, args):
        invalid = 'scoped-git-pseudonym-arguments'
        require(self.turn is not None and type(name) is str and name in self.fields and type(args) is dict, invalid)
        fields = set(self.fields[name])
        segment = name == 'edit_copy' and 'old_text' in args
        if segment:
            require('before_sha256' in args, 'scoped-git-pseudonym-missing-version')
            fields.add('old_text')
        if name == 'edit_copy' and 'before_sha256' in args:
            fields.add('before_sha256')
        if name in ('prepare_copy', READ_RESULT) and 'part' in args:
            fields.add('part')
        require(args.keys() == fields, invalid)
        if 'part' in args:
            require(type(args['part']) is int, invalid)
        for key in ('before_sha256', 'sha256'):
            if key in args:
                require(type(args[key]) is str and re.fullmatch(r'[a-f0-9]{64}', args[key]), invalid)
        require(all(args[key] == self.work.grant[key] for key in self.fields['prepare_copy']),
                'scoped-git-pseudonym-identity')
        part = args.get('part', 1)
        if name == 'prepare_copy':
            maximum = len(self.work.parts) if self.work.delivered is not None else 1
            require(1 <= part <= min(maximum, COPY_PART_MAXIMUM),
                    'scoped-git-pseudonym-section')
            return self.work.copy_response(self.session, self.turn, part)
        if name == READ_RESULT:
            latest = self.edited
            if latest is None:
                # Only the common owner-review gate can authorize an initial read.
                # A read of that previous review is not an edit in this turn.
                latest = getattr(self.work, 'previous_result_sha256', None)
                require(latest is not None and latest == self.work.initial,
                        'scoped-git-pseudonym-result-early')
            require(args['sha256'] == latest, 'scoped-git-pseudonym-result-version')
            require(1 <= part <= COPY_PART_MAXIMUM, 'scoped-git-pseudonym-result-check')
            try:
                return self.work.read_result(self.session, self.turn, args['sha256'], latest, part,
                                             read=lambda: self.read_target(self.target_stamp)[0])
            except RecordError as error:
                if error.code != ERROR:
                    raise
                raise RecordError('scoped-git-pseudonym-result-check') from error

        self._authorize_edit()
        raw = self._edit_bytes(args['markdown'])
        prior, _ = self.read_target(self.target_stamp)
        current = _sha(prior)
        require(current == (self.edited or self.work.initial), 'scoped-git-pseudonym-target')
        require(segment or self.edited is None, 'scoped-git-pseudonym-overwrite')
        if 'before_sha256' in args:
            require(args['before_sha256'] == current, 'scoped-git-pseudonym-version')
        if segment:
            from .windows_codex_edit_calls import _anchored_replacement
            from .windows_codex_file_editor import EDIT_ANCHOR_BYTES

            anchor = self._edit_bytes(args['old_text'])
            require(0 < len(anchor) <= EDIT_ANCHOR_BYTES, invalid)
            require(len(anchor) + len(raw) <= PSEUDONYM_EDIT_LIMIT, EDIT_SIZE_ERROR)
            require(b'\0' not in prior and (raw or anchor != prior), _ANCHOR_ERROR)
            try:
                raw = _anchored_replacement(prior, anchor, raw, limit=PSEUDONYM_RESULT_LIMIT,
                                            error=_ANCHOR_ERROR, size_error=RESULT_SIZE_ERROR)
            except RecordError as error:
                if error.code != _ANCHOR_ERROR:
                    raise
                return self._retry_edit(prior, _ANCHOR_ERROR)
        else:
            require(bool(raw), invalid)
            require(len(raw) <= PSEUDONYM_EDIT_LIMIT, EDIT_SIZE_ERROR)
        if not self.work.result_is_safe(raw.decode('utf-8')):
            return self._retry_edit(prior, _SAFETY_ERROR)
        require(raw != prior, 'scoped-git-pseudonym-unchanged')
        self._authorize_edit()
        self.files.replace(self.target, raw, prior, limit=PSEUDONYM_RESULT_LIMIT)
        written, stamp = self.read_target()
        require(written == raw, 'scoped-git-pseudonym-write')
        self.edited, self.target_stamp = _sha(written), stamp
        self.retry_pending = False
        return {'status':'edited', 'copy_id':self.work.grant['copy_id'], 'after_sha256':self.edited}

    def _retry_edit(self, prior, code):
        # Only before a write. Neither the rejected text nor the matching rule
        # may be disclosed. A previous successful edit cannot close this turn.
        self.work.verify_delivery(self.session, self.turn)
        require(self.read_target(self.target_stamp)[0] == prior, 'scoped-git-pseudonym-target')
        require(self.edit_retries < _MAX_EDIT_RETRIES, code)
        self.edit_retries += 1
        self.retry_pending = True
        return {'status': 'denied', 'retries_left': _MAX_EDIT_RETRIES - self.edit_retries + 1,
                'message': 'File unchanged. Retry with pseudonymous text only and, for a replacement, '
                           'one exact unique old_text from the current result.'}

    @staticmethod
    def _edit_bytes(value):
        require(type(value) is str, 'scoped-git-pseudonym-arguments')
        try:
            return value.encode('utf-8')
        except UnicodeEncodeError:
            raise RecordError('scoped-git-pseudonym-arguments') from None

    def _authorize_edit(self):
        if self.retry_pending:
            self.work.verify_delivery(self.session, self.turn)
        try:
            self.work.authorize_edit(self.session, self.turn, self.target)
        except RecordError as error:
            if error.code != ERROR:
                raise
            raise RecordError('scoped-git-pseudonym-delivery') from error

    def response_sent(self,name,value):
        if name=='prepare_copy':
            if value['status']=='ready':
                self.work.delivered_to(self.session,self.turn)
            elif value['status']=='pending_review':
                self.pending_seen=True
