"""Tool and plugin gateway.

This is the only place an agent can cause a side effect. Everything an agent
"does" - reads a table, fetches a quote, computes a metric, writes a note -
goes through :meth:`ToolGateway.invoke`, which enforces four things in order:

1. **Registration policy.** A tool whose name or declared effect touches live
   trading is refused at registration. It never enters the registry, so it
   cannot be invoked even by a bug.
2. **Scope.** Each tool declares the scopes it needs (``read:market``,
   ``read:portfolio``, ``write:memory``, ...). The caller's granted scopes must
   be a superset. A read-only agent cannot call a write tool.
3. **Argument contract.** Arguments are validated against the tool's JSON
   schema before the handler runs, so a handler never has to defend itself
   against a malformed call.
4. **Audit.** Every invocation - allowed or refused - produces an
   :class:`ToolInvocation` record with the arguments, the outcome, the duration
   and the refusal reason. That record is what the self-improvement loop reads.

The paper-only guarantee
------------------------
Three independent layers, and this is the second:

* the database has no live-order table and no exchange credential column;
* **this gateway refuses to register any tool that could place, cancel or
  modify a real order, or move funds**;
* the runtime's system prompt forbids it and the contract layer discards any
  number the model invents.

Any one of them failing still leaves the system paper-only. That redundancy is
intentional: a single check is a single point of failure.

Handlers are plain callables. A handler receives validated keyword arguments
and returns JSON-serialisable data. It must not raise for expected conditions -
it should return ``{"ok": False, "error": "..."}`` so the agent can reason about
the failure instead of the run aborting.
"""

from __future__ import annotations

import inspect
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping, Sequence

logger = logging.getLogger(__name__)

__all__ = [
    "ToolSpec",
    "ToolInvocation",
    "ToolGateway",
    "ToolPolicyError",
    "ToolNotFound",
    "ToolScopeError",
    "ToolArgumentError",
    "LIVE_TRADING_DENYLIST",
    "SCOPES",
    "is_live_trading_tool",
]

#: Substrings that mark a tool as live-trading capable. Matched against the
#: lowercased tool name and against its declared ``effect``. Deliberately broad:
#: a false positive costs a rename, a false negative costs real money.
LIVE_TRADING_DENYLIST: tuple[str, ...] = (
    "place_order",
    "placeorder",
    "submit_order",
    "create_order",
    "cancel_order",
    "modify_order",
    "amend_order",
    "replace_order",
    "close_position",
    "open_position",
    "withdraw",
    "deposit_funds",
    "transfer_funds",
    "api_secret",
    "api_key_exchange",
    "private_key",
    "sign_transaction",
    "send_transaction",
    "live_trade",
    "live_order",
    "real_money",
    "binance_order",
    "binance_trade",
    "ccxt_create",
    "exchange_order",
)

#: The scope vocabulary. ``write:*`` scopes are the ones that mutate state.
SCOPES: tuple[str, ...] = (
    "read:market",
    "read:portfolio",
    "read:strategy",
    "read:knowledge",
    "read:memory",
    "read:agent",
    "write:memory",
    "write:knowledge",
    "write:agent",
    "write:paper",
    "compute:metrics",
)

#: Scopes that can never be granted, because they would imply live trading.
FORBIDDEN_SCOPES: frozenset[str] = frozenset(
    {"write:live", "trade:live", "write:exchange", "admin:exchange"}
)


class ToolPolicyError(RuntimeError):
    """A tool violates the platform's safety policy."""


class ToolNotFound(KeyError):
    """No tool with that name is registered."""


class ToolScopeError(PermissionError):
    """The caller lacks a scope the tool requires."""


class ToolArgumentError(ValueError):
    """Arguments do not satisfy the tool's schema."""


def is_live_trading_tool(name: str, effect: str = "") -> bool:
    """True when a tool name or effect looks like it touches live trading."""
    haystack = f"{name} {effect}".lower()
    return any(marker in haystack for marker in LIVE_TRADING_DENYLIST)


