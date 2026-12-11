"""The project profile (``.factory/factory.yaml``): model, loader and validator.

The file is data only. It is read with ``yaml.safe_load`` and nothing in it is ever executed.
"""

from __future__ import annotations

import re
from collections.abc import Generator, Iterator
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

from factory_tools import claim_hooks
from factory_tools.sense import BUILTIN_IDS

DEFAULT_PATH = ".factory/factory.yaml"
ROLES = {"manager", "exam-writer", "implementer", "reviewer", "researcher", "retro"}
_ABSOLUTE = re.compile(r"^([/\\]|[A-Za-z]:)")


class _Loader(yaml.SafeLoader):
    """``safe_load`` that also remembers mappings with a repeated key (no python tags)."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.duplicates: dict[int, list[str]] = {}

    def construct_yaml_map(self, node: yaml.MappingNode) -> Generator[dict[Any, Any], None, None]:
        data: dict[Any, Any] = {}
        yield data
        seen: set[str] = set()
        for key_node, _ in node.value:
            if isinstance(key_node, yaml.ScalarNode) and key_node.tag != "tag:yaml.org,2002:merge":
                if key_node.value in seen:
                    self.duplicates.setdefault(id(data), []).append(key_node.value)
                seen.add(key_node.value)
        data.update(self.construct_mapping(node))


_Loader.add_constructor("tag:yaml.org,2002:map", _Loader.construct_yaml_map)


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a profile. ``path`` is the dotted key path, ``[i]`` for list items."""

    path: str
    message: str
    fatal: bool = False  # the file could not be read or is not valid YAML


@dataclass(frozen=True)
class VerifyGroup:
    run: tuple[str, ...]
    cwd: str = "."


@dataclass(frozen=True)
class Limits:
    ci_rounds: int = 5
    review_rounds: int = 2
    parallel_issues: int = 3


@dataclass(frozen=True)
class Smoke:
    run: str | None = None
    cwd: str = "."
    workflow: str | None = None


@dataclass(frozen=True)
class Ship:
    ci: str = "CI"
    deploy: str | None = None


@dataclass(frozen=True)
class Planning:
    spec: str
    keep_ready: int = 5


@dataclass(frozen=True)
class Retro:
    every_issues: int = 15
    every_days: int = 3
    off: bool = False


@dataclass(frozen=True)
class Flaky:
    quarantine: str | None = None


@dataclass(frozen=True)
class OwnerFiles:
    decisions: str = ".factory/DECISIONS.md"
    owner: str = ".factory/OWNER.md"


@dataclass(frozen=True)
class Debt:
    every_nth_claim: int = 5
    max_age_days: int = 21


@dataclass(frozen=True)
class Sensor:
    """A project write-time sensor (`sensors:`): `forbid` or `require`, one regex, never both."""

    id: str
    pattern: str
    mode: str
    forbid: str | None = None
    require: str | None = None


@dataclass(frozen=True)
class Profile:
    methodology: str
    verify: dict[str, VerifyGroup] = field(default_factory=dict)
    exam: tuple[str, ...] = ("**/tests/acceptance/**",)
    protected_paths: tuple[str, ...] = ()
    required_checks: tuple[str, ...] = ()
    labels: dict[str, str] = field(default_factory=dict)
    limits: Limits = field(default_factory=Limits)
    models: dict[str, str] = field(default_factory=dict)
    smoke: Smoke | None = None
    research_hints: tuple[str, ...] = ()
    areas: dict[str, tuple[str, ...]] = field(default_factory=dict)
    planning: Planning | None = None
    owner_files: OwnerFiles = field(default_factory=OwnerFiles)


@dataclass(frozen=True)
class ShippingProfile(Profile):
    """A loaded profile: the model above plus ``ship``, which the older exams keep out of
    ``Profile`` itself (its fields are pinned to the spec's list)."""

    ship: Ship = field(default_factory=Ship)
    retro: Retro = field(default_factory=Retro)
    debt: Debt | None = None
    flaky: Flaky | None = None
    heavy_check: str | None = None
    changes_check: str | None = None
    docs_check: str = "report"
    sensors: tuple[Sensor, ...] = ()
    claim_hooks: dict[str, str] = field(default_factory=dict)


