"""Pure task-graph rules (no database, no UI).

Tasks are linked by two independent relationships, stored as edges that read like a
sentence — ``src <kind> dst``:

* ``part_of``    — "Inspect the room *part_of* Build phase one"  (child → parent)
* ``depends_on`` — "Inspect the room *depends_on* Design the room" (task → prerequisite)

Rules enforced here (and reused by the repository and the JSON importer):

1. No self-links.
2. No cycles inside the ``part_of`` graph.
3. No cycles inside the ``depends_on`` graph.
4. No *mixed* cycles that would make a task wait on itself. Waiting is inherited: a
   task waits on its own prerequisites **and** on those of every ancestor. Together
   with "a parent finishes after its subtasks", that gives a precedence graph:

       child  → parent          (children finish first)
       prereq → task            (prerequisites finish first)
       prereq → every descendant of task   (inherited waiting)

   A cycle there means some task can never become actionable (e.g. a subtask that
   depends on its own parent, or a parent that depends on its own subtask).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Hashable, Iterable, Optional, Sequence

PART_OF = "part_of"
DEPENDS_ON = "depends_on"
KINDS = (PART_OF, DEPENDS_ON)

Node = Hashable


@dataclass(frozen=True)
class Edge:
    kind: str   # PART_OF | DEPENDS_ON
    src: Node   # the child / the waiting task
    dst: Node   # the parent / the prerequisite


class GraphError(ValueError):
    """A link that would break a graph rule. ``code`` is machine-readable."""

    def __init__(self, code: str, message: str, path: Sequence[Node] = ()):
        super().__init__(message)
        self.code = code          # 'self_link' | 'cycle' | 'waits_on_itself'
        self.message = message
        self.path = list(path)    # the offending cycle, first node repeated at the end


# ---- helpers ---------------------------------------------------------------------
def _adjacency(edges: Iterable[Edge], kind: str) -> dict[Node, set[Node]]:
    adj: dict[Node, set[Node]] = defaultdict(set)
    for e in edges:
        if e.kind == kind:
            adj[e.src].add(e.dst)
    return adj


def _find_cycle(adj: dict[Node, set[Node]]) -> Optional[list[Node]]:
    """Return one cycle as ``[a, b, …, a]`` or None. Iterative DFS (no recursion limit)."""
    WHITE, GREY, BLACK = 0, 1, 2
    color: dict[Node, int] = defaultdict(int)
    nodes = set(adj) | {n for targets in adj.values() for n in targets}
    for start in sorted(nodes, key=repr):           # deterministic error messages
        if color[start] != WHITE:
            continue
        stack: list[tuple[Node, list[Node]]] = [(start, sorted(adj.get(start, ()), key=repr))]
        path = [start]
        color[start] = GREY
        while stack:
            node, pending = stack[-1]
            if pending:
                nxt = pending.pop()
                if color[nxt] == GREY:                # back edge → cycle
                    return path[path.index(nxt):] + [nxt]
                if color[nxt] == WHITE:
                    color[nxt] = GREY
                    path.append(nxt)
                    stack.append((nxt, sorted(adj.get(nxt, ()), key=repr)))
            else:
                color[node] = BLACK
                path.pop()
                stack.pop()
    return None


def descendants(edges: Iterable[Edge], node: Node) -> set[Node]:
    """All tasks below ``node`` via ``part_of`` (not including ``node``)."""
    children: dict[Node, set[Node]] = defaultdict(set)
    for e in edges:
        if e.kind == PART_OF:
            children[e.dst].add(e.src)
    seen: set[Node] = set()
    todo = list(children.get(node, ()))
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo.extend(children.get(n, ()))
    return seen


def precedence(edges: Sequence[Edge]) -> dict[Node, set[Node]]:
    """Build the 'must finish before' graph described in the module docstring.

    Only called after the part_of graph is known to be acyclic, so the descendant
    walk terminates.
    """
    children: dict[Node, set[Node]] = defaultdict(set)
    for e in edges:
        if e.kind == PART_OF:
            children[e.dst].add(e.src)
    memo: dict[Node, set[Node]] = {}

    def below(n: Node) -> set[Node]:
        if n not in memo:
            memo[n] = set()                           # guard (acyclic, but be safe)
            acc: set[Node] = set()
            for c in children.get(n, ()):
                acc.add(c)
                acc |= below(c)
            memo[n] = acc
        return memo[n]

    adj: dict[Node, set[Node]] = defaultdict(set)
    for e in edges:
        if e.kind == PART_OF:
            adj[e.src].add(e.dst)                     # child before parent
        elif e.kind == DEPENDS_ON:
            adj[e.dst].add(e.src)                     # prereq before task
            adj[e.dst] |= below(e.src)                # …and before its descendants
    return adj


# ---- public API ------------------------------------------------------------------
def validate(edges: Sequence[Edge], label: Callable[[Node], str] = str) -> list[GraphError]:
    """Check a whole graph; return every rule violation (empty list = valid)."""
    errors: list[GraphError] = []
    for e in edges:
        if e.src == e.dst:
            errors.append(GraphError(
                "self_link", f"'{label(e.src)}' can't be linked to itself ({e.kind})."))
    if errors:
        return errors
    for kind, noun in ((PART_OF, "subtask"), (DEPENDS_ON, "dependency")):
        cyc = _find_cycle(_adjacency(edges, kind))
        if cyc:
            chain = " → ".join(label(n) for n in cyc)
            errors.append(GraphError("cycle", f"Circular {noun} chain: {chain}", cyc))
    if errors:
        return errors
    cyc = _find_cycle(precedence(edges))
    if cyc:
        chain = " → ".join(label(n) for n in cyc)
        errors.append(GraphError(
            "waits_on_itself",
            f"This would make a task wait on itself (subtasks + dependencies): {chain}",
            cyc))
    return errors


def check_new_edge(
    existing: Sequence[Edge], new: Edge, label: Callable[[Node], str] = str
) -> None:
    """Raise GraphError if adding ``new`` to ``existing`` would break a rule."""
    if new.kind not in KINDS:
        raise ValueError(f"Unknown link kind: {new.kind!r}")
    errors = validate(list(existing) + [new], label)
    if errors:
        raise errors[0]


def closure(
    seed: Iterable[Node],
    children_of: Callable[[Node], Iterable[Node]],
    parents_of: Callable[[Node], Iterable[Node]],
    eligible: Callable[[Node], bool] = lambda n: True,
) -> set[Node]:
    """Grow ``seed`` with descendants that belong *only* to tasks already in the set.

    A child joins when every one of its parents is in the set and ``eligible(child)``
    holds. Used for "subtasks owned only by this task" (delete) and "subtasks to reset
    when a recurring parent rolls over" (shared subtasks are never pulled in).
    """
    owned = set(seed)
    changed = True
    while changed:
        changed = False
        for node in list(owned):
            for child in children_of(node):
                if child in owned or not eligible(child):
                    continue
                if all(p in owned for p in parents_of(child)):
                    owned.add(child)
                    changed = True
    return owned
