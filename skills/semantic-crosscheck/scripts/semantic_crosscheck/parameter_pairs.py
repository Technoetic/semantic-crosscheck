"""Count the feasible two-way parameter interactions exercised by real V2 comparisons."""

from collections import Counter
from itertools import combinations, product
from math import prod

from .result import EXIT_CONFIG, StageError


MAX_DOMAINS = 8
MAX_AXES = 8
MAX_VALUES = 32
MAX_CASES = 4096
MAX_EXCLUSIONS = 32
OUTCOMES = ("nonempty_match", "empty_match", "mismatch", "error")


def _reject(message):
    # Domain members, exclusion values and bindings may be private.
    raise StageError(f"gold.pair_domain: {message}", EXIT_CONFIG)


def _scalar(v):
    if type(v) not in (bool, int, str) or (isinstance(v, str) and len(v) > 256):
        _reject("values must be booleans, integers or strings of at most 256 characters")
    # Python treats True == 1; they are different parameter values.
    return type(v), v


class PairDomain:
    def __init__(self, spec, bindings):
        if not isinstance(spec, dict) or set(spec) - {"values", "exclude"}:
            _reject("expected a table with values and optional exclude")
        values = spec.get("values")
        if not isinstance(values, dict) or not 2 <= len(values) <= MAX_AXES:
            _reject("declare 2 to 8 parameter domains")
        self.axes = tuple(values)
        self.indexes = []
        for vals in values.values():
            if not isinstance(vals, list) or not 1 <= len(vals) <= MAX_VALUES:
                _reject("each parameter needs 1 to 32 values")
            indexes = {_scalar(v): i for i, v in enumerate(vals)}
            if len(indexes) != len(vals):
                _reject("duplicate value in a parameter domain")
            self.indexes.append(indexes)
        if prod(map(len, self.indexes)) > MAX_CASES:
            _reject("the unfiltered Cartesian product exceeds 4096 bindings")
        forbidden = spec.get("exclude", [])
        if not isinstance(forbidden, list) or len(forbidden) > MAX_EXCLUSIONS:
            _reject("exclude must be an array with at most 32 entries")
        self.forbidden = []
        for clause in forbidden:
            if not isinstance(clause, dict) or not clause or not clause.keys() <= values.keys():
                _reject("each exclusion must name a nonempty subset of the parameters")
            self.forbidden.append(tuple((i, self.index(i, clause[name]))
                                        for i, name in enumerate(self.axes) if name in clause))
        if not isinstance(bindings, list) or not 1 <= len(bindings) <= MAX_CASES:
            _reject("requires 1 to 4096 explicit param_sets")
        self.schedule = []
        for binding in bindings:
            if not isinstance(binding, dict) or binding.keys() != values.keys():
                _reject("param_sets must bind exactly the declared parameters")
            row = tuple(self.index(i, binding[name]) for i, name in enumerate(self.axes))
            if not self.allowed(row):
                _reject("a configured param_sets entry is excluded")
            self.schedule.append(row)

    def index(self, axis, value):
        key = _scalar(value)
        if key not in self.indexes[axis]:
            _reject("binding or exclusion contains an undeclared value")
        return self.indexes[axis][key]

    def allowed(self, row):
        return not any(all(row[i] == v for i, v in clause) for clause in self.forbidden)

    def feasible(self):
        return (row for row in product(*(range(len(index)) for index in self.indexes)) if self.allowed(row))


class PairAudit:
    def __init__(self, gold):
        self.domain = PairDomain(gold.pair_domain, gold.param_sets)
        self.outcomes = ["not_run"] * len(gold.param_sets)

    def observe(self, index, params, result):
        domain = self.domain
        if params.keys() != set(domain.axes) or tuple(domain.index(i, params[name]) for i, name
                                                       in enumerate(domain.axes)) != domain.schedule[index]:
            _reject("V2 binding differs from its scheduled position")
        if "error" in result:
            status = "error"
        elif result["pass"] is False:
            status = "mismatch"
        elif result.get("empty") is True and result.get("gold_rows") == result.get("cube_rows") == 0:
            status = "empty_match"
        elif (result["pass"] is True and result.get("empty") is False and
              result.get("gold_rows", 0) > 0 and result["gold_rows"] == result.get("cube_rows")):
            status = "nonempty_match"
        else:
            status = "error"
        self.outcomes[index] = status

    def summary(self):
        domain = self.domain
        feasible = list(domain.feasible())
        by_axes = []
        for a, b in combinations(range(len(domain.axes)), 2):
            possible = {(row[a], row[b]) for row in feasible}
            seen = {outcome: set() for outcome in (*OUTCOMES, "not_run")}
            for row, status in zip(domain.schedule, self.outcomes):
                seen[status].add((row[a], row[b]))
            attempted = set.union(*(seen[status] for status in OUTCOMES))
            scheduled = attempted | seen["not_run"]
            by_axes.append({"axes": [a, b], "feasible": len(possible),
                            **{status: len(seen[status]) for status in OUTCOMES},
                            "empty_only": len(seen["empty_match"] - seen["nonempty_match"] -
                                              seen["mismatch"] - seen["error"]),
                            "scheduled_unattempted": len(scheduled - attempted),
                            "never_scheduled": len(possible - scheduled)})
        counts = Counter(self.outcomes)
        return {"schema_version": 1, "feasible_bindings": len(feasible),
                "bindings": {s: counts[s] for s in (*OUTCOMES, "not_run")},
                "pairs": {k: sum(row[k] for row in by_axes) for k in by_axes[0] if k != "axes"},
                "by_axes": by_axes}
