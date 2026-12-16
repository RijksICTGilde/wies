import datetime as dt

from django.test import TestCase

from wies.core.management.commands.db_worker import enqueue_organization_sync, next_organization_sync
from wies.core.models import Task

SYNC_TODAY = dt.datetime(2026, 12, 16, 2, 21, tzinfo=dt.UTC)
SYNC_TOMORROW = dt.datetime(2026, 12, 17, 2, 21, tzinfo=dt.UTC)


class NextOrganizationSyncTest(TestCase):
    def test_today_before_the_sync_time(self):
        assert next_organization_sync(SYNC_TODAY - dt.timedelta(minutes=1)) == SYNC_TODAY

    def test_tomorrow_from_the_sync_time_on(self):
        assert next_organization_sync(SYNC_TODAY) == SYNC_TOMORROW
        assert next_organization_sync(SYNC_TODAY + dt.timedelta(hours=10)) == SYNC_TOMORROW


class EnqueueOrganizationSyncTest(TestCase):
    def test_queues_task_without_user(self):
        enqueue_organization_sync()

        task = Task.objects.get()
        assert task.command == "sync_organizations"
        assert task.status == "pending"
        assert task.created_by is None

    def test_skips_when_a_sync_is_already_active(self):
        Task.objects.create(command="sync_organizations", status="pending", timeout_minutes=5)

        enqueue_organization_sync()

        assert Task.objects.count() == 1
