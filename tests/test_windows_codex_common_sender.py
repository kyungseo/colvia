import json
from time import monotonic
from types import SimpleNamespace as NS
from unittest import TestCase, main

from colvia.codec import RecordError
from colvia.platforms.windows_codex_startup_channel import StartupChannel

class Sender(TestCase):
    def test_bounded_reply_request_and_notification(self):
        sent=[]
        def pipe(_h,data):
            count=min(len(data),5)
            sent.append(data[:count])
            return count
        channel=StartupChannel(NS(write_pipe=pipe),None,None,None,None,monotonic()+1)
        frames=[
            {"jsonrpc":"2.0","method":"initialized","params":{}},
            {"jsonrpc":"2.0","id":1,"method":"turn/start","params":{}},
            {"jsonrpc":"2.0","id":2,"result":{"success":True}},
            {"jsonrpc":"2.0","id":"callback-03","result":{"success":True}},
        ]
        for frame in frames:
            channel._send(frame)
        self.assertEqual([json.loads(s) for s in b"".join(sent).splitlines()],frames)
        sent.clear()
        for invalid in (
              {"jsonrpc":"2.0","id":True,"result":{}},
              {"jsonrpc":"2.0","id":"x"*129,"result":{}},
              {"jsonrpc":"2.0","id":3,"result":{"data":"x"*17000}},
              {"jsonrpc":"2.0","id":3,"result":{},"method":"turn/start"},
              {"jsonrpc":"2.0","id":3,"result":[]},
              {"jsonrpc":"2.0","id":3,"error":{}},
              {"jsonrpc":"2.0","id":3,"params":{}},
              {"jsonrpc":"2.0","id":3,"result":{},"extra":None}):
            with self.subTest(frame_keys=sorted(invalid)):
                with self.assertRaises(RecordError):
                    channel._send(invalid)
        self.assertFalse(sent)

    def test_rejects_history_search_and_unknown_methods_before_sending(self):
        sent = []
        channel = StartupChannel(NS(write_pipe=lambda *args: sent.append(args)),
                                 None, None, None, None, monotonic()+1)
        for method in ('thread/search', 'thread/search/stream', 'thread/search/future', 'unexpected/method'):
            for request_id in ({}, {'id':1}):
                with self.subTest(method=method, request=bool(request_id)):
                    with self.assertRaises(RecordError):
                        channel._send({'jsonrpc':'2.0','method':method,'params':{},**request_id})
                    self.assertIsNone(channel.writer)
        for frame in ({'jsonrpc':'2.0','method':'turn/start','params':{}},
                      {'jsonrpc':'2.0','method':'initialized','id':1,'params':{}}):
            with self.assertRaises(RecordError):
                channel._send(frame)
        self.assertFalse(sent)

if __name__=="__main__":
    main(verbosity=2)
