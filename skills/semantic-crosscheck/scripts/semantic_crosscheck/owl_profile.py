"""OWL 2 profile detection for the ontology a configuration generates (v0.48.0).

Why: stage_reason runs HermiT, a full OWL 2 DL reasoner, on every ontology, even
though the generated ontology (owl.py) uses only a small fragment of OWL. When that
fragment fits the OWL 2 EL profile, the ELK reasoner classifies it in polynomial
time while HermiT's tableau search can take minutes or run out of memory on a large
hierarchy. Detecting the profile first lets the pipeline route EL ontologies to ELK
and cross-check ELK against HermiT, instead of replacing HermiT: HermiT stays the
reference reasoner, ELK is an additional oracle (elk.py).

The detection is syntactic, over the configuration (config.Ontology) and the defined
classes it generates, following the OWL 2 Profiles specification
(https://www.w3.org/TR/owl2-profiles/):

  - OWL 2 EL forbids inverse properties, complement (negation), universal
    restrictions and cardinality restrictions. The generated ontology uses:
      * subclass axioms and pairwise disjointness (allowed in EL),
      * a transitive closure property with a sub-property edge (allowed in EL),
      * domain and range (allowed in EL),
      * existential restrictions (``some``) in defined classes (allowed in EL),
      * ``no_children`` axioms of the form ``C SubClassOf not (edge some Thing)``
        (complement: NOT allowed in EL),
      * defined classes of kind ``has_parent`` and ``class_used_as_part``,
        which use ``Inverse(edge)`` (NOT allowed in EL).
  - Anything outside that fragment is reported as OWL 2 DL (the full profile
    HermiT already reasons over); no QL or RL claim is made, because the
    generated axioms do not use the constructs those profiles are built around
    and a wrong QL/RL label would be worse than the honest DL label.

``detect_profile`` never reads the database and never runs a reasoner, so it is
safe to call from doctor, reason and report.
"""

EL = "EL"
DL = "DL"

# Defined-class kinds whose OWL expression uses Inverse(edge) (owl.definition).
_INVERSE_KINDS = ("has_parent", "class_used_as_part")


def detect_profile(cfg) -> dict:
    """{"profile": "EL" | "DL", "elk_applicable": bool, "reasons": [str, ...]}.

    EL exactly when the generated ontology uses no inverse property and no
    complement. ``reasons`` names every construct that disqualifies EL, in
    configuration order, so a user can see what to change; an EL result lists
    the constructs the decision relied on instead.
    """
    reasons = []
    o = cfg.ontology
    if o.no_children:
        reasons.append("ontology.no_children uses complement (not (edge some Thing)), which OWL 2 EL forbids")
    inverse = sorted({d.kind for d in o.defined if d.kind in _INVERSE_KINDS})
    for kind in inverse:
        reasons.append(f"ontology.defined kind {kind!r} uses Inverse(edge), which OWL 2 EL forbids")
    if reasons:
        return {"profile": DL, "elk_applicable": False, "reasons": reasons}
    relied = ["subclass axioms and disjointness", "existential restrictions (some)",
              "transitive closure property with a sub-property edge", "domain and range"]
    return {"profile": EL, "elk_applicable": True, "reasons": [f"only {r}" for r in relied]}


def route(cfg) -> dict:
    """The reasoning route for a configuration: HermiT alone, or ELK first with
    HermiT as the cross-check.

    {"profile": ..., "primary": "hermit" | "elk", "crosscheck": "hermit" | None,
    "elk_applicable": bool, "reasons": [...]}. HermiT is never dropped: on an
    EL ontology ELK is the fast primary and HermiT stays the oracle its answers
    are compared against (elk.crosscheck); on a DL ontology HermiT is the only
    reasoner.
    """
    detected = detect_profile(cfg)
    if detected["elk_applicable"]:
        return dict(detected, primary="elk", crosscheck="hermit")
    return dict(detected, primary="hermit", crosscheck=None)
