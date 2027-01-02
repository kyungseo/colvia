"""Offline protocol tests using the actual HTTP client and in-memory sockets."""
from contextlib import redirect_stdout
import http.client
import io
import os
import socket
import ssl
import threading
import traceback
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tuf.api.exceptions import DownloadError, DownloadHTTPError

from colvia.codec import RecordError
from colvia.updates.delivery import MAX_RELEASE_BYTES, validate_delivery
from colvia.updates.fetch import https_fetcher

SITE = 'https://release.example.invalid'
CDN = 'https://files.example.invalid'
OTHER = 'https://mirror.example.invalid'
PAGES = 'https://update.example.invalid/'
PATH = '/project/releases/download/v0.7.3/archive-arm64.zip'
TEMPORARY = '/assets/123-abc?expires=20%3A30&sig=synthetic%2Bvalue%3D'


def policy(**changes):
    return dict({'version': 1, 'url': SITE + PATH, 'origins': [SITE, CDN, OTHER]}, **changes)


class DeliveryPolicy(unittest.TestCase):
    def test_closed_extension_and_bounded_origins(self):
        eight = [SITE] + [f'https://s{i}.example.invalid' for i in range(7)]
        for value in (policy(), policy(origins=[SITE]), policy(origins=eight)):
            self.assertIs(value, validate_delivery(value))
        for value in (None, [], {}, policy(extra=None), policy(version=True), policy(version=1.0),
                      policy(version=2), policy(url=None), policy(origins=[CDN]), policy(origins=[]),
                      policy(origins=eight+[CDN]), policy(origins=[SITE, SITE]),
                      policy(origins=(SITE,)), policy(origins=[SITE, {}])):
            with self.subTest(value=value), self.assertRaises(RecordError):
                validate_delivery(value)

    def test_only_canonical_https_dns_origins_without_ports(self):
        for invalid in ('http://files.invalid', 'HTTPS://files.invalid', SITE+'/', SITE+':443',
                        SITE+':0443', SITE+':444', SITE+':', SITE+'#', SITE+'?', SITE+'\t',
                        'https://user:pw@files.invalid', 'https://-host.invalid', 'https://x..invalid',
                        'https://localhost', 'https://test.local', 'https://127.0.0.1',
                        'https://0x7f.1', 'https://[::1]', 'https://test.invalid.',
                        'https://test.invalid\\@other.invalid', 'https://é.invalid',
                        'https://' + 'a'*64 + '.invalid'):
            with self.subTest(invalid=invalid), self.assertRaises(RecordError):
                validate_delivery(policy(origins=[SITE, invalid]))

    def test_no_ephemeral_or_ambiguous_initial_path(self):
        for invalid in ('', '/', '/.zip', '/file', '/file.zip?', '/file.zip?sig=x',
                        '/file.zip#fragment', '/a/../file.zip', '/a/./file.zip', '/a//file.zip',
                        '/%2e%2e/file.zip', '/a\\b.zip', '/a\r\nx.zip', '/a b.zip',
                        '/a.zip\n', '/'+'a'*2048+'.zip', '.other.invalid/a.zip'):
            with self.subTest(invalid=invalid), self.assertRaises(RecordError):
                validate_delivery(policy(url=SITE+invalid))


