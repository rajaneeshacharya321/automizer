package com.rajaneesh.automizer

import android.content.Context
import android.net.Uri
import android.os.Build
import android.provider.DocumentsContract
import android.database.Cursor
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.Mac
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

private const val NETWORK_PREFS = "automizer_node_network"
private const val KEY_SERVER_URL = "server_url"
private const val KEY_NODE_ID = "node_id"
private const val KEY_SECRET_ENCRYPTED = "node_secret_encrypted"
private const val KEY_TIER = "server_tier"
private const val NODE_KEY_ALIAS = "automizer-node-network-key"

data class NodeNetworkStatus(val enrolled: Boolean, val serverUrl: String, val deviceId: String, val lastStatus: String)

object NodeNetwork {
    private fun prefs(context: Context) = context.getSharedPreferences(NETWORK_PREFS, Context.MODE_PRIVATE)

    fun serverUrl(context: Context): String = prefs(context).getString(KEY_SERVER_URL, "").orEmpty()
    fun deviceId(context: Context): String = prefs(context).getString(KEY_NODE_ID, "").orEmpty()
    fun isEnrolled(context: Context): Boolean = deviceId(context).startsWith("node-") && readSecret(context) != null

    /** Explicit local credential reset; the server-side identity remains until its owner revokes it. */
    fun forgetEnrollment(context: Context) {
        prefs(context).edit()
            .remove(KEY_SERVER_URL)
            .remove(KEY_NODE_ID)
            .remove(KEY_SECRET_ENCRYPTED)
            .remove(KEY_TIER)
            .remove("last_status")
            .remove("last_scan_at")
            .apply()
        runCatching {
            KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(NODE_KEY_ALIAS)
        }
    }

    fun status(context: Context): NodeNetworkStatus = NodeNetworkStatus(
        isEnrolled(context), serverUrl(context), deviceId(context),
        prefs(context).getString("last_status", "Not connected").orEmpty()
    )

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(NODE_KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                NODE_KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return generator.generateKey()
    }

    private fun encryptSecret(raw: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val encrypted = cipher.doFinal(raw.toByteArray(Charsets.UTF_8))
        return Base64.encodeToString(cipher.iv + encrypted, Base64.NO_WRAP)
    }

