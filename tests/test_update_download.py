"""Target progress limits, cancellation and the existing authenticated staging boundary."""
from contextlib import closing
from dataclasses import replace
import io
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import urllib3
from tuf.api.exceptions import DownloadHTTPError, LengthOrHashMismatchError, RepositoryError

from colvia.codec import RecordError
from colvia.updates.bootstrap import BootstrapBundle, render
from colvia.updates.fetch import https_fetcher
from colvia.updates.release import ReleaseUpdate
from colvia.work import work_key

import test_foundation_release_cleanup as releases
import test_foundation_trust as signatures


class TargetTransport(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.pool = Mock()
        self.enterContext(patch('colvia.updates.fetch.time', SimpleNamespace(monotonic=lambda: self.now)))
        self.enterContext(patch('urllib3.PoolManager', return_value=self.pool))

    def fetcher(self, **limits):
        port = https_fetcher(metadata_url=signatures.META, target_url=signatures.TARGET, **limits)
        self.addCleanup(port.close)
        return port

    def response(self, read, *, length=None, status=200):
        response = Mock(status=status, length_remaining=length)
        response.read1.side_effect = read
        self.pool.request.return_value = response
        return response

    def target(self, port, length, cancelled=lambda: False):
        return port.fetch_target(signatures.TARGET + 'release.zip', length=length, cancelled=cancelled)

    def test_normal_5_mbps_for_all_r75_sizes_after_metadata_time(self):
        for size in (88_303_918, 71_302_076, 70_575_020):
            with self.subTest(size=size):
                port = self.fetcher()
                self.now += 115  # The metadata budget must not be deducted from the payload.
                start = self.now
                remaining = size
                block = bytes(64 * 1024)

                def read(amount, *, decode_content):
                    nonlocal remaining
                    self.assertFalse(decode_content)
                    count = min(amount, remaining)
                    self.now += count / 625_000
                    remaining -= count
                    return block[:count]

                response = self.response(read, length=size)
                self.assertEqual(size, sum(map(len, self.target(port, size))))
                self.assertAlmostEqual(size / 625_000, self.now - start)
                response.close.assert_called_once()
                response.release_conn.assert_called_once()
                options = self.pool.request.call_args.kwargs
                self.assertFalse(options['redirect'] or options['retries'] or options['preload_content'])
                self.assertEqual(5, options['timeout'].connect_timeout)
                self.assertEqual(5, options['timeout'].read_timeout)
                with self.assertRaisesRegex(RecordError, 'update-fetch-deadline'):
                    list(port.fetch(signatures.META + 'timestamp.json'))

    def test_stall_slow_trickle_and_cancel_close_response(self):
        for mode, reason in (('stall', 'update-fetch-deadline'), ('trickle', 'update-fetch-deadline'),
                             ('cancel', 'update-cancelled')):
            with self.subTest(mode=mode):
                port = self.fetcher()
                cancelled = False

                def read(*args, **kwargs):
                    nonlocal cancelled
                    if mode == 'trickle':
                        self.now += 2
                        return b'1'
                    self.now += 5
                    cancelled = mode == 'cancel'
                    raise urllib3.exceptions.ReadTimeoutError(None, None, 'stopped')

                response = self.response(read)
                with self.assertRaisesRegex(RecordError, reason):
                    list(self.target(port, 88_303_918, lambda: cancelled))
                response.close.assert_called_once()
                response.release_conn.assert_called_once()

    def test_header_body_limits_connection_and_redirect_without_an_automatic_retry(self):
        port = self.fetcher(requests=4, bytes_limit=16)
        wrong = self.response([], length=10)
        with self.assertRaisesRegex(RecordError, 'update-target-limit'):
            list(self.target(port, 8))
        wrong.read1.assert_not_called()
        oversized = self.response([b'abc', b'def'])
        with self.assertRaisesRegex(RecordError, 'update-target-limit'):
            self.assertEqual(b'abc', next(download := self.target(port, 5)))
            next(download)
        oversized.close.assert_called_once()
        redirected = self.response([], status=302)
        with self.assertRaises(DownloadHTTPError):
            list(self.target(port, 8))
        redirected.read1.assert_not_called()
        self.pool.request.side_effect = urllib3.exceptions.ConnectTimeoutError()
        with self.assertRaisesRegex(RecordError, 'update-fetch-deadline'):
            list(self.target(port, 8))
        with self.assertRaisesRegex(RecordError, 'update-fetch-request-limit'):
            list(self.target(port, 8))
        with self.assertRaisesRegex(RecordError, 'update-fetch-byte-limit'):
            list(self.target(port, 11))
        self.assertEqual(4, self.pool.request.call_count)

    def test_exact_signed_target_and_metadata_remain_verified(self):
        case = signatures.TrustTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        port = self.fetcher()
        trust = case.initialize()
        trust.fetcher = port
        received = []

        def request(method, url, **kwargs):
            if url.startswith(signatures.META):
                try:
                    raw = b''.join(case.fetch.fetch(url))
                except DownloadHTTPError:
                    return Mock(status=404)
                return Mock(status=200, stream=Mock(return_value=iter([raw])))
            self.assertTrue(url.startswith(signatures.TARGET))
            raw = b''.join(case.fetch.fetch(url))
            # Keep the signed length when altering content. Hash must still reject it.
            if interrupt:
                read = Mock(side_effect=KeyboardInterrupt)
                return Mock(status=200, length_remaining=len(raw), read1=read)
            body = io.BytesIO(bytes([raw[0] ^ 1]) + raw[1:] if corrupt else raw)
            received.append(raw)
            return urllib3.HTTPResponse(body=body, headers={'Content-Length': str(len(raw))},
                                        status=200, preload_content=False)

        self.pool.request.side_effect = request
        interrupt = True
        with self.assertRaisesRegex(RecordError, 'update-cancelled'):
            trust.stage('file1.txt', destination=case.base / 'interrupted.zip')
        interrupt = False
        corrupt = True
        with self.assertRaises(LengthOrHashMismatchError):
            trust.stage('file1.txt', destination=case.base / 'bad.zip')
        corrupt = False
        info = trust.stage('file1.txt', destination=case.base / 'good.zip')
        self.assertEqual(received[-1], Path(info['staged']).read_bytes())
        trust.activation_check(info)
        case.fetch.bad_timestamp = True
        with self.assertRaises(RepositoryError):
            trust.stage('file1.txt', destination=case.base / 'bad-metadata.zip')
        self.assertEqual(2, len(received))


class DownloadStagingIntegration(unittest.TestCase):
    def test_cancel_stop_and_retry_preserve_selected_recovery_and_work(self):
        case = releases.ReleaseCleanupTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        home = case.home
        fixture = case.fixture
        target = fixture.config['target']
        selection = home.slots.selection()[0]
        staged = case.download(4)
        for name, midstream in (('stalled', RecordError('update-fetch-deadline')),
                                ('cancelled', RecordError('update-cancelled'))):
            with self.subTest(name=name):

                def interrupt(_target, *, destination, cancelled, already_present, staging):
                    description = staged.inspect(_target)
                    self.assertFalse(already_present(description))
                    with home.files.create_stream(destination) as stream:
                        staging.download_created(description, stream)
                        stream.write(b'partial')
                        raise midstream

                with patch.object(staged, 'stage', side_effect=interrupt), self.assertRaisesRegex(RecordError, midstream.code):
                    ReleaseUpdate(home, staged, channel='preview').prepare(operation=name, target=target)
                self.assertNotIn('release.zip', {p.name for p in (home.root/'operations'/name).iterdir()})
                self.assertEqual(selection, home.slots.selection()[0])
        self.assertEqual('updated', case.manager(staged, 'update', '--operation', 'retry-download')['state'])
        self.assertEqual('third', home.slots.selection()[1]['recovery']['slot'])
        with closing(home.store(fixture.authority.project, readonly=True)) as store:
            self.assertEqual(fixture.work_before, store.head(work_key('report')))
            self.assertEqual(fixture.root_before, store.root().ref)
        self.assertFalse(list(home.root.glob('operations/*/release.zip')))


class DirectBootstrapContracts(unittest.TestCase):
    def test_three_rendered_paths_use_pinned_size_and_bounded_requests(self):
        bundle = BootstrapBundle(71_302_076, 'a' * 64, 'b' * 64, 'macos', 'arm64',
                                 'bin/python', 'bin/manage', 200_000_000)
        url = 'https://download.example.invalid/colvia/release.zip'
        mac = render(bundle, url)
        subprocess.run(['/bin/sh', '-n'], input=mac, text=True, check=True, timeout=5)
        self.assertIn('--speed-limit 65536 --speed-time 15', mac)
        self.assertIn('--max-time 1118 --max-redirs 0 --max-filesize 71302076', mac)
        self.assertIn('ulimit -f 69631 || exit 23', mac)
        self.assertIn('trap - 0 HUP INT TERM\n# The build-time verifier', mac)
        for arch, size in (('arm64', 70_575_020), ('x64', 88_303_918)):
            script = render(replace(bundle, length=size, os_name='windows', architecture=arch), url)
            self.assertIn(f'$bootstrapBytes = [int64]{size}', script)
            self.assertIn(f"Receive-ColviaBundle '{url}' $ownedZip $bootstrapBytes", script)
            self.assertIn('$request.ReadWriteTimeout = 15000', script)
            self.assertIn('$request.Timeout = 10000', script)
            self.assertIn('$deadline = 30 + $received / 65536', script)
            self.assertIn('[IO.File]::WriteAllText($downloadReceipt, (Get-ColviaStageFileId $ownedZip))', script)
            self.assertIn('Test-ColviaPreparationZip $archiveLease', script)
            self.assertNotIn('-TimeoutSec 120', script)
