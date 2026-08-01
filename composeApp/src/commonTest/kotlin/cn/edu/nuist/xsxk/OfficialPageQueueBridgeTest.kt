package cn.edu.nuist.xsxk

import cn.edu.nuist.xsxk.official.OfficialPageQueueBridge
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

class OfficialPageQueueBridgeTest {
    @Test
    fun acceptsWhitelistedCourseFields() {
        val request = OfficialPageQueueBridge.decode(
            """{"clazzId":"class_1","secretVal":"REDACTED_SECRET","courseName":"Course","unknown":"ignored"}""",
        )

        requireNotNull(request)
        assertEquals("class_1", request.clazzId)
        assertEquals("Course", OfficialPageQueueBridge.asCourse(request).courseName)
    }

    @Test
    fun rejectsMalformedAndUnsafePayloads() {
        assertNull(OfficialPageQueueBridge.decode("{not json}"))
        assertNull(OfficialPageQueueBridge.decode("""{"clazzId":"invalid id","secretVal":"REDACTED_SECRET"}"""))
        assertNull(OfficialPageQueueBridge.decode("""{"clazzId":"class-1","secretVal":""}"""))
        assertNull(OfficialPageQueueBridge.decode("""{"clazzId":"class-1","secretVal":"REDACTED_SECRET","courseName":"line\nbreak"}"""))
    }
}
