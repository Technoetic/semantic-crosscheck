"""crosscheck.toml: the single source of truth for every stage.

The agent edits this file, never the generated SQL/YAML. Validation errors raise StageError(exit 2) and
name the offending entry (config_ref) so failures can be traced back to the configuration.

Credentials never live here: the *_dsn_env keys hold the NAME of an environment variable. A DSN pasted into one of
them is refused without repeating it, because messages reach results, reports and the agent's console. Numbers are
type-checked here so a wrong type is a configuration error naming its entry, not a crash in a later stage.
"""

import datetime
import re
import tomllib
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path, PureWindowsPath

from . import astra_spec, evidence, ident
from . import parameter_pairs
from .result import EXIT_CONFIG, StageError

AGGS = ("sum", "count", "min", "max")
DEFINED_KINDS = ("has_child", "has_parent", "contains_class", "class_with_child", "class_used_as_part")
STRATA = ("top", "mid", "leaf", "leaf_parent", "deep", "shared", "empty")
CUBE_VERSION = "1.8.41"           # the adapter's package-lock and native hashes are pinned to this release
PAIR_KEY_CAP = 2000              # keys per V3 pair query (shape_q: the sample and chunk size); the least budget
TABLES = ("version", "source", "entities", "hierarchies", "shapes", "measures", "ontology", "cube", "verify", "gold",
          "semantic_preflight", "data_rules", "decisions", "prior_insights", "findings", "claims", "universes", "census",
          "challenge", "pairs")
DATA_RULES_KEYS = ("file", "views", "require_examples", "max_export_rows", "max_rule_rows")
DATA_RULES_MAX_ROWS = 2000000    # upper bound of max_export_rows and max_rule_rows
EXPECT_SOURCES = ("authored", "captured")
GOLD_OBSERVATION = ("disclose", "require")   # verify.gold_observation: disclosure only (default) or check statuses
DOCTOR_OBSERVATION = ("disclose", "require") # verify.doctor_observation: optional disclosure (default) or required in report
EXPECT_KEYS = ("source", "spec", "params", "rows", "partial", "fixture_sha256", "spec_source")
NULL_CELL = {"null": True}       # TOML has no NULL: an expected cell written { null = true } is SQL NULL
_SCALARS = (str, int, float, datetime.date, datetime.time)   # bool is an int and datetime a date: both accepted
_MEMBER = re.compile(r"^[a-z_][a-z0-9_]{0,62}\.[a-z_][a-z0-9_]{0,62}$")
_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _err(ref: str, msg: str):
    raise StageError(f"crosscheck.toml [{ref}]: {msg}", EXIT_CONFIG)


def _int(ref: str, v, lo: int | None = None, hi: int | None = None) -> int:
    """An integer setting (booleans and floats refused) within [lo, hi]."""
    if lo is not None and hi is not None:
        want = f"an integer {lo}..{hi}"
    else:
        want = "an integer" + (f" >= {lo}" if lo is not None else "")
    if isinstance(v, bool) or not isinstance(v, int):
        _err(ref, f"must be {want} (got {type(v).__name__})")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        _err(ref, f"must be {want}")
    return v


def _env_name(ref: str, v) -> str:
    """The name of the environment variable holding a DSN; the value itself is never echoed (it may be a DSN)."""
    if isinstance(v, str) and _ENV_NAME.fullmatch(v):
        return v
    looks = isinstance(v, str) and ("://" in v or "@" in v)
    _err(ref, "must be the NAME of an environment variable that holds the DSN, for example \"SXC_PG_DSN\""
              + (" (the value looks like a DSN: move it into that environment variable)" if looks else ""))


def _credentials(raw: dict):
    for section in ("source", "cube"):
        table = raw.get(section, {})
        for k in table if isinstance(table, dict) else ():
            if "password" in k.lower() or k.lower() == "dsn":
                _err(f"{section}.{k}", "credentials are never stored in the config: put the DSN in an environment "
                                       "variable and set dsn_env to the NAME of that variable, for example "
                                       "dsn_env = \"SXC_PG_DSN\"")


def _top_level(raw: dict):
    if "output" in raw:
        _err("output", "the [output] table was removed (output.show_rows was never implemented): delete it")
    unknown = sorted(set(raw) - set(TABLES))
    if unknown:
        _err(unknown[0], f"unknown top-level key (expected {', '.join(TABLES)})")


def _known_keys(table: dict, allowed: tuple[str, ...], ref: str):
    """Reject unimplemented options without echoing values or arbitrary quoted key text."""
    if not isinstance(table, dict):
        _err(ref, "must be a table")
    if set(table) - set(allowed):
        _err(ref, f"unknown configuration key (allowed: {', '.join(allowed)})")


def _decimal(ref: str, v) -> Decimal:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        _err(ref, f"bound must be a number, got {v!r}")
    try:
        return Decimal(str(v))
    except InvalidOperation:
        _err(ref, f"bound must be a number, got {v!r}")


@dataclass
class Source:
    dsn_env: str = "SXC_PG_DSN"
    owner_dsn_env: str = "SXC_PG_OWNER_DSN"
    schemas: list = field(default_factory=list)
    output_schema: str = "sxc_out"
    statement_timeout_ms: int = 60000
    data_revision_sql_file: str = ""  # optional query returning exactly one nonempty text revision
    runtime_evidence: bool = False  # opt in to actual full-pipeline runtime boundary probes


