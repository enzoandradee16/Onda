package br.com.onda.mobile

import android.content.Intent
import android.net.Uri
import android.media.MediaMetadataRetriever
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun FolderLibraryPage(vm: OndaViewModel, sharing: LibraryShareController, onEdit: (Uri) -> Unit) {
    val context = LocalContext.current
    val libraryCache = remember(context) { FolderLibraryCache(File(context.filesDir, "folder-library")) }
    val store = remember(context) { context.getSharedPreferences("folder-library", 0) }
    var folders by remember(store) { mutableStateOf(store.getStringSet("folders", emptySet()).orEmpty().toList().sorted()) }
    var rows by remember { mutableStateOf(emptyList<JSONObject>()) }
    var query by remember(store) { mutableStateOf(store.getString("query", "").orEmpty()) }
    var duration by remember(store) { mutableIntStateOf(store.getInt("durationFilter", 0)) }
    var modified by remember(store) { mutableIntStateOf(store.getInt("modifiedFilter", 0)) }
    var sort by remember(store) { mutableStateOf(store.getString("sort", "Título").orEmpty()) }
    var descending by remember(store) { mutableStateOf(store.getBoolean("descending", false)) }
    var view by remember(store) { mutableStateOf(store.getString("view", "Lista").orEmpty()) }
    var cardSize by remember(store) { mutableStateOf(store.getString("cardSize", "Médio").orEmpty()) }
    val grid = view == "Grade"
    val coverSize = when (cardSize) { "Pequeno" -> 40.dp; "Grande" -> 76.dp; else -> 56.dp }
    val gridWidth = when (cardSize) { "Pequeno" -> 140.dp; "Grande" -> 240.dp; else -> 180.dp }
    var filterDialog by remember { mutableStateOf(false) }
    var notice by remember { mutableStateOf("") }
    var revision by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(false) }
    var devices by remember { mutableStateOf(false) }
    var libraryMenu by remember { mutableStateOf(false) }
    var loadedRevision by remember { mutableIntStateOf(0) }
    var loadedReceivedRevision by remember { mutableIntStateOf(sharing.receivedRevision) }
    val nearby = sharing.nearby
    var recipient by remember { mutableStateOf<PlaybackDevice?>(null) }
    var showRecipients by remember { mutableStateOf(false) }
    LaunchedEffect(nearby) {
        if (recipient !in nearby) recipient = nearby.firstOrNull()
    }

    fun save(updated: List<String>) {
        folders = updated
        store.edit().putStringSet("folders", updated.toSet()).apply()
    }

    fun addFolder(uri: Uri) {
        val resolver = context.contentResolver
        val read = Intent.FLAG_GRANT_READ_URI_PERMISSION
        runCatching {
            resolver.takePersistableUriPermission(uri, read or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        }.recoverCatching {
            resolver.takePersistableUriPermission(uri, read)
        }.getOrThrow()
        save((folders + uri.toString()).distinct())
    }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            runCatching { addFolder(uri) }.onFailure {
                notice = uiExceptionMessage(it, "Não foi possível guardar o acesso à pasta")
            }
        }
    }
    LaunchedEffect(folders, revision, sharing.receivedRevision) {
        loading = true
        val refresh = revision != loadedRevision || sharing.receivedRevision != loadedReceivedRevision
        try {
            rows = withContext(Dispatchers.IO) {
                val loaded = folders.flatMap { folder ->
                    ensureActive()
                    val cached = if (refresh) null else libraryCache.readIndex(folder)?.let { raw ->
                        runCatching {
                            val snapshot = JSONObject(raw)
                            require(snapshot.getInt("version") == 1 && snapshot.getString("folder") == folder)
                            snapshot.getJSONArray("rows").objects().also { cachedRows ->
                                require(cachedRows.all { it.optString("path").isNotBlank() &&
                                    it.optString("_folder_uri") == folder && it.optString("_library_revision").isNotBlank() })
                            }
                        }.getOrNull()
                    }
                    cached ?: run {
                        val generation = UUID.randomUUID().toString()
                        val found = playlistInventory(context, Uri.parse(folder), JSONArray()) { ensureActive() }
                            .objects().filter { isLibraryAudio(it.optString("filename")) }
                            .onEach { it.put("_folder_uri", folder).put("_library_revision", generation) }
                        ensureActive()
                        libraryCache.writeIndex(folder, JSONObject().put("version", 1).put("folder", folder)
                            .put("rows", JSONArray(found)).toString())
                        libraryCache.discardArtwork(folder)
                        found
                    }
                }.distinctBy { it.optString("path") }.sortedBy { it.optString("title").lowercase() }
                ensureActive()
                libraryCache.retainFolders(folders)
                loaded
            }
            loadedRevision = revision
            loadedReceivedRevision = sharing.receivedRevision
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (error: Exception) {
            notice = uiExceptionMessage(error, "Não foi possível carregar a biblioteca")
        } finally {
            loading = false
        }
    }
    val shown = remember(rows, query, duration, modified, sort, descending) {
        val term = query.trim()
        val days = listOf(0, 7, 30, 90).getOrElse(modified) { 0 }
        val cutoff = System.currentTimeMillis() - days * 86_400_000L
        val filtered = rows.filter { row ->
            val seconds = row.optDouble("duration", 0.0)
            val durationMatches = when (duration) {
                1 -> seconds > 0 && seconds < 180
                2 -> seconds >= 180 && seconds < 360
                3 -> seconds >= 360
                else -> true
            }
            durationMatches && (days == 0 || row.optLong("modified_ms") >= cutoff) && (term.isEmpty() ||
                listOf(row.optString("title"), row.stringList("artists"), row.optString("album"), row.optString("filename"), row.optString("genre"))
                    .any { it.contains(term, ignoreCase = true) })
        }
        val comparator = when (sort) {
            "Artista" -> compareBy<JSONObject> { it.stringList("artists").lowercase() }
            "Álbum" -> compareBy { it.optString("album").lowercase() }
            "Duração" -> compareBy { it.optDouble("duration", Double.MAX_VALUE) }
            "Data de modificação" -> compareBy { it.optLong("modified_ms") }
            else -> compareBy { it.optString("title").lowercase() }
        }
        filtered.sortedWith(if (descending) comparator.reversed() else comparator)
    }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            UiText("Biblioteca local", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
            Box {
                IconButton(onClick = { libraryMenu = true }) {
                    OndaIcon("more", "Mais ações", Modifier.size(24.dp))
                }
                DropdownMenu(expanded = libraryMenu, onDismissRequest = { libraryMenu = false }) {
                    DropdownMenuItem(text = { UiText("Adicionar pasta") }, onClick = {
                        libraryMenu = false
                        picker.launch(null)
                    })
                    DropdownMenuItem(text = { UiText("Atualizar") }, enabled = !loading, onClick = {
                        libraryMenu = false
                        revision++
                    })
                    DropdownMenuItem(text = { UiText("Dispositivos") }, onClick = {
                        libraryMenu = false
                        devices = true
                    })
                    DropdownMenuItem(text = {
                        val chosen = recipient
                        if (chosen != null) Text(chosen.name) else UiText("Escolher dispositivo")
                    }, enabled = nearby.isNotEmpty() && !sharing.busy, onClick = {
                        libraryMenu = false
                        showRecipients = true
                    })
                }
                DropdownMenu(expanded = showRecipients, onDismissRequest = { showRecipients = false }) {
                    nearby.forEach { device ->
                        DropdownMenuItem(text = { Text(device.name) }, onClick = {
                            recipient = device
                            showRecipients = false
                        })
                    }
                }
            }
        }
        if (devices) PlaybackDevicesSheet(openPlaybackOnConnect = false) { devices = false }
        if (notice.isNotBlank()) UiText(notice)
        val durations = listOf("Qualquer duração", "Menos de 3 min", "De 3 a menos de 6 min", "6 min ou mais")
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedTextField(query, {
                query = it
                store.edit().putString("query", it).apply()
            }, Modifier.weight(1f), label = { UiText("Buscar na biblioteca") }, singleLine = true)
            TextButton(onClick = { filterDialog = true }) {
                val count = listOf(duration, modified).count { it > 0 }
                UiText(if (count == 0) "Filtros" else translateUi("Filtros") + " · $count")
            }
        }
        if (filterDialog) AlertDialog(
            onDismissRequest = { filterDialog = false },
            title = { UiText("Filtros") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Select("Visualização", view, listOf("Lista", "Grade")) {
                        view = it
                        store.edit().putString("view", it).apply()
                    }
                    Select("Tamanho dos cards", cardSize, listOf("Pequeno", "Médio", "Grande")) {
                        cardSize = it
                        store.edit().putString("cardSize", it).apply()
                    }
                    val dates = listOf("Qualquer data", "Últimos 7 dias", "Últimos 30 dias", "Últimos 90 dias")
                    Select("Ordenar por", sort, listOf("Título", "Artista", "Álbum", "Duração", "Data de modificação")) {
                        sort = it
                        store.edit().putString("sort", it).apply()
                    }
                    Select("Ordem", if (descending) "Decrescente" else "Crescente", listOf("Crescente", "Decrescente")) {
                        descending = it == "Decrescente"
                        store.edit().putBoolean("descending", descending).apply()
                    }
                    Select("Duração", durations.getOrElse(duration) { durations.first() }, durations) {
                        duration = durations.indexOf(it)
                        store.edit().putInt("durationFilter", duration).apply()
                    }
                    Select("Data de modificação", dates.getOrElse(modified) { dates.first() }, dates) {
                        modified = dates.indexOf(it)
                        store.edit().putInt("modifiedFilter", modified).apply()
                    }
                }
            },
            confirmButton = { TextButton(onClick = { filterDialog = false }) { UiText("Pronto") } }
        )
        if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        LazyVerticalGrid(
            columns = if (grid) GridCells.Adaptive(gridWidth) else GridCells.Fixed(1),
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            items(folders, key = { "folder:$it" }, span = { GridItemSpan(maxLineSpan) }) { folder ->
                val uri = remember(folder) { Uri.parse(folder) }
                val fallback = uri.lastPathSegment.orEmpty().substringAfter(':').substringAfterLast('/')
                val folderName by produceState(fallback.ifBlank { translateUi("Pasta") }, uri) {
                    val name = withContext(Dispatchers.IO) {
                        runCatching { androidx.documentfile.provider.DocumentFile.fromTreeUri(context, uri)?.name }.getOrNull()
                    }
                    if (!name.isNullOrBlank()) value = name
                }
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text(folderName, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    TextButton(onClick = { save(folders - folder) }) { UiText("Remover pasta") }
                }
            }
            items(shown, key = { it.optString("path") }) { row ->
                val uri = Uri.parse(row.getString("path"))
                Card(Modifier.fillMaxWidth(), border = BorderStroke(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.25f))) {
                    Column(Modifier.padding(if (cardSize == "Pequeno") 8.dp else 12.dp)) {
                        val artworkVersion = row.optString("_library_revision")
                        val artwork by produceState(JSONObject(), uri, artworkVersion) {
                            value = withContext(Dispatchers.IO) {
                                try {
                                    val image = libraryCache.artwork(row.optString("_folder_uri"), uri.toString(), artworkVersion) {
                                        val retriever = MediaMetadataRetriever()
                                        try {
                                            retriever.setDataSource(context, uri)
                                            retriever.embeddedPicture
                                        } finally {
                                            retriever.release()
                                        }
                                    }
                                    JSONObject().put("record", JSONObject().put("cover_url", image?.let { Uri.fromFile(it).toString() }.orEmpty()))
                                } catch (cancel: CancellationException) {
                                    throw cancel
                                } catch (_: Exception) {
                                    JSONObject()
                                }
                            }
                        }
                        val details: @Composable () -> Unit = {
                            Column {
                                Text(row.optString("title"), style = MaterialTheme.typography.titleMedium, minLines = 2, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                Text(listOf(row.stringList("artists"), row.optString("album"), row.optString("filename").substringAfterLast('.', "").uppercase())
                                    .filter(String::isNotBlank).joinToString(" · "), style = MaterialTheme.typography.bodySmall, minLines = 1, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                        if (grid) {
                            EffectsArtwork(artwork, Modifier.fillMaxWidth().aspectRatio(1f), fullResolution = true)
                            Spacer(Modifier.height(8.dp))
                            details()
                        } else {
                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                EffectsArtwork(artwork, Modifier.size(coverSize), fullResolution = true)
                                Box(Modifier.weight(1f)) { details() }
                            }
                        }
                        FlowRow(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(0.dp)) {
                            TextButton(onClick = {
                                vm.importLocal(uri, "audio", dialog = true) { file ->
                                    vm.jukebox.enqueueAll(
                                        listOf(JSONObject(row.toString()).put("_local_source", file.absolutePath)),
                                        manual = true,
                                        playNow = true
                                    )
                                }
                            }) { UiText("Reproduzir") }
                            TextButton(onClick = {
                                vm.importLocal(uri, "audio", dialog = true) { file ->
                                    vm.jukebox.enqueueAll(
                                        listOf(JSONObject(row.toString()).put("_local_source", file.absolutePath)),
                                        manual = true
                                    )
                                }
                            }) { UiText("Adicionar à fila") }
                            var trackMenu by remember(uri) { mutableStateOf(false) }
                            Box {
                                IconButton(onClick = { trackMenu = true }) {
                                    OndaIcon("more", "Mais ações", Modifier.size(22.dp))
                                }
                                DropdownMenu(expanded = trackMenu, onDismissRequest = { trackMenu = false }) {
                                    DropdownMenuItem(text = { UiText("Editar") }, onClick = {
                                        trackMenu = false
                                        onEdit(uri)
                                    })
                                    DropdownMenuItem(text = { UiText("Enviar ao PC") },
                                        enabled = recipient != null && !sharing.busy, onClick = {
                                            trackMenu = false
                                            recipient?.let { sharing.send(it, uri, row.optString("filename")) }
                                        })
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
