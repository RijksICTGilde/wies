import datetime as dt

from django.test import TestCase

from wies.core.management.commands.db_worker import enqueue_due_organization_sync
from wies.core.models import Task

BEFORE_DUE = dt.datetime(2026, 12, 16, 2, 20, tzinfo=dt.UTC)
AFTER_DUE = dt.datetime(2026, 12, 16, 2, 22, tzinfo=dt.UTC)


class EnqueueDueOrganizationSyncTest(TestCase):
    def test_nothing_before_the_sync_time(self):
        enqueue_due_organization_sync(BEFORE_DUE)

        assert not Task.objects.exists()

    def test_queues_task_without_user_once_due(self):
        enqueue_due_organization_sync(AFTER_DUE)

        task = Task.objects.get()
        assert task.command == "sync_organizations"
        assert task.status == "pending"
        assert task.created_by is None

    def test_queues_only_once_per_day(self):
        enqueue_due_organization_sync(AFTER_DUE)
        enqueue_due_organization_sync(AFTER_DUE + dt.timedelta(hours=1))

        assert Task.objects.count() == 1

    def test_yesterdays_sync_does_not_count(self):
        task = Task.objects.create(command="sync_organizations", status="completed", timeout_minutes=5)
        Task.objects.filter(pk=task.pk).update(created_at=AFTER_DUE - dt.timedelta(days=1))

        enqueue_due_organization_sync(AFTER_DUE)

        assert Task.objects.count() == 2
