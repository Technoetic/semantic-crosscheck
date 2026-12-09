"""Not-applicable layer status and three-way error separation (v0.45.0; v0.47.0).

Two ideas borrowed from BioQ's `/whereis` contract, kept inside one pure-stdlib
module that imports no generator module:

  * a layer that *cannot address* a check is `not_applicable`, not "unavailable"
    and not "absent" — BioQ reports `hit | miss | unavailable | timeout | error |
    not_applicable` and says a miss of an inapplicable layer is neither a hit nor
    a miss;
  * an absence is proven only when every applicable layer answered
    (`absent_everywhere_is_proven`), never when some layer was unable to look.

The error side is then split three ways with the three-cornered-hat idea from
astro metrology (Survey of Surveys, 2110.09316): with three independent
sources that carry the same quantity, each source's residual against the
mean of the other two separates a source that is off by its own bias from a
source that merely disagrees with one other.

Only counts and closed-enum labels are returned: never ids, keys, values,
SQL, table names or paths.

v0.47.0 adds the *items* half, borrowed from AstroQ's `/object/anomalies`
(and its `/known` rule that `known: null` means undetermined, not novel):
a list of disagreement items is classified in three stages, and the
explanation checks that ran are reported beside the items they explain, so a
suppressed disagreement or a failed check cannot read as agreement.
"""

from __future__ import annotations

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
    if type(value) is bool or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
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
