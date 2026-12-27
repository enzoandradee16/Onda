import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Pane {
    id: library
    objectName: "folderLibraryPage"
    padding: 0
    signal devicesRequested()
    property var selected: []
    property string selectionAnchor: ""
    readonly property var savedFilters: workspace.preferences.folder_library_filters || ({})
    function saveFilters(changes) {
        workspace.setSetting("folder_library_filters", Object.assign({}, savedFilters, changes))
    }
    readonly property bool grid: workspace.preferences.folder_library_view === "Grade"
    readonly property string cardSize: workspace.preferences.folder_library_card_size || "Médio"
    readonly property int coverSize: cardSize === "Pequeno" ? 32 : cardSize === "Grande" ? 64 : 48
    readonly property var sortKeys: ["title", "artist", "album", "duration", "added", "modified", "format"]
    readonly property var sortLabels: ["Título", "Artista", "Álbum", "Duração", "Data de adição", "Data de modificação", "Formato"]
    readonly property var dateChoices: ["Qualquer data", "Últimos 7 dias", "Últimos 30 dias", "Últimos 90 dias"]
    readonly property int activeFilters: Number(durationFilter.currentIndex > 0)
        + Number(addedFilter.currentIndex > 0) + Number(modifiedFilter.currentIndex > 0)
    readonly property var folders: workspace.optionValue(workspace.optionsRevision, "folderLibraryFolders") || []
    readonly property var rows: workspace.folderLibraryRows
    readonly property bool scanning: workspace.activityValue(workspace.statusRevision, "busy").includes("folder_library_scan")
    readonly property string receiveFolder: workspace.optionValue(workspace.optionsRevision, "folderLibraryReceiveFolder") || ""
    readonly property string sendStatus: workspace.optionValue(workspace.optionsRevision, "folderLibrarySendStatus") || ""
    readonly property string receiveStatus: workspace.optionValue(workspace.optionsRevision, "folderLibraryReceiveStatus") || ""
    readonly property var devices: workspace.optionValue(workspace.optionsRevision, "folderLibraryDevices") || []

    function dateCutoff(index, now) {
        return index > 0 ? now - [0, 7, 30, 90][index] * 86400 : -Infinity
    }

    function toggleTrack(path) {
        selectionAnchor = path
        selected = selected.includes(path) ? selected.filter(item => item !== path) : selected.concat([path])
    }

    function selectRange(index, extendSelection) {
        const anchorIndex = tracks.model.findIndex(row => row.path === selectionAnchor)
        const start = anchorIndex >= 0 ? anchorIndex : index
        if (anchorIndex < 0)
            selectionAnchor = tracks.model[index].path
        const range = tracks.model.slice(Math.min(start, index), Math.max(start, index) + 1)
            .map(row => row.path)
        selected = extendSelection ? selected.concat(range.filter(path => !selected.includes(path))) : range
    }

    Component.onCompleted: workspace.invoke("folder_library_reload", {cached: true})
    background: null
    contentItem: ColumnLayout {
        RowLayout {
            ActionButton {
                text: bridge.translate(remoteControl.state.enabled ? "Dispositivos" : "Disponível na rede")
                onClicked: remoteControl.state.enabled ? library.devicesRequested() : remoteControl.start()
            }
            ActionButton { text: bridge.translate("Adicionar pasta"); onClicked: workspace.invoke("folder_library_add", {}) }
            ActionButton { text: bridge.translate("Atualizar"); enabled: !library.scanning; onClicked: workspace.invoke("folder_library_reload", {}) }
            ChoiceBox { id: folder; Layout.fillWidth: true; model: library.folders }
            ActionButton {
                text: bridge.translate("Remover pasta")
                enabled: folder.currentIndex >= 0
                onClicked: {
                    library.selected = []
                    library.selectionAnchor = ""
                    workspace.invoke("folder_library_remove", {folder: folder.currentText})
                }
            }
        }
        RowLayout {
            OndaTextField {
                id: search
                objectName: "localLibrarySearch"
                Layout.fillWidth: true
                text: library.savedFilters.search || ""
                maximumLength: 1024
                onTextEdited: library.saveFilters({search: text})
                placeholderText: bridge.translate("Buscar por faixa, artista, álbum, gênero ou formato")
            }
            ActionButton {
                id: viewOptions
                objectName: "localLibraryOptionsButton"
                readonly property string orderLabel: bridge.translate(sortOrder.currentIndex === 1 ? "Decrescente" : "Crescente")
                text: bridge.translate(sortField.currentText)
                    + (library.activeFilters ? " · " + library.activeFilters : "")
                symbol: sortOrder.currentIndex === 1 ? "↓" : "↑"
                Accessible.name: bridge.translate("Opções da biblioteca") + " · " + text + " · " + orderLabel
                onClicked: viewPanel.visible ? viewPanel.close() : viewPanel.open()
                Popup {
                    id: viewPanel
                    objectName: "localLibraryOptionsPanel"
                    x: viewOptions.width - width
                    y: viewOptions.height + 6
                    width: Math.min(460 * bridge.fontScale, Overlay.overlay.width - 16)
                    height: Math.min(fields.implicitHeight + topPadding + bottomPadding, Overlay.overlay.height - 16)
                    padding: 12
                    margins: 8
                    focus: true
                    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                    onOpened: sortField.forceActiveFocus()
                    onClosed: viewOptions.forceActiveFocus()
                    background: Card { tintPopup: true }
                    contentItem: OndaScrollView {
                        ScrollBar.vertical.policy: contentHeight > availableHeight ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                        rightPadding: contentHeight > availableHeight ? 14 : 0
                        contentWidth: availableWidth
                        contentHeight: fields.implicitHeight
                        ColumnLayout {
                            id: fields
                            width: parent.width
                            spacing: 8
                            Label {
                                text: bridge.translate("Ordenar por")
                                color: bridge.palette.muted
                                font.weight: Font.DemiBold
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                ChoiceBox {
                                    id: sortField
                                    objectName: "localLibrarySortField"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    model: library.sortLabels
                                    currentIndex: library.savedFilters.sort ?? 0
                                    Accessible.name: bridge.translate("Ordenar por")
                                    onActivated: index => library.saveFilters({sort: index, order: index === 4 || index === 5 ? 1 : 0})
                                }
                                ChoiceBox {
                                    id: sortOrder
                                    objectName: "localLibrarySortOrder"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    model: ["Crescente", "Decrescente"]
                                    currentIndex: library.savedFilters.order ?? 0
                                    onActivated: index => library.saveFilters({order: index})
                                    Accessible.name: bridge.translate("Ordem")
                                }
                            }
                            Label {
                                Layout.topMargin: 4
                                text: bridge.translate("Filtros")
                                color: bridge.palette.muted
                                font.weight: Font.DemiBold
                            }
                            GridLayout {
                                Layout.fillWidth: true
                                columns: 1
                                columnSpacing: 10
                                rowSpacing: 6
                                Label { text: bridge.translate("Duração") }
                                ChoiceBox {
                                    id: durationFilter
                                    objectName: "localLibraryDurationFilter"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    model: ["Qualquer duração", "Menos de 3 min", "De 3 a menos de 6 min", "6 min ou mais"]
                                    currentIndex: library.savedFilters.duration ?? 0
                                    onActivated: index => library.saveFilters({duration: index})
                                    Accessible.name: bridge.translate("Duração")
                                }
                                Label { text: bridge.translate("Data de adição") }
                                ChoiceBox {
                                    id: addedFilter
                                    objectName: "localLibraryAddedFilter"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    model: library.dateChoices
                                    currentIndex: library.savedFilters.added ?? 0
                                    onActivated: index => library.saveFilters({added: index})
                                    Accessible.name: bridge.translate("Data de adição")
                                    Accessible.description: bridge.translate("Usa a data de criação do arquivo.")
                                    ToolTip.visible: hovered && !popup.visible
                                    ToolTip.delay: 450
                                    ToolTip.text: displayText + "\n" + Accessible.description
                                }
                                Label { text: bridge.translate("Data de modificação") }
                                ChoiceBox {
                                    id: modifiedFilter
                                    objectName: "localLibraryModifiedFilter"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    model: library.dateChoices
                                    currentIndex: library.savedFilters.modified ?? 0
                                    onActivated: index => library.saveFilters({modified: index})
                                    Accessible.name: bridge.translate("Data de modificação")
                                }
                            }
                            Label {
                                Layout.topMargin: 4
                                text: bridge.translate("Visualização")
                                color: bridge.palette.muted
                            }
                            ChoiceBox {
                                objectName: "localLibraryViewMode"
                                Layout.fillWidth: true
                                model: ["Lista", "Grade"]
                                currentIndex: library.grid ? 1 : 0
                                Accessible.name: bridge.translate("Visualização")
                                onActivated: workspace.setSetting("folder_library_view", currentText)
                            }
                            Label {
                                Layout.topMargin: 4
                                text: bridge.translate("Tamanho dos cards")
                                color: bridge.palette.muted
                                font.weight: Font.DemiBold
                            }
                            ChoiceBox {
                                objectName: "localLibraryCardSize"
                                Layout.fillWidth: true
                                model: ["Pequeno", "Médio", "Grande"]
                                currentIndex: model.indexOf(library.cardSize)
                                Accessible.name: bridge.translate("Tamanho dos cards")
                                onActivated: workspace.setSetting("folder_library_card_size", currentText)
                            }
                        }
                    }
                }
            }
        }
        GridView {
            id: tracks
            objectName: "localLibraryTracks"
            Layout.fillWidth: true
            Layout.fillHeight: true
            readonly property real contentAreaWidth: Math.max(0, width - 20)
            readonly property real targetWidth: (library.cardSize === "Pequeno" ? 220 : library.cardSize === "Grande" ? 320 : 260) * bridge.fontScale
            readonly property int columns: Math.max(1, Math.floor(contentAreaWidth / targetWidth))
            cellWidth: library.grid ? contentAreaWidth / columns : contentAreaWidth
            cellHeight: library.grid ? cellWidth + Math.ceil(142 * bridge.fontScale) : Math.max(library.coverSize, 40 * bridge.fontScale) + (library.cardSize === "Pequeno" ? 12 : 18)
            clip: true
            ScrollBar.vertical: OndaScrollBar {}
            model: {
                const term = search.text.trim().toLowerCase()
                const now = Date.now() / 1000
                const addedSince = library.dateCutoff(addedFilter.currentIndex, now)
                const modifiedSince = library.dateCutoff(modifiedFilter.currentIndex, now)
                const durationIndex = durationFilter.currentIndex
                const minDuration = [0, 0, 180, 360][durationIndex]
                const maxDuration = [Infinity, 180, 360, Infinity][durationIndex]
                const key = library.sortKeys[sortField.currentIndex] || "title"
                const direction = sortOrder.currentIndex === 1 ? -1 : 1
                return library.rows.filter(row =>
                    (!term || [row.title, row.artist, row.album, row.genre, row.format].join(" ").toLowerCase().includes(term))
                    && (durationIndex <= 0 || (row.duration > 0 && row.duration >= minDuration && row.duration < maxDuration))
                    && (addedSince === -Infinity || (row.added != null && row.added >= addedSince))
                    && (modifiedSince === -Infinity || (row.modified != null && row.modified >= modifiedSince))
                ).sort((left, right) => {
                    const a = left[key]
                    const b = right[key]
                    const missingA = a == null || a === "" || (key === "duration" && a <= 0)
                    const missingB = b == null || b === "" || (key === "duration" && b <= 0)
                    if (missingA || missingB)
                        return Number(missingA) - Number(missingB)
                    return direction * (typeof a === "number" ? a - b : a.toLowerCase().localeCompare(b.toLowerCase()))
                })
            }
            EmptyState {
                anchors.fill: parent
                visible: !library.scanning && tracks.count === 0
                heading: bridge.translate("Nenhuma faixa para mostrar")
            }
            delegate: Card {
                id: localTrack
                objectName: "localLibraryTrack"
                required property var modelData
                required property int index
                readonly property bool selected: library.selected.includes(modelData.path)
                readonly property real verticalInset: library.cardSize === "Pequeno" ? 4 : 7
                width: tracks.cellWidth - (library.grid ? 8 : 0)
                height: tracks.cellHeight - (library.grid ? 8 : 4)
                radius: 9
                color: selected ? Qt.tint(surfaceColor, Qt.alpha(bridge.palette.accent, .14))
                    : trackHover.hovered ? Qt.tint(surfaceColor, Qt.alpha(bridge.palette.text, .06)) : surfaceColor
                border.color: selected ? bridge.palette.accent : bridge.palette.line
                HoverHandler { id: trackHover }
                TapHandler {
                    acceptedButtons: Qt.RightButton
                    onTapped: contextMenu.popup()
                }
                OndaMenu {
                    id: contextMenu
                    objectName: "localLibraryContextMenu"
                    OndaMenuItem { text: bridge.translate("Reproduzir"); onTriggered: workspace.invoke("folder_library_play", {path: localTrack.modelData.path}) }
                    OndaMenuItem { text: bridge.translate("Adicionar à fila"); onTriggered: workspace.invoke("folder_library_enqueue", {path: localTrack.modelData.path}) }
                    OndaMenuItem { text: bridge.translate("Editar"); onTriggered: workspace.invoke("folder_library_edit", {path: localTrack.modelData.path}) }
                    OndaMenuItem { text: bridge.translate("Abrir pasta"); onTriggered: workspace.invoke("folder_library_open_folder", {path: localTrack.modelData.path}) }
                }
                RowLayout {
                    id: track
                    visible: !library.grid
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: localTrack.verticalInset
                    anchors.bottomMargin: localTrack.verticalInset
                    spacing: 8
                    CheckBox {
                        id: trackCheck
                        checked: localTrack.selected
                        Accessible.name: bridge.translate("Selecionar") + " " + modelData.title
                        indicator: Rectangle {
                            implicitWidth: 18
                            implicitHeight: 18
                            x: trackCheck.leftPadding
                            y: (trackCheck.height - height) / 2
                            radius: 4
                            color: trackCheck.checked ? bridge.palette.accent : "transparent"
                            border.color: trackCheck.checked || trackCheck.activeFocus ? bridge.palette.accent : bridge.palette.muted
                            LineIcon {
                                anchors.fill: parent
                                anchors.margins: 1
                                glyph: "check"
                                ink: bridge.palette.accent_text
                                visible: trackCheck.checked
                            }
                        }
                        onToggled: library.toggleTrack(modelData.path)
                    }
                    Rectangle {
                        Layout.preferredWidth: library.coverSize
                        Layout.preferredHeight: library.coverSize
                        radius: artwork.cornerRadius
                        color: bridge.palette.input
                        RoundedArtwork {
                            id: artwork
                            anchors.fill: parent
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            source: !library.grid && modelData.cover ? "data:image/png;base64," + modelData.cover : ""
                        }
                        LineIcon {
                            anchors.centerIn: parent
                            glyph: "music"
                            ink: bridge.palette.muted
                            visible: artwork.status !== Image.Ready
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        spacing: 2
                        Label {
                            Layout.fillWidth: true
                            font.pixelSize: Math.round(14 * bridge.fontScale)
                            font.weight: Font.DemiBold
                            text: modelData.title
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                        }
                        Label {
                            Layout.fillWidth: true
                            font.pixelSize: Math.round(12 * bridge.fontScale)
                            color: bridge.palette.muted
                            text: [modelData.artist, modelData.album, modelData.format].filter(Boolean).join(" · ")
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                        }
                    }
                    Label {
                        Layout.minimumWidth: implicitWidth
                        horizontalAlignment: Text.AlignRight
                        color: bridge.palette.muted
                        font.pixelSize: Math.round(12 * bridge.fontScale)
                        text: {
                            const duration = Math.floor(modelData.duration)
                            if (!(modelData.duration > 0))
                                return "—"
                            return Math.floor(duration / 60) + ":" + String(duration % 60).padStart(2, "0")
                        }
                    }
                    QueueIconButton {
                        text: bridge.translate("Reproduzir")
                        glyph: "play"
                        onClicked: workspace.invoke("folder_library_play", {path: modelData.path})
                    }
                    QueueIconButton {
                        text: bridge.translate("Adicionar à fila")
                        glyph: "queue-add"
                        onClicked: workspace.invoke("folder_library_enqueue", {path: modelData.path})
                    }
                    QueueIconButton {
                        text: bridge.translate("Editar")
                        glyph: "metadata"
                        onClicked: workspace.invoke("folder_library_edit", {path: modelData.path})
                    }
                }
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    visible: library.grid
                    spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        CheckBox {
                            checked: localTrack.selected
                            Accessible.name: bridge.translate("Selecionar") + " " + modelData.title
                            onToggled: library.toggleTrack(modelData.path)
                        }
                        Item { Layout.fillWidth: true }
                        QueueIconButton { text: bridge.translate("Editar"); glyph: "metadata"; onClicked: workspace.invoke("folder_library_edit", {path: modelData.path}) }
                    }
                    Rectangle {
                        Layout.fillWidth: true
                        objectName: "localLibraryGridCover"
                        Layout.preferredHeight: width
                        Layout.minimumHeight: width
                        Layout.maximumHeight: width
                        color: bridge.palette.input
                        radius: gridArtwork.cornerRadius
                        RoundedArtwork {
                            id: gridArtwork
                            anchors.fill: parent
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            source: library.grid && modelData.cover ? "data:image/png;base64," + modelData.cover : ""
                        }
                        LineIcon { anchors.centerIn: parent; glyph: "music"; ink: bridge.palette.muted; visible: gridArtwork.status !== Image.Ready }
                    }
                    Label { Layout.fillWidth: true; text: modelData.title; font.weight: Font.DemiBold; elide: Text.ElideRight; textFormat: Text.PlainText }
                    Label { Layout.fillWidth: true; text: [modelData.artist, modelData.album, modelData.format].filter(Boolean).join(" · "); color: bridge.palette.muted; elide: Text.ElideRight; textFormat: Text.PlainText }
                    RowLayout {
                        Layout.fillWidth: true
                        QueueIconButton { text: bridge.translate("Reproduzir"); glyph: "play"; onClicked: workspace.invoke("folder_library_play", {path: modelData.path}) }
                        ActionButton { Layout.fillWidth: true; compact: library.cardSize === "Pequeno"; text: bridge.translate("Adicionar à fila"); onClicked: workspace.invoke("folder_library_enqueue", {path: modelData.path}) }
                    }
                }
                MouseArea {
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    onPressed: function (mouse) {
                        mouse.accepted = !!(mouse.modifiers & (Qt.ControlModifier | Qt.ShiftModifier))
                    }
                    onClicked: function (mouse) {
                        if (mouse.modifiers & Qt.ShiftModifier)
                            library.selectRange(localTrack.index, !!(mouse.modifiers & Qt.ControlModifier))
                        else if (mouse.modifiers & Qt.ControlModifier)
                            library.toggleTrack(localTrack.modelData.path)
                    }
                }
            }
        }
        Label {
            Layout.fillWidth: true
            text: library.scanning ? bridge.translate("Carregando músicas…") : tracks.count + " · " + library.selected.length + " " + bridge.translate("selecionadas")
        }
        RowLayout {
            visible: !!library.sendStatus || !!library.receiveStatus
            Label { visible: !!library.sendStatus; text: bridge.translate(library.sendStatus) }
            Label { visible: !!library.receiveStatus; text: bridge.translate(library.receiveStatus) }
        }
        Label {
            Layout.fillWidth: true
            visible: library.receiveFolder !== ""
            text: library.receiveFolder
            elide: Text.ElideMiddle
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            ActionButton {
                visible: library.receiveFolder !== ""
                text: bridge.translate("Parar de receber")
                onClicked: workspace.invoke("folder_library_stop_receive", {})
            }
            ChoiceBox { id: recipient; model: library.devices.map(device => device.name) }
            ActionButton {
                text: bridge.translate("Cancelar envio")
                onClicked: workspace.invoke("folder_library_clear_share", {})
            }
            ActionButton {
                text: bridge.translate("Enviar ao Android")
                primary: true
                enabled: library.selected.length > 0 && library.selected.length <= 100
                    && recipient.currentIndex >= 0 && recipient.currentIndex < library.devices.length
                    && !workspace.activityValue(workspace.statusRevision, "busy").includes("folder_library_transfer")
                onClicked: workspace.invoke("folder_library_share", {paths: library.selected, device: library.devices[recipient.currentIndex].id})
            }
        }
    }
}
