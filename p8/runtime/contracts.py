"""Wire representations for versioned plans, trusted tools, and task-scoped observations."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import re
from types import MappingProxyType
from typing import Any, Callable, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter


class InvalidPlan(ValueError):
    pass


class LeaseLost(RuntimeError):
    pass


class Conflict(ValueError):
    pass


def encoded(value: Any) -> str:
    text = json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))
    # PostgreSQL jsonb rejects NUL and unpaired surrogates. Preserve the existing
    # canonical bytes used for fingerprints, including legitimate literal escapes.
    if "\\u0000" in text and re.search(r"(?<!\\)(?:\\\\)*\\u0000", text):
        raise ValueError("NUL is outside the PostgreSQL JSON character set")
    if "\\ud" in text:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    return text


def identity(value: str, name: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_:-]{0,95}", value):
        raise InvalidPlan(f"invalid {name}")


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=1)
    modality: Literal["image", "video", "document", "table", "pose", "map", "sensor", "text"]
    provenance: Literal["observed", "inferred", "computed", "external"]
    captured_at: AwareDatetime
    artifact: str = Field(min_length=1)
    coordinate_frame: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    model_version: str | None = None

    def is_current(self, max_age_seconds: float, now: datetime | None = None) -> bool:
        age = ((now or datetime.now(timezone.utc)) - self.captured_at).total_seconds()
        return 0 <= age <= max_age_seconds


@dataclass(frozen=True)
class Context:
    workspace: str
    task_id: str
    operation_id: str
    actor: str
    check_active: Callable[[], None]
    deadline: datetime
    fence: int


@dataclass(frozen=True)
class Tool:
    name: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    function: Callable[[Context, Any], Any]
    permission: str
    effect: str = "read"
    version: str = "1"
    reconcile: Callable[[Context, Any], Any | None] | None = None
    # Missing top-level fields with these historical meanings may be restored on a read retry.
    legacy_read_defaults: tuple[tuple[str, str | int | None], ...] = ()


@dataclass(frozen=True)
class AgentPolicy:
    role: str
    permissions: frozenset[str]
    max_steps: int = 32


@dataclass(frozen=True)
class Step:
    id: str
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    actor: str = "agent"


@dataclass(frozen=True)
class Plan:
    steps: tuple[Step, ...]
    verifier: str
    mode: str = "deterministic"

    def to_dict(self) -> dict:
        return json.loads(encoded(asdict(self)))

    @classmethod
    def from_dict(cls, value: dict) -> Plan:
        if not isinstance(value, dict) or set(value) - {"steps", "verifier", "mode"}:
            raise InvalidPlan("unknown plan fields")
        try:
            return cls(tuple(Step(**step) for step in value["steps"]), value["verifier"],
                       value.get("mode", "deterministic"))
        except (KeyError, TypeError) as error:
            raise InvalidPlan("invalid plan structure") from error


def references(value):
    if isinstance(value, list):
        for item in value:
            yield from references(item)
    elif isinstance(value, dict):
        if "$ref" in value:
            path = value["$ref"]
            if set(value) != {"$ref"} or not isinstance(path, str) or any(not p for p in path.split(".")):
                raise InvalidPlan("invalid reference")
            yield path
        else:
            for item in value.values():
                yield from references(item)


def resolve(value, outputs):
    if isinstance(value, list):
        return [resolve(item, outputs) for item in value]
    if isinstance(value, dict):
        if "$ref" in value:
            parts = value["$ref"].split(".")
            selected = outputs[parts[0]]
            for part in parts[1:]:
                selected = selected[part]
            return selected
        return {key: resolve(item, outputs) for key, item in value.items()}
    return value


def validate_model(model: type[BaseModel], value) -> BaseModel:
    """Force revalidation even for objects built with model_construct()."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", by_alias=True)
    if not isinstance(value, dict):
        raise ValueError("tool payload must be a JSON object")
    schema = model.model_json_schema(mode="validation")
    if schema.get("type") == "object" and set(value) - set(schema.get("properties", {})):
        raise ValueError("unknown tool fields")
    return model.model_validate_json(encoded(value), strict=True)


