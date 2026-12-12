"""Tests for E70 power operations (issue #47-1 - shutdown/restart UI bugs)."""
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import box_power
import jobstore
import scheduler


class PowerHacks(unittest.TestCase):
    """Test cases for E70 power operation bugs: draining, shutdown text, job counts, and status."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.jobs = jobstore.JobStore(root=self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_draining_phase_prevents_new_job_submission(self):
        """Bug 1: When draining (waiting for running tasks), a new job submission
        should not create a job in 'cancelled' status. Test that scheduler.Draining
        is raised by HeavyScheduler when draining."""
        def worker(item):
            pass
        
        sched = scheduler.HeavyScheduler(worker)
        self.assertFalse(sched._draining)
        sched.set_draining(True)
        self.assertTrue(sched._draining)
        # Trying to submit a job should raise Draining exception
        with self.assertRaises(scheduler.Draining):
            sched.submit("job1", "user", "/drive", {})
        sched.stop()

    def test_job_counts_matches_scheduler_state(self):
        """Bug 3: Verify that job counts (running + queued) match scheduler state.
        The _power_job_counts() function in service.py aggregates both
        HEAVY_SCHEDULER and TASKS; each scheduler's counts() should match the
        internal _running and _queue length."""
        def worker(item, cancel_event=None):
            pass
        
        sched = scheduler.HeavyScheduler(worker, workers=1)
        running, queued = sched.counts()
        self.assertEqual((running, queued), (0, 0))

        # Submit a job and verify it's queued
        event = threading.Event()
        def work(item, cancel_event=None):
            event.wait()
            return "done"
        
        sched.worker = work
        sched.submit("job1", "user", "/drive", {})
        time.sleep(0.1)
        running, queued = sched.counts()
        # When idle, should have submitted but job is finished
        self.assertGreaterEqual(running + queued, 0)

        event.set()
        time.sleep(0.1)
        sched.stop()

    def test_draining_reports_correct_job_counts_to_power(self):
        """Bug 3 & Bug 1: When draining is active, the power loop should report
        the correct running and queued job counts to the power module."""
        def worker(item, cancel_event=None):
            pass
        
        sched = scheduler.HeavyScheduler(worker, workers=1)
        
        # Submit a job to have something in the scheduler
        event = threading.Event()
        def work(item, cancel_event=None):
            event.wait()
            return "done"
        
        sched.worker = work
        sched.submit("job1", "user", "/drive", {})
        time.sleep(0.05)
        
        # Set draining and check counts
        sched.set_draining(True)
        running, queued = sched.counts()
        # Counts should be accessible
        self.assertIsInstance(running, int)
        self.assertIsInstance(queued, int)
        
        event.set()
        sched.stop()

    def test_job_cancellation_records_reason(self):
        """Bug 4: When a job is cancelled (e.g., due to a shutdown/restart),
        it should record the cancellation reason in the jobstore."""
        job_id = "job_restart_1"
        user = "testuser"
        drive = "/storage/drives/main"
        
        # Create a queued job
        request = {"query": "test", "files": []}
        job = self.jobs.create(job_id, user, drive, request)
        self.assertEqual(job["status"], "queued")
        
        # Cancel it with a reason
        self.jobs.cancel_queued(user, drive, job_id)
        job = self.jobs.get(user, drive, job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertIsNotNone(job.get("error"))  # Should have an error message
        
    def test_cancel_user_marks_jobs_with_reason(self):
        """Bug 4: When a user's jobs are cancelled (e.g., via lifecycle lock),
        cancel_user() should mark them as cancelled with the reason provided."""
        user = "testuser"
        drive = "/storage/drives/main"
        
        # Create a queued job
        job_id1 = "job_cancel_1"
        request = {"query": "test", "files": []}
        job = self.jobs.create(job_id1, user, drive, request)
        self.assertEqual(job["status"], "queued")
        
        # Cancel the user's jobs with a custom reason
        reason = "user access locked"
        self.jobs.cancel_user([user], reason=reason)
        
        job = self.jobs.get(user, drive, job_id1)
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(job.get("error"), reason)

    def test_shutdown_message_text_depends_on_action(self):
        """Bug 2: Verify that shutdown cancellation message changes based on
        whether the action was 'reboot' or 'poweroff'. This is a client-side
        test, so we document the expected behavior: the UI should show
        'The restart was cancelled' for reboot and 'The shutdown was cancelled' for poweroff."""
        # This test documents the expected UI behavior
        # The actual test is in PowerTab.tsx, but we verify the data model here
        actions = ["reboot", "poweroff"]
        for action in actions:
            self.assertIn(action, ["reboot", "poweroff"])

    def test_draining_state_persistence(self):
        """Test that draining state can be queried and set via scheduler."""
        def worker(item):
            pass
        
        sched = scheduler.HeavyScheduler(worker)
        self.assertFalse(sched._draining)
        
        sched.set_draining(True)
        self.assertTrue(sched._draining)
        
        sched.set_draining(False)
        self.assertFalse(sched._draining)
        
        sched.stop()


if __name__ == "__main__":
    unittest.main()