# ---------------------------------------------------------------------------
# Specs and records
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A registered tool: its contract, its scopes, and its handler."""

    name: str
    description: str
    handler: Callable[..., Any]
    parameters: Mapping[str, Any] = field(default_factory=dict)
    required_scopes: tuple[str, ...] = ()
    effect: str = "read"
    returns: str = "object"
    enabled: bool = True
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ToolPolicyError("tool name must not be empty")
        if is_live_trading_tool(self.name, self.effect):
            raise ToolPolicyError(
                f"tool {self.name!r} is refused: it matches the live-trading denylist. "
                "Open Trade is paper-only; no tool may place, cancel or modify a real order "
                "or move funds."
            )
        for scope in self.required_scopes:
            if scope in FORBIDDEN_SCOPES:
                raise ToolPolicyError(
                    f"tool {self.name!r} requires forbidden scope {scope!r}"
                )
            if scope not in SCOPES:
                raise ToolPolicyError(
                    f"tool {self.name!r} requires unknown scope {scope!r}; "
                    f"known scopes are {SCOPES}"
                )
        if not callable(self.handler):
            raise ToolPolicyError(f"tool {self.name!r} handler is not callable")

    def to_dict(self) -> dict[str, Any]:
        """The public contract. Never includes the handler."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": dict(self.parameters),
            "required_scopes": list(self.required_scopes),
            "effect": self.effect,
            "returns": self.returns,
            "enabled": self.enabled,
            "tags": list(self.tags),
        }

    def openai_schema(self) -> dict[str, Any]:
        """Render as an OpenAI-style function definition for tool calling."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": dict(self.parameters)
                or {"type": "object", "properties": {}, "additionalProperties": False},
            },
        }


@dataclass(slots=True)
class ToolInvocation:
    """One audit record. Written for refusals as well as successes."""

    tool: str
    arguments: dict[str, Any]
    ok: bool
    result: Any = None
    error: str | None = None
    refused: bool = False
    duration_ms: int = 0
    agent: str | None = None
    run_id: str | None = None
    at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "arguments": dict(self.arguments),
            "ok": self.ok,
            "result": self.result,
            "error": self.error,
            "refused": self.refused,
            "duration_ms": self.duration_ms,
            "agent": self.agent,
            "run_id": self.run_id,
            "at": self.at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Minimal JSON-schema validation
# ---------------------------------------------------------------------------


def _validate_arguments(spec: ToolSpec, arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Validate ``arguments`` against ``spec.parameters``.

    Supports the subset of JSON Schema that tool contracts actually use:
    ``type: object`` with ``properties``, ``required``, ``additionalProperties``
    and per-property ``type`` / ``enum``. Anything more elaborate belongs in the
    handler, where it can produce a useful error message.
    """
    schema = dict(spec.parameters or {})
    if not schema:
        return dict(arguments)

    if schema.get("type", "object") != "object":
        raise ToolArgumentError(f"tool {spec.name!r} schema must be an object")

    properties: Mapping[str, Any] = schema.get("properties") or {}
    required: Sequence[str] = schema.get("required") or ()
    allow_extra = schema.get("additionalProperties", False)

    missing = [key for key in required if key not in arguments]
    if missing:
        raise ToolArgumentError(
            f"tool {spec.name!r} missing required argument(s): {', '.join(missing)}"
        )

    if not allow_extra:
        unknown = [key for key in arguments if key not in properties]
        if unknown:
            raise ToolArgumentError(
                f"tool {spec.name!r} received unknown argument(s): {', '.join(sorted(unknown))}"
            )

    type_map = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "array": list,
        "object": dict,
    }

    cleaned: dict[str, Any] = {}
    for key, value in arguments.items():
        prop = properties.get(key)
        if not prop:
            cleaned[key] = value
            continue
        expected = prop.get("type")
        if expected and expected in type_map:
            # bool is a subclass of int; reject it where a number is expected.
            if expected in {"integer", "number"} and isinstance(value, bool):
                raise ToolArgumentError(
                    f"tool {spec.name!r} argument {key!r} must be {expected}, got boolean"
                )
            if not isinstance(value, type_map[expected]):
                raise ToolArgumentError(
                    f"tool {spec.name!r} argument {key!r} must be {expected}, "
                    f"got {type(value).__name__}"
                )
        enum = prop.get("enum")
        if enum is not None and value not in enum:
            raise ToolArgumentError(
                f"tool {spec.name!r} argument {key!r} must be one of {list(enum)}"
            )
        cleaned[key] = value
    return cleaned


# ---------------------------------------------------------------------------
# Gateway
# ---------------------------------------------------------------------------


