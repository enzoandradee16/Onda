package br.com.onda.mobile

import androidx.compose.ui.draw.clip

import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

@Composable internal fun BatchMetadataEditor(vm: OndaViewModel, initialSources: List<String>, close: () -> Unit) {
    val busy by vm.busy.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    var sources by rememberSaveable { mutableStateOf(ArrayList(initialSources.distinct())) }
    var excluded by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var names by remember { mutableStateOf(emptyMap<String, String>()) }
    var includeSubfolders by rememberSaveable { mutableStateOf(true) }
    var showEditor by rememberSaveable { mutableStateOf(false) }
    var filter by rememberSaveable { mutableStateOf("") }
    val fileScroll = rememberLazyListState()
    val editorScroll = rememberScrollState()
    val excludedSet = remember(excluded) { excluded.toHashSet() }
    val targets = remember(sources, excludedSet) { sources.filterNot(excludedSet::contains) }
    var folderScan by remember { mutableStateOf<Job?>(null) }
    var selected by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var fields by rememberSaveable(
        stateSaver = androidx.compose.runtime.saveable.Saver<Map<String, String>, String>(save = {
            JSONObject(it).toString()
        }, restore = { raw ->
            val obj = JSONObject(raw)
            obj.keys().asSequence().associateWith { obj.getString(it) }
        })
    ) { mutableStateOf(mapOf<String, String>()) }
    val pasteAvailable = rememberMetadataPasteAvailable()
    var transferPath by rememberSaveable { mutableStateOf("") }
    var transferCover by rememberSaveable { mutableStateOf("") }
    var recognized by remember { mutableStateOf(JSONObject()) }
    var cover by rememberSaveable { mutableStateOf("") }
    var removeCovers by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var overwrite by rememberSaveable { mutableStateOf(false) }
    var preparing by remember { mutableStateOf(false) }
    var summary by rememberSaveable { mutableStateOf("") }
    var actions by rememberSaveable { mutableStateOf("{}") }
    val locked = busy || preparing || folderScan != null
    fun replaceSources(files: List<String>, displayNames: Map<String, String> = emptyMap()) {
        sources = ArrayList(files.distinct())
        removeCovers = arrayListOf()
        excluded = arrayListOf()
        names = displayNames
        filter = ""
        recognized = JSONObject()
        summary = ""
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        if (uris.isNotEmpty()) {
            uris.forEach { uri ->
                runCatching {
                    OndaStore.context.contentResolver.takePersistableUriPermission(
                        uri,
                        Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                    )
                }
                    .onFailure {
                        runCatching {
                            OndaStore.context.contentResolver.takePersistableUriPermission(
                                uri,
                                Intent.FLAG_GRANT_READ_URI_PERMISSION
                            )
                        }
                    }
            }
            replaceSources(uris.map(Uri::toString))
        }
    }
    val folderPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { tree ->
        if (tree != null) {
            val recursive = includeSubfolders
            folderScan = scope.launch {
                try {
                    val files = withContext(Dispatchers.IO) {
                        val resolver = OndaStore.context.contentResolver
                        val read = Intent.FLAG_GRANT_READ_URI_PERMISSION
                        runCatching {
                            resolver.takePersistableUriPermission(tree, read or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                        }.recoverCatching {
                            resolver.takePersistableUriPermission(tree, read)
                        }.getOrThrow()
                        batchFolderFiles(tree, recursive)
                    }
                    replaceSources(files.keys.toList(), files)
                } catch (error: Exception) {
                    if (error is kotlinx.coroutines.CancellationException) throw error
                    vm.showNotice("Abrir pasta", uiExceptionMessage(error, "Escolha uma pasta de músicas acessível."))
                } finally {
                    folderScan = null
                }
            }
        }
    }
    LaunchedEffect(sources) {
        if (sources.all(names::containsKey)) return@LaunchedEffect
        val known = names
        val snapshot = sources
        val resolved = withContext(Dispatchers.IO) {
            snapshot.associateWith { value ->
                ensureActive()
                known[value] ?: runCatching { localAudioItem(Uri.parse(value)).title }
                    .getOrDefault(Uri.parse(value).lastPathSegment.orEmpty())
            }
        }
        names = resolved
    }
    val pickCover =
        rememberImageSourcePicker { uri ->
            vm.importLocal(uri, "batch-cover", dialog = true) { file ->
                if (cover.isNotBlank()) File(cover).delete()
                cover =
                    file.absolutePath
            }
        }
    DisposableEffect(Unit) {
        onDispose {
            listOf(cover, transferPath, transferCover).filter { it.isNotBlank() }.forEach { File(it).delete() }
        }
    }
    fun copyTags() {
        val first = targets.firstOrNull() ?: return
        vm.importLocal(Uri.parse(first), "tag-copy", dialog = false) { file ->
            val output = MetadataClipboard.newCopyFile()
            val tags = JSONObject()
            selected.forEach { key ->
                val value = fields[key].orEmpty()
                tags.put(
                    key,
                    if (key ==
                        "artists"
                    ) JSONArray(value.split(';').map { it.trim() }.filter { it.isNotEmpty() }) else value
                )
            }
            val request = JSONObject().put(
                "source",
                file.absolutePath
            ).put("record", tags).put("temporary_source", true)
                .put("clipboard_path", output.absolutePath).put("base_transfer_path", transferPath).put(
                    "cover_path",
                    if (cover ==
                        transferCover
                    ) "" else cover
                )
            vm.operation("audio_tags_copy", request, dialog = false) { result ->
                MetadataClipboard.publish(result.getString("clipboard_path"))
            }
        }
    }
    fun pasteTags() {
        runCatching {
            val draft = MetadataClipboard.draft()
            vm.operation(
                "audio_tags_paste",
                JSONObject().put("clipboard_path", draft.absolutePath),
                dialog = false
            ) { result ->
                if (result.optBoolean("cancelled")) return@operation
                val tags = result.getJSONObject("record")
                fields =
                    fields +
                    tags.keys().asSequence().associateWith { key ->
                        if (key ==
                            "artists"
                        ) tags.getJSONArray(key).let { a ->
                            (0 until a.length()).joinToString("; ") { a.getString(it) }
                        } else tags.getString(key)
                    }
                selected = ArrayList((selected + tags.keys().asSequence().toList()).distinct())
                if (transferPath.isNotBlank()) File(transferPath).delete()
                transferPath = result.getString("tag_transfer_path")
                if (result.optString("cover_path").isNotBlank()) {
                    if (cover.isNotBlank()) File(cover).delete()
                    cover = result.getString("cover_path")
                    transferCover = cover
                } else transferCover = ""
            }
        }.onFailure {
            vm.showNotice("Colar tags", uiExceptionMessage(it, "Copie as tags de uma música no ONDA primeiro."))
        }
    }
    fun recognizeNames() {
        if (locked) return
        preparing = true
        val snapshot = targets
        scope.launch {
            try {
                val entries = withContext(Dispatchers.IO) {
                    snapshot.map { value ->
                        JSONObject().put(
                            "identity",
                            value
                        ).put(
                            "filename",
                            localAudioItem(Uri.parse(value)).title
                        ).put("record", localMetadataHint(Uri.parse(value)))
                    }
                }
                vm.operation(
                    "audio_name_lookup",
                    JSONObject().put("entries", JSONArray(entries)),
                    dialog = false
                ) nameResult@{ result ->
                    if (result.optBoolean("cancelled")) return@nameResult
                    val matches = result.optJSONArray("matches")?.objects().orEmpty()
                    recognized = JSONObject().apply { matches.forEach { put(it.getString("identity"), it) } }
                    selected = arrayListOf()
                    summary = "${matches.size}/${snapshot.size} · " + "Metadados prontos para revisar e salvar."
                    matches.firstOrNull()?.optJSONObject("changes")?.let { tags ->
                        fields =
                            tags.keys().asSequence().associateWith { key ->
                                if (key ==
                                    "artists"
                                ) tags.getJSONArray(key).let { a ->
                                    (0 until a.length()).joinToString("; ") { a.getString(it) }
                                } else tags.getString(key)
                            }
                    }
                    if (matches.isEmpty()) vm.showNotice(
                        "Identificar pelo nome",
                        result.optJSONArray("errors")?.optJSONObject(0)?.optString("error").orEmpty().ifBlank {
                            "Nenhuma gravação correspondente foi encontrada."
                        }
                    )
                }
            } catch (error: Exception) {
                if (error is kotlinx.coroutines.CancellationException) throw error
                vm.showNotice(
                    "Identificar pelo nome",
                    uiExceptionMessage(error, "Não foi possível consultar os catálogos. Tente novamente.")
                )
            } finally {
                preparing = false
            }
        }
    }
    fun apply() {
        if (locked) return
        preparing = true
        scope.launch {
            val imports = mutableListOf<File>()
            try {
                val entries = withContext(Dispatchers.IO) {
                    targets.filter {
                        selected.isNotEmpty() || hasBatchActions(JSONObject(actions)) || cover.isNotBlank() ||
                            transferPath.isNotBlank() ||
                            recognized.has(it) || it in removeCovers
                    }.map { value ->
                        val item = localAudioItem(Uri.parse(value))
                        val file = OndaStore.importDocument(Uri.parse(value), "batch-audio")
                        imports.add(file)
                        JSONObject().put(
                            "source",
                            file.absolutePath
                        ).put(
                            "original_uri",
                            value
                        ).put("output_name", item.title.substringBeforeLast('.', item.title)).apply {
                            if (value in removeCovers) put("_remove_cover", true)
                            recognized.optJSONObject(value)?.let { match ->
                                put("changes", match.getJSONObject("changes"))
                                put("cover_url", match.optString("cover_url"))
                            }
                        }
                    }
                }
                val changes = JSONObject()
                selected.forEach { key ->
                    val value = fields[key].orEmpty()
                    changes.put(
                        key,
                        if (key ==
                            "artists"
                        ) JSONArray(value.split(';').map { it.trim() }.filter { it.isNotEmpty() }) else value
                    )
                }
                val config = OndaStore.config().put(
                    "sources",
                    JSONArray(entries)
                ).put("changes", changes).put("batch_actions", JSONObject(actions)).put(
                    "cover_path",
                    if (transferCover.isNotBlank() &&
                        cover == transferCover
                    ) "" else cover
                ).put("tag_transfer_path", transferPath).put(
                    "tag_transfer_cover",
                    transferCover.isNotBlank() && cover == transferCover
                ).put("overwrite_original", overwrite)
                vm.operation("audio_batch_edit", config, dialog = false) { result ->
                    summary = result.optString("message")
                    val errors = result.optJSONArray("errors")?.objects().orEmpty()
                    if (errors.isNotEmpty()) vm.showNotice(
                        "Editar metadados em lote",
                        errors.take(10).joinToString("\n") {
                            it.optString("name") +
                                ": " +
                                translateError(it.optString("error"))
                        }
                    )
                }
            } catch (error: Exception) {
                imports.forEach { it.delete() }
                if (error is kotlinx.coroutines.CancellationException) throw error
                vm.showNotice(
                    "Editar metadados em lote",
                    uiExceptionMessage(error, "Não foi possível abrir o arquivo.")
                )
            } finally {
                preparing = false
            }
        }
    }
    val language = LocalUiLanguage.current
    val visibleFiles = remember(sources, names, filter) {
        val term = filter.trim()
        sources.filter { (names[it] ?: Uri.parse(it).lastPathSegment.orEmpty()).contains(term, ignoreCase = true) }
    }
    val editor: @Composable (Modifier) -> Unit = { modifier ->
        Column(modifier) {
            Column(
                Modifier.weight(1f).verticalScroll(editorScroll),
                verticalArrangement = Arrangement.spacedBy(LayoutSpacing.controls)
            ) {
                UiText(
                    "Marque somente os campos que deseja alterar. Campos desmarcados serão preservados.",
                    style = MaterialTheme.typography.bodySmall
                )
                BatchActionsControls(JSONObject(actions), !locked) { actions = it.toString() }
                for ((key, label) in listOf(
                    "artists" to "Artistas (separados por ;)", "album" to "Álbum",
                    "genre" to "Gênero", "release_date" to "Data", "track_number" to "Faixa",
                    "disc_number" to "Disco",
                    "title" to "Música", "isrc" to "ISRC", "album_artist" to "Artista do álbum",
                    "composer" to "Compositor"
                )) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(
                            checked = key in selected,
                            onCheckedChange = { checked ->
                                selected =
                                    ArrayList(if (checked) selected + key else selected - key)
                            },
                            enabled = !locked,
                            modifier = Modifier.padding(
                                end = LayoutSpacing.checkboxLabel
                            ).a11yLabel(label)
                        )
                        OutlinedTextField(
                            fields[key].orEmpty(),
                            {
                                fields = fields + (key to it)
                            },
                            label = { UiText(label) },
                            enabled =
                            key in selected && !locked,
                            singleLine = true,
                            modifier = Modifier.weight(1f).testTag("batch-field-$key")
                        )
                    }
                }
                OutlinedButton(onClick = {
                    pickCover()
                }, enabled = !locked) { UiText("Aplicar uma capa aos arquivos") }
                TextButton(onClick = {
                    removeCovers = if (targets.all(removeCovers::contains)) arrayListOf()
                        else ArrayList(targets)
                }, enabled = !locked && targets.isNotEmpty()) {
                    UiText(if (targets.isNotEmpty() && targets.all(removeCovers::contains))
                        "Descartar alterações da capa" else "Remover capa")
                }
                if (cover.isNotBlank()) {
                    coil.compose.AsyncImage(
                        model = File(cover),
                        contentDescription = translateUi("Capa do álbum", LocalUiLanguage.current),
                        modifier = Modifier.size(
                            120.dp
                        ).clip(androidx.compose.foundation.shape.RoundedCornerShape(12.dp))
                    )
                    TextButton(onClick = {
                        File(cover).delete()
                        cover = ""
                    }, enabled = !locked) { UiText("Remover capa selecionada") }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(
                        overwrite,
                        {
                            overwrite = it
                        },
                        enabled = !locked,
                        modifier = Modifier.padding(
                            end = LayoutSpacing.checkboxLabel
                        ).a11yLabel("Sobrescrever arquivo original")
                    )
                    UiText("Sobrescrever arquivo original")
                }
                UiText(
                    if (overwrite) "Os arquivos originais selecionados serão substituídos." else "O arquivo original será preservado. Uma cópia será salva na pasta de destino.",
                    style = MaterialTheme.typography.bodySmall
                )
                if (preparing && !busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (summary.isNotBlank()) UiText(summary)
            }
            Button(
                onClick = { apply() },
                enabled =
                !locked && targets.size in 1..500 &&
                    (
                        selected.isNotEmpty() || hasBatchActions(JSONObject(actions)) || cover.isNotBlank() ||
                            transferPath.isNotBlank() ||
                            targets.any { recognized.has(it) || it in removeCovers }
                        ),
                modifier = Modifier.fillMaxWidth().testTag("batch-apply")
            ) {
                UiText("Revisar e salvar")
            }
        }
    }
    val files: @Composable (Modifier, Boolean) -> Unit = { modifier, wide ->
        Column(modifier, verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = { picker.launch(arrayOf("audio/*", "application/ogg")) }, enabled = !locked) {
                    UiText("Adicionar arquivos")
                }
                TextButton(onClick = { folderPicker.launch(null) }, enabled = !locked) { UiText("Abrir pasta") }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                UiText("Incluir subpastas", Modifier.weight(1f))
                Switch(includeSubfolders, { includeSubfolders = it }, Modifier.a11yLabel("Incluir subpastas"), enabled = !locked)
            }
            OutlinedTextField(filter, { filter = it }, Modifier.fillMaxWidth(), singleLine = true,
                placeholder = { UiText("Filtrar arquivos") })
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(
                    onClick = { excluded = ArrayList(excludedSet - visibleFiles.toSet()) },
                    enabled = !locked && visibleFiles.any(excludedSet::contains)
                ) { UiText("Selecionar visíveis") }
                TextButton(onClick = { excluded = ArrayList(sources) }, enabled = !locked && targets.isNotEmpty()) {
                    UiText("Limpar seleção")
                }
            }
            if (folderScan != null) {
                LinearProgressIndicator(Modifier.fillMaxWidth())
                TextButton(onClick = { folderScan?.cancel() }) { UiText("Cancelar") }
            }
            LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = fileScroll) {
                if (visibleFiles.isEmpty() && folderScan == null) item {
                    UiText(if (sources.isEmpty()) "Escolha um arquivo de áudio." else "Nenhum arquivo encontrado")
                }
                items(visibleFiles, key = { it }) { source ->
                    val name = names[source] ?: Uri.parse(source).lastPathSegment.orEmpty()
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(
                            checked = source !in excludedSet,
                            onCheckedChange = { checked ->
                                excluded = ArrayList(if (checked) excludedSet - source else excludedSet + source)
                            },
                            enabled = !locked,
                            modifier = Modifier.a11yLabel(name)
                        )
                        Text(name, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
            UiText(translateUi("{count} arquivos selecionados", language).replace("{count}", targets.size.toString()))
            if (targets.size > 500) UiText("Selecione até 500 arquivos por lote.")
            if (!wide) Button(onClick = { showEditor = true }, enabled = !locked && targets.size in 1..500,
                modifier = Modifier.fillMaxWidth().testTag("batch-edit-selected")) { UiText("Editar selecionados") }
        }
    }

    Dialog(
        onDismissRequest = { if (!locked) { if (showEditor) showEditor = false else close() } },
        properties = DialogProperties(usePlatformDefaultWidth = false)
    ) {
        Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().padding(LayoutSpacing.inset)) {
                ToolHeading("Editar metadados em lote") {
                    var tagsMenu by remember { mutableStateOf(false) }
                    Box {
                        IconButton(onClick = {
                            tagsMenu = true
                        }) { OndaIcon("more-vertical", "Mais ações", Modifier.size(22.dp)) }
                        DropdownMenu(tagsMenu, { tagsMenu = false }) {
                            DropdownMenuItem(
                                text = { UiText("Identificar pelo nome") },
                                enabled =
                                !locked && targets.size in 1..500,
                                onClick = {
                                    tagsMenu = false
                                    recognizeNames()
                                }
                            )
                            DropdownMenuItem(text = {
                                UiText("Copiar tags")
                            }, enabled = !locked && targets.isNotEmpty(), onClick = {
                                tagsMenu =
                                    false
                                copyTags()
                            })
                            DropdownMenuItem(text = {
                                UiText("Colar tags")
                            }, enabled = !locked && pasteAvailable, onClick = {
                                tagsMenu =
                                    false
                                pasteTags()
                            })
                            val clipboard = OndaStore.context.getSystemService(
                                android.content.Context.CLIPBOARD_SERVICE
                            ) as android.content.ClipboardManager
                            val image = if (tagsMenu && clipboard.primaryClipDescription?.hasMimeType("image/*") == true)
                                clipboard.primaryClip?.getItemAt(0)?.uri else null
                            DropdownMenuItem(text = { UiText("Colar capa") },
                                enabled = !locked && image != null && targets.isNotEmpty(),
                                onClick = {
                                    tagsMenu = false
                                    image?.let { uri ->
                                        vm.importLocal(uri, "batch-cover", dialog = true) { file ->
                                            if (cover.isNotBlank() && cover != transferCover) File(cover).delete()
                                            cover = file.absolutePath
                                            removeCovers = arrayListOf()
                                        }
                                    }
                                }
                            )
                        }
                    }
                }
                BoxWithConstraints(Modifier.weight(1f).fillMaxWidth()) {
                    if (maxWidth >= 660.dp) {
                        val windowWidth = maxWidth
                        val density = LocalDensity.current
                        var sidebar by rememberSaveable { mutableFloatStateOf(320f) }
                        val maximum = (windowWidth - 320.dp).value
                        val editorWidth = sidebar.coerceIn(260f, maximum)
                        Row(Modifier.fillMaxSize()) {
                            editor(Modifier.width(editorWidth.dp).fillMaxHeight())
                            Box(
                                Modifier.padding(horizontal = 4.dp).width(20.dp).fillMaxHeight()
                                    .testTag("batch-editor-divider")
                                    .draggable(
                                        orientation = Orientation.Horizontal,
                                        state = rememberDraggableState { delta ->
                                            sidebar = (sidebar.coerceIn(260f, maximum) + with(density) { delta.toDp().value })
                                                .coerceIn(260f, maximum)
                                        }
                                    ),
                                contentAlignment = Alignment.Center
                            ) {
                                Box(Modifier.width(2.dp).fillMaxHeight().background(MaterialTheme.colorScheme.outlineVariant))
                            }
                            files(Modifier.weight(1f).fillMaxHeight(), true)
                        }
                    } else if (showEditor) {
                        Column(Modifier.fillMaxSize()) {
                            TextButton(onClick = { showEditor = false }, enabled = !locked) { UiText("Voltar aos arquivos") }
                            editor(Modifier.weight(1f).fillMaxWidth())
                        }
                    } else {
                        files(Modifier.fillMaxSize(), false)
                    }
                }
                TextButton(onClick = close, enabled = !locked, modifier = Modifier.align(Alignment.End)) {
                    UiText("Fechar")
                }
            }
        }
    }
}