@dataclass
class Entity:
    name: str
    table: str
    key: list


@dataclass
class Hierarchy:
    name: str
    edge: str          # entity holding parent/child rows
    node: str          # entity whose (single-column) key identifies nodes
    parent: str
    child: str
    quantity: str
    max_depth: int = 32
    on_cycle: str = "error"   # error | report
    decision: str = ""        # optional ASTRA decision selection "<decision>.<option>"


@dataclass
class Shape:
    id: str
    target: str
    path: str = ""
    class_: str = ""                 # referential: value must be a key of this entity
    min_exclusive: object = None     # Decimal after validation
    min_inclusive: object = None
    max_inclusive: object = None
    sql_violation: str = ""          # trusted SQL predicate over alias t; listed in reports as trusted SQL
    severity: str = "violation"      # violation | warning
    fk_ddl: str = "none"             # none | review_only (written to a file, never executed)
    decision: str = ""               # optional ASTRA decision selection "<decision>.<option>"


@dataclass
class Measure:
    name: str
    entity: str
    column: str
    agg: str
    by: str                          # grain column (values are node keys)
    filter: dict = field(default_factory=dict)              # exact match on raw values
    filter_normalized: dict = field(default_factory=dict)   # match on upper(btrim(col)); values must be upper/trimmed
    date_column: str = ""            # row-level cube with a time dimension (for date-window queries)
    closure_join: str = ""           # "" | "ancestor" | "descendant": join this measure to the closure cube
    node: str = ""                   # entity whose key `by` refers to (default: the node entity of the only hierarchy)
    decision: str = ""               # optional ASTRA decision selection "<decision>.<option>"


@dataclass
class Defined:
    name: str
    kind: str
    cls: str = ""


@dataclass
class Ontology:
    iri: str = "https://example.org/sxc#"
    hierarchy: str = ""
    class_column: str = ""
    classes: dict = field(default_factory=dict)        # column value -> OWL class name
    no_children: list = field(default_factory=list)    # column values whose items may not have children (axioms)
    defined: list = field(default_factory=list)


@dataclass
class Param:
    name: str
    strata: list = field(default_factory=list)   # hierarchy strata (STRATA) sampled from node ids
    values_of: str = ""                          # "entity.column": every distinct non-null value
    values: list = field(default_factory=list)   # explicit values
    hierarchy: str = ""                          # for strata (default: the only hierarchy)


@dataclass
class Expect:
    """One [[gold.expect]] case: literal expected rows of the gold query on a dedicated fixture (the expect stage)."""
    source: str                    # authored (written from the specification named by spec) | captured (from a run)
    rows: list                     # expected output rows keyed by gold column; a NULL cell is None
    spec: str = ""                 # where in the business specification the rows come from (required when authored)
    params: dict = field(default_factory=dict)   # the gold query's parameter values for this case
    partial: bool = False          # compare only the columns the rows name (every key column among them)
    fixture_sha256: str = ""       # optional pin: expect:fixture's fixture_sha256 of the fixture the rows were written for
    spec_source: object = None     # optional authored opaque-byte source binding (knowledge_sources.SourceBinding)


@dataclass
class Gold:
    id: str
    sql: str                       # path relative to the config file
    key: list                      # gold column(s) forming a unique row key ("key" may be a string in TOML)
    cube_query: dict = field(default_factory=dict)
    map: dict = field(default_factory=dict)            # every gold column -> Cube member
    zero_if_null: list = field(default_factory=list)   # gold columns the gold SQL coalesces to 0 (Cube null counts as 0)
    params: dict = field(default_factory=dict)         # param name -> Param (at most one swept parameter)
    param_sets: list = field(default_factory=list)     # explicit list of {param: value} dicts (multi-parameter queries)
    expect: list = field(default_factory=list)         # [[gold.expect]] cases (Expect), checked only by the expect stage
    pair_domain: dict | None = None                    # independent finite domain for V2 pair coverage
    decision: str = ""                                 # optional ASTRA decision selection "<decision>.<option>"

    def sql_path(self, cfg: "Config") -> Path:
        return cfg.base_dir() / self.sql


@dataclass
class Cube:
    version: str = CUBE_VERSION
    port: int = 0                  # 0 = ephemeral port chosen by the adapter
    dsn_env: str = ""              # default: source.dsn_env (sessions are forced read-only)
    startup_timeout_s: int = 90
    query_timeout_s: int = 120


@dataclass
class Verify:
    sweep_k: int = 40              # parameter values per gold query, spread over its strata
    seed: int = 7                  # deterministic sampling
    mutation_operators: object = "default"   # "default" or a list of operator names
    mutant_bindings: int = 3       # bindings per stratum replayed against each mutant
    mutant_max_items: int = 10000  # logical suite items per mutant, including pair chunks and NULL groups
    mutant_observation: str = "first"  # "all": observe later items without changing the first non-pass verdict
    shacl_max_rows: int = 200000
    owl_max_individuals: int = 50000
    pair_key_budget: int = PAIR_KEY_CAP   # keys a V3 pair test may compare in full, in chunks of PAIR_KEY_CAP
    shacl_pairs: bool = False      # opt-in: compare sql_violation t.<a> <op> t.<b> with SHACL property pairs
    existence_witness: bool = False       # opt-in v3w:pair_witness checks of sampled and chunked pair tests
    accepted_gaps: list = field(default_factory=list)   # elements, facets or V4 check ids with known gaps (evidence)
    gold_observation: str = "disclose"    # "require" (opt-in): missing authored evidence changes check statuses
    doctor_observation: str = "disclose"  # "require" (opt-in): report requires a current passing doctor result
    gold_lineage: dict | None = None      # optional declared local view definitions and trusted base relations


