"""Regression examples with synthetic inputs and the public demo only."""

import copy
import json
import sys
import tempfile
import unittest
from itertools import permutations
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/semantic-crosscheck/scripts"))

import sxc
from semantic_crosscheck import (
    compare,
    config,
    disagreement,
    morph_kgc,
    odcs,
    report,
    stage_verify,
)

DEMO = ROOT / "demo" / "crosscheck.toml"


class StableComparison(unittest.TestCase):
    gold = SimpleNamespace(
        map={"k": "key", "qty": "measure"}, key=["k"], zero_if_null=[]
    )

    def test_canonical_duplicates_do_not_choose_a_value(self):
        left = [{"k": 1, "qty": 5}, {"k": 7, "qty": 20}]
        right = [{"k": "1", "qty": 5}, {"k": "1.0", "qty": 6}, {"k": 7, "qty": 21}]
        base = compare.compare_rows(self.gold, left, right)
        for a in permutations(left):
            for b in permutations(right):
                self.assertEqual(
                    compare.compare_rows(self.gold, list(a), list(b)), base
                )
        self.assertFalse(base["pass"])
        self.assertEqual(base["matched_rows"], 1)
        self.assertEqual(base["mismatched_columns"], {"qty": 1})
        self.assertEqual(base["value_rows"], {"k": 1, "qty": 1})
        self.assertEqual(base["key_cardinality"]["one_to_many"], 1)
        self.assertEqual(base["key_cardinality"]["one_to_one"], 1)

    def test_all_key_classes_and_sweeps(self):
        def row(k):
            return {"k": k, "qty": 17}

        lhs = [row(k) for k in (10, 10, 20, 20, 30, 40, 50, 50)]
        rhs = [row(k) for k in (10, 20, 20, 40, 40, 60)]
        result = compare.compare_rows(self.gold, lhs, rhs)
        self.assertFalse(result["pass"])
        self.assertEqual(result["matched_rows"], 0)
        self.assertEqual(result["mismatched_columns"], {})
        self.assertEqual(result["value_rows"], {"k": 0, "qty": 0})
        self.assertEqual(result["duplicate_keys_gold"], 3)
        self.assertEqual(result["duplicate_keys_cube"], 2)
        self.assertEqual(
            result["key_cardinality"],
            {
                "gold_only": 2,
                "cube_only": 1,
                "one_to_one": 0,
                "one_to_many": 1,
                "many_to_one": 1,
                "many_to_many": 1,
            },
        )
        sweep = stage_verify._Sweep()
        sweep.add(0, compare.compare_rows(self.gold, [row(1)], [row(1)]))
        sweep.add(1, result)
        self.assertEqual(
            sweep.detail()["key_cardinality"],
            dict(result["key_cardinality"], one_to_one=1),
        )
        self.assertEqual(sweep.detail()["matched_rows"], 1)

    def test_missing_column_is_independent_of_gold_order(self):
        gold = [{"k": 9, "qty": 1}, {"k": 9}]
        cube = [{"k": 9, "qty": 2}]
        a = compare.compare_rows(self.gold, gold, cube)
        self.assertEqual(a, compare.compare_rows(self.gold, gold[::-1], cube))
        self.assertEqual(a["gold_columns_missing"], ["qty"])

    def test_mismatch_json_order_is_independent_of_row_order(self):
        gold = SimpleNamespace(
            map={"k": "key", "v": "a", "w": "b"}, key=["k"], zero_if_null=[]
        )
        left = [{"k": 1, "v": 1, "w": 0}, {"k": 2, "v": 0, "w": 1}]
        right = [{"k": k, "v": 0, "w": 0} for k in [1, 2]]
        a = compare.compare_rows(gold, left, right)
        b = compare.compare_rows(gold, left[::-1], right[::-1])
        self.assertEqual(json.dumps(a), json.dumps(b))


