"""Load the role, dataset and metric manifests and validate them."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import sqlglot
import yaml
from sqlglot import exp

SCOPES = ("org", "team", "self")
# PostgreSQL cuts identifiers after 63 characters.
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,62}")
# The generator copies a type into SQL, so only these forms are allowed.
COLUMN_TYPE = re.compile(
    r"bigint|integer|boolean|text|date|timestamptz|numeric\([1-9][0-9]?,[0-9]{1,2}\)"
)
ROLE_PREFIX = "agent_"


class ManifestError(Exception):
    """A manifest is not valid."""


@dataclass(frozen=True)
class Role:
    name: str
    scope: str

    @property
    def db_role(self) -> str:
        return ROLE_PREFIX + self.name


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str
    grants: frozenset[str]


@dataclass(frozen=True)
class Dataset:
    name: str
    version: int
    enabled: bool
    description: str
    primary_key: str
    row_scope: Mapping[str, str]
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Metric:
    """An agreed definition, so the model does not invent one."""

    name: str
    description: str
    dataset: str
    expression: str
    filter: str
    date_column: str
    scopes: frozenset[str]
    # Every column that the definition reads.
    columns: frozenset[str]


@dataclass(frozen=True)
class Project:
    roles: tuple[Role, ...]
    datasets: tuple[Dataset, ...]
    metrics: tuple[Metric, ...] = ()


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that rejects a repeated key. SafeLoader keeps the last value."""


def _strict_mapping(loader: _StrictLoader, node: yaml.MappingNode) -> dict:
    keys = [loader.construct_object(key, deep=True) for key, _ in node.value]
    for key in keys:
        if keys.count(key) > 1:
            raise ManifestError(f"duplicate key {key!r}")
    return loader.construct_mapping(node)


_StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _strict_mapping)


def _read(path: Path) -> object:
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=_StrictLoader)
    except (OSError, yaml.YAMLError, ManifestError, TypeError) as error:
        raise ManifestError(f"{path.name}: {error}") from error


def _fields(data: object, keys: tuple[str, ...], where: str) -> dict:
    """Check that data is a mapping with exactly these keys."""
    if not isinstance(data, dict):
        raise ManifestError(f"{where}: expected a mapping")
    missing = [key for key in keys if key not in data]
    unknown = [str(key) for key in data if key not in keys]
    if missing:
        raise ManifestError(f"{where}: missing key: {', '.join(missing)}")
    if unknown:
        raise ManifestError(f"{where}: unknown key: {', '.join(unknown)}")
    return data


def _identifier(value: object, where: str) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ManifestError(f"{where}: {value!r} is not a lowercase identifier")
    return value


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{where}: expected a non-empty text")
    return value.strip()


def _load_roles(path: Path) -> tuple[Role, ...]:
    data = _fields(_read(path), ("roles",), path.name)["roles"]
    if not isinstance(data, dict) or not data:
        raise ManifestError(f"{path.name}: roles must be a non-empty mapping")
    roles = []
    for name, spec in data.items():
        where = f"{path.name}: role {name}"
        _identifier(name, where)
        _identifier(ROLE_PREFIX + name, where)
        scope = _fields(spec, ("scope",), where)["scope"]
        if scope not in SCOPES:
            raise ManifestError(f"{where}: scope must be one of {', '.join(SCOPES)}")
        roles.append(Role(name, scope))
    return tuple(roles)


def _load_column(data: object, role_names: set[str], where: str) -> Column:
    data = _fields(data, ("name", "type", "description", "grants"), where)
    name = _identifier(data["name"], where)
    where = f"{where} ({name})"
    column_type = data["type"]
    if not isinstance(column_type, str) or not COLUMN_TYPE.fullmatch(column_type):
        raise ManifestError(f"{where}: type {column_type!r} is not allowed")
    grants = data["grants"]
    if not isinstance(grants, list):
        raise ManifestError(f"{where}: grants must be a list")
    for role in grants:
        if not isinstance(role, str) or role not in role_names:
            raise ManifestError(f"{where}: grants name an unknown role {role!r}")
    return Column(name, column_type, _text(data["description"], where), frozenset(grants))


