"""Not-applicable layer status and three-way error separation (v0.45.0–v0.60.0).

Pure-stdlib module importing no generator module:

  * v0.45.0: BioQ `/whereis` six-status layer accounting (`not_applicable` is
    neither hit nor miss; absence proven only when every applicable layer
    answered `miss` and none failed) and unweighted `three_cornered_hat`
    (Survey of Surveys, arXiv 2110.09316).
  * v0.46.0: uncertainty-weighted `three_cornered_hat_weighted` (Survey of
    Surveys DR3, arXiv 2611.07936).
  * v0.47.0: AstroQ `/object/anomalies` & `/known` `disagreement_triage`
    (three-stage item split alongside explicit check trace).
  * v0.49.0: correlated & shared-cohort three-cornered hat with self-estimate
    guard (`three_cornered_hat_correlated`: Raveri & Hu arXiv 1806.04649,
    Lemos et al. arXiv 1910.07820, DES Y6 arXiv 2610.03447, BioQ `/overlay` &
    `/structure`), distribution-free Mondrian conformal check
    (`mondrian_conformal_check`: Mendes et al. arXiv 2602.19363, Giertych
    et al. arXiv 2412.10544), claim-vs-descriptive readiness gate
    (`claim_readiness`: BioQ `/cooccur`), permutation null control
    (`null_control_summary`: BioQ `/cell_neighbour`), identifier supersession
    cycle audit (`supersession_audit`: BioQ `/pubchem_preferred`), and
    pre-flip positive-control / serving freshness audit
    (`serving_freshness_audit`: AstroQ `/freshness`).
  * v0.60.0: representation provenance & degenerate-input audit
    (`representation_provenance_audit`: Sánchez Andreu arXiv 2601.11415),
    seeded covariate-matched control balance audit (`control_balance_audit`:
    AstroQ `POST /api/v1/controls/sample`), and truncated-query / build
    provenance / basis-tier / two-point binding audit
    (`query_provenance_audit`: AstroQ `POST /api/v1/query`, Fang Zhou
    arXiv 2611.05251, BioQ `/ot_stage_basis`).

Only counts, booleans, rounded dimensionless statistics, and closed-enum
labels are returned: never ids, keys, values, sigmas, SQL, table names,
cohort names, generation strings, or paths.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import math
import statistics
from typing import Any

SCHEMA_VERSION = 1

# BioQ's layer vocabulary, narrowed to what a cross-layer comparison can see.
# `hit`/`miss` describe an applicable layer; the other four say the layer
# could not answer, and only the first of them means the layer never could.
LAYER_STATUSES = (
    "hit",
    "miss",
    "not_applicable",
    "unavailable",
    "timeout",
    "error",
)

# Only these two let a layer's absence count as evidence of absence.
APPLICABLE_STATUSES = ("hit", "miss")

# The three-way split of a disagreement between two layers. Each side gets one
# label, chosen independently, so the report never has to guess which side is
# right when neither can be shown wrong.
ERROR_KINDS = (
    "unambiguous",           # exactly one source is separated from the rest
    "source_isolated",       # one source is separated on its own side
    "reference_isolated",    # the other source is separated on its own side
    "mutual",                # both sources are separated, neither is alone
    "unresolved",            # no third source, or not enough data
    "undetermined",          # a declared input could not be used (v0.47.0)
)

# The three stages an item of a disagreement list can be in (v0.47.0). The
# wording follows AstroQ's `/object/anomalies`: a check that ran and explained
# the item is still reported, because "checked and explained" is not "agreed".
ITEM_STATUSES = (
    "unexplained",            # the disagreement survives every explanation check
    "needs_confirmation",    # the method cannot settle it (too few sources, no rule)
    "explained_or_accepted", # a check ran and accepted the disagreement as expected
    "checked_no_item",        # a check ran and found no disagreement to explain
)

# What a check can say about the items it looked at (v0.47.0).
CHECK_OUTCOMES = (
    "explains",               # it accounts for the item; the item is not a finding
    "no_item",                # it looked and there was nothing to explain
    "skipped",                # it did not look; nothing is proven either way
    "failed",                 # it looked and could not finish; nothing is proven
)

# How the explanation side is summarised (v0.47.0), patterned on `/known`:
# `None`-like agreement is only claimed when every check answered.
EXPLANATION_OUTCOMES = (
    "complete",               # every check answered; the item split can be read
    "partial",                # some checks skipped or failed; the split is provisional
    "no_check",               # nothing was declared for this item
)


def normalize_layer_status(value: Any) -> str:
    """Map anything a probe returns onto the closed vocabulary, fail-closed."""
    if isinstance(value, str) and value in LAYER_STATUSES:
        return value
    return "unavailable"


def is_applicable(status: Any) -> bool:
    return normalize_layer_status(status) in APPLICABLE_STATUSES


def layer_employment(spec: dict[str, Any]) -> dict[str, Any]:
    """Count how each declared layer answered, and whether absence was proven.

    `spec["layers"]` is a mapping of caller-chosen labels to a status string
    (or a mapping with a `status` key). Labels are counted, never echoed.
    """
    layers = spec.get("layers") if isinstance(spec, dict) else None
    layered = layers if isinstance(layers, dict) else {}
    counts = dict.fromkeys(LAYER_STATUSES, 0)
    applicable = 0
    for value in layered.values():
        status = value.get("status") if isinstance(value, dict) else value
        status = normalize_layer_status(status)
        counts[status] += 1
        if status in APPLICABLE_STATUSES:
            applicable += 1
    return {
        "schema_version": SCHEMA_VERSION,
        "declared": len(layered),
        "applicable": applicable,
        "counts": counts,
    }


def absence_is_proven(employment: dict[str, Any]) -> bool | None:
    """`True` only when every applicable layer answered `miss` and none couldn't look.

    `None` means not decidable: no layer at all, or every layer unable to look.
    """
    declared = employment.get("declared")
    if type(declared) is not int or declared <= 0:
        return None
    counts = employment.get("counts")
    if not isinstance(counts, dict):
        return None
    applicable = employment.get("applicable")
    if type(applicable) is not int or applicable <= 0:
        return None
    if counts.get("hit", 0) > 0:
        return False
    return all(counts.get(name, 0) == 0 for name in ("unavailable", "timeout", "error"))


def not_applicable_caveats(employment: dict[str, Any]) -> list[str]:
    """Closed labels for what the layer picture leaves open."""
    caveats: list[str] = []
    if type(employment.get("declared")) is not int or employment["declared"] <= 0:
        return ["no_layer_declared"]
    counts = employment.get("counts") or {}
    if counts.get("not_applicable", 0) > 0:
        caveats.append("layers_cannot_address_check")
    if counts.get("unavailable", 0) > 0:
        caveats.append("layers_unavailable")
    if counts.get("timeout", 0) > 0:
        caveats.append("layers_timed_out")
    if counts.get("error", 0) > 0:
        caveats.append("layers_errored")
    if absence_is_proven(employment) is False and counts.get("miss", 0) > 0:
        caveats.append("absence_not_proven_while_a_layer_hit")
    elif absence_is_proven(employment) is True:
        caveats.append("absence_proven_by_all_applicable_layers")
    return caveats


def _value(value: Any) -> float | None:
    if type(value) is bool or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _close(a: float, b: float, rel: float) -> bool:
    scale = max(abs(a), abs(b), 1e-12)
    return abs(a - b) <= rel * scale


def three_cornered_hat(
    values: dict[str, Any], *, rel_tol: float = 0.01, min_sources: int = 3
) -> dict[str, Any]:
    """Residual of each source against the mean of the others.

    With sources s_i, the reference for s_i is the mean of the other sources.
    A source is `isolated` when its own residual is larger than `rel_tol`
    relative to its reference AND every other source's residual is within it:
    that is the signature of one source carrying its own bias, which two
    sources alone cannot tell apart. Two or more isolated sources means the
    reading is not resolved by this method.

    Values are consumed, never returned — only counts and labels come back.
    """
    names = [name for name, value in values.items() if _value(value) is not None]
    if len(names) < max(2, min_sources):
        return {
            "schema_version": SCHEMA_VERSION,
            "sources": len(names),
            "residuals_compared": 0,
            "isolated_sources": 0,
            "error_kind": "unresolved",
            "reason": "too_few_sources",
        }
    numbers: dict[str, float] = {name: value for name in names if (value := _value(values[name])) is not None}
    # A source is isolated only if every OTHER source is consistent with the
    # reading taken without it; one biased source then cannot make its
    # neighbours look wrong.
    isolated = 0
    compared = 0
    for name in names:
        rest = {other: numbers[other] for other in names if other != name}
        rest_consistent = True
        for other in rest:
            peer_values = [value for key, value in rest.items() if key != other]
            reference = sum(peer_values) / len(peer_values)
            if not _close(rest[other], reference, rel_tol):
                rest_consistent = False
                break
        reference_self = sum(rest.values()) / len(rest)
        compared += 1
        if not _close(numbers[name], reference_self, rel_tol) and rest_consistent:
            isolated += 1
    if isolated == 1 and len(names) == 3:
        kind = "unambiguous"
    elif isolated > 0:
        kind = "mutual"
    else:
        kind = "unresolved"
    return {
        "schema_version": SCHEMA_VERSION,
        "sources": len(names),
        "residuals_compared": compared,
        "isolated_sources": isolated,
        "error_kind": kind,
        "reason": "ok",
    }


UNCERTAINTY_SCALES = ("absolute", "relative")

_DEFAULT_RELATIVE_SCALE = 0.01


def _uncertainties(
    values: dict[str, Any], uncertainties: dict[str, Any] | None, scale: str
) -> dict[str, float] | None:
    """Per-source sigma, or `None` when the declared uncertainties cannot be used.

    `scale="absolute"` takes each uncertainty as a standard deviation in the
    same unit as the value; `scale="relative"` takes it as a fraction of the
    source's own value. Callers declare the scale; it is never guessed from
    the numbers, and a missing, non-positive or non-finite entry makes the
    whole reading undecidable rather than silently dropping a source.
    """
    if scale not in UNCERTAINTY_SCALES:
        return None
    declared = uncertainties if isinstance(uncertainties, dict) else {}
    sigmas: dict[str, float] = {}
    for name in values:
        sigma = _value(declared.get(name))
        if sigma is None or sigma <= 0.0:
            return None
        if scale == "relative":
            sigma = sigma * abs(_value(values[name]) or 0.0)
            if sigma <= 0.0:
                return None
        sigmas[name] = sigma
    return sigmas


def _weighted_z(
    numbers: dict[str, float], sigmas: dict[str, float], name: str, peers: list[str]
) -> float:
    """z-score of `name` against the inverse-variance mean of `peers`."""

    weights = {other: 1.0 / (sigmas[other] ** 2) for other in peers}
    total = sum(weights.values())
    reference = sum(numbers[other] * weights[other] for other in peers) / total
    spread = (sigmas[name] ** 2 + 1.0 / total) ** 0.5
    return abs(numbers[name] - reference) / spread if spread > 0.0 else 0.0


def three_cornered_hat_weighted(
    values: dict[str, Any],
    uncertainties: dict[str, Any],
    *,
    scale: str = "absolute",
    rel_tol: float = 3.0,
    min_sources: int = 3,
) -> dict[str, Any]:
    """Three-cornered hat that reads each source's own uncertainty.

    The 2021 Survey of Surveys (arXiv 2110.09316, already cited) normalises
    the measurements by the three-cornered-hat method *before* comparing them;
    `three_cornered_hat()` keeps only the comparison step. Survey of Surveys
    Data Release 3 (arXiv 2611.07936) does the other half: a reference scale
    is built from the sources that overlap most and each source's correction
    is modelled with its uncertainty, so a source with a large error is not
    condemned for a residual that its own error already explains.

    Here the reference for each source is the inverse-variance mean of the
    others, and the residual is divided by sqrt(sigma_i^2 + sigma_ref^2), a
    z-score. `rel_tol` is therefore in sigma (default 3.0), not a fraction.
    A source is separated only when its own z-score exceeds `rel_tol` while
    every other source stays within it.

    Returns counts, the closed label and the normalized residuals, never the
    values or the sigmas themselves.
    """

    usable = {name: value for name, value in values.items() if _value(value) is not None}
    sigmas = _uncertainties(usable, uncertainties, scale)
    if sigmas is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "sources": len(usable),
            "residuals_compared": 0,
            "isolated_sources": 0,
            "error_kind": "undetermined",
            "reason": "uncertainty_missing_or_invalid",
            "uncertainty_scale": scale if scale in UNCERTAINTY_SCALES else "unknown",
            "max_z_excluded": None,
        }
    names = list(usable)
    if len(names) < max(2, min_sources):
        return {
            "schema_version": SCHEMA_VERSION,
            "sources": len(names),
            "residuals_compared": 0,
            "isolated_sources": 0,
            "error_kind": "unresolved",
            "reason": "too_few_sources",
            "uncertainty_scale": scale,
            "max_z_excluded": None,
        }
    numbers = {name: _value(usable[name]) or 0.0 for name in names}
    isolated = 0
    excluded: float | None = None
    compared = 0
    for name in names:
        peers = [other for other in names if other != name]
        rest_consistent = True
        for other in peers:
            peers_of_other = [key for key in peers if key != other]
            if _weighted_z(numbers, sigmas, other, peers_of_other) > rel_tol:
                rest_consistent = False
                break
        own = _weighted_z(numbers, sigmas, name, peers)
        compared += 1
        if own > rel_tol and rest_consistent:
            isolated += 1
            excluded = own if excluded is None else max(excluded, own)
    if isolated == 1 and len(names) == 3:
        kind = "unambiguous"
    elif isolated > 0:
        kind = "mutual"
    else:
        kind = "unresolved"
    return {
        "schema_version": SCHEMA_VERSION,
        "sources": len(names),
        "residuals_compared": compared,
        "isolated_sources": isolated,
        "error_kind": kind,
        "reason": "ok",
        "uncertainty_scale": scale,
        "max_z_excluded": None if excluded is None else round(excluded, 6),
    }


def error_separation(a: Any, b: Any, third: Any = None, *, rel_tol: float = 0.01) -> dict[str, Any]:
    """Label a two-source disagreement, using a third source only when given.

    * `unambiguous` — a third source agrees with exactly one of the two;
    * `source_isolated` — `a` is separated and `b` is not (no third needed for
      a three-source reading, but reported only when three or more exist);
    * `mutual` — neither side can be singled out;
    * `unresolved` — not enough values to decide.
    """
    left = _value(a)
    right = _value(b)
    if left is None or right is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "error_kind": "unresolved",
            "third_used": False,
            "reason": "missing_value",
        }
    third_value = _value(third)
    if third_value is None:
        return {
            "schema_version": SCHEMA_VERSION,
            "error_kind": "mutual" if not _close(left, right, rel_tol) else "unresolved",
            "third_used": False,
            "reason": "two_sources_only",
        }
    left_off = not _close(left, third_value, rel_tol)
    right_off = not _close(right, third_value, rel_tol)
    if left_off != right_off:
        kind = "unambiguous"
    elif left_off and right_off:
        kind = "mutual"
    else:
        kind = "unresolved"
    return {
        "schema_version": SCHEMA_VERSION,
        "error_kind": kind,
        "third_used": True,
        "reason": "ok",
    }


ITEM_CLASSES = (
    "unexplained",            # the disagreement survives every explanation check
    "needs_confirmation",     # the method cannot settle it (too few sources, no rule)
    "explained_or_accepted",  # a check ran and accepted the disagreement as expected
)

# What a caller-declared explanation check is allowed to say.
_EXPLANATION_CHECK_STATUSES = {
    "explains": "explains",
    "accepts": "explains",
    "no_item": "no_item",
    "skipped": "skipped",
    "failed": "failed",
}


def _item_classification(answer: dict[str, Any]) -> str | None:
    """Map one explanation result onto `ITEM_CLASSES`, or `None` when unusable."""
    kind = answer.get("error_kind")
    if kind in ("undetermined", "unresolved", "mutual"):
        return "needs_confirmation"
    if kind in ("unambiguous", "source_isolated", "reference_isolated"):
        return "unexplained"
    return None


def _check_outcome(declared: Any) -> str:
    """What one declared explanation check amounts to; unknown shapes did not run."""
    status = declared.get("status") if isinstance(declared, dict) else declared
    outcome = _EXPLANATION_CHECK_STATUSES.get(status) if isinstance(status, str) else None
    return outcome if outcome is not None else "skipped"


def disagreement_triage(spec: dict[str, Any]) -> dict[str, Any]:
    """Classify a list of disagreements and disclose the checks beside them (v0.47.0).

    The caller supplies `items`, one record per disagreement it already found,
    and optionally `checks`, one record per explanation it attempted:

    * an item is either one of `ITEM_CLASSES` (already classified by the
      caller) or a mapping whose `answer` — or the mapping itself — is a
      `three_cornered_hat` / `three_cornered_hat_weighted` /
      `error_separation` record. An `unambiguous` reading is `unexplained`; a
      `mutual`, `unresolved` or `undetermined` reading is
      `needs_confirmation`;
    * a check is a mapping whose `status` is `explains` (alias `accepts`),
      `no_item`, `skipped` or `failed`. Only `explains` moves an item to
      `explained_or_accepted`; `skipped` and `failed` prove nothing.

    The split copies AstroQ's `/object/anomalies`, which reports `items`
    beside `needs_confirmation` and a `checked` trace: a disagreement that an
    explanation removed is still listed, and a check that did not run is never
    read as a check that agreed. `explanations` follows `/known`: `complete`
    only when every declared check answered (`explains` or `no_item`), so a
    partial run cannot pass for agreement and `all_checks_agree` is `None`.

    Only counts, closed labels and the caller's own item labels are returned;
    checks are counted, never echoed by caller-chosen name.
    """
    declared_items = spec.get("items") if isinstance(spec, dict) else None
    item_list = list(declared_items) if isinstance(declared_items, (list, tuple)) else []
    declared_checks = spec.get("checks") if isinstance(spec, dict) else None
    check_list = list(declared_checks) if isinstance(declared_checks, (list, tuple)) else []

    readable = True
    classed: list[str] = []
    for item in item_list:
        if isinstance(item, str) and item in ITEM_CLASSES:
            classed.append(item)
            continue
        answer = item.get("answer") if isinstance(item, dict) and isinstance(item.get("answer"), dict) else item
        label = _item_classification(answer) if isinstance(answer, dict) else None
        if label is None:
            readable = False
            label = "needs_confirmation"
        classed.append(label)

    counts = dict.fromkeys(ITEM_CLASSES, 0)
    for label in classed:
        counts[label] += 1

    outcomes = [_check_outcome(check) for check in check_list]
    explains = outcomes.count("explains")
    no_item = outcomes.count("no_item")
    skipped = outcomes.count("skipped")
    failed = outcomes.count("failed")
    unexplained = max(0, counts["unexplained"] - explains)

    if not check_list:
        explanations = "no_check"
        agree: bool | None = None
    elif skipped or failed:
        explanations = "partial"
        agree = None
    else:
        explanations = "complete"
        agree = explains == 0 or unexplained == 0

    caveats: list[str] = []
    if not item_list:
        caveats.append("no_item")
    if not readable:
        caveats.append("item_class_unreadable")
    if skipped:
        caveats.append("checks_skipped")
    if failed:
        caveats.append("checks_failed")
    if explanations == "no_check":
        caveats.append("no_explanation_check")
    if counts["needs_confirmation"] > 0:
        caveats.append("items_need_confirmation")
    if explains > counts["unexplained"]:
        caveats.append("check_explained_without_item")
    if explanations == "partial" and counts["unexplained"] > 0:
        caveats.append("unexplained_while_a_check_did_not_run")

    return {
        "schema_version": SCHEMA_VERSION,
        "items": len(item_list),
        "unexplained": unexplained,
        "needs_confirmation": counts["needs_confirmation"],
        "explained_or_accepted": counts["explained_or_accepted"] + explains,
        "item_counts": dict(counts),
        "checks": {
            "declared": len(check_list),
            "answered": explains + no_item,
            "explains": explains,
            "no_item": no_item,
            "skipped": skipped,
            "failed": failed,
        },
        "explanations": explanations,
        "all_checks_agree": agree,
        "caveats": caveats,
    }


# --- v0.49.0: correlated tension, conformal checks, readiness, null, cycles, freshness ---

UNCERTAINTY_ORIGINS = ("measured", "self_estimate", "model_derived")
CONFORMAL_STATUSES = ("calibrated", "coverage_shortfall", "underpowered", "undetermined")
READINESS_VERDICTS = ("claim_ready", "descriptive_only", "blocked")
NULL_CONTROL_STATUSES = (
    "signal_above_null",
    "indistinguishable_from_null",
    "underpowered",
    "undetermined",
)
SUPERSESSION_STATUSES = ("acyclic", "cycle_detected", "empty", "undetermined")
FRESHNESS_STATUSES = (
    "current_and_guarded",
    "serving_behind_build",
    "guard_failed",
    "stale",
    "undetermined",
)
GUARD_CHECK_STATUSES = ("pass", "fail", "skipped", "error")


def _cholesky(matrix: list[list[float]]) -> list[list[float]] | None:
    """Lower-triangular Cholesky factor L of symmetric positive-definite `matrix`.

    Uses a diagonal-scaled tolerance (`1e-12 * matrix[i][i]`) so positive
    definiteness is scale-invariant across arbitrary sigma units.
    """
    n = len(matrix)
    chol = [[0.0] * n for _ in range(n)]
    for i in range(n):
        base_diag = matrix[i][i]
        if not math.isfinite(base_diag) or base_diag <= 0.0:
            return None
        for j in range(i + 1):
            total = sum(chol[i][k] * chol[j][k] for k in range(j))
            if i == j:
                diag = base_diag - total
                if not math.isfinite(diag) or diag <= 1e-12 * base_diag:
                    return None
                chol[i][j] = math.sqrt(diag)
            else:
                chol[i][j] = (matrix[i][j] - total) / chol[j][j]
    return chol


def _solve_spd(chol: list[list[float]], rhs: list[float]) -> list[float]:
    """Solve (L L^T) x = rhs given lower-triangular Cholesky factor L."""
    n = len(rhs)
    y = [0.0] * n
    for i in range(n):
        acc = rhs[i] - sum(chol[i][k] * y[k] for k in range(i))
        y[i] = acc / chol[i][i]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        acc = y[i] - sum(chol[k][i] * x[k] for k in range(i + 1, n))
        x[i] = acc / chol[i][i]
    return x


def _lookup_correlation(
    correlations: dict[Any, Any], a: str, b: str
) -> tuple[bool, float]:
    """Return `(valid, rho)` for pair `(a, b)` checking all representations for consistency."""
    found_vals: list[float] = []
    for pair in ((a, b), (b, a)):
        if pair in correlations:
            val = _value(correlations[pair])
            if val is None or abs(val) >= 1.0:
                return False, 0.0
            found_vals.append(val)
    for src, dst in ((a, b), (b, a)):
        if src in correlations:
            sub = correlations[src]
            if not isinstance(sub, dict):
                return False, 0.0
            if dst in sub:
                val = _value(sub[dst])
                if val is None or abs(val) >= 1.0:
                    return False, 0.0
                found_vals.append(val)
    if not found_vals:
        return True, 0.0
    first = found_vals[0]
    if any(abs(v - first) > 1e-9 for v in found_vals[1:]):
        return False, 0.0
    return True, first


def _build_covariance(
    names: list[str], sigmas: dict[str, float], correlations: dict[Any, Any] | None
) -> list[list[float]] | None:
    """Validate correlation matrix (strictly PD) and return covariance matrix."""
    n = len(names)
    corr = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    if correlations is not None:
        if not isinstance(correlations, dict):
            return None
        for i in range(n):
            a = names[i]
            if a in correlations:
                sub = correlations[a]
                if not isinstance(sub, dict):
                    return None
                if a in sub:
                    diag_val = _value(sub[a])
                    if diag_val is None or abs(diag_val - 1.0) > 1e-9:
                        return None
            if (a, a) in correlations:
                diag_val = _value(correlations[(a, a)])
                if diag_val is None or abs(diag_val - 1.0) > 1e-9:
                    return None
            for j in range(i + 1, n):
                b = names[j]
                ok, rho_ab = _lookup_correlation(correlations, a, b)
                if not ok:
                    return None
                corr[i][j] = rho_ab
                corr[j][i] = rho_ab
        if _cholesky(corr) is None:
            return None
    cov = [
        [corr[i][j] * sigmas[names[i]] * sigmas[names[j]] for j in range(n)]
        for i in range(n)
    ]
    if _cholesky(cov) is None:
        return None
    return cov


def _correlated_z(
    vec: list[float], cov: list[list[float]], target: int, peers: list[int]
) -> float | None:
    """GLS correlated z-score of `target` against `peers` under covariance `cov`."""
    sub_cov = [[cov[r][c] for c in peers] for r in peers]
    chol = _cholesky(sub_cov)
    if chol is None:
        return None
    ones = [1.0] * len(peers)
    u = _solve_spd(chol, ones)
    denom = sum(u)
    if not math.isfinite(denom) or denom <= 0.0:
        return None
    weights = [val / denom for val in u]
    ref = sum(weights[k] * vec[peers[k]] for k in range(len(peers)))
    cross = sum(weights[k] * cov[peers[k]][target] for k in range(len(peers)))
    variance = cov[target][target] - 2.0 * cross + 1.0 / denom
    if not math.isfinite(variance) or variance <= 0.0:
        return None
    return abs(vec[target] - ref) / math.sqrt(variance)


def _collapse_cohorts(
    numbers: dict[str, float],
    sigmas: dict[str, float],
    cohorts: dict[str, Any],
) -> tuple[list[str], dict[str, float], dict[str, float], int] | None:
    """Collapse sources sharing a cohort tag into one conservative effective source."""
    groups: dict[str, list[str]] = {}
    for name in numbers:
        raw_tag = cohorts.get(name)
        if not isinstance(raw_tag, str) or not raw_tag.strip():
            return None
        groups.setdefault(raw_tag.strip(), []).append(name)
    collapsed = sum(1 for members in groups.values() if len(members) > 1)
    eff_names: list[str] = []
    eff_nums: dict[str, float] = {}
    eff_sigs: dict[str, float] = {}
    for idx, members in enumerate(groups.values()):
        key = f"cohort_{idx}"
        eff_names.append(key)
        if len(members) == 1:
            only = members[0]
            eff_nums[key] = numbers[only]
            eff_sigs[key] = sigmas[only]
        else:
            # Scale by min sigma before squaring so every term stays in [0, 1] with total_w >= 1.0 (zero overflow across IEEE-754).
            s_min = min(sigmas[m] for m in members)
            inv_var = [(s_min / sigmas[m]) ** 2 for m in members]
            total_w = sum(inv_var)
            alpha = [w / total_w for w in inv_var]
            eff_nums[key] = sum(alpha[k] * numbers[members[k]] for k in range(len(members)))
            # rho -> 1 conservative sigma: linear combination of sigmas (zero false 1/sqrt(k) shrinkage)
            eff_sigs[key] = sum(alpha[k] * sigmas[members[k]] for k in range(len(members)))
    return eff_names, eff_nums, eff_sigs, collapsed


def _validate_origins(
    usable: dict[str, Any], origins: dict[str, Any] | None
) -> tuple[str | None, list[str]]:
    """Reject unknown uncertainty origins and refuse mixing self_estimate with measured."""
    if origins is None:
        return None, []
    if not isinstance(origins, dict):
        return "uncertainty_origin_invalid", ["uncertainty_origin_invalid"]
    seen: set[str] = set()
    for name in usable:
        origin = origins.get(name)
        if not isinstance(origin, str) or origin not in UNCERTAINTY_ORIGINS:
            return "uncertainty_origin_invalid", ["uncertainty_origin_invalid"]
        seen.add(origin)
    if "self_estimate" in seen and "measured" in seen:
        return "incompatible_uncertainty_origins", ["mixed_self_estimate_and_measured"]
    caveats = ["self_estimate_only"] if seen == {"self_estimate"} else []
    return None, caveats


def _correlated_record(
    *,
    raw_sources: int,
    effective_sources: int,
    collapsed_cohorts: int,
    compared: int,
    isolated: int,
    error_kind: str,
    reason: str,
    scale: str,
    correlated: bool,
    max_z: float | None,
    caveats: list[str],
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "raw_sources": raw_sources,
        "effective_sources": effective_sources,
        "collapsed_cohorts": collapsed_cohorts,
        "residuals_compared": compared,
        "isolated_sources": isolated,
        "error_kind": error_kind,
        "reason": reason,
        "uncertainty_scale": scale,
        "correlated": correlated,
        "max_z_excluded": None if max_z is None else round(max_z, 6),
        "caveats": caveats,
    }


def three_cornered_hat_correlated(
    values: dict[str, Any],
    uncertainties: dict[str, Any],
    *,
    scale: str = "absolute",
    rel_tol: float = 3.0,
    min_sources: int = 3,
    cohorts: dict[str, Any] | None = None,
    correlations: dict[Any, Any] | None = None,
    uncertainty_origins: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Correlated and shared-cohort three-cornered hat with self-estimate guard (v0.49.0).

    Extends `three_cornered_hat_weighted` for real multi-source dependencies:
      * refuses mixing `self_estimate` and `measured` uncertainties (BioQ `/structure`);
      * collapses sources sharing an upstream `cohort` into one non-shrinking
        effective source (BioQ `/overlay`);
      * accounts for a positive-definite off-diagonal correlation matrix via
        exact GLS residual variance (Raveri & Hu arXiv:1806.04649; Lemos et al.
        arXiv:1910.07820; DES Y6 arXiv:2610.03447).

    Returns only counts, booleans, rounded max z-score and closed labels.
    """
    safe_scale = scale if scale in UNCERTAINTY_SCALES else "unknown"
    tol_val = _value(rel_tol)
    if (
        not isinstance(values, dict)
        or tol_val is None
        or tol_val <= 0.0
        or type(min_sources) is not int
        or min_sources < 1
    ):
        return _correlated_record(
            raw_sources=0,
            effective_sources=0,
            collapsed_cohorts=0,
            compared=0,
            isolated=0,
            error_kind="undetermined",
            reason="invalid_parameters",
            scale=safe_scale,
            correlated=correlations is not None,
            max_z=None,
            caveats=["invalid_parameters"],
        )

    usable = {name: value for name, value in values.items() if _value(value) is not None}
    raw_count = len(usable)
    sigmas = _uncertainties(usable, uncertainties, scale)
    if sigmas is None:
        return _correlated_record(
            raw_sources=raw_count,
            effective_sources=0,
            collapsed_cohorts=0,
            compared=0,
            isolated=0,
            error_kind="undetermined",
            reason="uncertainty_missing_or_invalid",
            scale=safe_scale,
            correlated=correlations is not None,
            max_z=None,
            caveats=["uncertainty_missing_or_invalid"],
        )

    origin_err, caveats = _validate_origins(usable, uncertainty_origins)
    if origin_err is not None:
        return _correlated_record(
            raw_sources=raw_count,
            effective_sources=raw_count,
            collapsed_cohorts=0,
            compared=0,
            isolated=0,
            error_kind="undetermined",
            reason=origin_err,
            scale=scale,
            correlated=correlations is not None,
            max_z=None,
            caveats=caveats,
        )

    numbers = {name: _value(usable[name]) or 0.0 for name in usable}
    eff_names = list(numbers)
    eff_nums = numbers
    eff_sigs = sigmas
    collapsed = 0
    if cohorts is not None:
        if not isinstance(cohorts, dict):
            return _correlated_record(
                raw_sources=raw_count,
                effective_sources=0,
                collapsed_cohorts=0,
                compared=0,
                isolated=0,
                error_kind="undetermined",
                reason="invalid_cohorts",
                scale=scale,
                correlated=correlations is not None,
                max_z=None,
                caveats=caveats + ["invalid_cohorts"],
            )
        grouped = _collapse_cohorts(numbers, sigmas, cohorts)
        if grouped is None:
            return _correlated_record(
                raw_sources=raw_count,
                effective_sources=0,
                collapsed_cohorts=0,
                compared=0,
                isolated=0,
                error_kind="undetermined",
                reason="invalid_cohorts",
                scale=scale,
                correlated=correlations is not None,
                max_z=None,
                caveats=caveats + ["invalid_cohorts"],
            )
        eff_names, eff_nums, eff_sigs, collapsed = grouped
        if collapsed > 0:
            caveats.append("shared_cohort_collapsed")
            if correlations is not None:
                return _correlated_record(
                    raw_sources=raw_count,
                    effective_sources=len(eff_names),
                    collapsed_cohorts=collapsed,
                    compared=0,
                    isolated=0,
                    error_kind="undetermined",
                    reason="correlations_on_collapsed_cohorts_unsupported",
                    scale=scale,
                    correlated=True,
                    max_z=None,
                    caveats=caveats + ["correlations_on_collapsed_cohorts_unsupported"],
                )
        else:
            # All cohorts are distinct: preserve original names so correlations map directly.
            eff_names = list(numbers)
            eff_nums = numbers
            eff_sigs = sigmas

    if len(eff_names) < max(3, min_sources):
        reason = "too_few_independent_cohorts" if collapsed > 0 else "too_few_sources"
        return _correlated_record(
            raw_sources=raw_count,
            effective_sources=len(eff_names),
            collapsed_cohorts=collapsed,
            compared=0,
            isolated=0,
            error_kind="unresolved",
            reason=reason,
            scale=scale,
            correlated=correlations is not None,
            max_z=None,
            caveats=caveats + [reason],
        )

    cov = _build_covariance(eff_names, eff_sigs, correlations)
    if cov is None:
        cov_reason = "invalid_correlation_matrix" if correlations is not None else "singular_covariance"
        return _correlated_record(
            raw_sources=raw_count,
            effective_sources=len(eff_names),
            collapsed_cohorts=collapsed,
            compared=0,
            isolated=0,
            error_kind="undetermined",
            reason=cov_reason,
            scale=scale,
            correlated=correlations is not None,
            max_z=None,
            caveats=caveats + [cov_reason],
        )

    vec = [eff_nums[name] for name in eff_names]
    n = len(eff_names)
    isolated = 0
    compared = 0
    excluded: float | None = None
    for i in range(n):
        peers = [j for j in range(n) if j != i]
        rest_consistent = True
        for other in peers:
            peers_of_other = [k for k in peers if k != other]
            z_peer = _correlated_z(vec, cov, other, peers_of_other)
            if z_peer is None:
                return _correlated_record(
                    raw_sources=raw_count,
                    effective_sources=n,
                    collapsed_cohorts=collapsed,
                    compared=compared,
                    isolated=0,
                    error_kind="undetermined",
                    reason="singular_covariance",
                    scale=scale,
                    correlated=correlations is not None,
                    max_z=None,
                    caveats=caveats + ["singular_covariance"],
                )
            if z_peer > rel_tol:
                rest_consistent = False
                break
        own = _correlated_z(vec, cov, i, peers)
        if own is None:
            return _correlated_record(
                raw_sources=raw_count,
                effective_sources=n,
                collapsed_cohorts=collapsed,
                compared=compared,
                isolated=0,
                error_kind="undetermined",
                reason="singular_covariance",
                scale=scale,
                correlated=correlations is not None,
                max_z=None,
                caveats=caveats + ["singular_covariance"],
            )
        compared += 1
        if own > rel_tol and rest_consistent:
            isolated += 1
            excluded = own if excluded is None else max(excluded, own)

    if isolated == 1 and n == 3:
        kind = "unambiguous"
    elif isolated > 0:
        kind = "mutual"
    else:
        kind = "unresolved"

    return _correlated_record(
        raw_sources=raw_count,
        effective_sources=n,
        collapsed_cohorts=collapsed,
        compared=compared,
        isolated=isolated,
        error_kind=kind,
        reason="ok",
        scale=scale,
        correlated=correlations is not None,
        max_z=excluded,
        caveats=caveats,
    )


