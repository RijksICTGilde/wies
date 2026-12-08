"""``save_edit_specs`` writes only what changed: forms submit every field, and the
CSV import re-submits every opdracht on each upload."""

import datetime as dt

from django.test import TestCase

from wies.core.editables.assignment import AssignmentEditables
from wies.core.models import Assignment, Event
from wies.core.services.inline_edit_save import save_edit_specs
from wies.core.tests.role_helpers import make_business_manager_user


class SaveEditSpecsTest(TestCase):
    def setUp(self):
        self.user = make_business_manager_user()
        self.assignment = Assignment.objects.create(
            name="Wies", extra_info="Portaal", start_date=dt.date(2026, 1, 1), end_date=dt.date(2026, 12, 31)
        )
        self.specs = [
            (AssignmentEditables, AssignmentEditables.name, self.assignment),
            (AssignmentEditables, AssignmentEditables.extra_info, self.assignment),
            (AssignmentEditables, AssignmentEditables.period, self.assignment),
        ]
        self.data = {
            "name": "Wies",
            "extra_info": "Portaal",
            "start_date": dt.date(2026, 1, 1),
            "end_date": dt.date(2026, 12, 31),
        }

    def save(self, data):
        return save_edit_specs(None, self.specs, data, user=self.user)

    def test_unchanged_data_writes_nothing(self):
        with self.assertNumQueries(0):
            changed = self.save(self.data)

        assert changed is False
        assert not Event.objects.exists()

    def test_one_changed_field_saves_and_audits_that_field(self):
        changed = self.save(self.data | {"end_date": dt.date(2027, 6, 30)})

        assert changed is True
        self.assignment.refresh_from_db()
        assert self.assignment.end_date == dt.date(2027, 6, 30)
        assert list(Event.objects.values_list("context__field_name", flat=True)) == ["end_date"]
