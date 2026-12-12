"""Save an optional connection preview in the verified management home."""
from hashlib import sha256
import re

from .codec import canonical_bytes, decode_canonical, require


LIMIT = 8 * 1024 * 1024
_PREFIX = 'connect-plan-'


def saved_plan_directory(name):
    return re.fullmatch(_PREFIX + '[0-9a-f]{32}', name) is not None


def check_saved_plan(directory, raw):
    value = decode_canonical(raw)
    require(type(value) is dict and type(value.get('plan')) is dict, 'connect-plan-save-unconfirmed')
    receipt = sha256(canonical_bytes(value['plan'])).hexdigest()
    require(value.get('receipt') == receipt and directory == _PREFIX + receipt[:32],
            'connect-plan-save-unconfirmed')


def save_plan(home, preview):
    raw = canonical_bytes(preview)
    operations = home.root / 'operations'
    home.files.private_directory(operations)
    area = operations / (_PREFIX + preview['receipt'][:32])
    check_saved_plan(area.name, raw)
    home.files.create_directory(area)
    path = area / 'plan.json'
    home.files.create(path, raw)
    require(home.files.read(path, LIMIT) == raw, 'connect-plan-save-unconfirmed')
    return path
