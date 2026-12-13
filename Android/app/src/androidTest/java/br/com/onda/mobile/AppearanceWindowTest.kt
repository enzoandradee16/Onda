package br.com.onda.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AppearanceWindowTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private fun dismissWelcome() {
        compose.waitForIdle()
        if (compose.onAllNodesWithText(
                "Agora não"
            ).fetchSemanticsNodes().isNotEmpty()
        ) compose.onNodeWithText("Agora não").performClick()
    }

    @Test fun iconOpensQuickWindowAndSharesPersistedChoicesWithSettings() {
        dismissWelcome()
        val before = JSONObject(OndaStore.settings.value.toString())
        try {
            compose.runOnIdle {
                OndaStore.saveSettings(
                    JSONObject(
                        before.toString()
                    ).put(
                        "language",
                        "pt-BR"
                    ).put("remember", true).put("theme", "Preto puro").put("accent", "Verde-Água")
                        .put("album_player_background", false).put("theme_background", "")
                )
            }
            val appearance = compose.onNodeWithTag("open-appearance").fetchSemanticsNode().boundsInRoot
            val settings = compose.onNodeWithTag("open-settings").fetchSemanticsNode().boundsInRoot
            assertTrue(appearance.right <= settings.left)
            assertEquals(appearance.top, settings.top, 1f)
            compose.onNodeWithTag("open-appearance").performClick()
            compose.onNodeWithTag("appearance-dialog").assertIsDisplayed()
            compose.onNodeWithText("Preto puro").performClick()
            compose.onNodeWithText("Claro").performClick()
            compose.onNodeWithText("Verde-Água").performClick()
            compose.onNodeWithText("Azul").performClick()
            compose.runOnIdle {
                assertEquals("Claro", OndaStore.settings.value.optString("theme"))
                assertEquals("Azul", OndaStore.settings.value.optString("accent"))
                val stored =
                    JSONObject(OndaStore.context.getSharedPreferences("preferences", 0).getString("settings", "{}")!!)
                assertEquals("Claro", stored.getString("theme"))
                assertEquals("Azul", stored.getString("accent"))
            }
            compose.onNodeWithText("Usar a cor do álbum no fundo e no destaque")
                .performScrollTo().assertIsOff().performClick().assertIsOn()
            compose.onNodeWithTag("appearance-accent").assertDoesNotExist()
            compose.onNodeWithText("Escolher cor").performScrollTo().performClick()
            compose.onNodeWithTag("custom-accent-hex").performScrollTo().performTextReplacement("#123456")
            compose.onNodeWithTag("apply-custom-accent").performScrollTo().performClick()
            compose.runOnIdle {
                assertEquals("#123456", OndaStore.settings.value.optString("theme_background"))
                assertFalse(OndaStore.settings.value.optBoolean("album_player_background"))
            }
            compose.onNodeWithTag("appearance-done").performScrollTo().performClick()
            compose.onNodeWithTag("appearance-dialog").assertDoesNotExist()
            compose.onNodeWithTag("open-settings").performClick()
            compose.onNodeWithText("Aparência").performClick()
            compose.onNodeWithText("Claro").performScrollTo().assertIsDisplayed()
            compose.onNodeWithText("Azul").performScrollTo().assertIsDisplayed()
        } finally {
            compose.runOnIdle { OndaStore.saveSettings(before) }
        }
    }

    @Test fun quickWindowAndIconFollowLanguageAndCanReopenInEachTheme() {
        dismissWelcome()
        val before = JSONObject(OndaStore.settings.value.toString())
        try {
            for ((language, title) in listOf("pt-BR" to "Aparência", "en" to "Appearance", "es" to "Apariencia")) {
                compose.runOnIdle { OndaStore.saveSettings(JSONObject(before.toString()).put("language", language)) }
                compose.onNodeWithTag("open-appearance").assertContentDescriptionEquals(title)
                compose.onNodeWithTag("open-appearance").performClick()
                compose.onNodeWithText(title).assertIsDisplayed()
                compose.onNodeWithTag("appearance-done").performScrollTo().performClick()
            }
            for (theme in listOf("Claro", "Escuro", "Preto puro", "Alto contraste")) {
                compose.runOnIdle { OndaStore.saveSettings(JSONObject(before.toString()).put("theme", theme)) }
                compose.onNodeWithTag("open-appearance").performClick()
                compose.onNodeWithTag("appearance-dialog").assertIsDisplayed()
                compose.onNodeWithTag("appearance-done").performScrollTo().performClick()
            }
        } finally {
            compose.runOnIdle { OndaStore.saveSettings(before) }
        }
    }
}
