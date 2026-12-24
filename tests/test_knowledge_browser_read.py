"""The portal cancels abandoned browser reads and verifies retained scope."""
from contextlib import closing
from hashlib import sha256
import json
import socket
from threading import Event
from time import sleep
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from colvia.codec import canonical_bytes
from colvia.knowledge import Snapshot, accepted_locator, confirmed_work
import test_knowledge_continue as continuation
from test_knowledge_portable import accept


class BrowserReadTests(unittest.TestCase):
    def setUp(self):
        self.case = continuation.ContinueTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.fixture = self.case.fixture

    def test_left_browser_releases_the_lookup_before_reading_the_remaining_files(self):
        for number in range(90):
            (self.fixture.docs/f"notes-{number:02d}.md").write_text("An ordinary project note.\n")
        client, portal = self.case.open()
        entered, closed = Event(), Event()
        reads = []
        original = Snapshot.file

        def counted(snapshot, key, **read):
            reads.append(key)
            if len(reads)==1:
                entered.set()
                if closed.wait(5):
                    sleep(.04)
            return original(snapshot,key,**read)

        host,port = client.url.hostname,client.url.port
        with patch.object(Snapshot,"file",counted):
            with closing(socket.create_connection((host,port),timeout=5)) as connection:
                query=urlencode({"q":"not present"})
                connection.sendall((f"GET /?{query} HTTP/1.1\r\nHost: {host}:{port}\r\n"
                                    f"Cookie: {client.headers['Cookie']}\r\nX-Colvia-Read: 1\r\n\r\n").encode())
                self.assertTrue(entered.wait(5))
                connection.shutdown(socket.SHUT_RDWR)
                closed.set()
                locked=portal.portal.lookup_lock.acquire(timeout=5)
                self.assertTrue(locked)
                portal.portal.lookup_lock.release()
        self.assertEqual(1,len(reads))
        self.assertEqual(200,client.request("GET","/api/search?q=JadeOrbitMarker")[0])

    def test_protection_stamp_changes_without_reading_document_bodies(self):
        client,_=self.case.open()
        status,_,result=client.request("GET","/search/access",headers={})
        self.assertEqual(403,status)
        with patch.object(Snapshot,"file",side_effect=AssertionError("scope check read a document")):
            status,_,before=client.request("GET","/search/access")
            self.assertEqual(200,status)
            f=self.fixture
            root=f.entry.home.authority(f.binding[0]).root/"pseudonym-work"
            f.entry.home.files.create_directory(root)
            locator=canonical_bytes(str(self.case.doc))
            grant=canonical_bytes({"source_sha256":sha256(self.case.doc.read_bytes()).hexdigest(),
                                   "source_locator_sha256":sha256(locator).hexdigest()})
            ready=root/sha256(grant).hexdigest()
            f.entry.home.files.create_directory(ready)
            f.entry.home.files.create(ready/"grant.json",grant)
            f.entry.home.files.create(ready/"source-locator.json",locator)
            status,_,after=client.request("GET","/search/access")
            self.assertEqual(200,status)
        self.assertNotEqual(json.loads(before)["access"],json.loads(after)["access"])
        self.assertNotIn(str(self.case.doc),after)
        self.assertNotIn("JadeOrbitMarker",after)

    def test_pinned_acceptance_does_not_walk_the_document_folders(self):
        f=self.fixture
        result=accept(f)
        identifier=accepted_locator(confirmed_work(result),"answer.md")
        client,_=self.case.open()
        with patch("colvia.knowledge_folders.folder_files",side_effect=AssertionError("open walked the scope")):
            status,_,body=client.request("GET","/api/source?"+urlencode({"id":identifier}))
        self.assertEqual(200,status)
        accepted=json.loads(body)
        self.assertEqual(result["submission"],accepted["work"]["submission"])
        self.assertIn("reconciliation",accepted["excerpt"])
