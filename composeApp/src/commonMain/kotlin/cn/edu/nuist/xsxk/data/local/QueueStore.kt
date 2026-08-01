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
    private val protector: SecretProtector,
    private val json: Json = Json { ignoreUnknownKeys = true },
) {
    private val database = AppDatabase(driver)

    fun load(owner: String): QueueLoadResult {
        var unreadableCount = 0
        val snapshots = database.queueSnapshotQueries.selectByOwner(owner).executeAsList().mapNotNull { record ->
            val snapshot = record.takeIf { it.format_version == SNAPSHOT_FORMAT_VERSION }?.let {
                runCatching {
                    json.decodeFromString<QueueJobSnapshot>(protector.open(it.payload))
                }.getOrNull()
            }
            if (snapshot == null) {
                unreadableCount += 1
            }
            snapshot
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
                    format_version = SNAPSHOT_FORMAT_VERSION,
                )
            }
        }
    }

    fun deleteUnreadable(owner: String): Int {
        val unreadableIds = database.queueSnapshotQueries.selectRecordsByOwner(owner)
            .executeAsList()
            .mapNotNull { record ->
                val readable = record.format_version == SNAPSHOT_FORMAT_VERSION && runCatching {
                    json.decodeFromString<QueueJobSnapshot>(protector.open(record.payload))
                }.isSuccess
                record.id.takeUnless { readable }
            }
        database.transaction {
            unreadableIds.forEach(database.queueSnapshotQueries::deleteById)
        }
        return unreadableIds.size
    }

    private companion object {
        const val SNAPSHOT_FORMAT_VERSION = 1L
    }
}

interface SecretProtector {
    fun seal(plaintext: String): String
    fun open(ciphertext: String): String
}

expect class PlatformSecretProtector() : SecretProtector {
    override fun seal(plaintext: String): String
    override fun open(ciphertext: String): String
}

expect fun createDatabaseDriver(): SqlDriver

fun createDefaultQueueStore(): QueueStore = QueueStore(
    driver = createDatabaseDriver(),
    protector = PlatformSecretProtector(),
)
