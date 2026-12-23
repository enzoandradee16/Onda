package br.com.onda.mobile

import android.content.Context
import android.content.Intent
import android.os.SystemClock
import androidx.core.content.ContextCompat
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

/** Process-owned connection; UI and MediaSession share one state and command queue. */
internal object RemotePlaybackRuntime {
    val state = MutableStateFlow(RemotePlaybackState())
    val expandedRequested = MutableStateFlow(false)
    val localExpandedRequested = MutableStateFlow(false)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    val presentationState = state.map { it.presentationSnapshot() }.distinctUntilChanged()
        .stateIn(scope, SharingStarted.WhileSubscribed(5000), state.value.presentationSnapshot())
    val connectedState = state.map { it.connected }.distinctUntilChanged()
        .stateIn(scope, SharingStarted.WhileSubscribed(5000), state.value.connected)
    private val commands = Channel<Pair<Long, JSONObject>>(16)
    private val queueMutex = Mutex()
    private val connectionAttempts = MutableStateFlow(0L)
    val approvalNotice = MutableStateFlow("")
    private var approvalJob: Job? = null
    private var poll: Job? = null
    private var endpoint = ""
    private var token = ""
    private val pairedDevices = linkedMapOf<String, Pair<String, String>>()
    @Volatile
    var generation = 0L
        private set

