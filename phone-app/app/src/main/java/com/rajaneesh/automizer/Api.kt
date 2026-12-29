package com.rajaneesh.automizer

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

class ApiError(message: String, val status: Int = 0) : Exception(message)

class Frame(val bitmap: Bitmap, val tag: String, val cursorX: Float, val cursorY: Float)

/** Talks to phone-app/server.py. The PC's self-signed certificate is remembered on first use and required after. */
object Api {
    @SuppressLint("CustomX509TrustManager")
    private val trust = object : X509TrustManager {
        override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
            throw CertificateException()
        }

        override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
            val print = java.util.Arrays.toString(MessageDigest.getInstance("SHA-256").digest(chain[0].encoded))
            val pinned = Store.pin
            if (pinned == null) Store.pin = print
            else if (pinned != print) throw CertificateException("certificate changed")
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
    }
    private val sockets by lazy { SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), null) }.socketFactory }

    @SuppressLint("BadHostnameVerifier")
    private val anyName = HostnameVerifier { _, _ -> true }     // safe only because the exact certificate is pinned

    private fun open(path: String): HttpsURLConnection =
        (URL("https://${Store.host}$path").openConnection() as HttpsURLConnection).apply {
            sslSocketFactory = sockets
            hostnameVerifier = anyName
            connectTimeout = 4000
            readTimeout = 20000
            setRequestProperty("X-Code", Store.code)
        }

    suspend fun get(path: String): JSONObject = request(path, null)

    suspend fun post(path: String, vararg fields: Pair<String, Any>): JSONObject {
        val body = JSONObject()
        fields.forEach { (key, value) -> body.put(key, if (value is Collection<*>) JSONArray(value) else value) }
        return request(path, body)
    }

    private suspend fun request(path: String, body: JSONObject?): JSONObject = withContext(Dispatchers.IO) {
        try {
            val connection = open(path)
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
                connection.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val status = connection.responseCode
            val text = (if (status < 400) connection.inputStream else connection.errorStream)
                ?.use { it.readBytes().decodeToString() }.orEmpty()
            if (status == 403) throw ApiError("Wrong pairing code.", 403)
            val json = if (text.isBlank()) JSONObject() else JSONObject(text)
            if (status >= 400) throw ApiError(json.optString("error", "The PC answered $status."), status)
            json
        } catch (e: ApiError) {
            throw e
        } catch (e: Exception) {
            throw ApiError(explain(e))
        }
    }

    /** The PC screen as a picture, or null when it has not changed since `tag`. */
    suspend fun shot(width: Int, tag: String?): Frame? = withContext(Dispatchers.IO) {
        try {
            val connection = open("/api/shot?w=$width&q=60")
            if (tag != null) connection.setRequestProperty("If-None-Match", tag)
            when (val status = connection.responseCode) {
                304 -> null
                200 -> {
                    val bytes = connection.inputStream.use { it.readBytes() }
                    val cursor = connection.getHeaderField("X-Cursor")?.split(",")?.mapNotNull { it.toFloatOrNull() }
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.let {
                        Frame(it, connection.getHeaderField("ETag").orEmpty(),
                            cursor?.getOrNull(0) ?: -1f, cursor?.getOrNull(1) ?: -1f)
                    }
                }
                else -> throw ApiError(if (status == 403) "Wrong pairing code." else "The PC answered $status.", status)
            }
        } catch (e: ApiError) {
            throw e
        } catch (e: Exception) {
            throw ApiError(explain(e))
        }
    }

    /** A chat image stored on the PC; the normal pairing header and pinned certificate still apply. */
    suspend fun attachment(name: String): Bitmap? = withContext(Dispatchers.IO) {
        try {
            val connection = open("/api/attachment?name=${Uri.encode(name)}")
            val status = connection.responseCode
            if (status >= 400) throw ApiError("The PC could not load that image ($status).", status)
            val bytes = connection.inputStream.use { it.readBytes() }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        } catch (e: ApiError) {
            throw e
        } catch (e: Exception) {
            throw ApiError(explain(e))
        }
    }

    private fun explain(e: Exception): String = when {
        generateSequence<Throwable>(e) { it.cause }.any { it is CertificateException } ->
            "This PC's certificate changed. If you trust it, pair again."
        e is IOException -> "Can't reach the PC. It must be on, on the same Wi-Fi, with the phone server running."
        else -> e.message ?: e.javaClass.simpleName
    }
}