class Validity(unittest.TestCase):
    @staticmethod
    def stage(raw="pass", counted="pass", required=True, stale=None):
        return {
            "required": ["verify"] if required else [],
            "stages": {
                "verify": {
                    "status": raw,
                    "counted_as": counted,
                    "required": required,
                    "stale": stale,
                }
            },
        }

    def test_rerun_upstream_with_real_report(self):
        cfg = config.load(DEMO)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            def record(stage, minute, status="pass"):
                r = report.Result(stage)
                r.add("s", status, "")
                data = dict(r.to_dict(), inputs=report.inputs_fingerprint(cfg))
                data["started_at"] = f"2026-12-01T10:{minute:02d}:00+0000"
                data["finished_at"] = f"2026-12-01T10:{minute:02d}:30+0000"
                (base / stage).mkdir(exist_ok=True)
                (base / stage / "result.json").write_text(
                    json.dumps(data), encoding="utf-8"
                )

            def snapshot():
                report.run(cfg, SimpleNamespace(), base)
                return json.loads((base / "report.json").read_text("utf-8"))

            for i, stage in enumerate(["build", "reason", "cube", "verify"], 1):
                record(stage, i)
            good = snapshot()
            record("cube", 5)
            stale = snapshot()
            self.assertEqual((good["status"], stale["status"]), ("pass", "not_run"))
            loss = disagreement.revisit_diff(good, stale)
            self.assertEqual(loss["status"], "coverage_lost")
            self.assertFalse(loss["regressed"])
            self.assertEqual(loss["counts"]["unchanged"], 3)
            self.assertEqual(loss["counts"]["coverage_lost"], 1)
            self.assertEqual(loss["coverage_lost"][0]["check_id"], "stage:verify")
            self.assertEqual(loss["coverage_lost"][0]["reason"], "stale")
            record("verify", 6)
            self.assertEqual(
                disagreement.revisit_diff(stale, snapshot())["status"],
                "coverage_restored",
            )
            record("verify", 7, "fail")
            self.assertTrue(disagreement.revisit_diff(good, snapshot())["regressed"])

    def test_bad_inputs_and_legacy(self):
        old = {"stages": {"verify": {"status": "pass"}}}
        for malformed in [
            {"status": "misspelled"},
            {"status": []},
            {"status": "pass", "counted_as": False},
            {"status": "pass", "required": "maybe"},
            {"status": "pass", "stale": "raw text"},
        ]:
            bad = {"stages": {"verify": malformed}}
            self.assertEqual(
                disagreement.revisit_diff(old, bad)["status"], "invalid_input"
            )
        self.assertEqual(
            disagreement.revisit_diff(old, self.stage())["coverage_mode"], "raw_only"
        )
        for bad in [
            {"checks": [{"id": "x", "status": []}]},
            {"stages": {}, "checks": []},
            {"checks": [{}, {}]},
        ]:
            self.assertEqual(
                disagreement.revisit_diff(bad, bad)["status"], "invalid_input"
            )

    def test_required_vs_optionals_and_missing(self):
        good = self.stage()
        missing = {"required": ["verify"], "stages": {}}
        self.assertEqual(
            disagreement.revisit_diff(good, missing)["status"], "coverage_lost"
        )
        self.assertEqual(
            disagreement.revisit_diff(missing, good)["counts"]["coverage_restored"], 1
        )
        a = self.stage(required=False)
        b = self.stage(
            required=False, counted=None, stale={"why": "private synthetic marker"}
        )
        d = disagreement.revisit_diff(a, b)
        self.assertFalse(d["coverage_lost"])
        self.assertEqual(d["counts"]["excluded"], 1)
        self.assertNotIn("private synthetic marker", json.dumps(d))

    def test_cli_coverage_is_its_own_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            left, right = base / "a.json", base / "b.json"
            left.write_text(json.dumps(self.stage()), encoding="utf-8")
            right.write_text(
                json.dumps(self.stage(counted="not_run", stale={"why": "newer"})),
                encoding="utf-8",
            )
            common = [
                "self-audit",
                "--revisit-before",
                str(left),
                "--revisit-after",
                str(right),
                "--out",
                str(base / "out"),
            ]
            self.assertEqual(sxc.main(common + ["--fail-on-regression"]), 0)
            self.assertEqual(sxc.main(common + ["--fail-on-coverage-loss"]), 1)
            data = json.loads(
                (base / "out" / "self_audit" / "result.json").read_text("utf-8")
            )
            self.assertEqual(
                data["checks"][0]["detail"]["diff_status"], "coverage_lost"
            )
            right.write_text(
                json.dumps({"stages": {"verify": {"status": "pass"}}}), encoding="utf-8"
            )
            self.assertNotEqual(sxc.main(common + ["--fail-on-coverage-loss"]), 0)