def _clean_nonneg_residuals(values: Any) -> list[float] | None:
    """Validate a sequence of finite non-negative residuals."""
    if not isinstance(values, (list, tuple)):
        return None
    out: list[float] = []
    for item in values:
        num = _value(item)
        if num is None or num < 0.0:
            return None
        out.append(num)
    return out


def mondrian_conformal_check(
    calibration_residuals: dict[str, Any] | list[Any],
    test_residuals: dict[str, Any] | list[Any],
    *,
    alpha: float = 0.1,
    min_per_stratum: int = 10,
) -> dict[str, Any]:
    """Distribution-free finite-sample split/Mondrian conformal interval check (v0.49.0).

    Informed by Mendes et al. (arXiv:2602.19363) and Giertych et al.
    (arXiv:2412.10544). Computes the exact finite-sample conformal quantile rank
    `k = ceil((n + 1) * (1 - alpha))` within each stratum and counts how many
    test residuals fall inside the calibrated band, flagging underpowered strata
    (`n < min_per_stratum` or `k > n`) rather than reporting vacuous coverage.

    Never returns stratum names, raw residuals, or quantile values.
    """
    alpha_val = _value(alpha)
    if (
        alpha_val is None
        or not (0.0 < alpha_val < 1.0)
        or type(min_per_stratum) is not int
        or min_per_stratum < 1
    ):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "reason": "invalid_parameters",
            "nominal_coverage": None,
            "empirical_coverage": None,
            "strata_declared": 0,
            "strata_evaluated": 0,
            "strata_underpowered": 0,
            "strata_missing_calibration": 0,
            "calibration_points": 0,
            "test_points": 0,
            "covered_test": 0,
            "exceeded_test": 0,
            "caveats": ["invalid_parameters"],
        }

    if isinstance(calibration_residuals, (list, tuple)) and isinstance(test_residuals, (list, tuple)):
        cal_map: dict[str, Any] = {"_all": calibration_residuals}
        test_map: dict[str, Any] = {"_all": test_residuals}
    elif isinstance(calibration_residuals, dict) and isinstance(test_residuals, dict):
        cal_map = calibration_residuals
        test_map = test_residuals
    else:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "reason": "mismatched_input_shapes",
            "nominal_coverage": round(1.0 - alpha_val, 6),
            "empirical_coverage": None,
            "strata_declared": 0,
            "strata_evaluated": 0,
            "strata_underpowered": 0,
            "strata_missing_calibration": 0,
            "calibration_points": 0,
            "test_points": 0,
            "covered_test": 0,
            "exceeded_test": 0,
            "caveats": ["mismatched_input_shapes"],
        }

    all_strata = list(dict.fromkeys([*cal_map.keys(), *test_map.keys()]))
    nominal = 1.0 - alpha_val
    evaluated = 0
    underpowered = 0
    missing_cal = 0
    cal_points = 0
    test_points = 0
    covered = 0
    exceeded = 0
    caveats: list[str] = []

    for stratum in all_strata:
        cal_raw = cal_map.get(stratum)
        test_raw = test_map.get(stratum, [])
        if cal_raw is None:
            missing_cal += 1
            t_list = _clean_nonneg_residuals(test_raw)
            if t_list is None:
                return {
                    "schema_version": SCHEMA_VERSION,
                    "status": "undetermined",
                    "reason": "invalid_residual_values",
                    "nominal_coverage": round(nominal, 6),
                    "empirical_coverage": None,
                    "strata_declared": len(all_strata),
                    "strata_evaluated": 0,
                    "strata_underpowered": 0,
                    "strata_missing_calibration": missing_cal,
                    "calibration_points": 0,
                    "test_points": 0,
                    "covered_test": 0,
                    "exceeded_test": 0,
                    "caveats": ["invalid_residual_values"],
                }
            test_points += len(t_list)
            continue

        c_list = _clean_nonneg_residuals(cal_raw)
        t_list = _clean_nonneg_residuals(test_raw)
        if c_list is None or t_list is None:
            return {
                "schema_version": SCHEMA_VERSION,
                "status": "undetermined",
                "reason": "invalid_residual_values",
                "nominal_coverage": round(nominal, 6),
                "empirical_coverage": None,
                "strata_declared": len(all_strata),
                "strata_evaluated": 0,
                "strata_underpowered": 0,
                "strata_missing_calibration": missing_cal,
                "calibration_points": 0,
                "test_points": 0,
                "covered_test": 0,
                "exceeded_test": 0,
                "caveats": ["invalid_residual_values"],
            }
        n = len(c_list)
        cal_points += n
        test_points += len(t_list)
        # Guard binary64 representation drift (e.g. 1.0 - 0.7 = 0.30000000000000004) in ceil((n+1)*(1-alpha)).
        rank = max(1, math.ceil((n + 1) * nominal - 1e-12))
        if n < min_per_stratum or rank > n or n == 0:
            underpowered += 1
            continue
        ordered = sorted(c_list)
        quantile = ordered[rank - 1]
        evaluated += 1
        for r in t_list:
            if r <= quantile:
                covered += 1
            else:
                exceeded += 1

    if missing_cal > 0:
        caveats.append("strata_missing_calibration")
    if underpowered > 0:
        caveats.append("strata_underpowered")
    evaluated_test = covered + exceeded
    raw_empirical: float | None = (
        (covered / evaluated_test) if evaluated_test > 0 else None
    )
    empirical: float | None = (
        round(raw_empirical, 6) if raw_empirical is not None else None
    )

    if not all_strata:
        status = "undetermined"
        reason = "no_strata"
        caveats.append("no_strata")
    elif evaluated == 0:
        status = "underpowered"
        reason = "all_strata_underpowered_or_uncalibrated"
    elif evaluated_test == 0:
        status = "undetermined"
        reason = "no_test_residuals_in_evaluated_strata"
        caveats.append("no_test_residuals")
    elif raw_empirical is not None and raw_empirical + 1e-12 < nominal:
        status = "coverage_shortfall"
        reason = "empirical_coverage_below_nominal"
        caveats.append("coverage_below_nominal")
    else:
        status = "calibrated"
        reason = "ok"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "reason": reason,
        "nominal_coverage": round(nominal, 6),
        "empirical_coverage": empirical,
        "strata_declared": len(all_strata),
        "strata_evaluated": evaluated,
        "strata_underpowered": underpowered,
        "strata_missing_calibration": missing_cal,
        "calibration_points": cal_points,
        "test_points": test_points,
        "covered_test": covered,
        "exceeded_test": exceeded,
        "caveats": caveats,
    }


