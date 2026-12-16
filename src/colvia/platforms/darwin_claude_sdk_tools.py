"""Serve host-owned Claude tools on the launch's own stream-json pipe.

Claude asks the host through control_request rows (subtype mcp_message) for a
server declared as type sdk in the launch MCP config. The host answers on the
same pipe, so no port, token or environment value reaches the agent. Rows the
startup and turn readers see are unchanged; any other control request fails.
"""
from ..codec import canonical_bytes, require
from ..execution.guards import wire_bytes
from .darwin_scoped_git import CLAUDE_SDK_SERVER
from .windows_pseudonym_work import READ_RESULT

PSEUDONYM_READS = frozenset(('prepare_copy', READ_RESULT))
PSEUDONYM_READ_TOOLS = frozenset('mcp__colvia__'+name for name in PSEUDONYM_READS)

_ERROR = 'scoped-git-claude-host-tool-unproven'
_LIMIT = 256


class ClaudeToolChannel:
    """Wrap a RuntimeChannel; handler gives tools() and invoke(name, arguments) -> dict."""

    def __init__(self, channel, handler):
        require(callable(getattr(handler, 'tools', None)) and callable(getattr(handler, 'invoke', None)), _ERROR)
        self.channel, self.handler = channel, handler
        self.lines = channel.lines
        self.control_count = 0
        self.requests = set()

    @property
    def deadline(self):
        return self.channel.deadline

    def record_progress(self):
        self.channel.record_progress()

    def write(self, raw):
        return self.channel.write(raw)

    def close(self):
        self.channel.close()

    def read(self, deadline):
        while True:
            row = self.channel.read(deadline)
            if type(row) is not dict or row.get('type') != 'control_request':
                return row
            request, request_id = row.get('request'), row.get('request_id')
            require(type(request_id) is str and 0 < len(request_id) <= 128 and request_id not in self.requests
                    and type(request) is dict and request.get('subtype') == 'mcp_message'
                    and request.get('server_name') == CLAUDE_SDK_SERVER
                    and type(request.get('message')) is dict, _ERROR)
            self.requests.add(request_id)
            message = request['message']
            params = message.get('params')
            is_read = (message.get('method') == 'tools/call' and type(params) is dict
                       and type(params.get('name')) is str and params['name'] in PSEUDONYM_READS)
            if not is_read:
                self.control_count += 1
                require(self.control_count <= _LIMIT, _ERROR)
            receipt = []
            answer = self._answer(message, receipt)
            frame = {'type': 'control_response', 'response': {
                'subtype': 'success', 'request_id': row['request_id'], 'response': {'mcp_response': answer}}}
            self.channel.write_tool_response(wire_bytes(frame) + b'\n', deadline)
            if receipt:
                self.handler.response_sent(*receipt)
                if receipt[1]['status'] in ('ready', 'edited', 'pending_review', 'section', 'result'):
                    self.record_progress()

    def _answer(self, message, receipt):
        method, ident = message.get('method'), message.get('id')
        require(message.get('jsonrpc') == '2.0' and type(method) is str, _ERROR)
        if ident is None:
            require(method.startswith('notifications/'), _ERROR)
            return {'jsonrpc': '2.0', 'result': {}, 'id': 0}
        if method == 'initialize':
            version = (message.get('params') or {}).get('protocolVersion')
            require(type(version) is str and 0 < len(version) <= 32, _ERROR)
            result = {'protocolVersion': version, 'capabilities': {'tools': {}},
                      'serverInfo': {'name': CLAUDE_SDK_SERVER, 'version': '1'}}
        elif method == 'tools/list':
            result = {'tools': self.handler.tools()}
        elif method == 'tools/call':
            params = message.get('params')
            require(type(params) is dict and type(params.get('name')) is str, _ERROR)
            value = self.handler.invoke(params['name'], params.get('arguments'))
            require(type(value) is dict and type(value.get('status')) is str, _ERROR)
            receipt[:] = [params['name'],value]
            result = {'content': [{'type': 'text', 'text': canonical_bytes(value).decode()}],
                      'isError': value['status'] == 'denied'}
        else:
            return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32601, 'message': 'method not found'}}
        return {'jsonrpc': '2.0', 'id': ident, 'result': result}
