"""Narrow HTTPS download port for the pinned verifier; no redirects or retries."""
from contextlib import contextmanager
import time

from ..codec import RecordError, require
from .trust import _url, tuf_import

BUNDLE_MIN_BYTES_PER_SECOND = 64 * 1024
BUNDLE_STARTUP_SECONDS = 30


def https_fetcher(*,metadata_url,target_url,seconds=120,requests=128,bytes_limit=1024**3):
    with tuf_import():
        from tuf.ngclient.fetcher import FetcherInterface
        from tuf.api.exceptions import DownloadError, DownloadHTTPError
    import urllib3
    require(type(seconds) in (int,float) and 0<seconds<=300 and type(requests) is int and 0<requests<=256 and
            type(bytes_limit) is int and 0<bytes_limit<=2*1024**3,'invalid-update-fetch-budget')
    origins=(_url(metadata_url),_url(target_url))

    class Fetcher(FetcherInterface):
        def __init__(self):
            self.deadline = time.monotonic() + seconds
            self.requests = 0
            self.bytes = 0
            self.pool = urllib3.PoolManager(cert_reqs='CERT_REQUIRED', retries=False)

        def close(self):
            self.pool.clear()

        @contextmanager
        def _response(self, url, *, origins, timeout):
            require(any(url.startswith(base) for base in origins) and '?' not in url and '#' not in url and
                    '/..' not in url and '@' not in url, 'update-fetch-origin')
            self.requests += 1
            require(self.requests <= requests, 'update-fetch-request-limit')
            response = self.pool.request('GET', url, redirect=False, retries=False, preload_content=False,
                                         timeout=urllib3.Timeout(connect=timeout, read=timeout))
            try:
                if response.status != 200:
                    raise DownloadHTTPError('Update download unavailable', response.status)
                yield response
            finally:
                response.close()
                response.release_conn()

        def _count(self, chunk):
            self.bytes += len(chunk)
            require(self.bytes <= bytes_limit, 'update-fetch-byte-limit')

        def _fetch(self, url):
            remaining = self.deadline - time.monotonic()
            require(remaining > 0, 'update-fetch-deadline')
            try:
                with self._response(url, origins=origins, timeout=min(5, remaining)) as response:
                    for chunk in response.stream(64 * 1024, decode_content=False):
                        require(time.monotonic() < self.deadline, 'update-fetch-deadline')
                        self._count(chunk)
                        yield chunk
            except urllib3.exceptions.HTTPError as error:
                raise DownloadError('Update metadata unavailable') from error

        def fetch_target(self, url, *, length, cancelled):
            # Trust.stage supplies the target length from verified metadata.
            require(type(length) is int and 0 <= length <= bytes_limit - self.bytes, 'update-fetch-byte-limit')
            started = time.monotonic()
            received = 0
            require(not cancelled(), 'update-cancelled')
            try:
                with self._response(url, origins=origins[1:], timeout=5) as response:
                    require(response.length_remaining in (None, length), 'update-target-limit')
                    while True:
                        require(not cancelled(), 'update-cancelled')
                        # Bytes already received earn time. A late chunk cannot renew an expired budget.
                        deadline = started + BUNDLE_STARTUP_SECONDS + received / BUNDLE_MIN_BYTES_PER_SECOND
                        require(time.monotonic() < deadline, 'update-fetch-deadline')
                        chunk = response.read1(64 * 1024, decode_content=False)
                        require(not cancelled(), 'update-cancelled')
                        require(time.monotonic() < deadline, 'update-fetch-deadline')
                        if not chunk:
                            return
                        self._count(chunk)
                        received += len(chunk)
                        require(received <= length, 'update-target-limit')
                        yield chunk
            except urllib3.exceptions.TimeoutError:
                require(not cancelled(), 'update-cancelled')
                raise RecordError('update-fetch-deadline') from None
            except urllib3.exceptions.HTTPError as error:
                raise DownloadError('Update download unavailable') from error

    return Fetcher()
