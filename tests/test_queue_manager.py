import threading
import time
import unittest

from legacy_app.queue_manager import QueueManager, ServerClock


class FakeClock:
    def __init__(self, now=2_000_000_000_000):
        self.now = now
        self.sync_calls = 0

    def sync(self, force=False, samples=None):
        self.sync_calls += 1
        return True

    def now_ms(self):
        return self.now

    def age_ms(self):
        return 0

    def ready(self):
        return True

    def snapshot(self, force=False, samples=None):
        self.sync(force=force, samples=samples)
        return {
            "success": True,
            "server_time": self.now,
            "online_count": 1,
            "uncertainty_ms": 5,
            "rtt_ms": 10,
            "age_ms": 0,
            "sample_count": samples or 1,
            "offset_ms": 0,
        }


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
        self.assertEqual(public["confirmationSource"], "polling")
        self.assertNotIn("auth_token", public)
        self.assertNotIn("secret_val", public)
        manager.shutdown()

    def test_selection_options_are_private_and_forwarded(self):
        calls = []
        manager = self.make_manager(
            lambda *args: calls.append(args) or {
                "submitted": True,
                "retryable": False,
                "message": "已进入队列",
            }
        )

        job = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            selection_options={"chooseVolunteer": "2"},
        )
        self.assertNotIn("selection_options", job)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitting"

        manager._submit_job(job["id"])

        self.assertEqual(calls[0][-1], {"chooseVolunteer": "2"})
        self.assertIsNone(internal["selection_options"])
        self.assertNotIn("selection_options", manager.list_jobs("student")[0])
        manager.shutdown()

    def test_global_active_job_helpers_support_desktop_shutdown(self):
        manager = self.make_manager(lambda *args: {})
        self.add(manager)
        try:
            self.assertTrue(manager.has_any_active_jobs())
            self.assertEqual(manager.cancel_all_active(), 1)
            self.assertFalse(manager.has_any_active_jobs())
            self.assertEqual(manager.list_jobs("student")[0]["status"], "cancelled")
            self.assertEqual(manager.cancel_all_active(), 0)
        finally:
            manager.shutdown()

    def test_clock_sync_policy_freezes_before_start(self):
        self.assertEqual(QueueManager._clock_sync_policy(9_999), (0, 1.0))
        self.assertEqual(QueueManager._clock_sync_policy(20_000), (1, 3.0))
        self.assertEqual(QueueManager._clock_sync_policy(60_000), (3, 10.0))

    def test_background_clock_sync_does_not_block_or_overlap(self):
        started = threading.Event()
        release = threading.Event()

        class BlockingClock(FakeClock):
            def sync(self, force=False, samples=None):
                started.set()
                release.wait(timeout=1)
                return True

        manager = QueueManager(clock=BlockingClock(), autostart=False)
        before = time.monotonic()
        self.assertTrue(manager._schedule_clock_sync(None, 1))
        self.assertLess(time.monotonic() - before, 0.1)
        self.assertTrue(started.wait(timeout=0.5))
        self.assertFalse(manager._schedule_clock_sync(None, 1))
        release.set()
        manager.shutdown()

    def test_due_job_runs_while_initial_clock_sync_is_slow(self):
        sync_started = threading.Event()
        release_sync = threading.Event()
        submitted = threading.Event()

        class SlowUnavailableClock:
            def now_ms(self):
                return None

            def sync(self, force=False, samples=None):
                sync_started.set()
                release_sync.wait(timeout=1)
                return False

        manager = QueueManager(
            submitter=lambda *args: submitted.set() or {
                "submitted": False,
                "retryable": False,
                "message": "done",
            },
            clock=SlowUnavailableClock(),
            autostart=False,
        )
        job = self.add(manager)
        internal = manager._jobs[job["id"]]
        internal["prepared"] = True
        internal["nextAttemptAt"] = int(time.time() * 1000) + 20_000

        try:
            manager._ensure_started()
            self.assertTrue(sync_started.wait(timeout=0.5))
            with manager._condition:
                internal["nextAttemptAt"] = int(time.time() * 1000) - 1
                manager._condition.notify_all()
            self.assertTrue(submitted.wait(timeout=0.5))
        finally:
            release_sync.set()
            manager.shutdown()

    def test_websocket_success_confirms_matching_submitted_jobs(self):
        manager = self.make_manager(lambda *args: {})
        first = self.add(manager)
        second = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50, channel="vpn",
        )
        for job_id in (first["id"], second["id"]):
            manager._jobs[job_id]["status"] = "submitted"
            manager._jobs[job_id]["attempts"] = 1

        confirmed = manager.confirm_from_websocket(
            "student", "clazz", "选课成功:course"
        )
        self.assertEqual(len(confirmed), 2)
        for job in manager.list_jobs("student"):
            self.assertEqual(job["status"], "selected")
            self.assertEqual(job["confirmationSource"], "websocket")
            self.assertIsNotNone(job["confirmedAt"])
        manager.shutdown()

    def test_websocket_success_ignores_unsubmitted_and_other_courses(self):
        manager = self.make_manager(lambda *args: {})
        self.add(manager)
        self.assertEqual(manager.confirm_from_websocket("student", "clazz"), [])
        internal = next(iter(manager._jobs.values()))
        internal["attempts"] = 1
        internal["status"] = "submitted"
        self.assertEqual(manager.confirm_from_websocket("student", "other"), [])
        self.assertEqual(manager.confirm_from_websocket("other", "clazz"), [])
        self.assertEqual(internal["status"], "submitted")
        manager.shutdown()

    def test_duplicate_allows_other_channel(self):
        manager = self.make_manager(lambda *args: {})
        first = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50, channel="direct",
        )
        second = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50, channel="vpn",
        )
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["channel"], "direct")
        self.assertEqual(second["channel"], "vpn")
        manager.shutdown()

    def test_dual_link_selects_earlier_calculated_server_time(self):
        manager = self.make_manager(lambda *args: {})
        direct = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            channel="direct", link_group_id="links",
        )
        vpn = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            channel="vpn", link_group_id="links",
        )
        manager.finalize_link_group("student", "links")
        direct_job = manager._jobs[direct["id"]]
        vpn_job = manager._jobs[vpn["id"]]
        for job in (direct_job, vpn_job):
            job["prepared"] = True
        direct_job["linkClockOffsetMs"] = 25.0
        direct_job["linkClockUncertaintyMs"] = 2
        vpn_job["linkClockOffsetMs"] = -10.0
        vpn_job["linkClockUncertaintyMs"] = 4

        self.assertFalse(manager._select_submission_channel_locked(direct_job))
        self.assertEqual(direct_job["status"], "cancelled")
        self.assertEqual(direct_job["linkSelected"], False)
        self.assertEqual(vpn_job["status"], "waiting")
        self.assertEqual(vpn_job["linkSelected"], True)
        self.assertEqual(vpn_job["linkLeadMs"], 35)
        self.assertIn("WebVPN", direct_job["message"])
        manager.shutdown()

    def test_dual_link_prefers_successful_clock_probe(self):
        manager = self.make_manager(lambda *args: {})
        direct = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            channel="direct", link_group_id="links",
        )
        vpn = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            channel="vpn", link_group_id="links",
        )
        direct_job = manager._jobs[direct["id"]]
        vpn_job = manager._jobs[vpn["id"]]
        for job in (direct_job, vpn_job):
            job["prepared"] = True
        direct_job["linkClockOffsetMs"] = 5.0
        vpn_job["linkClockOffsetMs"] = None

        self.assertFalse(manager._select_submission_channel_locked(direct_job))
        manager.finalize_link_group("student", "links")
        self.assertTrue(manager._select_submission_channel_locked(direct_job))
        self.assertEqual(vpn_job["status"], "cancelled")
        self.assertIn("直连", vpn_job["message"])
        manager.shutdown()

    def test_channel_clock_uses_rtt_midpoint(self):
        walls = iter([1.0, 1.02])
        manager = QueueManager(
            clock=FakeClock(),
            channel_time_getter=lambda: (1500, None),
            wall_time=lambda: next(walls),
            autostart=False,
        )
        job = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
        )

        offset, uncertainty = manager._measure_channel_clock(
            manager._jobs[job["id"]], samples=1
        )

        self.assertEqual(offset, 490.0)
        self.assertEqual(uncertainty, 10)
        manager.shutdown()

    def test_background_worker_sends_only_selected_dual_link(self):
        calls = []
        manager = QueueManager(
            submitter=lambda *args: calls.append(args) or {
                "submitted": False,
                "retryable": False,
                "message": "失败",
            },
            clock=FakeClock(),
            autostart=False,
        )
        direct = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2020-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=1, min_interval_ms=10, max_interval_ms=10,
            channel="direct", link_group_id="links",
        )
        vpn = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2020-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=1, min_interval_ms=10, max_interval_ms=10,
            channel="vpn", link_group_id="links",
        )
        direct_job = manager._jobs[direct["id"]]
        vpn_job = manager._jobs[vpn["id"]]
        for job in (direct_job, vpn_job):
            job["prepared"] = True
        direct_job["linkClockOffsetMs"] = 10.0
        vpn_job["linkClockOffsetMs"] = -5.0
        manager.finalize_link_group("student", "links")

        manager._ensure_started()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if vpn_job["status"] == "failed":
                break
            time.sleep(0.02)

        self.assertEqual(len(calls), 1)
        self.assertEqual(direct_job["status"], "cancelled")
        self.assertEqual(direct_job["attempts"], 0)
        self.assertEqual(vpn_job["status"], "failed")
        self.assertEqual(vpn_job["attempts"], 1)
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


    def test_fixed_interval_and_first_offset(self):
        delays = []
        manager = self.make_manager(
            lambda *args: {"submitted": False, "retryable": True, "message": "系统繁忙"}
        )
        manager._random_uniform = lambda low, high: delays.append((low, high)) or 999
        job = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=120, max_interval_ms=500,
            first_offset_ms=250, interval_mode="fixed",
        )
        internal = manager._jobs[job["id"]]
        self.assertEqual(job["intervalMode"], "fixed")
        self.assertEqual(job["firstOffsetMs"], 250)
        self.assertEqual(job["maxIntervalMs"], 120)
        self.assertEqual(internal["nextAttemptAt"], internal["startTime"] + 250)
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "retry_wait")
        self.assertEqual(internal["nextAttemptAt"], manager.clock.now_ms() + 120)
        self.assertEqual(delays, [])  # fixed mode should not sample random
        manager.shutdown()

    def test_random_interval_uses_bounds(self):
        manager = self.make_manager(
            lambda *args: {"submitted": False, "retryable": True, "message": "系统繁忙"}
        )
        manager._random_uniform = lambda low, high: (low + high) / 2
        job = self.add(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitting"
        manager._submit_job(job["id"])
        self.assertEqual(internal["status"], "retry_wait")
        expected = manager.clock.now_ms() + int((10 + 500) / 2)
        self.assertEqual(internal["nextAttemptAt"], expected)
        manager.shutdown()

    def test_alternative_group_cancels_other_classes_after_selection(self):
        manager = self.make_manager(lambda *args: {})
        primary_direct = self.add(manager)
        primary_vpn = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="primary", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50, channel="vpn",
        )
        backup_direct = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="backup", secret_val="old", course_name="backup", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            alternative_to_job_id=primary_direct["id"],
        )
        backup_vpn = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="backup", secret_val="old", course_name="backup", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50, channel="vpn",
            alternative_to_job_id=primary_direct["id"],
        )

        jobs = {job["id"]: job for job in manager.list_jobs("student")}
        group_ids = {jobs[job_id]["alternativeGroupId"] for job_id in jobs}
        self.assertEqual(len(group_ids), 1)
        self.assertNotIn(None, group_ids)
        self.assertEqual(jobs[primary_direct["id"]]["alternativePriority"], 0)
        self.assertEqual(jobs[primary_vpn["id"]]["alternativePriority"], 0)
        self.assertEqual(jobs[backup_direct["id"]]["alternativePriority"], 1)
        self.assertEqual(jobs[backup_vpn["id"]]["alternativePriority"], 1)
        for job_id in (backup_direct["id"], backup_vpn["id"]):
            manager._jobs[job_id]["status"] = "submitted"
            manager._jobs[job_id]["attempts"] = 1

        confirmed = manager.confirm_from_websocket("student", "backup", "选课成功")

        self.assertEqual(len(confirmed), 2)
        jobs = {job["id"]: job for job in manager.list_jobs("student")}
        self.assertEqual(jobs[backup_direct["id"]]["status"], "selected")
        self.assertEqual(jobs[backup_vpn["id"]]["status"], "selected")
        self.assertEqual(jobs[primary_direct["id"]]["status"], "cancelled")
        self.assertEqual(jobs[primary_vpn["id"]]["status"], "cancelled")
        self.assertIn("backup", jobs[primary_direct["id"]]["message"])
        manager.shutdown()

    def test_alternative_target_must_be_active_same_owner_and_batch(self):
        manager = self.make_manager(lambda *args: {})
        primary = self.add(manager)
        common = dict(
            auth_token="token", batch_begin_time="2099-01-01 00:00:00",
            clazz_type="XGKC", clazz_id="backup", secret_val="old",
            course_name="backup", teacher="teacher", max_attempts=3,
            min_interval_ms=50, max_interval_ms=50,
            alternative_to_job_id=primary["id"],
        )
        with self.assertRaisesRegex(ValueError, "不存在或已结束"):
            manager.add_job(owner="other", batch_id="batch", **common)
        with self.assertRaisesRegex(ValueError, "同一批次"):
            manager.add_job(owner="student", batch_id="other-batch", **common)
        manager.cancel_job("student", primary["id"])
        with self.assertRaisesRegex(ValueError, "不存在或已结束"):
            manager.add_job(owner="student", batch_id="batch", **common)
        manager.shutdown()

    def test_alternative_waits_until_all_primary_channels_fail(self):
        manager = self.make_manager(lambda *args: {})
        primary = self.add(manager)
        primary_vpn = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50, channel="vpn",
        )
        backup = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="backup", secret_val="old", course_name="backup", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            alternative_to_job_id=primary["id"],
        )
        primary_job = manager._jobs[primary["id"]]
        primary_vpn_job = manager._jobs[primary_vpn["id"]]
        backup_job = manager._jobs[backup["id"]]

        primary_job["status"] = "submitting"
        self.assertTrue(manager._alternative_waiting_for_predecessor_locked(backup_job))
        primary_job["status"] = "submitted"
        self.assertTrue(manager._alternative_waiting_for_predecessor_locked(backup_job))
        primary_job["status"] = "retry_wait"
        self.assertTrue(manager._alternative_waiting_for_predecessor_locked(backup_job))
        primary_job["status"] = "unconfirmed"
        self.assertTrue(manager._alternative_waiting_for_predecessor_locked(backup_job))
        primary_job["status"] = "failed"
        self.assertTrue(manager._alternative_waiting_for_predecessor_locked(backup_job))
        primary_vpn_job["status"] = "failed"
        self.assertFalse(manager._alternative_waiting_for_predecessor_locked(backup_job))
        manager.shutdown()

    def test_background_worker_starts_backup_only_after_primary_failure(self):
        calls = []
        observations = []

        def submitter(_token, _batch, _clazz_type, clazz_id, *_args):
            calls.append(clazz_id)
            if clazz_id == "backup":
                primary_status = manager._jobs[primary["id"]]["status"]
                observations.append(primary_status)
            return {"submitted": False, "retryable": False, "message": "明确失败"}

        manager = QueueManager(
            submitter=submitter,
            course_getter=lambda *args: {
                "code": 200,
                "data": {"rows": [{"JXBID": args[-1], "secretVal": "fresh"}]},
            },
            selected_getter=lambda *args: {"success": True, "data": []},
            clock=FakeClock(),
            autostart=False,
        )
        primary = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2020-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="primary", secret_val="old", course_name="primary", teacher="teacher",
            max_attempts=1, min_interval_ms=10, max_interval_ms=10,
        )
        backup = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2020-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="backup", secret_val="old", course_name="backup", teacher="teacher",
            max_attempts=1, min_interval_ms=10, max_interval_ms=10,
            alternative_to_job_id=primary["id"],
        )

        manager._ensure_started()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if manager._jobs[backup["id"]]["status"] == "failed":
                break
            time.sleep(0.02)

        self.assertEqual(calls, ["primary", "backup"])
        self.assertEqual(observations, ["failed"])
        manager.shutdown()

    def test_alternatives_receive_sequential_priorities(self):
        manager = self.make_manager(lambda *args: {})
        primary = self.add(manager)
        first_backup = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="backup-1", secret_val="old", course_name="backup 1", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            alternative_to_job_id=primary["id"],
        )
        second_backup = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="backup-2", secret_val="old", course_name="backup 2", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            alternative_to_job_id=first_backup["id"],
        )

        self.assertEqual(primary["alternativePriority"], None)
        jobs = {job["id"]: job for job in manager.list_jobs("student")}
        self.assertEqual(jobs[primary["id"]]["alternativePriority"], 0)
        self.assertEqual(jobs[first_backup["id"]]["alternativePriority"], 1)
        self.assertEqual(jobs[second_backup["id"]]["alternativePriority"], 2)
        self.assertEqual(jobs[first_backup["id"]]["message"], "等待主选失败")
        self.assertEqual(jobs[second_backup["id"]]["message"], "等待第 1 备选失败")
        manager.shutdown()

    def test_update_waiting_job_configuration_reschedules_first_attempt(self):
        manager = self.make_manager(lambda *args: {"submitted": True, "message": "ok"})
        job = self.add(manager)
        internal = manager._jobs[job["id"]]

        updated = manager.update_job_config(
            "student",
            job["id"],
            max_attempts=4,
            min_interval_ms=80,
            max_interval_ms=300,
            first_offset_ms=-250,
            interval_mode="random",
        )

        self.assertEqual(updated["maxAttempts"], 4)
        self.assertEqual(updated["minIntervalMs"], 80)
        self.assertEqual(updated["maxIntervalMs"], 300)
        self.assertEqual(updated["firstOffsetMs"], -250)
        self.assertEqual(internal["nextAttemptAt"], internal["startTime"] - 250)
        manager.shutdown()

    def test_update_retry_wait_job_uses_new_interval(self):
        manager = self.make_manager(lambda *args: {"submitted": False, "retryable": True})
        job = self.add(manager)
        internal = manager._jobs[job["id"]]
        internal["attempts"] = 2
        internal["status"] = "retry_wait"

        updated = manager.update_job_config(
            "student",
            job["id"],
            max_attempts=5,
            min_interval_ms=120,
            max_interval_ms=999,
            first_offset_ms=0,
            interval_mode="fixed",
        )

        self.assertEqual(updated["maxIntervalMs"], 120)
        self.assertEqual(internal["nextAttemptAt"], manager.clock.now_ms() + 120)
        manager.shutdown()

    def test_update_job_rejects_ineligible_status_and_attempt_limit(self):
        manager = self.make_manager(lambda *args: {})
        job = self.add(manager)
        internal = manager._jobs[job["id"]]
        internal["status"] = "submitted"
        with self.assertRaisesRegex(ValueError, "当前状态不可修改"):
            manager.update_job_config(
                "student", job["id"], max_attempts=3, min_interval_ms=50,
                max_interval_ms=100, first_offset_ms=0, interval_mode="random",
            )
        internal["status"] = "retry_wait"
        internal["attempts"] = 3
        with self.assertRaisesRegex(ValueError, "须大于已执行次数"):
            manager.update_job_config(
                "student", job["id"], max_attempts=3, min_interval_ms=50,
                max_interval_ms=100, first_offset_ms=0, interval_mode="random",
            )
        manager.shutdown()

    def test_prepare_respects_first_offset(self):
        manager = self.make_manager(lambda *args: {"submitted": True, "message": "ok"})
        job = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            first_offset_ms=800, interval_mode="fixed",
        )
        internal = manager._jobs[job["id"]]
        manager.clock.now = internal["startTime"] + 100
        internal["status"] = "preparing"
        manager._prepare_job(job["id"])
        self.assertEqual(internal["nextAttemptAt"], internal["startTime"] + 800)
        manager.shutdown()


    def test_negative_first_offset(self):
        manager = self.make_manager(lambda *args: {"submitted": True, "message": "ok"})
        job = manager.add_job(
            owner="student", auth_token="token", batch_id="batch",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="clazz", secret_val="old", course_name="course", teacher="teacher",
            max_attempts=3, min_interval_ms=50, max_interval_ms=50,
            first_offset_ms=-120, interval_mode="fixed",
        )
        internal = manager._jobs[job["id"]]
        self.assertEqual(job["firstOffsetMs"], -120)
        self.assertEqual(internal["nextAttemptAt"], internal["startTime"] - 120)
        manager.shutdown()


