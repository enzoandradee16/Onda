package br.com.onda.mobile

import android.content.Context
import android.net.Uri
import androidx.documentfile.provider.DocumentFile
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

private const val maximumLibraryFileBytes = 512L * 1024 * 1024
private val libraryExtensions = setOf("mp3", "m4a", "flac", "wav", "ogg", "opus")

private fun hashLibraryStream(
    input: InputStream,
    maximum: Long,
    checkActive: () -> Unit,
    write: (ByteArray, Int) -> Unit = { _, _ -> },
): Pair<Long, String> {
    val digest = MessageDigest.getInstance("SHA-256")
    val buffer = ByteArray(128 * 1024)
    var total = 0L
    while (true) {
        checkActive()
        val count = input.read(buffer)
        if (count < 0) break
        total += count
        require(total <= maximum) { "O arquivo excedeu o tamanho informado." }
        digest.update(buffer, 0, count)
        write(buffer, count)
    }
    return total to digest.digest().joinToString("") { "%02x".format(it.toInt() and 0xff) }
}

internal suspend fun receiveFolderLibrary(
    context: Context,
    folder: Uri,
    endpoint: String,
    token: String,
    files: List<JSONObject>,
    connected: () -> Unit,
): Int = withContext(Dispatchers.IO) {
    require(files.size <= 100) { "Transferência inválida." }
    val directory = DocumentFile.fromTreeUri(context, folder)
    require(directory != null && directory.isDirectory && directory.canWrite()) { "Escolha uma pasta gravável." }
    val resolver = context.contentResolver
    val existing = directory.listFiles().filter { it.isFile }.associateBy { it.name }.toMutableMap()
    val checkActive = { ensureActive(); connected() }
    val playlist = mutableListOf<String>()
    var received = 0
    for (file in files) {
        checkActive()
        val id = file.getString("id")
        val name = file.getString("name")
        val size = file.getLong("size")
        require(id.matches(Regex("[0-9a-f]{64}")) && name.length in 1..255
            && name.none { it in "/\\:" || it.isISOControl() }
            && name.substringAfterLast('.', "").lowercase() in libraryExtensions
            && size in 1..maximumLibraryFileBytes) { "Arquivo inválido na transferência." }
        val stem = name.substringBeforeLast('.')
        val extension = name.substringAfterLast('.')
        var target = name
        var suffix = 2
        var matchingCopy = false
        while (target in existing) {
            val previous = existing.getValue(target)
            if (previous.length() == size && resolver.openInputStream(previous.uri)?.use {
                    hashLibraryStream(it, size, checkActive)
                } == (size to id)) {
                matchingCopy = true
                break
            }
            target = "$stem ($suffix).$extension"
            suffix++
        }
        if (matchingCopy) {
            playlist += target
            continue
        }

        val temporary = File.createTempFile("onda-transfer-", ".part", context.cacheDir)
        try {
            val connection = URL("$endpoint/v1/library/file?id=$id").openConnection() as HttpURLConnection
            try {
                connection.connectTimeout = 5000
                connection.readTimeout = 10000
                connection.instanceFollowRedirects = false
                connection.useCaches = false
                connection.setRequestProperty("Authorization", "Bearer $token")
                require(connection.responseCode == 200) { "O arquivo deixou de estar disponível no PC." }
                val actual = connection.inputStream.use { input ->
                    temporary.outputStream().use { output ->
                        hashLibraryStream(input, size, checkActive) { buffer, count ->
                            output.write(buffer, 0, count)
                        }
                    }
                }
                require(actual == (size to id)) { "A cópia recebida não confere com o arquivo do PC." }
            } finally {
                connection.disconnect()
            }
            checkActive()
            val output = directory.createFile(mediaMimeType(target), target)
                ?: error("Não foi possível criar o arquivo de destino.")
            try {
                val stream = resolver.openOutputStream(output.uri) ?: error("Não foi possível gravar o arquivo.")
                stream.use { sink ->
                    temporary.inputStream().use { input ->
                        hashLibraryStream(input, size, checkActive) { buffer, count -> sink.write(buffer, 0, count) }
                    }
                }
                existing[output.name ?: target] = output
                playlist += output.name ?: target
                received++
            } catch (failure: Exception) {
                output.delete()
                throw failure
            }
        } finally {
            temporary.delete()
        }
    }
    if (playlist.size > 1) {
        checkActive()
        val identity = MessageDigest.getInstance("SHA-256")
            .digest(files.joinToString(",") { it.getString("id") }.toByteArray())
            .take(6).joinToString("") { "%02x".format(it.toInt() and 0xff) }
        val name = "ONDA-$identity.m3u"
        if (name !in existing) {
            val output = directory.createFile("audio/x-mpegurl", name)
                ?: error("Não foi possível gravar a playlist.")
            try {
                val stream = resolver.openOutputStream(output.uri) ?: error("Não foi possível gravar a playlist.")
                stream.bufferedWriter(Charsets.UTF_8).use { writer ->
                    writer.appendLine("#EXTM3U")
                    playlist.forEach { writer.appendLine("./$it") }
                }
            } catch (failure: Exception) {
                output.delete()
                throw failure
            }
        }
    }
    received
}