def _join(base: str, key: str | int) -> str:
    if isinstance(key, int):
        return f"{base}[{key}]"
    return f"{base}.{key}" if base else key


class _Validator:
    def __init__(self) -> None:
        self.problems: list[Problem] = []

    def err(self, path: str, message: str) -> None:
        self.problems.append(Problem(path, message))

    def mapping(self, value: Any, path: str, allowed: set[str]) -> dict[str, Any] | None:
        if not isinstance(value, dict):
            self.err(path, "must be a mapping")
            return None
        for key in value:
            if key not in allowed:
                self.err(_join(path, str(key)), "unknown key")
        return {k: v for k, v in value.items() if k in allowed}

    def string(self, value: Any, path: str, non_empty: bool = False) -> str | None:
        if not isinstance(value, str):
            self.err(path, "must be a string")
            return None
        if non_empty and not value:
            self.err(path, "must not be empty")
            return None
        return value

    def integer(self, value: Any, path: str) -> int | None:
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
        self.err(path, "must be a positive integer")
        return None

    def strings(
        self, value: Any, path: str, non_empty: bool = False, items: bool = False
    ) -> tuple[str, ...] | None:
        if not isinstance(value, list):
            self.err(path, "must be a list of strings")
            return None
        if non_empty and not value:
            self.err(path, "must not be empty")
            return None
        out = [self.string(item, _join(path, i), items) for i, item in enumerate(value)]
        return tuple(s for s in out if s is not None) if None not in out else None

    def str_map(
        self, value: Any, path: str, allowed: set[str] | None = None
    ) -> dict[str, str] | None:
        if allowed is None:
            if not isinstance(value, dict):
                self.err(path, "must be a mapping of strings")
                return None
        else:
            value = self.mapping(value, path, allowed)
            if value is None:
                return None
        out: dict[str, str] = {}
        for k, v in value.items():
            s = self.string(v, _join(path, str(k)), non_empty=allowed is not None)
            if s is not None:
                out[str(k)] = s
        return out

    def verify(self, value: Any, path: str) -> dict[str, VerifyGroup] | None:
        if not isinstance(value, dict):
            self.err(path, "must be a mapping of area name to command group")
            return None
        out: dict[str, VerifyGroup] = {}
        for name, raw in value.items():
            p = _join(path, str(name))
            m = self.mapping(raw, p, {"cwd", "run"})
            if m is None:
                continue
            if "run" not in m:
                self.err(_join(p, "run"), "is required")
                continue
            run = self.strings(m["run"], _join(p, "run"), non_empty=True, items=True)
            cwd = self.string(m["cwd"], _join(p, "cwd")) if "cwd" in m else "."
            if run is not None and cwd is not None:
                out[str(name)] = VerifyGroup(run=run, cwd=cwd)
        return out

    def limits(self, value: Any, path: str) -> Limits | None:
        keys = ("ci_rounds", "review_rounds", "parallel_issues")
        m = self.mapping(value, path, set(keys))
        if m is None:
            return None
        got = {k: self.integer(m[k], _join(path, k)) for k in keys if k in m}
        return Limits(**{k: n for k, n in got.items() if n is not None})

    def smoke(self, value: Any, path: str) -> Smoke | None:
        if value is None:
            return None
        m = self.mapping(value, path, {"run", "cwd", "workflow"})
        if m is None:
            return None
        if ("run" in m) == ("workflow" in m):
            self.err(path, "needs exactly one of run or workflow")
            return None
        if "workflow" in m:
            if "cwd" in m:
                self.err(_join(path, "cwd"), "only applies to run")
            wf = self.string(m["workflow"], _join(path, "workflow"), True)
            return Smoke(workflow=wf) if wf is not None else None
        run = self.string(m["run"], _join(path, "run"), True)
        cwd = self.string(m["cwd"], _join(path, "cwd")) if "cwd" in m else "."
        return Smoke(run=run, cwd=cwd) if run is not None and cwd is not None else None

    def areas(self, value: Any, path: str) -> dict[str, tuple[str, ...]] | None:
        if not isinstance(value, dict):
            self.err(path, "must be a mapping of area name to a list of globs")
            return None
        out: dict[str, tuple[str, ...]] = {}
        for name, raw in value.items():
            gp = _join(path, str(name))
            globs = self.strings(raw, gp, non_empty=True)
            if globs is not None:
                for i, g in enumerate(globs):
                    if (msg := _glob_problem(g)) is not None:
                        self.err(_join(gp, i), msg)
                out[str(name)] = globs
        return out

    def planning(self, value: Any, path: str) -> Planning | None:
        if value is None:
            return None
        m = self.mapping(value, path, {"spec", "keep_ready"})
        if m is None:
            return None
        if "spec" not in m:
            self.err(_join(path, "spec"), "is required")
            return None
        spec = self.string(m["spec"], _join(path, "spec"), True)
        keep = self.integer(m["keep_ready"], _join(path, "keep_ready")) if "keep_ready" in m else 5
        return Planning(spec=spec, keep_ready=keep) if spec is not None and keep else None

    def owner_files(self, value: Any, path: str) -> OwnerFiles | None:
        m = self.mapping(value, path, {"decisions", "owner"})
        if m is None:
            return None
        d = OwnerFiles()
        decisions = d.decisions
        owner = d.owner
        if "decisions" in m:
            decisions = self.string(m["decisions"], _join(path, "decisions"), True) or ""
            if decisions and (msg := _inside_problem(decisions)) is not None:
                self.err(_join(path, "decisions"), msg)
        if "owner" in m:
            owner = self.string(m["owner"], _join(path, "owner"), True) or ""
        return OwnerFiles(decisions=decisions, owner=owner)

    def ship(self, value: Any, path: str) -> Ship | None:
        m = self.mapping(value, path, {"ci", "deploy"})
        if m is None:
            return None
        d = Ship()
        ci = d.ci
        if "ci" in m:
            ci = self.string(m["ci"], _join(path, "ci"), True) or ""
        deploy = d.deploy
        if "deploy" in m:
            deploy = self.string(m["deploy"], _join(path, "deploy"), True) or ""
        return Ship(ci=ci, deploy=deploy)

    def retro(self, value: Any, path: str) -> Retro | None:
        if value is False or value == "off":  # YAML reads an unquoted `off` as false
            return Retro(off=True)
        m = self.mapping(value, path, {"every_issues", "every_days"})
        if m is None:
            return None
        got = {k: self.integer(v, _join(path, k)) for k, v in m.items()}
        d = Retro()
        return Retro(
            every_issues=got.get("every_issues") or d.every_issues,
            every_days=got.get("every_days") or d.every_days,
        )

    def debt(self, value: Any, path: str) -> Debt | None:
        m = self.mapping(value, path, {"every_nth_claim", "max_age_days"})
        if m is None:
            return None
        got = {k: self.integer(v, _join(path, k)) for k, v in m.items()}
        d = Debt()
        return Debt(
            every_nth_claim=got.get("every_nth_claim") or d.every_nth_claim,
            max_age_days=got.get("max_age_days") or d.max_age_days,
        )

    def flaky(self, value: Any, path: str) -> Flaky | None:
        m = self.mapping(value, path, {"quarantine"})
        if m is None:
            return None
        if "quarantine" not in m:
            return Flaky()
        marker = self.string(m["quarantine"], _join(path, "quarantine"), True)
        return Flaky(quarantine=marker) if marker is not None else None

    def claim_hooks(self, value: Any, path: str) -> dict[str, str] | None:
        m = self.mapping(value, path, set(claim_hooks.KEYS))
        if m is None:
            return None
        out: dict[str, str] = {}
        for key, template in m.items():
            if not isinstance(template, str):
                self.err(_join(path, key), "must be a string")
            elif problem := claim_hooks.template_problem(template):
                self.err(_join(path, key), problem)
            else:
                out[key] = template
        return out

    def docs_check(self, value: Any, path: str) -> str | None:
        if value in ("report", "enforce"):
            return str(value)
        self.err(path, "must be 'report' or 'enforce'")
        return None

    def sensors(self, value: Any, path: str) -> tuple[Sensor, ...] | None:
        if not isinstance(value, list):
            self.err(path, "must be a list of sensors")
            return None
        out: list[Sensor] = []
        seen: set[str] = set()
        for i, raw in enumerate(value):
            p = _join(path, i)
            before = len(self.problems)
            m = self.mapping(raw, p, {"id", "pattern", "mode", "forbid", "require"})
            if m is None:
                continue
            for key in ("id", "pattern", "mode"):
                if key not in m:
                    self.err(_join(p, key), "is required")
            ident = self.string(m["id"], _join(p, "id"), True) if "id" in m else None
            if ident is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]*", ident):
                self.err(_join(p, "id"), "must be lower case letters, digits and hyphens")
            elif ident in BUILTIN_IDS:
                self.err(_join(p, "id"), "clashes with a built-in sensor")
            elif ident in seen:
                self.err(_join(p, "id"), "is used by an earlier sensor")
            if ident:
                seen.add(ident)
            pattern = None
            if "pattern" in m:
                pattern = self.string(m["pattern"], _join(p, "pattern"), True)
            mode = m.get("mode")
            if "mode" in m and mode not in ("advisory", "blocking"):
                self.err(_join(p, "mode"), "must be advisory or blocking")
            if ("forbid" in m) == ("require" in m):
                self.err(p, "needs exactly one of forbid or require")
            regexes: dict[str, str] = {}
            for key in ("forbid", "require"):
                if key in m:
                    rx = self.string(m[key], _join(p, key), True)
                    try:
                        if rx is not None:
                            re.compile(rx)
                            regexes[key] = rx
                    except re.error as exc:
                        self.err(_join(p, key), f"invalid regex: {exc}")
            if len(self.problems) == before and ident and pattern:
                out.append(Sensor(ident, pattern, str(mode), **regexes))
        return tuple(out)

    def profile(self, data: Any) -> ShippingProfile | None:
        extra = {"ship", "retro", "debt", "flaky", "heavy_check", "changes_check", "docs_check"}
        extra.update({"sensors", "claim_hooks"})
        names = {f.name for f in fields(Profile)} | extra
        m = self.mapping(data, "", names)
        if m is None:
            return None
        kw: dict[str, Any] = {}
        if "methodology" not in m:
            self.err("methodology", "is required")
        else:
            kw["methodology"] = self.string(m["methodology"], "methodology", True)
        sections: dict[str, Any] = {
            "verify": self.verify,
            "exam": lambda v, p: self.strings(v, p, non_empty=True),
            "protected_paths": self.strings,
            "required_checks": self.strings,
            "labels": self.str_map,
            "limits": self.limits,
            "models": lambda v, p: self.str_map(v, p, ROLES),
            "smoke": self.smoke,
            "research_hints": self.strings,
            "areas": self.areas,
            "planning": self.planning,
            "owner_files": self.owner_files,
        }
        for key, fn in sections.items():
            if key in m:
                kw[key] = fn(m[key], key)
        if "ship" in m:
            kw["ship"] = self.ship(m["ship"], "ship")
        if "retro" in m:
            kw["retro"] = self.retro(m["retro"], "retro")
        if "debt" in m:
            kw["debt"] = self.debt(m["debt"], "debt")
        if "flaky" in m:
            kw["flaky"] = self.flaky(m["flaky"], "flaky")
        if "docs_check" in m:
            kw["docs_check"] = self.docs_check(m["docs_check"], "docs_check")
        if "claim_hooks" in m:
            kw["claim_hooks"] = self.claim_hooks(m["claim_hooks"], "claim_hooks")
        if "sensors" in m:
            kw["sensors"] = self.sensors(m["sensors"], "sensors")
        for key in ("heavy_check", "changes_check"):
            if key in m:
                kw[key] = self.string(m[key], key, True)
        if self.problems:
            return None
        optional = ("smoke", "planning")
        return ShippingProfile(**{k: v for k, v in kw.items() if v is not None or k in optional})