class ServerClockTests(unittest.TestCase):
    def test_multi_sample_picks_lowest_uncertainty(self):
        probes = iter([(1_000_000_100, 1), (1_000_000_050, 1), (1_000_000_200, 2)])
        # RTTs 40ms, 10ms, 80ms -> keep uncertainty 5
        walls = iter([0.0, 0.04, 0.05, 0.06, 0.10, 0.18])
        mono = [0.0]
        clock = ServerClock(
            time_getter=lambda: next(probes),
            wall_time=lambda: next(walls),
            monotonic=lambda: mono[0],
            samples=3,
        )
        self.assertTrue(clock.sync(force=True, samples=3))
        self.assertEqual(clock._uncertainty_ms, 5)
        # now_ms needs a wall reading after probes are exhausted
        clock._wall_time = lambda: 1.0
        self.assertIsNotNone(clock.now_ms())

    def test_concurrent_sync_does_not_duplicate_probes(self):
        started = threading.Event()
        release = threading.Event()
        calls = 0

        def probe():
            nonlocal calls
            calls += 1
            started.set()
            release.wait(timeout=1)
            return 1_000, 1

        clock = ServerClock(time_getter=probe, samples=1)
        worker = threading.Thread(target=lambda: clock.sync(force=True))
        worker.start()
        self.assertTrue(started.wait(timeout=0.5))
        self.assertFalse(clock.sync(force=True))
        self.assertEqual(calls, 1)
        release.set()
        worker.join(timeout=1)
        self.assertFalse(worker.is_alive())



    def test_rebind_transport_by_channel_and_remove(self):
        manager = QueueManager(clock=FakeClock(), autostart=False)
        t_direct = object()
        t_vpn = object()
        t_vpn2 = object()
        job_d = manager.add_job(
            owner="0001", auth_token="tok", batch_id="b",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="c1", secret_val="s", course_name="n", teacher="t",
            max_attempts=3, min_interval_ms=10, max_interval_ms=20,
            transport=t_direct, channel="direct",
        )
        job_v = manager.add_job(
            owner="0001", auth_token="tok", batch_id="b",
            batch_begin_time="2099-01-01 00:00:00", clazz_type="XGKC",
            clazz_id="c1", secret_val="s", course_name="n", teacher="t",
            max_attempts=3, min_interval_ms=10, max_interval_ms=20,
            transport=t_vpn, channel="vpn",
        )
        result = manager.rebind_transport(
            "0001",
            transports={"direct": t_direct, "vpn": t_vpn2},
            auth_token="tok2",
        )
        self.assertEqual(result["updated"], 2)
        jobs = {j["id"]: j for j in manager.list_jobs("0001")}
        # list_jobs is public; inspect internal for transport
        internal = manager._jobs
        self.assertIs(internal[job_v["id"]]["transport"], t_vpn2)
        self.assertEqual(internal[job_d["id"]]["auth_token"], "tok2")
        removed = manager.rebind_transport(
            "0001",
            transports={"direct": t_direct},
            remove_channels=["vpn"],
        )
        self.assertEqual(removed["cancelled"], 1)
        self.assertEqual(internal[job_v["id"]]["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