def _load_dataset(path: Path, role_names: set[str]) -> Dataset:
    keys = ("name", "version", "enabled", "description", "primary_key", "row_scope", "columns")
    data = _fields(_read(path), keys, path.name)
    name = _identifier(data["name"], path.name)
    if name != path.stem:
        raise ManifestError(f"{path.name}: dataset name {name!r} does not match the file name")
    version = data["version"]
    if type(version) is not int or version < 1:
        raise ManifestError(f"{path.name}: version must be a positive integer")
    if not isinstance(data["enabled"], bool):
        raise ManifestError(f"{path.name}: enabled must be true or false")

    if not isinstance(data["columns"], list) or not data["columns"]:
        raise ManifestError(f"{path.name}: columns must be a non-empty list")
    columns: dict[str, Column] = {}
    for index, item in enumerate(data["columns"]):
        column = _load_column(item, role_names, f"{path.name}: column {index + 1}")
        if column.name in columns:
            raise ManifestError(f"{path.name}: duplicate column {column.name!r}")
        columns[column.name] = column

    row_scope = data["row_scope"]
    if not isinstance(row_scope, dict) or "org" not in row_scope:
        raise ManifestError(f"{path.name}: row_scope.org is required for tenant isolation")
    for level, column_name in row_scope.items():
        if level not in SCOPES:
            raise ManifestError(f"{path.name}: unknown row_scope level {level!r}")
        if not isinstance(column_name, str) or column_name not in columns:
            raise ManifestError(f"{path.name}: row_scope.{level} names no column: {column_name!r}")
        if columns[column_name].type != "bigint":
            raise ManifestError(f"{path.name}: row_scope column {column_name!r} must be bigint")

    primary_key = data["primary_key"]
    if not isinstance(primary_key, str) or primary_key not in columns:
        raise ManifestError(f"{path.name}: primary_key names no column: {primary_key!r}")

    return Dataset(
        name=name,
        version=version,
        enabled=data["enabled"],
        description=_text(data["description"], path.name),
        primary_key=primary_key,
        row_scope=MappingProxyType(dict(row_scope)),
        columns=tuple(columns.values()),
    )


def _load_metric(path: Path, datasets: dict[str, Dataset]) -> Metric:
    keys = ("name", "description", "dataset", "expression", "filter", "date_column", "scopes")
    data = _fields(_read(path), keys, path.name)
    name = _identifier(data["name"], path.name)
    if name != path.stem:
        raise ManifestError(f"{path.name}: metric name {name!r} does not match the file name")
    dataset = datasets.get(data["dataset"]) if isinstance(data["dataset"], str) else None
    if dataset is None:
        raise ManifestError(f"{path.name}: unknown dataset {data['dataset']!r}")
    expression = _text(data["expression"], path.name)
    condition = _text(data["filter"], path.name)
    try:
        query = sqlglot.parse_one(f"SELECT {expression} FROM t WHERE {condition}", dialect="postgres")
    except sqlglot.errors.SqlglotError as error:
        raise ManifestError(f"{path.name}: cannot parse the SQL: {error}") from error
    used = {column.name for column in query.find_all(exp.Column)} | {data["date_column"]}
    unknown = used - {column.name for column in dataset.columns}
    if unknown:
        raise ManifestError(f"{path.name}: unknown column: {', '.join(sorted(map(str, unknown)))}")
    scopes = data["scopes"]
    if not isinstance(scopes, list) or not scopes or any(s not in SCOPES for s in scopes):
        raise ManifestError(f"{path.name}: scopes must be a list of {', '.join(SCOPES)}")
    return Metric(
        name, _text(data["description"], path.name), dataset.name, expression, condition,
        data["date_column"], frozenset(scopes), frozenset(used),
    )


def load_project(root: Path) -> Project:
    """Load config/roles.yaml, datasets/*.yaml and metrics/*.yaml below root."""
    roles = _load_roles(root / "config" / "roles.yaml")
    paths = sorted((root / "datasets").glob("*.yaml"))
    if not paths:
        raise ManifestError("datasets: no manifest found")
    role_names = {role.name for role in roles}
    datasets = {d.name: d for d in (_load_dataset(path, role_names) for path in paths)}
    metrics = tuple(
        _load_metric(path, datasets) for path in sorted((root / "metrics").glob("*.yaml"))
    )
    return Project(roles, tuple(datasets.values()), metrics)
