#!/usr/bin/env python3
"""v0.62.0 Meta-Audit mutation harness (openai-bsd ``mutation_check.py`` 19/19).

Builds the deterministic offline baseline pipeline and report view, then plants
19 single-field mutations in a copy of the untrusted view (``report.json`` or
``report.md``) and runs ``report_audit.audit``. Each mutation must newly fail
exactly its expected ``meta_audit:T#`` check with the expected closed finding
enum (minimality: no other check may fail). Prints one machine-readable line
per mutation and a final ``N of 19 mutations detected`` line.

Standard library only, offline, no database or network call.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "semantic-crosscheck" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from semantic_crosscheck import config, report_audit  # noqa: E402

T1 = "meta_audit:T1_names"
T2 = "meta_audit:T2_dependencies"
T3 = "meta_audit:T3_source"
T4 = "meta_audit:T4_numbers"


def _move_kind(view: dict) -> None:
    structural = view["evidence"]["kinds"]["structural"]["ids"]["build"]
    structural.remove("closure:h")
    generated = view["evidence"]["kinds"].setdefault(
        "generated", {"pass": 0, "fail": 0, "error": 0, "not_run": 0, "ids": {}})
    generated.setdefault("ids", {}).setdefault("build", []).append("closure:h")


def _mutations():
    def mut(fn):
        return fn

    return [
        ("drop-check", T2, "drop_edge", mut(lambda out, view: view["stages"]["cube"]["failing"].pop(0))),
        ("add-check", T2, "add_edge", mut(lambda out, view: view["stages"]["cube"]["failing"].append(
            {"id": "cube:rogue", "status": "fail", "config_ref": "", "detail": ""}))),
        ("status-flag", T1, "flag_mismatch", mut(lambda out, view: (
            view["stages"]["cube"]["failing"][0].__setitem__("status", "pass"),
            view["stages"]["cube"].__setitem__("status", "pass")))),
        ("flag-gain", T1, "flag_mismatch", mut(lambda out, view: view["stages"]["build"].__setitem__("status", "not_run"))),
        ("assumption-drop", T2, "ext_drop", mut(lambda out, view: view["assumption_policy"]["active"].pop(0))),
        ("assumption-add", T2, "ext_add", mut(lambda out, view: view["assumption_policy"]["active"].append(
            "extra_assumption"))),
        ("trusted-inject", T2, "ext_project", mut(lambda out, view: view["trusted_sql"]["gold"].append(
            {"id": "rogue_generated", "sql": "sxc_out.v_shape_x"}))),
        ("trusted-hide", T2, "ext_drop", mut(lambda out, view: view["trusted_sql"]["gold"].pop())),
        ("check-rename", T1, "rename", mut(lambda out, view: view["stages"]["cube"]["failing"][0].__setitem__(
            "id", "cube:gold_members:qZZ"))),
        ("kind-relabel", T1, "kind_relabel", mut(lambda out, view: _move_kind(view))),
        ("source-text", T3, "source_text", mut(lambda out, view: (out / "report.md").write_text(
            (out / "report.md").read_text(encoding="utf-8") + " ", encoding="utf-8", newline="\n"))),
        ("ref-retarget", T3, "link_target", mut(lambda out, view: view["stages"]["cube"]["failing"][0].__setitem__(
            "config_ref", "gold[1] q02"))),
        ("ref-range", T3, "range", mut(lambda out, view: view["stages"]["cube"]["failing"][0].__setitem__(
            "config_ref", "gold[9] q09"))),
        ("drop-stage", T3, "drop_stage", mut(lambda out, view: view["stages"].pop("build"))),
        ("used-off", T4, "used_off", mut(lambda out, view: view["evidence"]["included_stages"].remove("build"))),
        ("used-on", T4, "used_on", mut(lambda out, view: view["evidence"]["included_stages"].append("reason"))),
        ("root", T4, "root", mut(lambda out, view: view.__setitem__(
            "required", [s for s in view["required"] if s != "verify"]))),
        ("cone", T4, "cone", mut(lambda out, view: view["stages"]["build"]["counts"].__setitem__(
            "pass", view["stages"]["build"]["counts"]["pass"] + 1))),
        ("dominator", T4, "dominator", mut(lambda out, view: view["stale"][0].__setitem__("why", "no_timestamp"))),
    ]


def _failed(res) -> dict:
    return {c.id: c for c in res.checks if c.status != "pass"}


def run() -> tuple[int, list[str]]:
    lines = []
    with tempfile.TemporaryDirectory(prefix="sxc_report_mutation_") as tmp:
        base = Path(tmp) / "base"
        cfg_path, out = report_audit.build_baseline(base)
        cfg = config.load(cfg_path)
        baseline = report_audit.audit(cfg, out)
        if baseline.status != "pass":
            lines.append(f"BASELINE FAILED: {[(c.id, c.status, c.detail.get('finding_ids')) for c in baseline.checks]}")
            lines.append("0 of 19 mutations detected")
            return 1, lines
        lines.append("BASELINE pass: 4 of 4 meta_audit checks pass")
        detected = 0
        mutations = _mutations()
        for number, (name, expected_check, expected_enum, apply_mutation) in enumerate(mutations, 1):
            work = Path(tmp) / f"m{number:02d}"
            shutil.copytree(base, work)
            mut_out = work / "out"
            view = json.loads((mut_out / "report.json").read_text(encoding="utf-8"))
            apply_mutation(mut_out, view)
            (mut_out / "report.json").write_text(json.dumps(view, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8", newline="\n")
            res = report_audit.audit(config.load(work / "project" / "crosscheck.toml"), mut_out)
            failed = _failed(res)
            target = failed.get(expected_check)
            others = sorted(k for k in failed if k != expected_check)
            enum_hit = bool(target and target.detail.get("finding_counts", {}).get(expected_enum, 0) > 0)
            if target is not None and enum_hit and not others:
                detected += 1
                lines.append(f"DETECTED {name}: expected {expected_check.split(':')[1][:2]} {expected_enum}")
            elif target is not None and enum_hit and others:
                lines.append(f"MINIMALITY-FAIL {name}: expected {expected_check} {expected_enum}; "
                             f"also failed {others}")
            else:
                lines.append(f"MISSED {name}: expected {expected_check} {expected_enum}; "
                             f"failed={sorted(failed)} enum_counts={target.detail.get('finding_counts') if target else None}")
        lines.append(f"{detected} of {len(mutations)} mutations detected")
        return (0 if detected == len(mutations) else 1), lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="also print a machine-readable JSON summary")
    parser.add_argument("--quiet", action="store_true", help="print only the summary line")
    args = parser.parse_args(argv)
    code, lines = run()
    if args.quiet:
        print(lines[-1])
    else:
        print("\n".join(lines))
    if args.json:
        print(json.dumps({"result": lines[-1], "lines": lines}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
