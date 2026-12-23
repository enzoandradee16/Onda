package br.com.onda.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test

class RemotePlaybackStateTest {
    @Test fun themeUsesTheComputersArtworkEvenWhenPlaybackIsPaused() {
        val cover = "https://example.test/cover.png"
        val remote = RemotePlaybackState(connected = true, playing = false, artworkUrl = cover)
        val local = byteArrayOf(1)
        val remoteCover = byteArrayOf(2)
        assertEquals(cover, remote.themeArtwork(local))
        assertSame(remoteCover, remote.copy(artwork = remoteCover).themeArtwork(local))
        assertNull(remote.copy(artworkUrl = "").themeArtwork(local))
        assertSame(local, remote.copy(connected = false).themeArtwork(local))
    }

    @Test fun estimatesProgressUsingPcSpeedAndClampsToDuration() {
        val state =
            RemotePlaybackState(
                online = true,
                playing = true,
                position = 20.0,
                duration = 100.0,
                speed = .85f,
                receivedAt = 10000
            )
        assertEquals(20.85, state.positionAt(11000), .001)
        assertEquals(100.0, state.copy(position = 99.5).positionAt(12000), .001)
        assertEquals(20.0, state.positionAt(9000), .001)
    }

    @Test fun doesNotInventProgressWhenPausedDisconnectedOrStale() {
        val state =
            RemotePlaybackState(online = true, playing = true, position = 20.0, duration = 100.0, receivedAt = 10000)
        assertEquals(20.0, state.copy(playing = false).positionAt(12000), .001)
        assertEquals(20.0, state.copy(online = false).positionAt(12000), .001)
        assertEquals(23.0, state.positionAt(99000), .001)
    }
}
