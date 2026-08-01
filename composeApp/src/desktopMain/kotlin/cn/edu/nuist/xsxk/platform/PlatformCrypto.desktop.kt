package cn.edu.nuist.xsxk.platform

import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.IvParameterSpec
import javax.crypto.spec.SecretKeySpec

actual object PlatformCrypto {
    actual fun aesEcbPkcs7Base64(plaintext: String, key: String): String = encrypt(
        transformation = "AES/ECB/PKCS5Padding",
        plaintext = plaintext,
        key = key,
    )

    actual fun aesCbcPkcs7Base64(
        plaintext: String,
        key: String,
        iv: String,
    ): String = encrypt(
        transformation = "AES/CBC/PKCS5Padding",
        plaintext = plaintext,
        key = key,
        iv = iv,
    )

    private fun encrypt(
        transformation: String,
        plaintext: String,
        key: String,
        iv: String? = null,
    ): String {
        val keyBytes = key.encodeToByteArray()
        require(keyBytes.size in setOf(16, 24, 32)) { "AES 密钥长度无效" }
        val cipher = Cipher.getInstance(transformation)
        val secretKey = SecretKeySpec(keyBytes, "AES")
        if (iv == null) {
            cipher.init(Cipher.ENCRYPT_MODE, secretKey)
        } else {
            cipher.init(Cipher.ENCRYPT_MODE, secretKey, IvParameterSpec(iv.encodeToByteArray()))
        }
        return Base64.getEncoder().encodeToString(cipher.doFinal(plaintext.encodeToByteArray()))
    }
}