def parse_debt(value: Any) -> tuple[Debt | None, list[Problem]]:
    """Validate one `debt` value alone (pick reads the block without the rest of the profile)."""
    v = _Validator()
    got = v.debt(value, "debt")
    return (None if v.problems else got), v.problems


def _glob_problem(glob: str) -> str | None:
    if _ABSOLUTE.match(glob):
        return "glob must be relative to the repository"
    if ".." in re.split(r"[/\\]", glob):
        return "glob must not contain a '..' segment"
    return None


def _inside_problem(rel: str) -> str | None:
    """Why a path is not a relative path inside the repository root, else None (D160)."""
    if _ABSOLUTE.match(rel):
        return "must be relative to the repository root, not an absolute path"
    depth = 0
    for part in re.split(r"[/\\]", rel):
        if part == "..":
            depth -= 1
            if depth < 0:
                return "must stay inside the repository root (a '..' segment leaves it)"
        elif part not in ("", "."):
            depth += 1
    return None


def _glob_matches(root: Path, pattern: str) -> bool | None:
    """True or False for a match; None when the glob cannot be used."""
    if pattern in (".", "./"):
        return root.exists()
    try:
        return next(root.glob(pattern), None) is not None
    except Exception:  # noqa: BLE001 - any failure of the path library is a problem, not a crash
        return None