@dataclass
class SemanticPreflight:
    contract: str
    plan: str

    def paths(self, cfg: "Config") -> tuple[Path, Path]:
        return tuple(cfg.base_dir() / value for value in (self.contract, self.plan))


def _relative_file(ref: str, value) -> None:
    """A sidecar file named relative to the config: refuse platform-specific absolute paths on every host, URI
    schemes, traversal, empty segments and control characters."""
    parts = value.replace("\\", "/").split("/") if isinstance(value, str) else []
    if (not parts or not value.strip() or any(part in ("", ".", "..") for part in parts)
            or any(ord(char) < 32 for char in value) or ":" in value
            or PureWindowsPath(value).anchor or Path(value).is_absolute()):
        _err(ref, "must be a nonempty relative file path without traversal")


def _semantic_preflight(raw) -> SemanticPreflight:
    _known_keys(raw, ("contract", "plan"), "semantic_preflight")
    for key in ("contract", "plan"):
        _relative_file(f"semantic_preflight.{key}", raw.get(key))
    return SemanticPreflight(raw["contract"], raw["plan"])


@dataclass
class DataRules:
    """[data_rules]: the typed rule file of the data-rules stage (data_rules.py) and its budgets."""
    file: str                      # relative to the config, like the [semantic_preflight] sidecars
    views: bool = True             # build creates v_rule_<id> and v_rules_subjects; data-rules certifies them
    require_examples: bool = True  # a rule without [[rule.example]] leaves its example check not_run
    max_export_rows: int = 200000  # rows the Python evaluation may export, all entities together
    max_rule_rows: int = 200000    # output rows one compiled rule may return

    def path(self, cfg: "Config") -> Path:
        return cfg.base_dir() / self.file


def _census(raw) -> dict:
    _known_keys(raw, ("exclude",), "census")
    exclude = raw.get("exclude", [])
    if not isinstance(exclude, list) or len(exclude) > 256 or not all(
            isinstance(p, str) and p.strip() and len(p) <= 256 and "\x00" not in p for p in exclude):
        _err("census.exclude", "use a list of at most 256 non-empty pattern strings")
    return {"exclude": list(exclude)}


def _claims_sources(raw):
    if not isinstance(raw, dict):
        _err("claims", "must be a table with sources = []")
    _known_keys(raw, ("sources", "editions"), "claims")
    return astra_spec.validate_claim_sources(raw.get("sources", []))


@dataclass
class Challenge:
    """[challenge] (v0.62.0, opt-in): an independently authored challenge spec pinned by file hash."""
    spec: str = ""              # configuration-relative path of challenge.toml
    sha256: str = ""            # 64 lowercase hex digits of the pinned spec bytes


def _challenge(raw) -> Challenge:
    _known_keys(raw, ("spec", "sha256"), "challenge")
    if not isinstance(raw, dict):
        _err("challenge", "must be a table with spec and sha256")
    spec = raw.get("spec", "")
    _relative_file("challenge.spec", spec)
    pin = raw.get("sha256", "")
    if not isinstance(pin, str) or not re.fullmatch(r"[0-9a-f]{64}", pin):
        _err("challenge.sha256", "must be 64 lowercase hexadecimal digits")
    return Challenge(spec=spec, sha256=pin)


@dataclass
class Pairs:
    """[pairs] (v0.62.0, opt-in): paired artifact source_id cross binding."""
    bind: bool = False


def _pairs(raw) -> Pairs:
    _known_keys(raw, ("bind",), "pairs")
    if not isinstance(raw, dict):
        _err("pairs", "must be a table with bind")
    bind = raw.get("bind", False)
    if type(bind) is not bool:
        _err("pairs.bind", "must be a boolean (true or false)")
    return Pairs(bind=bind)


def _data_rules(raw) -> DataRules:
    _known_keys(raw, DATA_RULES_KEYS, "data_rules")
    if "file" not in raw:
        _err("data_rules.file", "is required: the rule file, relative to this configuration")
    _relative_file("data_rules.file", raw["file"])
    rules = DataRules(**raw)
    for key in ("views", "require_examples"):
        if type(getattr(rules, key)) is not bool:
            _err(f"data_rules.{key}", "must be a boolean (true or false)")
    for key in ("max_export_rows", "max_rule_rows"):
        _int(f"data_rules.{key}", getattr(rules, key), 1, DATA_RULES_MAX_ROWS)
    return rules