class GraphComparison(unittest.TestCase):
    def test_optional_mode_is_a_separate_gate(self):
        lhs = {'_:a <urn:p> "id" .'}
        rhs = {'_:b <urn:p> "id" .'}
        status, detail = morph_kgc.compare_triples(lhs, rhs)
        self.assertEqual(status, "fail")
        self.assertNotIn("graph_equal", detail)
        with mock.patch(
            "semantic_crosscheck.oxigraph_oracle.canonical_nquads", return_value=None
        ):
            status, detail = morph_kgc.compare_triples(lhs, lhs, rdf_isomorphic=True)
        self.assertEqual(status, "not_run")
        self.assertTrue(detail["lexical_equal"])
        self.assertNotIn("graph_equal", detail)

    def test_only_cr_lf_split_raw_ntriples_records(self):
        for separator in ("\u2028", "\u2029", "\x85"):
            line = f'<urn:s> <urn:p> "one{separator}two" .'
            text = line + "\r\n" + line + "\r" + line + "\n"
            self.assertEqual(morph_kgc.normalize_ntriples(text), {line})

    def test_real_graph_positive_and_negative_controls(self):
        try:
            import pyoxigraph  # noqa: F401
        except ImportError:
            status, detail = morph_kgc.compare_triples(
                set(), set(), rdf_isomorphic=True
            )
            self.assertEqual(
                (status, detail["reason"]), ("not_run", "pyoxigraph_unavailable")
            )
            return
        typed = "^^<http://www.w3.org/2001/XMLSchema#integer> ."
        for first, second, equal in [
            ('_:a <urn:p> "x" .', '_:b <urn:p> "x" .', True),
            ('<urn:s> <urn:p> "x" .', '<urn:s>  <urn:p> "x" .', True),
            ('<urn:s> <urn:p> "a b" .', '<urn:s> <urn:p> "a  b" .', False),
            ('<urn:s> <urn:p> "01"' + typed, '<urn:s> <urn:p> "1"' + typed, False),
        ]:
            status, detail = morph_kgc.compare_triples(
                {first}, {second}, rdf_isomorphic=True
            )
            self.assertEqual(status, "pass" if equal else "fail")
            self.assertFalse(detail["lexical_equal"])
            self.assertIs(detail["graph_equal"], equal)
            self.assertNotIn("urn:p", json.dumps(detail))
        for a, b in [("2028", "2029"), ("0085", "2029")]:
            first = r'<urn:s> <urn:p> "one\u' + a + 'two" .'
            second = r'<urn:s> <urn:p> "one\u' + b + 'two" .'
            status, detail = morph_kgc.compare_triples(
                {first}, {second}, rdf_isomorphic=True
            )
            self.assertEqual(status, "fail")
            self.assertFalse(detail["graph_equal"])
        # Valid Turtle is not sufficient for an N-Triples contract.
        status, detail = morph_kgc.compare_triples(
            {"<urn:s> a <urn:c> ."}, set(), rdf_isomorphic=True
        )
        self.assertEqual(status, "error")
        self.assertNotIn("urn:c", json.dumps(detail))

    def test_opt_in_includes_a_bounded_blank_node_case(self):
        args = SimpleNamespace(rdf_isomorphic=True)
        with mock.patch.object(morph_kgc, "interpreter", return_value=None):
            res = morph_kgc.run(args=args)
        self.assertEqual(res.status, "not_run")
        self.assertIn("morph_kgc:csv_blank_node", {c.id for c in res.checks})
        self.assertEqual(res.inputs["morph_kgc"]["comparison"], "rdfc-1.0")