def claim_readiness(spec: dict[str, Any]) -> dict[str, Any]:
    """Separate cross-layer claim readiness from descriptive reporting (v0.49.0).

    Informed by BioQ `/cooccur` (`discovery_readiness`): a strong claim
    (`claim_allowed: True`) requires every declared precondition to pass without
    unexplained disagreements, partial explanation checks, incomparable
    populations, truncated ordered windows, stale serving, or failed null
    controls. Descriptive summaries remain explicitly separated.
    """
    if not isinstance(spec, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "verdict": "blocked",
            "claim_allowed": False,
            "descriptive_claim_allowed": False,
            "blocking_reasons": ["invalid_spec"],
            "warnings": [],
        }

    blocking: list[str] = []
    warnings: list[str] = []
    recognized = 0

    if "layer_employment" in spec:
        emp = spec.get("layer_employment")
        if not isinstance(emp, dict):
            blocking.append("malformed_layer_employment")
        else:
            recognized += 1
            raw_counts = emp.get("counts")
            applicable = emp.get("applicable")
            if not isinstance(raw_counts, dict) or type(applicable) is not int or applicable < 0:
                blocking.append("malformed_layer_employment")
            else:
                bad_count = False
                for key in ("unavailable", "timeout", "error", "not_applicable"):
                    val = raw_counts.get(key, 0)
                    if type(val) is not int or val < 0:
                        bad_count = True
                        break
                if bad_count:
                    blocking.append("malformed_layer_employment")
                else:
                    if any(raw_counts.get(k, 0) > 0 for k in ("unavailable", "timeout", "error")):
                        blocking.append("layer_unreachable_or_errored")
                    if applicable == 0:
                        blocking.append("no_applicable_layer")
                    if raw_counts.get("not_applicable", 0) > 0:
                        warnings.append("some_layers_not_applicable")

    if "triage" in spec:
        triage = spec.get("triage")
        if not isinstance(triage, dict):
            blocking.append("malformed_triage")
        else:
            recognized += 1
            unexp = triage.get("unexplained")
            if unexp is not None and (type(unexp) is not int or unexp < 0):
                blocking.append("malformed_triage")
            elif type(unexp) is int and unexp > 0:
                blocking.append("unexplained_disagreements_present")
            if triage.get("explanations") == "partial":
                blocking.append("explanation_checks_partial")
            if triage.get("all_checks_agree") is False:
                blocking.append("checks_disagree")
            needs_c = triage.get("needs_confirmation")
            if type(needs_c) is int and needs_c > 0:
                warnings.append("items_need_confirmation")

    if "population_comparable" in spec:
        val = spec.get("population_comparable")
        recognized += 1
        if val is False:
            blocking.append("population_not_comparable")
        elif val is None:
            blocking.append("population_comparability_unknown")
        elif val is not True:
            blocking.append("malformed_readiness_flag")

    if "ordered_window_truncated" in spec:
        val = spec.get("ordered_window_truncated")
        recognized += 1
        if val is True:
            blocking.append("ordered_window_truncated")
        elif val is None:
            blocking.append("ordered_window_status_unknown")
        elif val is not False:
            blocking.append("malformed_readiness_flag")

    if "null_control_passed" in spec:
        val = spec.get("null_control_passed")
        recognized += 1
        if val is False:
            blocking.append("indistinguishable_from_null")
        elif val is None:
            warnings.append("null_control_unconfirmed")
        elif val is not True:
            blocking.append("malformed_readiness_flag")

    if "serving_current" in spec:
        val = spec.get("serving_current")
        recognized += 1
        if val is False:
            blocking.append("serving_behind_build")
        elif val is None:
            warnings.append("serving_freshness_unknown")
        elif val is not True:
            blocking.append("malformed_readiness_flag")

    if "has_supersession_cycle" in spec:
        val = spec.get("has_supersession_cycle")
        recognized += 1
        if val is True:
            blocking.append("supersession_cycle_detected")
        elif val is None:
            blocking.append("supersession_status_unknown")
        elif val is not False:
            blocking.append("malformed_readiness_flag")

    if recognized == 0:
        blocking.append("no_evidence_declared")

    claim_allowed = len(blocking) == 0
    malformed_only = (
        recognized == 0
        or "invalid_spec" in blocking
        or "no_evidence_declared" in blocking
        or any(r.startswith("malformed_") for r in blocking)
    )
    descriptive_allowed = not malformed_only
    if claim_allowed:
        verdict = "claim_ready"
    elif descriptive_allowed:
        verdict = "descriptive_only"
    else:
        verdict = "blocked"

    return {
        "schema_version": SCHEMA_VERSION,
        "verdict": verdict,
        "claim_allowed": claim_allowed,
        "descriptive_claim_allowed": descriptive_allowed,
        "blocking_reasons": blocking,
        "warnings": warnings,
    }


