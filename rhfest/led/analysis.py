"""Resolve documented LED registration and direct delay calls without imports."""

import ast
from dataclasses import dataclass
from enum import Enum, auto

from rhfest.models import PythonSource
from rhfest.source import RhapiProvenanceAnalyzer


@dataclass(frozen=True, slots=True)
class Qualified:
    """A name obtained from an explicit Python import."""

    path: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Effect:
    """Known handler objects in a constructor result or a literal effect loop."""

    handlers: frozenset[ast.FunctionDef]


@dataclass(frozen=True, slots=True)
class Effects:
    """A literal collection containing only resolved LED effect objects."""

    items: tuple[Effect, ...]


class Role(Enum):
    """Bindings supplied by the documented LED initialization event."""

    ARGUMENTS = auto()
    RHAPI = auto()
    REGISTER = auto()


type Value = Qualified | Effect | Effects | Role | ast.FunctionDef
type Bindings = dict[str, Value]
BLOCKING_DELAYS = frozenset({("time", "sleep"), ("gevent", "sleep")})


class BoundNames(ast.NodeVisitor):
    """Collect one lexical scope's bindings without entering nested scopes."""

    def __init__(self) -> None:
        """Start an empty scope-local binding count."""
        self.counts: dict[str, int] = {}

    def bind(self, name: str) -> None:
        """Count definitions, including writes whose value cannot be resolved."""
        self.counts[name] = self.counts.get(name, 0) + 1

    def visit_Name(self, node: ast.Name) -> None:
        """Include assignment and deletion targets."""
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id)

    def visit_Import(self, node: ast.Import) -> None:
        """Record the name actually introduced by an import."""
        for item in node.names:
            self.bind(item.asname or item.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """Record explicit from-imports; star imports stay unresolved."""
        for item in node.names:
            self.bind(item.asname or item.name)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """Only a definition's binding belongs to the enclosing scope."""
        self.bind(node.name)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        """Record an async definition without entering its scope."""
        self.bind(node.name)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        """Record a class definition without entering its scope."""
        self.bind(node.name)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        """Exception targets are bindings even though their names are strings."""
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs) -> None:
        """Treat captured pattern names as local bindings."""
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)

    def visit_MatchStar(self, node: ast.MatchStar) -> None:
        """Treat captured sequence tails as local bindings."""
        if node.name:
            self.bind(node.name)

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        """Treat captured mapping tails as local bindings."""
        if node.rest:
            self.bind(node.rest)
        self.generic_visit(node)


def bound_names(statements: list[ast.stmt]) -> dict[str, int]:
    """Find scope-local names, including bindings after a reference."""
    collector = BoundNames()
    for statement in statements:
        collector.visit(statement)
    return collector.counts


def argument(call: ast.Call, index: int, name: str) -> ast.expr | None:
    """Resolve a named contract argument only when binding is unambiguous."""
    if any(isinstance(item, ast.Starred) for item in call.args) or any(
        item.arg is None for item in call.keywords
    ):
        return None
    named = [item.value for item in call.keywords if item.arg == name]
    if index < len(call.args):
        return call.args[index] if not named else None
    return named[0] if len(named) == 1 else None


def resolve(node: ast.AST | None, bindings: Bindings) -> Value | None:
    """Resolve explicit names, attributes, effect constructors, and literal lists."""
    if isinstance(node, ast.Name):
        return bindings.get(node.id)
    if isinstance(node, ast.Attribute):
        parent = resolve(node.value, bindings)
        if parent is Role.RHAPI:
            parent = Qualified(("@rhapi",))
        if isinstance(parent, Qualified):
            return Qualified((*parent.path, node.attr))
    elif isinstance(node, ast.Subscript):
        if (
            resolve(node.value, bindings) is Role.ARGUMENTS
            and isinstance(node.slice, ast.Constant)
            and node.slice.value == "register_fn"
        ):
            return Role.REGISTER
    elif isinstance(node, ast.Call):
        return resolve_effect(node, bindings)
    elif isinstance(node, (ast.List, ast.Tuple)):
        values = tuple(resolve(item, bindings) for item in node.elts)
        if all(isinstance(item, Effect) for item in values):
            return Effects(values)
    return None


