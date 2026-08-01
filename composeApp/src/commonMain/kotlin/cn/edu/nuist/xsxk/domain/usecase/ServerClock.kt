package cn.edu.nuist.xsxk.domain.usecase

import kotlin.time.TimeSource
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.datetime.Clock

data class ClockEstimate(
    val offsetMs: Double,
    val uncertaintyMs: Int,
    val onlineCount: Int?,
    val sampledAtMonotonicMs: Long,
)

data class ClockSnapshot(
    val success: Boolean,
    val serverTimeMs: Long?,
    val onlineCount: Int?,
    val uncertaintyMs: Int?,
)

class ServerClock(
    private val timeGetter: suspend () -> Pair<Long?, Int?>,
    private val wallNowMs: () -> Long = { Clock.System.now().toEpochMilliseconds() },
    private val monotonicNowMs: () -> Long = monotonicClock(),
    private val defaultSamples: Int = 3,
    private val sampleDelayMs: Long = 20,
) {
    private val syncMutex = Mutex()
    private val mutableEstimate = MutableStateFlow<ClockEstimate?>(null)

    val estimate: StateFlow<ClockEstimate?> = mutableEstimate.asStateFlow()

    suspend fun sync(force: Boolean = false, samples: Int = defaultSamples): Boolean {
        if (!force && isFresh(maxAgeMs = 30_000)) return true
        if (!syncMutex.tryLock()) return ready()
        return try {
            val count = samples.coerceAtLeast(1)
            var best: ClockEstimate? = null
            repeat(count) { index ->
                val started = wallNowMs()
                val (serverTime, onlineCount) = runCatching { timeGetter() }.getOrDefault(null to null)
                val finished = wallNowMs()
                if (serverTime != null) {
                    val roundTrip = (finished - started).coerceAtLeast(0)
                    val sample = ClockEstimate(
                        offsetMs = serverTime - ((started + finished) / 2.0),
                        uncertaintyMs = (roundTrip / 2).toInt(),
                        onlineCount = onlineCount,
                        sampledAtMonotonicMs = monotonicNowMs(),
                    )
                    if (best == null || sample.uncertaintyMs < best!!.uncertaintyMs) {
                        best = sample
                    }
                }
                if (index + 1 < count && sampleDelayMs > 0) delay(sampleDelayMs)
            }
            if (best == null) {
                ready()
            } else {
                mutableEstimate.value = best
                true
            }
        } finally {
            syncMutex.unlock()
        }
    }

    fun ready(): Boolean = isFresh(maxAgeMs = 120_000)

    fun nowMs(): Long? {
        val current = mutableEstimate.value ?: return null
        if (!ready()) return null
        return (wallNowMs() + current.offsetMs).toLong()
    }

    suspend fun snapshot(force: Boolean = false, samples: Int = defaultSamples): ClockSnapshot {
        val success = sync(force = force, samples = samples)
        val current = mutableEstimate.value
        val serverTime = nowMs()
        return ClockSnapshot(
            success = success && serverTime != null,
            serverTimeMs = serverTime,
            onlineCount = current?.onlineCount,
            uncertaintyMs = current?.uncertaintyMs,
        )
    }

    private fun isFresh(maxAgeMs: Long): Boolean {
        val current = mutableEstimate.value ?: return false
        return monotonicNowMs() - current.sampledAtMonotonicMs <= maxAgeMs
    }

    private companion object {
        fun monotonicClock(): () -> Long {
            val origin = TimeSource.Monotonic.markNow()
            return { origin.elapsedNow().inWholeMilliseconds }
        }
    }
}