    private fun readSecret(context: Context): String? = runCatching {
        val stored = prefs(context).getString(KEY_SECRET_ENCRYPTED, null) ?: return null
        val bytes = Base64.decode(stored, Base64.NO_WRAP)
        require(bytes.size > 12)
        val iv = bytes.copyOfRange(0, 12)
        val encrypted = bytes.copyOfRange(12, bytes.size)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, iv))
        cipher.doFinal(encrypted).decodeToString()
    }.getOrNull()

    private fun normalizeServerUrl(value: String): String {
        val parsed = URL(value.trim().trimEnd('/'))
        require(parsed.protocol == "https" ||
            (parsed.protocol == "http" && parsed.host in setOf("127.0.0.1", "localhost", "::1"))) {
            "Use HTTPS for a Network Server outside this phone's localhost."
        }
        require(parsed.userInfo == null && parsed.query == null && parsed.ref == null)
        return parsed.toString().trimEnd('/')
    }

    suspend fun enroll(context: Context, serverUrl: String, enrollmentCode: String, displayName: String): JSONObject =
        withContext(Dispatchers.IO) {
            val base = normalizeServerUrl(serverUrl)
            require(enrollmentCode.isNotBlank()) { "Enter the Network Server enrollment code." }
            val connection = URL("$base/api/enroll").openConnection() as HttpURLConnection
            try {
                connection.requestMethod = "POST"
                connection.connectTimeout = 12_000
                connection.readTimeout = 20_000
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
                val body = JSONObject()
                    .put("enrollment_code", enrollmentCode.trim())
                    .put("display_name", displayName.take(80))
                    .put("platform", "android")
                connection.outputStream.use { it.write(body.toString().toByteArray()) }
                val status = connection.responseCode
                val text = (if (status < 400) connection.inputStream else connection.errorStream)
                    ?.use { it.readBytes().decodeToString() }.orEmpty()
                val result = if (text.isBlank()) JSONObject() else JSONObject(text)
                if (status >= 400) error(result.optString("error", "Network Server replied $status."))
                val id = result.getString("device_id")
                val secret = result.getString("device_secret")
                require(id.startsWith("node-") && result.optInt("tier", -1) == 0) {
                    "Server did not issue a bottom-tier Node identity."
                }
                val sealedSecret = encryptSecret(secret)
                prefs(context).edit()
                    .putString(KEY_SERVER_URL, base)
                    .putString(KEY_NODE_ID, id)
                    .putString(KEY_SECRET_ENCRYPTED, sealedSecret)
                    .putInt(KEY_TIER, 0)
                    .putString("last_status", "Enrolled · awaiting first check-in")
                    .apply()
                result
            } finally {
                connection.disconnect()
            }
        }

    suspend fun heartbeat(context: Context): JSONObject = signedRequest(
        context, "POST", "/api/node/heartbeat",
        JSONObject().put("status", "online").put("app_version", BuildConfig.VERSION_NAME)
    )

    suspend fun sync(context: Context, forceScan: Boolean = false) = withContext(Dispatchers.IO) {
        if (!isEnrolled(context) || !NodeSetupStore.isComplete(context)) return@withContext
        try {
            heartbeat(context)
            val commands = signedRequest(context, "GET", "/api/node/commands", JSONObject())
                .optJSONArray("commands") ?: JSONArray()
            val networkPrefs = prefs(context)
            var shouldScan = forceScan ||
                System.currentTimeMillis() - networkPrefs.getLong("last_scan_at", 0L) >= 24L * 60L * 60L * 1000L
            val commandResults = mutableListOf<Pair<String, JSONObject>>()
            for (index in 0 until commands.length()) {
                val command = commands.optJSONObject(index) ?: continue
                val id = command.optString("command_id")
                val action = command.optString("action")
                val result = when (action) {
                    "storage.scan" -> {
                        shouldScan = true
                        JSONObject().put("ok", true).put("message", "Storage scan scheduled.")
                    }
                    "storage.transfer.prepare" -> {
                        uploadTransfer(context, command.optJSONObject("args") ?: JSONObject())
                        JSONObject().put("ok", true).put("message", "File transfer completed.")
                    }
                    "device.bridge.status" -> {
                        require((command.optJSONObject("args") ?: JSONObject()).length() == 0) {
                            "Bridge status accepts no arguments."
                        }
                        val bridge = NodeShizuku.inspect(context)
                        JSONObject()
                            .put("ok", true)
                            .put("readiness", bridge.readiness.name.lowercase())
                            .put("uid", bridge.uid ?: JSONObject.NULL)
                            .put("label", bridge.label)
                            .put("detail", bridge.detail)
                            .put("checked_at", System.currentTimeMillis())
                    }
                    "device.screen.lock" -> {
                        require((command.optJSONObject("args") ?: JSONObject()).length() == 0) {
                            "Screen lock accepts no arguments."
                        }
                        NodeDeviceActions.lockNow(context)
                    }
                    "device.reboot" -> {
                        require((command.optJSONObject("args") ?: JSONObject()).length() == 0) {
                            "Device reboot accepts no arguments."
                        }
                        NodeDeviceActions.rebootNow(context)
                    }
                    "device.screen.blackout" -> {
                        val args = command.optJSONObject("args") ?: JSONObject()
                        require(args.length() == 1 && args.has("seconds")) {
                            "Screen blackout requires only a seconds value."
                        }
                        NodeBlackoutService.start(args.getInt("seconds"))
                    }
                    "device.screen.blackout.stop" -> {
                        require((command.optJSONObject("args") ?: JSONObject()).length() == 0) {
                            "Screen blackout stop accepts no arguments."
                        }
                        NodeBlackoutService.stop()
                    }
                    else -> JSONObject().put("ok", false).put("error", "Unsupported command.")
                }
                if (id.isNotBlank()) commandResults.add(id to result)
            }
            if (shouldScan) {
                val tree = NodeSetupStore.selectedFolder(context)
                    ?: error("Storage folder permission was revoked; open Automizer Node to repair setup.")
                val snapshot = NodeStorageScanner.scan(context, tree)
                signedRequest(context, "POST", "/api/node/storage/snapshot", snapshot)
                networkPrefs.edit().putLong("last_scan_at", System.currentTimeMillis()).apply()
            }
            commandResults.forEach { (id, result) ->
                if (result.optBoolean("ok") && shouldScan) result.put("message", "Storage metadata scan uploaded.")
                signedRequest(context, "POST", "/api/node/commands/$id/result", result)
            }
            prefs(context).edit().putString("last_status", "Connected · " + java.time.Instant.now()).apply()
        } catch (error: Exception) {
            prefs(context).edit().putString("last_status", "Offline · " + (error.message?.take(100) ?: "connection failed")).apply()
            throw error
        }
    }

    /** Execute one server-issued, read-only export from the persisted SAF tree grant. */
    private suspend fun uploadTransfer(context: Context, args: JSONObject) {
        val jobId = args.getString("job_id")
        require(jobId.matches(Regex("[0-9a-f]{32}"))) { "Transfer job ID is invalid." }
        val volumeId = args.getString("volume_id")
        require(volumeId.matches(Regex("[A-Za-z0-9._:-]{1,128}"))) { "Transfer volume is invalid." }
        val relativePath = args.getString("path")
        require(relativePath.isNotBlank() && !relativePath.startsWith("/") &&
            !relativePath.contains("\\") && relativePath.split("/").none { it.isBlank() || it == "." || it == ".." }) {
            "Transfer path is unsafe."
        }
        val expectedSize = args.getLong("size")
        require(expectedSize in 0..(512L * 1024L * 1024L)) { "Transfer size exceeds the Node limit." }
        val chunkSize = args.getInt("chunk_size")
        require(chunkSize == 256 * 1024) { "Server transfer chunk size is unsupported." }

        val status = signedRequest(context, "GET", "/api/node/transfers/$jobId", JSONObject())
        require(status.optLong("size", -1) == expectedSize &&
            status.optString("path") == relativePath &&
            status.optString("volume_id") == volumeId) {
            "Transfer job does not match the requested file."
        }
        if (status.optString("status") == "complete") return
        require(status.optString("status") in setOf("pending", "uploading")) {
            "Transfer job is no longer active."
        }
        val tree = NodeSetupStore.selectedFolder(context)
            ?: error("Selected storage permission was revoked; repair Node setup.")
        val fileUri = resolveTreePath(context, tree, relativePath)
        val received = status.optLong("received_bytes", -1)
        require(received in 0..expectedSize &&
            (received == expectedSize || received % chunkSize == 0L)) {
            "Server transfer resume offset is invalid."
        }
        val resumeChunk = (received / chunkSize).toInt()
        val digest = MessageDigest.getInstance("SHA-256")
        val input = context.contentResolver.openInputStream(fileUri)
            ?: error("Android could not open the selected file.")
        input.use { stream ->
            var offset = 0L
            var chunkIndex = 0
            while (offset < expectedSize) {
                val length = minOf(chunkSize.toLong(), expectedSize - offset).toInt()
                val buffer = ByteArray(length)
                var read = 0
                while (read < length) {
                    val count = stream.read(buffer, read, length - read)
                    if (count < 0) error("File became shorter during transfer.")
                    read += count
                }
                digest.update(buffer)
                if (chunkIndex >= resumeChunk) {
                    val chunkPath = "/api/node/transfers/$jobId/chunks/$chunkIndex"
                    signedRequest(context, "POST", chunkPath,
                        JSONObject().put("offset", offset)
                            .put("data_b64", Base64.encodeToString(buffer, Base64.NO_WRAP)))
                }
                offset += length
                chunkIndex++
            }
            require(stream.read() == -1) { "File changed size during transfer." }
        }
        val actualHash = digest.digest().toHex()
        val expectedHash = status.optString("sha256")
        require(expectedHash.isBlank() || expectedHash == actualHash) {
            "File changed since its storage metadata was indexed."
        }
        signedRequest(context, "POST", "/api/node/transfers/$jobId/complete",
            JSONObject().put("sha256", actualHash))
    }

    private fun resolveTreePath(context: Context, tree: Uri, relativePath: String): Uri {
        var documentId = DocumentsContract.getTreeDocumentId(tree)
        var parentPath = ""
        for (segment in relativePath.split("/")) {
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, documentId)
            val matches = mutableListOf<String>()
            val indexedPaths = HashSet<String>()
            context.contentResolver.query(
                children,
                arrayOf(DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                    DocumentsContract.Document.COLUMN_DISPLAY_NAME),
                null, null, null,
            )?.use { cursor ->
                val idColumn = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
                val nameColumn = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
                require(idColumn >= 0 && nameColumn >= 0) { "Storage provider returned incomplete file metadata." }
                while (cursor.moveToNext()) {
                    val childId = cursor.getString(idColumn) ?: continue
                    val originalName = cursor.getString(nameColumn).orEmpty()
                    val name = originalName.replace("/", "_").replace("\\", "_")
                        .map { if (it.code < 32 || it.code == 127) '_' else it }.joinToString("")
                        .trim().take(255)
                    if (name.isBlank() || name == "." || name == "..") continue
                    val siblingPath = if (parentPath.isEmpty()) name else "$parentPath/$name"
                    var indexedPath = siblingPath
                    if (!indexedPaths.add(indexedPath)) {
                        val suffix = MessageDigest.getInstance("SHA-256")
                            .digest(childId.toByteArray()).take(4).joinToString("") { "%02x".format(it) }
                        indexedPath = "$siblingPath~$suffix"
                        var serial = 2
                        while (!indexedPaths.add(indexedPath)) {
                            indexedPath = "$siblingPath~$suffix-$serial"
                            serial++
                        }
                    }
                    if (indexedPath.substringAfterLast("/") == segment) matches.add(childId)
                }
            } ?: error("Storage provider could not list a selected folder.")
            require(matches.size == 1) {
                if (matches.isEmpty()) "File no longer exists in the selected folder."
                else "Storage provider returned ambiguous duplicate file names."
            }
            documentId = matches.single()
            parentPath = if (parentPath.isEmpty()) segment else "$parentPath/$segment"
        }
        return DocumentsContract.buildDocumentUriUsingTree(tree, documentId)
    }

    private suspend fun signedRequest(context: Context, method: String, path: String, body: JSONObject): JSONObject =
        withContext(Dispatchers.IO) {
            val id = deviceId(context)
            val secret = readSecret(context) ?: error("Node enrollment credentials are missing.")
            val base = serverUrl(context).trimEnd('/')
            val bodyBytes = body.toString().toByteArray(Charsets.UTF_8)
            val timestamp = System.currentTimeMillis() / 1000L
            val nonce = ByteArray(16).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
            val digest = MessageDigest.getInstance("SHA-256").digest(bodyBytes).toHex()
            val canonical = "v1\n$method\n$path\n$timestamp\n$nonce\n$digest"
            val mac = Mac.getInstance("HmacSHA256")
            mac.init(javax.crypto.spec.SecretKeySpec(secret.hexToBytes(), "HmacSHA256"))
            val signature = mac.doFinal(canonical.toByteArray(Charsets.UTF_8)).toHex()
            val connection = URL(base + path).openConnection() as HttpURLConnection
            try {
                connection.requestMethod = method
                connection.connectTimeout = 12_000
                connection.readTimeout = 30_000
                connection.setRequestProperty("X-Node-ID", id)
                connection.setRequestProperty("X-Node-Time", timestamp.toString())
                connection.setRequestProperty("X-Node-Nonce", nonce)
                connection.setRequestProperty("X-Node-Signature", signature)
                if (method == "POST") {
                    connection.doOutput = true
                    connection.setRequestProperty("Content-Type", "application/json")
                    connection.outputStream.use { it.write(bodyBytes) }
                }
                val status = connection.responseCode
                val text = (if (status < 400) connection.inputStream else connection.errorStream)
                    ?.use { it.readBytes().decodeToString() }.orEmpty()
                val result = if (text.isBlank()) JSONObject() else JSONObject(text)
                if (status >= 400) error(result.optString("error", "Network Server replied $status."))
                result
            } finally {
                connection.disconnect()
            }
        }

    private fun String.hexToBytes(): ByteArray {
        require(length % 2 == 0 && all { it in "0123456789abcdefABCDEF" })
        return chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    }

    private fun ByteArray.toHex(): String = joinToString("") { "%02x".format(it) }
}

