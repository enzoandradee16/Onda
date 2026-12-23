package br.com.onda.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LocalPlaybackHandoffTest {
    @Test fun localHandoffAcceptsOnlyAFileIdentity() {
        val id = "a".repeat(64)
        assertEquals(LocalHandoffFile("Faixa.wav", 128, id), parseLocalHandoffFile("Faixa.wav", 128, id))
        assertNull(parseLocalHandoffFile("../../Faixa.wav", 128, id))
        assertNull(parseLocalHandoffFile("Faixa.wav", 128, "wrong"))
        assertNull(parseLocalHandoffFile("Faixa.wav", 0, id))
    }
}