private suspend fun batchFolderFiles(tree: Uri, recursive: Boolean): Map<String, String> =
    kotlinx.coroutines.coroutineScope {
        val resolver = OndaStore.context.contentResolver
        val root = DocumentsContract.getTreeDocumentId(tree)
        val pending = ArrayDeque(listOf(root))
        val visited = mutableSetOf<String>()
        val files = mutableMapOf<String, String>()
        val extensions = setOf("mp3", "m4a", "aac", "flac", "wav", "ogg", "opus", "wma", "aiff", "ape", "alac")
        val columns = arrayOf(Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE)
        while (pending.isNotEmpty()) {
            ensureActive()
            val directory = pending.removeFirst()
            if (!visited.add(directory)) continue
            val children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, directory)
            val cursor = resolver.query(children, columns, null, null, null)
                ?: error("Escolha uma pasta de músicas acessível.")
            cursor.use {
                while (it.moveToNext()) {
                    ensureActive()
                    val id = it.getString(0)
                    val name = it.getString(1).orEmpty()
                    val mime = it.getString(2).orEmpty()
                    if (mime == Document.MIME_TYPE_DIR) {
                        if (recursive) pending.addLast(id)
                    } else if (mime.startsWith("audio/") || name.substringAfterLast('.', "").lowercase() in extensions) {
                        files[DocumentsContract.buildDocumentUriUsingTree(tree, id).toString()] = name
                    }
                }
            }
        }
        files.entries.sortedBy { it.value.lowercase() }.associate { it.key to it.value }
    }
