package cn.edu.nuist.xsxk.data.local

import app.cash.sqldelight.driver.jdbc.sqlite.JdbcSqliteDriver
import cn.edu.nuist.xsxk.domain.model.ChannelKind
import cn.edu.nuist.xsxk.domain.model.QueueJob
import cn.edu.nuist.xsxk.domain.model.QueueJobSnapshot
import kotlin.test.Test
import kotlin.test.assertEquals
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
}