    init {
        scope.launch {
            for ((own, body) in commands) {
                if (own != generation || !state.value.online) continue
                val host = endpoint
                val credential = token
                try {
                    for (attempt in 0..2) {
                        if (own != generation || !state.value.online) break
                        try {
                            RemoteClient.request(host, "/v1/command", credential, body)
                            break
                        } catch (
                            error: RemoteHttpException
                        ) {
                            // Only an explicit refusal is safe to repeat: a lost response may
                            // belong to a toggle that the computer has already applied.
                            if (error.status != 429 || attempt == 2) throw error
                            delay(150L * (attempt + 1))
                        }
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    android.util.Log.w(
                        "ONDA",
                        "Remote command ${body.optString("command")} failed (${(error as? RemoteHttpException)?.status ?: "transport"})"
                    )
                    if (own ==
                        generation
                    ) state.update {
                        it.copy(notice = "Não foi possível enviar o comando. Tente novamente.")
                    }
                }
            }
        }
    }

    suspend fun connect(context: Context, address: String, code: String, transferPlayback: Boolean = false) {
        val host = remoteEndpoint(address)
        val attempt = ++connectionAttempts.value
        val paired = RemoteClient.request(host, "/v1/pair", body = JSONObject().put("code", code)
            .put("remember", remoteClientId(context)))
        verifyAttempt(attempt)
        require(paired.optInt("protocol") == 1 && paired.optInt("features") >= 3) {
            "Atualize o ONDA PC para usar a reprodução remota integrada."
        }
        finishConnection(context, host, paired, transferPlayback, attempt)
    }

    fun requestConnectionApproval(context: Context, address: String, transferPlayback: Boolean, openPlayback: Boolean) {
        approvalJob?.cancel()
        approvalJob = scope.launch {
            approvalNotice.value = "Aguardando aceitação"
            try {
                connectByApproval(context, address, transferPlayback)
                if (openPlayback) expandedRequested.value = true
                approvalNotice.value = "Conectado"
                delay(5000)
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (error: Exception) {
                approvalNotice.value = uiExceptionMessage(error, "Não foi possível conectar.")
                delay(5000)
            } finally {
                approvalNotice.value = ""
            }
        }
    }

    private suspend fun connectByApproval(context: Context, address: String, transferPlayback: Boolean) {
        val host = remoteEndpoint(address)
        val attempt = ++connectionAttempts.value
        val requestToken = shareToken()
        val id = libraryShareRequest(host, requestToken, "connect", remember = remoteClientId(context))
            .getJSONObject("connection").getString("id")
        val connection = withTimeoutOrNull(120_000) {
            while (true) {
                verifyAttempt(attempt)
                val result = libraryShareRequest(host, requestToken, "connection").optJSONObject("connection")
                    ?: error("A conexão expirou.")
                check(result.optString("id") == id) { "A conexão expirou." }
                when (result.optString("state")) {
                    "accepted" -> return@withTimeoutOrNull result
                    "declined" -> error("Conexão recusada.")
                }
                delay(1000)
            }
            @Suppress("UNREACHABLE_CODE")
            null
        } ?: error("A conexão expirou.")
        verifyAttempt(attempt)
        finishConnection(context, host, connection, transferPlayback, attempt)
    }

    private suspend fun finishConnection(
        context: Context, host: String, paired: JSONObject, transferPlayback: Boolean, attempt: Long,
    ) {
        val credential = paired.optString("token")
        require(credential.length in 20..128) { "Resposta inválida do PC." }
        val name = paired.optString("name", "ONDA PC").take(80)
        if (pairedDevices.size >= 8) pairedDevices.remove(pairedDevices.keys.first())
        // Discovery can identify a row, but cannot authorize a token at a new endpoint.
        pairedDevices[host] = credential to name
        if (transferPlayback) transferToComputer(context, host, credential, attempt)
        val initial = RemoteClient.request(host, "/v1/state", credential)
        require(initial.optInt("protocol") == 1 && initial.optInt("features") >= 3) {
            "Atualize o ONDA PC para usar o controle remoto."
        }
        verifyAttempt(attempt)
        saveRemoteTrust(initial.optString("device_id"), paired.optString("remember_key"))
        verifyAttempt(attempt)
        activate(context, host, credential, name, initial = initial)
    }

    /** A device-row selection moves active phone playback; pairing alone remains control-only. */
    suspend fun selectDevice(context: Context, address: String, transferPlayback: Boolean? = null, deviceId: String = ""): Boolean {
        val local = JukeboxRuntime.get(context).state.value
        val transfer =
            transferPlayback ?: (!state.value.connected && local.model != null && local.playing && !local.paused)
        return reconnect(context, address, transferPlayback = transfer, deviceId = deviceId)
    }

    suspend fun reconnect(context: Context, address: String, transferPlayback: Boolean = false, deviceId: String = ""): Boolean {
        val host = remoteEndpoint(address)
        val attempt = ++connectionAttempts.value
        val storedId = context.getSharedPreferences("remote_control", 0).let {
            if (it.getString("address", "") == host) it.getString("device_id", "").orEmpty() else ""
        }
        val identity = deviceId.ifBlank { storedId }.remoteDeviceId()
        val cached = pairedDevices[host]
        if (cached != null) {
            val (credential, name) = cached
            val initial = try {
                RemoteClient.request(host, "/v1/state", credential)
            } catch (error: RemoteHttpException) {
                if (error.status !in listOf(401, 410)) throw error
                pairedDevices.remove(host)
                null
            }
            if (initial != null && (identity.isBlank() || initial.optString("device_id") == identity)) {
                require(initial.optInt("protocol") == 1 && initial.optInt("features") >= 3)
                if (transferPlayback) transferToComputer(context, host, credential, attempt)
                val latest = if (transferPlayback) RemoteClient.request(host, "/v1/state", credential) else initial
                verifyAttempt(attempt)
                activate(context, host, credential, name, initial = latest)
                return true
            }
        }
        val remembered = reconnectAuthorizedPc(context, host, identity) ?: return false
        verifyAttempt(attempt)
        finishConnection(context, host, remembered, transferPlayback, attempt)
        return true
    }

    fun forget(address: String, deviceId: String = "") {
        connectionAttempts.value++
        pairedDevices.remove(address)
        val preferences = OndaStore.context.getSharedPreferences("remote_control", 0)
        val savedAddress = preferences.getString("address", "").orEmpty()
        forgetRemoteTrust(deviceId.ifBlank {
            if (savedAddress == address) preferences.getString("device_id", "").orEmpty() else ""
        })
        if (savedAddress == address ||
            (deviceId.isNotBlank() && preferences.getString("device_id", "") == deviceId)
        ) {
            pairedDevices.remove(savedAddress)
            preferences.edit().remove("address").remove("name").remove("device_id").apply()
        }
        if (state.value.address == address || (deviceId.isNotBlank() && state.value.deviceId == deviceId)) disconnect()
    }

    private fun activate(
        context: Context,
        host: String,
        credential: String,
        name: String,
        pauseLocal: Boolean = true,
        initial: JSONObject? = null
    ) {
        poll?.cancel()
        generation++
        endpoint = host
        token = credential
        val deviceId = initial?.optString("device_id").orEmpty().remoteDeviceId()
        state.value = RemotePlaybackState(connected = true, title = "ONDA PC", deviceName = name, address = host, deviceId = deviceId)
        context.getSharedPreferences(
            "remote_control",
            0
        ).edit().putString("address", host).putString("name", name).putString("device_id", deviceId).apply()
        try {
            ContextCompat.startForegroundService(context, Intent(context, RemotePlaybackService::class.java))
        } catch (
            error: Exception
        ) {
            disconnect()
            throw error
        }
        startPolling(initial)
        // Keep the local song and its position, but release local audio and MediaSession.
        if (pauseLocal) {
            JukeboxRuntime.get(context).stopPreservingPosition()
            EffectsPlaybackRuntime.owner?.let {
                it.mediaPauseEffects()
                EffectsPlaybackRuntime.clear(it)
            }
            context.stopService(Intent(context, EffectsPlaybackService::class.java))
        }
    }

    private suspend fun verifyAttempt(attempt: Long) {
        currentCoroutineContext().ensureActive()
        if (attempt != connectionAttempts.value) throw CancellationException("A conexão mudou.")
    }

    val transferring = MutableStateFlow(false)

    private suspend fun handoffState(host: String, credential: String, own: Long): JSONObject {
        check(own == generation) { "A conexão mudou. Tente novamente." }
        val data = RemoteClient.request(host, "/v1/state", credential)
        check(own == generation) { "A conexão mudou. Tente novamente." }
        check(data.optInt("protocol") == 1 && data.optInt("features") >= 4) {
            "Atualize o ONDA PC para transferir a reprodução."
        }
        return data
    }

    private suspend fun awaitHandoff(
        host: String,
        credential: String,
        own: Long,
        id: String,
        status: String,
        expectedPlaying: Boolean? = null
    ): JSONObject = withTimeout(120000) {
        var foreign = 0
        while (true) {
            val data = handoffState(host, credential, own)
            val result = data.optJSONObject("handoff")
            if (result?.optString("id") == id) {
                check(result.optString("status") !in listOf("error", "cancelled")) {
                    "Não foi possível transferir a música. A origem continua disponível."
                }
                val started =
                    status != "started" ||
                        data.optBoolean("ready") && data.optString("track_id") == result.optString("track_id") &&
                        (expectedPlaying != true || data.optBoolean("playing"))
                if (result.optString("status") == status && started) return@withTimeout data
            } else if (result?.optString("status") in listOf("preparing", "ready", "starting", "released")) {
                if (++foreign >= 4) error("Outra transferência está em andamento. Tente novamente.")
            }
            delay(200)
        }
        @Suppress("UNREACHABLE_CODE")
        JSONObject()
    }

    private suspend fun completeHandoff(host: String, credential: String, own: Long, id: String) {
        val command = JSONObject().put("command", "handoff_complete").put("value", JSONObject().put("id", id))
        for (attempt in 0..1) {
            try {
                RemoteClient.request(host, "/v1/command", credential, command)
                break
            } catch (
                cancelled: CancellationException
            ) {
                throw cancelled
            } catch (error: Exception) {
                if (error is RemoteHttpException && error.status != 429) throw error
                if (attempt == 0) delay(150)
            }
        }
        withTimeout(5000) { awaitHandoff(host, credential, own, id, "complete") }
    }

    private suspend fun cancelHandoff(host: String, credential: String, id: String) = withContext(NonCancellable) {
        runCatching {
            RemoteClient.request(
                host,
                "/v1/command",
                credential,
                JSONObject().put("command", "handoff_cancel").put("value", JSONObject().put("id", id))
            )
        }
        Unit
    }

    private suspend fun transferToComputer(context: Context, host: String, credential: String, attempt: Long) {
        check(!transferring.value) { "Aguarde a transferência atual." }
        transferring.value = true
        val own = generation
        val id = java.util.UUID.randomUUID().toString().replace("-", "")
        val owner = currentCoroutineContext().job
        val watcher = scope.launch {
            connectionAttempts.first { it != attempt }
            owner.cancel(CancellationException("A conexão mudou."))
        }
        val local = JukeboxRuntime.get(context)
        val current = local.currentQueueId.value
        try {
            withTimeout(120000) {
                val before = handoffState(host, credential, own)
                val track = local.playbackQueue.value.firstOrNull { it.optString("_queue_id") == current }
                val record = handoffRecord(track)
                suspend fun send(name: String, value: JSONObject) {
                    RemoteClient.request(
                        host,
                        "/v1/command",
                        credential,
                        JSONObject().put("command", name).put("value", value.put("id", id))
                    )
                }
                if (record != null) {
                    send("handoff_prepare", JSONObject().put("record", record))
                } else {
                    val source = track?.optString("_local_source").orEmpty()
                    check(source.isNotBlank()) { "Esta música não pode ser transferida para o computador." }
                    check(before.optInt("features") >= 6) { "Atualize o ONDA PC para receber músicas locais." }
                    sendPlaybackFile(java.io.File(source), host, credential, id)
                }
                awaitHandoff(host, credential, own, id, "ready")
                verifyAttempt(attempt)
                check(local.currentQueueId.value == current) { "A música mudou. Tente novamente." }
                val live = local.state.value
                val playing = live.playing && !live.paused
                send(
                    "handoff_commit",
                    JSONObject().put(
                        "position",
                        local.sessionSeconds(live.model, live.index, live.phase.toDouble())
                    ).put("playing", playing)
                )
                awaitHandoff(host, credential, own, id, "started", playing)
                verifyAttempt(attempt)
                check(local.currentQueueId.value == current) { "A música mudou. Tente novamente." }
                if (before.optInt("features") >= 5) completeHandoff(host, credential, own, id)
                local.stopPreservingPosition()
                expandedRequested.value = true
            }
        } catch (error: Exception) {
            cancelHandoff(host, credential, id)
            if (error is TimeoutCancellationException) throw IllegalStateException(
                "A preparação demorou demais. A música continua no dispositivo de origem.",
                error
            )
            throw error
        } finally {
            watcher.cancel()
            transferring.value = false
        }
    }

    suspend fun transferToPhone(context: Context, prepareOverride: (suspend (JSONObject) -> JSONObject)? = null) {
        check(!transferring.value) { "Aguarde a transferência atual." }
        transferring.value = true
        val own = generation
        val attempt = connectionAttempts.value
        val host = endpoint
        val credential = token
        val id = java.util.UUID.randomUUID().toString().replace("-", "")
        val owner = currentCoroutineContext().job
        val watcher = scope.launch {
            connectionAttempts.first { it != attempt }
            owner.cancel(CancellationException("A conexão mudou."))
        }
        val local = JukeboxRuntime.get(context)
        var startedId = ""
        var imported: java.io.File? = null
        var formerEffects: JSONObject? = null
        try {
            withTimeout(120000) {
                val before = handoffState(host, credential, own)
                val reference = before.optJSONObject("transfer_record")
                val isLocal = reference?.optBoolean("local_file") == true
                var record = if (isLocal) JSONObject().put("title", reference.optString("title"))
                    else handoffRecord(reference) ?: error("Por enquanto, transfira apenas músicas pesquisadas no ONDA.")
                val trackId = before.optString("track_id")
                check(before.optBoolean("ready")) { "A música ainda não está pronta no computador." }
                check(local.playbackQueue.value.size < 5000) { "A fila deste telefone está cheia." }
                val resolved = try {
                    RemoteClient.request(host, "/v1/transfer", credential)
                } catch (
                    error: RemoteHttpException
                ) {
                    if (error.status ==
                        404
                    ) JSONObject() else throw error
                }
                val remoteEffects = if (isLocal) localHandoffEffects(before.optJSONObject("effects")) else null
                val stream = resolved.optJSONObject("model")?.takeIf {
                    resolved.optString("track_id") == trackId &&
                        it.has("_stream")
                }
                val model = if (remoteEffects != null) {
                    val file = resolved.takeIf { it.optString("track_id") == trackId }
                        ?.optJSONObject("local_file").let(::parseLocalHandoffFile)
                        ?: error("Arquivo indisponível no computador.")
                    val localFile = importLocalHandoff(context, file)
                    imported = localFile
                    record = record.put("_local_source", localFile.absolutePath)
                    local.prepareLocalHandoff(localFile.absolutePath, remoteEffects, before)
                } else if (prepareOverride != null) prepareOverride(record) else if (stream != null) {
                    try {
                        local.prepareResolvedHandoff(stream)
                    } catch (
                        cancelled: CancellationException
                    ) {
                        throw cancelled
                    } catch (_: Exception) {
                        local.prepareHandoff(record)
                    }
                } else local.prepareHandoff(record)
                val latest = handoffState(host, credential, own)
                check(latest.optString("track_id") == trackId && latest.optBoolean("ready")) {
                    "A música mudou no computador. Tente novamente."
                }
                if (remoteEffects != null) {
                    check(localHandoffEffects(latest.optJSONObject("effects")).toString() == remoteEffects.toString()) {
                        "Os efeitos mudaram no computador. Tente novamente."
                    }
                }
                check(local.playbackQueue.value.size < 5000) { "A fila deste telefone está cheia." }
                val needsAck = before.optInt("features") >= 5
                RemoteClient.request(
                    host,
                    "/v1/command",
                    credential,
                    JSONObject().put(
                        "command",
                        "handoff_release"
                    ).put("value", JSONObject().put("id", id).put("track_id", trackId).put("ack_required", needsAck))
                )
                val released = awaitHandoff(host, credential, own, id, "released").getJSONObject("handoff")
                if (remoteEffects != null) {
                    formerEffects = local.effects.value
                    local.effects.value = remoteEffects
                }
                local.startHandoff(
                    record,
                    model,
                    released.optDouble("position", 0.0),
                    released.optBoolean("playing"),
                    deferRemoteDisconnect = true
                )
                startedId = local.currentQueueId.value
                if (released.optBoolean("playing")) local.awaitHandoffAudio()
                if (needsAck) completeHandoff(host, credential, own, id)
                watcher.cancel()
                disconnect()
                if (isLocal) local.finishLocalHandoff(startedId)
                localExpandedRequested.value = true
            }
        } catch (error: Exception) {
            if (startedId.isNotBlank() && local.currentQueueId.value == startedId) local.stopPreservingPosition()
            formerEffects?.let { local.effects.value = it }
            if (startedId.isBlank()) imported?.delete()
            cancelHandoff(host, credential, id)
            if (error is TimeoutCancellationException) throw IllegalStateException(
                "A preparação demorou demais. A música continua no dispositivo de origem.",
                error
            )
            throw error
        } finally {
            watcher.cancel()
            transferring.value = false
        }
    }

    fun startPolling(initial: JSONObject? = null) {
        if (initial == null && poll?.isActive == true) return
        poll?.cancel()
        val own = generation
        val host = endpoint
        val credential = token
        if (!state.value.connected) return
        poll = scope.launch {
            var failedSince = 0L
            var first = initial
            var failures = 0
            while (isActive && own == generation) {
                try {
                    val data = first?.also { first = null } ?: RemoteClient.request(host, "/v1/state", credential)
                    if (own != generation) break
                    require(data.optInt("protocol") == 1 && data.optInt("features") >= 3)
                    val previous = state.value
                    val artId = data.optString("artwork_id").takeIf { it.matches(Regex("[a-f0-9]{24}")) }.orEmpty()
                    val effects = data.optJSONObject("effects") ?: JSONObject()
                    val jukebox = data.optJSONObject("jukebox") ?: JSONObject()
                    val search = data.optJSONObject("search") ?: JSONObject()
                    val searchRows = search.optJSONArray("rows")
                    state.value = previous.copy(
                        effects = RemoteEffects(
                            effects.optBoolean("enabled"),
                            effects.optInt("speed", 85),
                            effects.optInt("reverb", 25),
                            effects.optBoolean("keep_pitch")
                        ),
                        jukebox = RemoteJukebox(
                            jukebox.optDouble("variation", 20.0).toFloat(),
                            jukebox.optDouble("smooth", 50.0).toFloat(),
                            jukebox.optBoolean("normal", true)
                        ),
                        effectsPending = data.optBoolean("effects_pending"), searchBusy = search.optBoolean("busy"),
                        searchRows = (0 until (searchRows?.length() ?: 0).coerceAtMost(100)).mapNotNull {
                            searchRows?.optJSONObject(it)?.let(::readTrack)
                        },
                        searchMessage = search.optString("message"), searchBatch = search.optString("batch"),
                        deviceName = data.optString("device_name", previous.deviceName).take(80),
                        shuffle = data.optBoolean("shuffle"), repeat = data.optString("repeat", "Desativada"),
                        lyrics = if (previous.trackId == data.optString("track_id")) previous.lyrics else emptyList(),
                        lyricsRevision = if (previous.trackId ==
                            data.optString("track_id")
                        ) previous.lyricsRevision else "",
                        online = true,
                        title = data.optString(
                            "title"
                        ),
                        artist = data.optString("artist"), album = data.optString("album"),
                        trackId = data.optString("track_id"), position = data.optDouble("position", 0.0).safeSeconds(),
                        duration = data.optDouble(
                            "duration",
                            0.0
                        ).safeSeconds(),
                        playing = data.optBoolean("playing"), ready = data.optBoolean("ready"),
                        busy = data.optBoolean("busy"),
                        speed =
                        data.optDouble("speed", 1.0).takeIf { it.isFinite() && it in 0.5..1.5 }?.toFloat() ?: 1f,
                        volume = data.optInt("volume", 80).coerceIn(0, 100), receivedAt = SystemClock.elapsedRealtime(),
                        artworkId = artId,
                        artwork = if (artId ==
                            previous.artworkId
                        ) previous.artwork else null,
                        artworkUrl = data.optString("cover_url").takeIf {
                            it.startsWith("https://")
                        }.orEmpty(),
                        notice = "",
                    )
                    failedSince = 0L
                    failures = 0
                    val lyricsRevision = data.optString("lyrics_revision")
                    if (lyricsRevision.isNotBlank() && state.value.lyricsRevision != lyricsRevision) {
                        try {
                            val document = RemoteClient.request(host, "/v1/lyrics", credential)
                            ensureActive()
                            if (own == generation && document.optString("track_id") == state.value.trackId &&
                                document.optString("revision") == lyricsRevision
                            ) {
                                val lines = readRemoteLyrics(document)
                                state.update { it.copy(lyrics = lines, lyricsRevision = lyricsRevision) }
                            }
                        } catch (
                            cancelled: CancellationException
                        ) {
                            throw cancelled
                        } catch (error: Exception) {
                            if (error is RemoteHttpException &&
                                error.status in listOf(401, 410)
                            ) throw error
                        }
                    }
                    if (artId.isNotBlank() && state.value.artwork == null) {
                        val bytes = runCatching { RemoteClient.artwork(host, credential, artId) }.getOrNull()
                        ensureActive()
                        if (own == generation && state.value.artworkId == artId &&
                            bytes != null
                        ) state.update { it.copy(artwork = bytes) }
                    }
                    if (state.value.queueRevision != data.optLong("queue_revision", -1)) {
                        try {
                            loadQueue(own, reset = true)
                        } catch (
                            cancelled: CancellationException
                        ) {
                            throw cancelled
                        } catch (error: Exception) {
                            if (error is RemoteHttpException && error.status in listOf(401, 410)) throw error
                            if (own ==
                                generation
                            ) state.update {
                                it.copy(notice = "Não foi possível atualizar a fila. Tentando novamente…")
                            }
                        }
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    if (own != generation) break
                    if (error is RemoteHttpException &&
                        error.status in listOf(401, 410)
                    ) {
                        disconnect(
                            if (error.status ==
                                410
                            ) "Controle remoto desativado no PC." else "Conecte novamente com o código exibido no PC."
                        )
                        break
                    }
                    val now = SystemClock.elapsedRealtime()
                    if (failedSince == 0L) failedSince = now
                    state.update {
                        it.copy(
                            online = false,
                            position = it.positionAt(now),
                            receivedAt = now,
                            notice = "Conexão perdida. Verifique o PC e a rede Wi-Fi ou conecte novamente."
                        )
                    }
                    failures++
                    if (failures >= 2 ||
                        now - failedSince >= 8000
                    ) {
                        disconnect("Conexão encerrada. Conecte novamente ao ONDA PC.")
                        break
                    }
                }
                delay(750)
            }
        }
    }

    private fun Double.safeSeconds(): Double = if (isFinite()) coerceIn(0.0, 86400.0) else 0.0

    private suspend fun loadQueue(own: Long, reset: Boolean) = queueMutex.withLock {
        if (own != generation || !state.value.connected) return@withLock
        val before = state.value
        val offset = if (reset) 0 else before.queue.size
        state.update { it.copy(queueLoading = true) }
        try {
            val data = RemoteClient.request(endpoint, "/v1/queue?offset=$offset", token)
            if (own != generation) return@withLock
            val revision = data.optLong("revision", -1)
            if (!reset && revision != before.queueRevision) return@withLock
            val rows = data.optJSONArray("rows")
            val page = (0 until (rows?.length() ?: 0)).mapNotNull { index ->
                val row = rows?.optJSONObject(index) ?: return@mapNotNull null
                val id = row.optString("id").takeIf { it.isNotBlank() && it.length <= 128 } ?: return@mapNotNull null
                readTrack(row)
            }
            state.update {
                it.copy(
                    queue = if (reset) page else (before.queue + page).distinctBy { row ->
                        row.id
                    },
                    queueRevision = revision,
                    queueTotal = data.optInt("total").coerceIn(0, 5000)
                )
            }
        } finally {
            if (own == generation) state.update { it.copy(queueLoading = false) }
        }
    }

    fun loadMore() {
        val own = generation
        if (!state.value.online || state.value.queueLoading || state.value.queue.size >= state.value.queueTotal) return
        scope.launch { runCatching { loadQueue(own, reset = false) } }
    }

    private fun readTrack(row: JSONObject): RemoteQueueTrack = RemoteQueueTrack(
        row.optString("id"),
        row.optString("title"),
        row.optString("artist"),
        row.optDouble("duration", 0.0).safeSeconds(),
        row.optString("cover").takeIf {
            it.startsWith("https://")
        }.orEmpty(),
        row.optString("preparation"),
        row.optInt("recent_rank", -1)
    )

    fun effects(key: String, value: Any) = command("effects", JSONObject().put(key, value))
    fun clearSearch() {
        command("search_cancel")
        state.update { it.copy(searchBusy = false, searchRows = emptyList(), searchMessage = "", searchBatch = "") }
    }
    fun jukebox(key: String, value: Any) = command("jukebox", JSONObject().put(key, value))

    fun moveQueue(id: String, delta: Int) {
        val rows = state.value.queue
        val index = rows.indexOfFirst { it.id == id }
        if (index < 0) return
        val target = rows.getOrNull(index + delta) ?: return
        command("queue_move_to", target.id, id)
    }

    fun command(name: String, value: Any? = null, trackId: String? = null) {
        if (!state.value.online) return
        val body = JSONObject().put("command", name)
        if (value != null) body.put("value", value)
        if (trackId != null) body.put("track_id", trackId)
        if (!commands.trySend(generation to body).isSuccess) {
            state.update { it.copy(notice = "Aguarde o comando anterior.") }
            return
        }
        val now = SystemClock.elapsedRealtime()
        if (name == "effects" && value is JSONObject) state.update {
            val before = it.effects
            it.copy(
                effects = before.copy(
                    enabled = value.optBoolean("enabled", before.enabled),
                    speed = value.optInt("speed", before.speed),
                    reverb = value.optInt("reverb", before.reverb),
                    keepPitch = value.optBoolean("keep_pitch", before.keepPitch)
                )
            )
        }
        if (name == "jukebox" && value is JSONObject) state.update {
            val before = it.jukebox
            it.copy(
                jukebox = before.copy(
                    variation = value.optDouble("variation", before.variation.toDouble()).toFloat(),
                    smooth = value.optDouble("smooth", before.smooth.toDouble()).toFloat(),
                    normal = value.optBoolean("normal", before.normal)
                )
            )
        }
        if (name == "play" || name == "pause" || name == "toggle") state.update {
            it.copy(
                playing = if (name ==
                    "toggle"
                ) !it.playing else name == "play",
                position = it.positionAt(now),
                receivedAt = now
            )
        }
        if (name == "seek" && trackId == state.value.trackId && value is Number) state.update {
            it.copy(position = value.toDouble().coerceIn(0.0, it.duration.coerceAtLeast(0.0)), receivedAt = now)
        }
    }

    fun toggle() = command("toggle")
    fun seek(seconds: Double) {
        val current = state.value
        if (!current.online || !current.ready || current.trackId.isBlank() || !seconds.isFinite()) return
        command("seek", seconds.coerceIn(0.0, current.duration.coerceAtLeast(0.0)), current.trackId)
    }

    fun setVolume(value: Int) {
        if (!state.value.online) return
        val volume = value.coerceIn(0, 100)
        state.update { it.copy(volume = volume) }
        command("volume", volume)
    }

    fun disconnect(notice: String = "") {
        connectionAttempts.value++
        generation++
        poll?.cancel()
        poll = null
        token = ""
        endpoint = ""
        state.value = RemotePlaybackState(notice = notice)
        expandedRequested.value = false
        // The service stops itself after publishing its mandatory foreground notification.
        // Stopping a pending start here can trigger Android's foreground-service timeout.
    }
}
