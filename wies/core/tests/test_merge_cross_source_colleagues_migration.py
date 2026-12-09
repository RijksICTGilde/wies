"""Tests for the 0024 migration that merges colleagues across sources.

Merge rules (see migrations/0024_merge_cross_source_colleagues.py):
- same email, any case, any source -> one colleague
- canonical: has a user, else source "wies", else lowest id
- placements, owned assignments, contract periods, labels and skills move over
- an overlapping contract period of the duplicate is dropped
- colleagues without an email are not merged
"""

from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.test import TransactionTestCase

APP = "core"
MIGRATE_FROM = "0023_accessrequest"
MIGRATE_TO = "0024_merge_cross_source_colleagues"


class MergeCrossSourceColleaguesMigrationTest(TransactionTestCase):
    """Drive the 0024 merge through the real migration executor."""

    def _migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([(APP, target)])
        executor.loader.build_graph()  # reload state after applying
        return executor

    def _apps_at(self, target):
        return MigrationExecutor(connection).loader.project_state((APP, target)).apps

    def _migrate_to_latest(self):
        # Resolved from the graph, never hardcoded: migrating to an applied target
        # runs backwards and would leave the suite on an outdated schema.
        self._migrate(MigrationLoader(connection).graph.leaf_nodes(APP)[0][1])

    def setUp(self):
        self._migrate(MIGRATE_FROM)
        old_apps = self._apps_at(MIGRATE_FROM)
        self.Colleague = old_apps.get_model(APP, "Colleague")
        self.Assignment = old_apps.get_model(APP, "Assignment")
        self.Service = old_apps.get_model(APP, "Service")
        self.Placement = old_apps.get_model(APP, "Placement")
        self.ContractPeriod = old_apps.get_model(APP, "ContractPeriod")
        self.Label = old_apps.get_model(APP, "Label")
        self.LabelCategory = old_apps.get_model(APP, "LabelCategory")
        self.Skill = old_apps.get_model(APP, "Skill")

    def tearDown(self):
        self._migrate_to_latest()

    def _user(self, email):
        # The real user model: only core is migrated back, so the user table is
        # at its latest schema and the historical user model no longer fits it.
        return get_user_model().objects.create_user(email=email)

    def _migrated_colleague_model(self):
        self._migrate(MIGRATE_TO)
        return self._apps_at(MIGRATE_TO).get_model(APP, "Colleague")

    def test_merges_otys_duplicate_into_wies_colleague(self):
        wies = self.Colleague.objects.create(name="Jan", email="jan@rijksoverheid.nl", source="wies")
        otys = self.Colleague.objects.create(
            name="Jan (OTYS)", email="Jan@Rijksoverheid.nl", source="otys_iir", user_id=self._user("jan@x.nl").pk
        )
        assignment = self.Assignment.objects.create(name="Opdracht", source="otys_iir", owner=otys)
        service = self.Service.objects.create(assignment=assignment, source="otys_iir")
        placement = self.Placement.objects.create(colleague=otys, service=service, source="otys_iir")
        period = self.ContractPeriod.objects.create(colleague=otys, hours_per_week=32, start_date=date(2025, 1, 1))
        category = self.LabelCategory.objects.create(name="Thema", color="#000000")
        label = self.Label.objects.create(name="Data", category=category)
        skill = self.Skill.objects.create(name="Python")
        otys.labels.add(label)
        otys.skills.add(skill)

        colleague_model = self._migrated_colleague_model()

        assert colleague_model.objects.count() == 1
        # The record with a user wins, even over a Wies-sourced one.
        survivor = colleague_model.objects.get()
        assert survivor.pk == otys.pk
        assert wies.pk != survivor.pk
        assert list(survivor.placements.values_list("pk", flat=True)) == [placement.pk]
        assert list(survivor.owned_assignments.values_list("pk", flat=True)) == [assignment.pk]
        assert list(survivor.contract_periods.values_list("pk", flat=True)) == [period.pk]
        assert list(survivor.labels.values_list("pk", flat=True)) == [label.pk]
        assert list(survivor.skills.values_list("pk", flat=True)) == [skill.pk]

    def test_without_users_the_wies_colleague_wins_and_takes_the_references(self):
        otys = self.Colleague.objects.create(name="Piet", email="piet@rijksoverheid.nl", source="otys_iir")
        wies = self.Colleague.objects.create(name="Piet", email="PIET@rijksoverheid.nl", source="wies")
        assignment = self.Assignment.objects.create(name="Opdracht", source="otys_iir")
        service = self.Service.objects.create(assignment=assignment, source="otys_iir")
        self.Placement.objects.create(colleague=otys, service=service, source="otys_iir")

        colleague_model = self._migrated_colleague_model()

        survivor = colleague_model.objects.get()
        assert survivor.pk == wies.pk
        assert survivor.placements.count() == 1

    def test_overlapping_contract_period_of_duplicate_is_dropped(self):
        wies = self.Colleague.objects.create(
            name="Kees", email="kees@rijksoverheid.nl", source="wies", user_id=self._user("kees@x.nl").pk
        )
        otys = self.Colleague.objects.create(name="Kees", email="kees@rijksoverheid.nl", source="otys_iir")
        kept = self.ContractPeriod.objects.create(colleague=wies, hours_per_week=36, start_date=date(2025, 1, 1))
        self.ContractPeriod.objects.create(colleague=otys, hours_per_week=32, start_date=date(2025, 6, 1))
        moved = self.ContractPeriod.objects.create(
            colleague=otys, hours_per_week=24, start_date=date(2020, 1, 1), end_date=date(2020, 12, 31)
        )
        # The canonical's open period overlaps the duplicate's from 2025-06 onwards.
        self.ContractPeriod.objects.filter(pk=kept.pk).update(end_date=None)

        colleague_model = self._migrated_colleague_model()

        survivor = colleague_model.objects.get()
        assert set(survivor.contract_periods.values_list("pk", flat=True)) == {kept.pk, moved.pk}

    def test_colleagues_without_email_are_not_merged(self):
        self.Colleague.objects.create(name="Een", email="", source="wies")
        self.Colleague.objects.create(name="Twee", email="", source="otys_iir")

        colleague_model = self._migrated_colleague_model()

        assert colleague_model.objects.count() == 2
        # tearDown migrates on to the email constraint, which allows one empty email.
        colleague_model.objects.all().delete()
