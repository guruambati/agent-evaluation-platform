"""Static audit for AI-generated pytest code.

Generated tests often look fine and prove nothing. This flags, without running them:

* tests with no assertion at all
* tautological assertions (assert True, assert x == x, assert 1)
* assertions that only check truthiness of a call result (weak)
* assertions on names that are never defined or imported (hallucinated helpers)
* duplicate tests whose bodies are identical after normalisation (redundant)
"""
from __future__ import annotations

import ast
import builtins
import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Finding:
    file: str
    test: str
    line: int
    kind: str      # no_assertion | tautology | weak_assertion | undefined_name | duplicate
    severity: str  # error | warning
    message: str


def _is_test(node: ast.AST) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")


def _has_assertion(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                call = item.context_expr
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) \
                        and call.func.attr in {"raises", "warns", "approx"}:
                    return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr.startswith(("assert", "assert_")):
            return True  # mock.assert_called_once_with(...), self.assertEqual(...)
    return False


def _tautology(test: ast.expr) -> bool:
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.Eq, ast.Is)):
        return ast.dump(test.left) == ast.dump(test.comparators[0])
    return False


PREDICATES = {"any", "all", "isinstance", "issubclass", "callable", "hasattr", "bool"}


def _bare_result_call(test: ast.expr) -> bool:
    """`assert add(1, 2)` checks only that the result is truthy. Predicate calls such as
    any(...), isinstance(...) or obj.startswith(...) are real checks and are not flagged."""
    return (isinstance(test, ast.Call) and isinstance(test.func, ast.Name)
            and test.func.id not in PREDICATES)


def _module_names(tree: ast.Module) -> set[str]:
    names = set(dir(builtins))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.ExceptHandler,)) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.alias):
            names.add(node.asname or node.name)
    for node in ast.walk(tree):
        if isinstance(node, (ast.withitem,)) and node.optional_vars is not None:
            for n in ast.walk(node.optional_vars):
                if isinstance(n, ast.Name):
                    names.add(n.id)
        if isinstance(node, ast.comprehension):
            for n in ast.walk(node.target):
                if isinstance(n, ast.Name):
                    names.add(n.id)
    return names


def _normalised_body(fn: ast.AST) -> str:
    body = ast.Module(body=fn.body, type_ignores=[])
    return hashlib.sha1(ast.dump(body, annotate_fields=False).encode()).hexdigest()


def audit_source(source: str, filename: str = "<string>", fixtures: set[str] | None = None) -> list[Finding]:
    tree = ast.parse(source)
    defined = _module_names(tree) | (fixtures or set())
    findings: list[Finding] = []
    seen_bodies: dict[str, str] = {}

    for fn in [n for n in ast.walk(tree) if _is_test(n)]:
        if not _has_assertion(fn):
            findings.append(Finding(filename, fn.name, fn.lineno, "no_assertion", "error",
                                    "test never asserts anything"))
        for node in ast.walk(fn):
            if isinstance(node, ast.Assert):
                if _tautology(node.test):
                    findings.append(Finding(filename, fn.name, node.lineno, "tautology", "error",
                                            f"assertion is always true: {ast.unparse(node.test)}"))
                elif _bare_result_call(node.test):
                    findings.append(Finding(filename, fn.name, node.lineno, "weak_assertion", "warning",
                                            f"only checks truthiness: {ast.unparse(node.test)}"))
                for n in ast.walk(node.test):
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in defined:
                        findings.append(Finding(filename, fn.name, node.lineno, "undefined_name", "error",
                                                f"assertion uses undefined name '{n.id}'"))
        digest = _normalised_body(fn)
        if digest in seen_bodies:
            findings.append(Finding(filename, fn.name, fn.lineno, "duplicate", "warning",
                                    f"same body as {seen_bodies[digest]}"))
        else:
            seen_bodies[digest] = fn.name
    return findings


def _conftest_fixtures(path: Path) -> set[str]:
    names: set[str] = set()
    for conftest in [p / "conftest.py" for p in [path, *path.parents] if (p / "conftest.py").exists()]:
        tree = ast.parse(conftest.read_text())
        names |= {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    return names


def audit_paths(paths: list[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for root in paths:
        files = [root] if root.is_file() else sorted(root.rglob("test_*.py"))
        for f in files:
            findings += audit_source(f.read_text(), str(f), _conftest_fixtures(f.parent))
    return findings