/** Bounded metadata-only SAF scan. File contents are never opened or uploaded. */
object NodeStorageScanner {
    private const val MAX_ENTRIES = 5000
    private const val MAX_DEPTH = 48

    fun scan(context: Context, tree: Uri): JSONObject {
        val resolver = context.contentResolver
        val rootId = DocumentsContract.getTreeDocumentId(tree)
        val entries = JSONArray()
        val inaccessible = JSONArray()
        val stack = ArrayDeque<Triple<String, String, Int>>()
        val visited = HashSet<String>()
        val indexedPaths = HashSet<String>().apply { add("") }
        var complete = true
        entries.put(JSONObject().put("path", "").put("kind", "directory"))
        stack.add(Triple(rootId, "", 0))

        while (stack.isNotEmpty()) {
            if (entries.length() >= MAX_ENTRIES) {
                complete = false
                break
            }
            val (parentId, parentPath, depth) = stack.removeLast()
            if (depth >= MAX_DEPTH) {
                complete = false
                if (parentPath.isNotEmpty()) inaccessible.put(parentPath)
                continue
            }
            if (!visited.add(parentId)) continue
            val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId)
            var cursor: Cursor? = null
            try {
                cursor = resolver.query(
                    childrenUri,
                    arrayOf(
                        DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                        DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                        DocumentsContract.Document.COLUMN_MIME_TYPE,
                        DocumentsContract.Document.COLUMN_LAST_MODIFIED,
                        DocumentsContract.Document.COLUMN_SIZE,
                    ),
                    null, null, null
                )
                if (cursor == null) {
                    complete = false
                    if (parentPath.isNotEmpty()) inaccessible.put(parentPath)
                    continue
                }
                val idCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DOCUMENT_ID)
                val nameCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_DISPLAY_NAME)
                val mimeCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_MIME_TYPE)
                val modifiedCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_LAST_MODIFIED)
                val sizeCol = cursor.getColumnIndex(DocumentsContract.Document.COLUMN_SIZE)
                while (cursor.moveToNext()) {
                    if (entries.length() >= MAX_ENTRIES) {
                        complete = false
                        break
                    }
                    if (idCol < 0 || nameCol < 0 || mimeCol < 0) {
                        complete = false
                        if (parentPath.isNotEmpty()) inaccessible.put(parentPath)
                        break
                    }
                    val documentId = cursor.getString(idCol) ?: continue
                    val originalName = cursor.getString(nameCol).orEmpty()
                    val name = originalName.replace("/", "_").replace("\\", "_")
                        .map { if (it.code < 32 || it.code == 127) '_' else it }.joinToString("")
                        .trim().take(255)
                    if (name.isBlank() || name == "." || name == "..") continue
                    val siblingPath = if (parentPath.isEmpty()) name else "$parentPath/$name"
                    var relative = siblingPath
                    if (!indexedPaths.add(relative)) {
                        val suffix = MessageDigest.getInstance("SHA-256")
                            .digest(documentId.toByteArray()).take(4).joinToString("") { "%02x".format(it) }
                        relative = "$siblingPath~$suffix"
                        var serial = 2
                        while (!indexedPaths.add(relative)) relative = "$siblingPath~$suffix-$serial".also { serial++ }
                    }
                    val mime = cursor.getString(mimeCol).orEmpty()
                    val isDirectory = mime == DocumentsContract.Document.MIME_TYPE_DIR
                    val modified = if (modifiedCol >= 0 && !cursor.isNull(modifiedCol))
                        cursor.getLong(modifiedCol).coerceAtLeast(0L)
                            .coerceAtMost(Long.MAX_VALUE / 1_000_000L) * 1_000_000L else 0L
                    val size = if (!isDirectory && sizeCol >= 0 && !cursor.isNull(sizeCol))
                        cursor.getLong(sizeCol).coerceAtLeast(0L) else 0L
                    entries.put(JSONObject()
                        .put("path", relative)
                        .put("kind", if (isDirectory) "directory" else "file")
                        .put("size", size)
                        .put("modified_ns", modified)
                        .put("mime_type", if (isDirectory) "" else mime.take(160)))
                    if (isDirectory) stack.add(Triple(documentId, relative, depth + 1))
                }
            } catch (_: SecurityException) {
                complete = false
                if (parentPath.isNotEmpty()) inaccessible.put(parentPath)
            } catch (_: Exception) {
                complete = false
                if (parentPath.isNotEmpty()) inaccessible.put(parentPath)
            } finally {
                cursor?.close()
            }
        }
        return JSONObject()
            .put("volume_id", "selected-folder")
            .put("entries", entries)
            .put("complete", complete)
            .put("inaccessible_prefixes", inaccessible)
    }

}