def resolve_effect(node: ast.Call, bindings: Bindings) -> Effect | None:
    """Resolve an imported constructor with a known module-level handler."""
    if resolve(node.func, bindings) == Qualified(("led_event_manager", "LEDEffect")):
        if (
            argument(node, 0, "label") is None
            or argument(node, 2, "valid_events") is None
        ):
            return None
        handler = resolve(argument(node, 1, "handler_fn"), bindings)
        if isinstance(handler, ast.FunctionDef) and not handler.decorator_list:
            return Effect(frozenset({handler}))
    return None


def exits(node: ast.stmt) -> bool:
    """Recognize simple unconditional exits without evaluating user predicates."""
    if isinstance(node, (ast.Return, ast.Raise)):
        return True
    if isinstance(node, ast.If):
        if isinstance(node.test, ast.Constant):
            return any(
                exits(item) for item in (node.body if node.test.value else node.orelse)
            )
        return any(exits(item) for item in node.body) and any(
            exits(item) for item in node.orelse
        )
    return False


def bind(target: ast.AST, value: Value | None, bindings: Bindings) -> None:
    """Bind names and invalidate aliases when a known object is mutated."""
    if isinstance(target, ast.Name):
        if value is None:
            bindings.pop(target.id, None)
        else:
            bindings[target.id] = value
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            bind(item, None, bindings)
    elif isinstance(target, (ast.Attribute, ast.Subscript)):
        invalidate(resolve(target.value, bindings), bindings)


def invalidate(value: Value | None, bindings: Bindings) -> None:
    """Drop all equivalent aliases of a mutated container or module."""
    if value is not None:
        for name in list(bindings):
            if bindings[name] == value or (
                isinstance(value, Qualified)
                and value.path == ("@rhapi", "events")
                and bindings[name] is Role.RHAPI
            ):
                bindings.pop(name)


def merge(bindings: Bindings, *paths: Bindings) -> None:
    """Retain only equal bindings established on every possible path."""
    common = {
        name: value
        for name, value in paths[0].items()
        if all(path.get(name) == value for path in paths[1:])
    }
    bindings.clear()
    bindings.update(common)


