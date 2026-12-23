package br.com.onda.mobile

import android.content.Context
import android.media.MediaCodecList
import android.media.MediaExtractor
import android.media.MediaFormat
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import java.io.File
import java.io.IOException
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class LocalHandoffFile(val name: String, val size: Long, val checksum: String)

internal fun parseLocalHandoffFile(value: JSONObject?): LocalHandoffFile? {
    value ?: return null
    return parseLocalHandoffFile(value.optString("name"), value.optLong("size"), value.optString("id"))
}

internal fun parseLocalHandoffFile(name: String, size: Long, checksum: String): LocalHandoffFile? =
    LocalHandoffFile(name, size, checksum).takeIf {
        name.length in 1..255 && name.none { it in "/\\" || it.isISOControl() } &&
            size > 0 && checksum.matches(Regex("[a-f0-9]{64}"))
    }

internal fun localHandoffEffects(value: JSONObject?): JSONObject = JSONObject()
    .put("enabled", value?.optBoolean("enabled") == true)
    .put("speed", (value?.optInt("speed", 85) ?: 85).coerceIn(50, 150))
    .put("reverb", (value?.optInt("reverb", 25) ?: 25).coerceIn(0, 100))
    .put("keep_pitch", value?.optBoolean("keep_pitch") == true)
    .put("pitch_shift", (value?.optInt("pitch_shift", 0) ?: 0).coerceIn(-12, 12))

private data class HandoffDocument(val uri: Uri, val name: String)

internal suspend fun hasNativeHandoffDecoder(source: String): Boolean = withContext(Dispatchers.IO) {
    val extractor = MediaExtractor()
    try {
        extractor.setDataSource(source)
        val codecs = MediaCodecList(MediaCodecList.REGULAR_CODECS)
        (0 until extractor.trackCount).any { index ->
            val format = extractor.getTrackFormat(index)
            format.getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true &&
                codecs.findDecoderForFormat(format) != null
        }
    } catch (_: IOException) {
        false
    } catch (_: RuntimeException) {
        false
    } finally {
        extractor.release()
    }
}

internal suspend fun importLocalHandoff(context: Context, expected: LocalHandoffFile): File =
    withContext(Dispatchers.IO) {
        val folders = context.getSharedPreferences("folder-library", 0).getStringSet("folders", emptySet()).orEmpty()
        val pending = ArrayDeque(folders.mapNotNull { folder ->
            val tree = Uri.parse(folder)
            runCatching { tree to DocumentsContract.getTreeDocumentId(tree) }.getOrNull()
        })
        val resolver = context.contentResolver
        val visited = mutableSetOf<Uri>()
        val candidates = mutableListOf<HandoffDocument>()
        val columns = arrayOf(Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE, Document.COLUMN_SIZE)
        val imports = File(context.filesDir, "imports")
        imports.mkdirs()

        fun importMatch(document: HandoffDocument): File? {
            val safeName = document.name.replace(Regex("[^\\p{L}\\p{N}._ -]"), "_")
            val file = File(imports, "audio-${UUID.randomUUID()}-${safeName.takeLast(180)}")
            var matched = false
            try {
                val input = resolver.openInputStream(document.uri) ?: return null
                val actual = input.use { source ->
                    file.outputStream().use { output ->
                        hashLibraryStream(source, expected.size, { ensureActive() }) { buffer, count ->
                            output.write(buffer, 0, count)
                        }
                    }
                }
                matched = actual == (expected.size to expected.checksum)
                return file.takeIf { matched }
            } catch (_: IOException) {
                return null
            } catch (_: IllegalArgumentException) {
                return null
            } catch (_: SecurityException) {
                return null
            } finally {
                if (!matched) file.delete()
            }
        }

        while (pending.isNotEmpty()) {
            ensureActive()
            val (tree, parentId) = pending.removeFirst()
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId)
            if (!visited.add(children)) continue
            val exactNames = mutableListOf<HandoffDocument>()
            try {
                resolver.query(children, columns, null, null, null)?.use { cursor ->
                    while (cursor.moveToNext()) {
                        ensureActive()
                        val id = cursor.getString(0) ?: continue
                        val name = cursor.getString(1) ?: continue
                        if (cursor.getString(2) == Document.MIME_TYPE_DIR) {
                            if (name != ".onda-work" && name != ".git") pending.add(tree to id)
                        } else if (cursor.isNull(3) || cursor.getLong(3).let { it <= 0 || it == expected.size }) {
                            val document = HandoffDocument(DocumentsContract.buildDocumentUriUsingTree(tree, id), name)
                            if (name.equals(expected.name, ignoreCase = true)) exactNames.add(document)
                            else if (isLibraryAudio(name)) candidates.add(document)
                        }
                    }
                }
            } catch (_: IllegalArgumentException) {
                continue
            } catch (_: SecurityException) {
                continue
            }
            exactNames.firstNotNullOfOrNull(::importMatch)?.let { return@withContext it }
        }
        candidates.firstNotNullOfOrNull(::importMatch)
            ?: error("A mesma faixa não foi encontrada nas pastas selecionadas no ONDA.")
    }
