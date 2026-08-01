package cn.edu.nuist.xsxk.data.local

import app.cash.sqldelight.db.SqlDriver
import app.cash.sqldelight.driver.jdbc.sqlite.JdbcSqliteDriver
import com.sun.jna.platform.win32.Crypt32Util
import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.nio.file.Path
import java.util.Base64

actual class PlatformSecretProtector {
    actual fun seal(plaintext: String): String = Base64.getEncoder().encodeToString(
        Crypt32Util.cryptProtectData(plaintext.toByteArray(StandardCharsets.UTF_8)),
    )

    actual fun open(ciphertext: String): String = String(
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
    if (newDatabase) AppDatabase.Schema.create(driver)
    return driver
}
