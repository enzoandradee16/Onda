package br.com.onda.mobile

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

@Composable
internal fun FolderLibraryPage(vm: OndaViewModel, onEdit: (Uri) -> Unit) {
    val context = LocalContext.current
    val store = remember(context) { context.getSharedPreferences("folder-library", 0) }
    var folders by remember(store) { mutableStateOf(store.getStringSet("folders", emptySet()).orEmpty().toList().sorted()) }
    var rows by remember { mutableStateOf(emptyList<JSONObject>()) }
    var query by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var revision by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(false) }
    var receiving by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val connected by RemotePlaybackRuntime.connectedState.collectAsStateWithLifecycle()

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
    val destination = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) scope.launch {
            receiving = true
            try {
                val count = RemotePlaybackRuntime.receiveLibrary(context, uri)
                val saved = runCatching { addFolder(uri) }.isSuccess
                notice = "${count} faixas recebidas."
                if (!saved) notice += " Não foi possível adicionar a pasta à biblioteca."
                revision++
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (error: Exception) {
                notice = uiExceptionMessage(error, "Não foi possível receber os arquivos")
            } finally {
                receiving = false
            }
        }
    }
    LaunchedEffect(folders, revision) {
        loading = true
        rows = emptyList()
        try {
            rows = withContext(Dispatchers.IO) {
                folders.flatMap { folder ->
                    playlistInventory(context, Uri.parse(folder), JSONArray()) { ensureActive() }.objects()
                }.filter { it.optString("filename").substringAfterLast('.').lowercase() in setOf("mp3", "m4a", "flac", "wav", "ogg", "opus", "aac") }
                    .distinctBy { it.optString("path") }
                    .sortedBy { it.optString("title").lowercase() }
            }
        } catch (cancel: CancellationException) {
            throw cancel
        } catch (error: Exception) {
            notice = uiExceptionMessage(error, "Não foi possível carregar a biblioteca")
        } finally {
            loading = false
        }
    }
    val shown = remember(rows, query) {
        val term = query.trim()
        if (term.isEmpty()) rows else rows.filter { row ->
            listOf(row.optString("title"), row.stringList("artists"), row.optString("album"), row.optString("filename"))
                .any { it.contains(term, ignoreCase = true) }
        }
    }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { picker.launch(null) }) { UiText("Adicionar pasta") }
            OutlinedButton(onClick = { revision++ }, enabled = !loading) { UiText("Atualizar") }
        }
        OutlinedButton(onClick = { destination.launch(null) }, enabled = connected && !receiving) {
            UiText(if (receiving) "Recebendo do PC…" else "Receber do PC")
        }
        if (notice.isNotBlank()) UiText(notice)
        OutlinedTextField(query, { query = it }, Modifier.fillMaxWidth(), label = { UiText("Buscar na biblioteca") }, singleLine = true)
        if (loading || receiving) LinearProgressIndicator(Modifier.fillMaxWidth())
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(folders, key = { "folder:$it" }) { folder ->
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text(Uri.parse(folder).lastPathSegment.orEmpty(), Modifier.weight(1f), maxLines = 1)
                    TextButton(onClick = { save(folders - folder) }) { UiText("Remover pasta") }
                }
            }
            items(shown, key = { it.optString("path") }) { row ->
                val uri = Uri.parse(row.getString("path"))
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(10.dp)) {
                        Text(row.optString("title"), maxLines = 1)
                        Text(listOf(row.stringList("artists"), row.optString("album")).filter(String::isNotBlank).joinToString(" · "), maxLines = 1)
                        Row {
                            TextButton(onClick = {
                                vm.importLocal(uri, "audio", dialog = true) { file ->
                                    vm.jukebox.enqueueAll(
                                        listOf(JSONObject(row.toString()).put("_local_source", file.absolutePath)),
                                        manual = true,
                                        playNow = true
                                    )
                                }
                            }) { UiText("Reproduzir") }
                            TextButton(onClick = { onEdit(uri) }) { UiText("Editar") }
                        }
                    }
                }
            }
        }
    }
}
