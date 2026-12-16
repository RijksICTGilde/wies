from django.test import TestCase

from wies.core.management.commands.db_worker import enqueue_scheduled_task
from wies.core.models import Task


class EnqueueScheduledTaskTest(TestCase):
    def test_queues_task_without_user(self):
        enqueue_scheduled_task("sync_organizations")

        task = Task.objects.get()
        assert task.command == "sync_organizations"
        assert task.status == "pending"
        assert task.created_by is None

    def test_skips_when_task_already_active(self):
        Task.objects.create(command="sync_organizations", status="pending", timeout_minutes=5)

        enqueue_scheduled_task("sync_organizations")

        assert Task.objects.count() == 1
