package br.com.onda.mobile

import org.json.JSONObject

// Version selection is a live preference; collection format/quality stay per item.
fun applyVersionSelection(config: JSONObject, settings: JSONObject): JSONObject = config.apply {
    val manual = config.optBoolean("_manual_version", false)
    val automatic = !manual && settings.optBoolean("auto_match", false)
    put("auto_metadata", settings.optBoolean("auto_metadata", false))
    put("auto_match", automatic)
    put("review_failed_youtube_match", settings.optBoolean("review_failed_youtube_match", true))
    put("confirm_version", manual)
}
