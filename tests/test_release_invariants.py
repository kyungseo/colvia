"""Guard new tool pins and unclassified errors alongside behavioral route tests."""
import ast
from collections import Counter
from pathlib import Path
import re
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1] / 'src' / 'colvia'
FIXTURE = Path(__file__).parent / 'fixtures' / 'legacy-generic-errors.txt'
# These are roles, not permitted user CLI releases. New pins require review.
# Compare the defining file and symbol, not just the total number of digests.
ROLES = {
    # Two reviewed old/new pairs for the sealed Windows submit code.
    # Never used to authorize a new agent binary.
    'recovery slot checker transitions': 'recorded_review._WINDOWS_CHECK_COMPAT:4',
    'bundled components and resources': """
        pseudonym_builtin_check.CHECK_SHA256
        group_windows_runner.MXC_SHA256 windows_scoped_git._MXC windows_scoped_git._ARM64_MXC
        windows_brand.NOTICE_ICON_SHA256 windows_brand.WINDOW_ICON_SHA256
        darwin_runtime_policy.POLICY_SHA256
        release_protected_tools.BUNDLED_MXC_LICENSE_SHA256 release_protected_tools._NODE_LICENSE_PINS:2
        release_protected_tools.MAC_PPTX_INSTALLED_NODE release_protected_tools.MAC_PPTX_NODE_ARCHIVE_SHA256
        release_protected_tools.MAC_PPTX_NODE_LICENSE_SHA256 release_protected_tools.WINDOWS_X64_NODE_SHA256
        release_protected_tools._windows_checker release_protected_tools._windows_mxc
    """,
    'publisher certificates': """
        release_protected_tools.WINDOWS_CLAUDE_SIGNER release_protected_tools._WINDOWS_CODEX_SIGNER
        release_protected_tools._WINDOWS_MXC_SIGNERS:2 release_protected_tools._WINDOWS_ARM64_NODE_SIGNER
        release_protected_tools._WINDOWS_X64_NODE_SIGNER
    """,
    # These values authenticate already submitted 0.7 reviews only. They
    # must never qualify a currently installed CLI for a new execution.
    'historical submission checker, editor policy and sandbox': '''
        recorded_review._MAC_070:2 recorded_review._WINDOWS_070:4
    ''',
    'historical submission legacy fixed agents and installed-agent publisher': '''
        recorded_review._FIXED_070:2 recorded_review._CLAUDE_070
    ''',
    'qualification evidence and old receipts': """
        managed_scoped_git.QUALIFIED_ARM64_FILE managed_scoped_git.QUALIFIED_ARM64_PSEUDONYM
        managed_scoped_git.QUALIFIED_MAC_PPTX:2 windows_claude_qualification._A_TRIAL_TOOLS:6
        windows_codex_native_inputs._RECEIPT windows_codex_x64_qualification._NATIVE_EVIDENCE
        release_protected_tools.WINDOWS_CLAUDE_COPY_EVIDENCE:2
    """,
    # The isolated Mac trial verifies the CLI and its code host as a pair.
    # Neither digest grants an installed release permission to run this profile.
    'private Mac copy trial images': 'release_protected_tools.MAC_CODEX_IMAGES:2',
    'supply archives, reference images and verification packages': """
        release_protected_tools._MAC_NODE release_protected_tools.CLAUDE_STREAM_IMAGE_SHA256
        release_protected_tools._WINDOWS_CLAUDE:2 release_protected_tools._WINDOWS_CODEX_ARCHIVES:2
        release_protected_tools.SUPPLIES:2 release_protected_tools.x64_codex_verification_package:8
        windows_codex_versions._PORTABLE:6 windows_codex_versions._ARM64_PORTABLE:6
    """,
    'packaged notices, interpreter, PDF and build inputs': """
        foundation_bundle._PPTX_NOTICES:3 foundation_bundle.assemble
        foundation_pdf._COMMON:4 foundation_pdf._NATIVE:12
        macos.ARCHIVE_SHA macos.FILES_SHA macos.FULL_SHA macos.OBJECTS_SHA macos.RUNTIME_ID
    """,
    'embedded SQLite identifiers': 'sqlite_path._MAC_BUILTIN_SQLITE:2',
}
HEX = re.compile(r'(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])')


