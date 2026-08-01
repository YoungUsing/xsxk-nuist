import logging
import random
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from legacy_app.nuist_xsxk_api import (
    addClass,
    findClassById,
    getList,
    getSelectedClasses,
    getSRVTime,
    reset_transport,
    use_transport,
)


ACTIVE_STATES = {
    "waiting",
    "preparing",
    "submitting",
    "retry_wait",
    "submitted",
}
TERMINAL_STATES = {
    "selected",
    "unconfirmed",
    "needs_confirmation",
    "auth_expired",
    "failed",
    "cancelled",
}
CANCELABLE_STATES = {"waiting", "preparing", "retry_wait"}
ALTERNATIVE_FAILURE_STATES = {"failed", "cancelled"}

logger = logging.getLogger("xsxk.queue")

CLOCK_FREEZE_WINDOW_MS = 10_000
PREPARE_LEAD_MS = 30_000


class ServerClock:
    """School-server time via RTT midpoint; keep the lowest half-RTT sample."""

    def __init__(
        self,
        time_getter: Callable[[], tuple[Optional[int], Optional[int]]] = getSRVTime,
        wall_time: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
        samples: int = 3,
    ) -> None:
        self._time_getter = time_getter
        self._wall_time = wall_time
        self._monotonic = monotonic
        self._samples = max(1, int(samples))
        self._lock = threading.Lock()
        self._sync_lock = threading.Lock()
        self._offset_ms: Optional[float] = None
        self._last_success = 0.0
        self._online_count: Optional[int] = None
        self._uncertainty_ms: Optional[int] = None

    def _probe(self) -> Optional[tuple[float, int, Optional[int]]]:
        started = self._wall_time() * 1000
        server_time, online_count = self._time_getter()
        finished = self._wall_time() * 1000
        if server_time is None:
            return None
        rtt = max(0.0, finished - started)
        offset = float(server_time) - ((started + finished) / 2)
        return offset, int(rtt / 2), online_count if isinstance(online_count, int) else None

    def sync(self, force: bool = False, samples: Optional[int] = None) -> bool:
        with self._lock:
            if not force and self._last_success and self._monotonic() - self._last_success < 30:
                return True
            count = max(1, int(samples if samples is not None else self._samples))

        # A page refresh and the scheduler can request a sync at the same time.
        # Reuse the current estimate instead of multiplying traffic to /web/now.
        if not self._sync_lock.acquire(blocking=False):
            return self.ready()
        try:
            best: Optional[tuple[float, int, Optional[int]]] = None
            for index in range(count):
                sample = self._probe()
                if sample is not None and (best is None or sample[1] < best[1]):
                    best = sample
                if index + 1 < count:
                    time.sleep(0.02)

            with self._lock:
                if best is None:
                    return self._offset_ms is not None and self._monotonic() - self._last_success <= 120
                offset, uncertainty, online_count = best
                self._offset_ms = offset
                if online_count is not None:
                    self._online_count = online_count
                self._uncertainty_ms = uncertainty
                self._last_success = self._monotonic()
                return True
        finally:
            self._sync_lock.release()

    def ready(self) -> bool:
        with self._lock:
            return self._offset_ms is not None and self._monotonic() - self._last_success <= 120

    def now_ms(self) -> Optional[int]:
        with self._lock:
            if self._offset_ms is None or self._monotonic() - self._last_success > 120:
                return None
            return int(self._wall_time() * 1000 + self._offset_ms)

    def snapshot(self, force: bool = False, samples: Optional[int] = None) -> dict[str, Any]:
        success = self.sync(force=force, samples=samples)
        now = self.now_ms()
        with self._lock:
            return {
                "success": success and now is not None,
                "server_time": now,
                "online_count": self._online_count,
                "uncertainty_ms": self._uncertainty_ms,
            }