@dataclass
class Config:
    path: Path
    version: int
    source: Source
    entities: dict
    hierarchies: dict
    shapes: list
    measures: dict
    ontology: Ontology
    cube: Cube
    gold: list
    verify: Verify
    semantic_preflight: SemanticPreflight | None = None
    data_rules: DataRules | None = None
    decisions: dict = field(default_factory=dict)       # ASTRA [decisions.<id>] (astra_spec.Decision)
    prior_insights: list = field(default_factory=list)  # ASTRA [[prior_insights]] (astra_spec.Claim)
    findings: list = field(default_factory=list)        # ASTRA [[findings]] (astra_spec.Claim)
    claim_sources: list = field(default_factory=list)   # [[claims.sources]] (astra_spec.ClaimSource)
    universes: dict = field(default_factory=dict)       # ASTRA [universes.<id>] (astra_spec.Universe)
    census: dict | None = None                          # [census] exclude patterns
    claim_editions: list = field(default_factory=list)  # [[claims.editions]] (astra_spec.ClaimEdition)
    challenge: Challenge | None = None                  # [challenge] pinned independent spec
    pairs: Pairs | None = None                          # [pairs] source_id cross binding

    def entity(self, name: str, ref: str) -> Entity:
        if name not in self.entities:
            _err(ref, f"unknown entity {name!r}")
        return self.entities[name]

    def base_dir(self) -> Path:
        return self.path.parent

    def hierarchy(self, name: str = "", ref: str = "hierarchy") -> Hierarchy:
        """Named hierarchy, or the only one when name is empty."""
        if name:
            if name not in self.hierarchies:
                _err(ref, f"unknown hierarchy {name!r}")
            return self.hierarchies[name]
        if len(self.hierarchies) != 1:
            _err(ref, "name the hierarchy (the config has zero or several)")
        return next(iter(self.hierarchies.values()))

    def cube_dsn_env(self) -> str:
        return self.cube.dsn_env or self.source.dsn_env


def _filter_values(ref: str, flt: dict, normalized: bool):
    for col, vals in flt.items():
        ident.check(col)
        if not isinstance(vals, list) or not vals:
            _err(ref, f"filter {col!r} needs a non-empty list of values")
        for v in vals:
            if isinstance(v, bool) or not isinstance(v, (str, int)):
                _err(ref, f"filter {col!r}: values must be strings or integers")
            if normalized and (not isinstance(v, str) or v != v.strip().upper()):
                _err(ref, f"filter_normalized {col!r}: values must be upper-case and trimmed ({v!r})")


def _member(ref: str, m) -> str:
    if not isinstance(m, str) or not _MEMBER.fullmatch(m):
        _err(ref, f"bad Cube member {m!r} (use cube.member)")
    return m


def _expect_cases(ref: str, gg: Gold, raw) -> list:
    """The [[gold.expect]] cases of one gold entry. Messages name keys and positions, never values: parameters and
    rows are expected row values."""
    if not isinstance(raw, list):
        _err(ref, "expect must be an array of tables ([[gold.expect]])")
    bindings = [set(gg.params)] if gg.params else [set(ps) for ps in gg.param_sets]
    cases = []
    for j, e in enumerate(raw):
        cref = f"{ref} expect[{j}]"
        _known_keys(e, EXPECT_KEYS, cref)
        if e.get("source") not in EXPECT_SOURCES:
            _err(cref, 'source is required: "authored" (rows written from the business specification named by spec) '
                       'or "captured" (rows taken from an earlier run)')
        spec = e.get("spec", "")
        if not isinstance(spec, str):
            _err(cref, "spec must be a string")
        if e["source"] == "authored" and not spec.strip():
            _err(cref, "an authored case needs spec: where in the business specification its rows come from")
        partial = e.get("partial", False)
        if type(partial) is not bool:
            _err(cref, "partial must be a boolean (true or false)")
        params = e.get("params", {})
        if not isinstance(params, dict):
            _err(cref, "params must be a table of the gold query's parameter values")
        if not bindings and params:
            _err(cref, "the gold query has no parameters: remove params")
        if bindings and set(params) not in bindings:
            names = ", ".join(sorted(bindings[0]))
            _err(cref, f"params must bind exactly the gold query's parameters ({names})" if gg.params else
                       f"params must name the same parameters as an entry of param_sets ({names})")
        if not all(isinstance(v, _SCALARS) for v in params.values()):
            _err(cref, "params values must be strings, numbers, booleans, dates or times")
        if "rows" not in e:
            _err(cref, "rows is required (rows = [] expects no rows)")
        pin = e.get("fixture_sha256", "")
        if not isinstance(pin, str) or (pin and not re.fullmatch(r"[0-9a-f]{64}", pin)):
            _err(cref, "fixture_sha256 must be the 64 lowercase hexadecimal digits of expect:fixture's fixture_sha256")
        spec_source = None
        if 'spec_source' in e:
            from .knowledge_sources import validate_spec_source
            if e['source'] != 'authored':
                _err(cref, 'spec_source is supported only for authored cases')
            spec_source = validate_spec_source(e['spec_source'], cref)
        cases.append(Expect(source=e["source"], rows=_expect_rows(cref, gg, e["rows"], partial), spec=spec,
                            params=dict(params), partial=partial, fixture_sha256=pin, spec_source=spec_source))
    return cases


