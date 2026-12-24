"""Find changes in review candidates without importing either source tree."""
import argparse
import ast
import collections
import json
import os
from pathlib import Path
import re
import sys

TIMER = "time-limit"
BUDGET = "cumulative-limit"
BOUND = re.compile(r"(?:^|_)(?:max|maxsize|limit|budget|remaining|cap)(?:_|$)", re.I)
COUNTER = re.compile(r"(?:^|_)(?:total|size|count|calls|bytes|requests|events|frames|rows|lines|members|seen|remaining)(?:_|$)", re.I)
ERROR = "check-guidance"
CLIENT = "external-contract"
POLICY = "policy-set"
PRESENTATION = "src/colvia/presentation.py"
CODE = re.compile(r"[a-z][a-z0-9_]*(?:[-_][a-z0-9_]+)+")
SEMVER = re.compile(r"v?\d+\.\d+(?:\.\d+)+(?:[-+][\w.-]+)?")
LIMIT = re.compile(r"(?:^|_)(?:timeout|seconds|deadline|idle_seconds|timeout_ms|wait_ms)(?:_|$)", re.I)
GROUP = re.compile(r"allow|deny|block|supported|forbid|disposable|extensions?|formats?|suffixes|permitted", re.I)


def name(node):
    return getattr(node, "id", getattr(node, "attr", ""))


def literal(node):
    return node.value if isinstance(node, ast.Constant) else None


def collection(node):
    if isinstance(node, ast.Call) and name(node.func) in {"set", "frozenset", "tuple"} and node.args:
        node = node.args[0]
    if isinstance(node, ast.Dict):
        return node.keys
    if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        return node.elts
    return ()


def numeric(node):
    return type(literal(node)) in (int, float) or (
        isinstance(node, ast.BinOp) and numeric(node.left) and numeric(node.right))


class Audit(ast.NodeVisitor):
    def __init__(self):
        self.guidance = set()
        self.pending = []
        self.hits = collections.defaultdict(list)
        self.scope = []

    def hit(self, kind, node, value=None):
        # The structural key never leaves memory. Preserve duplicate occurrences.
        key = (kind, self.path, tuple(self.scope), ast.dump(node) + (ast.dump(value) if value is not None else ""))
        self.hits[key].append(node.lineno)

    def visit_FunctionDef(self, node):
        self.scope.append(node.name)
        if not isinstance(node, ast.ClassDef):
            args = node.args
            for arg, value in zip(reversed(args.posonlyargs + args.args), reversed(args.defaults)):
                self.setting(arg.arg, value, arg)
            for arg, value in zip(args.kwonlyargs, args.kw_defaults):
                self.setting(arg.arg, value, arg)
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def setting(self, key, value, node):
        if BOUND.search(key) and numeric(value) and not LIMIT.search(key):
            self.hit(BUDGET, node, value)
        if LIMIT.search(key) and numeric(value):
            self.hit(TIMER, node, value)
        if ("version" in key.lower() or key.isupper()) and (
                SEMVER.fullmatch(str(literal(value))) or ("version" in key.lower() and
                any(numeric(v) or SEMVER.fullmatch(str(literal(v))) for v in collection(value)))):
            self.hit(CLIENT, node, value)
        if GROUP.search(key) and collection(value):
            self.hit(POLICY, node, value)

    def visit_Assign(self, node):
        for target in node.targets:
            self.setting(name(target), node.value, node)
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        self.setting(name(node.target), node.value, node)
        self.generic_visit(node)

    def visit_BinOp(self, node):
        if (isinstance(node.op, ast.Add) and isinstance(node.left, ast.Call)
                and name(node.left.func) in {"monotonic", "time", "perf_counter"} and numeric(node.right)):
            self.hit(TIMER, node)
        self.generic_visit(node)

    def visit_Call(self, node):
        if name(node.func) == "range" and node.args:
            stop = node.args[1 if len(node.args) > 1 else 0]
            if BOUND.search(name(stop)) or (type(literal(stop)) is int and literal(stop) >= 32):
                self.hit(BUDGET, node)
        for kw in node.keywords:
            self.setting(kw.arg or "", kw.value, kw)
        index = {"require": 1, "RecordError": 0}.get(name(node.func))
        if index is not None:
            arg = node.args[index] if len(node.args) > index else next(
                (kw.value for kw in node.keywords if kw.arg == "code"), None)
            code = literal(arg)
            if isinstance(code, str) and CODE.fullmatch(code):
                self.pending.append((code, self.path, tuple(self.scope), arg.lineno))
        self.generic_visit(node)

    def visit_Dict(self, node):
        if self.path == PRESENTATION:
            self.guidance.update(literal(k) for k in node.keys)
        self.generic_visit(node)

    def visit_BoolOp(self, node):
        # A named allow list can gain an inline exception without its definition changing.
        if any(isinstance(part, ast.Compare) and any(
                isinstance(op, (ast.In, ast.NotIn)) and GROUP.search(name(right))
                for op, right in zip(part.ops, part.comparators)) for part in node.values):
            self.hit(POLICY, node)
        self.generic_visit(node)

    def visit_Compare(self, node):
        left = node.left
        budget = False
        for op, right in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq)):
                for measured, bound in ((left, right), (right, left)):
                    if BOUND.search(name(bound)) and not LIMIT.search(name(bound)):
                        budget = True
                    elif numeric(bound) and literal(bound) not in (0, 1) and any(
                            COUNTER.search(name(part)) or
                            (isinstance(part, ast.Call) and name(part.func) == "len")
                            for part in ast.walk(measured)):
                        budget = True
            if self.path == PRESENTATION and name(left) == "code":
                if isinstance(op, ast.Eq):
                    self.guidance.add(literal(right))
                if isinstance(op, ast.In):
                    self.guidance.update(map(literal, collection(right)))
            if (isinstance(op, (ast.In, ast.NotIn)) and collection(right)
                    and not (self.path == PRESENTATION and name(left) == "code")):
                self.hit(POLICY, node)
            if isinstance(op, (ast.Eq, ast.NotEq, ast.Gt, ast.GtE, ast.Lt, ast.LtE)):
                if any(SEMVER.fullmatch(str(literal(side))) or
                       any(name(part) in {"stdout", "stderr"} for part in ast.walk(side))
                       for side in (left, right)):
                    self.hit(CLIENT, node)
            left = right
        if budget:
            self.hit(BUDGET, node)
        self.generic_visit(node)


