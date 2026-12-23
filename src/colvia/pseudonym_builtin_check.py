"""Versioned, release-owned format check for pseudonym Markdown Work.

The plan binds the script digest in its environment marker. Its bytes are
materialized only in the private Work, never selected from the project.
"""

from hashlib import sha256
import re

from .codec import require


CHECK_FILE = 'colvia-pseudonym-check-v1.cjs'
CHECK_BYTES = br'''const fs = require('node:fs');
const path = require('node:path');
const { TextDecoder } = require('node:util');
const checker = 'colvia-pseudonym-check-v1.cjs';
const limit = 524288;

try {
    const entries = fs.readdirSync('.');
    const documents = entries.filter(name => name !== checker);
    if (path.basename(__filename) !== checker ||
        entries.length !== 2 || !entries.includes(checker) ||
        documents.length !== 1 || !/^[A-Za-z0-9][A-Za-z0-9_.-]*\.md$/.test(documents[0])) {
        throw new Error('format');
    }
    const info = fs.lstatSync(documents[0]);
    if (!info.isFile() || info.nlink !== 1 || info.size === 0 || info.size > limit) {
        throw new Error('format');
    }
    const body = fs.readFileSync(documents[0]);
    if (body.length !== info.size ||
        !new TextDecoder('utf-8', { fatal: true }).decode(body).trim()) {
        throw new Error('format');
    }
    process.stdout.write('colvia-pseudonym-format-v1-ok\n');
} catch (_) {
    process.stderr.write('colvia-pseudonym-format-v1-refused\n');
    process.exitCode = 1;
}
'''
# This constant is part of the historical v1 record contract.
CHECK_SHA256 = '9efe06a3f5cdfbbd36a1df3406a685343c968c6e60fa072e583c1518b9bf93f5'
_ENV_PREFIX = 'sealed-inputs/no-network/scratch-only/pseudonym-'
CHECK_ENV = _ENV_PREFIX + 'v1:' + CHECK_SHA256
ERROR = 'scoped-git-pseudonym-default-check-unproven'
PARTIAL_ERROR = 'scoped-git-pseudonym-check-inputs-incomplete'
CONFLICT_ERROR = 'scoped-git-pseudonym-default-check-conflict'


def default_requested(inputs, argv, *, pseudonym):
    if not pseudonym:
        return False
    require(bool(inputs) == bool(argv), PARTIAL_ERROR)
    return not inputs


def is_builtin_check(plan):
    return plan.get('check_environment') == CHECK_ENV


def require_builtin_check(plan, inputs=None):
    require(is_builtin_check(plan) and plan.get('inputs') == {} and
            plan.get('argv') == [CHECK_FILE] and
            type(plan.get('pseudonym_grant')) is str and
            re.fullmatch('[0-9a-f]{64}',plan['pseudonym_grant']) is not None and
            sha256(CHECK_BYTES).hexdigest() == CHECK_SHA256, ERROR)
    if inputs is not None:
        require(type(inputs) is dict and type(plan.get('preimages')) is dict and
                set(inputs) == {*plan['preimages'],CHECK_FILE} and
                inputs.get(CHECK_FILE) == CHECK_BYTES, ERROR)


def builtin_inputs(plan):
    if not is_builtin_check(plan):
        environment=plan.get('check_environment')
        require(not (type(environment) is str and environment.startswith(_ENV_PREFIX)),ERROR)
        return {}
    require_builtin_check(plan)
    return {CHECK_FILE:CHECK_BYTES}


def projected_input_names(plan):
    return [*plan['inputs'],*builtin_inputs(plan)]