class Flow:
    """Track simple local bindings; unknown control flow loses precise provenance."""

    def __init__(self, definitions: set[ast.FunctionDef]) -> None:
        """Accept only known module-level definitions, never nested closures."""
        self.definitions = definitions

    def call(self, node: ast.Call, bindings: Bindings) -> None:
        """Allow the LED analysis to observe a callee before its arguments run."""

    def block(self, statements: list[ast.stmt], bindings: Bindings) -> None:
        """Visit statements in order without executing source."""
        for statement in statements:
            self.statement(statement, bindings)
            if exits(statement):
                break

    def statement(self, node: ast.stmt, bindings: Bindings) -> None:
        """Resolve imports and assignments; inspect scopes independently."""
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            self.imports(node, bindings)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node in self.definitions:
                bindings[node.name] = node
            else:
                bindings.pop(node.name, None)
        elif self.assignment(node, bindings):
            return
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                bindings.pop(name, None)
        elif not self.compound(node, bindings):
            self.expression(node, bindings)

    def assignment(self, node: ast.stmt, bindings: Bindings) -> bool:
        """Update straight-line local aliases or invalidate modified values."""
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            self.expression(node.value, bindings)
            value = resolve(node.value, bindings)
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                bind(target, value, bindings)
        elif isinstance(node, ast.AugAssign):
            self.expression(node.value, bindings)
            bind(node.target, None, bindings)
        elif isinstance(node, ast.Delete):
            for target in node.targets:
                bind(target, None, bindings)
        else:
            return False
        return True

    def compound(self, node: ast.stmt, bindings: Bindings) -> bool:
        """Handle branches and loops; invalidate bindings for unsupported constructs."""
        if isinstance(node, ast.If):
            self.expression(node.test, bindings)
            if isinstance(node.test, ast.Constant):
                self.block(node.body if node.test.value else node.orelse, bindings)
                return True
            yes, no = dict(bindings), dict(bindings)
            self.block(node.body, yes)
            self.block(node.orelse, no)
            merge(bindings, yes, no)
        elif isinstance(node, (ast.For, ast.While)):
            self.loop(node, bindings)
        elif isinstance(
            node,
            (ast.Try, ast.TryStar, ast.With, ast.AsyncWith, ast.AsyncFor, ast.Match),
        ):
            # Imported fallbacks, context managers, and pattern bindings need
            # stronger flow proof. Skip their bodies and invalidate their writes.
            for name in bound_names([node]):
                bindings.pop(name, None)
        else:
            return False
        return True

    def loop(self, node: ast.For | ast.While, bindings: Bindings) -> None:
        """Keep effect iteration bounded and account for zero loop iterations."""
        self.expression(node.iter if isinstance(node, ast.For) else node.test, bindings)
        values = resolve(node.iter, bindings) if isinstance(node, ast.For) else None
        if (isinstance(values, Effects) and not values.items) or (
            isinstance(node, ast.While)
            and isinstance(node.test, ast.Constant)
            and not node.test.value
        ):
            self.block(node.orelse, bindings)
            return
        before, body, after = dict(bindings), dict(bindings), dict(bindings)
        if isinstance(node, ast.For):
            value = (
                Effect(
                    frozenset(
                        handler
                        for effect in values.items
                        for handler in effect.handlers
                    )
                )
                if isinstance(values, Effects)
                else None
            )
            bind(node.target, value, body)
        self.block(node.body, body)
        self.block(node.orelse, after)
        merge(bindings, before, body, after)

    @staticmethod
    def imports(node: ast.Import | ast.ImportFrom, bindings: Bindings) -> None:
        """Only explicit absolute imports establish external call provenance."""
        for item in node.names:
            name = item.asname or item.name.split(".")[0]
            if item.name == "*":
                bindings.clear()
            elif isinstance(node, ast.Import):
                bindings[name] = Qualified(
                    tuple(item.name.split(".")) if item.asname else (name,)
                )
            elif node.level == 0 and node.module:
                bindings[item.asname or item.name] = Qualified(
                    (*node.module.split("."), item.name)
                )
            else:
                bindings.pop(name, None)

    def expression(self, node: ast.AST | None, bindings: Bindings) -> None:
        """Inspect expression calls while respecting comprehension-local scopes."""
        if node is None or isinstance(node, (ast.Lambda, ast.GeneratorExp)):
            return
        if isinstance(node, ast.Call):
            self.call(node, bindings)
            if isinstance(node.func, ast.Attribute):
                parent = resolve(node.func.value, bindings)
                if isinstance(parent, (Effects, Effect)) or parent is Role.ARGUMENTS:
                    invalidate(parent, bindings)
        if isinstance(node, ast.NamedExpr):
            self.expression(node.value, bindings)
            bind(node.target, resolve(node.value, bindings), bindings)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp)):
            self.comprehension(node, bindings)
            return
        if isinstance(node, (ast.BoolOp, ast.IfExp)):
            self.conditional_expression(node, bindings)
            return
        for child in ast.iter_child_nodes(node):
            self.expression(child, bindings)

    def comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.DictComp, bindings: Bindings
    ) -> None:
        """Respect eager comprehension-local bindings and shadowed imports."""
        local = dict(bindings)
        for generator in node.generators:
            self.expression(generator.iter, local)
            bind(generator.target, None, local)
            for condition in generator.ifs:
                self.expression(condition, local)
        results = (
            [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        )
        for result in results:
            self.expression(result, local)

    def conditional_expression(
        self, node: ast.BoolOp | ast.IfExp, bindings: Bindings
    ) -> None:
        """Do not turn conditional assignments into certain later aliases."""
        if isinstance(node, ast.IfExp):
            self.expression(node.test, bindings)
            if isinstance(node.test, ast.Constant):
                self.expression(node.body if node.test.value else node.orelse, bindings)
                return
            yes, no = dict(bindings), dict(bindings)
            self.expression(node.body, yes)
            self.expression(node.orelse, no)
            merge(bindings, yes, no)
        else:
            self.expression(node.values[0], bindings)
            for previous, value in zip(node.values, node.values[1:], strict=False):
                if isinstance(previous, ast.Constant) and (
                    (isinstance(node.op, ast.And) and not previous.value)
                    or (isinstance(node.op, ast.Or) and previous.value)
                ):
                    break
                skipped, evaluated = dict(bindings), dict(bindings)
                self.expression(value, evaluated)
                merge(bindings, skipped, evaluated)


class LedAnalysis(Flow):
    """Connect event callbacks to registered effect functions and direct sleeps."""

    def __init__(self, source: PythonSource) -> None:
        """Prepare phase-local discovery from a cached module AST."""
        super().__init__(
            {
                node
                for node in source.tree.body
                if isinstance(node, ast.FunctionDef) and not node.decorator_list
            }
        )
        self.source = source
        self.events: set[int] = set()
        RhapiProvenanceAnalyzer(
            lambda *_: None,
            on_public_call=lambda node, provenance: (
                self.events.add(id(node))
                if provenance.path == ("events", "on")
                else None
            ),
        ).analyze(source.tree)
        self.callbacks: set[ast.FunctionDef] = set()
        self.handlers: set[ast.FunctionDef] = set()
        self.delays: dict[int, tuple[ast.Call, ast.FunctionDef, Qualified]] = {}
        self.active_handler: ast.FunctionDef | None = None
        self.globals: Bindings = {}

    def analyze(self) -> list[tuple[ast.Call, ast.FunctionDef, Qualified]]:
        """Use only stable module bindings, then resolve each phase independently."""
        self.block(self.source.tree.body, self.globals)
        counts = bound_names(self.source.tree.body)
        unstable = {name for name, count in counts.items() if count > 1}
        unstable.update(
            name
            for node in ast.walk(self.source.tree)
            if isinstance(node, ast.Global)
            for name in node.names
        )
        unstable.update(self.mutated_globals())
        for name in unstable:
            self.globals.pop(name, None)
        functions = [
            node
            for node in self.source.tree.body
            if node in self.definitions and self.globals.get(node.name) is node
        ]
        for function in functions:
            self.function(function)
        for callback in sorted(self.callbacks, key=lambda node: node.lineno):
            self.function(callback, registration=True)
        for handler in sorted(self.handlers, key=lambda node: node.lineno):
            self.active_handler = handler
            self.function(handler)
        self.active_handler = None
        return sorted(
            self.delays.values(), key=lambda item: (item[0].lineno, item[0].col_offset)
        )

    def mutated_globals(self) -> set[str]:
        """Exclude module objects with explicit writes or effect-list method calls."""
        mutated = set()
        for node in ast.walk(self.source.tree):
            target = None
            if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                target = node.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                parent = resolve(node.func.value, self.globals)
                if isinstance(parent, (Effects, Effect)):
                    target = node.func.value
            if target is not None:
                value = resolve(target, self.globals)
                mutated.update(
                    name for name, binding in self.globals.items() if binding == value
                )
        return mutated

    def function(self, node: ast.FunctionDef, *, registration: bool = False) -> None:
        """Resolve a module-level function without inheriting nested closures."""
        bindings = dict(self.globals)
        parameters = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        names = {*bound_names(node.body), *(parameter.arg for parameter in parameters)}
        names.update(item.arg for item in (node.args.vararg, node.args.kwarg) if item)
        for name in names:
            bindings.pop(name, None)
        positional = [*node.args.posonlyargs, *node.args.args]
        if any(parameter.arg == "rhapi" for parameter in parameters):
            bindings["rhapi"] = Role.RHAPI
        if registration and positional:
            bindings[positional[0].arg] = Role.ARGUMENTS
        self.block(node.body, bindings)

    def call(self, node: ast.Call, bindings: Bindings) -> None:
        """Capture only explicit LED event, registration, and imported sleep calls."""
        callee = resolve(node.func, bindings)
        if (
            id(node) in self.events
            and callee == Qualified(("@rhapi", "events", "on"))
            and resolve(argument(node, 0, "event"), bindings)
            == Qualified(("eventmanager", "Evt", "LED_INITIALIZE"))
        ):
            callback = resolve(argument(node, 1, "handler_fn"), bindings)
            if isinstance(callback, ast.FunctionDef):
                self.callbacks.add(callback)
        if callee is Role.REGISTER and len(node.args) == 1 and not node.keywords:
            effect = resolve(node.args[0], bindings)
            if isinstance(effect, Effect):
                self.handlers.update(effect.handlers)
        if (
            self.active_handler is not None
            and isinstance(callee, Qualified)
            and callee.path in BLOCKING_DELAYS
        ):
            self.delays[id(node)] = (node, self.active_handler, callee)