def null_control_summary(
    observed_rate: Any, null_rates: Any, *, alpha: float = 0.05
) -> dict[str, Any]:
    """Compare an observed disagreement/enrichment rate against a permutation null (v0.49.0).

    Informed by BioQ `/cell_neighbour` (`control` permutation baseline). Uses
    exact +1 smoothed empirical p-value `(1 + exceedances) / (1 + permutations)`
    and flags underpowered permutation budgets where `1 / (1 + N) > alpha`.
    Never returns raw rate values.
    """
    obs = _value(observed_rate)
    alpha_val = _value(alpha)
    if obs is None or alpha_val is None or not (0.0 < alpha_val < 1.0):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "permutations": 0,
            "exceedances": 0,
            "empirical_p": None,
            "above_null": None,
            "caveats": ["invalid_inputs"],
        }
    if not isinstance(null_rates, (list, tuple)) or len(null_rates) == 0:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "permutations": 0,
            "exceedances": 0,
            "empirical_p": None,
            "above_null": None,
            "caveats": ["no_null_permutations"],
        }
    clean_null: list[float] = []
    for item in null_rates:
        val = _value(item)
        if val is None:
            return {
                "schema_version": SCHEMA_VERSION,
                "status": "undetermined",
                "permutations": 0,
                "exceedances": 0,
                "empirical_p": None,
                "above_null": None,
                "caveats": ["invalid_null_values"],
            }
        clean_null.append(val)

    n = len(clean_null)
    exceedances = sum(1 for r in clean_null if r >= obs)
    p_val = (1 + exceedances) / (1 + n)
    min_achievable_p = 1.0 / (1 + n)
    caveats: list[str] = []
    if min_achievable_p > alpha_val:
        caveats.append("too_few_permutations_for_alpha")
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "underpowered",
            "permutations": n,
            "exceedances": exceedances,
            "empirical_p": round(p_val, 6),
            "above_null": None,
            "caveats": caveats,
        }
    above = p_val <= alpha_val
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "signal_above_null" if above else "indistinguishable_from_null",
        "permutations": n,
        "exceedances": exceedances,
        "empirical_p": round(p_val, 6),
        "above_null": above,
        "caveats": caveats,
    }


def supersession_audit(redirects: Any) -> dict[str, Any]:
    """Audit identifier supersession chains for cycles, self-loops, and unknown terminals (v0.49.0).

    Informed by BioQ `/pubchem_preferred` (`cycle=true` mutual redirects and
    `live_or_never_issued` ambiguity for unmapped targets). Counts nodes, edges,
    cycles, self-loops, max hops, and unmapped terminals without echoing any ID.
    """
    if not isinstance(redirects, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "nodes": 0,
            "edges": 0,
            "self_loops": 0,
            "cycles_detected": 0,
            "cycle_nodes": 0,
            "has_cycle": False,
            "max_hops": 0,
            "unmapped_targets": 0,
            "caveats": ["invalid_redirects_map"],
        }
    if not redirects:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "empty",
            "nodes": 0,
            "edges": 0,
            "self_loops": 0,
            "cycles_detected": 0,
            "cycle_nodes": 0,
            "has_cycle": False,
            "max_hops": 0,
            "unmapped_targets": 0,
            "caveats": ["empty_redirects_map"],
        }

    edges: dict[str, str | None] = {}
    for src, dst in redirects.items():
        if not isinstance(src, str) or (dst is not None and not isinstance(dst, str)):
            return {
                "schema_version": SCHEMA_VERSION,
                "status": "undetermined",
                "nodes": 0,
                "edges": 0,
                "self_loops": 0,
                "cycles_detected": 0,
                "cycle_nodes": 0,
                "has_cycle": False,
                "max_hops": 0,
                "unmapped_targets": 0,
                "caveats": ["invalid_redirect_entry"],
            }
        edges[src] = dst

    self_loops = sum(1 for src, dst in edges.items() if dst == src)
    non_null_edges = sum(1 for dst in edges.values() if dst is not None)
    unmapped = len({dst for dst in edges.values() if dst is not None and dst not in edges})

    state: dict[str, int] = {}  # 1 = visiting, 2 = done
    cycle_node_set: set[str] = set()
    cycles_detected = 0
    max_hops = 0

    for start in edges:
        if state.get(start) == 2:
            continue
        path: list[str] = []
        path_index: dict[str, int] = {}
        cur: str | None = start
        while cur is not None and cur in edges:
            if cur in path_index:
                cycles_detected += 1
                cycle_node_set.update(path[path_index[cur]:])
                break
            if state.get(cur) == 2:
                break
            path_index[cur] = len(path)
            path.append(cur)
            state[cur] = 1
            cur = edges[cur]
        for node in path:
            state[node] = 2

    # Compute max finite hop count strictly for nodes that terminate acyclically;
    # nodes reaching any cycle memoize as `None` so dict iteration order never affects `max_hops`.
    memo_hops: dict[str, int | None] = {node: None for node in cycle_node_set}
    for start in edges:
        if start in memo_hops:
            continue
        trail: list[str] = []
        seen_local: set[str] = set()
        cur = start
        reaches_cycle = False
        tail_hops = 0
        while cur is not None and cur in edges and edges[cur] is not None:
            if cur in memo_hops:
                cached = memo_hops[cur]
                if cached is None:
                    reaches_cycle = True
                else:
                    tail_hops = cached
                break
            nxt = edges[cur]
            if nxt in seen_local:
                reaches_cycle = True
                break
            seen_local.add(cur)
            trail.append(cur)
            cur = nxt
        if reaches_cycle:
            for node in trail:
                memo_hops[node] = None
        else:
            for offset, node in enumerate(reversed(trail), start=1):
                hop_count = tail_hops + offset
                memo_hops[node] = hop_count
                if hop_count > max_hops:
                    max_hops = hop_count
            if not trail:
                memo_hops[start] = tail_hops

    has_cycle = cycles_detected > 0
    caveats: list[str] = []
    if self_loops > 0:
        caveats.append("self_loop_redirect")
    if has_cycle:
        caveats.append("supersession_cycle_detected")
    if unmapped > 0:
        caveats.append("unmapped_targets_live_or_never_issued")

    return {
        "schema_version": SCHEMA_VERSION,
        "status": "cycle_detected" if has_cycle else "acyclic",
        "nodes": len(edges),
        "edges": non_null_edges,
        "self_loops": self_loops,
        "cycles_detected": cycles_detected,
        "cycle_nodes": len(cycle_node_set),
        "has_cycle": has_cycle,
        "max_hops": max_hops,
        "unmapped_targets": unmapped,
        "caveats": caveats,
    }


def serving_freshness_audit(spec: dict[str, Any]) -> dict[str, Any]:
    """Audit pre-flip positive-control guards and build-vs-serving generation drift (v0.49.0).

    Informed by AstroQ `/freshness` (`guard_checks` positive controls run before
    flipping an index and `engine_serving_current` comparing built vs served
    generation). Never echoes generation strings or guard names.
    """
    if not isinstance(spec, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "serving_current": None,
            "stale": None,
            "flip_safe": False,
            "guards_declared": 0,
            "guards_passed": 0,
            "guards_failed": 0,
            "guards_incomplete": 0,
            "caveats": ["invalid_spec"],
        }

    build_gen = spec.get("build_generation")
    serve_gen = spec.get("serving_generation")
    serving_current: bool | None
    if isinstance(build_gen, (str, int)) and isinstance(serve_gen, (str, int)) and type(build_gen) is not bool and type(serve_gen) is not bool:
        b_str = str(build_gen).strip()
        s_str = str(serve_gen).strip()
        serving_current = (b_str == s_str) if (b_str and s_str) else None
    else:
        serving_current = None

    raw_age = spec.get("age_seconds")
    raw_max_age = spec.get("max_age_seconds")
    age_provided = raw_age is not None or raw_max_age is not None
    age = _value(raw_age)
    max_age = _value(raw_max_age)
    stale: bool | None
    telemetry_invalid = False
    if age_provided:
        if age is not None and max_age is not None and age >= 0.0 and max_age > 0.0:
            stale = age > max_age
        else:
            stale = None
            telemetry_invalid = True
    else:
        stale = None

    raw_guards = spec.get("guard_checks")
    guards = list(raw_guards) if isinstance(raw_guards, (list, tuple)) else []
    passed = 0
    failed = 0
    incomplete = 0
    for item in guards:
        st = item.get("status") if isinstance(item, dict) else item
        if st == "pass":
            passed += 1
        elif st == "fail":
            failed += 1
        else:
            incomplete += 1

    caveats: list[str] = []
    if serving_current is None:
        caveats.append("generation_unknown")
    elif serving_current is False:
        caveats.append("serving_behind_build")
    if telemetry_invalid:
        caveats.append("invalid_freshness_telemetry")
    if stale is True:
        caveats.append("snapshot_stale")
    if not guards:
        caveats.append("no_positive_control_guards")
    if failed > 0:
        caveats.append("positive_control_guard_failed")
    if incomplete > 0:
        caveats.append("positive_control_guard_incomplete")

    flip_safe = (
        len(guards) > 0
        and failed == 0
        and incomplete == 0
        and not telemetry_invalid
        and stale is not True
    )

    if failed > 0:
        status = "guard_failed"
    elif telemetry_invalid:
        status = "undetermined"
    elif stale is True:
        status = "stale"
    elif serving_current is False:
        status = "serving_behind_build"
    elif serving_current is True and flip_safe:
        status = "current_and_guarded"
    else:
        status = "undetermined"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "serving_current": serving_current,
        "stale": stale,
        "flip_safe": flip_safe,
        "guards_declared": len(guards),
        "guards_passed": passed,
        "guards_failed": failed,
        "guards_incomplete": incomplete,
        "caveats": caveats,
    }


def validate_stratum_labels(requested: Any, valid_domain: Any) -> dict[str, Any]:
    """Refuse unknown stratum/enum labels instead of letting typos pass with 0 rows (v0.55.0).

    Informed by BioQ `/api/v1/variant` unknown-label refusal: returns counts
    and closed-enum status without echoing raw label strings.
    """
    if not isinstance(requested, (list, tuple, set, frozenset)) or not isinstance(
        valid_domain, (list, tuple, set, frozenset)
    ):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "invalid_input",
            "valid": False,
            "requested_count": 0,
            "valid_domain_size": 0,
            "matched_count": 0,
            "unknown_count": 0,
            "caveats": ["invalid_stratum_inputs"],
        }
    domain = {item for item in valid_domain if isinstance(item, str) and item.strip()}
    req_list = [item for item in requested if isinstance(item, str) and item.strip()]
    invalid_type_count = len(requested) - len(req_list)
    if not domain:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "empty_domain",
            "valid": False,
            "requested_count": len(requested),
            "valid_domain_size": 0,
            "matched_count": 0,
            "unknown_count": len(requested),
            "caveats": ["empty_valid_domain", "refuse_vacuous_zero_row_pass"],
        }
    req_unique = set(req_list)
    matched = req_unique & domain
    unknown_count = len(req_unique - domain) + invalid_type_count
    valid = bool(req_list) and unknown_count == 0
    caveats: list[str] = []
    if not req_list and invalid_type_count == 0:
        caveats.append("no_labels_requested")
        status = "empty_request"
    elif unknown_count > 0:
        caveats.extend(["unknown_stratum_label", "refuse_vacuous_zero_row_pass"])
        status = "unknown_stratum_label"
    else:
        status = "valid"
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "valid": valid,
        "requested_count": len(requested),
        "valid_domain_size": len(domain),
        "matched_count": len(matched),
        "unknown_count": unknown_count,
        "caveats": caveats,
    }


