"""Diagnostic stage maturity labels: stable, beta, or experimental, with the basis recorded.

Pattern adapted from axionMultiPhysics (BSD-3-Clause), which labels each feature's maturity in
its README and defines what beta means. Here the label lives in a registry so it is machine
checked: every CLI stage must carry exactly one label, and ``doctor --maturity`` reports the
registry. A label is a statement about interface stability and verification coverage, not a
quality grade: an experimental stage can be exact on its fixtures while its verdict vocabulary
is still moving.
"""

LEVELS = ("stable", "beta", "experimental")

DEFINITIONS = {
    "stable": "core pipeline stage; interface and check ids are settled",
    "beta": "works and is tested, but the interface or verification coverage may still change",
    "experimental": "opt-in contract; interface and verdict vocabulary may change without notice",
}

# stage -> (level, basis). Every stage in sxc.STAGES must appear exactly once; the test suite
# checks the registry against the CLI table so a new stage cannot ship unlabeled.
REGISTRY = {
    "doctor": ("stable", "core pipeline"),
    "demo": ("stable", "core pipeline"),
    "build": ("stable", "core pipeline"),
    "reason": ("stable", "core pipeline"),
    "cube": ("stable", "core pipeline"),
    "verify": ("stable", "core pipeline"),
    "report": ("stable", "core pipeline"),
    "cube-install": ("stable", "core pipeline"),
    "counterexample": ("beta", "optional diagnostic"),
    "cube-replay": ("beta", "optional diagnostic"),
    "tlp": ("beta", "optional diagnostic"),
    "shacl-corpus": ("beta", "optional diagnostic"),
    "expect": ("beta", "optional diagnostic"),
    "shacl-repair": ("beta", "optional diagnostic"),
    "grain": ("beta", "optional diagnostic"),
    "okf": ("beta", "optional diagnostic"),
    "knowledge-evolution": ("beta", "optional diagnostic"),
    "boundary-schema": ("beta", "optional diagnostic"),
    "semantic-preflight": ("beta", "optional diagnostic"),
    "sql-structure": ("beta", "optional diagnostic"),
    "data-rules": ("beta", "optional diagnostic"),
    "measure-oracle": ("beta", "optional diagnostic"),
    "plan-compare": ("beta", "optional diagnostic"),
    "ontop": ("beta", "optional diagnostic"),
    "robot": ("beta", "optional diagnostic"),
    "rdfunit": ("beta", "optional diagnostic"),
    "contracts": ("beta", "optional diagnostic"),
    "self-audit": ("beta", "optional diagnostic"),
    "morph-kgc": ("beta", "optional diagnostic"),
    "odcs": ("beta", "optional diagnostic"),
    "ossie": ("experimental", "recent opt-in contract"),
    "pgvector-defaults": ("experimental", "recent opt-in contract"),
    "decisions": ("experimental", "recent opt-in contract"),
    "claims": ("experimental", "recent opt-in contract"),
    "universes": ("experimental", "recent opt-in contract"),
    "census": ("experimental", "recent opt-in contract"),
    "impact": ("experimental", "recent opt-in contract"),
    "error-report": ("experimental", "recent opt-in contract"),
    "guardrail": ("experimental", "recent opt-in contract"),
    "constant-sensitivity": ("experimental", "recent opt-in contract"),
    "report-audit": ("experimental", "recent opt-in contract"),
    "challenge": ("experimental", "recent opt-in contract"),
    "signature": ("experimental", "recent opt-in contract"),
    "pairs": ("experimental", "recent opt-in contract"),
    "oracle-ledger": ("experimental", "recent opt-in contract"),
    "shacl12-profile": ("experimental", "recent opt-in contract"),
    "sssom": ("experimental", "recent opt-in contract"),
    "mapping-evidence": ("experimental", "recent opt-in contract"),
}


def validate_registry(stages):
    """Problems with the registry against the CLI stage table; empty means complete and sane."""
    problems = []
    for stage in sorted(set(stages) - set(REGISTRY)):
        problems.append(f"unlabeled stage: {stage}")
    for stage in sorted(set(REGISTRY) - set(stages)):
        problems.append(f"registry entry without a stage: {stage}")
    for stage, (level, basis) in sorted(REGISTRY.items()):
        if level not in LEVELS:
            problems.append(f"{stage}: unknown maturity level {level}")
        if not basis:
            problems.append(f"{stage}: maturity basis is empty")
    return problems


def summarize():
    """Stage names grouped by maturity level, in registry order."""
    grouped = {level: [] for level in LEVELS}
    for stage, (level, _basis) in REGISTRY.items():
        grouped[level].append(stage)
    return grouped
