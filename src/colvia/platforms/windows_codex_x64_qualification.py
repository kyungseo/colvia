"""Signed-payload qualification for the Colvia-owned Windows x64 route."""
from functools import cache

from ..codec import require
from ..execution import schema
from ..release_protected_tools import WINDOWS_X64_NODE_SHA256


_NATIVE_EVIDENCE = '48e9330ba449d635728b43a8138aa04fbc9afe461e5ed2fb75497a7514d0d435'


@cache
def qualified_codex_x64(*, pseudonym=False):
    from .windows_codex_managed_runner import QualifiedCodex
    from .windows_codex_owned_native import prepare_native_owned_check
    from .windows_codex_owned_startup import observer

    require(type(pseudonym) is bool, 'scoped-git-release-unqualified')
    provider = None
    evidence = _NATIVE_EVIDENCE
    if pseudonym:
        from .windows_pptx_pseudonym_provider import open_pptx_provider

        provider = open_pptx_provider
        # This binds the reused x64 protection components, not a completed
        # device execution of the pseudonym variant.
        evidence = schema.digest({'native_components':_NATIVE_EVIDENCE, 'pseudonym_file_tools':True})
    return QualifiedCodex(
        evidence_sha256=evidence,
        checker_sha256=WINDOWS_X64_NODE_SHA256,
        observe=observer(architecture='x64',pseudonym=pseudonym),
        protected_code_mode=True, colvia_file_worker=True, pseudonym_provider=provider,
        owned_check_factory=prepare_native_owned_check,
    )
