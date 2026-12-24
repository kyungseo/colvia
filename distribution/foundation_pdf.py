"""Release-build inputs for the isolated PDF text reader."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import stat
from zipfile import ZipFile

from colvia.codec import require
from colvia.updates.package import _portable


_COMMON = (
    ('pdfplumber-0.11.11-py3-none-any.whl',
     '81fd7c493ac69a0645a68da49320e4e2cace05d99824439accc7b5b3d955f3bc'),
    ('pdfminer_six-20260107-py3-none-any.whl',
     '366585ba97e80dffa8f00cebe303d2f381884d8637af4ce422f1df3ef38111a9'),
    ('charset_normalizer-3.5.3-py3-none-any.whl',
     '96e268b0cbda016ac519513294fcd17032264085b600abaac58b93049477e132'),
    ('pycparser-3.12-py3-none-any.whl',
     'a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e'),
)
_NATIVE = {
    ('macos', 'arm64'): (
        ('cffi-2.1.1-cp314-cp314-macosx_11_0_arm64.whl',
         '661c298b4821edebead0c91edd2b00374d67ad7c5a1f7a91d4442633b79d6a72'),
        ('cryptography-51.0.1-cp311-abi3-macosx_11_0_arm64.whl',
         'bd30acaa76c9f3a0037cb2a9250558bf207b98b9fc97dc1322654986f8a789c2'),
        ('pillow-13.0.0-cp314-cp314-macosx_11_0_arm64.whl',
         'd9b0a2bee3f3e03e9f29057aedb807dbf1e1d96ee1b9d0f422d9db6c8583271d'),
        ('pypdfium2-5.15.2-py3-none-macosx_13_0_arm64.whl',
         'e71fe832e94421ac3c28d6a6ed4a9e61f22417089652d339f391c4ffc2a44c35'),
    ),
    ('windows', 'arm64'): (
        ('cffi-2.1.1-cp314-cp314-win_arm64.whl',
         'ab36d55f9ed2d067327667c2fea18dda018eb628dd6347aa01dda6cf1f5d3836'),
        ('cryptography-51.0.1-cp311-abi3-win_arm64.whl',
         '4f5bfcf5736c4ab02a0fe25ae0fd1f9fc4153632e52bbe4a6f61a2cdd89d8ebe'),
        ('pillow-13.0.0-cp314-cp314-win_arm64.whl',
         'a6aaa7871aebca081eb5c45f83e845bbd9712ae99fa9286dbfdcee835e63f4b4'),
        ('pypdfium2-5.15.2-py3-none-win_arm64.whl',
         'a20398367f188eb817be156bfd00077dcb5f8ad06c093849f3fa70b8087b4a87'),
    ),
    ('windows', 'x64'): (
        ('cffi-2.1.1-cp314-cp314-win_amd64.whl',
         '3222ba5d678f80a030e6afbcc33dc1ae5cb45facabb61cee2c7016b8432fde48'),
        ('cryptography-51.0.1-cp311-abi3-win_amd64.whl',
         '4cff43c6fde29acf0466adca952a9be5832e08fc4486d2e2bc500578b15c4854'),
        ('pillow-13.0.0-cp314-cp314-win_amd64.whl',
         'f7cbb7a64e7ec664775195e4f81923bc8a93d9451b963f844e59118f63147a7a'),
        ('pypdfium2-5.15.2-py3-none-win_amd64.whl',
         '74d1bace34fb01c660d0b64344d5a4b7d276942b7c6623c88ab59ea21c5acfbd'),
    ),
}


def pdf_dependency_members(directory, os_name, architecture):
    """Read the approved wheel bytes and preserve runtime and license members."""
    native = _NATIVE.get((os_name, architecture))
    require(native is not None, 'bundle-pdf-platform')
    directory = Path(directory)
    require(directory.is_absolute() and directory.is_dir(), 'bundle-pdf-wheel-directory')
    require(not any(path.is_symlink() for path in (directory, *directory.parents)),
            'bundle-pdf-wheel-directory')
    members = {}
    for filename, digest in (*_COMMON, *native):
        wheel_path = directory/filename
        require(wheel_path.is_file() and not wheel_path.is_symlink(), 'bundle-pdf-wheel-missing')
        with wheel_path.open('rb') as wheel_file:
            raw = wheel_file.read(24 * 1024**2 + 1)
        require(len(raw) <= 24 * 1024**2 and sha256(raw).hexdigest() == digest,
                'bundle-pdf-wheel-identity')
        with ZipFile(BytesIO(raw)) as wheel:
            for item in wheel.infolist():
                if item.is_dir():
                    continue
                name = _portable(item.filename)
                require(item.orig_filename == name and not item.flag_bits & 1
                        and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG),
                        'bundle-pdf-wheel-entry')
                # The owner-side import does not install command-line scripts.
                if '.data/scripts/' in name:
                    continue
                target = 'lib/pdf_deps/' + name
                require(target not in members, 'bundle-path-collision')
                members[target] = wheel.read(item)
    return members