class QueueManager:

    def __init__(
        self,
        submitter: Callable[..., dict[str, Any]] = addClass,
        course_getter: Callable[..., Optional[dict[str, Any]]] = getList,
        selected_getter: Callable[..., dict[str, Any]] = getSelectedClasses,
        clock: Optional[ServerClock] = None,
        random_uniform: Callable[[float, float], float] = random.uniform,
        channel_time_getter: Callable[[], tuple[Optional[int], Optional[int]]] = getSRVTime,
        wall_time: Callable[[], float] = time.time,
        max_workers: int = 2,
        autostart: bool = True,
    ) -> None:
        self._submitter = submitter
        self._course_getter = course_getter
        self._selected_getter = selected_getter
        self.clock = clock or ServerClock()
        self._random_uniform = random_uniform
        self._channel_time_getter = channel_time_getter
        self._wall_time = wall_time
        self._autostart = autostart
        self._condition = threading.Condition(threading.RLock())
        self._jobs: dict[str, dict[str, Any]] = {}
        self._running: set[str] = set()
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="xsxk-job")
        self._clock_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="xsxk-clock")
        self._clock_sync_future: Optional[Future[bool]] = None
        self._thread: Optional[threading.Thread] = None
        self._stopping = False

    def _with_job_transport(self, job: dict[str, Any], func, *args, **kwargs):
        transport = job.get("transport")
        token = use_transport(transport) if transport is not None else use_transport(None)
        try:
            return func(*args, **kwargs)
        finally:
            reset_transport(token)

    @staticmethod
    def _parse_start_time(value: str) -> int:
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=ZoneInfo("Asia/Shanghai")
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("批次开始时间格式无效") from exc
        return int(parsed.timestamp() * 1000)

    def _ensure_started(self) -> None:
        with self._condition:
            if self._thread and self._thread.is_alive():
                return
            self._stopping = False
            self._thread = threading.Thread(
                target=self._run, name="xsxk-scheduler", daemon=True
            )
            self._thread.start()

    @staticmethod
    def _normalize_interval_mode(value: Any) -> str:
        if isinstance(value, str):
            mode = value.strip().lower()
            if mode in {"random", "rand", "jitter"}:
                return "random"
            if mode in {"fixed", "equal", "constant", "flat"}:
                return "fixed"
        return "random"

    def _next_retry_delay_ms(self, job: dict[str, Any]) -> int:
        low = int(job["minIntervalMs"])
        high = int(job["maxIntervalMs"])
        if job.get("intervalMode") == "fixed" or low >= high:
            return low
        return int(self._random_uniform(low, high))

    def _alternative_waiting_for_predecessor_locked(self, job: dict[str, Any]) -> bool:
        group_id = job.get("alternativeGroupId")
        priority = int(job.get("alternativePriority") or 0)
        if not group_id or priority <= 0:
            return False
        return any(
            candidate["owner"] == job["owner"]
            and candidate.get("alternativeGroupId") == group_id
            and int(candidate.get("alternativePriority") or 0) < priority
            and candidate["status"] not in ALTERNATIVE_FAILURE_STATES
            for candidate in self._jobs.values()
        )

    def _measure_channel_clock(
        self, job: dict[str, Any], samples: int = 3
    ) -> tuple[Optional[float], Optional[int]]:
        count = max(1, int(samples))
        best: Optional[tuple[float, int]] = None
        for index in range(count):
            started = self._wall_time() * 1000
            try:
                server_time, _online_count = self._with_job_transport(
                    job, self._channel_time_getter
                )
            except Exception:
                server_time = None
            finished = self._wall_time() * 1000
            if isinstance(server_time, (int, float)) and not isinstance(server_time, bool):
                uncertainty = int(max(0.0, finished - started) / 2)
                offset = float(server_time) - ((started + finished) / 2)
                if best is None or uncertainty < best[1]:
                    best = (offset, uncertainty)
            if index + 1 < count:
                time.sleep(0.02)
        return best if best is not None else (None, None)

    def _select_submission_channel_locked(self, job: dict[str, Any]) -> bool:
        group_id = job.get("linkGroupId")
        if not group_id:
            return True
        siblings = [
            candidate
            for candidate in self._jobs.values()
            if candidate["owner"] == job["owner"]
            and candidate.get("linkGroupId") == group_id
        ]
        if not siblings or not all(candidate.get("linkGroupReady") for candidate in siblings):
            return False
        active = [candidate for candidate in siblings if candidate["status"] in ACTIVE_STATES]
        if len(active) <= 1:
            if active:
                active[0]["linkSelected"] = True
            return bool(active and active[0]["id"] == job["id"])
        if any(
            candidate["status"] == "preparing" or not candidate.get("prepared")
            for candidate in active
        ):
            return False

        def score(candidate: dict[str, Any]) -> tuple[bool, float, int, int]:
            offset = candidate.get("linkClockOffsetMs")
            uncertainty = candidate.get("linkClockUncertaintyMs")
            return (
                offset is None,
                float(offset) if offset is not None else float("inf"),
                int(uncertainty) if uncertainty is not None else 2**31,
                int(candidate.get("createdAt") or 0),
            )

        winner = min(active, key=score)
        valid_offsets = sorted(
            float(candidate["linkClockOffsetMs"])
            for candidate in active
            if candidate.get("linkClockOffsetMs") is not None
        )
        lead_ms = int(valid_offsets[1] - valid_offsets[0]) if len(valid_offsets) > 1 else None
        winner["linkSelected"] = True
        winner["linkLeadMs"] = lead_ms
        winner_label = "WebVPN" if winner.get("channel") == "vpn" else "直连"
        for candidate in active:
            if candidate["id"] == winner["id"]:
                continue
            candidate["linkSelected"] = False
            self._terminal_locked(
                candidate,
                "cancelled",
                f"双链校时选择{winner_label}发包",
            )
        logger.info(
            "link selected group=%s xh=%s clazz=%s channel=%s lead_ms=%s offsets=%s",
            group_id,
            job.get("owner"),
            job.get("clazzId"),
            winner.get("channel"),
            lead_ms,
            {
                candidate.get("channel"): candidate.get("linkClockOffsetMs")
                for candidate in siblings
            },
        )
        return winner["id"] == job["id"]

    def add_job(
        self,
        *,
        owner: str,
        auth_token: str,
        batch_id: str,
        batch_begin_time: str,
        clazz_type: str,
        clazz_id: str,
        secret_val: str,
        course_name: str,
        teacher: str,
        max_attempts: int,
        min_interval_ms: int,
        max_interval_ms: int,
        first_offset_ms: int = 0,
        interval_mode: str = "random",
        selection_options: Optional[dict[str, str]] = None,
        alternative_to_job_id: Optional[str] = None,
        link_group_id: Optional[str] = None,
        transport: Any = None,
        channel: str = "direct",
    ) -> dict[str, Any]:
        start_time = self._parse_start_time(batch_begin_time)
        mode = self._normalize_interval_mode(interval_mode)
        offset = int(first_offset_ms)
        with self._condition:
            channel_name = str(channel or "direct")
            duplicate = next(
                (
                    job
                    for job in self._jobs.values()
                    if job["owner"] == owner
                    and job["batchId"] == batch_id
                    and job["clazzType"] == clazz_type
                    and job["clazzId"] == clazz_id
                    and job.get("channel", "direct") == channel_name
                    and job["status"] in ACTIVE_STATES
                ),
                None,
            )
            if duplicate:
                raise ValueError("该教学班已有活跃任务")

            alternative_group_id: Optional[str] = None
            alternative_priority: Optional[int] = None
            if alternative_to_job_id:
                alternative = self._jobs.get(str(alternative_to_job_id))
                if (
                    not alternative
                    or alternative["owner"] != owner
                    or alternative["status"] not in ACTIVE_STATES
                ):
                    raise ValueError("备选目标不存在或已结束")
                if alternative["batchId"] != batch_id:
                    raise ValueError("备选任务必须属于同一批次")
                if alternative["clazzId"] == clazz_id:
                    raise ValueError("不能将同一教学班添加为备选")
                alternative_group_id = alternative.get("alternativeGroupId") or uuid.uuid4().hex
                for related in self._jobs.values():
                    if (
                        related["owner"] == owner
                        and related["batchId"] == alternative["batchId"]
                        and related["clazzType"] == alternative["clazzType"]
                        and related["clazzId"] == alternative["clazzId"]
                        and related["status"] in ACTIVE_STATES
                    ):
                        related["alternativeGroupId"] = alternative_group_id
                        related["alternativePriority"] = int(
                            alternative.get("alternativePriority") or 0
                        )
                same_choice = next(
                    (
                        related
                        for related in self._jobs.values()
                        if related["owner"] == owner
                        and related["batchId"] == batch_id
                        and related["clazzId"] == clazz_id
                        and related.get("alternativeGroupId") == alternative_group_id
                    ),
                    None,
                )
                if same_choice:
                    alternative_priority = int(same_choice.get("alternativePriority") or 0)
                else:
                    group_priorities = [
                        int(related.get("alternativePriority") or 0)
                        for related in self._jobs.values()
                        if related["owner"] == owner
                        and related.get("alternativeGroupId") == alternative_group_id
                    ]
                    alternative_priority = max(group_priorities, default=0) + 1

            now = int(time.time() * 1000)
            job_id = uuid.uuid4().hex
            first_attempt_at = start_time + offset
            self._jobs[job_id] = {
                "id": job_id,
                "owner": owner,
                "auth_token": auth_token,
                "transport": transport,
                "secret_val": secret_val,
                "selection_options": dict(selection_options or {}),
                "batchId": batch_id,
                "clazzType": clazz_type,
                "clazzId": clazz_id,
                "courseName": course_name,
                "teacher": teacher,
                "channel": channel_name,
                "alternativeGroupId": alternative_group_id,
                "alternativePriority": alternative_priority,
                "linkGroupId": str(link_group_id) if link_group_id else None,
                "linkGroupReady": not bool(link_group_id),
                "linkClockOffsetMs": None,
                "linkClockUncertaintyMs": None,
                "linkSelected": None,
                "linkLeadMs": None,
                "startTime": start_time,
                "firstOffsetMs": offset,
                "intervalMode": mode,
                "status": "waiting",
                "attempts": 0,
                "maxAttempts": max_attempts,
                "minIntervalMs": min_interval_ms,
                "maxIntervalMs": max_interval_ms if mode == "random" else min_interval_ms,
                "message": (
                    (
                        "等待主选失败"
                        if alternative_priority == 1
                        else f"等待第 {alternative_priority - 1} 备选失败"
                    )
                    if alternative_priority
                    else (
                        "等待批次开始"
                        if offset == 0
                        else (
                            f"等待批次开始前 {-offset} ms 首包"
                            if offset < 0
                            else f"等待批次开始后 {offset} ms"
                        )
                    )
                ),
                "warning": None,
                "prepared": False,
                "nextAttemptAt": first_attempt_at,
                "nextConfirmAt": None,
                "confirmDeadline": None,
                "cancel_requested": False,
                "createdAt": now,
                "updatedAt": now,
                "submittedAt": None,
                "confirmedAt": None,
                "confirmationSource": None,
            }
            result = self._public_job(self._jobs[job_id])
            self._condition.notify_all()
        logger.info(
            "job created id=%s xh=%s course=%s clazz=%s start=%s attempts=%s",
            result["id"],
            owner,
            course_name,
            clazz_id,
            batch_begin_time,
            max_attempts,
        )
        if self._autostart:
            self._ensure_started()
        return result

    @staticmethod
    def _public_job(job: dict[str, Any]) -> dict[str, Any]:
        allowed = (
            "id",
            "batchId",
            "clazzType",
            "clazzId",
            "courseName",
            "teacher",
            "channel",
            "alternativeGroupId",
            "alternativePriority",
            "linkClockOffsetMs",
            "linkClockUncertaintyMs",
            "linkSelected",
            "linkLeadMs",
            "startTime",
            "status",
            "attempts",
            "maxAttempts",
            "minIntervalMs",
            "maxIntervalMs",
            "firstOffsetMs",
            "intervalMode",
            "message",
            "warning",
            "createdAt",
            "updatedAt",
            "submittedAt",
            "confirmedAt",
            "confirmationSource",
        )
        return {key: job.get(key) for key in allowed}

    def list_jobs(self, owner: str) -> list[dict[str, Any]]:
        with self._condition:
            jobs = [self._public_job(job) for job in self._jobs.values() if job["owner"] == owner]
        return sorted(jobs, key=lambda item: item["createdAt"])

    def finalize_link_group(self, owner: str, group_id: str) -> None:
        with self._condition:
            for job in self._jobs.values():
                if job["owner"] == owner and job.get("linkGroupId") == group_id:
                    job["linkGroupReady"] = True
            self._condition.notify_all()

    def update_job_config(
        self,
        owner: str,
        job_id: str,
        *,
        max_attempts: int,
        min_interval_ms: int,
        max_interval_ms: int,
        first_offset_ms: int,
        interval_mode: str,
    ) -> dict[str, Any]:
        mode = self._normalize_interval_mode(interval_mode)
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["owner"] != owner:
                raise KeyError(job_id)
            if job["status"] not in {"waiting", "preparing", "retry_wait"}:
                raise ValueError("任务当前状态不可修改")
            if max_attempts <= int(job.get("attempts") or 0):
                raise ValueError("尝试次数须大于已执行次数")

            job["maxAttempts"] = max_attempts
            job["minIntervalMs"] = min_interval_ms
            job["maxIntervalMs"] = (
                max_interval_ms if mode == "random" else min_interval_ms
            )
            job["firstOffsetMs"] = first_offset_ms
            job["intervalMode"] = mode

            now = self.clock.now_ms() or int(time.time() * 1000)
            if job["status"] == "waiting":
                first_at = job["startTime"] + first_offset_ms
                job["nextAttemptAt"] = max(first_at, now) if job["prepared"] else first_at
            elif job["status"] == "retry_wait":
                job["nextAttemptAt"] = now + self._next_retry_delay_ms(job)
            job["updatedAt"] = int(time.time() * 1000)
            result = self._public_job(job)
            self._condition.notify_all()

        logger.info(
            "job config updated id=%s xh=%s attempts=%s mode=%s interval=%s-%s offset=%s",
            job_id,
            owner,
            max_attempts,
            mode,
            min_interval_ms,
            result["maxIntervalMs"],
            first_offset_ms,
        )
        return result

    def confirm_from_websocket(
        self,
        owner: str,
        clazz_id: str,
        message: str = "",
    ) -> list[dict[str, Any]]:
        """Apply one school WebSocket success to matching submitted jobs."""
        target = str(clazz_id or "")
        if not owner or not target:
            return []
        confirmed: list[dict[str, Any]] = []
        with self._condition:
            now = int(time.time() * 1000)
            for job in self._jobs.values():
                if (
                    job.get("owner") != owner
                    or str(job.get("clazzId") or "") != target
                    or job.get("status") not in ACTIVE_STATES
                    or int(job.get("attempts") or 0) < 1
                ):
                    continue
                job["confirmedAt"] = now
                job["confirmationSource"] = "websocket"
                self._selected_locked(job, message or "WebSocket 已确认选中")
                confirmed.append(self._public_job(job))
            if confirmed:
                self._condition.notify_all()
        return confirmed

    def has_active_jobs(self, owner: str) -> bool:
        with self._condition:
            return any(
                job["owner"] == owner and job["status"] in ACTIVE_STATES
                for job in self._jobs.values()
            )

    def has_any_active_jobs(self) -> bool:
        """Return whether any account has work that would be interrupted by exit."""
        with self._condition:
            return any(job["status"] in ACTIVE_STATES for job in self._jobs.values())

    def cancel_job(self, owner: str, job_id: str) -> bool:
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["owner"] != owner:
                raise KeyError(job_id)
            if job["status"] in CANCELABLE_STATES:
                self._terminal_locked(job, "cancelled", "任务已取消")
                self._condition.notify_all()
                return True
            if job["status"] == "submitting":
                job["cancel_requested"] = True
                job["message"] = "正在提交，等待校方响应"
                job["updatedAt"] = int(time.time() * 1000)
                return False
            return False

    def cancel_all(self, owner: str) -> int:
        count = 0
        with self._condition:
            for job in self._jobs.values():
                if job["owner"] != owner:
                    continue
                if job["status"] in CANCELABLE_STATES:
                    self._terminal_locked(job, "cancelled", "任务已取消")
                    count += 1
                elif job["status"] == "submitting":
                    job["cancel_requested"] = True
            self._condition.notify_all()
        return count

    def cancel_all_active(self) -> int:
        """Cancel active jobs across all in-memory owners during application shutdown."""
        count = 0
        with self._condition:
            for job in self._jobs.values():
                if job["status"] in CANCELABLE_STATES:
                    self._terminal_locked(job, "cancelled", "应用退出，任务已取消")
                    count += 1
                elif job["status"] == "submitting":
                    job["cancel_requested"] = True
            self._condition.notify_all()
        return count


    def rebind_transport(
        self,
        owner: str,
        transport: Any = None,
        auth_token: Optional[str] = None,
        *,
        channel: Optional[str] = None,
        transports: Optional[dict[str, Any]] = None,
        remove_channels: Optional[list[str]] = None,
        cancel_removed: bool = True,
    ) -> dict[str, int]:
        """Update non-terminal jobs after transport/channel changes.

        - channel + transport: rebind jobs on that channel
        - transports map: rebind each job by its channel key
        - remove_channels: cancel (or leave) jobs on removed channels
        - auth_token: refresh shared school token on remaining jobs
        """
        updated = 0
        cancelled = 0
        removed = {str(item) for item in (remove_channels or [])}
        transport_map = dict(transports or {})
        with self._condition:
            for job in list(self._jobs.values()):
                if job["owner"] != owner:
                    continue
                if job["status"] in TERMINAL_STATES:
                    continue
                job_channel = str(job.get("channel") or "direct")
                if job_channel in removed:
                    if cancel_removed:
                        if job["status"] in {"waiting", "preparing", "retry_wait"}:
                            job["status"] = "cancelled"
                            job["message"] = "链路已移除"
                            job["finishedAt"] = int(time.time() * 1000)
                            job["updatedAt"] = job["finishedAt"]
                            cancelled += 1
                        elif job["status"] == "submitting":
                            job["cancel_requested"] = True
                            job["updatedAt"] = int(time.time() * 1000)
                            cancelled += 1
                    continue
                changed = False
                if channel is not None:
                    if job_channel == str(channel) and transport is not None:
                        job["transport"] = transport
                        changed = True
                elif transport_map:
                    mapped = transport_map.get(job_channel)
                    if mapped is not None:
                        job["transport"] = mapped
                        changed = True
                elif transport is not None:
                    job["transport"] = transport
                    changed = True
                if auth_token:
                    job["auth_token"] = auth_token
                    changed = True
                if changed:
                    job["updatedAt"] = int(time.time() * 1000)
                    updated += 1
            self._condition.notify_all()
        if updated or cancelled:
            logger.info(
                "jobs rebound xh=%s updated=%s cancelled=%s token=%s",
                owner,
                updated,
                cancelled,
                bool(auth_token),
            )
        return {"updated": updated, "cancelled": cancelled}

    def clear_jobs(self, owner: str) -> dict[str, int]:
        cancelled = self.cancel_all(owner)
        removed = 0
        with self._condition:
            for job_id in list(self._jobs):
                job = self._jobs[job_id]
                if job["owner"] == owner and job["status"] in TERMINAL_STATES:
                    del self._jobs[job_id]
                    removed += 1
        return {"cancelled": cancelled, "removed": removed}

    def _terminal_locked(self, job: dict[str, Any], status: str, message: str) -> None:
        job["status"] = status
        job["message"] = message
        job["updatedAt"] = int(time.time() * 1000)
        job["auth_token"] = None
        job["secret_val"] = None
        job["selection_options"] = None
        logger.info(
            "job terminal id=%s xh=%s status=%s course=%s clazz=%s attempts=%s msg=%s",
            job.get("id"),
            job.get("owner"),
            status,
            job.get("courseName"),
            job.get("clazzId"),
            job.get("attempts"),
            message,
        )

    def _selected_locked(self, job: dict[str, Any], message: str) -> None:
        self._terminal_locked(job, "selected", message)
        group_id = job.get("alternativeGroupId")
        if not group_id:
            return
        for alternative in self._jobs.values():
            if (
                alternative["id"] == job["id"]
                or alternative["owner"] != job["owner"]
                or alternative.get("alternativeGroupId") != group_id
                or alternative["clazzId"] == job["clazzId"]
                or alternative["status"] not in ACTIVE_STATES
            ):
                continue
            self._terminal_locked(
                alternative,
                "cancelled",
                f"同组备选“{job['courseName']}”已选中",
            )

    def _dispatch(self, job: dict[str, Any], status: str, callback: Callable[[str], None]) -> None:
        job_id = job["id"]
        self._running.add(job_id)
        job["status"] = status
        job["updatedAt"] = int(time.time() * 1000)
        logger.info(
            "job dispatch id=%s xh=%s status=%s course=%s clazz=%s attempt=%s",
            job_id,
            job.get("owner"),
            status,
            job.get("courseName"),
            job.get("clazzId"),
            job.get("attempts"),
        )

        def run() -> None:
            try:
                callback(job_id)
            finally:
                with self._condition:
                    self._running.discard(job_id)
                    self._condition.notify_all()

        self._executor.submit(run)

    @staticmethod
    def _clock_sync_policy(nearest_ms: Optional[int]) -> tuple[int, float]:
        if nearest_ms is not None and nearest_ms <= CLOCK_FREEZE_WINDOW_MS:
            return 0, 1.0
        if nearest_ms is not None and nearest_ms <= 30_000:
            return 1, 3.0
        if nearest_ms is not None and nearest_ms <= 120_000:
            return 3, 10.0
        return 3, 30.0

    def _schedule_clock_sync(self, transport: Any, samples: int) -> bool:
        with self._condition:
            if self._stopping:
                return False
            if self._clock_sync_future is not None and not self._clock_sync_future.done():
                return False

            def sync() -> bool:
                token = use_transport(transport)
                try:
                    return self.clock.sync(force=True, samples=samples)
                except Exception:
                    logger.exception("background server clock sync failed")
                    return False
                finally:
                    reset_transport(token)

            self._clock_sync_future = self._clock_executor.submit(sync)
            return True

    def _run(self) -> None:
        next_sync = 0.0
        while True:
            if time.monotonic() >= next_sync:
                sample_transport = None
                nearest_ms: Optional[int] = None
                server_preview = self.clock.now_ms()
                time_preview = (
                    server_preview if server_preview is not None else int(time.time() * 1000)
                )
                with self._condition:
                    for job in self._jobs.values():
                        if job.get("transport") is not None and job["status"] in ACTIVE_STATES:
                            sample_transport = job.get("transport")
                        if job["status"] in ACTIVE_STATES:
                            first_at = int(job.get("nextAttemptAt") or job.get("startTime") or 0)
                            delta = first_at - time_preview
                            if nearest_ms is None or delta < nearest_ms:
                                nearest_ms = delta
                samples, interval = self._clock_sync_policy(nearest_ms)
                if samples:
                    self._schedule_clock_sync(sample_transport, samples)
                next_sync = time.monotonic() + interval
            with self._condition:
                if self._stopping:
                    return
                server_now = self.clock.now_ms() or int(time.time() * 1000)
                for job in list(self._jobs.values()):
                    if job["id"] in self._running:
                        continue
                    status = job["status"]
                    if status == "waiting" and not job["prepared"]:
                        first_at = int(job.get("nextAttemptAt") or job["startTime"])
                        prepare_at = min(job["startTime"], first_at) - PREPARE_LEAD_MS
                        if (
                            server_now >= prepare_at
                            and not self._alternative_waiting_for_predecessor_locked(job)
                        ):
                            self._dispatch(job, "preparing", self._prepare_job)
                    elif status == "waiting" and job["prepared"]:
                        if (
                            server_now >= job["nextAttemptAt"]
                            and not self._alternative_waiting_for_predecessor_locked(job)
                            and self._select_submission_channel_locked(job)
                        ):
                            self._dispatch(job, "submitting", self._submit_job)
                    elif (
                        status == "retry_wait"
                        and server_now >= job["nextAttemptAt"]
                        and not self._alternative_waiting_for_predecessor_locked(job)
                        and self._select_submission_channel_locked(job)
                    ):
                        self._dispatch(job, "submitting", self._submit_job)
                    elif status == "submitted" and server_now >= (job["nextConfirmAt"] or 0):
                        self._dispatch(job, "submitted", self._confirm_job)
                self._condition.wait(timeout=0.05)

    def _prepare_job(self, job_id: str) -> None:
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["status"] != "preparing":
                return
            args = (
                job["auth_token"],
                job["batchId"],
                job["clazzType"],
                job["clazzId"],
            )
        result = self._with_job_transport(job, self._course_getter, args[0], args[1], args[2], 1, 20, args[3])
        link_offset, link_uncertainty = (
            self._measure_channel_clock(job) if job.get("linkGroupId") else (None, None)
        )
        match = findClassById(result, args[3]) if result else None
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["status"] != "preparing":
                return
            if match and match.get("secretVal"):
                job["secret_val"] = match["secretVal"]
                job["warning"] = None
            else:
                job["warning"] = "未能刷新教学班参数，使用预定时参数"
            job["prepared"] = True
            job["linkClockOffsetMs"] = link_offset
            job["linkClockUncertaintyMs"] = link_uncertainty
            if job.get("linkGroupId") and link_offset is None:
                job["warning"] = (
                    f"{job['warning']}；链路校时失败" if job.get("warning") else "链路校时失败"
                )
            job["status"] = "waiting"
            job["message"] = "等待提交"
            first_at = job["startTime"] + int(job.get("firstOffsetMs") or 0)
            job["nextAttemptAt"] = max(first_at, self.clock.now_ms() or first_at)
            job["updatedAt"] = int(time.time() * 1000)

    def _submit_job(self, job_id: str) -> None:
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["status"] != "submitting":
                return
            job["attempts"] += 1
            job["message"] = f"第 {job['attempts']} 次提交"
            args = (
                job["auth_token"],
                job["batchId"],
                job["clazzType"],
                job["clazzId"],
                job["secret_val"],
            )
            selection_options = job.get("selection_options") or None
            if selection_options:
                args += (selection_options,)
        result = self._with_job_transport(job, self._submitter, *args)
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["status"] != "submitting":
                return
            message = result.get("message") or "提交失败"
            logger.info(
                "job submit result id=%s xh=%s attempt=%s submitted=%s retryable=%s auth_expired=%s code=%s msg=%s",
                job.get("id"),
                job.get("owner"),
                job.get("attempts"),
                result.get("submitted"),
                result.get("retryable"),
                result.get("auth_expired"),
                result.get("code"),
                message,
            )
            if result.get("submitted"):
                now = self.clock.now_ms() or int(time.time() * 1000)
                job["status"] = "submitted"
                job["message"] = message or "已提交校方队列"
                job["submittedAt"] = int(time.time() * 1000)
                job["nextConfirmAt"] = now
                job["confirmDeadline"] = now + 30_000
                job["secret_val"] = None
                job["selection_options"] = None
            elif job.get("cancel_requested"):
                self._terminal_locked(job, "cancelled", "任务已取消")
            elif result.get("code") == 301:
                self._terminal_locked(job, "needs_confirmation", message)
            elif result.get("auth_expired"):
                self._terminal_locked(job, "auth_expired", message)
            elif result.get("retryable") and job["attempts"] < job["maxAttempts"]:
                delay = self._next_retry_delay_ms(job)
                job["status"] = "retry_wait"
                job["message"] = f"{message} · 下次间隔 {delay} ms"
                job["nextAttemptAt"] = (self.clock.now_ms() or int(time.time() * 1000)) + delay
                job["updatedAt"] = int(time.time() * 1000)
            else:
                self._terminal_locked(job, "failed", message)

    def _confirm_job(self, job_id: str) -> None:
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["status"] != "submitted":
                return
            token, batch_id, clazz_id = job["auth_token"], job["batchId"], job["clazzId"]
        result = self._with_job_transport(job, self._selected_getter, token, batch_id)
        with self._condition:
            job = self._jobs.get(job_id)
            if not job or job["status"] != "submitted":
                return
            if result.get("success") and findClassById(result.get("data"), clazz_id):
                job["confirmedAt"] = int(time.time() * 1000)
                job["confirmationSource"] = "polling"
                logger.info(
                    "job confirmed id=%s xh=%s clazz=%s",
                    job.get("id"),
                    job.get("owner"),
                    clazz_id,
                )
                self._selected_locked(job, "已确认选中")
                return
            server_now = self.clock.now_ms() or int(time.time() * 1000)
            if result.get("auth_expired"):
                self._terminal_locked(job, "unconfirmed", "登录已失效，无法确认最终结果")
            elif server_now >= (job["confirmDeadline"] or 0):
                self._terminal_locked(job, "unconfirmed", "校方已接收，最终结果待确认")
            else:
                job["nextConfirmAt"] = server_now + 1000
                job["message"] = "已提交，等待校方最终结果"
                job["updatedAt"] = int(time.time() * 1000)

    def shutdown(self, wait: bool = True) -> None:
        with self._condition:
            self._stopping = True
            self._condition.notify_all()
        if self._thread and wait:
            self._thread.join(timeout=2)
        self._clock_executor.shutdown(wait=wait, cancel_futures=True)
        self._executor.shutdown(wait=wait, cancel_futures=True)
