package br.com.onda.mobile

import java.io.File
import java.nio.file.AtomicMoveNotSupportedException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

/** Persistent library index and original artwork, separate from disposable app caches. */
internal class FolderLibraryCache(private val directory: File) {
    private fun key(value: String) = MessageDigest.getInstance("SHA-256")
        .digest(value.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it.toInt() and 255) }

    private fun folder(folder: String) = File(directory, key(folder))

    fun readIndex(folder: String): String? = try {
        File(folder(folder), "index.json").readText(Charsets.UTF_8)
    } catch (_: java.io.IOException) { null }

    fun writeIndex(folder: String, json: String) = atomicWrite(File(folder(folder), "index.json"), json.toByteArray(Charsets.UTF_8))

    fun retainFolders(folders: List<String>) {
        val keep = folders.map(::key).toSet()
        directory.listFiles()?.filter { it.isDirectory && it.name.matches(Regex("[a-f0-9]{64}")) && it.name !in keep }
            ?.forEach { it.deleteRecursively() }
    }

    fun invalidateIndexes() {
        directory.listFiles()?.filter { it.isDirectory && it.name.matches(Regex("[a-f0-9]{64}")) }
            ?.forEach { File(it, "index.json").delete() }
    }

    fun artwork(folder: String, uri: String, version: String, readOriginal: () -> ByteArray?): File? {
        val directory = folder(folder)
        val image = File(directory, key(uri + "|" + version) + ".art")
        if (!image.isFile) {
            val original = readOriginal() ?: byteArrayOf()
            atomicWrite(image, original)
        }
        return image.takeIf { it.length() > 0 }
    }

    fun discardArtwork(folder: String) {
        folder(folder).listFiles()?.filter { it.isFile && it.name.matches(Regex("[a-f0-9]{64}\\.art")) }
            ?.forEach { it.delete() }
    }

    private fun atomicWrite(target: File, bytes: ByteArray) {
        check(target.parentFile!!.isDirectory || target.parentFile!!.mkdirs()) { "Não foi possível salvar a biblioteca" }
        val temporary = File.createTempFile("index-", ".tmp", target.parentFile)
        try {
            temporary.outputStream().use { output -> output.write(bytes); output.fd.sync() }
            try {
                Files.move(temporary.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
            } catch (_: AtomicMoveNotSupportedException) {
                Files.move(temporary.toPath(), target.toPath(), StandardCopyOption.REPLACE_EXISTING)
            }
        } finally {
            temporary.delete()
        }
    }
}
