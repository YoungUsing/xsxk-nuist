package cn.edu.nuist.xsxk.data.local

import app.cash.sqldelight.db.QueryResult
import app.cash.sqldelight.db.SqlDriver
import app.cash.sqldelight.driver.jdbc.sqlite.JdbcSqliteDriver
import com.sun.jna.platform.win32.Crypt32Util
import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.nio.file.Path
import java.util.Base64

actual class PlatformSecretProtector : SecretProtector {
    actual override fun seal(plaintext: String): String = Base64.getEncoder().encodeToString(
        Crypt32Util.cryptProtectData(plaintext.toByteArray(StandardCharsets.UTF_8)),
    )

    actual override fun open(ciphertext: String): String = String(
        Crypt32Util.cryptUnprotectData(Base64.getDecoder().decode(ciphertext)),
        StandardCharsets.UTF_8,
    )
}

actual fun createDatabaseDriver(): SqlDriver {
    val directory = Path.of(System.getProperty("user.home"), ".xsxk-nuist")
    Files.createDirectories(directory)
    val databasePath = directory.resolve("queue.db")
    val newDatabase = Files.notExists(databasePath)
    val driver = JdbcSqliteDriver("jdbc:sqlite:$databasePath")
    initializeDesktopDatabase(driver, newDatabase)
    return driver
}

internal fun initializeDesktopDatabase(driver: SqlDriver, newDatabase: Boolean) {
    val targetVersion = AppDatabase.Schema.version
    if (newDatabase) {
        AppDatabase.Schema.create(driver).value
    } else {
        val recordedVersion = driver.executeQuery(
            identifier = null,
            sql = "PRAGMA user_version",
            mapper = { cursor ->
                val version = if (cursor.next().value) cursor.getLong(0) ?: 0L else 0L
                QueryResult.Value(version)
            },
            parameters = 0,
        ).value
        val currentVersion = recordedVersion.takeIf { it > 0L } ?: 1L
        check(currentVersion <= targetVersion) {
            "数据库版本 $currentVersion 高于当前程序支持的版本 $targetVersion"
        }
        if (currentVersion < targetVersion) {
            AppDatabase.Schema.migrate(driver, currentVersion, targetVersion).value
        }
    }
    driver.execute(null, "PRAGMA user_version = $targetVersion", 0).value
}