class Registry:
    def __init__(self, agents=()):
        self._tools = {}
        self._agents = {}
        for agent in agents:
            identity(agent.role, "agent role")
            if (agent.role in self._agents or type(agent.max_steps) is not int
                    or not 1 <= agent.max_steps <= 256 or isinstance(agent.permissions, str)):
                raise ValueError("invalid or duplicate agent policy")
            permissions = frozenset(agent.permissions)
            if any(not isinstance(p, str) or not p.strip() for p in permissions):
                raise ValueError("invalid agent permission")
            self._agents[agent.role] = AgentPolicy(agent.role, permissions, agent.max_steps)

    @property
    def tools(self):
        return MappingProxyType(self._tools)

    def register(self, tool: Tool):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", tool.name) or tool.name in self._tools:
            raise ValueError("invalid or duplicate tool name")
        if tool.effect not in {"read", "pure", "idempotent", "external", "physical"}:
            raise ValueError("unknown side effect classification")
        if (not isinstance(tool.version, str) or not tool.version.strip()
                or not isinstance(tool.permission, str) or not tool.permission.strip()
                or not callable(tool.function) or (tool.reconcile is not None and not callable(tool.reconcile))):
            raise ValueError("incomplete tool contract")
        encoded([tool.version, tool.permission])
        for model in (tool.input_model, tool.output_model):
            if not issubclass(model, BaseModel):
                raise TypeError("a Pydantic schema is required")
        if tool.legacy_read_defaults:
            if tool.effect not in {"pure", "read"}:
                raise ValueError("argument compatibility is limited to read-only tools")
            properties = tool.input_model.model_json_schema(mode="validation").get("properties", {})
            for key, default in tool.legacy_read_defaults:
                field = properties.get(key, {})
                if "default" not in field or encoded(field["default"]) != encoded(default):
                    raise ValueError("historical argument default differs from the tool contract")
        self._tools[tool.name] = tool

    def permits(self, tool, actor, permissions, role_steps=1):
        if tool.permission not in permissions:
            return False
        if not self._agents:
            return True
        policy = self._agents.get(actor)
        return bool(policy and tool.permission in policy.permissions and role_steps <= policy.max_steps)

    def validate(self, plan: Plan, permissions, max_steps=32):
        if not isinstance(plan.mode, str) or plan.mode not in {"deterministic", "single", "multi", "hybrid"}:
            raise InvalidPlan("unsupported execution mode")
        if type(max_steps) is not int or not 1 <= len(plan.steps) <= max_steps <= 256:
            raise InvalidPlan("plan exceeds budget")
        raw = plan.to_dict()
        if len(encoded(raw).encode()) > 524288:
            raise InvalidPlan("plan exceeds budget")
        # Validate the same JSON wire representation that the worker will execute.
        plan = Plan.from_dict(raw)
        if plan.steps[-1].tool != plan.verifier:
            raise InvalidPlan("final step must invoke the designated verifier")
        scope = set(permissions)
        ancestors = {}
        outputs = {}
        role_counts = {}
        for step in plan.steps:
            identity(step.id, "step id")
            identity(step.actor, "agent role")
            if not isinstance(step.tool, str):
                raise InvalidPlan("tool name must be a string")
            tool = self._tools.get(step.tool)
            role_counts[step.actor] = role_counts.get(step.actor, 0) + 1
            if tool is None or not self.permits(tool, step.actor, scope, role_counts[step.actor]):
                raise InvalidPlan("unavailable or unauthorized tool")
            if (not isinstance(step.depends_on, (list, tuple))
                    or any(not isinstance(dep, str) for dep in step.depends_on)):
                raise InvalidPlan("dependencies must be step identifiers")
            deps = set(step.depends_on)
            if step.id in ancestors or not deps <= ancestors.keys() or len(deps) != len(step.depends_on):
                raise InvalidPlan("duplicate step, cycle, or unordered dependency")
            if not isinstance(step.arguments, dict):
                raise InvalidPlan("arguments must be an object")
            refs = list(references(step.arguments))
            if any(path.split(".")[0] not in deps for path in refs):
                raise InvalidPlan("reference outside declared dependencies")
            for ref in refs:
                source, _, field_path = ref.partition(".")
                schema = outputs[source].model_json_schema(mode="serialization")
                if field_path and field_path.split(".")[0] not in schema.get("properties", {}):
                    raise InvalidPlan("reference selects an unknown output field")
            if not refs:
                validate_model(tool.input_model, step.arguments)
            else:
                schema = tool.input_model.model_json_schema()
                keys = step.arguments.keys()
                if set(schema.get("required", [])) - keys or keys - schema.get("properties", {}).keys():
                    raise InvalidPlan("incompatible input fields")
                for name, field_info in tool.input_model.model_fields.items():
                    key = field_info.alias or name
                    if key in keys and not list(references(step.arguments[key])):
                        TypeAdapter(field_info.rebuild_annotation()).validate_json(
                            encoded(step.arguments[key]), strict=True)
            ancestors[step.id] = deps.union(*(ancestors[dep] for dep in deps))
            outputs[step.id] = tool.output_model
        verifier = self._tools[plan.verifier]
        properties = verifier.output_model.model_json_schema(mode="serialization").get("properties", {})
        if verifier.effect not in {"pure", "read"} or properties.get("verified", {}).get("type") != "boolean":
            raise InvalidPlan("verifier requires a read-only verification result")
        if len(ancestors[plan.steps[-1].id]) != len(plan.steps) - 1:
            raise InvalidPlan("verification must depend on all operations")
