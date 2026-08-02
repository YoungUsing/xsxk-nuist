package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.official.OfficialPageQueueBridge
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class OfficialPageQueueBridgeTest {
    @Test
    fun acceptsWhitelistedCourseFields() {
        val request = OfficialPageQueueBridge.decode(
            """{"batchId":"202401","clazzType":"XGKC","clazzId":"class_1","secretVal":"REDACTED_SECRET","courseName":"Course","unknown":"ignored"}""",
        )

        requireNotNull(request)
        assertEquals("202401", request.batchId)
        assertEquals("XGKC", request.clazzType)
        assertEquals("class_1", request.clazzId)
        assertEquals("Course", OfficialPageQueueBridge.asCourse(request).courseName)
        assertTrue(OfficialPageQueueBridge.matchesContext(request, "202401", "XGKC"))
        assertFalse(OfficialPageQueueBridge.matchesContext(request, "202402", "XGKC"))
        assertFalse(OfficialPageQueueBridge.matchesContext(request, "202401", "TJKC"))
    }

    @Test
    fun rejectsMalformedAndUnsafePayloads() {
        assertNull(OfficialPageQueueBridge.decode("{not json}"))
        assertNull(OfficialPageQueueBridge.decode("""{"clazzId":"class-1","secretVal":"REDACTED_SECRET"}"""))
        assertNull(OfficialPageQueueBridge.decode("""{"batchId":"202401","clazzType":"XGKC","clazzId":"invalid id","secretVal":"REDACTED_SECRET"}"""))
        assertNull(OfficialPageQueueBridge.decode("""{"batchId":"202401","clazzType":"UNSUPPORTED","clazzId":"class-1","secretVal":"REDACTED_SECRET"}"""))
        assertNull(OfficialPageQueueBridge.decode("""{"batchId":"202401","clazzType":"XGKC","clazzId":"class-1","secretVal":""}"""))
        assertNull(OfficialPageQueueBridge.decode("""{"batchId":"202401","clazzType":"XGKC","clazzId":"class-1","secretVal":"REDACTED_SECRET","courseName":"line\nbreak"}"""))
    }
}
