"""BooruLab's import graph, read from its source, against CONTRIBUTING.md's layer table.

Every import in ``boorulab/`` counts -- at module level and inside functions -- except
those under ``if TYPE_CHECKING:``, which never run. ``from pkg import name`` points at
``pkg.name`` when that is a module, else at the module ``pkg`` re-exports ``name`` from,
else at ``pkg`` itself. Used by ``tests/test_app_rules.py``; run it alone to see the graph:

    python tests/import_graph.py
"""

from __future__ import annotations

import ast
import fnmatch
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "boorulab"


def _module_of(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _type_checking(node: ast.AST) -> bool:
    return isinstance(node, ast.If) and (
        (isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING")
        or (isinstance(node.test, ast.Attribute) and node.test.attr == "TYPE_CHECKING")
    )


def _imports(tree: ast.AST) -> list[ast.Import | ast.ImportFrom]:
    """The imports that run: everything but the bodies of ``if TYPE_CHECKING:``."""
    found: list[ast.Import | ast.ImportFrom] = []

    def visit(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if _type_checking(child):
                for other in child.orelse:  # the else: branch does run
                    visit(other)
                continue
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                found.append(child)
            visit(child)

    visit(tree)
    return found


def _absolute(module: str, is_package: bool, node: ast.ImportFrom) -> str:
    if not node.level:
        return node.module or ""
    base = module.split(".")
    if not is_package:
        base = base[:-1]
    base = base[: len(base) - (node.level - 1)]
    return ".".join([*base, node.module] if node.module else base)


class Graph:
    """Modules, the edges between them, and the layer each belongs to."""

    def __init__(self) -> None:
        self.files = {_module_of(p): p for p in PACKAGE.rglob("*.py")}
        self.modules = set(self.files)
        trees = {m: ast.parse(p.read_text(encoding="utf-8")) for m, p in self.files.items()}
        # What each package's __init__ re-exports at module level: (package, name) -> module.
        self.reexport: dict[tuple[str, str], str] = {}
        for module, tree in trees.items():
            if self.files[module].name != "__init__.py":
                continue
            for node in tree.body:
                if isinstance(node, ast.ImportFrom):
                    source = _absolute(module, True, node)
                    for alias in node.names:
                        self.reexport[(module, alias.asname or alias.name)] = (
                            f"{source}.{alias.name}"
                            if f"{source}.{alias.name}" in self.modules
                            else source
                        )
        self.edges: set[tuple[str, str]] = set()
        for module, tree in trees.items():
            is_package = self.files[module].name == "__init__.py"
            for node in _imports(tree):
                if isinstance(node, ast.Import):
                    targets = [a.name for a in node.names]
                else:
                    source = _absolute(module, is_package, node)
                    targets = [self._resolve(source, a.name) for a in node.names]
                for target in targets:
                    while target and target not in self.modules:
                        target = target.rpartition(".")[0]
                    if target.startswith("boorulab") and target != module:
                        self.edges.add((module, target))
        self.layers = self._layers()

    def _resolve(self, package: str, name: str) -> str:
        seen = set()
        while (package, name) in self.reexport and (package, name) not in seen:
            seen.add((package, name))
            target = self.reexport[(package, name)]
            if target == f"{package}.{name}" or target in self.modules and target != package:
                if target.endswith(f".{name}") or (target, name) not in self.reexport:
                    return target
                package = target
            else:
                break
        return f"{package}.{name}" if f"{package}.{name}" in self.modules else package

    @staticmethod
    def _layers() -> list[tuple[str, list[str]]]:
        text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        section = text.split("## Layout", 1)[1].split("\n## ", 1)[0]
        layers = []
        for line in section.splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if (
                len(cells) >= 2
                and cells[0] not in ("", "Layer")
                and not set(cells[0]) <= set("-: ")
            ):
                layers.append((cells[0], re.findall(r"`([^`]+)`", cells[1])))
        return layers

    def layer_of(self, module: str) -> int | None:
        """The layer's place in the table, 0 the top; None when it is not listed. A dotted
        entry (``i18n.tools``) names a module inside a package, and wins over the package."""
        rest = module.split(".", 1)[1] if "." in module else ""
        first = rest.split(".")[0]
        for index, (_, tokens) in enumerate(self.layers):
            for token in tokens:
                if "." in token and (rest == token or rest.startswith(token + ".")):
                    return index
        for index, (_, tokens) in enumerate(self.layers):
            for token in tokens:
                if token.endswith("/") and first == token[:-1]:
                    return index
                if not token.endswith("/") and fnmatch.fnmatch(first, token) and "." not in rest:
                    return index
        return None

    def cycles(self) -> list[list[str]]:
        """The strongly connected components of more than one module (Tarjan)."""
        graph: dict[str, set[str]] = {m: set() for m in self.modules}
        for a, b in self.edges:
            graph[a].add(b)
        index: dict[str, int] = {}
        low: dict[str, int] = {}
        stack: list[str] = []
        on: set[str] = set()
        found: list[list[str]] = []

        def strong(v: str) -> None:
            index[v] = low[v] = len(index)
            stack.append(v)
            on.add(v)
            for w in sorted(graph[v]):
                if w not in index:
                    strong(w)
                    low[v] = min(low[v], low[w])
                elif w in on:
                    low[v] = min(low[v], index[w])
            if low[v] == index[v]:
                component = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    component.append(w)
                    if w == v:
                        break
                if len(component) > 1:
                    found.append(sorted(component))

        for v in sorted(graph):
            if v not in index:
                strong(v)
        return found

    def upward(self) -> list[str]:
        """Imports from a lower layer to a higher one."""
        out = []
        for a, b in sorted(self.edges):
            la, lb = self.layer_of(a), self.layer_of(b)
            if la is not None and lb is not None and lb < la:
                out.append(f"{a} ({self.layers[la][0]}) imports {b} ({self.layers[lb][0]})")
        return out

    def unlisted(self) -> list[str]:
        return sorted(m for m in self.modules if m != "boorulab" and self.layer_of(m) is None)


if __name__ == "__main__":
    graph = Graph()
    print(f"{len(graph.modules)} modules, {len(graph.edges)} imports")
    for title, items in (
        ("cycles", [" <-> ".join(c) for c in graph.cycles()]),
        ("upward imports", graph.upward()),
        ("not in the layer table", graph.unlisted()),
    ):
        print(f"{title}: {len(items)}")
        for item in items:
            print("  ", item)
