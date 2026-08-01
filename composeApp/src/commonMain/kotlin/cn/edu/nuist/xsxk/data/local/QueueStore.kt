package cn.edu.nuist.xsxk.data.local

import app.cash.sqldelight.db.SqlDriver
import cn.edu.nuist.xsxk.domain.model.QueueJobSnapshot
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

data class QueueLoadResult(
    val snapshots: List<QueueJobSnapshot>,
    val unreadableCount: Int = 0,
)

class QueueStore(
    driver: SqlDriver,
    private val protector: PlatformSecretProtector,
    private val json: Json = Json { ignoreUnknownKeys = true },
) {
    private val database = AppDatabase(driver)

    fun load(owner: String): QueueLoadResult {
        var unreadableCount = 0
        val snapshots = database.queueSnapshotQueries.selectByOwner(owner).executeAsList().mapNotNull { payload ->
            runCatching {
                json.decodeFromString<QueueJobSnapshot>(protector.open(payload))
            }.getOrElse {
                unreadableCount += 1
                null
            }
        }
        return QueueLoadResult(snapshots, unreadableCount)
    }

    fun replaceAll(owner: String, snapshots: List<QueueJobSnapshot>) {
        database.transaction {
            database.queueSnapshotQueries.deleteByOwner(owner)
            snapshots.forEach { snapshot ->
                database.queueSnapshotQueries.upsert(
                    id = snapshot.public.id,
                    owner = owner,
                    payload = protector.seal(json.encodeToString(snapshot)),
                    updated_at = snapshot.public.updatedAt,
                )
            }
        }
    }
}

expect class PlatformSecretProtector() {
    fun seal(plaintext: String): String
    fun open(ciphertext: String): String
}

expect fun createDatabaseDriver(): SqlDriver

fun createDefaultQueueStore(): QueueStore = QueueStore(
    driver = createDatabaseDriver(),
    protector = PlatformSecretProtector(),
)
