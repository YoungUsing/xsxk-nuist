package cn.edu.nuist.xsxk.platform

expect object PlatformCrypto {
    fun aesEcbPkcs7Base64(plaintext: String, key: String): String
    fun aesCbcPkcs7Base64(plaintext: String, key: String, iv: String): String
}