class ToolGateway:
    """Registry + policy + audit for every side effect an agent can cause."""

    def __init__(
        self,
        tools: Iterable[ToolSpec] = (),
        *,
        granted_scopes: Iterable[str] | None = None,
        audit_sink: Callable[[ToolInvocation], None] | None = None,
    ) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.granted_scopes: set[str] = set(granted_scopes or SCOPES)
        self.audit_sink = audit_sink
        self.invocations: list[ToolInvocation] = []
        for tool in tools:
            self.register(tool)

    # -- registration ------------------------------------------------------

    def register(self, spec: ToolSpec) -> ToolSpec:
        """Register a tool. Raises :class:`ToolPolicyError` for unsafe tools."""
        if not isinstance(spec, ToolSpec):
            raise ToolPolicyError("register() expects a ToolSpec")
        self._tools[spec.name] = spec
        return spec

    def register_function(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str = "",
        parameters: Mapping[str, Any] | None = None,
        required_scopes: Sequence[str] = (),
        effect: str = "read",
        tags: Sequence[str] = (),
    ) -> ToolSpec:
        """Convenience wrapper for registering a plain function."""
        return self.register(
            ToolSpec(
                name=name,
                description=description or (inspect.getdoc(handler) or "").split("\n")[0],
                handler=handler,
                parameters=parameters or {},
                required_scopes=tuple(required_scopes),
                effect=effect,
                tags=tuple(tags),
            )
        )

    # -- inspection --------------------------------------------------------

    def __len__(self) -> int:
        return len(self._tools)

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        return [self._tools[n] for n in sorted(self._tools)]

    def available(self, *, allowed: Iterable[str] | None = None) -> list[ToolSpec]:
        """Tools the caller may actually use, given scopes and an allow-list."""
        allow = set(allowed) if allowed is not None else None
        out: list[ToolSpec] = []
        for spec in self.all():
            if not spec.enabled:
                continue
            if allow is not None and spec.name not in allow:
                continue
            if not set(spec.required_scopes) <= self.granted_scopes:
                continue
            out.append(spec)
        return out

    def schemas(self, *, allowed: Iterable[str] | None = None) -> list[dict[str, Any]]:
        return [spec.openai_schema() for spec in self.available(allowed=allowed)]

    def stats(self) -> dict[str, Any]:
        return {
            "tools": len(self._tools),
            "enabled": sum(1 for t in self._tools.values() if t.enabled),
            "granted_scopes": sorted(self.granted_scopes),
            "invocations": len(self.invocations),
            "refused": sum(1 for i in self.invocations if i.refused),
        }

    # -- invocation --------------------------------------------------------

    def invoke(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        agent: str | None = None,
        run_id: str | None = None,
        allowed: Iterable[str] | None = None,
    ) -> ToolInvocation:
        """Run a tool under policy. Never raises for a policy refusal.

        A refusal is returned as ``ok=False, refused=True`` with a reason, so
        the agent can see that it was blocked and adapt - rather than the run
        dying with a traceback the model never sees.
        """
        arguments = dict(arguments or {})
        started = time.monotonic()

        def finish(
            *,
            ok: bool,
            result: Any = None,
            error: str | None = None,
            refused: bool = False,
        ) -> ToolInvocation:
            record = ToolInvocation(
                tool=name,
                arguments=arguments,
                ok=ok,
                result=result,
                error=error,
                refused=refused,
                duration_ms=int((time.monotonic() - started) * 1000),
                agent=agent,
                run_id=run_id,
            )
            self.invocations.append(record)
            if self.audit_sink is not None:
                try:
                    self.audit_sink(record)
                except Exception:  # noqa: BLE001 - audit must never break a run
                    logger.warning("tool audit sink failed for %s", name, exc_info=True)
            return record

        spec = self._tools.get(name)
        if spec is None:
            return finish(ok=False, error=f"no such tool: {name}", refused=True)

        if not spec.enabled:
            return finish(ok=False, error=f"tool {name} is disabled", refused=True)

        if allowed is not None and name not in set(allowed):
            return finish(
                ok=False,
                error=f"tool {name} is not permitted by the active skill set",
                refused=True,
            )

        missing = set(spec.required_scopes) - self.granted_scopes
        if missing:
            return finish(
                ok=False,
                error=f"tool {name} requires scope(s) {sorted(missing)} which are not granted",
                refused=True,
            )

        try:
            kwargs = _validate_arguments(spec, arguments)
        except ToolArgumentError as exc:
            return finish(ok=False, error=str(exc), refused=True)

        try:
            result = spec.handler(**kwargs)
        except Exception as exc:  # noqa: BLE001 - a handler bug must not kill the run
            logger.warning("tool %s raised %s", name, type(exc).__name__, exc_info=True)
            return finish(ok=False, error=f"{type(exc).__name__}: {exc}")

        return finish(ok=True, result=result)

    # -- audit -------------------------------------------------------------

    def recent(self, limit: int = 50) -> list[ToolInvocation]:
        return self.invocations[-limit:]

    def failures(self) -> list[ToolInvocation]:
        return [i for i in self.invocations if not i.ok]
