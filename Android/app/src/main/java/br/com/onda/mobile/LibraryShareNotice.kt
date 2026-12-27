package br.com.onda.mobile

import android.content.Context
import android.net.Uri
import android.os.Build
import android.os.SystemClock
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.UUID

internal fun shareToken() = UUID.randomUUID().toString().replace("-", "")

internal suspend fun libraryShareRequest(
    address: String, token: String, action: String = "poll", filename: String = "", id: String = "", remember: String = "",
) = RemoteClient.request(address, "/v1/share", token, JSONObject()
    .put("action", action).put("name", Build.MODEL).put("filename", filename).put("id", id)
    .apply { if (remember.isNotBlank()) put("remember", remember) })

internal data class LibraryOffer(
    val device: PlaybackDevice, val id: String, val filename: String, val count: Int, val deadline: Long,
)

internal class LibraryShareController(private val context: Context, private val scope: CoroutineScope) {
    private val token = shareToken()
    var nearby by mutableStateOf(emptyList<PlaybackDevice>())
        private set
    var incoming by mutableStateOf<LibraryOffer?>(null)
        private set
    var busy by mutableStateOf(false)
        private set
    var notice by mutableStateOf("")
        private set
    var noticeRevision by mutableIntStateOf(0)
        private set
    var receivedRevision by mutableIntStateOf(0)
        private set

    private suspend fun request(device: PlaybackDevice, action: String = "poll", filename: String = "", id: String = "") =
        libraryShareRequest(device.address, token, action, filename, id)

    suspend fun discover() {
        while (true) {
            val discovered = try {
                discoverPlaybackDevices()
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                emptyList()
            }
            val available = mutableListOf<PlaybackDevice>()
            var pending: LibraryOffer? = null
            for (device in discovered.take(8)) {
                try {
                    val response = request(device)
                    available += device
                    val offer = response.optJSONObject("download") ?: continue
                    if (pending != null) continue
                    pending = LibraryOffer(device, offer.getString("id"),
                        offer.optJSONArray("names")?.optString(0).orEmpty(), offer.getInt("count"),
                        SystemClock.elapsedRealtime() + offer.getLong("seconds") * 1000)
                } catch (cancel: CancellationException) {
                    throw cancel
                } catch (_: Exception) {
                    // Older or unavailable PCs do not support transfer requests.
                }
            }
            nearby = available
            incoming = pending
            delay(3000)
        }
    }

    private fun show(message: String) {
        notice = message
        noticeRevision++
    }

    fun clearNotice(revision: Int) {
        if (noticeRevision == revision && !busy) notice = ""
    }

    fun decline(offer: LibraryOffer) {
        scope.launch {
            try {
                request(offer.device, "decline", id = offer.id)
                if (incoming?.id == offer.id) incoming = null
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (error: Exception) {
                show(uiExceptionMessage(error, "Transferência indisponível."))
            }
        }
    }

    fun receive(offer: LibraryOffer, folder: Uri) = transfer("Recebendo", "Falha no recebimento") {
        request(offer.device, "accept", id = offer.id)
        val files = RemoteClient.request(offer.device.address, "/v1/library", token)
            .optJSONArray("files")?.objects().orEmpty()
        require(files.isNotEmpty()) { "Transferência indisponível." }
        receiveFolderLibrary(context, folder, offer.device.address, token, files) {}
        withContext(Dispatchers.IO) {
            FolderLibraryCache(java.io.File(context.filesDir, "folder-library")).invalidateIndexes()
        }
        if (incoming?.id == offer.id) incoming = null
        receivedRevision++
        request(offer.device, "complete", id = offer.id)
        "Recebido"
    }

    fun send(device: PlaybackDevice, uri: Uri, name: String) = transfer("Aguardando aceitação", "Falha no envio") {
        val id = request(device, "offer", filename = name).getJSONObject("upload").getString("id")
        val accepted = withTimeoutOrNull(120_000) {
            while (true) {
                val upload = request(device).optJSONObject("upload") ?: error("Transferência indisponível.")
                require(upload.optString("id") == id) { "Transferência indisponível." }
                when (upload.optString("state")) {
                    "accepted" -> break
                    "declined" -> error("Envio recusado")
                }
                delay(1000)
            }
            true
        }
        require(accepted == true) { "A transferência expirou." }
        show("Enviando")
        sendFolderTrack(context, uri, name, device.address, token, id)
        "Enviado"
    }

    private fun transfer(progress: String, failure: String, operation: suspend () -> String) {
        if (busy) return
        busy = true
        show(progress)
        scope.launch {
            try {
                show(operation())
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (error: Exception) {
                show(translateUi(failure) + " · " + uiExceptionMessage(error, failure))
            } finally {
                busy = false
            }
        }
    }
}

@Composable
internal fun LibraryShareNotice(sharing: LibraryShareController) {
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(sharing, lifecycle) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { sharing.discover() }
    }
    val revision = sharing.noticeRevision
    LaunchedEffect(revision, sharing.busy) {
        if (!sharing.busy && sharing.notice.isNotBlank()) {
            delay(5000)
            sharing.clearNotice(revision)
        }
    }
    var accepting by remember { mutableStateOf<LibraryOffer?>(null) }
    val destination = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        val offer = accepting
        accepting = null
        if (offer != null && uri != null) sharing.receive(offer, uri)
    }
    val offer = sharing.incoming
    if (offer != null && !sharing.busy) {
        var seconds by remember(offer.deadline) { mutableIntStateOf(0) }
        LaunchedEffect(offer.deadline) {
            do {
                seconds = ((offer.deadline - SystemClock.elapsedRealtime() + 999) / 1000).toInt()
                delay(250)
            } while (seconds > 0)
        }
        if (seconds > 0) Card(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 2.dp)) {
            Row(Modifier.padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                val suffix = if (offer.count > 1) " +" + (offer.count - 1) else ""
                Text(offer.device.name + " · " + offer.filename + suffix,
                    Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text("$seconds s")
                TextButton(onClick = { accepting = offer; destination.launch(null) }) { UiText("Aceitar") }
                TextButton(onClick = { sharing.decline(offer) }) { UiText("Recusar") }
            }
        }
    }
    if (sharing.notice.isNotBlank()) UiText(sharing.notice, modifier = Modifier.padding(horizontal = 12.dp))
}
