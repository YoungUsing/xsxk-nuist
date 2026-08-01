package cn.edu.nuist.xsxk.data.local

import app.cash.sqldelight.db.QueryResult
import app.cash.sqldelight.db.SqlDriver
import app.cash.sqldelight.driver.jdbc.sqlite.JdbcSqliteDriver
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.QueueJob
import cn.edu.nuist.xsxk.domain.model.QueueJobSnapshot
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotEquals

class QueueStoreDesktopTest {
    @Test
    fun dpapiProtectedSnapshotsRoundTripThroughSqlDelight() {
        val driver = JdbcSqliteDriver(JdbcSqliteDriver.IN_MEMORY)
        AppDatabase.Schema.create(driver)
        val protector = PlatformSecretProtector()
        val store = QueueStore(driver, protector)
        val snapshot = QueueJobSnapshot(
            public = QueueJob(
                id = "job-1",
                owner = "20240001",
                batchId = "202401",
                batchBeginTime = "2099-01-01 00:00:00",
                clazzType = "XGKC",
                clazzId = "clazz-001",
                courseName = "测试课程A",
                channel = ChannelKind.DIRECT,
                updatedAt = 1234,
            ),
            secretVal = "REDACTED_SECRET",
            startTimeMs = 2_000_000,
        )

        val protected = protector.seal("REDACTED_SECRET")
        assertNotEquals("REDACTED_SECRET", protected)
        assertEquals("REDACTED_SECRET", protector.open(protected))

        store.replaceAll(snapshot.public.owner, listOf(snapshot))
        assertEquals(listOf(snapshot), store.load(snapshot.public.owner).snapshots)
        driver.close()
    }

    @Test
    fun deletesOnlyUnreadableOrUnsupportedSnapshots() {
        val driver = JdbcSqliteDriver(JdbcSqliteDriver.IN_MEMORY)
        AppDatabase.Schema.create(driver)
        val store = QueueStore(driver, IdentitySecretProtector)
        val snapshot = QueueJobSnapshot(
            public = QueueJob(
                id = "job-readable",
                owner = "REDACTED_STUDENT",
                batchId = "REDACTED_BATCH",
                batchBeginTime = "2099-01-01 00:00:00",
                clazzType = "XGKC",
                clazzId = "REDACTED_CLASS",
                courseName = "测试课程",
                updatedAt = 1234,
            ),
        )
        store.replaceAll("REDACTED_STUDENT", listOf(snapshot))
        driver.execute(
            identifier = null,
            sql = """
                INSERT INTO queueSnapshot(id, owner, payload, updated_at, format_version)
                VALUES (?, ?, ?, ?, ?)
            """.trimIndent(),
            parameters = 5,
        ) {
            bindString(0, "job-corrupt")
            bindString(1, "REDACTED_STUDENT")
            bindString(2, "not-json")
            bindLong(3, 1235)
            bindLong(4, 1)
        }
        driver.execute(
            identifier = null,
            sql = """
                INSERT INTO queueSnapshot(id, owner, payload, updated_at, format_version)
                SELECT 'job-unsupported', owner, payload, updated_at + 2, 2
                FROM queueSnapshot
                WHERE id = 'job-readable'
            """.trimIndent(),
            parameters = 0,
        )

        val before = store.load("REDACTED_STUDENT")
        assertEquals(listOf(snapshot), before.snapshots)
        assertEquals(2, before.unreadableCount)
        assertEquals(2, store.deleteUnreadable("REDACTED_STUDENT"))
        assertEquals(QueueLoadResult(listOf(snapshot)), store.load("REDACTED_STUDENT"))
        driver.close()
    }

    @Test
    fun migratesExistingDesktopDatabaseFromVersionOne() {
        val driver = JdbcSqliteDriver(JdbcSqliteDriver.IN_MEMORY)
        driver.execute(
            identifier = null,
            sql = """
                CREATE TABLE queueSnapshot (
                    id TEXT NOT NULL PRIMARY KEY,
                    owner TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                )
            """.trimIndent(),
            parameters = 0,
        )
        driver.execute(
            identifier = null,
            sql = """
                INSERT INTO queueSnapshot(id, owner, payload, updated_at)
                VALUES ('legacy', 'REDACTED_STUDENT', 'payload', 1)
            """.trimIndent(),
            parameters = 0,
        )

        initializeDesktopDatabase(driver, newDatabase = false)

        assertEquals(2L, driver.singleLong("PRAGMA user_version"))
        assertEquals(1L, driver.singleLong("SELECT format_version FROM queueSnapshot WHERE id = 'legacy'"))
        driver.close()
    }

    @Test
    fun rejectsNewerDesktopDatabaseWithoutDowngradingIt() {
        val driver = JdbcSqliteDriver(JdbcSqliteDriver.IN_MEMORY)
        AppDatabase.Schema.create(driver)
        driver.execute(null, "PRAGMA user_version = 3", 0)

        val error = assertFailsWith<IllegalStateException> {
            initializeDesktopDatabase(driver, newDatabase = false)
        }

        assertEquals("数据库版本 3 高于当前程序支持的版本 2", error.message)
        assertEquals(3L, driver.singleLong("PRAGMA user_version"))
        driver.close()
    }

    private object IdentitySecretProtector : SecretProtector {
        override fun seal(plaintext: String): String = plaintext
        override fun open(ciphertext: String): String = ciphertext
    }

    private fun SqlDriver.singleLong(sql: String): Long = executeQuery(
        identifier = null,
        sql = sql,
        mapper = { cursor ->
            check(cursor.next().value)
            QueryResult.Value(cursor.getLong(0)!!)
        },
        parameters = 0,
    ).value
}