class DeclarationCoverage(unittest.TestCase):
    def setUp(self):
        self.cfg = config.load(DEMO)

    @staticmethod
    def schema(text):
        # Read the JSON flow collection using an independent standard decoder.
        return json.loads(text.split("\nschema:\n", 1)[1])

    @staticmethod
    def column(schemas, entity, col):
        matches = [
            p
            for e in schemas
            if e["name"] == entity
            for p in e["properties"]
            if p["name"] == col
        ]
        if len(matches) != 1:
            raise ValueError("expected one property")
        return matches[0]

    def test_demo_preserves_both_bindings_and_the_warning(self):
        text = odcs.export_yaml(self.cfg)
        schema = self.schema(text)
        qty = self.column(schema, "stock", "qty")
        self.assertNotIn("synonyms", qty)
        measures = qty["customProperties"][0]["value"]
        self.assertEqual([m["id"] for m in measures], ["consigned", "on_hand"])
        self.assertTrue(
            all(m["normalizedFilterColumns"] == ["location_id"] for m in measures)
        )
        self.assertEqual(qty["quality"][0]["name"], "stock_nonnegative")
        self.assertEqual(qty["quality"][0]["severity"], "warning")
        self.assertIn('"qty" < 0', qty["quality"][0]["query"])
        second = self.column(schema, "sales_order", "qty_open")["customProperties"][0][
            "value"
        ]
        self.assertEqual(second[0]["closureJoin"], "ancestor")
        self.assertEqual(second[1]["dateColumn"], "due_date")
        receipt = odcs.audit_export(self.cfg, text)
        self.assertTrue(receipt["complete"])
        self.assertEqual((receipt["measures"], receipt["numeric_rules"]), (4, 2))
        self.assertEqual(
            receipt["partial_measures"],
            ["consigned", "firm_open", "firm_open_dated", "on_hand"],
        )
        self.assertEqual(
            receipt["unsupported_shapes"], ["child_exists", "open_le_total"]
        )
        self.assertNotIn("CONSIGN", text)
        self.assertNotIn("MAIN", text)
        self.assertNotIn("FIRM", text)
        self.assertNotIn("qty_open > qty_total", text)
        self.assertNotIn("1h", text)

    def test_same_path_and_primary_key_bounds_accumulate(self):
        extra = [
            config.Shape("max_stock", "stock", "qty", max_inclusive=100),
            config.Shape("key_bound", "stock", "part_id", min_exclusive=0),
        ]
        self.cfg.shapes.extend(extra)
        text = odcs.export_yaml(self.cfg)
        self.cfg.measures = dict(reversed(list(self.cfg.measures.items())))
        self.cfg.shapes.reverse()
        self.assertEqual(text, odcs.export_yaml(self.cfg))
        schema = self.schema(text)
        self.assertEqual(
            [q["name"] for q in self.column(schema, "stock", "qty")["quality"]],
            ["max_stock", "stock_nonnegative"],
        )
        key = self.column(schema, "stock", "part_id")
        self.assertTrue(key["primaryKey"])
        self.assertEqual(key["quality"][0]["name"], "key_bound")
        self.assertEqual(odcs.audit_export(self.cfg, text)["numeric_rules"], 4)

    def test_readback_rejects_inconsistent_and_missing_declarations(self):
        text = odcs.export_yaml(self.cfg)
        prefix = text.split("\nschema:\n", 1)[0] + "\nschema:\n"
        for change in (
            "drop_rule",
            "duplicate_property",
            "wrong_measures",
            "severity",
            "filter",
            "move",
        ):
            schemas = self.schema(text)
            col = self.column(schemas, "stock", "qty")
            if change == "drop_rule":
                del col["quality"]
            elif change == "duplicate_property":
                schemas[-1]["properties"].append(copy.deepcopy(col))
            elif change == "wrong_measures":
                col["customProperties"][0]["value"].pop()
            elif change == "severity":
                col["quality"][0]["severity"] = "error"
            elif change == "filter":
                col["customProperties"][0]["value"][0]["normalizedFilterColumns"] = []
            else:
                col["name"] = "other"
            audit = odcs.audit_export(self.cfg, prefix + json.dumps(schemas))
            self.assertFalse(audit["complete"], change)
        self.assertFalse(odcs.audit_export(self.cfg, "not an export")["complete"])

    def test_failure_before_replace_and_strict_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "contract.yaml"
            target.write_text("last good file", encoding="utf-8")
            args = SimpleNamespace(
                export=str(target), config=str(DEMO), require_full_coverage=False
            )
            with (
                mock.patch.object(odcs, "export_yaml", return_value="bad"),
                mock.patch.object(odcs, "lint") as lint,
            ):
                run = odcs.run(self.cfg, args, Path(tmp))
            self.assertEqual(run.status, "fail")
            self.assertEqual(target.read_text("utf-8"), "last good file")
            lint.assert_not_called()
            with mock.patch.object(odcs, "lint", return_value=("pass", "")):
                self.assertEqual(odcs.run(self.cfg, args, Path(tmp)).status, "pass")
                args.require_full_coverage = True
                res = odcs.run(self.cfg, args, Path(tmp))
                self.assertEqual(res.status, "fail")
                self.assertEqual(res.checks[-2].id, "odcs:coverage")  # v0.65.0 appends odcs:v320_delta after it
                self.assertNotIn("CONSIGN", json.dumps(res.to_dict()))

    def test_quoted_identifiers_and_finite_bounds(self):
        self.cfg.entities["stock"].table = "select.where"
        self.cfg.shapes = [
            config.Shape("bound", "stock", "null", min_inclusive=0, max_inclusive=10)
        ]
        self.cfg.measures.clear()
        text = odcs.export_yaml(self.cfg)
        col = self.column(self.schema(text), "stock", "null")
        self.assertEqual(
            col["quality"][0]["query"],
            'SELECT COUNT(*) FROM "select"."where" WHERE "null" < 0 OR "null" > 10',
        )
        self.assertTrue(odcs.audit_export(self.cfg, text)["full_coverage"])

    def test_non_finite_bounds_rejected_before_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "last.yaml"
            args = SimpleNamespace(config=str(DEMO), export=str(target))
            target.write_bytes(b"preserve")
            for bad in ("NaN", "Infinity", "-Infinity"):
                self.cfg.shapes = [
                    config.Shape(
                        "bound",
                        "stock",
                        "qty",
                        min_inclusive=config._decimal("test", bad),
                    )
                ]
                with (
                    self.assertRaises(odcs.StageError),
                    mock.patch.object(odcs, "lint") as lint,
                ):
                    odcs.run(self.cfg, args, Path(tmp))
                self.assertEqual(target.read_bytes(), b"preserve")
                lint.assert_not_called()

    def test_property_and_constant_types_are_part_of_coverage(self):
        self.cfg.measures.clear()
        self.cfg.shapes = [config.Shape("bound", "stock", "qty", min_inclusive=0)]
        text = odcs.export_yaml(self.cfg)
        prefix = text.split("\nschema:\n", 1)[0] + "\nschema:\n"
        for k, v in [
            ("mustBe", False),
            ("mustBe", 0.0),
            ("primaryKey", True),
            ("unique", True),
            ("semanticType", "dimension"),
            ("logicalType", "string"),
            ("required", True),
            ("synonyms", [{"synonym": "other"}]),
        ]:
            with self.subTest(field=k, value=v):
                schema = self.schema(text)
                col = self.column(schema, "stock", "qty")
                (col["quality"][0] if k == "mustBe" else col)[k] = v
                self.assertFalse(
                    odcs.audit_export(self.cfg, prefix + json.dumps(schema))["complete"]
                )
        self.assertFalse(
            odcs.audit_export(
                self.cfg, text.replace("kind: DataContract", "kind: Other")
            )["complete"]
        )

    def test_export_cannot_alias_managed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for rel in (
                "odcs/result.json",
                "odcs/result.json.part",
                ".gitignore",
                "odcs",
                ".",
            ):
                args = SimpleNamespace(
                    config=str(DEMO), export=str(out / rel), stage="odcs"
                )
                with self.subTest(target=rel), self.assertRaises(odcs.StageError):
                    sxc._diagnostic_prepare(args, out)
            self.assertEqual(list(out.iterdir()), [])

    def test_scalar_identifiers_survive_and_sensitive_values_do_not(self):
        special = copy.deepcopy(self.cfg.measures["on_hand"])
        special.name = "yes"
        special.filter_normalized = {"location_id": ["PRIVATE_FILTER_MARKER"]}
        self.cfg.measures["yes"] = special
        text = odcs.export_yaml(self.cfg)
        self.assertNotIn("PRIVATE_FILTER_MARKER", text)
        audit = odcs.audit_export(self.cfg, text)
        self.assertEqual(audit["measures"], 5)
        self.assertIn("yes", audit["partial_measures"])