def clustered_null_guard(spec: dict[str, Any]) -> dict[str, Any]:
    """Force `confident=False` when i.i.d. null assumptions fail under clustering or autocorrelation (v0.55.0).

    Informed by AstroQ `/periodogram` and `/tess/pixels` (`confident=false`
    guard against red-noise/correlated-noise false positives under white-noise
    null models). Returns counts, rounded dimensionless estimates and closed
    labels only.
    """
    if not isinstance(spec, dict):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "confident": False,
            "null_model": "unknown",
            "design_effect_estimate": None,
            "caveats": ["invalid_spec"],
        }
    raw_model = spec.get("null_model", "iid")
    null_model = raw_model if isinstance(raw_model, str) and raw_model in ("iid", "clustered", "block_bootstrap") else "unknown"
    raw_n = spec.get("sample_count")
    raw_clusters = spec.get("cluster_count")
    raw_eff = spec.get("effective_sample_size")
    raw_rho = spec.get("autocorrelation_lag1")
    raw_max_rho = spec.get("max_autocorrelation")
    rho = _value(raw_rho)
    max_rho = _value(raw_max_rho)

    n_valid = type(raw_n) is int and raw_n > 0
    if null_model == "unknown" or not n_valid:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "confident": False,
            "null_model": null_model,
            "design_effect_estimate": None,
            "caveats": ["invalid_or_missing_sample_metadata"],
        }
    n = int(raw_n)

    def _undetermined(caveat: str) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "undetermined",
            "confident": False,
            "null_model": null_model,
            "design_effect_estimate": None,
            "caveats": [caveat],
        }

    if raw_max_rho is not None:
        if max_rho is None or max_rho < 0.0 or max_rho >= 1.0:
            return _undetermined("invalid_max_autocorrelation")
        threshold = max_rho
    else:
        threshold = 0.2

    cluster_val: int | None = None
    if raw_clusters is not None:
        if type(raw_clusters) is not int or raw_clusters <= 0:
            return _undetermined("invalid_cluster_count")
        if raw_clusters > n:
            return _undetermined("cluster_count_exceeds_sample_count")
        cluster_val = raw_clusters

    if raw_rho is not None:
        if rho is None or abs(rho) > 1.0:
            return _undetermined("invalid_or_out_of_range_autocorrelation")

    eff_val: float | None = None
    if raw_eff is not None:
        eff_val = _value(raw_eff)
        if eff_val is None or eff_val <= 0.0 or eff_val > n:
            return _undetermined("invalid_effective_sample_size")

    caveats: list[str] = []

    design_effect = 1.0
    if cluster_val is not None and cluster_val < n:
        design_effect = max(design_effect, n / float(cluster_val))
        caveats.append("shared_cluster_dependence")
    if rho is not None and abs(rho) > threshold:
        # Bartlett effective-sample factor (1 + |rho|) / (1 - |rho|), capped cleanly.
        denom = max(1.0 - abs(rho), 1e-6)
        design_effect = max(design_effect, (1.0 + abs(rho)) / denom)
        caveats.append("autocorrelation_exceeds_threshold")
    if eff_val is not None and eff_val > 0.0 and eff_val < 0.5 * n:
        design_effect = max(design_effect, n / eff_val)
        caveats.append("low_effective_sample_size")

    misspecified = null_model == "iid" and bool(caveats)
    if misspecified:
        caveats.append("null_model_misspecified")
        status = "null_model_misspecified"
        confident = False
    elif null_model == "iid":
        status = "iid_assumptions_unflagged"
        confident = True
    else:
        status = "dependence_aware_null"
        confident = True

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "confident": confident,
        "null_model": null_model,
        "design_effect_estimate": round(design_effect, 6),
        "caveats": caveats,
    }


_EXECUTED_STATUSES = frozenset({"pass", "fail", "error"})
_VALID_CHECK_STATUSES = frozenset({"pass", "fail", "error", "not_run"})


def _known_status(value: Any) -> bool:
    return isinstance(value, str) and value in _VALID_CHECK_STATUSES


def _extract_check_statuses(doc: Any) -> dict[str, str] | None:
    """Validate the complete input. Never silently drop malformed stages."""
    if not isinstance(doc, dict) or ("checks" in doc) == ("stages" in doc):
        return None
    out: dict[str, str] = {}
    if isinstance(doc.get("checks"), list):
        for item in doc["checks"]:
            if not isinstance(item, dict):
                return None
            cid, st = item.get("id"), item.get("status")
            if not isinstance(cid, str) or not cid or not _known_status(st) or cid in out:
                return None
            out[cid] = st
        return out
    stages = doc.get("stages")
    required = doc.get("required", [])
    if not isinstance(stages, dict) or not isinstance(required, list):
        return None
    if any(not isinstance(name, str) or not name for name in required) or len(set(required)) != len(required):
        return None
    for name, stage in stages.items():
        if not isinstance(name, str) or not name or not isinstance(stage, dict):
            return None
        st = stage.get("status")
        needed = stage.get("required", name in required)
        stale = stage.get("stale")
        if type(needed) is not bool or not _known_status(st):
            return None
        if "required" in doc and needed != (name in required):
            return None
        if stale is not None and not isinstance(stale, dict):
            return None
        if "counted_as" in stage:
            counted = stage["counted_as"]
            if counted is None:
                if needed:
                    return None
            elif not _known_status(counted) or counted not in (st, "not_run"):
                return None
            if counted is not None and counted != st and st != "pass":
                return None
            if stale and counted == "pass":
                return None
        out[f"stage:{name}"] = st
    return out


def _stage_observations(doc: dict) -> dict[str, tuple] | None:
    """A missing field means unknown. Explicit null means intentionally uncounted."""
    if "stages" not in doc:
        return None
    required = set(doc.get("required", ()))
    out = {f"stage:{name}": (True, "missing", False) for name in required}
    for name, item in doc["stages"].items():
        counted = item.get("counted_as", "unknown")
        needed = item.get("required", name in required if "required" in doc else counted is not None)
        out[f"stage:{name}"] = (needed, "excluded" if counted is None else counted, bool(item.get("stale")))
    return out


def _coverage_changes(before: dict, after: dict) -> tuple[str, dict[str, list]]:
    """A current result can be a pass or a real negative. Loss is not a regression."""
    left, right = _stage_observations(before), _stage_observations(after)
    groups: dict[str, list] = {"coverage_lost": [], "coverage_restored": [], "excluded": []}
    if left is None or right is None:
        return "raw_only", groups
    known = unknown = 0
    absent = (False, "absent", False)
    for cid in sorted(left.keys() | right.keys()):
        prior_required, old, old_stale = left.get(cid, absent)
        required, new, stale = right.get(cid, absent)
        if cid not in right and prior_required and "required" not in after:
            required, new = True, "missing"
        if "unknown" in (old, new):
            unknown += 1
            continue
        known += 1
        was_current = old in _EXECUTED_STATUSES and not old_stale
        current = new in _EXECUTED_STATUSES and not stale
        if required and was_current and not current:
            bucket, reason = "coverage_lost", "stale" if stale else new
        elif prior_required and required and not was_current and current:
            bucket, reason = "coverage_restored", "current"
        elif not required and was_current and not current:
            bucket, reason = "excluded", "optional" if new != "absent" else "removed"
        else:
            continue
        groups[bucket].append({"check_id": cid, "before": old, "after": new, "reason": reason})
    return ("raw_only" if not known else "partial" if unknown else "effective"), groups


def revisit_diff(before_doc: Any, after_doc: Any) -> dict[str, Any]:
    """Classify check-level changes across two runs into generational revisit buckets (v0.55.0).

    Informed by AstroQ `/revisit` and `/revisit/ladder`: explicitly separates
    newly observed in-scope checks (`revealed`: absent or `not_run` in `before`,
    executed in `after`) from true regressions (`appeared`: `pass` -> `fail`/`error`),
    resolutions (`vanished`: `fail`/`error` -> `pass`), other transitions
    (`changed`), and `unchanged` checks. Coverage counters are a separate axis and
    may overlap a raw transition. Emits structural check IDs and counts
    only, never row values.
    """
    before_map = _extract_check_statuses(before_doc)
    after_map = _extract_check_statuses(after_doc)
    if before_map is None or after_map is None or ("stages" in before_doc) != ("stages" in after_doc):
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "invalid_input",
            "coverage_mode": "invalid",
            "coverage_lost": [],
            "coverage_restored": [],
            "excluded": [],
            "regressed": False,
            "new_findings_revealed": False,
            "counts": {
                "revealed": 0,
                "revealed_pass": 0,
                "revealed_fail": 0,
                "revealed_error": 0,
                "appeared": 0,
                "vanished": 0,
                "changed": 0,
                "unchanged": 0,
                "coverage_lost": 0,
                "coverage_restored": 0,
                "excluded": 0,
            },
            "revealed": [],
            "appeared": [],
            "vanished": [],
            "changed": [],
        }

    coverage_mode, coverage = _coverage_changes(before_doc, after_doc)
    affected = {e["check_id"] for items in coverage.values() for e in items}
    before_stages, after_stages = before_doc.get("stages", {}), after_doc.get("stages", {})
    revealed: list[dict[str, str]] = []
    revealed_pass = 0
    revealed_fail = 0
    revealed_error = 0
    appeared: list[dict[str, str]] = []
    vanished: list[dict[str, str]] = []
    changed: list[dict[str, str]] = []
    unchanged = 0

    for cid in sorted(set(before_map) | set(after_map)):
        b_st = before_map.get(cid, "absent")
        a_st = after_map.get(cid, "absent")
        if b_st == a_st:
            if cid in affected:
                continue
            stage_key = cid.removeprefix("stage:")
            prev, curr = before_stages.get(stage_key, {}), after_stages.get(stage_key, {})
            if ("counted_as" in prev and "counted_as" in curr and
                    (prev["counted_as"] != curr["counted_as"] or bool(prev.get("stale")) != bool(curr.get("stale")))):
                changed.append({"check_id": cid, "before": prev["counted_as"], "after": curr["counted_as"],
                                "reason": "eligibility"})
            else:
                unchanged += 1
            continue
        if b_st in ("absent", "not_run") and a_st in _EXECUTED_STATUSES:
            revealed.append({"check_id": cid, "before": b_st, "after": a_st})
            if a_st == "pass":
                revealed_pass += 1
            elif a_st == "fail":
                revealed_fail += 1
            else:
                revealed_error += 1
        elif b_st == "pass" and a_st in ("fail", "error"):
            appeared.append({"check_id": cid, "before": b_st, "after": a_st})
        elif b_st in ("fail", "error") and a_st == "pass":
            vanished.append({"check_id": cid, "before": b_st, "after": a_st})
        else:
            changed.append({"check_id": cid, "before": b_st, "after": a_st})

    regressed = len(appeared) > 0
    new_findings_revealed = (revealed_fail + revealed_error) > 0
    if regressed:
        status = "regressed"
    elif coverage["coverage_lost"]:
        status = "coverage_lost"
    elif new_findings_revealed:
        status = "revealed_findings"
    elif vanished:
        status = "improved"
    elif coverage["coverage_restored"]:
        status = "coverage_restored"
    elif revealed or changed or coverage["excluded"]:
        status = "changed"
    else:
        status = "unchanged"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "regressed": regressed,
        "new_findings_revealed": new_findings_revealed,
        "coverage_mode": coverage_mode,
        **coverage,
        "counts": {
            **{name: len(entries) for name, entries in coverage.items()},
            "revealed": len(revealed),
            "revealed_pass": revealed_pass,
            "revealed_fail": revealed_fail,
            "revealed_error": revealed_error,
            "appeared": len(appeared),
            "vanished": len(vanished),
            "changed": len(changed),
            "unchanged": unchanged,
        },
        "revealed": revealed,
        "appeared": appeared,
        "vanished": vanished,
        "changed": changed,
    }


# --- v0.60.0: representation provenance, covariate control balance, query provenance ---

REPRESENTATION_STATUSES = ("healthy", "degenerate", "uninitialized", "invalid_input")
CONTROL_BALANCE_STATUSES = ("balanced", "imbalanced", "shortfall", "underpowered", "undetermined")
CONTROL_TOLERANCE_KINDS = ("standardized", "absolute")
BASIS_TIERS = ("execution_oracle", "recomputed", "static_declaration", "heuristic", "undeclared")
_EXECUTION_BASIS_TIERS = frozenset({"execution_oracle", "recomputed"})
QUERY_PROVENANCE_STATUSES = (
    "verified",
    "truncated",
    "build_mismatch",
    "binding_mismatch",
    "incomplete",
    "undetermined",
)
_MAX_AUDIT_VECTORS = 100_000
_MAX_AUDIT_DIMS = 16_384