def _walk(
    data: Any, path: str, dupes: dict[int, list[str]], seen: set[int] | None = None
) -> Iterator[Problem]:
    # Each container is visited once: YAML aliases share containers, and following every
    # alias path grows exponentially ("billion laughs").
    seen = set() if seen is None else seen
    if not isinstance(data, (dict, list)) or id(data) in seen:
        return
    seen.add(id(data))
    if isinstance(data, dict):
        for key in dupes.get(id(data), []):
            yield Problem(_join(path, key), "duplicate key")
        for k, v in data.items():
            yield from _walk(v, _join(path, str(k)), dupes, seen)
    else:
        for i, v in enumerate(data):
            yield from _walk(v, _join(path, i), dupes, seen)


def load_profile(
    path: str | Path, root: Path | None = None
) -> tuple[ShippingProfile | None, list[Problem]]:
    """Read and validate a profile. Never executes anything from it.

    Area globs are checked against ``root`` only when a root is given.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, [Problem("", f"cannot read {path}: {exc}", fatal=True)]
    return load_profile_text(text, root)


def load_profile_text(
    text: str, root: Path | None = None
) -> tuple[ShippingProfile | None, list[Problem]]:
    """Validate profile text (what `load_profile` does after reading the file)."""
    loader = _Loader(text)
    try:
        try:
            data = loader.get_single_data()
        finally:
            loader.dispose()
        v = _Validator()
        prof = v.profile(data)
        problems = list(_walk(data, "", loader.duplicates)) + v.problems
    except yaml.YAMLError as exc:
        first = (str(exc).splitlines() or [type(exc).__name__])[0]
        return None, [Problem("", f"invalid YAML: {first}", fatal=True)]
    except RecursionError:
        return None, [Problem("", "invalid YAML: nested too deeply", fatal=True)]
    if root is not None and isinstance(data, dict) and isinstance(data.get("areas"), dict):
        for name, globs in data["areas"].items():
            if isinstance(globs, list):
                for i, g in enumerate(globs):
                    if isinstance(g, str) and _glob_problem(g) is None:
                        found = _glob_matches(root, g)
                        if found is None:
                            problems.append(Problem(f"areas.{name}[{i}]", "invalid glob"))
                        elif not found:
                            msg = f"glob {g!r} matches nothing"
                            problems.append(Problem(f"areas.{name}[{i}]", msg))
    if problems:
        return None, problems
    return prof, []