def inventory(root):
    errors, pins = set(), Counter()
    for file in root.rglob('*.py'):
        body = ast.parse(file.read_bytes()).body
        constants = {target.id: stmt.value.value for stmt in body
                     if isinstance(stmt, (ast.Assign, ast.AnnAssign))
                     and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)
                     for target in (stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target])
                     if isinstance(target, ast.Name)}
        for item in body:
            name = getattr(item, 'name', '')
            if isinstance(item, ast.Assign):
                name = getattr(item.targets[0], 'id', '')
            for node in ast.walk(item):
                if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
                    count = len(HEX.findall(str(node.value)))
                    if count:
                        pins[file.stem + '.' + name] += count
                if not isinstance(node, ast.Call):
                    continue
                kind = getattr(node.func, 'id', getattr(node.func, 'attr', ''))
                if kind not in {'RecordError', 'require', 'PublicationRefused', 'SubmissionBlocked'}:
                    continue
                index = int(kind == 'require')
                if index < len(node.args):
                    arg = node.args[index]
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        errors.add(arg.value)
                    elif isinstance(arg, ast.Name) and arg.id in constants:
                        errors.add(constants[arg.id])
                    elif isinstance(arg, ast.IfExp):
                        for branch in (arg.body, arg.orelse):
                            if isinstance(branch, ast.Constant) and isinstance(branch.value, str):
                                errors.add(branch.value)
    return errors, dict(pins)


def unclassified(keys, language):
    from colvia import presentation
    with patch('colvia.presentation.ui_language', return_value=language), \
            patch('colvia.ui_language.ui_language', return_value=language):
        generic = presentation.failure('unclassified-condition-example')
        return {key for key in keys if presentation.failure(key) == generic}


class ReleaseInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.errors, cls.pins = inventory(ROOT)
        # Packaging diagnostics are developer-facing. Keep their tests
        # separate from the user-facing localization contract.
        cls.build_errors, build_pins = inventory(ROOT.parents[1] / 'distribution')
        duplicate_keys = cls.pins.keys() & build_pins.keys()
        if duplicate_keys:
            raise AssertionError(f'Ambiguous application/build pins: {sorted(duplicate_keys)}')
        cls.pins.update(build_pins)

    def test_node_diagnostics_are_inventoried(self):
        self.assertTrue({'protected-tool-mac-pptx-node-missing',
                         'protected-tool-mac-pptx-node-unverified'} <= self.errors)
        self.assertIn('bundle-macos-node-required', self.build_errors)

    def test_literal_pins_have_reviewed_roles(self):
        expected = {}
        for group in ROLES.values():
            for token in group.split():
                name, _, count = token.partition(':')
                self.assertNotIn(name, expected)
                expected[name] = int(count or 1)
        self.assertEqual(self.pins, expected)

    def test_new_failures_have_recovery_in_both_languages(self):
        # This fixture is a historical challenge set, never an exemption.
        # Exercise retired codes too: older records can still report them.
        lines = [line.split(maxsplit=1) for line in FIXTURE.read_text(encoding='utf-8').splitlines()]
        for lang in ('ko', 'en'):
            legacy = {code for locales, code in lines if lang in locales.split(',')}
            uncovered = unclassified(self.errors | legacy, lang)
            self.assertFalse(uncovered, sorted(uncovered))

    def test_recovery_points_to_the_affected_operation(self):
        from colvia.failure_guidance import recovery_area
        for code, ko, en in (('knowledge-document', '검색 대상', 'search folders'),
                             ('index-entry', '스테이징', 'staged'),
                             ('read-scope', '문서', 'document'),
                             ('group-duplicate-check', '관련 작업', 'related Work'),
                             ('delivery-not-claimable', '반영', 'applied'),
                             ('update-stage-exists', '설치', 'installation')):
            pair = recovery_area(code)
            self.assertIn(ko, pair[0])
            self.assertIn(en, pair[1])
        self.assertIsNone(recovery_area('unclassified-condition-example'))

    def test_common_operational_failures_have_specific_bilingual_text(self):
        from colvia import presentation
        from colvia.failure_guidance import fallback
        for code in ('managed-git-path-changed', 'managed-git-provider-mismatch',
                     'managed-git-version-unsupported', 'managed-git-source-unverified',
                     'ordinary-git-history-unverified', 'ordinary-git-basis-changed', 'observation-file-missing', 'observation-unstable',
                     'locked-worktree-missing', 'file-in-use', 'confirm-excluded-changes', 'excluded-changes-mismatch'):
            for lang in ('ko', 'en'):
                with self.subTest(code=code, lang=lang), \
                        patch('colvia.presentation.ui_language', return_value=lang), \
                        patch('colvia.ui_language.ui_language', return_value=lang):
                    msg = presentation.failure(code)
                    self.assertNotEqual(msg, fallback(code))
                    self.assertEqual(bool(re.search('[가-힣]', msg)), lang == 'ko')
                    self.assertNotIn(code, msg)
