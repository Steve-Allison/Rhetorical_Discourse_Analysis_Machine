"""Single ownership authority for repository paths and dependencies."""

from collections.abc import Iterable
import os
from pathlib import Path, PurePosixPath

from tools.production_boundary.contracts import (
    BoundaryViolation,
    DependencyRule,
    OwnershipClass,
    OwnershipRule,
    ViolationKind,
)


_GENERATED_PARTS = frozenset(
    {".git", ".pixi", ".pytest_cache", ".ruff_cache", ".mypy_cache", "__pycache__", "build", "dist", "graphify-out"}
)


class OwnershipClassificationError(ValueError):
    """A relevant path has zero or multiple ownership rules."""


class OwnershipAuthority:
    """Classify every relevant member without a second production allowlist."""

    def __init__(self, root: Path, *, rules: tuple[OwnershipRule, ...] | None = None) -> None:
        self.root = root.resolve()
        default_rules = (
            # The production boundary (owner ruling 2026-09-02): one package, one wheel, every
            # technique a sub-package — rdam (machine), rdam.rst, rdam.dung, rdam.ibis, ...
            OwnershipRule(
                rule_id="rdam",
                prefix=PurePosixPath("rdam"),
                ownership=OwnershipClass.PRODUCTION,
                reason="the Rhetorical Discourse Analysis Machine and every promoted technique provider",
                publishable=True,
                excluded_prefixes=(PurePosixPath("rdam/ingest"),),
            ),
            OwnershipRule(
                rule_id="rdam-ingest",
                prefix=PurePosixPath("rdam/ingest"),
                ownership=OwnershipClass.PRODUCTION,
                reason="machine-owned canonical source inventory and preparation shared by all techniques",
                publishable=True,
            ),
            OwnershipRule(
                rule_id="ontology",
                prefix=PurePosixPath("ontology"),
                ownership=OwnershipClass.REPOSITORY,
                reason="provider bindings to Central_Configs v7.0.0",
            ),
            OwnershipRule(
                rule_id="models",
                prefix=PurePosixPath("models"),
                ownership=OwnershipClass.MODEL,
                reason="governed model candidates and immutable runtime releases",
            ),
            OwnershipRule(
                rule_id="offline",
                prefix=PurePosixPath("workbench"),
                ownership=OwnershipClass.OFFLINE,
                reason="corpus, training, evaluation, and promotion workbench",
            ),
            OwnershipRule(
                rule_id="research",
                prefix=PurePosixPath("workbench.research"),
                ownership=OwnershipClass.OFFLINE,
                reason="offline research implementation",
            ),
            OwnershipRule(
                rule_id="corpora",
                prefix=PurePosixPath("corpora"),
                ownership=OwnershipClass.OFFLINE,
                reason="training/evaluation corpora",
            ),
            OwnershipRule(
                rule_id="experiments",
                prefix=PurePosixPath("experiments"),
                ownership=OwnershipClass.OFFLINE,
                reason="experiment outputs and configuration",
            ),
            *(
                OwnershipRule(
                    rule_id=f"repository-{name.lstrip('.').replace('_', '-')}",
                    prefix=PurePosixPath(name),
                    ownership=OwnershipClass.REPOSITORY,
                    reason="repository control, documentation, tests, or tooling",
                )
                for name in (
                    ".agents",
                    ".claude",
                    ".codex",
                    ".cursor",
                    ".specify",
                    "artifacts",
                    "config",
                    "docs",
                    "examples",
                    "scripts",
                    "specs",
                    "tests",
                    "tools",
                    "typings",
                )
            ),
        )
        self.rules = rules or default_rules
        self.production_dependencies = frozenset(
            {
                "python",
                "playwright",
                "razdel",
                "lxml",
                "numpy",
                "transformers",
                "torch",
                "huggingface-hub",
                "tqdm",
                "pillow",
                "networkx",
                "packaging",
                "pydantic",
                "python-dotenv",
                "rfc8785",
                "safetensors",
                "dclq",
                "doclang",
                "docling-core",
                "ahocorasick-rs",
                "python-sat",
                # The LLM boundary (006 FR-032): LLM-backed providers require vendor SDKs
                # at production runtime, not tooling.
                "pydantic-ai-slim",
                "starlette",
                "uvicorn",
                "h11",
                "openai",
                "anthropic",
                "google-genai",
                "httpx2",
                # Required by pydantic-ai-slim's OpenAI runtime extra.
                "tiktoken",
            }
        )
        self.offline_dependencies = frozenset(
            {
                "blake3",
                "duckdb",
                "python-duckdb",
                "fire",
                "jsonnet",
                "jsonschema",
                "nltk",
                "peft",
                "pytest",
                "pytest-cov",
                "pyyaml",
                "rdflib",
                "ruff",
                "pyright",
                "types-lxml",
                "build",
            }
        )

    def relative(self, path: Path) -> PurePosixPath:
        return PurePosixPath(path.resolve().relative_to(self.root).as_posix())

    def matching_rules(self, path: Path | PurePosixPath | str) -> tuple[OwnershipRule, ...]:
        relative = (
            path
            if isinstance(path, PurePosixPath)
            else PurePosixPath(path.as_posix() if isinstance(path, Path) else path)
        )
        if relative.is_absolute():
            relative = PurePosixPath(Path(str(relative)).resolve().relative_to(self.root).as_posix())
        return tuple(
            rule for rule in self.rules
            if (relative == rule.prefix or relative.is_relative_to(rule.prefix))
            and not any(relative.is_relative_to(prefix) for prefix in rule.excluded_prefixes)
        )

    def classify(self, path: Path | PurePosixPath | str) -> OwnershipClass:
        relative = (
            path
            if isinstance(path, PurePosixPath)
            else PurePosixPath(path.as_posix() if isinstance(path, Path) else path)
        )
        if relative.is_absolute():
            relative = PurePosixPath(Path(str(relative)).resolve().relative_to(self.root).as_posix())
        if (
            any(part in _GENERATED_PARTS or part.endswith(".egg-info") for part in relative.parts)
            or relative.name == "pixi.lock"
        ):
            return OwnershipClass.GENERATED
        if len(relative.parts) == 1:
            return OwnershipClass.REPOSITORY
        matches = self.matching_rules(relative)
        if len(matches) != 1:
            rule_ids = tuple(rule.rule_id for rule in matches)
            raise OwnershipClassificationError(f"path {relative} matched {len(matches)} ownership rules: {rule_ids}")
        return matches[0].ownership

    def iter_relevant_files(self) -> Iterable[Path]:
        for directory, names, filenames in os.walk(self.root, topdown=True):
            names[:] = [name for name in names if name not in _GENERATED_PARTS and not name.endswith(".egg-info")]
            base = Path(directory)
            for filename in filenames:
                path = base / filename
                relative = self.relative(path)
                if not any(part in _GENERATED_PARTS for part in relative.parts):
                    yield path

    def dependency_owner(self, distribution: str) -> OwnershipClass:
        normalized = distribution.casefold().replace("_", "-")
        if normalized in self.production_dependencies:
            return OwnershipClass.PRODUCTION
        if normalized in self.offline_dependencies:
            return OwnershipClass.OFFLINE
        return OwnershipClass.REPOSITORY

    def dependency_rules(self) -> tuple[DependencyRule, ...]:
        production = tuple(
            DependencyRule(
                distribution=name, ownership=OwnershipClass.PRODUCTION, reason="declared production runtime capability"
            )
            for name in sorted(self.production_dependencies)
        )
        offline = tuple(
            DependencyRule(
                distribution=name, ownership=OwnershipClass.OFFLINE, reason="offline or repository-only tooling"
            )
            for name in sorted(self.offline_dependencies)
        )
        return production + offline


def validate_ownership(authority: OwnershipAuthority) -> tuple[BoundaryViolation, ...]:
    """Return causal failures for every relevant path without exactly one rule."""

    violations: list[BoundaryViolation] = []
    for path in authority.iter_relevant_files():
        relative = authority.relative(path)
        matches = authority.matching_rules(relative)
        if len(relative.parts) == 1 or len(matches) == 1:
            continue
        kind = ViolationKind.UNMATCHED_OWNERSHIP if not matches else ViolationKind.AMBIGUOUS_OWNERSHIP
        violations.append(
            BoundaryViolation(
                kind=kind,
                root="ownership",
                path=(relative.as_posix(),),
                detail=f"matched rules: {[rule.rule_id for rule in matches]}",
            )
        )
    return tuple(violations)
