"""Pinned direct HTTPS for metadata and Pages. Separate signed release route."""
from contextlib import closing, contextmanager
import http.client
import ipaddress
import socket
import ssl
import threading
import time

from ..codec import RecordError, require
from .delivery import MAX_REDIRECTS, MAX_RELEASE_BYTES, release_request, validate_delivery
from .trust import _url, tuf_import

BUNDLE_MIN_BYTES_PER_SECOND = 64 * 1024
BUNDLE_STARTUP_SECONDS = 30
_DNS_SLOT = threading.Lock()
_DNS_POLL_SECONDS = 0.05


def _resolve_release(host, port, check):
    # The system resolver has no portable timeout. Only DNS runs off-thread.
    # A late answer cannot open a socket or continue a cancelled transfer.
    result = None
    started = threading.Event()
    submitted = False

    def resolve():
        nonlocal result
        # An interrupt can leave a live worker even when start() raised.
        # Only a submitted lookup owns the slot and may call the resolver.
        started.wait()
        if not submitted:
            return
        try:
            result = socket.getaddrinfo(host + '.', port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        except (OSError, ValueError) as error:
            result = error
        finally:
            _DNS_SLOT.release()

    worker = threading.Thread(target=resolve, daemon=True)
    # Keep the slot until the OS returns. Subsequent callers wait within
    # their own budget without starting more blocked resolver threads.
    while not _DNS_SLOT.acquire(timeout=_DNS_POLL_SECONDS):
        check()
    try:
        check()
        worker.start()
        submitted = True
    except RuntimeError:
        raise OSError('DNS worker unavailable') from None
    finally:
        if not submitted:
            _DNS_SLOT.release()
        started.set()
    while True:
        worker.join(_DNS_POLL_SECONDS)
        check()
        if not worker.is_alive():
            break
    if isinstance(result, Exception):
        raise result
    return result


_INTRANET_V4 = tuple(map(ipaddress.ip_network, (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10', '198.18.0.0/15')))
_UNIQUE_LOCAL = ipaddress.ip_network('fc00::/7')
_NAT64 = ipaddress.ip_network('64:ff9b::/96')


def _routable(ip):
    # Split DNS and VPNs can route signed hostnames through a private address.
    # Check embedded IPv4 destinations before admitting the NAT64 prefix.
    if ip.version == 6:
        if ip.scope_id or ip.ipv4_mapped or ip.sixtofour or ip.is_site_local:
            return False
        if ip in _NAT64:
            return _routable(ipaddress.IPv4Address(ip.packed[-4:]))
        if ip in _UNIQUE_LOCAL:
            return True
    elif any(ip in network for network in _INTRANET_V4):
        return True
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _release_address(answer, port):
    family, kind, protocol, _, endpoint = answer
    ip = ipaddress.ip_address(endpoint[0])
    require((family, ip.version) in ((socket.AF_INET, 4), (socket.AF_INET6, 6)) and
            kind == socket.SOCK_STREAM and protocol in (0, socket.IPPROTO_TCP) and
            endpoint[1] == port and (ip.version == 4 or not endpoint[3]) and
            _routable(ip), 'update-fetch-origin')
    return ip


def _release_socket(address, timeout, check):
    host, port = address
    require(port == 443, 'update-fetch-origin')
    # Validate the entire answer before connecting. Never resolve again for
    # this hop. HTTPSConnection still verifies the original DNS name.
    answers = _resolve_release(host, port, check)
    require(answers, 'update-fetch-origin')
    addresses = [_release_address(answer, port) for answer in answers]
    for index, (family, kind, protocol, _, endpoint) in enumerate(answers):
        remaining = check()
        sock = None
        try:
            sock = socket.socket(family, kind, protocol)
            sock.settimeout(min(timeout, remaining))
            sock.connect(endpoint)
        except OSError:
            if sock is not None:
                sock.close()
            if index + 1 == len(answers):
                raise
            continue
        except BaseException:
            if sock is not None:
                sock.close()
            raise
        # A connected peer is final, including any identity, TLS or HTTP failure.
        try:
            peer = sock.getpeername()
            local_ip = ipaddress.ip_address(sock.getsockname()[0])
            require(ipaddress.ip_address(peer[0]) == addresses[index] != local_ip and peer[1] == port,
                    'update-fetch-origin')
            check()
            return sock
        except BaseException:
            sock.close()
            raise


@contextmanager
def _release_response(origin, target, check):
    # Check even while HTTP headers or chunk framing arrive in a trickle.
    class CheckedTLS(ssl.SSLSocket):
        def recv_into(self, *args, **kwargs):
            check()
            return super().recv_into(*args, **kwargs)

    # A fresh, direct TLS client has no session cookies, auth, proxy, key
    # logger or pooled URL logging. Trust roots and hostname checks stay on.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    context.set_alpn_protocols(['http/1.1'])
    context.sslsocket_class = CheckedTLS
    host = origin.removeprefix('https://')
    with closing(http.client.HTTPSConnection(host, 443, timeout=5, context=context)) as client:
        client.set_debuglevel(0)
        client.auto_open = False
        client._create_connection = lambda addr, timeout, source: _release_socket(addr, timeout, check)
        client.connect()
        check()
        client.request('GET', target, headers={'Accept-Encoding': 'identity', 'Connection': 'close'})
        with client.getresponse() as response:
            check()
            yield response


def _release_headers(headers, length):
    sizes = headers.get_all('Content-Length', [])
    transfers = headers.get_all('Transfer-Encoding', [])
    require(not headers.defects and sizes in ([], [str(length)]) and
            headers.get_all('Content-Encoding', []) in ([], ['identity']) and
            (not transfers or (not sizes and transfers == ['chunked'])), 'update-target-limit')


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
            self.release_bytes = 0
            self.pool = urllib3.PoolManager(cert_reqs='CERT_REQUIRED', retries=False)

        def close(self):
            self.pool.clear()

        def _request(self):
            self.requests += 1
            require(self.requests <= requests, 'update-fetch-request-limit')

        @contextmanager
        def _response(self, url, *, origins, timeout):
            require(any(url.startswith(base) for base in origins) and '?' not in url and '#' not in url and
                    '/..' not in url and '@' not in url, 'update-fetch-origin')
            self._request()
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

        def fetch_release(self, delivery, *, length, cancelled):
            policy = validate_delivery(delivery)
            permitted = tuple(policy['origins'])
            origin, target = release_request(policy['url'], permitted)
            initial = origin
            require(type(length) is int and 0 < length <= MAX_RELEASE_BYTES - self.release_bytes,
                    'update-fetch-byte-limit')
            started = time.monotonic()
            received = 0

            def check():
                require(not cancelled(), 'update-cancelled')
                deadline = started + BUNDLE_STARTUP_SECONDS + received / BUNDLE_MIN_BYTES_PER_SECOND
                remaining = deadline - time.monotonic()
                require(remaining > 0, 'update-fetch-deadline')
                return remaining

            try:
                for hop in range(MAX_REDIRECTS + 1):
                    check()
                    self._request()
                    with _release_response(origin, target, check) as response:
                        if response.status in (301, 302, 303, 307, 308):
                            locations = response.headers.get_all('Location', [])
                            require(hop < MAX_REDIRECTS and '?' not in target and
                                    not response.headers.defects and len(locations) == 1, 'update-fetch-redirect')
                            origin, target = release_request(locations[0], permitted, previous=origin, initial=initial)
                            continue
                        if response.status != 200:
                            raise DownloadHTTPError('Update download unavailable', response.status)
                        _release_headers(response.headers, length)
                        while True:
                            check()
                            chunk = response.read1(min(64 * 1024, length - received + 1))
                            check()
                            if not chunk:
                                require(received == length, 'update-target-limit')
                                return
                            received += len(chunk)
                            self.release_bytes += len(chunk)
                            require(received <= length, 'update-target-limit')
                            require(self.release_bytes <= MAX_RELEASE_BYTES, 'update-fetch-byte-limit')
                            yield chunk
            except RecordError:
                raise
            except TimeoutError:
                failure = RecordError('update-fetch-deadline')
            except (OSError, http.client.HTTPException, ValueError):
                failure = DownloadError('Update download unavailable')
            # Do not chain transport exceptions containing a signed Location.
            check()
            raise failure

    return Fetcher()
