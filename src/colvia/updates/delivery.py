"""Closed, signed policy for release ZIPs. Metadata still uses its pinned base."""
import re

from ..codec import require

MAX_RELEASE_BYTES = 2**31 - 1
MAX_REDIRECTS = 3
_ERROR = 'invalid-update-delivery'
_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
_SEGMENT = re.compile(r'[A-Za-z0-9_~.+-]+')
_QUERY = re.compile(r"(?:[A-Za-z0-9_.~!$&'()*+,;=:/?-]|%[A-Fa-f0-9]{2})+")


def _origin(value):
    require(type(value) is str and len(value) <= 261 and value.startswith('https://'), _ERROR)
    host = value.removeprefix('https://')
    labels = host.split('.')
    # Canonical DNS names only. Exclude ports (even :443), userinfo and all
    # numeric address spellings, including legacy IPv4 resolver shortcuts.
    require(len(labels) >= 2 and
            all(_LABEL.fullmatch(label) for label in labels) and
            re.fullmatch('[a-z]{2,63}', labels[-1]) and
            labels[-1] not in ('local', 'localhost', 'internal', 'lan', 'home', 'arpa'), _ERROR)


def release_request(url, origins, *, previous=None, initial=None):
    """Return the exact HTTPS origin and request target, never a joined URL.

    A terminal CDN query must not enter a URL parser cache or be inherited
    by a subsequent request. Only the first, durable URL names a ZIP.
    """
    first = previous is None
    require(type(url) is str and len(url) <= (2048 if first else 16384), _ERROR)
    path_url, separator, query = url.partition('?')
    require(path_url.startswith('https://'), _ERROR)
    host, slash, path = path_url.removeprefix('https://').partition('/')
    origin = 'https://' + host
    parts = path.split('/')
    require(origin in origins and slash and
            all(p not in ('.', '..') and _SEGMENT.fullmatch(p) for p in parts), _ERROR)
    if first:
        require(not separator and parts[-1].endswith('.zip') and parts[-1] != '.zip', _ERROR)
    if separator:
        require(origin not in (previous, initial) and _QUERY.fullmatch(query), _ERROR)
    return origin, '/' + path + separator + query


def validate_delivery(value):
    """Accept exactly one version of the signed target extension."""
    require(type(value) is dict and len(value) == 3 and all(type(k) is str for k in value) and
            set(value) == {'version', 'url', 'origins'} and
            type(value['version']) is int and value['version'] == 1, _ERROR)
    origins = value['origins']
    require(type(origins) is list and 1 <= len(origins) <= 8, _ERROR)
    for origin in origins:
        _origin(origin)
    require(len(set(origins)) == len(origins), _ERROR)
    release_request(value['url'], origins)
    return value
