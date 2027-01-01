"""Installed files needed by both offline removal and the package setup helper."""

VENDOR = {'tuf', 'urllib3', 'cryptography', 'securesystemslib', 'cffi', 'pycparser'}
SEED_FILES = {'installation.json', 'manager.py', 'product.py', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md'}


def inside_seed(name):
    group, _, rest = name.partition('/')
    if name in SEED_FILES or group in {'runtime', 'trust', 'licenses'}:
        return True
    lib = rest.split('/')[0]
    return group == 'lib' and (lib == 'colvia' or lib in VENDOR or lib.startswith('_cffi_backend.') or
                               any(lib.startswith(vendor + '-') and lib.endswith('.dist-info') for vendor in VENDOR))