def _expect_rows(cref: str, gg: Gold, rows, partial: bool) -> list:
    """Expected rows with { null = true } cells as None. Duplicate keys are refused as written; keys that are equal
    only in canonical form (1 and "1") make the comparison fail instead."""
    if not isinstance(rows, list):
        _err(cref, "rows must be an array of tables keyed by gold columns (possibly empty)")
    columns, named, out = set(gg.map), None, []
    for r, row in enumerate(rows):
        rref = f"{cref} rows[{r}]"
        if not isinstance(row, dict):
            _err(rref, "must be a table keyed by gold columns")
        if set(row) - columns:
            _err(rref, "names a column that is not a gold column (the keys of gold.map)")
        if partial:
            named = set(row) if named is None else named
            if set(row) != named:
                _err(rref, "a partial case names the same columns in every row")
        elif set(row) != columns:
            _err(rref, f"column {sorted(columns - set(row))[0]!r} is missing: a case lists every gold column "
                       "unless partial = true")
        cells = {}
        for col, v in row.items():
            if isinstance(v, dict):
                if set(v) != {"null"} or v["null"] is not True:   # not v != NULL_CELL: 1 == 1.0 == True
                    _err(rref, f"column {col!r}: the only table value is {{ null = true }} (SQL NULL)")
                if col in gg.zero_if_null:
                    _err(rref, f"column {col!r} is in zero_if_null: the gold SQL coalesces it to 0, so it cannot "
                               "expect NULL")
                v = None
            elif not isinstance(v, _SCALARS):
                _err(rref, f"column {col!r}: values must be strings, numbers, booleans, dates or times, or "
                           "{ null = true }")
            cells[col] = v
        out.append(cells)
    if named is not None and set(gg.key) - named:
        _err(cref, f"a partial case must name every key column ({sorted(set(gg.key) - named)[0]!r} is missing)")
    seen = {}
    for r, row in enumerate(out):
        k = tuple((type(row[c]).__name__, row[c]) for c in gg.key)
        if k in seen:
            _err(cref, f"rows[{seen[k]}] and rows[{r}] have the same key")
        seen[k] = r
    return out


def load_data_rules(cfg: Config, out: str | Path | None = None):
    """The validated rule file of [data_rules] (a data_rules.RuleFile). A missing [data_rules] table or an invalid
    rule file is a configuration error (exit 2) whose message names positions, never constants. With out (the
    stage's output directory), a rule file inside it is refused."""
    from . import data_rules
    if cfg.data_rules is None:
        _err("data_rules", "is not configured: add [data_rules] with file = \"data-rules.toml\"")
    try:
        return data_rules.load(cfg, out)
    except data_rules.RuleSpecError as e:
        raise StageError(str(e), EXIT_CONFIG) from None


def load(path: str | Path) -> Config:
    """Parse and validate crosscheck.toml. Every malformed entry is a configuration error (exit 2), including
    those found by ident.check, a missing required key or a value of the wrong shape."""
    try:
        return _load(path)
    except KeyError as e:
        raise StageError(f"crosscheck.toml: missing required key {e.args[0]!r}", EXIT_CONFIG) from e
    except (ident.IdentError, TypeError, ValueError, AttributeError) as e:
        raise StageError(f"crosscheck.toml: {e}", EXIT_CONFIG) from e


def loads(raw: bytes, path: str | Path) -> Config:
    """Validate captured UTF-8 configuration bytes without rereading the TOML.

    The path selects the configuration's identity and relative-file base; the
    TOML file need not exist. Gold SQL existence checks remain metadata-only.
    Byte limits and observation of changing inputs belong to the caller.
    """
    if not isinstance(raw, bytes):
        raise StageError("crosscheck.toml: captured input must be bytes", EXIT_CONFIG)
    try:
        return _parse(raw.decode("utf-8-sig"), Path(path))
    except KeyError as e:
        raise StageError(f"crosscheck.toml: missing required key {e.args[0]!r}", EXIT_CONFIG) from e
    except (ident.IdentError, TypeError, ValueError, AttributeError) as e:
        raise StageError(f"crosscheck.toml: {e}", EXIT_CONFIG) from e


def _load(path: str | Path) -> Config:
    p = Path(path)
    if not p.is_file():
        raise StageError(f"config not found: {p.name}", EXIT_CONFIG)
    return _parse(p.read_text(encoding="utf-8-sig"), p)   # editors and PowerShell 5.1 write a BOM


