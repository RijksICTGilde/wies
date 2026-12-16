import datetime as dt
from unittest.mock import patch

import pytest
from django.test import SimpleTestCase, TestCase

from wies.core.management.schedule import Cron, Scheduled, Scheduler, discover, scheduler
from wies.core.models import Task

# A Wednesday.
WEDNESDAY = dt.datetime(2026, 12, 16, 2, 21, tzinfo=dt.UTC)


def at(**kwargs) -> dt.datetime:
    return WEDNESDAY.replace(**kwargs)


class CronTest(SimpleTestCase):
    def test_fixed_time(self):
        cron = Cron("21 2 * * *")
        assert cron.matches(at(minute=21, second=59))
        assert not cron.matches(at(minute=22))
        assert not cron.matches(at(hour=3))

    def test_lists_ranges_and_steps(self):
        cron = Cron("0,30 9-17/4 * * *")
        assert {h for h in range(24) if cron.matches(at(hour=h, minute=0))} == {9, 13, 17}
        assert cron.matches(at(hour=9, minute=30))
        assert not cron.matches(at(hour=9, minute=15))

    def test_step_from_a_start_value(self):
        assert {m for m in range(60) if Cron("5/20 * * * *").matches(at(minute=m))} == {5, 25, 45}

    def test_weekday_with_sunday_as_0_and_7(self):
        assert Cron("21 2 * * 3").matches(WEDNESDAY)
        assert not Cron("21 2 * * 1").matches(WEDNESDAY)
        sunday = at(day=20)
        assert Cron("21 2 * * 0").matches(sunday)
        assert Cron("21 2 * * 7").matches(sunday)

    def test_either_day_field_when_both_are_restricted(self):
        assert Cron("21 2 1 * 3").matches(WEDNESDAY)  # not the 1st, but a Wednesday
        assert not Cron("21 2 1 * *").matches(WEDNESDAY)

    def test_evaluates_in_utc(self):
        amsterdam = WEDNESDAY.astimezone(dt.timezone(dt.timedelta(hours=1)))
        assert Cron("21 2 * * *").matches(amsterdam)

    def test_rejects_invalid_expressions(self):
        for expression in (
            "21 2 * *",
            "60 2 * * *",
            "21 24 * * *",
            "21 2 0 * *",
            "5-1 * * * *",
            "*/0 * * * *",
            "a * * * *",
        ):
            with self.subTest(expression), pytest.raises(ValueError, match="Invalid cron"):
                Cron(expression)


class SchedulerTest(TestCase):
    def setUp(self):
        self.scheduler = Scheduler()
        self.scheduler.add("sync_organizations", Cron("21 2 * * *"), timeout_minutes=5)
        self.scheduler.run(at(minute=0))  # starts the clock

    def test_nothing_before_the_time(self):
        self.scheduler.run(at(minute=20, second=59))

        assert not Task.objects.exists()

    def test_queues_a_task_without_user_at_the_time(self):
        self.scheduler.run(at(minute=21))

        task = Task.objects.get()
        assert task.command == "sync_organizations"
        assert task.status == "pending"
        assert task.created_by is None

    def test_queues_with_the_timeout_of_the_schedule(self):
        self.scheduler.add("startpage_publish", Cron("21 2 * * *"), timeout_minutes=15)

        self.scheduler.run(at(minute=21))

        assert Task.objects.get(command="startpage_publish").timeout_minutes == 15

    def test_queues_once_per_scheduled_minute(self):
        self.scheduler.run(at(minute=21))
        self.scheduler.run(at(minute=21, second=30))
        self.scheduler.run(at(minute=22))

        assert Task.objects.count() == 1

    def test_catches_up_a_minute_a_long_task_stalled_past(self):
        self.scheduler.run(at(minute=20))
        self.scheduler.run(at(minute=25))  # the loop was busy from 02:20 to 02:25

        assert Task.objects.count() == 1

    def test_not_at_the_minute_the_worker_starts(self):
        scheduler = Scheduler()
        scheduler.add("sync_organizations", Cron("21 2 * * *"), timeout_minutes=5)
        scheduler.run(at(minute=21, second=10))
        scheduler.run(at(minute=21, second=40))

        assert not Task.objects.exists()

    def test_skips_when_one_is_already_active(self):
        Task.objects.create(command="sync_organizations", status="pending", timeout_minutes=5)

        self.scheduler.run(at(minute=21))

        assert Task.objects.count() == 1

    def test_a_failing_enqueue_is_logged_and_not_retried(self):
        with (
            patch("wies.core.management.schedule.create_task", side_effect=RuntimeError("db down")) as create,
            self.assertLogs("wies.core.management.schedule", level="ERROR"),
        ):
            self.scheduler.run(at(minute=21))
            self.scheduler.run(at(minute=22))

        assert create.call_count == 1


class ScheduleDecoratorTest(SimpleTestCase):
    def test_the_organization_sync_is_scheduled(self):
        discover()

        assert scheduler.schedules["sync_organizations"] == Scheduled(Cron("21 2 * * *"), 5)