def representation_provenance_audit(spec: Any, *, norm_floor: float = 1e-12) -> dict[str, Any]:
    """Audit numeric representation vectors for degenerate or uninitialized outputs (v0.60.0).

    Informed by Sánchez Andreu (arXiv:2601.11415), where a checkpoint key
    mismatch left encoder weights uninitialized (~1e-12 norms) while downstream
    numerical metrics still reproduced cleanly. Emits counts, booleans, rounded
    dimensionless shares and closed caveat codes only; never raw vectors, values
    or field names.
    """
    invalid_base: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "invalid_input",
        "healthy": False,
        "vectors_checked": 0,
        "distinct_dimensions": 0,
        "non_finite_vectors": 0,
        "zero_norm_vectors": 0,
        "constant_vectors": 0,
        "collapsed_feature_spread": False,
        "zero_norm_share": None,
        "constant_vector_share": None,
        "weights_loaded": None,
        "checkpoint_bound": False,
        "caveats": ["invalid_representation_spec"],
    }
    if not isinstance(spec, dict):
        return invalid_base
    floor = _value(norm_floor)
    if floor is None or floor < 0.0:
        return invalid_base

    raw_vectors = spec.get("vectors")
    if not isinstance(raw_vectors, list) or not raw_vectors or len(raw_vectors) > _MAX_AUDIT_VECTORS:
        return invalid_base

    weights_loaded = spec.get("weights_loaded")
    if weights_loaded is not None and type(weights_loaded) is not bool:
        return invalid_base
    checkpoint_sha = spec.get("checkpoint_sha256")
    if checkpoint_sha is not None and (not isinstance(checkpoint_sha, str) or not checkpoint_sha.strip()):
        return invalid_base
    checkpoint_bound = isinstance(checkpoint_sha, str) and len(checkpoint_sha.strip()) == 64 \
        and all(ch in "0123456789abcdefABCDEF" for ch in checkpoint_sha.strip())

    parsed_rows: list[list[float]] = []
    dims: set[int] = set()
    non_finite = 0
    zero_norm = 0
    constant_vecs = 0

    for vec in raw_vectors:
        if not isinstance(vec, list) or not vec or len(vec) > _MAX_AUDIT_DIMS:
            return invalid_base
        dims.add(len(vec))
        nums: list[float] = []
        bad = False
        for coord in vec:
            val = _value(coord)
            if val is None:
                bad = True
                break
            nums.append(val)
        if bad:
            non_finite += 1
            continue
        parsed_rows.append(nums)
        norm = math.hypot(*nums)
        if norm <= floor:
            zero_norm += 1
        if len(nums) >= 2 and (max(nums) - min(nums)) <= floor:
            constant_vecs += 1

    collapsed_spread = False
    if len(dims) == 1 and len(parsed_rows) >= 2:
        width = next(iter(dims))
        collapsed_spread = True
        for col in range(width):
            col_vals = [row[col] for row in parsed_rows]
            if (max(col_vals) - min(col_vals)) > floor:
                collapsed_spread = False
                break

    checked = len(raw_vectors)
    zero_share = round(zero_norm / checked, 6)
    const_share = round(constant_vecs / checked, 6)
    caveats: list[str] = []
    if len(dims) > 1:
        caveats.append("dimension_mismatch")
    if non_finite > 0:
        caveats.append("non_finite_values")
    if weights_loaded is False:
        caveats.append("weights_not_loaded")
    if checkpoint_sha is not None and not checkpoint_bound:
        caveats.append("malformed_checkpoint_digest")
    if zero_norm > 0:
        caveats.append("zero_or_near_zero_norm")
    if constant_vecs > 0:
        caveats.append("constant_vectors_present")
    if collapsed_spread:
        caveats.append("collapsed_cross_row_spread")

    if len(dims) > 1 or non_finite > 0 or (checkpoint_sha is not None and not checkpoint_bound):
        status = "invalid_input"
    elif weights_loaded is False or zero_norm == checked:
        status = "uninitialized"
    elif zero_norm > 0 or constant_vecs > 0 or collapsed_spread:
        status = "degenerate"
    else:
        status = "healthy"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "healthy": status == "healthy",
        "vectors_checked": checked,
        "distinct_dimensions": len(dims),
        "non_finite_vectors": non_finite,
        "zero_norm_vectors": zero_norm,
        "constant_vectors": constant_vecs,
        "collapsed_feature_spread": collapsed_spread,
        "zero_norm_share": zero_share,
        "constant_vector_share": const_share,
        "weights_loaded": weights_loaded,
        "checkpoint_bound": checkpoint_bound,
        "caveats": caveats,
    }


def _mean_std(values: list[float]) -> tuple[float, float] | None:
    try:
        mean = statistics.fmean(values)
        if not math.isfinite(mean):
            return None
        diffs = [x - mean for x in values]
        if any(not math.isfinite(d) for d in diffs):
            return None
        std = math.hypot(*diffs) / math.sqrt(len(values))
    except (ValueError, OverflowError, ArithmeticError):
        return None
    if not math.isfinite(std):
        return None
    return mean, std


def _finite_series(raw: Any) -> list[float] | None:
    if not isinstance(raw, list) or not raw:
        return None
    out: list[float] = []
    for item in raw:
        val = _value(item)
        if val is None:
            return None
        out.append(val)
    return out


def control_balance_audit(spec: Any, *, default_smd_tolerance: float = 0.1) -> dict[str, Any]:
    """Audit a covariate-matched control sample contract (v0.60.0).

    Informed by AstroQ `POST /api/v1/controls/sample` (`seed`, `shortfall`,
    `candidates_per_target`, `balance.<cov>`). Accepts either summary statistics
    (`targets_mean`, `controls_mean`, `targets_std`, `controls_std`) or raw
    numeric `targets`/`controls` series (recomputed independently). Returns only
    counts, booleans, rounded balance statistics (standardized SMD and raw-unit
    max mean difference) and closed caveat codes; never covariate names or raw
    input series.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "balanced": False,
        "seeded": False,
        "shortfall": 0,
        "covariates_checked": 0,
        "imbalanced_covariates": 0,
        "max_abs_smd": None,
        "max_abs_diff": None,
        "thin_pool": False,
        "caveats": ["invalid_control_balance_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    default_tol = _value(default_smd_tolerance)
    if default_tol is None or default_tol <= 0.0:
        return undetermined

    covariates = spec.get("covariates")
    if covariates is None:
        covariates = spec.get("balance")
    if not isinstance(covariates, dict) or not covariates:
        return undetermined

    seed = spec.get("seed")
    seeded = type(seed) is int
    if seed is not None and not seeded:
        return undetermined

    shortfall = spec.get("shortfall", 0)
    if type(shortfall) is not int or shortfall < 0:
        return undetermined

    zero_targets = False
    has_req = "targets_requested" in spec
    has_matched = "targets_matched" in spec
    if has_req:
        req = spec["targets_requested"]
        if type(req) is not int or req < 0:
            return undetermined
        if req == 0:
            zero_targets = True
    if has_matched:
        matched = spec["targets_matched"]
        if type(matched) is not int or matched < 0:
            return undetermined
        if matched == 0:
            zero_targets = True
    if has_req and has_matched:
        req = spec["targets_requested"]
        matched = spec["targets_matched"]
        if matched > req:
            return undetermined
        derived = req - matched
        if "shortfall" in spec and shortfall != derived:
            return undetermined
        shortfall = derived

    thin_pool = False
    pool = spec.get("candidates_per_target")
    if pool is not None:
        if not isinstance(pool, dict):
            return undetermined
        p_min = _value(pool.get("min"))
        p_med = _value(pool.get("median"))
        p_max = _value(pool.get("max"))
        if p_min is None or p_med is None or p_max is None or p_min < 0 or p_min > p_med or p_med > p_max:
            return undetermined
        if p_min < 1.0 or p_med < 3.0:
            thin_pool = True

    imbalanced = 0
    zero_var_mismatch = 0
    smd_overflow = False
    max_smd: float | None = None
    max_diff: float | None = None

    for entry in covariates.values():
        if not isinstance(entry, dict):
            return undetermined
        tol_kind = entry.get("tolerance_kind", "standardized")
        if not isinstance(tol_kind, str) or tol_kind not in CONTROL_TOLERANCE_KINDS:
            return undetermined
        tol = _value(entry.get("tolerance", default_tol if tol_kind == "standardized" else None))
        if tol is None or tol < 0.0:
            return undetermined

        if "targets" in entry or "controls" in entry:
            t_series = _finite_series(entry.get("targets"))
            c_series = _finite_series(entry.get("controls"))
            if t_series is None or c_series is None:
                return undetermined
            t_stats = _mean_std(t_series)
            c_stats = _mean_std(c_series)
            if t_stats is None or c_stats is None:
                return undetermined
            t_mean, t_std = t_stats
            c_mean, c_std = c_stats
        else:
            t_mean = _value(entry.get("targets_mean"))
            c_mean = _value(entry.get("controls_mean"))
            t_std = _value(entry.get("targets_std"))
            c_std = _value(entry.get("controls_std"))
            if t_mean is None or c_mean is None or t_std is None or c_std is None or t_std < 0.0 or c_std < 0.0:
                return undetermined

        diff = abs(t_mean - c_mean)
        pooled = math.hypot(t_std, c_std) / math.sqrt(2.0)
        if not (math.isfinite(diff) and math.isfinite(pooled)):
            return undetermined
        max_diff = diff if max_diff is None else max(max_diff, diff)

        if tol_kind == "absolute":
            if diff > tol:
                imbalanced += 1
            if pooled > 0.0:
                smd = diff / pooled
                if math.isfinite(smd):
                    max_smd = smd if max_smd is None else max(max_smd, smd)
                else:
                    smd_overflow = True
        else:
            if pooled == 0.0:
                if diff > 0.0:
                    imbalanced += 1
                    zero_var_mismatch += 1
                else:
                    max_smd = 0.0 if max_smd is None else max_smd
            else:
                smd = diff / pooled
                if not math.isfinite(smd):
                    imbalanced += 1
                    smd_overflow = True
                else:
                    max_smd = smd if max_smd is None else max(max_smd, smd)
                    if smd > tol:
                        imbalanced += 1

    caveats: list[str] = []
    if not seeded:
        caveats.append("unseeded_sampling")
    if zero_targets:
        caveats.append("zero_targets")
    if shortfall > 0:
        caveats.append("control_shortfall")
    if imbalanced > 0:
        caveats.append("covariate_imbalance")
    if zero_var_mismatch > 0:
        caveats.append("zero_variance_covariate_mismatch")
    if smd_overflow:
        caveats.append("smd_overflow_imbalance")
    if thin_pool:
        caveats.append("thin_candidate_pool")

    if shortfall > 0:
        status = "shortfall"
    elif imbalanced > 0:
        status = "imbalanced"
    elif thin_pool or zero_targets:
        status = "underpowered"
    else:
        status = "balanced"

    result = {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "balanced": status == "balanced",
        "seeded": seeded,
        "shortfall": shortfall,
        "covariates_checked": len(covariates),
        "imbalanced_covariates": imbalanced,
        "max_abs_smd": None if (max_smd is None or smd_overflow) else round(max_smd, 6),
        "max_abs_diff": None if max_diff is None else round(max_diff, 6),
        "thin_pool": thin_pool,
        "caveats": caveats,
    }
    if status == "balanced":
        # v0.61.0 FlashProve close-variant disclosure: an SMD threshold pass is not exact agreement.
        result.update({"tolerance_basis": "threshold", "tolerance_kind": "smd_tolerance",
                       "tolerance_value": round(float(default_tol), 6), "close_variant_possible": True})
    return result


def _nonempty_build_map(raw: Any) -> tuple[bool, dict[str, str]]:
    if not isinstance(raw, dict):
        return False, {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not k.strip() or not isinstance(v, str) or not v.strip():
            return False, {}
        nk = k.strip()
        if nk in out:
            return False, {}
        out[nk] = v.strip()
    return True, out


def _exact_decimal(value: Any) -> Decimal | None:
    if type(value) is bool:
        return None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    return None


def query_provenance_audit(spec: Any) -> dict[str, Any]:
    """Audit query truncation, table build provenance, basis tier and numeric binding (v0.60.0).

    Informed by AstroQ `POST /api/v1/query` (`truncated`, `tables: {layer: build_id}`,
    `provenance[]`), Fang Zhou (arXiv:2611.05251, two-point reported-vs-artifact count
    binding), and BioQ `/ot_stage_basis` (`execution_oracle`/`recomputed` vs
    `static_declaration`/`heuristic`/`undeclared`). Emits counts, booleans, closed status
    and caveats only; never table names, build IDs, keys or values.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "verified": False,
        "truncated": None,
        "tables_declared": 0,
        "shared_tables": 0,
        "build_mismatches": 0,
        "provenance_records": 0,
        "incomplete_records": 0,
        "execution_backed_records": 0,
        "static_or_heuristic_records": 0,
        "undeclared_basis_records": 0,
        "execution_backed_share": None,
        "static_only_warning": False,
        "bound_metrics_checked": 0,
        "binding_mismatches": 0,
        "caveats": ["invalid_query_provenance_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    truncated = spec.get("truncated")
    if type(truncated) is not bool:
        return undetermined

    ok_tables, tables = _nonempty_build_map(spec.get("tables"))
    if not ok_tables or not tables:
        return undetermined

    shared_tables = 0
    build_mismatches = 0
    if "reference_tables" in spec and spec["reference_tables"] is not None:
        ok_ref, ref_tables = _nonempty_build_map(spec["reference_tables"])
        if not ok_ref or not ref_tables:
            return undetermined
        for name, build_id in tables.items():
            if name in ref_tables:
                shared_tables += 1
                if ref_tables[name] != build_id:
                    build_mismatches += 1
        if shared_tables == 0:
            build_mismatches += 1

    records = spec.get("provenance")
    if not isinstance(records, list) or not records:
        return undetermined
    incomplete = 0
    exec_backed = 0
    static_backed = 0
    undeclared_basis = 0
    for rec in records:
        if not isinstance(rec, dict):
            return undetermined
        bid = rec.get("build_id")
        ret = rec.get("retrieved_at")
        lic = rec.get("license")
        tier = rec.get("basis_tier", "undeclared")
        if not isinstance(tier, str) or tier not in BASIS_TIERS:
            return undetermined
        if not (isinstance(bid, str) and bid.strip() and isinstance(ret, str) and ret.strip()
                and isinstance(lic, str) and lic.strip()):
            incomplete += 1
        if tier in _EXECUTION_BASIS_TIERS:
            exec_backed += 1
        else:
            static_backed += 1
            if tier == "undeclared":
                undeclared_basis += 1

    bound_checked = 0
    binding_mismatches = 0
    if "reported_counts" in spec or "artifact_counts" in spec:
        rep = spec.get("reported_counts")
        art = spec.get("artifact_counts")
        if not isinstance(rep, dict) or not isinstance(art, dict) or not rep:
            return undetermined
        for key, r_val in rep.items():
            if not isinstance(key, str) or not key.strip():
                return undetermined
            r_dec = _exact_decimal(r_val)
            a_dec = _exact_decimal(art.get(key)) if key in art else None
            if r_dec is None:
                return undetermined
            bound_checked += 1
            if a_dec is None or r_dec != a_dec:
                binding_mismatches += 1

    total_recs = len(records)
    exec_share = round(exec_backed / total_recs, 6)
    static_only = exec_backed == 0 and static_backed > 0

    caveats: list[str] = []
    if truncated:
        caveats.append("result_truncated")
    if build_mismatches > 0:
        caveats.append("table_build_mismatch")
    if binding_mismatches > 0:
        caveats.append("reported_artifact_count_mismatch")
    if incomplete > 0:
        caveats.append("incomplete_provenance_record")
    if undeclared_basis > 0:
        caveats.append("undeclared_basis_tier")
    if static_only:
        caveats.append("static_or_heuristic_basis_only")

    if truncated:
        status = "truncated"
    elif build_mismatches > 0:
        status = "build_mismatch"
    elif binding_mismatches > 0:
        status = "binding_mismatch"
    elif incomplete > 0:
        status = "incomplete"
    else:
        status = "verified"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "verified": status == "verified",
        "truncated": truncated,
        "tables_declared": len(tables),
        "shared_tables": shared_tables,
        "build_mismatches": build_mismatches,
        "provenance_records": total_recs,
        "incomplete_records": incomplete,
        "execution_backed_records": exec_backed,
        "static_or_heuristic_records": static_backed,
        "undeclared_basis_records": undeclared_basis,
        "execution_backed_share": exec_share,
        "static_only_warning": static_only,
        "bound_metrics_checked": bound_checked,
        "binding_mismatches": binding_mismatches,
        "caveats": caveats,
    }