def _parse(text: str, p: Path) -> Config:
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise StageError(f"crosscheck.toml: {e}", EXIT_CONFIG) from e
    if raw.get("version") != 1:
        _err("version", "only version = 1 is supported")
    _top_level(raw)
    _credentials(raw)
    try:
        src = Source(**raw.get("source", {}))
    except TypeError as e:
        _err("source", str(e))
    _env_name("source.dsn_env", src.dsn_env)
    _env_name("source.owner_dsn_env", src.owner_dsn_env)
    if not isinstance(src.data_revision_sql_file, str):
        _err("source.data_revision_sql_file", "must be a SQL file name or an empty string")
    if type(src.runtime_evidence) is not bool:
        _err("source.runtime_evidence", "must be a boolean (true or false)")
    _int("source.statement_timeout_ms", src.statement_timeout_ms, 1000)
    if not isinstance(src.schemas, list) or not src.schemas:
        _err("source.schemas", "list the source schemas")
    for s in src.schemas + [src.output_schema]:
        ident.check(s)
    if src.output_schema in src.schemas:
        _err("source.output_schema", "the output schema must differ from the source schemas")

    entities = {}
    for name, e in raw.get("entities", {}).items():
        ref = f"entities.{name}"
        ident.check(name)
        _known_keys(e, ("table", "key"), ref)
        if not e.get("key"):
            _err(ref, "key is required")
        schema, _t = ident.split(e["table"])
        if schema not in src.schemas:
            _err(ref, f"table schema {schema!r} is not listed in source.schemas")
        for k in e["key"]:
            ident.check(k)
        entities[name] = Entity(name, e["table"], list(e["key"]))

    try:
        cube = Cube(**raw.get("cube", {}))
        verify = Verify(**raw.get("verify", {}))
    except TypeError as e:
        _err("cube/verify", str(e))
    if cube.version != CUBE_VERSION:
        _err("cube.version", f"this release pins Cube {CUBE_VERSION}")
    if cube.dsn_env != "":
        _env_name("cube.dsn_env", cube.dsn_env)
    _int("cube.port", cube.port, 0, 65535)
    _int("cube.startup_timeout_s", cube.startup_timeout_s, 1)
    _int("cube.query_timeout_s", cube.query_timeout_s, 1)
    _int("verify.sweep_k", verify.sweep_k, 1)
    _int("verify.seed", verify.seed)
    _int("verify.mutant_bindings", verify.mutant_bindings, 1)
    _int("verify.mutant_max_items", verify.mutant_max_items, 1)
    if not isinstance(verify.mutant_observation, str) or verify.mutant_observation not in ("first", "all"):
        _err("verify.mutant_observation", 'use "first" or "all"')
    _int("verify.shacl_max_rows", verify.shacl_max_rows, 1)
    _int("verify.owl_max_individuals", verify.owl_max_individuals, 1)
    _int("verify.pair_key_budget", verify.pair_key_budget, PAIR_KEY_CAP)
    if type(verify.shacl_pairs) is not bool:
        _err("verify.shacl_pairs", "must be a boolean (true or false)")
    if type(verify.existence_witness) is not bool:
        _err("verify.existence_witness", "must be a boolean (true or false)")
    if not isinstance(verify.gold_observation, str) or verify.gold_observation not in GOLD_OBSERVATION:
        _err("verify.gold_observation", 'use "disclose" or "require"')
    if not isinstance(verify.doctor_observation, str) or verify.doctor_observation not in DOCTOR_OBSERVATION:
        _err("verify.doctor_observation", 'use "disclose" or "require"')
    if verify.gold_lineage is not None:
        ref = "verify.gold_lineage"
        _known_keys(verify.gold_lineage, ("ddl", "base_tables", "check_deployed"), ref)
        if type(verify.gold_lineage.get("check_deployed", False)) is not bool:
            _err(ref + ".check_deployed", "must be true or false")
        ddl = verify.gold_lineage.get("ddl")
        _relative_file(ref + ".ddl", ddl)
        if not ddl.lower().endswith(".sql"):
            _err(ref + ".ddl", "must name a local SQL file")
        tables = verify.gold_lineage.get("base_tables")
        if not isinstance(tables, list) or len(tables) > 256:
            _err(ref + ".base_tables", "use a list of at most 256 qualified table names")
        try:
            for table in tables:
                if not isinstance(table, str):
                    raise ValueError()
                ident.qualified(table)
            if len(set(tables)) != len(tables):
                raise ValueError()
        except ValueError:
            _err(ref + ".base_tables", "use distinct schema-qualified base table names")
    ops = verify.mutation_operators
    if ops != "default" and not (isinstance(ops, list) and all(isinstance(op, str) for op in ops)):
        _err("verify.mutation_operators", 'use "default" or a list of operator names')

    cfg = Config(p.resolve(), 1, src, entities, {}, [], {}, Ontology(), cube, [], verify)
    if "semantic_preflight" in raw:
        cfg.semantic_preflight = _semantic_preflight(raw["semantic_preflight"])
    if "data_rules" in raw:
        cfg.data_rules = _data_rules(raw["data_rules"])
    if "census" in raw:
        cfg.census = _census(raw["census"])
    if "decisions" in raw:
        cfg.decisions = astra_spec.validate_decisions(raw["decisions"])
    editions_raw = None
    if "claims" in raw:
        cfg.claim_sources = _claims_sources(raw["claims"])
        editions_raw = raw["claims"].get("editions")
    sources_by_id = {s.id: s for s in cfg.claim_sources}
    if "prior_insights" in raw:
        cfg.prior_insights = astra_spec.validate_claims("prior_insights", raw["prior_insights"], sources_by_id)
    if "findings" in raw:
        cfg.findings = astra_spec.validate_claims("findings", raw["findings"], sources_by_id)
    all_claims = [*cfg.prior_insights, *cfg.findings]
    astra_spec.validate_claim_graph(all_claims)
    if editions_raw is not None:
        cfg.claim_editions = astra_spec.validate_editions(editions_raw, all_claims)
    if "challenge" in raw:
        cfg.challenge = _challenge(raw["challenge"])
    if "pairs" in raw:
        cfg.pairs = _pairs(raw["pairs"])

    for name, h in raw.get("hierarchies", {}).items():
        ref = f"hierarchies.{name}"
        ident.check(name)
        try:
            hh = Hierarchy(name=name, **h)
        except TypeError as e:
            _err(ref, str(e))
        cfg.entity(hh.edge, ref)
        node = cfg.entity(hh.node, ref)
        if len(node.key) != 1:
            _err(ref, "the node entity needs a single-column key")
        for c in (hh.parent, hh.child, hh.quantity):
            ident.check(c)
        if hh.on_cycle not in ("error", "report"):
            _err(ref, "on_cycle must be error or report")
        _int(f"{ref}.max_depth", hh.max_depth, 1, 64)
        if hh.decision:
            astra_spec.decision_ref(f"{ref}.decision", hh.decision, cfg.decisions)
        cfg.hierarchies[name] = hh

    seen = set()
    for i, s in enumerate(raw.get("shapes", [])):
        s = dict(s)
        if "class" in s:
            s["class_"] = s.pop("class")
        try:
            sh = Shape(**s)
        except TypeError as e:
            _err(f"shapes[{i}]", str(e))
        ref = f"shapes[{i}] {sh.id}"
        ident.check(sh.id)
        ident.check("v_shape_" + sh.id)
        if sh.id in seen:
            _err(ref, "duplicate shape id")
        seen.add(sh.id)
        cfg.entity(sh.target, ref)
        if sh.path:
            ident.check(sh.path)
        for b in ("min_exclusive", "min_inclusive", "max_inclusive"):
            if getattr(sh, b) is not None:
                if not sh.path:
                    _err(ref, f"{b} needs path")
                setattr(sh, b, _decimal(ref, getattr(sh, b)))
        if sh.class_:
            target_cls = cfg.entity(sh.class_, ref)
            if not sh.path:
                _err(ref, "class needs path")
            if len(target_cls.key) != 1:
                _err(ref, "class entity needs a single-column key")
        if not (sh.class_ or sh.sql_violation or sh.min_exclusive is not None or sh.min_inclusive is not None or sh.max_inclusive is not None):
            _err(ref, "a shape needs class, a bound, or sql_violation")
        if sh.severity not in ("violation", "warning") or sh.fk_ddl not in ("none", "review_only"):
            _err(ref, "bad severity or fk_ddl")
        if sh.fk_ddl == "review_only" and not sh.class_:
            _err(ref, "fk_ddl needs class")
        if sh.decision:
            astra_spec.decision_ref(f"{ref}.decision", sh.decision, cfg.decisions)
        cfg.shapes.append(sh)

    for name, m in raw.get("measures", {}).items():
        ref = f"measures.{name}"
        ident.check(name)
        ident.check("m_" + name)
        try:
            mm = Measure(name=name, **m)
        except TypeError as e:
            _err(ref, str(e))
        cfg.entity(mm.entity, ref)
        for c in [mm.column, mm.by] + ([mm.date_column] if mm.date_column else []):
            ident.check(c)
        _filter_values(ref, mm.filter, False)
        _filter_values(ref, mm.filter_normalized, True)
        if set(mm.filter) & set(mm.filter_normalized):
            _err(ref, "a column cannot be in both filter and filter_normalized")
        if mm.agg not in AGGS:
            _err(ref, f"agg must be one of {AGGS}")
        if mm.closure_join not in ("", "ancestor", "descendant"):
            _err(ref, "closure_join must be '', ancestor or descendant")
        if mm.closure_join and mm.date_column:
            _err(ref, "a dated (row-level) measure cannot be joined to the closure")
        if not mm.node and len(cfg.hierarchies) == 1:
            mm.node = next(iter(cfg.hierarchies.values())).node
        if mm.node:
            cfg.entity(mm.node, ref)
        if mm.closure_join and len(cfg.hierarchies) != 1:
            _err(ref, "closure_join needs exactly one hierarchy")
        if mm.decision:
            astra_spec.decision_ref(f"{ref}.decision", mm.decision, cfg.decisions)
        cfg.measures[name] = mm

    o = raw.get("ontology", {})
    if o:
        _known_keys(o, ("iri", "hierarchy", "class_column", "classes", "no_children", "defined"), "ontology")
        ont = Ontology(iri=o.get("iri", Ontology.iri), hierarchy=o.get("hierarchy", ""), class_column=o.get("class_column", ""),
                       classes=dict(o.get("classes", {})), no_children=list(o.get("no_children", [])))
        if not ont.hierarchy or ont.hierarchy not in cfg.hierarchies:
            _err("ontology.hierarchy", f"unknown hierarchy {ont.hierarchy!r}")
        if not re.match(r"^https?://[^\s<>\"{}|\\^`]+[#/]$", ont.iri):
            _err("ontology.iri", "iri must be an http(s) IRI ending with # or /")
        if ont.class_column:
            ident.check(ont.class_column)
        for cname in ont.classes.values():
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", cname):
                _err("ontology.classes", f"bad OWL class name {cname!r}")
        if len(set(ont.classes.values())) != len(ont.classes):
            _err("ontology.classes", "OWL class names must be distinct")
        for v in ont.no_children:
            if v not in ont.classes:
                _err("ontology.no_children", f"{v!r} is not a key of ontology.classes")
        if len(set(ont.no_children)) != len(ont.no_children):
            _err("ontology.no_children", "list each class value at most once")
        for j, d in enumerate(o.get("defined", [])):
            _known_keys(d, ("name", "kind", "class"), f"ontology.defined[{j}]")
            dd = Defined(name=d["name"], kind=d["kind"], cls=d.get("class", ""))
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", dd.name) or dd.name in ont.classes.values():
                _err(f"ontology.defined[{j}]", f"bad or duplicate defined class name {dd.name!r}")
            if dd.kind not in DEFINED_KINDS:
                _err(f"ontology.defined[{j}]", f"kind must be one of {DEFINED_KINDS}")
            if dd.kind in ("contains_class", "class_with_child", "class_used_as_part") and dd.cls not in ont.classes:
                _err(f"ontology.defined[{j}]", f"class {dd.cls!r} must be a key of ontology.classes")
            ont.defined.append(dd)
        cfg.ontology = ont

    gold_ids = set()
    pair_domains = 0
    for i, g in enumerate(raw.get("gold", [])):
        g = dict(g)
        ref = f"gold[{i}] {g.get('id', '?')}"
        if isinstance(g.get("key"), str):
            g["key"] = [g["key"]]
        params = g.pop("params", {}) or {}
        expects = g.pop("expect", [])
        try:
            gg = Gold(**g)
        except TypeError as e:
            _err(ref, str(e))
        ident.check(gg.id)
        if gg.id in gold_ids:
            _err(ref, "duplicate gold id")
        gold_ids.add(gg.id)
        if not gg.sql_path(cfg).is_file():
            _err(ref, f"gold SQL file not found: {gg.sql}")
        if not gg.key or not gg.map:
            _err(ref, "key and map are required")
        for col, member in gg.map.items():
            ident.check(col)
            _member(ref, member)
        for k in gg.key + gg.zero_if_null:
            if k not in gg.map:
                _err(ref, f"column {k!r} is not in map")
        for sect in ("dimensions", "measures"):
            for m in gg.cube_query.get(sect, []):
                _member(ref, m)
        mapped = set(gg.map.values())
        queried = set(gg.cube_query.get("dimensions", [])) | set(gg.cube_query.get("measures", []))
        if mapped != queried:
            _err(ref, "map must cover exactly the cube_query dimensions and measures")
        for td in gg.cube_query.get("timeDimensions", []):
            _member(ref, td.get("dimension"))
            if td.get("granularity"):
                _err(ref, "timeDimensions with granularity are not supported (use a dateRange filter)")
        for pname, spec in params.items():
            ident.check(pname)
            _known_keys(spec, ("strata", "values_of", "values", "hierarchy"), f"{ref} params.{pname}")
            pp = Param(name=pname, strata=list(spec.get("strata", [])), values_of=spec.get("values_of", ""),
                       values=list(spec.get("values", [])), hierarchy=spec.get("hierarchy", ""))
            given = [bool(pp.strata), bool(pp.values_of), bool(pp.values)]
            if sum(given) != 1:
                _err(f"{ref} params.{pname}", "give exactly one of strata, values_of, values")
            for s in pp.strata:
                if s not in STRATA:
                    _err(f"{ref} params.{pname}", f"unknown stratum {s!r} (one of {STRATA})")
            if pp.strata:
                cfg.hierarchy(pp.hierarchy, f"{ref} params.{pname}")
            if pp.values_of:
                ent, col = (pp.values_of.split(".") + [""])[:2]
                cfg.entity(ent, f"{ref} params.{pname}")
                ident.check(col)
            gg.params[pname] = pp
        if len(gg.params) > 1:
            _err(ref, "sweep one parameter per gold query; use param_sets for several")
        if gg.params and gg.param_sets:
            _err(ref, "use either params or param_sets")
        for ps in gg.param_sets:
            if not isinstance(ps, dict) or not ps:
                _err(ref, "param_sets entries must be non-empty tables")
            for pname in ps:
                ident.check(pname)
        if gg.pair_domain is not None:
            pair_domains += 1
            if pair_domains > parameter_pairs.MAX_DOMAINS:
                _err(ref, "at most eight gold queries may declare a pair_domain")
            parameter_pairs.PairDomain(gg.pair_domain, gg.param_sets)
        gg.expect = _expect_cases(ref, gg, expects)
        if gg.decision:
            astra_spec.decision_ref(f"{ref}.decision", gg.decision, cfg.decisions)
        cfg.gold.append(gg)
    for did, decision in sorted(cfg.decisions.items()):
        for oname, option in sorted(decision.options.items()):
            for path, value in option.overrides.items():
                astra_spec.validate_override_path(f"decisions.{did}.options.{oname}.overrides", cfg, path, value)
    if "universes" in raw:
        cfg.universes = astra_spec.validate_universes(raw["universes"], cfg.decisions)
    _accepted_gaps(cfg)
    return cfg