def failed(error):
    raise error


def scan(root):
    if root.is_symlink():
        raise ValueError("linked root")
    audit = Audit()
    count = 0
    for base in ("src/colvia", "distribution"):
        folder = root / base
        if not folder.is_dir() or folder.is_symlink() or folder.parent.is_symlink():
            raise ValueError("missing or linked runtime directory")
        before = count
        for parent, dirs, files in os.walk(folder, onerror=failed):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            here = Path(parent)
            if any((here / d).is_symlink() for d in dirs):
                raise ValueError("linked directory")
            for file in sorted(files):
                if not file.endswith(".py"):
                    continue
                path = here / file
                if not path.is_file() or path.is_symlink():
                    raise ValueError("non-regular Python input")
                audit.path = path.relative_to(root).as_posix()
                audit.visit(ast.parse(path.read_bytes()))
                count += 1
        if count == before:
            raise ValueError("empty runtime directory")
    if not audit.guidance or not (root / PRESENTATION).is_file():
        raise ValueError("missing presentation mappings")
    for code, path, scope, line in audit.pending:
        if code not in audit.guidance:
            audit.hits[ERROR, path, scope, code].append(line)
    return count, audit.hits


def report(current, previous=None):
    files, hits = scan(current)
    old_files, old = scan(previous) if previous else (None, {})
    rows = []
    for key in hits.keys() | old.keys():
        now, then = sorted(hits.get(key, ())), sorted(old.get(key, ()))
        shared = min(len(now), len(then))
        for status, lines in (("added" if previous else "present", now[shared:]),
                              ("removed", then[shared:])):
            for line in lines:
                rows.append({"kind": key[0], "path": key[1], "line": line, "status": status})
    rows.sort(key=lambda r: (r["kind"], r["path"], r["line"], r["status"]))
    return {"files": files, "baseline_files": old_files, "findings": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    try:
        result = report(args.source, args.baseline)
    except (OSError, ValueError, SyntaxError, RecursionError, LookupError) as exc:
        sys.exit("Incomplete source scan: " + type(exc).__name__)
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
