package br.com.onda.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.assertThrows
import org.junit.Test

class RemoteEndpointTest {
    @Test fun rememberedAuthorizationProofMatchesTheDesktopProtocol() {
        assertEquals(
            "ee4d0cdffd91fad9f2b1dd0633d7e8410603d8c1e2a08b86df3b53d359c160d4",
            remoteProof("ab".repeat(32), "server", "1".repeat(32), "2".repeat(32), "3".repeat(32), "4".repeat(32)),
        )
    }

    @Test fun matchesTheSameComputerAfterItsAddressChanges() {
        val saved = PlaybackDevice("http://192.168.1.4:4321", "Desktop", "a".repeat(32))
        val discovered = PlaybackDevice("http://192.168.1.7:2345", "Desktop", saved.id)
        assertTrue(discovered.matchesSaved(saved))
        assertFalse(discovered.copy(id = "b".repeat(32)).matchesSaved(saved))
        assertTrue(discovered.copy(address = "http://192.168.1.4:2345").matchesSaved(saved.copy(id = "")))
        assertFalse(discovered.matchesSaved(saved.copy(id = "")))
    }

    @Test fun acceptsLocalAddressesWithAnExplicitPort() {
        assertEquals("http://192.168.1.4:4321", remoteEndpoint("192.168.1.4:4321"))
        assertEquals("http://10.0.0.2:12345", remoteEndpoint(" http://10.0.0.2:12345/ "))
        assertEquals("http://172.31.0.2:1234", remoteEndpoint("http://172.31.0.2:1234"))
    }

    @Test fun rejectsPublicAddressesCredentialsPathsAndUnexpectedSchemes() {
        for (value in listOf("http://8.8.8.8:1234", "http://127.0.0.1:1234", "https://192.168.1.2:1234", "http://192.168.1.2", "http://192.168.1.2:99999", "http://user@192.168.1.2:1234", "http://192.168.1.2:1234/path", "http://192.168.1.2:1234?x=1", "http://192.168.1.2:1234#fragment", "http://172.32.0.2:1234", "http://192.168.1.999:1234", "http://localhost:1234")) {
            assertThrows(IllegalArgumentException::class.java) { remoteEndpoint(value) }
        }
    }
}
