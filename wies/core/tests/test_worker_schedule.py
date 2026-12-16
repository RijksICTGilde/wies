import datetime as dt

from django.test import SimpleTestCase, TestCase

from wies.core.management.commands.db_worker import enqueue_scheduled_task
from wies.core.management.schedule import Daily, Scheduler
from wies.core.models import Task
from wies.core.services.tasks import TASK_COMMANDS

AT = dt.time(2, 21, tzinfo=dt.UTC)
RUN_TODAY = dt.datetime(2026, 12, 16, 2, 21, tzinfo=dt.UTC)
RUN_TOMORROW = dt.datetime(2026, 12, 17, 2, 21, tzinfo=dt.UTC)


class DailyTest(SimpleTestCase):
    def test_today_before_the_time(self):
        assert Daily(AT).next_run(RUN_TODAY - dt.timedelta(minutes=1)) == RUN_TODAY

    def test_tomorrow_from_the_time_on(self):
        assert Daily(AT).next_run(RUN_TODAY) == RUN_TOMORROW
        assert Daily(AT).next_run(RUN_TODAY + dt.timedelta(hours=10)) == RUN_TOMORROW


class SchedulerTest(SimpleTestCase):
    def setUp(self):
        self.scheduler = Scheduler({"sync_organizations": Daily(AT)}, RUN_TODAY - dt.timedelta(hours=1))

    def test_nothing_due_before_the_time(self):
        assert list(self.scheduler.due(RUN_TODAY - dt.timedelta(seconds=1))) == []

    def test_due_once_per_day(self):
        assert list(self.scheduler.due(RUN_TODAY)) == ["sync_organizations"]
        assert list(self.scheduler.due(RUN_TODAY + dt.timedelta(seconds=1))) == []
        assert list(self.scheduler.due(RUN_TOMORROW)) == ["sync_organizations"]

    def test_a_failing_caller_does_not_get_the_command_again(self):
        for _command in self.scheduler.due(RUN_TODAY):
            break  # the caller bails out, as when its enqueue raises

        assert list(self.scheduler.due(RUN_TODAY + dt.timedelta(seconds=1))) == []

    def test_collects_the_schedules_commands_declare(self):
        scheduler = Scheduler.for_commands(TASK_COMMANDS, RUN_TODAY)

        assert scheduler.schedules == {"sync_organizations": Daily(AT)}


class EnqueueScheduledTaskTest(TestCase):
    def test_queues_task_without_user(self):
        enqueue_scheduled_task("sync_organizations", timeout_minutes=5)

        task = Task.objects.get()
        assert task.command == "sync_organizations"
        assert task.status == "pending"
        assert task.created_by is None

    def test_skips_when_one_is_already_active(self):
        Task.objects.create(command="sync_organizations", status="pending", timeout_minutes=5)

        enqueue_scheduled_task("sync_organizations", timeout_minutes=5)

        assert Task.objects.count() == 1
