"""Bounded, offline relation lineage for explicitly supplied PostgreSQL view definitions."""
import json

from . import semantic_preflight, sql_structure

CLEAR = "no_observed_dependency"
UNKNOWN = "unresolved"
GENERATED = "generated_dependency"
STATES = (CLEAR, UNKNOWN, GENERATED)
LIMIT = 64 * 1024
MAX_VIEWS = 64
MAX_DEPTH = 64
MAX_NODES = 10000
# Opaque function bodies are outside the profile. These ordinary built-ins have
# no relational input beyond their arguments under standard PostgreSQL lookup.
BUILTINS = {"sum", "avg", "count", "min", "max", "abs", "lower", "upper", "btrim", "date_trunc"}


def capture(cfg):
    """Return a one-item snapshot so an unavailable file can also be bound."""
    try:
        raw, _ = semantic_preflight._read((cfg.base_dir() / cfg.verify.gold_lineage["ddl"]).absolute())
        return (raw if len(raw) <= LIMIT else None,)
    except (OSError, ValueError, semantic_preflight._Invalid):
        return (None,)


class _Incomplete(ValueError):
    pass


def _statements(parse, text):
    if not text or len(text.encode("utf-8")) > LIMIT:
        raise _Incomplete()
    doc = json.loads(parse(text))
    stmts = doc["stmts"]
    if not 1 <= len(stmts) <= MAX_VIEWS:
        raise _Incomplete()
    return [s["stmt"] for s in stmts]


class Lineage:
    """Parse view definitions once; resolve each gold query with its own traversal budget."""

    def __init__(self, cfg, snapshot, *, check_deployed: bool | None = None):
        self.schema = cfg.source.output_schema
        self.tables = set(cfg.verify.gold_lineage["base_tables"])
        self.parse = sql_structure._parser()
        self.views = {}
        # An opt-in check starts unverified. A failed or skipped catalog read cannot grant credit.
        deployed_on = (bool(cfg.verify.gold_lineage.get("check_deployed"))
                       if check_deployed is None else bool(check_deployed))
        self.deployed = {} if deployed_on else None
        self.ready = False
        try:
            raw, = snapshot
            if self.parse is None or raw is None:
                return
            # A valid empty file represents a deployment with no declared views.
            sql = raw.decode("utf-8-sig")
            for stmt in _statements(self.parse, sql) if sql.strip() else []:
                view = stmt["ViewStmt"]
                target = view["view"]
                name = (target["schemaname"], target["relname"])
                if (target.get("catalogname") or name[0] == self.schema or name in self.views or
                        ".".join(name) in self.tables):
                    raise _Incomplete()
                self.views[name] = view["query"]
            self.ready = True
        except Exception:
            # The optional parser's errors can carry DDL text. Keep them local.
            pass

    def classify(self, sql):
        if not self.ready or sql is None or len(sql) > LIMIT:
            return UNKNOWN
        try:
            from pg8000.native import to_statement
            # Use the same named-parameter conversion as the database driver.
            stmts = _statements(self.parse, to_statement(sql)[0])
            if len(stmts) != 1 or "SelectStmt" not in stmts[0]:
                return UNKNOWN
            return self._query(stmts[0], {}, (), [0], 0)
        except Exception:
            return UNKNOWN

    def direct_relations(self, view):
        """Qualified relation references in one definition, without expanding other views."""
        refs = set()
        try:
            state = self._query(self.views[view], {}, (), [0], 0, refs)
            return refs if state == CLEAR else None
        except (ValueError, TypeError, KeyError):
            return None

    def _relation(self, ref, ctes, path, budget, depth, direct):
        schema, table = ref.get("schemaname"), ref["relname"]
        if ref.get("catalogname"):
            return UNKNOWN
        if schema is None:
            return ctes.get(table, UNKNOWN)
        key = (schema, table)
        if direct is not None:
            direct.add(key)
            return CLEAR
        if schema == self.schema:
            return GENERATED
        if self.deployed is not None and self.deployed.get(key) != "matched":
            raise _Incomplete()
        if key in path:
            return UNKNOWN
        if key in self.views:
            # Charge every use of a view at its actual depth in this gold query.
            return self._query(self.views[key], {}, path + (key,), budget, depth + 1)
        return CLEAR if ".".join(key) in self.tables and "." not in schema and "." not in table else UNKNOWN

    def _query(self, obj, ctes, path, budget, depth, direct=None):
        budget[0] += 1
        if depth > MAX_DEPTH or budget[0] > MAX_NODES:
            raise _Incomplete()
        if not isinstance(obj, (dict, list)):
            return CLEAR
        if isinstance(obj, list):
            children = obj
        elif "RangeVar" in obj:
            return self._relation(obj["RangeVar"], ctes, path, budget, depth, direct)
        elif "SelectStmt" in obj:
            select = obj["SelectStmt"]
            if select.get("intoClause") or select.get("lockingClause"):
                return UNKNOWN
            scope = dict(ctes)
            with_clause = select.get("withClause", {})
            if with_clause.get("recursive"):
                return UNKNOWN
            for wrapped in with_clause.get("ctes", []):
                cte = wrapped["CommonTableExpr"]
                if "SelectStmt" not in cte["ctequery"]:
                    return UNKNOWN
                scope[cte["ctename"]] = self._query(cte["ctequery"], scope, path, budget, depth + 1, direct)
            return self._query([value for key, value in select.items() if key != "withClause"],
                               scope, path, budget, depth + 1, direct)
        else:
            if any(tag in obj for tag in ("RangeFunction", "RangeTableFunc", "JsonTable", "RangeTableSample",
                                          "InsertStmt", "UpdateStmt", "DeleteStmt", "MergeStmt")):
                return UNKNOWN
            if "FuncCall" in obj:
                name = [part["String"]["sval"] for part in obj["FuncCall"]["funcname"]]
                if not (len(name) == 1 or len(name) == 2 and name[0] == "pg_catalog") or name[-1] not in BUILTINS:
                    return UNKNOWN
            children = obj.values()
        result = CLEAR
        for child in children:
            state = self._query(child, ctes, path, budget, depth + 1, direct)
            # Visit sibling branches even after a generated dependency is found.
            # Any later depth or work exhaustion makes the whole query unresolved.
            if state == GENERATED or (state == UNKNOWN and result == CLEAR):
                result = state
        return result
