"""Construct the separate ARM64 file and pseudonym bindings from release-owned evidence."""

from functools import cache

from ..codec import require
from ..execution import schema
from ..release_protected_tools import SUPPLIES


@cache
def qualified_codex_arm64_file(evidence_sha256, *, pseudonym=False):
    from .windows_codex_managed_runner import QualifiedCodex
    from .windows_codex_owned_startup import observer

    schema.sha(evidence_sha256)
    provider = None
    if pseudonym:
        from .windows_pptx_pseudonym_provider import open_pptx_provider

        provider = open_pptx_provider
    supply = SUPPLIES[('windows', 'arm64', 'codex', pseudonym)]
    images = {(package.name, image.path): image.sha256
              for package in supply.packages for image in package.images}
    pins = {role: images[name, path] for role, name, path in supply.roles}
    binding = QualifiedCodex(
        architecture='arm64',
        evidence_sha256=evidence_sha256,
        checker_sha256=pins['checker'],
        observe=observer(architecture='arm64', pseudonym=pseudonym),
        protected_code_mode=True,
        colvia_file_worker=True,
        pseudonym_provider=provider,
    )
    binding.validate()
    require(binding.tools() == pins, 'scoped-git-release-tools-changed')
    return binding