def with_universe(cfg: Config, universe_id: str) -> tuple[Config, dict]:
    """The effective configuration of one configured universe (inherited option overrides applied)
    and its {id, derived_from, selection_sha256, delta_sha256} descriptor."""
    if universe_id not in cfg.universes:
        _err("universes", f"unknown universe {universe_id!r}")
    info = astra_spec.universe_info(cfg, universe_id)
    selection = astra_spec.resolve_decision_selection(cfg.decisions, cfg.universes, universe_id)
    effective = astra_spec.apply_overrides(cfg, astra_spec.resolve_overrides(cfg.decisions, selection))
    return effective, info


def _accepted_gaps(cfg: Config):
    """verify.accepted_gaps names elements, facets or V4 checks of this configuration (evidence.accepted_names). The
    message gives the position of a bad entry, never the entry."""
    gaps = cfg.verify.accepted_gaps
    if not isinstance(gaps, list) or not all(isinstance(g, str) for g in gaps):
        _err("verify.accepted_gaps", "must be a list of strings")
    known = evidence.accepted_names(cfg)
    for i, g in enumerate(gaps):
        if g not in known:
            _err(f"verify.accepted_gaps[{i}]", "names no measure, hierarchy, ontology.class_column, facet or V4 check "
                                               "(operator and target) of this configuration")