class CrossLayerControls(unittest.TestCase):
    def test_equal_totals_still_fail_at_the_declared_grain(self):
        # Counts at a coarse grain cannot establish agreement for each group.
        left = [{"k": "A", "qty": 6}, {"k": "B", "qty": 4}]
        right = [{"k": "A", "qty": 4}, {"k": "B", "qty": 6}]
        self.assertEqual(sum(r["qty"] for r in left), sum(r["qty"] for r in right))
        result = compare.compare_rows(StableComparison.gold, left, right)
        self.assertFalse(result["pass"])
        self.assertEqual(result["mismatched_columns"], {"qty": 2})
        self.assertNotIn("key_cardinality", result)

    def test_declared_absence_and_retired_requirement_are_distinct(self):
        live = Validity.stage()
        self.assertEqual(
            disagreement.revisit_diff(live, {"stages": {}})["status"], "coverage_lost"
        )
        retired = {"required": [], "stages": {}}
        d = disagreement.revisit_diff(live, retired)
        self.assertEqual(d["counts"]["excluded"], 1)
        self.assertFalse(d["coverage_lost"])

    def test_legacy_and_null_status_are_not_equivalent(self):
        prior = Validity.stage(required=False, counted=None)
        active = Validity.stage(required=False)
        d = disagreement.revisit_diff(prior, active)
        self.assertEqual(d["status"], "changed")
        self.assertEqual(d["counts"]["unchanged"], 0)
        self.assertFalse(d["coverage_lost"])
        self.assertEqual(d["coverage_mode"], "effective")
        bad = Validity.stage(counted=None)
        self.assertEqual(disagreement.revisit_diff(bad, bad)["status"], "invalid_input")
        self.assertEqual(
            disagreement.revisit_diff({"checks": []}, prior)["status"], "invalid_input"
        )

    def test_both_axes_are_reported_and_legacy_suppresses_only_unknown(self):
        a, b = (
            Validity.stage(),
            Validity.stage(counted="not_run", stale={"why": "newer"}),
        )
        a["stages"]["build"] = {"status": "pass"}
        b["stages"]["build"] = {"status": "fail"}
        d = disagreement.revisit_diff(a, b)
        self.assertTrue(d["regressed"])
        self.assertEqual(d["coverage_mode"], "partial")
        self.assertEqual(d["counts"]["appeared"], 1)
        self.assertEqual(d["counts"]["coverage_lost"], 1)

    def test_full_metadata_and_partial_mixed_rule(self):
        cfg = config.load(DEMO)
        cfg.shapes = [s for s in cfg.shapes if s.id == "qty_positive"]
        cfg.measures = {}
        audit = odcs.audit_export(cfg, odcs.export_yaml(cfg))
        self.assertTrue(audit["full_coverage"])
        cfg.shapes[0].sql_violation = "secret_expression_marker"
        text = odcs.export_yaml(cfg)
        self.assertNotIn("secret_expression_marker", text)
        audit = odcs.audit_export(cfg, text)
        self.assertTrue(audit["complete"])
        self.assertFalse(audit["full_coverage"])
        self.assertEqual(audit["partial_shapes"], ["qty_positive"])

    def test_cli_needs_two_inputs_for_coverage_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc = sxc.main(["self-audit", "--out", tmp, "--fail-on-coverage-loss"])
            self.assertEqual(rc, 2)