# ---------------------------------------------------------------------------
# v0.63.0 offline epistemic contracts (BioQ & AstroQ, pure stdlib, zero leaks)
# ---------------------------------------------------------------------------

EXTENDED_LAYER_STATUSES: tuple[str, ...] = (*LAYER_STATUSES, "policy_locked")
_EXTENDED_LAYER_SET: frozenset[str] = frozenset(EXTENDED_LAYER_STATUSES)
TWO_STAGE_FOUND_BY: tuple[str, ...] = ("primary", "secondary", "both")
TWO_STAGE_STAGE_STATUSES: tuple[str, ...] = ("ok", "error", "timeout", "unavailable")
THREE_VALUED_BOOLEANS: tuple[str, ...] = ("true", "false", "unknown")
SENTINEL_STATUSES: tuple[str, ...] = ("reported", "NR", "null")
CALL_TIER_MODES: tuple[str, ...] = ("ga", "evalue")
REDISTRIBUTION_STATUSES: tuple[str, ...] = ("open", "non-commercial", "unconfirmed")
_SHA256_HEX_CHARS: frozenset[str] = frozenset("0123456789abcdefABCDEF")


def normalize_layer_status_extended(value: Any) -> str:
    """Normalize one layer status across the 7-state vocabulary (adding `policy_locked`).

    Informed by AstroQ `/api/v1/microlensing/lightcurve` (403 policy-locked):
    keeps `LAYER_STATUSES` unchanged for v0.45+ callers while distinguishing
    policy-restricted access (`policy_locked`) from `miss`, `not_applicable`,
    and `unavailable`. Unknown values fail closed as `unavailable`.
    """
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in _EXTENDED_LAYER_SET:
            return norm
    return "unavailable"


def layer_employment_extended(spec: Any) -> dict[str, Any]:
    """7-state layer employment accounting separating `policy_locked` from absence (v0.63.0).

    Emits counts, booleans and closed-enum caveats only; never layer names.
    """
    counts: dict[str, int] = dict.fromkeys(EXTENDED_LAYER_STATUSES, 0)
    raw_layers = spec.get("layers") if isinstance(spec, dict) else None
    if not isinstance(raw_layers, dict) or not raw_layers:
        return {
            "schema_version": SCHEMA_VERSION,
            "declared": 0,
            "applicable": 0,
            "answered": 0,
            "counts": counts,
            "absence_proven": None,
            "caveats": ["no_layer_declared"],
        }
    for entry in raw_layers.values():
        raw_st = entry.get("status") if isinstance(entry, dict) else entry
        st = normalize_layer_status_extended(raw_st)
        counts[st] += 1

    declared = sum(counts.values())
    applicable = declared - counts["not_applicable"]
    answered = counts["hit"] + counts["miss"]

    caveats: list[str] = []
    if counts["not_applicable"] > 0:
        caveats.append("layers_cannot_address_check")
    if counts["policy_locked"] > 0:
        caveats.append("layers_policy_locked")
    if counts["unavailable"] > 0:
        caveats.append("layers_unavailable")
    if counts["timeout"] > 0:
        caveats.append("layers_timed_out")
    if counts["error"] > 0:
        caveats.append("layers_errored")

    if applicable == 0:
        absence_proven: bool | None = None
    elif counts["hit"] > 0:
        absence_proven = False
        caveats.append("absence_not_proven_while_a_layer_hit")
    elif counts["policy_locked"] == 0 and counts["unavailable"] == 0 and counts["timeout"] == 0 and counts["error"] == 0:
        absence_proven = True
        caveats.append("absence_proven_by_all_applicable_layers")
    else:
        absence_proven = False

    return {
        "schema_version": SCHEMA_VERSION,
        "declared": declared,
        "applicable": applicable,
        "answered": answered,
        "counts": counts,
        "absence_proven": absence_proven,
        "caveats": caveats,
    }


def two_stage_engine_merge_audit(spec: Any) -> dict[str, Any]:
    """Non-blended two-stage engine merge & fail-closed atomicity audit (v0.63.0).

    Conceptually informed by BioQ `POST /semantic_search`:
      - refuses synthetic blended scores across incommensurable engines;
      - enforces fail-closed atomicity (partial single-stage hits when the
        other stage failed/timed out are rejected);
      - requires closed-enum `found_by` (`primary|secondary|both`) and explicit
        `regime = "primary_no_hit"` shift when only secondary returned hits.
    Emits counts, booleans and closed-enum labels only; never item IDs or scores.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "passed": False,
        "found_by_counts": dict.fromkeys(TWO_STAGE_FOUND_BY, 0),
        "blended_score_detected": False,
        "fail_closed_intact": False,
        "regime_shift_detected": False,
        "caveats": ["invalid_two_stage_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    stages = spec.get("stages")
    items = spec.get("items")
    if not isinstance(stages, dict) or not isinstance(items, list):
        return undetermined
    p_st = stages.get("primary")
    s_st = stages.get("secondary")
    if p_st not in TWO_STAGE_STAGE_STATUSES or s_st not in TWO_STAGE_STAGE_STATUSES:
        return undetermined

    blended = spec.get("blended_score_present", False)
    if type(blended) is not bool:
        return undetermined
    regime = spec.get("regime", "standard")
    if not isinstance(regime, str) or regime not in ("standard", "primary_no_hit"):
        return undetermined

    counts: dict[str, int] = dict.fromkeys(TWO_STAGE_FOUND_BY, 0)
    for item in items:
        if not isinstance(item, dict):
            return undetermined
        fb = item.get("found_by")
        if fb not in TWO_STAGE_FOUND_BY:
            return undetermined
        item_blend = item.get("blended_score", False)
        if type(item_blend) is not bool:
            return undetermined
        if item_blend:
            blended = True
        counts[fb] += 1

    stage_failed = p_st != "ok" or s_st != "ok"
    fail_closed_intact = not (stage_failed and len(items) > 0)
    primary_hits = counts["primary"] + counts["both"]
    secondary_only = counts["secondary"]
    needs_regime_shift = (not stage_failed) and primary_hits == 0 and secondary_only > 0

    caveats: list[str] = []
    if not fail_closed_intact:
        caveats.append("partial_single_stage_leak")
    if blended:
        caveats.append("synthetic_score_blending_forbidden")
    if stage_failed and fail_closed_intact:
        caveats.append("fail_closed_empty_on_stage_failure")
    if needs_regime_shift and regime != "primary_no_hit":
        caveats.append("undisclosed_regime_shift")
    elif needs_regime_shift:
        caveats.append("primary_no_hit_secondary_leads_only")

    if not fail_closed_intact:
        status = "fail_closed_violation"
    elif blended:
        status = "blended_score_violation"
    elif needs_regime_shift and regime != "primary_no_hit":
        status = "undisclosed_regime_shift"
    elif stage_failed:
        status = "stage_unavailable"
    elif needs_regime_shift:
        status = "regime_shift"
    else:
        status = "verified"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "passed": status in ("verified", "regime_shift"),
        "primary_stage_ok": p_st == "ok",
        "secondary_stage_ok": s_st == "ok",
        "items_checked": len(items),
        "found_by_counts": counts,
        "blended_score_detected": blended,
        "fail_closed_intact": fail_closed_intact,
        "regime_shift_detected": needs_regime_shift,
        "caveats": caveats,
    }


def hierarchy_rollup_audit(spec: Any) -> dict[str, Any]:
    """Inclusive rollup vs exact-node count separation & DAG anti-subtraction audit (v0.63.0).

    Conceptually informed by BioQ `GET /biome`:
      - verifies inclusive `rollup_count` and direct `exact_count` are kept separate
        and satisfy `rollup_count >= exact_count`;
      - forbids naive `rollup(parent) - rollup(child)` subtraction whenever DAG /
        multi-parent overlapping membership exists.
    Emits counts, booleans and closed-enum labels only; never node identifiers.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "passed": False,
        "nodes_checked": 0,
        "missing_exact_nodes": 0,
        "monotonicity_violations": 0,
        "overlap_nodes": 0,
        "caveats": ["invalid_hierarchy_rollup_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    is_dag = spec.get("is_dag", False)
    subtraction_used = spec.get("subtraction_used", False)
    nodes = spec.get("nodes")
    if type(is_dag) is not bool or type(subtraction_used) is not bool or not isinstance(nodes, list) or not nodes:
        return undetermined

    missing_exact = 0
    mono_violations = 0
    overlap_nodes = 0
    for node in nodes:
        if not isinstance(node, dict):
            return undetermined
        rollup = node.get("rollup_count")
        if type(rollup) is not int or rollup < 0:
            return undetermined
        exact = node.get("exact_count")
        if exact is None:
            missing_exact += 1
        elif type(exact) is not int or exact < 0:
            return undetermined
        elif rollup < exact:
            mono_violations += 1
        if "child_rollup_sum" in node and node["child_rollup_sum"] is not None:
            csum = node["child_rollup_sum"]
            if type(csum) is not int or csum < 0:
                return undetermined
            if csum > rollup:
                overlap_nodes += 1

    has_overlap = is_dag or overlap_nodes > 0
    invalid_sub = has_overlap and subtraction_used

    caveats: list[str] = []
    if missing_exact > 0:
        caveats.append("exact_node_count_missing")
    if mono_violations > 0:
        caveats.append("rollup_below_exact_count")
    if overlap_nodes > 0:
        caveats.append("multi_parent_overlap_detected")
    if invalid_sub:
        caveats.append("dag_overlap_subtraction_forbidden")

    if invalid_sub:
        status = "invalid_dag_subtraction"
    elif mono_violations > 0:
        status = "monotonicity_violation"
    elif missing_exact > 0:
        status = "missing_exact_separation"
    else:
        status = "verified"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "passed": status == "verified",
        "is_dag": has_overlap,
        "subtraction_used": subtraction_used,
        "nodes_checked": len(nodes),
        "missing_exact_nodes": missing_exact,
        "monotonicity_violations": mono_violations,
        "overlap_nodes": overlap_nodes,
        "caveats": caveats,
    }


