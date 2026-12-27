package br.com.onda.mobile

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class FolderLibraryCacheTest {
    @get:Rule val temporary = TemporaryFolder()

    @Test fun indexSurvivesReopeningIncludingAnEmptyFolder() {
        val directory = temporary.newFolder()
        FolderLibraryCache(directory).writeIndex("music", "saved-metadata")
        FolderLibraryCache(directory).writeIndex("empty", "[]")
        assertEquals("saved-metadata", FolderLibraryCache(directory).readIndex("music"))
        assertEquals("[]", FolderLibraryCache(directory).readIndex("empty"))
        assertNull(FolderLibraryCache(directory).readIndex("new-folder"))
    }

    @Test fun originalArtworkIsSavedExactlyAndReusedWithoutOpeningAudio() {
        val directory = temporary.newFolder()
        val original = ByteArray(3 * 1024 * 1024) { (it % 251).toByte() }
        val image = FolderLibraryCache(directory).artwork("music", "track", "first") { original }!!
        assertArrayEquals(original, image.readBytes())
        val reopened = FolderLibraryCache(directory).artwork("music", "track", "first") { error("Must not reopen audio") }!!
        assertEquals(image, reopened)
        assertArrayEquals(original, reopened.readBytes())
    }

    @Test fun missingArtworkIsRememberedAndRefreshAllowsANewCover() {
        val cache = FolderLibraryCache(temporary.newFolder())
        assertNull(cache.artwork("music", "track", "first") { null })
        assertNull(cache.artwork("music", "track", "first") { error("Must not reopen audio") })
        val updated = byteArrayOf(1, 2, 3)
        assertArrayEquals(updated, cache.artwork("music", "track", "second") { updated }!!.readBytes())
    }

    @Test fun removingOneFolderKeepsOtherIndexesAndCovers() {
        val directory = temporary.newFolder()
        val cache = FolderLibraryCache(directory)
        cache.writeIndex("one", "first")
        cache.writeIndex("two", "second")
        val removed = cache.artwork("one", "track", "1") { byteArrayOf(1) }!!
        val retained = cache.artwork("two", "track", "1") { byteArrayOf(2) }!!
        cache.retainFolders(listOf("two"))
        assertNull(cache.readIndex("one"))
        assertEquals("second", cache.readIndex("two"))
        assertFalse(removed.exists())
        assertTrue(retained.exists())
    }

    @Test fun refreshAndReceivingInvalidateSavedDataWithoutDeletingAudio() {
        val cache = FolderLibraryCache(temporary.newFolder())
        cache.writeIndex("music", "first")
        val cover = cache.artwork("music", "track", "1") { byteArrayOf(1) }!!
        cache.invalidateIndexes()
        assertNull(cache.readIndex("music"))
        assertTrue(cover.exists())
        cache.discardArtwork("music")
        assertFalse(cover.exists())
        cache.writeIndex("music", "updated")
        assertEquals("updated", cache.readIndex("music"))
    }
}
