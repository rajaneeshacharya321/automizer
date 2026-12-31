package com.rajaneesh.automizer

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Stores the per-device remote-control key encrypted by a non-exportable Android Keystore key. */
object RemoteControlCredentials {
    class Credentials internal constructor(val deviceId: String, val secret: ByteArray)

    private const val PREFS = "remote-control"
    private const val KEY_ALIAS = "automizer.remote-control.aes"
    private const val TRANSFORMATION = "AES/GCM/NoPadding"

    private fun preferences(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun encryptionKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keyStore.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    /** The server sends a 32-byte secret as hex once, during explicit owner enrollment. */
    fun save(context: Context, deviceId: String, secretHex: String) {
        require(deviceId.matches(Regex("[a-f0-9-]{16,64}"))) { "Invalid remote-control device ID." }
        require(secretHex.matches(Regex("[a-f0-9]{64}"))) { "Invalid 256-bit remote-control secret." }
        val secret = ByteArray(32) { index ->
            secretHex.substring(index * 2, index * 2 + 2).toInt(16).toByte()
        }
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, encryptionKey())
        val encrypted = cipher.doFinal(secret)
        val saved = preferences(context).edit()
            .putString("device_id", deviceId)
            .putString("secret_iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString("secret_data", Base64.encodeToString(encrypted, Base64.NO_WRAP))
            .commit()
        secret.fill(0)
        check(saved) { "Could not save remote-control credentials." }
    }

    fun load(context: Context): Credentials? {
        val prefs = preferences(context)
        val deviceId = prefs.getString("device_id", null) ?: return null
        val ivText = prefs.getString("secret_iv", null) ?: return null
        val dataText = prefs.getString("secret_data", null) ?: return null
        return try {
            if (!deviceId.matches(Regex("[a-f0-9-]{16,64}"))) return null
            val iv = Base64.decode(ivText, Base64.NO_WRAP)
            val encrypted = Base64.decode(dataText, Base64.NO_WRAP)
            if (iv.size != 12 || encrypted.size != 48) return null
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, encryptionKey(), GCMParameterSpec(128, iv))
            val secret = cipher.doFinal(encrypted)
            if (secret.size != 32) {
                secret.fill(0)
                null
            } else {
                Credentials(deviceId, secret)
            }
        } catch (_: Exception) {
            null
        }
    }

    fun sessionId(context: Context): String? =
        preferences(context).getString("session_id", null)

    fun saveSessionId(context: Context, sessionId: String) {
        require(sessionId.matches(Regex("[a-f0-9]{32}"))) { "Invalid remote-control session ID." }
        check(preferences(context).edit().putString("session_id", sessionId).commit()) {
            "Could not save remote-control session state."
        }
    }

    fun clearSessionId(context: Context) {
        preferences(context).edit().remove("session_id").commit()
    }

    fun clear(context: Context) {
        preferences(context).edit().clear().commit()
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (keyStore.containsAlias(KEY_ALIAS)) keyStore.deleteEntry(KEY_ALIAS)
    }
}
