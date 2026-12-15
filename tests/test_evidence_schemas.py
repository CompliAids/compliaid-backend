"""Control-owned contracts at the common intake/confirmation validation boundary."""
from collections import defaultdict
from unittest.mock import patch

from django.test import SimpleTestCase
from backend import control_registry as registry, rules, assurance_rules, catalogue_rules
from backend import processing_rules, privacy_rules, continuity_rules, views, models
from backend.evidence import Invalid
from . import test_assurance_controls as assurance
from .catalogue_packets import packet, SCOPE


class EvidenceSchemaTests(SimpleTestCase):
    def validate(self, control, raw, **case):
        scope = dict(SCOPE, control=control, **case)
        return rules.validate_fact(dict(version="v1", locator="record:1", **raw), scope, {("v1", "record:1")})

    def test_c15_population_uses_assurance_fields_and_keeps_integer_validation(self):
        row = assurance.packet("C15")[1]
        for count in (0, 1, 5000, "1"):
            self.assertEqual(self.validate("C15", dict(row, release_count=count))["release_count"], int(count))
        for count in (None, True, -1, 5001, 1.5, "1.5", "١"):
            with self.subTest(count=count), self.assertRaises(Invalid):
                self.validate("C15", dict(row, release_count=count))
        self.assertEqual(registry.fields_for("C15", "release_population"), ())

    def test_c28_population_requires_its_own_fields_and_count(self):
        row = next(r for r in packet("C28", "record_release") if r["kind"] == "release_population")
        self.assertEqual(self.validate("C28", row, requirement_key="record_release")["scope_basis"], row["scope_basis"])
        for key in ("item", "scope_basis", "release_count"):
            bad = {k:v for k,v in row.items() if k != key}
            with self.subTest(key=key), self.assertRaises(Invalid):
                self.validate("C28", bad, requirement_key="record_release")
        with self.assertRaisesRegex(Invalid, "another separate requirement"):
            self.validate("C28", row, requirement_key="retention_preservation")

    def test_catalogue_changes_cannot_replace_c15_schema(self):
        with patch.dict(catalogue_rules.FIELDS, release_population=("unrelated_catalogue_field",)):
            self.assertEqual(self.validate("C15", assurance.packet("C15")[1])["release_count"], 1)
            self.assertEqual(registry.fields_for("C28", "release_population"), ("unrelated_catalogue_field",))

    def test_shared_licence_keeps_all_intended_controls_and_required_class(self):
        row = dict(kind="licence", at="2026-06-20T09:00:00+01:00", **{"class":"payment service bank"})
        self.assertEqual({c for c in registry.SUPPORTED if "licence" in registry.KINDS[c]}, {"C08","C09","C14","C15","C17"})
        for control in ("C08", "C09", "C14", "C15", "C17"):
            self.assertEqual(self.validate(control, row)["class"], row["class"])
            with self.subTest(control=control), self.assertRaises(Invalid):
                self.validate(control, {k:v for k,v in row.items() if k != "class"})

    def test_c08_contract_is_explicit_and_independent_of_other_modules(self):
        expected = {"licence", "schedule", "full_roster", "grant", "decision", "ticket_closed", "effective_state", "role_ended", "review_skipped"}
        self.assertEqual(set(registry.KINDS["C08"]), expected)
        with patch.dict(catalogue_rules.FIELDS, grant=("item",)):
            self.assertEqual(self.validate("C08", dict(kind="grant", at="2026-06-20T09:00:00+01:00", account="A", permission="P"))["account"], "A")
        base = dict(at="2026-06-20T09:00:00+01:00")
        for count in (0, 5000):
            self.assertEqual(self.validate("C08", dict(base, kind="full_roster", pair_count=count))["pair_count"], count)
        for count in (True, -1, 5001, "1"):
            with self.assertRaises(Invalid): self.validate("C08", dict(base, kind="full_roster", pair_count=count))
        for kind, values in [("decision", dict(account="A",permission="P",action="approve",reason="R",reviewer="U")),
                             ("effective_state",dict(account="A",permission="P",state="unknown"))]:
            with self.assertRaises(Invalid): self.validate("C08", dict(base, kind=kind, **values))

    def test_cross_control_kinds_rejected_before_any_module_validation(self):
        for control in registry.SUPPORTED:
            for kind in registry.KNOWN_KINDS - registry.KINDS[control]:
                with self.subTest(control=control, kind=kind), self.assertRaisesRegex(Invalid, "assessment control"):
                    self.validate(control, dict(kind=kind))
        with self.assertRaisesRegex(Invalid, "Unrecognised"):
            self.validate("C15", dict(kind="invented_kind"))

    def test_preperiod_exceptions_are_owned_by_control_and_never_allow_future_facts(self):
        for row in assurance.packet("C15")[-2:]:
            old = dict(row, at="2026-05-31T23:00:00+01:00")
            self.assertEqual(self.validate("C15", old)["at"], old["at"])
            with self.assertRaises(Invalid): self.validate("C14", old)
            with self.assertRaisesRegex(Invalid, "outside"):
                self.validate("C15", dict(row, at="2026-07-01T00:00:00+01:00"))
        for row in assurance.packet("C15")[:3]:
            with self.assertRaisesRegex(Invalid, "outside"):
                self.validate("C15", dict(row, at="2026-05-31T23:00:00+01:00"))
        # Lagos day boundaries, rather than the timestamp's written date, govern scope.
        row = assurance.packet("C15")[1]
        self.validate("C15", dict(row, at="2026-05-31T23:00:00+00:00"))
        with self.assertRaises(Invalid): self.validate("C15", dict(row, at="2026-06-30T23:00:00+00:00"))

    def test_privacy_preperiod_rules_stay_local_to_c06_c07(self):
        row = dict(kind="privacy_entity", registered_name="Fictional", established_on="2025-01-01",
                   business_started_on="2025-01-01", at="2025-01-01T09:00:00+01:00")
        for control in ("C06", "C07"):
            self.validate(control, row)
            with self.assertRaises(Invalid): self.validate(control, dict(row, at="2027-01-01T09:00:00+01:00"))
            with self.assertRaises(Invalid):
                self.validate(control, dict(kind="privacy_change", at=row["at"], change="X", significant="yes", detail="X"))
        for control in registry.SUPPORTED:
            for kind in registry.KINDS[control]:
                expected = (control == "C15" and kind in assurance_rules.PREPERIOD or
                            control in {"C06","C07"} and kind in privacy_rules.PREPERIOD)
                self.assertEqual(registry.allows_preperiod(control, kind), expected, (control,kind))

    def test_shared_processing_and_backup_definitions_resolve_without_global_fallback(self):
        for control in ("C02", "C03", "C04"):
            self.assertEqual(registry.fields_for(control,"processing_activity"), processing_rules.FIELDS["processing_activity"])
        for kind in continuity_rules.COMMON | continuity_rules.BACKUP:
            self.assertEqual(registry.fields_for("C20",kind), registry.fields_for("C27",kind))
        for control, module in registry.MODULES.items():
            for kind in registry.KINDS[control]:
                self.assertEqual(registry.fields_for(control,kind), module.FIELDS.get(kind,registry.SHARED_FIELDS.get(kind)))

    def test_citations_required_fields_lengths_and_choices_are_preserved(self):
        row = assurance.packet("C15")[-1]
        for field in assurance_rules.FIELDS["release_signoff"]:
            with self.subTest(field=field), self.assertRaises(Invalid):
                self.validate("C15", {k:v for k,v in row.items() if k != field})
        for changes in (dict(outcome="invented"),dict(reviewer="X"*1001),dict(at="2026-06-19T09:00:00")):
            with self.assertRaises(Invalid): self.validate("C15", dict(row, **changes))
        for ref in (dict(version="foreign",locator="record:1"),dict(version="v1",locator="record:99")):
            with self.assertRaisesRegex(Invalid,"Citation"):
                rules.validate_fact(dict(row,**ref),dict(SCOPE,control="C15"),{("v1","record:1")})

    def test_only_release_population_has_conflicting_owner_field_definitions(self):
        definitions = defaultdict(set)
        for control, module in registry.MODULES.items():
            for kind in registry.KINDS[control]:
                if kind in module.FIELDS: definitions[kind].add(module.FIELDS[kind])
        self.assertEqual({k for k,v in definitions.items() if len(v)>1}, {"release_population"})

    def test_catalogue_schema_description_matches_resolver_including_reused_backup(self):
        # Exercise the existing API function without creating unrelated workspaces/sources.
        rows = [{"id":"C28"},{"id":"C20"}]
        with patch.object(models.Control.objects,"order_by") as query:
            query.return_value.values.return_value = rows
            output = views.controls.__wrapped__(None)
        for row in output:
            for key, contract in row["evidence_contracts"].items():
                for kind, definition in contract.items():
                    self.assertEqual(definition["fields"], list(registry.fields_for(row["id"],kind)))
        c28 = output[0]["evidence_contracts"]["record_release"]["release_population"]
        self.assertEqual(c28["fields"], ["item","scope_basis"])
        self.assertEqual(c28["integer_fields"], ["release_count"])
