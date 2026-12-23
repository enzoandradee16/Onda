package br.com.onda.mobile

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.security.MessageDigest
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

private val remoteKey = Regex("[a-f0-9]{64}")

internal fun remoteClientId(context: Context): String {
    val preferences = context.getSharedPreferences("remote_control", 0)
    val saved = preferences.getString("client_id", "").orEmpty().remoteDeviceId()
    if (saved.isNotBlank()) return saved
    return shareToken().also { preferences.edit().putString("client_id", it).apply() }
}

internal suspend fun saveRemoteTrust(pc: String, key: String) {
    if (pc.remoteDeviceId().isBlank() || !remoteKey.matches(key)) return
    withContext(Dispatchers.IO) { runCatching { SecureVault.put("remote_trust_$pc", key) } }
}

internal fun forgetRemoteTrust(pc: String) {
    if (pc.remoteDeviceId().isNotBlank()) runCatching { SecureVault.remove("remote_trust_$pc") }
}

internal fun remoteProof(key: String, role: String, pc: String, device: String, client: String, server: String): String {
    val secret = key.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    val message = listOf("onda-remote-v1", role, pc, device, client, server).joinToString(":")
    return Mac.getInstance("HmacSHA256").apply {
        init(SecretKeySpec(secret, "HmacSHA256"))
    }.doFinal(message.toByteArray(Charsets.US_ASCII)).joinToString("") {
        (it.toInt() and 0xff).toString(16).padStart(2, '0')
    }
}

internal suspend fun reconnectAuthorizedPc(context: Context, host: String, pc: String): JSONObject? {
    if (pc.remoteDeviceId().isBlank()) return null
    val key = withContext(Dispatchers.IO) { runCatching { SecureVault.get("remote_trust_$pc") }.getOrNull() }
        ?.takeIf(remoteKey::matches) ?: return null
    val device = remoteClientId(context)
    val clientNonce = shareToken()
    return try {
        val challenge = RemoteClient.request(host, "/v1/reconnect", body = JSONObject()
            .put("stage", "challenge").put("device", device).put("nonce", clientNonce))
        val serverNonce = challenge.optString("nonce").remoteDeviceId()
        val proof = challenge.optString("proof")
        if (serverNonce.isBlank() || !remoteKey.matches(proof)) return null
        val expected = remoteProof(key, "server", pc, device, clientNonce, serverNonce)
        if (!MessageDigest.isEqual(proof.toByteArray(Charsets.US_ASCII), expected.toByteArray(Charsets.US_ASCII))) return null
        RemoteClient.request(host, "/v1/reconnect", body = JSONObject()
            .put("stage", "verify").put("device", device).put("nonce", serverNonce)
            .put("proof", remoteProof(key, "client", pc, device, clientNonce, serverNonce)))
            .takeIf { it.optString("device_id") == pc && it.optString("token").length in 20..128 }
    } catch (error: RemoteHttpException) {
        if (error.status in listOf(401, 404, 410)) null else throw error
    }
}
