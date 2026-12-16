import json
import logging
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from django.core import management
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from wies.core.management.schedule import Scheduler
from wies.core.models import Task
from wies.core.services.tasks import TASK_COMMANDS, create_task, has_active_task, mark_expired_tasks_as_failed

logger = logging.getLogger(__name__)

HEARTBEAT_TIMEOUT_SECONDS = 300


def make_health_handler(command_instance):
    """Factory that creates a health check handler with access to the worker state."""

    class HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            elapsed = time.monotonic() - command_instance.last_heartbeat
            if elapsed < HEARTBEAT_TIMEOUT_SECONDS:
                self._respond(200, {"status": "healthy"})
            else:
                self._respond(503, {"status": "unhealthy", "reason": f"loop stalled for {elapsed:.0f}s"})

        def _respond(self, status_code, body):
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    return HealthHandler


def enqueue_scheduled_task(command: str, timeout_minutes: int) -> None:
    """Queue a scheduled task, unless one for the same command is already pending or running."""
    if has_active_task(command):
        logger.info("Scheduled %s skipped: one is already active", command)
        return
    create_task(command=command, created_by=None, timeout_minutes=timeout_minutes)
    logger.info("Scheduled %s queued", command)


class Command(BaseCommand):
    help = "Monitor task table and execute long running jobs"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.shutdown = False
        self.last_heartbeat = time.monotonic()

    def handle_sigterm(self, signum, frame):
        logger.info("Received shutdown signal, finishing current work...")
        self.shutdown = True

    def add_arguments(self, parser):
        parser.add_argument(
            "--noinput",
            "--no-input",
            action="store_true",
            help="Do not prompt for confirmation",
        )

    def handle(self, *args, **options):
        signal.signal(signal.SIGTERM, self.handle_sigterm)
        signal.signal(signal.SIGINT, self.handle_sigterm)

        handler = make_health_handler(self)
        server = HTTPServer(("0.0.0.0", 8080), handler)  # noqa: S104 (ok to bind to all interfaces)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        logger.info("Health check server started on port 8080")

        logger.info("DB worker started, monitoring for tasks...")
        scheduler = Scheduler.for_commands(TASK_COMMANDS, timezone.now())

        while not self.shutdown:
            time.sleep(1)
            self.last_heartbeat = time.monotonic()

            for command in scheduler.due(timezone.now()):
                try:
                    enqueue_scheduled_task(command, scheduler.schedules[command].timeout_minutes)
                except Exception:
                    # A failing enqueue must not take the worker down with it.
                    logger.exception("Scheduled %s could not be queued", command)

            # Mark any expired running tasks as failed
            expired_count = mark_expired_tasks_as_failed()
            if expired_count > 0:
                logger.warning("Marked %s expired task(s) as failed", expired_count)

            # Fetch the oldest pending task and atomically claim it
            with transaction.atomic():
                task = Task.objects.filter(status="pending").order_by("created_at").first()
                if task:
                    claimed = Task.objects.filter(id=task.id, status="pending").update(
                        status="running", started_at=timezone.now()
                    )

                    if not claimed:
                        continue  # another worker got it

                    task.refresh_from_db()

            if task:
                self.run_task(task)

        logger.info("DB worker shut down gracefully.")

    def run_task(self, task):
        """Run one claimed task and record its outcome on the row."""
        logger.info("Processing task %s: %s", task.id, task.command)
        self.last_heartbeat = time.monotonic()

        # Only allowlisted commands run: the command name comes from a DB
        # row, and the app also ships commands like dropdb.
        if task.command not in TASK_COMMANDS:
            logger.error("Task %s refused: command %r is not an allowed task command", task.id, task.command)
            task.status = "failed"
            task.error_message = "Command is not an allowed task command"
            task.completed_at = timezone.now()
            task.save(update_fields=["status", "error_message", "completed_at"])
            return

        # Instantiate and execute the management command for this task
        # wrapped in try, except for extra protection. worker should not stop
        try:
            command = management.load_command_class("wies.core", task.command)
            command.run_from_argv(["manage.py", task.command])
        except Exception:
            # shouldnt happen, but worker should not crash
            logger.exception("Unpected error running task")
        else:
            # Get result from command instance
            result = getattr(command, "result", None)

            # Check if command succeeded or failed
            if result and isinstance(result, dict) and result.get("success"):
                # Command succeeded
                task.status = "completed"
                task.result = result.get("result", {})
                task.completed_at = timezone.now()
                task.save(update_fields=["status", "result", "completed_at"])
                logger.info("Task %s completed successfully", task.id)
            else:
                # Command failed or returned unexpected result
                task.status = "failed"
                if result and isinstance(result, dict):
                    task.error_message = result.get("error", "Command returned failure")
                    task.completed_at = timezone.now()
                    task.save(update_fields=["status", "error_message", "completed_at"])
                    # WARNING (not ERROR): the task command already logged
                    # the failure with its traceback via TaskCommand.
                    logger.warning("Task %s failed: %s", task.id, task.error_message)
                else:
                    # A command returned something that doesn't follow the
                    # protocol; nobody logged this, so raise it to ERROR to
                    # surface it as an ErrorEvent.
                    task.error_message = "Command returned unexpected result format"
                    task.completed_at = timezone.now()
                    task.save(update_fields=["status", "error_message", "completed_at"])
                    logger.error("Task %s failed: %s", task.id, task.error_message)
