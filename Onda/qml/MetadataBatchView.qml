import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: batch
    objectName: "metadataBatchView"
    property var rows: []
    property string rowSignature: ""
    readonly property var coverPath: workspace.optionValue(workspace.optionsRevision, "metadataBatchCoverPath") || ""
    readonly property string embeddedCover: workspace.optionValue(workspace.optionsRevision, "metadataBatchCover") || ""
    readonly property var artwork: workspace.optionValue(workspace.optionsRevision, "metadataBatchArtwork") || ({})
    readonly property var artworkChanges: workspace.optionValue(workspace.optionsRevision, "metadataBatchArtworkChanges") || []
    readonly property string cover: coverPath && !artwork.draft ? workspace.backdropUrl(coverPath) : embeddedCover
    readonly property var busy: workspace.activityValue(workspace.statusRevision, "busy")
    readonly property bool reading: busy.includes("metadata_batch_read")
    readonly property bool saving: busy.some(action => ["metadata_changes_preview", "audio_edit", "metadata_batch_paste_cover", "metadata_batch_remove_cover"].includes(action))
    readonly property bool identifying: busy.some(action => ["audio_name_search", "audio_name_details", "audio_identify"].includes(action))
    readonly property var matches: workspace.optionValue(workspace.optionsRevision, "metadataBatchMatches") || ({})
    readonly property bool pasted: workspace.optionValue(workspace.optionsRevision, "metadataBatchPaste") || false
    readonly property var pastedPaths: workspace.optionValue(workspace.optionsRevision, "metadataBatchClipboardSources") || []
    readonly property string folder: workspace.optionValue(workspace.optionsRevision, "metadataBatchDirectory") || ""
    readonly property string playingPath: workspace.optionValue(workspace.optionsRevision, "previewKind") === "metadata_batch"
                                          && workspace.optionValue(workspace.optionsRevision, "previewActive")
                                          ? workspace.optionValue(workspace.optionsRevision, "previewSource") : ""
    readonly property var focusedRow: rows.find(row => row.source === focusedPath) || null
    readonly property var playbackRow: rows.find(row => row.source === playingPath) || focusedRow
    readonly property var playableRows: visibleRows.filter(row => !row.error && row.record.duration > 0)
    readonly property int playbackIndex: playableRows.findIndex(row => row.source === playbackRow?.source)
    property real playbackPosition: 0
    readonly property bool split: width >= 760 * bridge.fontScale
    readonly property var visibleRows: {
        const term = filter.text.trim().toLocaleLowerCase();
        return term ? rows.filter(row => [row.filename, row.record.title, fieldText(row.record.artists), row.record.album]
                                       .join(" ").toLocaleLowerCase().includes(term)) : rows;
    }
    readonly property var selectedRows: rows.filter(row => selectedPaths.includes(row.source))
    readonly property var editingRows: selectedRows.length ? selectedRows : focusedRow && !focusedRow.error ? [focusedRow] : []
    property var selectedPaths: []
    property var changes: ({})
    property string focusedPath: ""
    property string selectionAnchor: ""
    property var rangeBasePaths: null

    function fieldText(value) {
        return value && typeof value.join === "function" ? value.join("; ") : String(value ?? "");
    }
    function commonValue(key) {
        const copied = pasted ? workspace.optionValue(workspace.optionsRevision, "metadataBatchClipboardFields") : null;
        if (!editingRows.length)
            return "";
        const value = row => fieldText((pastedPaths.includes(row.source) ? copied?.[key] : undefined)
                                      ?? matches[row.source]?.changes[key] ?? row.record[key]);
        const first = value(editingRows[0]);
        return editingRows.every(row => value(row) === first) ? first : "";
    }
    function stage(key, value) {
        changes = Object.assign({}, changes, { [key]: value });
    }
    function unstage(key) {
        const next = Object.assign({}, changes);
        delete next[key];
        changes = next;
    }
    function selectRow(row, checked) {
        focusedPath = row.source;
        selectionAnchor = row.source;
        rangeBasePaths = null;
        if (checked && !selectedPaths.includes(row.source))
            selectedPaths = selectedPaths.concat(row.source);
        else if (!checked)
            selectedPaths = selectedPaths.filter(path => path !== row.source);
    }
    function focusRow(row, modifiers) {
        if (modifiers & Qt.ShiftModifier) {
            let anchor = visibleRows.findIndex(item => item.source === selectionAnchor);
            if (anchor < 0) {
                anchor = visibleRows.findIndex(item => item.source === focusedPath);
                selectionAnchor = anchor >= 0 ? focusedPath : row.source;
            }
            const target = visibleRows.findIndex(item => item.source === row.source);
            if (anchor < 0) anchor = target;
            if (rangeBasePaths === null)
                rangeBasePaths = modifiers & Qt.ControlModifier ? selectedPaths.slice() : [];
            const range = visibleRows.slice(Math.min(anchor, target), Math.max(anchor, target) + 1)
                                     .filter(item => !item.error).map(item => item.source);
            selectedPaths = [...new Set(rangeBasePaths.concat(range))];
            focusedPath = row.source;
        } else if ((modifiers & Qt.ControlModifier) && !row.error) {
            selectRow(row, !selectedPaths.includes(row.source));
        } else {
            focusedPath = row.source;
            selectionAnchor = row.source;
            rangeBasePaths = null;
        }
    }
    function selectVisible() {
        selectedPaths = [...new Set(selectedPaths.concat(visibleRows.filter(row => !row.error).map(row => row.source)))];
        rangeBasePaths = null;
    }
    function clearSelection() {
        selectedPaths = [];
        rangeBasePaths = null;
    }
    function fileAction(suffix, row) {
        if (row) workspace.invoke("metadata_batch_" + suffix, { source: row.source });
    }
    function applyToSelection(action, row, parameters = {}) {
        if (saving || reading) return;
        const sources = selectedPaths.length ? selectedPaths : row && !row.error ? [row.source] : [];
        if (sources.length)
            workspace.invoke(action, Object.assign({}, parameters, { sources: sources }));
    }
    function paste(row, coverOnly = false) {
        applyToSelection("metadata_batch_paste", row, { coverOnly: coverOnly });
    }
    function playAdjacent(offset) {
        const row = playableRows[playbackIndex + offset];
        if (row) {
            focusedPath = row.source;
            fileAction("play", row);
        }
    }
    function refreshRows() {
        const incoming = workspace.optionValue(workspace.optionsRevision, "metadataBatchRows") || [];
        const signature = JSON.stringify(incoming);
        if (signature !== rowSignature) {
            rowSignature = signature;
            rows = incoming;
        }
    }
    Component.onCompleted: refreshRows()
    Connections {
        target: workspace
        function onOptionsChanged() { batch.refreshRows(); }
    }
    onFocusedPathChanged: workspace.invoke("metadata_batch_artwork", { source: focusedPath })
    onVisibleRowsChanged: rangeBasePaths = null
    onPlayingPathChanged: playbackPosition = 0
    onVisibleChanged: {
        if (!visible) {
            filesFullscreen.close();
            if (playingPath)
                workspace.invoke("metadata_batch_stop", {});
        }
    }
    onRowsChanged: {
        const rename = workspace.optionValue(workspace.optionsRevision, "metadataBatchRename") || ({});
        if (rename.source) {
            selectedPaths = selectedPaths.map(path => path === rename.source ? rename.target : path);
            if (focusedPath === rename.source) focusedPath = rename.target;
            if (selectionAnchor === rename.source) selectionAnchor = rename.target;
        }
        selectedPaths = selectedPaths.filter(path => rows.some(row => row.source === path && !row.error));
        if (!rows.some(row => row.source === selectionAnchor)) selectionAnchor = "";
        if (!rows.some(row => row.source === focusedPath))
            focusedPath = rows.find(row => !row.error)?.source || "";
    }
    spacing: 12

    component Cell: Label {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.preferredWidth: 100
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: bridge.palette.text
        font.family: bridge.interfaceFamily
        font.pixelSize: Math.round(14 * bridge.fontScale)
    }

    MetadataBatchCoverMenu {
        id: coverOptions
        artwork: batch.artwork
        preview: batch.embeddedCover
        hasSelection: batch.selectedPaths.length > 0
        onCommand: (action, parameters) => {
            if (action === "paste") {
                batch.paste(batch.focusedRow, true);
                return;
            }
            if (action === "remove") {
                batch.applyToSelection("metadata_batch_remove_cover", batch.focusedRow);
                return;
            }
            const source = batch.artwork.source;
            if (!source || batch.saving) return;
            if (["add", "replace", "cut", "crop", "description", "type"].includes(action) && batch.focusedRow)
                batch.selectRow(batch.focusedRow, true);
            workspace.invoke("metadata_batch_cover", Object.assign({}, parameters, { command: action, source: source }));
        }
    }

    Timer {
        interval: 250
        repeat: true
        running: !!batch.playingPath && batch.visible && !playbackSlider.pressed
        onTriggered: batch.playbackPosition = workspace.metadataBatchPosition()
    }

    Dialog {
        id: renameDialog
        objectName: "metadataBatchRenameDialog"
        property var row: null
        function openFile(file) {
            row = file;
            const dot = file.filename.lastIndexOf(".");
            filename.text = dot > 0 ? file.filename.slice(0, dot) : file.filename;
            open();
            filename.forceActiveFocus();
            filename.selectAll();
        }
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(parent.width - 32, 440)
        modal: true
        padding: 16
        background: Card {}
        header: Label {
            padding: 16
            text: bridge.translate("Renomear arquivo")
            color: bridge.palette.text
            font.bold: true
        }
        contentItem: OndaTextField {
            id: filename
            objectName: "metadataBatchFilename"
            Accessible.name: bridge.translate("Nome do arquivo")
            onAccepted: if (text.trim()) renameDialog.accept()
        }
        footer: DialogButtonBox {
            ActionButton { text: bridge.translate("Cancelar"); DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
            ActionButton {
                text: bridge.translate("Renomear arquivo")
                primary: true
                enabled: !!filename.text.trim()
                DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole
            }
        }
        onAccepted: workspace.invoke("metadata_batch_rename", { source: row.source, name: filename.text })
    }

    OndaMenu {
        id: fileMenu
        objectName: "metadataBatchFileMenu"
        property var row: null
        OndaMenuItem {
            text: bridge.translate(batch.playingPath === fileMenu.row?.source ? "Parar" : "Reproduzir")
            enabled: !fileMenu.row?.error && (fileMenu.row?.record.duration || 0) > 0
            onTriggered: batch.fileAction("play", fileMenu.row)
        }
        OndaMenuItem { text: bridge.translate("Renomear arquivo") + "  ·  F2"; onTriggered: renameDialog.openFile(fileMenu.row) }
        OndaMenuItem {
            text: bridge.translate("Copiar tags")
            enabled: !fileMenu.row?.error
            onTriggered: batch.fileAction("copy", fileMenu.row)
        }
        OndaMenuItem {
            objectName: "metadataBatchPasteTags"
            text: bridge.translate("Colar tags")
            enabled: !batch.saving && !batch.reading && workspace.metadataClipboardAvailable
                     && (batch.selectedPaths.length > 0 || !fileMenu.row?.error)
            onTriggered: batch.paste(fileMenu.row)
        }
        OndaMenuItem {
            objectName: "metadataBatchPasteCover"
            text: bridge.translate("Colar capa")
            enabled: !batch.saving && !batch.reading && workspace.metadataBatchCoverClipboardAvailable
                     && (batch.selectedPaths.length > 0 || !fileMenu.row?.error)
            onTriggered: batch.paste(fileMenu.row, true)
        }
        OndaMenuItem {
            objectName: "metadataBatchRemoveCover"
            text: bridge.translate("Remover capa")
            enabled: !batch.saving && !batch.reading && (batch.selectedPaths.length > 0 || !fileMenu.row?.error)
            onTriggered: batch.applyToSelection("metadata_batch_remove_cover", fileMenu.row)
        }
        OndaMenuItem {
            text: bridge.translate("Identificar pelo nome")
            enabled: !batch.identifying && !fileMenu.row?.error
            onTriggered: {
                batch.selectRow(fileMenu.row, true);
                batch.fileAction("identify_name", fileMenu.row);
            }
        }
        OndaMenuItem {
            text: bridge.translate("Identificar pelo áudio")
            enabled: !batch.identifying && !fileMenu.row?.error
            onTriggered: {
                batch.selectRow(fileMenu.row, true);
                batch.fileAction("identify_audio", fileMenu.row);
            }
        }
        OndaMenuItem { text: bridge.translate("Abrir pasta"); onTriggered: batch.fileAction("folder", fileMenu.row) }
        OndaMenuItem { text: bridge.translate("Copiar caminho"); onTriggered: batch.fileAction("path", fileMenu.row) }
        OndaMenuItem { text: bridge.translate("Reler tags"); onTriggered: batch.fileAction("reload", fileMenu.row) }
        OndaMenuItem { text: bridge.translate("Remover da lista"); onTriggered: batch.fileAction("remove", fileMenu.row) }
    }

    Popup {
        id: filesFullscreen
        objectName: "metadataBatchFilesFullscreen"
        parent: Overlay.overlay
        width: parent ? parent.width : 0
        height: parent ? parent.height : 0
        padding: 0
        modal: true
        focus: true
        closePolicy: Popup.CloseOnEscape
        background: Card { tintPopup: true }
        onOpened: fileList.forceActiveFocus()
        onClosed: if (batch.visible) fullscreenButton.forceActiveFocus()
        ColumnLayout {
            id: fullscreenLayout
            anchors.fill: parent
            anchors.margins: 8
            spacing: 8

            Item {
                id: fullscreenToolbar
                Layout.fillWidth: true
                implicitHeight: toolbar.implicitHeight
            }
            SplitView {
                id: fullscreenSplit
                Layout.fillWidth: true
                Layout.fillHeight: true
                handle: Rectangle {
                    objectName: "metadataBatchEditorDivider"
                    implicitWidth: 8
                    color: SplitHandle.pressed || SplitHandle.hovered ? bridge.palette.accent : bridge.palette.line
                    HoverHandler { cursorShape: Qt.SplitHCursor }
                }
                OndaScrollView {
                    id: editorScroll
                    objectName: "metadataBatchFullscreenEditor"
                    SplitView.minimumWidth: Math.min(fullscreenSplit.width * .45, 300 * bridge.fontScale)
                    SplitView.preferredWidth: Math.min(fullscreenSplit.width * .36, 360 * bridge.fontScale)
                    SplitView.maximumWidth: fullscreenSplit.width * .60
                    contentWidth: availableWidth
                    contentHeight: fullscreenEditor.implicitHeight
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    Card {
                        id: fullscreenEditor
                        width: editorScroll.availableWidth
                        height: implicitHeight
                        implicitHeight: tagEditor.implicitHeight + 24
                    }
                }
                Card {
                    id: fullscreenFiles
                    SplitView.fillWidth: true
                }
            }
        }
    }

    Item {
        id: embeddedToolbar
        Layout.fillWidth: true
        implicitHeight: toolbar.implicitHeight
        visible: !filesFullscreen.visible
    }

    Flow {
        id: toolbar
        parent: filesFullscreen.visible ? fullscreenToolbar : embeddedToolbar
        width: parent.width
        spacing: 8
        ActionButton {
            text: bridge.translate("Adicionar arquivos")
            enabled: !batch.reading && !batch.saving
            onClicked: workspace.invoke("pick", { kind: "metadata_batch" })
        }
        ActionButton {
            text: bridge.translate("Abrir pasta")
            enabled: !batch.reading && !batch.saving
            onClicked: workspace.invoke("pick", { kind: "metadata_batch_folder", includeSubfolders: includeSubfolders.checked })
        }
        OndaSwitch {
            id: includeSubfolders
            objectName: "metadataBatchIncludeSubfolders"
            text: bridge.translate("Incluir subpastas")
            checked: true
            enabled: !batch.reading && !batch.saving
        }
        TaskButton {
            objectName: "metadataBatchSave"
            primary: true
            idleText: bridge.translate("Salvar alterações")
            enabled: taskRunning || (!batch.reading && !batch.saving && batch.editingRows.length > 0 &&
                                     (Object.keys(batch.changes).length > 0 || !!batch.coverPath ||
                                      batch.editingRows.some(row => batch.pastedPaths.includes(row.source) || !!batch.matches[row.source] || batch.artworkChanges.includes(row.source))))
            operation: "metadata_batch_edit"
            taskNames: ["metadata_changes_preview", "audio_edit"]
            parameters: ({ sources: batch.editingRows.map(row => row.source), changes: batch.changes, overwrite: overwrite.checked })
        }
    }

    GridLayout {
        visible: !filesFullscreen.visible
        Layout.fillWidth: true
        columns: batch.split ? 2 : 1
        columnSpacing: 14
        rowSpacing: 14

        Card {
            id: tagCard
            objectName: "metadataBatchTagCard"
            Layout.row: batch.split ? 0 : 1
            Layout.column: 0
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: batch.split ? batch.width * .34 : batch.width
            Layout.alignment: Qt.AlignTop
            implicitHeight: tagEditor.implicitHeight + 32
            ColumnLayout {
                id: tagEditor
                parent: filesFullscreen.visible ? fullscreenEditor : tagCard
                anchors.fill: parent
                anchors.margins: filesFullscreen.visible ? 12 : 16
                spacing: 12
                Label {
                    text: bridge.translate("Editar metadados")
                    color: bridge.palette.text
                    font.bold: true
                }
                ActionButton {
                    visible: batch.pasted
                    compact: true
                    text: bridge.translate("Limpar tags coladas")
                    onClicked: workspace.invoke("metadata_batch_clear_paste", {})
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Repeater {
                        model: [
                            [{key:"title", label:"Título"}],
                            [{key:"artists", label:"Artista"}, {key:"album_artist", label:"Artista do álbum"}],
                            [{key:"album", label:"Álbum"}],
                            [{key:"release_date", label:"Data de lançamento", shortLabel:"Data"},
                             {key:"track_number", label:"Faixa"}, {key:"disc_number", label:"Disco"}],
                            [{key:"genre", label:"Gênero"}, {key:"composer", label:"Compositor"}],
                            [{key:"comment", label:"Comentário"}, {key:"isrc", label:"ISRC"}]
                        ]
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 10
                            Repeater {
                                model: parent.modelData
                                delegate: ColumnLayout {
                                    id: fieldEditor
                                    required property var modelData
                                    readonly property string field: modelData.key
                                    readonly property bool applies: typeof batch.changes[field] !== "undefined"
                                    Layout.preferredWidth: 1
                                    Layout.minimumWidth: 0
                                    Layout.fillWidth: true
                                    spacing: 5
                                    enabled: batch.editingRows.length > 0 && !batch.saving
                                    CheckBox {
                                        id: applyField
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        padding: 0
                                        spacing: 4
                                        checked: fieldEditor.applies
                                        text: bridge.translate(modelData.shortLabel || modelData.label)
                                        Accessible.name: bridge.translate(modelData.label)
                                        contentItem: Label {
                                            text: applyField.text
                                            leftPadding: applyField.indicator.width + applyField.spacing
                                            verticalAlignment: Text.AlignVCenter
                                            elide: Text.ElideRight
                                            color: bridge.palette.text
                                        }
                                        onToggled: checked ? batch.stage(fieldEditor.field, input.text) : batch.unstage(fieldEditor.field)
                                    }
                                    OndaTextField {
                                        id: input
                                        objectName: "metadataBatchField_" + fieldEditor.field
                                        Layout.fillWidth: true
                                        Layout.minimumWidth: 0
                                        implicitHeight: Math.round(34 * bridge.fontScale)
                                        topPadding: 4
                                        bottomPadding: 4
                                        Accessible.name: bridge.translate(modelData.label)
                                        text: fieldEditor.applies ? batch.changes[fieldEditor.field] : batch.commonValue(fieldEditor.field)
                                        onTextEdited: batch.stage(fieldEditor.field, text)
                                    }
                                }
                            }
                        }
                    }
                }
                RowLayout {
                    id: coverArea
                    Layout.fillWidth: true
                    Card {
                        Layout.preferredWidth: Math.min(176, coverArea.width * .52)
                        Layout.preferredHeight: Layout.preferredWidth
                        visible: batch.rows.some(row => !row.error)
                        color: bridge.palette.input
                        RoundedArtwork {
                            objectName: "metadataBatchArtwork"
                            anchors.fill: parent
                            source: batch.cover
                            visible: !!batch.cover
                            fillMode: coverOptions.keepAspectRatio ? Image.PreserveAspectFit : Image.Stretch
                        }
                        LineIcon {
                            anchors.centerIn: parent
                            width: 38
                            height: 38
                            glyph: "images"
                            ink: bridge.palette.muted
                            visible: !batch.cover
                        }
                        TapHandler {
                            acceptedButtons: Qt.RightButton
                            enabled: !!batch.artwork.source && !batch.saving
                            onTapped: coverOptions.popup()
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        ActionButton {
                            compact: true
                            text: bridge.translate("Escolher capa")
                            enabled: batch.editingRows.length > 0 && !batch.saving
                            onClicked: workspace.invoke("pick", { kind: "metadataBatchCoverPath" })
                        }
                        PlaybackButton {
                            visible: !!batch.coverPath
                            glyph: "close"
                            Accessible.name: bridge.translate("Desfazer capa")
                            onClicked: workspace.setOption("metadataBatchCoverPath", "")
                        }
                    }
                }
                OndaSwitch {
                    id: overwrite
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: bridge.translate("Substituir arquivo original")
                    enabled: !batch.saving
                }
            }
        }

        Card {
            id: filesCard
            objectName: "metadataBatchFilesCard"
            Layout.row: 0
            Layout.column: batch.split ? 1 : 0
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredWidth: batch.split ? batch.width * .66 : batch.width
            Layout.alignment: Qt.AlignTop
            Layout.preferredHeight: batch.split ? Math.max(tagCard.implicitHeight, implicitHeight) : implicitHeight
            implicitHeight: filesPanel.implicitHeight + 24
            ColumnLayout {
                id: filesPanel
                parent: filesFullscreen.visible ? fullscreenFiles : filesCard
                anchors.fill: parent
                anchors.margins: 12
                spacing: 6
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 470 * bridge.fontScale ? 2 : 1
                    columnSpacing: 6
                    rowSpacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        OndaTextField {
                            id: filter
                            objectName: "metadataBatchFilter"
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            implicitHeight: Math.max(34, Math.round(34 * bridge.fontScale))
                            topPadding: 4
                            bottomPadding: 4
                            placeholderText: bridge.translate("Filtrar arquivos")
                        }
                        ActionButton {
                            id: fullscreenButton
                            objectName: "metadataBatchFullscreenButton"
                            compact: true
                            text: bridge.translate(filesFullscreen.visible ? "Sair da tela cheia" : "Tela cheia")
                            onClicked: filesFullscreen.visible ? filesFullscreen.close() : filesFullscreen.open()
                        }
                    }
                    RowLayout {
                        objectName: "metadataBatchSelectionControls"
                        visible: batch.rows.length > 0
                        spacing: 4
                        ActionButton {
                            compact: true
                            enabled: !batch.saving && batch.visibleRows.some(row => !row.error)
                            text: bridge.translate("Selecionar visíveis")
                            onClicked: batch.selectVisible()
                        }
                        PlaybackButton {
                            compact: true
                            implicitWidth: implicitHeight
                            glyph: "close"
                            enabled: batch.selectedRows.length > 0 && !batch.saving
                            Accessible.name: bridge.translate("Limpar seleção")
                            onClicked: batch.clearSelection()
                        }
                    }
                }
                RowLayout {
                    id: playbackBar
                    objectName: "metadataBatchPlaybackBar"
                    Layout.fillWidth: true
                    spacing: 4
                    visible: !!batch.playbackRow && !batch.playbackRow.error
                    PlaybackButton {
                        compact: true
                        implicitWidth: implicitHeight
                        glyph: "previous"
                        enabled: batch.playbackIndex > 0
                        Accessible.name: bridge.translate("Anterior")
                        onClicked: batch.playAdjacent(-1)
                    }
                    PlaybackButton {
                        compact: true
                        implicitWidth: implicitHeight
                        objectName: "metadataBatchPlay"
                        glyph: batch.playingPath ? "stop" : "play"
                        enabled: (batch.playbackRow?.record.duration || 0) > 0
                        Accessible.name: bridge.translate(batch.playingPath ? "Parar" : "Reproduzir")
                        onClicked: batch.fileAction("play", batch.playbackRow)
                    }
                    PlaybackButton {
                        compact: true
                        implicitWidth: implicitHeight
                        glyph: "next"
                        enabled: batch.playbackIndex >= 0 && batch.playbackIndex + 1 < batch.playableRows.length
                        Accessible.name: bridge.translate("Próxima")
                        onClicked: batch.playAdjacent(1)
                    }
                    Cell {
                        Layout.fillWidth: false
                        Layout.preferredWidth: Math.min(implicitWidth, playbackBar.width * .27)
                        text: batch.playbackRow?.filename || ""
                    }
                    Slider {
                        id: playbackSlider
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        enabled: !!batch.playingPath
                        Accessible.name: bridge.translate("Posição da reprodução")
                        from: 0
                        to: batch.playbackRow?.record.duration || 1
                        value: batch.playbackPosition
                        onPressedChanged: if (!pressed && batch.playingPath)
                            workspace.invoke("metadata_batch_play", { source: batch.playingPath, start: value })
                    }
                    Label {
                        text: workspace.positionText(String(Math.floor(batch.playbackPosition))) + " / " +
                              workspace.positionText(String(Math.floor(batch.playbackRow?.record.duration || 0)))
                        color: bridge.palette.muted
                    }
                }
                OndaListView {
                    id: fileList
                    objectName: "metadataBatchFiles"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredHeight: 390
                    spacing: filesFullscreen.visible ? 1 : 6
                    model: batch.visibleRows
                    Keys.onShortcutOverride: event => {
                        if (!batch.saving && !batch.reading && (event.matches(StandardKey.SelectAll) ||
                            ((event.modifiers & Qt.ControlModifier) && [Qt.Key_Up, Qt.Key_Down].includes(event.key))))
                            event.accepted = true;
                    }
                    Keys.onPressed: event => handleKey(event)
                    function handleKey(event) {
                        if (batch.saving || batch.reading) return;
                        if (event.matches(StandardKey.SelectAll)) batch.selectVisible();
                        else if (event.key === Qt.Key_Escape) {
                            if (filesFullscreen.visible) filesFullscreen.close();
                            else batch.clearSelection();
                        }
                        else if ([Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End].includes(event.key)) {
                            if (!batch.visibleRows.length) return;
                            const index = batch.visibleRows.findIndex(row => row.source === batch.focusedPath);
                            const next = event.key === Qt.Key_Home ? 0 : event.key === Qt.Key_End ? batch.visibleRows.length - 1 :
                                         index < 0 ? (event.key === Qt.Key_Up ? batch.visibleRows.length - 1 : 0) :
                                         Math.max(0, Math.min(batch.visibleRows.length - 1, index + (event.key === Qt.Key_Up ? -1 : 1)));
                            // Ctrl+arrows moves focus; only Shift extends the selection.
                            batch.focusRow(batch.visibleRows[next], event.modifiers & Qt.ShiftModifier ? event.modifiers : Qt.NoModifier);
                            fileList.positionViewAtIndex(next, ListView.Contain);
                        } else if (!batch.focusedRow) return;
                        else if (event.key === Qt.Key_Space && !batch.focusedRow.error)
                            batch.selectRow(batch.focusedRow, !batch.selectedPaths.includes(batch.focusedPath));
                        else if (event.key === Qt.Key_F2) renameDialog.openFile(batch.focusedRow);
                        else if (event.key === Qt.Key_F4) batch.fileAction("play", batch.focusedRow);
                        else if (event.matches(StandardKey.Copy)) batch.fileAction("copy", batch.focusedRow);
                        else if (event.matches(StandardKey.Paste) && (workspace.metadataClipboardAvailable || workspace.metadataBatchCoverClipboardAvailable))
                            batch.paste(batch.focusedRow);
                        else return;
                        event.accepted = true;
                    }
                    headerPositioning: ListView.OverlayHeader
                    header: Card {
                        width: fileList.contentAreaWidth
                        height: Math.max(32, Math.round(30 * bridge.fontScale))
                        z: 2
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 8
                            Item { Layout.minimumWidth: 34; Layout.maximumWidth: 34 }
                            Cell { text: bridge.translate("Arquivo"); Layout.preferredWidth: 150 }
                            Cell { text: bridge.translate("Título") }
                            Cell { text: bridge.translate("Artista") }
                            Cell { text: bridge.translate("Álbum"); visible: fileList.width >= 560 }
                            Cell { text: bridge.translate("Ano"); visible: fileList.width >= 680 }
                        }
                    }
                    delegate: ItemDelegate {
                        id: fileRow
                        required property var modelData
                        objectName: "metadataBatchFileRow"
                        readonly property bool checkedRow: batch.selectedPaths.includes(modelData.source)
                        width: fileList.contentAreaWidth
                        height: filesFullscreen.visible ? Math.max(30, Math.round(30 * bridge.fontScale))
                                                        : Math.max(44, Math.round(42 * bridge.fontScale))
                        topPadding: 0
                        bottomPadding: 0
                        leftPadding: 10
                        rightPadding: 10
                        enabled: !batch.saving && !batch.reading
                        highlighted: batch.focusedPath === modelData.source
                        Keys.onPressed: event => fileList.handleKey(event)
                        onClicked: {
                            fileList.forceActiveFocus();
                            batch.focusRow(modelData, Qt.NoModifier);
                        }
                        MouseArea {
                            anchors.fill: parent
                            acceptedButtons: Qt.LeftButton
                            onPressed: mouse => mouse.accepted = !!(mouse.modifiers & (Qt.ControlModifier | Qt.ShiftModifier))
                            onClicked: mouse => {
                                fileList.forceActiveFocus();
                                batch.focusRow(fileRow.modelData, mouse.modifiers);
                            }
                        }
                        TapHandler {
                            acceptedButtons: Qt.RightButton
                            onTapped: {
                                batch.focusedPath = modelData.source;
                                fileList.forceActiveFocus();
                                fileMenu.row = modelData;
                                fileMenu.popup();
                            }
                        }
                        background: Rectangle {
                            radius: 8
                            color: fileRow.checkedRow ? Qt.tint(filesCard.surfaceColor, Qt.alpha(bridge.palette.text, .14)) :
                                   fileRow.hovered ? bridge.palette.hover : "transparent"
                            border.width: fileRow.highlighted ? 1 : 0
                            border.color: Qt.alpha(bridge.palette.text, .66)
                            Rectangle {
                                anchors.left: parent.left
                                anchors.leftMargin: 2
                                anchors.verticalCenter: parent.verticalCenter
                                width: 3
                                height: parent.height - 12
                                radius: 2
                                visible: fileRow.checkedRow
                                color: bridge.palette.text
                            }
                        }
                        ToolTip.visible: hovered && !fileMenu.visible
                        ToolTip.delay: 550
                        ToolTip.text: modelData.error || modelData.source
                        contentItem: RowLayout {
                            spacing: 8
                            CheckBox {
                                id: fileCheck
                                Layout.minimumWidth: 34
                                Layout.maximumWidth: 34
                                padding: 0
                                checked: fileRow.checkedRow
                                enabled: !modelData.error
                                Accessible.name: modelData.filename
                                onToggled: batch.selectRow(modelData, checked)
                                indicator: Rectangle {
                                    implicitWidth: 20
                                    implicitHeight: 20
                                    anchors.centerIn: parent
                                    radius: 4
                                    color: fileCheck.checked ? bridge.palette.accent : bridge.palette.input
                                    border.color: fileCheck.checked || fileCheck.activeFocus ? bridge.palette.accent : bridge.palette.muted
                                    opacity: fileCheck.enabled ? 1 : .5
                                    Text {
                                        anchors.centerIn: parent
                                        text: "✓"
                                        visible: fileCheck.checked
                                        color: bridge.palette.accent_text
                                        font.pixelSize: 14
                                    }
                                }
                            }
                            Cell { text: modelData.filename; font.bold: fileRow.checkedRow; Layout.preferredWidth: 150 }
                            Cell { text: modelData.error || batch.matches[modelData.source]?.changes.title || modelData.record.title || "" }
                            Cell { text: batch.fieldText(batch.matches[modelData.source]?.changes.artists ?? modelData.record.artists) }
                            Cell { text: batch.matches[modelData.source]?.changes.album || modelData.record.album || ""; visible: fileList.width >= 560 }
                            Cell { text: batch.fieldText(modelData.record.release_date).slice(0, 4); visible: fileList.width >= 680 }
                        }
                    }
                    EmptyState {
                        anchors.fill: parent
                        visible: !fileList.count
                        heading: bridge.translate(batch.reading ? "Leitura dos metadados" :
                                                   batch.rows.length ? "Nenhum arquivo encontrado" : "Escolha um arquivo de áudio.")
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        text: bridge.translate("{count} arquivos selecionados").replace("{count}", batch.selectedRows.length)
                        color: bridge.palette.muted
                    }
                    Cell {
                        text: batch.folder
                        visible: !!text
                        horizontalAlignment: Text.AlignRight
                        color: bridge.palette.muted
                        HoverHandler { id: folderHover }
                        ToolTip.visible: folderHover.hovered && truncated
                        ToolTip.text: text
                    }
                }
            }
        }
    }
}
