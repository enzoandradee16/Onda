package br.com.onda.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.ViewModelStore
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder

@RunWith(AndroidJUnit4::class)
class PlaybackParityUiTest {
    @get:Rule val compose = createComposeRule()
    private val store = ViewModelStore()
    private fun assertSameFile(expected: File, actual: String?) {
        assertNotNull("Missing media source", actual)
        assertEquals(expected.canonicalFile, File(actual!!).canonicalFile)
    }
    private fun model(): OndaViewModel {
        val app = ApplicationProvider.getApplicationContext<android.app.Application>()
        OndaStore.initialize(app)
        MobileEngine.initialize(app)
        OndaStore.saveSettings(
            JSONObject(
                OndaStore.settings.value.toString()
            ).put(
                "check_updates",
                false
            ).put("resume_queue", false).put("jukebox_gradual_transition", true).put("jukebox_transition_seconds", 1)
        )
        lateinit var vm: OndaViewModel
        compose.runOnUiThread {
            vm =
                ViewModelProvider(
                    store,
                    ViewModelProvider.AndroidViewModelFactory.getInstance(app)
                )[OndaViewModel::class.java]
            vm.jukebox.stop()
            vm.jukebox.clearPlaybackQueue()
            vm.jukebox.state.value = JukeboxState()
            vm.jukebox.normal = true
            vm.jukebox.effects.value = JSONObject().put("enabled", false).put("speed", 85).put("reverb", 25)
            vm.jukebox.setVolume(0f)
            vm.playbackQueueOpen.value = false
        }
        return vm
    }
    private fun openPlayback(vm: OndaViewModel, vararg files: File) {
        compose.runOnUiThread { vm.openPlaybackFiles(files.map { it.path }) }
        compose.waitUntil(60000) { vm.jukebox.state.value.playing && vm.jukebox.audioReady.value }
    }
    private fun showPlayback(vm: OndaViewModel) {
        compose.setContent {
            MaterialTheme {
                val queueOpen by vm.playbackQueueOpen.collectAsState()
                Column(Modifier.fillMaxSize()) {
                    Box(Modifier.weight(1f)) {
                        if (queueOpen) PlaybackQueuePage(vm) else PlaybackPage(vm)
                    }
                    AndroidPlaybackSurface(vm, queueIsVisible = queueOpen)
                }
            }
        }
    }
    private fun cleanup(vm: OndaViewModel) {
        compose.runOnUiThread {
            vm.jukebox.stop()
            vm.jukebox.clearPlaybackQueue()
            store.clear()
        }
    }
    private fun screenshot(name: String) {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val image = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
        File(context.getExternalFilesDir(null), name).outputStream().use {
            image.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it)
        }
        image.recycle()
    }
    private fun audio(name: String): File {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val data = ByteArray(22050 * 2 * 40)
        val header = ByteBuffer.allocate(
            44
        ).order(
            ByteOrder.LITTLE_ENDIAN
        ).put(
            "RIFF".toByteArray()
        ).putInt(
            36 + data.size
        ).put(
            "WAVEfmt ".toByteArray()
        ).putInt(
            16
        ).putShort(
            1
        ).putShort(
            1
        ).putInt(22050).putInt(44100).putShort(2).putShort(16).put("data".toByteArray()).putInt(data.size).array()
        return File(context.cacheDir, name).also { file ->
            file.outputStream().use {
                it.write(header)
                it.write(data)
            }
        }
    }

    @Test fun unifiedTransportStaysVisibleAndPreservesPauseSeekAndStop() {
        val vm = model()
        val source = audio("parity-one.wav")
        try {
            openPlayback(vm, source)
            showPlayback(vm)
            compose.onNodeWithTag("compact-player-toggle").assertIsDisplayed()
            val app = ApplicationProvider.getApplicationContext<android.app.Application>()
            val notifications = app.getSystemService(android.app.NotificationManager::class.java)
            compose.waitUntil(10000) { notifications.activeNotifications.any { it.id == 13 } }
            val notification = notifications.activeNotifications.first { it.id == 13 }.notification
            @Suppress("DEPRECATION")
            val token = notification.extras.getParcelable<android.media.session.MediaSession.Token>(
                android.app.Notification.EXTRA_MEDIA_SESSION
            )!!
            val media = android.media.session.MediaController(app, token)
            media.transportControls.pause()
            compose.waitUntil(10000) { vm.jukebox.state.value.paused }
            media.transportControls.seekTo(5000)
            compose.waitUntil(10000) {
                val state = vm.jukebox.state.value
                kotlin.math.abs(vm.jukebox.sessionSeconds(state.model, state.index, state.phase.toDouble()) - 5.0) < .1
            }
            media.transportControls.play()
            compose.waitUntil(10000) { !vm.jukebox.state.value.paused && vm.jukebox.state.value.playing }
            compose.onNodeWithTag("compact-player-toggle").performClick()
            compose.waitUntil(10000) { vm.jukebox.state.value.paused }
            compose.onNodeWithTag("android-compact-player").performClick()
            compose.onNodeWithTag("android-expanded-player").assertIsDisplayed()
            compose.onNodeWithTag("expanded-album-cover").assertIsDisplayed()
            compose.onNodeWithTag("expanded-player-timeline")
                .performSemanticsAction(androidx.compose.ui.semantics.SemanticsActions.SetProgress) { it(10f) }
            compose.onNodeWithContentDescription("Recolher reprodução").performClick()
            compose.runOnIdle {
                val state = vm.jukebox.state.value
                assertEquals(10.0, vm.jukebox.sessionSeconds(state.model, state.index, state.phase.toDouble()), .1)
            }
            compose.onNodeWithTag("compact-player-toggle").performClick()
            compose.waitUntil(10000) { !vm.jukebox.state.value.paused && vm.jukebox.audioReady.value }
            compose.onNodeWithTag("playback-search-input").performScrollTo()
            compose.onNodeWithTag("android-compact-player").assertIsDisplayed()
            screenshot("paridade-reproducao.png")
            compose.runOnIdle { vm.jukebox.stop() }
            compose.runOnIdle {
                assertFalse(vm.jukebox.state.value.playing)
                assertFalse(vm.jukebox.audioReady.value)
                assertTrue(vm.jukebox.currentQueueId.value.isNotBlank())
            }
        } finally {
            cleanup(vm)
            source.delete()
        }
    }

    @Test fun playbackModesAndEffectsKeepTheSameMusicAndQueue() {
        val vm = model()
        val first = audio("mode-first.wav")
        val second = audio("mode-second.wav")
        try {
            openPlayback(vm, first, second)
            val current = vm.jukebox.currentQueueId.value
            showPlayback(vm)
            compose.onNodeWithText("Jukebox infinito").performScrollTo().performClick()
            compose.runOnIdle {
                assertFalse(vm.jukebox.normal)
                assertEquals(current, vm.jukebox.currentQueueId.value)
                assertEquals(listOf(first.path, second.path), vm.jukebox.playbackQueue.value.map { it.optString("_local_source") })
            }
            compose.onNodeWithText("Jukebox infinito").performClick()
            compose.onNodeWithText("Efeitos").performScrollTo().performClick()
            compose.runOnIdle {
                assertTrue(vm.jukebox.normal)
                assertTrue(vm.jukebox.effects.value.optBoolean("enabled"))
                assertEquals(current, vm.jukebox.currentQueueId.value)
                assertEquals(2, vm.jukebox.playbackQueue.value.size)
            }
        } finally {
            cleanup(vm)
            first.delete()
            second.delete()
        }
    }

    @Test fun openingAndClosingTheUnifiedQueueKeepsMusicPlaying() {
        val vm = model()
        val source = audio("queue-navigation.wav")
        try {
            openPlayback(vm, source)
            val current = vm.jukebox.currentQueueId.value
            showPlayback(vm)
            compose.onNodeWithTag("compact-player-queue").performClick()
            compose.onNodeWithTag("playback-queue-page").assertIsDisplayed()
            compose.runOnIdle {
                assertTrue(vm.jukebox.state.value.playing)
                assertFalse(vm.jukebox.state.value.paused)
                assertEquals(current, vm.jukebox.currentQueueId.value)
            }
            compose.onNodeWithTag("compact-player-queue").performClick()
            compose.onNodeWithTag("playback-queue-page").assertDoesNotExist()
            compose.onNodeWithTag("unified-open-queue").assertExists()
            compose.runOnIdle { assertEquals(current, vm.jukebox.currentQueueId.value) }
        } finally {
            cleanup(vm)
            source.delete()
        }
    }

    @Test fun lyricsShowAllVersesAndSeekingSelectsTheTappedVerse() {
        val vm = model()
        var position = 0.0
        try {
            compose.runOnUiThread {
                vm.storeLyrics(
                    "fixture",
                    listOf(
                        0.0 to "First verse",
                        10.0 to "Second verse",
                        20.0 to "Third verse"
                    )
                )
            }
            compose.setContent {
                MaterialTheme { LyricsButton(vm, "fixture", { position }, 30.0, { position = it }, {}) }
            }
            compose.onNodeWithTag("lyrics-button").performClick()
            compose.onNodeWithText("First verse").assertExists()
            compose.onNodeWithText("Third verse").assertExists()
            screenshot("paridade-letras.png")
            compose.onNodeWithText("Second verse").performClick()
            compose.runOnIdle { assertEquals(10.0, position, .001) }
        } finally {
            compose.runOnUiThread { store.clear() }
        }
    }

    @Test fun lyricsCardExpandsWithMetadataAndControlsTheSamePlayback() {
        val vm = model()
        val position = androidx.compose.runtime.mutableDoubleStateOf(0.0)
        val playing = androidx.compose.runtime.mutableStateOf(true)
        try {
            compose.runOnUiThread {
                vm.storeLyrics(
                    "lyrics-card-fixture",
                    listOf(
                        0.0 to "First verse",
                        15.0 to "Second verse",
                        30.0 to "Third verse"
                    )
                )
            }
            compose.setContent {
                MaterialTheme {
                    LyricsPreviewCard(vm, "lyrics-card-fixture", "Fixture song", "Fixture artist", position.doubleValue, 45.0, playing.value, {
                        position.doubleValue =
                            it
                    }, { playing.value = !playing.value })
                }
            }
            compose.onNodeWithTag("lyrics-preview-card").performClick()
            compose.onNodeWithTag("lyrics-fullscreen").assertIsDisplayed()
            compose.onNodeWithText("Fixture song").assertIsDisplayed()
            compose.onNodeWithText("Fixture artist").assertIsDisplayed()
            compose.onNodeWithTag("lyric-line-1").performClick()
            compose.runOnIdle { assertEquals(15.0, position.doubleValue, .001) }
            compose.onNodeWithTag("lyrics-play-pause").performClick()
            compose.runOnIdle { assertFalse(playing.value) }
            compose.onNodeWithContentDescription("Recolher letra").performClick()
            compose.onNodeWithTag("lyrics-fullscreen").assertDoesNotExist()
            compose.onNodeWithTag("lyrics-preview-card").assertIsDisplayed()
        } finally {
            compose.runOnUiThread { store.clear() }
        }
    }

    @Test fun remoteLyricsUsePcDocumentAndSendControlsWithoutLocalLookup() {
        val vm = model()
        val position = androidx.compose.runtime.mutableDoubleStateOf(0.0)
        val playing = androidx.compose.runtime.mutableStateOf(true)
        val source = "remote:fixture:pc-song"
        val document = listOf(0.0 to "First remote verse", 15.0 to "Second remote verse", 30.0 to "Third remote verse")
        try {
            compose.setContent {
                MaterialTheme {
                    LyricsPreviewCard(vm, source, "PC song", "PC artist", position.doubleValue, 45.0, playing.value, {
                        position.doubleValue =
                            it
                    }, { playing.value = !playing.value }, providedLines = document)
                }
            }
            compose.onNodeWithTag("lyrics-preview-card").performClick()
            compose.onNodeWithTag("lyrics-fullscreen").assertIsDisplayed()
            compose.onNodeWithText("PC song").assertIsDisplayed()
            compose.onNodeWithTag("lyric-line-1").performClick()
            compose.runOnIdle {
                assertEquals(15.0, position.doubleValue, .001)
                assertFalse(vm.lyricsCache.value.containsKey(source))
            }
            compose.onNodeWithTag("lyrics-play-pause").performClick()
            compose.runOnIdle { assertFalse(playing.value) }
            compose.onNodeWithContentDescription("Recolher letra").performClick()
            compose.onNodeWithTag("lyrics-preview-card").assertIsDisplayed()
        } finally {
            compose.runOnUiThread { store.clear() }
        }
    }

    @Test fun unifiedQueueReordersAndClearsUpcomingWithoutChangingTheSelectedFile() {
        val vm = model()
        val first = audio("parity-first.wav")
        val second = audio("parity-second.wav")
        try {
            openPlayback(vm, first, second)
            val current = vm.jukebox.currentQueueId.value
            showPlayback(vm)
            compose.onNodeWithTag("compact-player-queue").performClick()
            compose.onNodeWithTag("playback-queue-page").assertIsDisplayed()
            compose.runOnIdle {
                vm.jukebox.moveQueued(0, 1)
                assertEquals(current, vm.jukebox.currentQueueId.value)
                assertEquals(listOf(second.path, first.path), vm.jukebox.playbackQueue.value.map { it.optString("_local_source") })
                vm.jukebox.clearPlaybackQueue(keepCurrent = true)
                assertEquals(current, vm.jukebox.currentQueueId.value)
                assertEquals(listOf(first.path), vm.jukebox.playbackQueue.value.map { it.optString("_local_source") })
                assertTrue(vm.jukebox.state.value.playing)
            }
        } finally {
            cleanup(vm)
            first.delete()
            second.delete()
        }
    }

    @Test fun unifiedTrackChangeOverlapsBothOutputsAndStopReleasesTheTail() {
        val vm = model()
        val first = audio("parity-fade-first.wav")
        val second = audio("parity-fade-second.wav")
        try {
            compose.runOnUiThread {
                OndaStore.saveSettings(JSONObject(OndaStore.settings.value.toString()).put("jukebox_transition_seconds", 3))
            }
            openPlayback(vm, first, second)
            showPlayback(vm)
            compose.waitUntil(60000) { vm.jukebox.playbackQueue.value.getOrNull(1)?.optString("_analysis") == "Pronta" }
            val next = vm.jukebox.playbackQueue.value[1].optString("_queue_id")
            val streaming = JukeboxController::class.java.getDeclaredField("streaming").apply { isAccessible = true }
            val tail = JukeboxController::class.java.getDeclaredField("outgoingStream").apply { isAccessible = true }
            lateinit var previous: Any
            compose.runOnIdle { previous = streaming.get(vm.jukebox)!! }
            compose.onNodeWithTag("android-compact-player").performClick()
            compose.onNodeWithTag("expanded-player-next").performClick()
            compose.waitUntil(10000) { vm.jukebox.currentQueueId.value == next && vm.jukebox.audioReady.value }
            compose.runOnIdle {
                assertSame(previous, tail.get(vm.jukebox))
                assertTrue(vm.jukebox.state.value.playing)
                vm.jukebox.stop()
                assertFalse(vm.jukebox.state.value.playing)
                assertNull(tail.get(vm.jukebox))
                assertNull(streaming.get(vm.jukebox))
                assertFalse(vm.jukebox.audioReady.value)
            }
        } finally {
            cleanup(vm)
            first.delete()
            second.delete()
        }
    }


}