class ReleaseDownload(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.enterContext(patch.dict(os.environ))
        for key in ('SSL_CERT_FILE', 'SSL_CERT_DIR'):
            os.environ.pop(key, None)
        self.enterContext(patch('colvia.updates.fetch.time', SimpleNamespace(monotonic=lambda: self.now)))
        self.dns = self.enterContext(patch('socket.getaddrinfo'))
        self.address('1.1.1.1')
        self.sent = []
        self.replies = []
        self.socket = self.enterContext(patch('socket.socket', side_effect=self.open_socket))
        self.wrap = self.enterContext(patch.object(ssl.SSLContext, 'wrap_socket',
                                                   autospec=True, side_effect=self.wrap_socket))
        self.pool = self.enterContext(patch('urllib3.PoolManager')).return_value

    def address(self, ip, port=443):
        v6 = ':' in ip
        self.peer = (ip, port, 0, 0) if v6 else (ip, port)
        self.dns.return_value = [(socket.AF_INET6 if v6 else socket.AF_INET, socket.SOCK_STREAM,
                                  socket.IPPROTO_TCP, '', self.peer)]

    def open_socket(self, *args):
        sock = Mock()
        sock.getpeername.return_value = self.peer
        sock.getsockname.return_value = ("192.168.1.8", 51000)
        self.sent.append(sock)
        return sock

    def wrap_socket(self, context, sock, *, server_hostname):
        self.assertTrue(context.check_hostname)
        self.assertEqual(ssl.CERT_REQUIRED, context.verify_mode)
        self.assertIsNone(getattr(context, "keylog_filename", None))
        sock.makefile.return_value = self.replies.pop(0)
        return sock

    def response(self, body=b'zip', status=200, headers=''):
        stream = io.BytesIO(f'HTTP/1.1 {status} -\r\n{headers}\r\n'.encode('ascii') + body)
        self.replies.append(stream)
        return stream

    def redirect(self, url, status=302):
        self.response(b'', status, f'Location: {url}\r\nSet-Cookie: ignored=1\r\n')

    def port(self, **limits):
        port = https_fetcher(metadata_url=PAGES+'metadata/', target_url=PAGES+'targets/', **limits)
        self.addCleanup(port.close)
        return port

    def download(self, *, port=None, length=3, cancelled=lambda: False, delivery=None):
        return b''.join((port or self.port()).fetch_release(
            delivery or policy(), length=length, cancelled=cancelled))

    def test_private_query_only_on_last_signed_hop_and_no_ambient_headers(self):
        os.environ.update(HTTPS_PROXY='https://proxy.invalid', NETRC='unused', SSLKEYLOGFILE='unused')
        self.redirect(SITE+'/move', 301)
        self.redirect(OTHER+'/file', 307)
        self.redirect(CDN+TEMPORARY, 302)
        self.response(headers='Content-Length: 3\r\n')
        port = self.port()
        with redirect_stdout(io.StringIO()) as output, patch.object(http.client.HTTPConnection, 'debuglevel', 1):
            self.assertEqual(b'zip', self.download(port=port))
        self.assertEqual('', output.getvalue())
        self.assertEqual((4, 0, 3), (port.requests, port.bytes, port.release_bytes))
        expected = [(SITE, PATH), (SITE, '/move'), (OTHER, '/file'), (CDN, TEMPORARY)]
        self.assertEqual(4, self.dns.call_count)
        for i, (origin, target) in enumerate(expected):
            name = origin[8:]
            sock = self.sent[i]
            self.assertEqual((name + '.', 443), self.dns.call_args_list[i].args)
            sock.connect.assert_called_once_with(self.peer)
            self.assertEqual(name, self.wrap.call_args_list[i].kwargs['server_hostname'])
            sock.sendall.assert_called_once_with(
                (f'GET {target} HTTP/1.1\r\nHost: {name}\r\n'
                 'Accept-Encoding: identity\r\nConnection: close\r\n\r\n').encode('ascii'))
            sock.close.assert_called_once()
        self.pool.request.assert_not_called()

    def test_private_routes_and_default_tls_trust_with_certificate_environment(self):
        for ip in ('10.0.0.1', '172.16.0.1', '192.168.1.2', '100.64.0.1', '198.18.0.1',
                   'fd00::1', '64:ff9b::101:101', '64:ff9b::a00:1'):
            with self.subTest(ip=ip), patch.dict(os.environ, SSL_CERT_FILE='unused', SSL_CERT_DIR='unused'):
                self.address(ip)
                self.response()
                with patch.object(ssl.SSLContext, 'load_default_certs', autospec=True) as trust:
                    self.assertEqual(b'zip', self.download())
                    trust.assert_called_once()
                self.assertEqual(SITE[8:], self.wrap.call_args.kwargs['server_hostname'])
                self.sent[-1].connect.assert_called_once_with(self.peer)

    def test_invalid_certificate_stops_before_request_on_internal_address(self):
        self.routes('10.0.0.1', '1.1.1.1')
        self.peer = ('10.0.0.1', 443)
        self.wrap.side_effect = ssl.SSLCertVerificationError('untrusted')
        with patch.dict(os.environ, SSL_CERT_FILE='unused'), self.assertRaises(DownloadError):
            self.download()
        self.assertEqual(1, len(self.sent))
        self.sent[0].sendall.assert_not_called()
        self.sent[0].close.assert_called_once()

    def test_connection_back_to_own_interface_stops_before_tls(self):
        self.address('192.168.1.2')
        sock = self.open_socket()
        sock.getsockname.return_value = ('192.168.1.2', 51000)
        self.socket.side_effect = [sock]
        with self.assertRaisesRegex(RecordError, 'update-fetch-origin'):
            self.download()
        sock.close.assert_called_once()
        self.wrap.assert_not_called()

    def test_reject_unauthorized_redirect_before_second_connection(self):
        for url in ('/file', '//files.example.invalid/file', 'http://files.example.invalid/file',
                    'https://unsigned.example.invalid/file', 'https://user@files.example.invalid/file',
                    CDN+':443/file', CDN+'/a#x', CDN+'/../x', CDN+'/x?', CDN+'/a?sig=%xy',
                    SITE+TEMPORARY, CDN+'/a?sig=x\r\nLocation: '+OTHER+'/next'):
            with self.subTest(url=url):
                start = len(self.sent)
                self.redirect(url)
                with self.assertRaises(RecordError):
                    self.download()
                self.assertEqual(start + 1, len(self.sent))
        self.response(status=302)
        with self.assertRaises(RecordError):
            self.download()

    def test_never_replay_a_query_or_redirect_back_to_initial_with_query(self):
        for first, second in ((CDN+TEMPORARY, OTHER+'/new'), (CDN+'/path', SITE+TEMPORARY),
                              (CDN+'/path', CDN+TEMPORARY)):
            self.redirect(first)
            self.redirect(second)
            port = self.port()
            with self.assertRaises(RecordError):
                self.download(port=port)
            self.assertEqual(2, port.requests)

    def test_no_retry_or_pages_fallback_and_all_hops_spend_request_budget(self):
        for _ in range(4):
            self.redirect(CDN+'/loop', 308)
        with self.assertRaisesRegex(RecordError, 'update-fetch-redirect'):
            self.download()
        self.assertEqual(4, len(self.sent))
        self.response(status=403)
        with self.assertRaises(DownloadHTTPError):
            self.download()
        self.pool.request.assert_not_called()
        port = self.port(requests=2)
        self.pool.request.return_value.stream.return_value = [b'x']
        self.pool.request.return_value.status = 200
        self.assertEqual([b'x'], list(port.fetch(PAGES+'metadata/timestamp.json')))
        self.redirect(CDN+'/move', 303)
        with self.assertRaisesRegex(RecordError, 'update-fetch-request-limit'):
            self.download(port=port)
        self.assertEqual(6, len(self.sent))
        self.assertEqual(1, self.pool.request.call_count)

    def test_exact_length_raw_transfer_and_bounded_headers(self):
        for body, headers in ((b'zi', ''), (b'zip+', ''), (b'zi', 'Content-Length: 3\r\n'),
                              (b'zip', 'Content-Length: 4\r\n'), (b'zip', 'Content-Encoding: gzip\r\n'),
                              (b'zip', 'Content-Length: 3\r\nContent-Length: 3\r\n'),
                              (b'zip', 'Content-Length: 3\r\nTransfer-Encoding: chunked\r\n'),
                              (b'zip', 'Transfer-Encoding: gzip\r\n')):
            with self.subTest(body=body, headers=headers):
                stream = self.response(body, headers=headers)
                with self.assertRaisesRegex(RecordError, 'update-target-limit'):
                    self.download()
                self.assertTrue(stream.closed)
        self.response(b'3\r\nzip\r\n0\r\n\r\n', headers='Transfer-Encoding: chunked\r\n')
        self.assertEqual(b'zip', self.download())

    def test_streams_more_than_one_gib_without_assembling_a_body_in_memory(self):
        # Reuse a single immutable block as the response body. Exercise the
        # normal HTTP parser and stream counters without a large disk fixture.
        length = 2**30 + 17

        class SparseBody(io.BytesIO):
            block = bytes(65536)
            left = length

            def read1(self, size=-1):
                if size <= 0 or size > len(self.block):
                    raise AssertionError('unbounded read')
                n = min(size, self.left)
                self.left -= n
                return self.block[:n]

        stream = SparseBody(f'HTTP/1.1 200 OK\r\nContent-Length: {length}\r\n\r\n'.encode('ascii'))
        self.replies.append(stream)
        port = self.port()
        reads = 0
        total = 0
        for block in port.fetch_release(policy(), length=length, cancelled=lambda: False):
            reads += 1
            total += len(block)
        self.assertEqual((reads, total, stream.left), (16385, length, 0))
        self.assertEqual((port.bytes, port.release_bytes), (0, length))
        self.assertTrue(stream.closed)

    def test_release_budget_is_separate_cumulative_and_preflighted(self):
        port = self.port(bytes_limit=1)
        self.assertEqual(2**31-1, MAX_RELEASE_BYTES)
        for length in (True, 0, -1, 1.5, MAX_RELEASE_BYTES+1):
            with self.assertRaisesRegex(RecordError, 'update-fetch-byte-limit'):
                self.download(port=port, length=length)
        self.dns.assert_not_called()
        port.bytes = 1
        port.release_bytes = MAX_RELEASE_BYTES - 3
        self.response()
        self.assertEqual(b'zip', self.download(port=port))
        with self.assertRaisesRegex(RecordError, 'update-fetch-byte-limit'):
            self.download(port=port, length=1)
        self.assertEqual(1, len(self.sent))

    def test_interleaved_downloads_cannot_exceed_the_cumulative_limit(self):
        port = self.port()
        port.release_bytes = MAX_RELEASE_BYTES - 65539
        self.response(bytes(65537))
        self.response()
        with self.assertRaisesRegex(RecordError, 'update-fetch-byte-limit'):
            first = port.fetch_release(policy(), length=65537, cancelled=lambda: False)
            self.assertEqual(65536, len(next(first)))
            self.assertEqual(b'zip', self.download(port=port))
            next(first)
        self.assertTrue(self.sent[0].makefile.return_value.closed)

    def test_cancellation_midstream_and_generator_close_release_the_connection(self):
        with self.assertRaisesRegex(RecordError, 'update-cancelled'):
            self.download(cancelled=lambda: True)
        self.dns.assert_not_called()
        for mode in ('close', 'cancel', 'expire'):
            stream = self.response(bytes(65537))
            stop = False
            chunks = self.port().fetch_release(policy(), length=65537, cancelled=lambda: stop)
            self.assertEqual(65536, len(next(chunks)))
            if mode == 'close':
                chunks.close()
            else:
                stop = mode == 'cancel'
                self.now += 31
                with self.assertRaisesRegex(RecordError, 'update-cancelled' if stop else 'update-fetch-deadline'):
                    next(chunks)
            self.assertTrue(stream.closed)
            self.sent[-1].close.assert_called_once()

    def test_stop_after_resolving_or_receiving_late_bytes(self):
        with self.assertRaisesRegex(RecordError, 'update-cancelled'):
            self.download(cancelled=lambda: self.dns.called)
        self.socket.assert_not_called()
        stream = self.response()

        def read(amount):
            self.now += 30
            return b'zip'
        stream.read1 = read
        with self.assertRaisesRegex(RecordError, 'update-fetch-deadline'):
            self.download()
        self.assertTrue(stream.closed)

    def test_redirects_share_one_startup_budget(self):
        def slow_dns(*args, **kwargs):
            self.now += 16
            return self.dns.return_value
        self.dns.side_effect = slow_dns
        self.redirect(CDN+'/next')
        with self.assertRaisesRegex(RecordError, 'update-fetch-deadline'):
            self.download()
        self.assertEqual(1, len(self.sent))

    def test_stalled_dns_does_not_hold_the_caller_or_accumulate_lookups(self):
        for code in ('update-cancelled', 'update-fetch-deadline'):
            with self.subTest(code=code):
                entered, release = threading.Event(), threading.Event()
                workers = []

                def stalled(*args, **kwargs):
                    workers.append(threading.current_thread())
                    if code == 'update-fetch-deadline':
                        self.now += 30
                    entered.set()
                    release.wait(3)  # Bound a regression to synchronous resolution.
                    return self.dns.return_value

                def advance_clock():
                    self.now += 10
                    return False

                self.dns.side_effect = stalled
                try:
                    with self.assertRaisesRegex(RecordError, code):
                        self.download(cancelled=lambda: code == 'update-cancelled' and entered.is_set())
                    self.assertTrue(entered.is_set())
                    self.assertTrue(workers[0].daemon and workers[0].is_alive())
                    # Another transfer must expire without starting another lookup.
                    with self.assertRaisesRegex(RecordError, 'update-fetch-deadline'):
                        self.download(cancelled=advance_clock)
                    self.assertEqual(1, len(workers))
                finally:
                    release.set()
                    for worker in workers:
                        if worker is not threading.current_thread():
                            worker.join(1)
                self.assertFalse(workers[0].is_alive())
                self.socket.assert_not_called()
                self.wrap.assert_not_called()
                self.pool.request.assert_not_called()
        self.dns.side_effect = None
        self.response()
        self.assertEqual(b'zip', self.download())

    def test_interrupted_start_never_authorizes_a_late_worker(self):
        original_start = threading.Thread.start
        workers = []

        def interrupt(worker):
            original_start(worker)
            workers.append(worker)
            raise KeyboardInterrupt

        with patch.object(threading.Thread, 'start', interrupt), self.assertRaises(KeyboardInterrupt):
            self.download()
        workers[0].join(1)
        self.assertFalse(workers[0].is_alive())
        self.dns.assert_not_called()
        self.socket.assert_not_called()
        self.response()
        self.assertEqual(b'zip', self.download())

    def test_resolver_and_thread_start_errors_fail_before_connection(self):
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('unavailable')):
            with self.assertRaises(DownloadError):
                self.download()
        self.dns.assert_not_called()
        for failure, reason in ((socket.gaierror('unavailable'), DownloadError), (TimeoutError(), RecordError)):
            self.dns.side_effect = failure
            with self.assertRaises(reason):
                self.download()
        self.socket.assert_not_called()
        self.wrap.assert_not_called()
        self.pool.request.assert_not_called()

    def routes(self, *ips):
        answers = []
        for ip in ips:
            self.address(ip)
            answers.extend(self.dns.return_value)
        self.dns.return_value = answers

    def test_unreachable_first_address_uses_same_lookup_and_one_request(self):
        v4, v6 = '1.1.1.1', '2606:4700:4700::1111'
        for first, last in ((v6, v4), (v4, v6), (v4, '1.0.0.1')):
            with self.subTest(first=first, last=last):
                self.routes(first, last)
                self.response()
                self.dns.reset_mock()
                self.wrap.reset_mock()
                blocked, ready = self.open_socket(), self.open_socket()
                blocked.connect.side_effect = OSError('unreachable')
                self.socket.side_effect = [blocked, ready]
                self.assertEqual(b'zip', self.download(port=self.port(requests=1)))
                self.dns.assert_called_once()
                self.assertEqual(first, blocked.connect.call_args.args[0][0])
                blocked.close.assert_called_once()
                blocked.sendall.assert_not_called()
                ready.connect.assert_called_once_with(self.peer)
                ready.sendall.assert_called_once()
                self.wrap.assert_called_once()
                self.assertEqual(SITE[8:], self.wrap.call_args.kwargs['server_hostname'])

    def test_unsupported_family_and_timeout_share_remaining_time(self):
        self.routes('2606:4700:4700::1111', '1.0.0.1', '1.1.1.1')
        self.response()
        slow, ready = self.open_socket(), self.open_socket()

        def stall(endpoint):
            self.now += 5
            raise TimeoutError()

        slow.connect.side_effect = stall
        self.socket.side_effect = [OSError('unsupported family'), slow, ready]
        self.dns.side_effect = self.slow_lookup
        self.assertEqual(b'zip', self.download())
        slow.close.assert_called_once()
        slow.settimeout.assert_called_once_with(5)
        ready.settimeout.assert_called_once_with(1)

    def slow_lookup(self, *args, **kwargs):
        self.now += 24
        return self.dns.return_value

    def test_no_connect_after_cancel_or_deadline_and_no_retry_after_exhaustion(self):
        for code in ('update-cancelled', 'update-fetch-deadline', None):
            with self.subTest(code=code):
                self.now = 0
                self.routes('1.0.0.1', '1.1.1.1')
                first, second = self.open_socket(), self.open_socket()

                def fail(endpoint):
                    self.now += 30 if code == 'update-fetch-deadline' else 1
                    raise OSError('no route')

                first.connect.side_effect = fail
                second.connect.side_effect = OSError('no route')
                self.socket.side_effect = [first, second]
                with self.assertRaisesRegex(RecordError if code else DownloadError, code or 'unavailable'):
                    self.download(cancelled=lambda: code == 'update-cancelled' and self.now > 0)
                first.close.assert_called_once()
                self.assertEqual(int(not code), second.connect.call_count)
                self.assertEqual(int(not code), second.close.call_count)
                self.wrap.assert_not_called()

    def test_mixed_loopback_answer_never_opens_a_socket(self):
        for addresses in (('1.1.1.1', '::1'), ('127.0.0.1', '1.1.1.1')):
            self.routes(*addresses)
            with self.assertRaisesRegex(RecordError, 'update-fetch-origin'):
                self.download()
        self.socket.assert_not_called()

    def test_no_new_address_on_peer_mismatch_or_tls_or_request_failure(self):
        for stage in ('peer', 'tls', 'send'):
            with self.subTest(stage=stage):
                self.routes('1.0.0.1', '1.1.1.1')
                first = self.open_socket()
                self.socket.side_effect = [first]
                if stage != 'peer':
                    first.getpeername.return_value = ('1.0.0.1', 443)
                if stage == 'tls':
                    self.wrap.side_effect = ssl.SSLCertVerificationError('untrusted')
                if stage == 'send':
                    self.wrap.side_effect = self.wrap_socket
                    first.sendall.side_effect = OSError('send failed')
                    self.response()
                with self.assertRaises(RecordError if stage == 'peer' else DownloadError):
                    self.download()
                self.assertEqual(int(stage == 'send'), first.sendall.call_count)
                first.close.assert_called_once()

    def test_no_connection_to_special_addresses_or_changed_peer(self):
        for ip in ('127.0.0.1', '0.0.0.0', '169.254.1.2', '224.0.0.1', '::1', '::',
                   '::ffff:10.1.2.3', 'fe80::1', 'ff02::2', '64:ff9b::7f00:1', '64:ff9b::a9fe:102'):
            with self.subTest(ip=ip):
                self.address(ip)
                with self.assertRaisesRegex(RecordError, 'update-fetch-origin'):
                    self.download()
        self.socket.assert_not_called()
        self.address('1.1.1.1')
        self.peer = ('127.0.0.1', 443)
        with self.assertRaisesRegex(RecordError, 'update-fetch-origin'):
            self.download()
        self.sent[0].close.assert_called_once()
        self.wrap.assert_not_called()

    def test_signed_query_does_not_escape_on_protocol_or_timeout_failure(self):
        for failure, reason in ((TimeoutError(TEMPORARY), RecordError),
                                (http.client.BadStatusLine(TEMPORARY), DownloadError),
                                (ssl.SSLError(TEMPORARY), DownloadError)):
            self.redirect(CDN+TEMPORARY)
            self.response().readline = Mock(side_effect=failure)
            with self.assertRaises(reason) as outcome:
                self.download()
            error = outcome.exception
            self.assertIsNone(error.__context__)
            self.assertNotIn('synthetic', ''.join(traceback.format_exception(error)))