def split_half_replication_audit(spec: Any) -> dict[str, Any]:
    """Disjoint split-half internal replication & non-independence disclosure audit (v0.63.0).

    Conceptually informed by BioQ `GET /immune_cell`: verifies that internal
    replication halves are strictly disjoint, sufficiently powered, meet their
    agreement threshold, and disclose that split-half agreement is internal
    consistency rather than independent external replication.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "passed": False,
        "disjoint_halves": False,
        "non_independent_disclosed": False,
        "caveats": ["invalid_split_half_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    disjoint = spec.get("disjoint_halves")
    shared = spec.get("shared_units", 0)
    half_a = spec.get("half_a_n")
    half_b = spec.get("half_b_n")
    min_half = spec.get("min_half_n", 5)
    agreement = _value(spec.get("agreement"))
    min_agreement = _value(spec.get("min_agreement", 0.7))
    disclosed = spec.get("non_independent_disclosed")

    if (
        type(disjoint) is not bool
        or type(shared) is not int or shared < 0
        or type(half_a) is not int or half_a < 0
        or type(half_b) is not int or half_b < 0
        or type(min_half) is not int or min_half < 1
        or agreement is None or not (-1.0 <= agreement <= 1.0)
        or min_agreement is None or not (-1.0 <= min_agreement <= 1.0)
        or type(disclosed) is not bool
    ):
        return undetermined

    caveats: list[str] = []
    if (not disjoint) or shared > 0:
        caveats.append("non_disjoint_split_halves")
    if not disclosed:
        caveats.append("non_independence_undisclosed")
    if half_a < min_half or half_b < min_half:
        caveats.append("underpowered_split_half")
    if agreement < min_agreement:
        caveats.append("split_half_agreement_below_threshold")

    if (not disjoint) or shared > 0:
        status = "non_disjoint_violation"
    elif not disclosed:
        status = "non_independence_undisclosed"
    elif half_a < min_half or half_b < min_half:
        status = "underpowered"
    elif agreement < min_agreement:
        status = "replication_failed"
    else:
        status = "replicated"

    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "passed": status == "replicated",
        "disjoint_halves": disjoint and shared == 0,
        "shared_units": shared,
        "half_a_n": half_a,
        "half_b_n": half_b,
        "agreement": round(agreement, 6),
        "non_independent_disclosed": disclosed,
        "caveats": caveats,
    }
    if status == "replicated":
        out.update({
            "tolerance_basis": "threshold",
            "tolerance_kind": "min_agreement",
            "tolerance_value": round(min_agreement, 6),
            "close_variant_possible": True,
        })
    return out


def applicability_3vl_audit(spec: Any) -> dict[str, Any]:
    """3-valued logic, NR sentinel, in-domain gating, lower-bound coverage & call-tier audit (v0.63.0).

    Conceptually informed by BioQ `/topology` (3VL `true|false|unknown`),
    `/gwas_ancestry` (`'NR'` vs `NULL`), `/tox/predict` (`in_domain` gating),
    `/domain` (`coverage: "lower_bound"` on truncated slices), and `/hmmscan`
    (curated `ga` vs exploratory `evalue` call-tier separation).
    Emits counts, booleans and closed-enum caveats only.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "passed": False,
        "violation_count": 0,
        "caveats": ["invalid_applicability_3vl_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    sections = ("derived_booleans", "sentinels", "domain_checks", "truncated", "call_tiers")
    if not any(k in spec for k in sections):
        return undetermined

    unknown_coerced = 0
    nr_collapsed = 0
    out_of_domain_eval = 0
    truncated_unmarked = 0
    tier_conflated = 0
    partial_lower_bound = False
    booleans_checked = 0
    sentinels_checked = 0
    domain_checked = 0
    tiers_checked = 0

    if "derived_booleans" in spec:
        raw_b = spec["derived_booleans"]
        if not isinstance(raw_b, list):
            return undetermined
        for item in raw_b:
            if not isinstance(item, dict) or item.get("value") not in THREE_VALUED_BOOLEANS:
                return undetermined
            coerced = item.get("coerced_unknown_to_false", False)
            if type(coerced) is not bool:
                return undetermined
            booleans_checked += 1
            if coerced:
                unknown_coerced += 1

    if "sentinels" in spec:
        raw_s = spec["sentinels"]
        if not isinstance(raw_s, list):
            return undetermined
        for item in raw_s:
            if not isinstance(item, dict) or item.get("status") not in SENTINEL_STATUSES:
                return undetermined
            collapsed = item.get("nr_collapsed_to_null", False)
            if type(collapsed) is not bool:
                return undetermined
            sentinels_checked += 1
            if collapsed:
                nr_collapsed += 1

    if "domain_checks" in spec:
        raw_d = spec["domain_checks"]
        if not isinstance(raw_d, list):
            return undetermined
        for item in raw_d:
            if not isinstance(item, dict) or type(item.get("in_domain")) is not bool:
                return undetermined
            verdict = item.get("verdict")
            if verdict not in ("pass", "fail", "abstain", "not_applicable"):
                return undetermined
            domain_checked += 1
            if not item["in_domain"] and verdict in ("pass", "fail"):
                out_of_domain_eval += 1

    if "truncated" in spec:
        trunc = spec["truncated"]
        cov = spec.get("coverage", "complete")
        if type(trunc) is not bool or cov not in ("complete", "lower_bound"):
            return undetermined
        if trunc and cov != "lower_bound":
            truncated_unmarked += 1
        elif trunc and cov == "lower_bound":
            partial_lower_bound = True

    if "call_tiers" in spec:
        raw_t = spec["call_tiers"]
        if not isinstance(raw_t, list):
            return undetermined
        for item in raw_t:
            if not isinstance(item, dict) or item.get("mode") not in CALL_TIER_MODES:
                return undetermined
            conflated = item.get("conflated", False)
            if type(conflated) is not bool:
                return undetermined
            tiers_checked += 1
            if conflated:
                tier_conflated += 1

    caveats: list[str] = []
    if unknown_coerced > 0:
        caveats.append("unknown_coerced_to_false")
    if nr_collapsed > 0:
        caveats.append("nr_sentinel_collapsed_to_null")
    if out_of_domain_eval > 0:
        caveats.append("out_of_domain_evaluated")
    if truncated_unmarked > 0:
        caveats.append("truncated_missing_lower_bound")
    if tier_conflated > 0:
        caveats.append("call_tiers_conflated")
    if partial_lower_bound:
        caveats.append("coverage_is_lower_bound")

    violations = unknown_coerced + nr_collapsed + out_of_domain_eval + truncated_unmarked + tier_conflated
    if violations > 0:
        status = "violation"
    elif partial_lower_bound:
        status = "partial_lower_bound"
    else:
        status = "verified"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "passed": status in ("verified", "partial_lower_bound"),
        "violation_count": violations,
        "booleans_checked": booleans_checked,
        "unknown_coerced_to_false": unknown_coerced,
        "sentinels_checked": sentinels_checked,
        "nr_collapsed_to_null": nr_collapsed,
        "domain_checks_evaluated": domain_checked,
        "out_of_domain_evaluated": out_of_domain_eval,
        "truncated_unmarked": truncated_unmarked,
        "call_tiers_checked": tiers_checked,
        "tier_conflated": tier_conflated,
        "caveats": caveats,
    }


def reference_calibration_audit(spec: Any) -> dict[str, Any]:
    """Canonical reference-object forward-vs-inverse systematic bias audit (v0.63.0).

    Conceptually informed by AstroQ `GET /api/v1/isochrone` (`solar_check`):
    verifies an oracle/model carries its canonical reference calibration check,
    explicitly discloses any nonzero forward-vs-inverse systematic bias residual,
    and respects declared bias tolerances. Never echoes reference labels or raw values.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "passed": False,
        "checks_evaluated": 0,
        "max_abs_bias": None,
        "exceeded_count": 0,
        "caveats": ["invalid_reference_calibration_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    ref_present = spec.get("reference_present")
    bias_disclosed = spec.get("bias_disclosed")
    residuals = spec.get("residuals")
    if type(ref_present) is not bool or type(bias_disclosed) is not bool:
        return undetermined
    if not ref_present:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": "missing_reference",
            "passed": False,
            "checks_evaluated": 0,
            "max_abs_bias": None,
            "exceeded_count": 0,
            "caveats": ["missing_reference_calibration"],
        }
    if not isinstance(residuals, list) or not residuals:
        return undetermined

    max_bias = 0.0
    exceeded = 0
    max_tol = 0.0
    used_nonzero_tol = False
    for entry in residuals:
        if not isinstance(entry, dict):
            return undetermined
        fwd = _value(entry.get("forward"))
        inv = _value(entry.get("inverse"))
        tol = _value(entry.get("tolerance", 0.0))
        if fwd is None or inv is None or tol is None or tol < 0.0:
            return undetermined
        diff = abs(fwd - inv)
        if not math.isfinite(diff):
            return undetermined
        max_bias = max(max_bias, diff)
        if tol > 0.0:
            used_nonzero_tol = True
            max_tol = max(max_tol, tol)
        if diff > tol:
            exceeded += 1

    caveats: list[str] = []
    if max_bias > 0.0 and not bias_disclosed:
        caveats.append("undisclosed_systematic_bias")
    if exceeded > 0:
        caveats.append("systematic_bias_exceeds_tolerance")

    if exceeded > 0:
        status = "bias_exceeds_tolerance"
    elif max_bias > 0.0 and not bias_disclosed:
        status = "undisclosed_bias"
    else:
        status = "calibrated"

    out: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "passed": status == "calibrated",
        "checks_evaluated": len(residuals),
        "max_abs_bias": round(max_bias, 6),
        "exceeded_count": exceeded,
        "bias_disclosed": bias_disclosed,
        "caveats": caveats,
    }
    if status == "calibrated" and used_nonzero_tol:
        out.update({
            "tolerance_basis": "threshold",
            "tolerance_kind": "max_abs_bias",
            "tolerance_value": round(max_tol, 6),
            "close_variant_possible": True,
        })
    return out


def build_flip_manifest_audit(spec: Any) -> dict[str, Any]:
    """Atomic catalog build-flip proof, manifest, redistribution & deprecation audit (v0.63.0).

    Conceptually informed by AstroQ `/api/v1/catalog` (`flip_basis`, `redistribution_status`,
    `behind_upstream`), `/smallbodies/viz` (build-addressed `{bytes, sha256, count, format}`),
    and `/api/v1/new` (`upcoming_deprecations`). Emits counts, booleans and closed-enum
    statuses only; never echoes dataset names, URLs, or hashes.
    """
    undetermined: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "undetermined",
        "passed": False,
        "caveats": ["invalid_build_flip_spec"],
    }
    if not isinstance(spec, dict):
        return undetermined
    flip = spec.get("flip_basis")
    redist = spec.get("redistribution_status")
    behind = spec.get("behind_upstream", False)
    if (
        not isinstance(flip, dict)
        or redist not in REDISTRIBUTION_STATUSES
        or type(behind) is not bool
    ):
        return undetermined

    c_match = flip.get("chunk_counts_match")
    c_tile = flip.get("chunk_ranges_tile_sky")
    s_ok = flip.get("sentinel_invariants_ok")
    if type(c_match) is not bool or type(c_tile) is not bool or type(s_ok) is not bool:
        return undetermined
    flip_ok = c_match and c_tile and s_ok

    manifest_ok = True
    manifest_checked = False
    if "manifest" in spec and spec["manifest"] is not None:
        man = spec["manifest"]
        if not isinstance(man, dict):
            return undetermined
        manifest_checked = True
        b = man.get("bytes")
        sha = man.get("sha256")
        cnt = man.get("count")
        fmt = man.get("format")
        sha_valid = isinstance(sha, str) and len(sha) == 64 and all(ch in _SHA256_HEX_CHARS for ch in sha)
        manifest_ok = (
            type(b) is int and b > 0
            and sha_valid
            and type(cnt) is int and cnt >= 0
            and isinstance(fmt, str) and bool(fmt.strip())
        )

    lag_days = spec.get("lag_days")
    max_lag_days = spec.get("max_lag_days")
    lag_exceeded = False
    if lag_days is not None:
        if type(lag_days) is not int or lag_days < 0:
            return undetermined
    if max_lag_days is not None:
        if type(max_lag_days) is not int or max_lag_days < 0:
            return undetermined
        if lag_days is not None and lag_days > max_lag_days:
            lag_exceeded = True

    unmapped_deprecations = 0
    deprecations_checked = 0
    if "upcoming_deprecations" in spec and spec["upcoming_deprecations"] is not None:
        deps = spec["upcoming_deprecations"]
        if not isinstance(deps, list):
            return undetermined
        for item in deps:
            if not isinstance(item, dict):
                return undetermined
            in_eng = item.get("in_engine")
            has_rep = item.get("has_replacement")
            has_sun = item.get("has_sunset_date")
            if type(in_eng) is not bool or type(has_rep) is not bool or type(has_sun) is not bool:
                return undetermined
            deprecations_checked += 1
            if in_eng and not (has_rep or has_sun):
                unmapped_deprecations += 1

    caveats: list[str] = []
    if not flip_ok:
        caveats.append("build_flip_proof_incomplete")
    if manifest_checked and not manifest_ok:
        caveats.append("manifest_incomplete_or_invalid")
    if redist == "unconfirmed":
        caveats.append("redistribution_status_unconfirmed")
    if unmapped_deprecations > 0:
        caveats.append("active_deprecation_unmapped")
    if behind or lag_exceeded:
        caveats.append("behind_upstream_lag")

    if not flip_ok:
        status = "flip_incomplete"
    elif manifest_checked and not manifest_ok:
        status = "manifest_invalid"
    elif redist == "unconfirmed":
        status = "redistribution_unconfirmed"
    elif unmapped_deprecations > 0:
        status = "deprecation_unmapped"
    elif behind or lag_exceeded:
        status = "lag_warning"
    else:
        status = "verified"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "passed": status in ("verified", "lag_warning"),
        "flip_ok": flip_ok,
        "manifest_checked": manifest_checked,
        "manifest_ok": manifest_ok,
        "redistribution_status": redist,
        "behind_upstream": behind,
        "lag_exceeded": lag_exceeded,
        "deprecations_checked": deprecations_checked,
        "unmapped_deprecations": unmapped_deprecations,
        "caveats": caveats,
    }


_EP_CONTRACT_KEYS: tuple[str, ...] = (
    "two_stage_merge",
    "hierarchy_rollup",
    "split_half",
    "applicability_3vl",
    "reference_calibration",
    "build_flip_manifest",
    "extended_layers",
)


def epistemic_contracts_bundle_audit(spec: Any) -> dict[str, Any]:
    """Evaluate a v1 bundle of v0.63.0 BioQ/AstroQ offline epistemic contracts (metadata only)."""
    invalid: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "error",
        "contracts_evaluated": 0,
        "passed_contracts": 0,
        "failed_contracts": 0,
        "not_run_contracts": 0,
        "error_contracts": 1,
        "sections": {},
        "caveats": ["invalid_epistemic_contracts_bundle"],
    }
    if not isinstance(spec, dict) or type(spec.get("version")) is not int or spec["version"] != 1:
        return invalid
    present = [k for k in _EP_CONTRACT_KEYS if k in spec]
    unknown = set(spec) - set(_EP_CONTRACT_KEYS) - {"version"}
    if not present or unknown:
        return invalid

    sections: dict[str, dict[str, Any]] = {}
    passed = failed = not_run = errored = 0
    caveats: list[str] = []

    for key in present:
        payload = spec[key]
        if key == "two_stage_merge":
            res = two_stage_engine_merge_audit(payload)
            st = res["status"]
            bucket = "error" if st == "undetermined" else ("not_run" if st == "stage_unavailable" else ("pass" if res["passed"] else "fail"))
        elif key == "hierarchy_rollup":
            res = hierarchy_rollup_audit(payload)
            st = res["status"]
            bucket = "error" if st == "undetermined" else ("pass" if res["passed"] else "fail")
        elif key == "split_half":
            res = split_half_replication_audit(payload)
            st = res["status"]
            bucket = "error" if st == "undetermined" else ("not_run" if st == "underpowered" else ("pass" if res["passed"] else "fail"))
        elif key == "applicability_3vl":
            res = applicability_3vl_audit(payload)
            st = res["status"]
            bucket = "error" if st == "undetermined" else ("pass" if res["passed"] else "fail")
        elif key == "reference_calibration":
            res = reference_calibration_audit(payload)
            st = res["status"]
            bucket = "error" if st == "undetermined" else ("pass" if res["passed"] else "fail")
        elif key == "build_flip_manifest":
            res = build_flip_manifest_audit(payload)
            st = res["status"]
            bucket = "error" if st == "undetermined" else ("pass" if res["passed"] else "fail")
        else:  # extended_layers
            res = layer_employment_extended(payload)
            if res["declared"] == 0:
                bucket = "error"
            elif res["counts"]["policy_locked"] > 0 or res["counts"]["unavailable"] > 0 or res["counts"]["timeout"] > 0:
                bucket = "not_run"
            elif res["counts"]["error"] > 0:
                bucket = "fail"
            else:
                bucket = "pass"
        sections[key] = {"verdict": bucket, **{k: v for k, v in res.items() if k != "schema_version"}}
        for cav in res.get("caveats", ()):
            if cav not in caveats:
                caveats.append(cav)
        if bucket == "pass":
            passed += 1
        elif bucket == "fail":
            failed += 1
        elif bucket == "not_run":
            not_run += 1
        else:
            errored += 1

    if errored > 0:
        overall = "error"
    elif failed > 0:
        overall = "fail"
    elif not_run > 0:
        overall = "not_run"
    else:
        overall = "pass"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": overall,
        "contracts_evaluated": len(present),
        "passed_contracts": passed,
        "failed_contracts": failed,
        "not_run_contracts": not_run,
        "error_contracts": errored,
        "sections": sections,
        "caveats": caveats,
    }
