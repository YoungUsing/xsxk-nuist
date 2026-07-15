import unittest
import time

from queue_manager import QueueManager


class FakeClock:
    def __init__(self, now=2_000_000_000_000):
        self.now = now

    def sync(self, force=False):
        return True

    def now_ms(self):
        return self.now


class QueueManagerTests(unittest.TestCase):
    def make_manager(self, submitter, selected_getter=None):
        course = {"code": 200, "data": {"rows": [{"JXBID": "clazz", "secretVal": "fresh"}]}}
        return QueueManager(
            submitter=submitter,
            course_getter=lambda *args: course,
            selected_getter=selected_getter or (lambda *args: {"success": True, "data": []}),
            clock=FakeClock(),
            random_uniform=lambda low, high: low,
            autostart=False,
        )

    def add(self, manager):
        return manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=10, min_interval_ms=10, max_interval_ms=500,
        )

    def test_retry_then_submit_then_confirm(self):
        results = iter([
            {"submitted": False, "retryable": True, "message": "系统繁忙"},
            {"submitted": True, "retryable": False, "message": "已进入队列"},
        ])
        manager = self.make_manager(
            lambda *args: next(results),
            lambda *args: {"success": True, "data": [{"JXBID": "clazz"}]},
        )
        job = self.add(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "preparing"
        manager._prepare_job(job["id"])
        self.assertEqual(internal["secret_val"], "fresh")
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "retry_wait")
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "submitted")
        manager._confirm_job(job["id"])
        public = manager.list_jobs("student")[0]
        self.assertEqual(public["status"], "selected")
        self.assertNotIn("auth_token", public)
        self.assertNotIn("secret_val", public)
        manager.shutdown()

    def test_duplicate_and_cancel(self):
        manager = self.make_manager(lambda *args: {})
        first = self.add(manager)
        with self.assertRaises(ValueError):
            self.add(manager)
        self.assertTrue(manager.cancel_job("student", first["id"]))
        self.assertEqual(manager.list_jobs("student")[0]["status"], "cancelled")
        manager.shutdown()

    def test_background_worker_runs_due_job(self):
        manager = QueueManager(
            submitter=lambda *args: {"submitted": True, "message": "已进入队列"},
            course_getter=lambda *args: {"code": 200, "data": {"rows": [{"JXBID": "clazz", "secretVal": "fresh"}]}},
            selected_getter=lambda *args: {"success": True, "data": [{"JXBID": "clazz"}]},
            clock=FakeClock(),
            random_uniform=lambda low, high: low,
        )
        job = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2020-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=10, min_interval_ms=10, max_interval_ms=500,
        )
        deadline = time.monotonic() + 2
        status = None
        while time.monotonic() < deadline:
            status = manager.list_jobs("student")[0]["status"]
            if status == "selected":
                break
            time.sleep(0.02)
        self.assertEqual(status, "selected")
        self.assertEqual(manager.list_jobs("student")[0]["id"], job["id"])
        manager.shutdown()

    def test_retry_limit_stops_submission(self):
        manager = self.make_manager(
            lambda *args: {"submitted": False, "retryable": True, "message": "系统繁忙"}
        )
        job = self.add(manager)
        internal = manager._jobs[job["id"]]
        internal["maxAttempts"] = 3
        for attempt in range(3):
            internal["status"] = "submitting"
            manager._submit_job(job["id"])
            if attempt < 2:
                self.assertEqual(internal["status"], "retry_wait")
        self.assertEqual(internal["status"], "failed")
        self.assertEqual(internal["attempts"], 3)
        manager.shutdown()


if __name__ == "__main__":
    unittest.main()
