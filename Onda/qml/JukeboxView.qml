import QtQuick
import QtQuick.Window
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import Onda 1.0

OndaScrollView {
    id: page
    property color adjustmentSurface: bridge.palette.surface

    property var scrollTopButton: ScrollToTop {
        target: page.contentItem
        viewport: page
    }
    objectName: "jukeboxView"
    readonly property string trackCardSize: workspace.preferences.playback_card_size || "Padrão"
    readonly property int trackArtworkSize: trackCardSize === "Muito pequeno" ? (availableWidth < 600 ? 40 : 48) : trackCardSize === "Pequeno" ? (availableWidth < 600 ? 64 : 80) : trackCardSize === "Grande" ? (availableWidth < 600 ? 128 : 220) : (availableWidth < 600 ? 96 : 146)
    readonly property int trackColumns: availableWidth < (trackCardSize === "Grande" ? 1000 : 850) ? 2 : 3
    readonly property bool canMarkStart: bridge.stateValue(bridge.stateRevision, "ready")
    readonly property bool hasSectionStart: bridge.repeatSectionMarks.length > 0 && bridge.repeatSectionMarks[0] >= 0
    readonly property bool canMarkEnd: bridge.stateValue(bridge.stateRevision, "ready")
    readonly property bool hasSectionEnd: bridge.repeatSectionMarks.length > 0 && bridge.repeatSectionMarks[1] >= 0
    function toggleSectionEnd() {
        if (hasSectionEnd)
            bridge.clearSectionEnd();
        else
            bridge.markSectionEnd();
    }
    function toggleSectionStart() {
        if (hasSectionStart)
            bridge.clearSectionStart();
        else
            bridge.markSectionStart();
    }
    contentWidth: availableWidth
    clip: true
    OndaMenu {
        id: jukeboxActions
        objectName: "jukeboxContextMenu"
        OndaMenuItem {
            text: bridge.translate("Abrir arquivo")
            onTriggered: fileDialog.open()
        }
        OndaMenuItem {
            text: bridge.translate("Fila de reprodução")
            onTriggered: workspace.setOption("jukeboxQueueOpen", true)
        }
        OndaMenuItem {
            text: bridge.translate("Reproduzir / Pausar")
            enabled: bridge.stateValue(bridge.stateRevision, "ready")
            onTriggered: bridge.playPause()
        }
        OndaMenuItem {
            text: bridge.translate("Buscar letra online")
            enabled: bridge.stateValue(bridge.stateRevision, "ready")
            onTriggered: workspace.invoke("lyrics_online", {
                jukebox: true
            })
        }
        OndaMenuItem {
            objectName: "markSectionStartMenuItem"
            text: bridge.translate(page.hasSectionStart ? "Limpar início" : "Marcar início")
            enabled: page.canMarkStart
            onTriggered: page.toggleSectionStart()
        }
        OndaMenuItem {
            objectName: "markSectionEndMenuItem"
            text: bridge.translate(page.hasSectionEnd ? "Limpar fim" : "Marcar fim")
            enabled: page.canMarkEnd
            onTriggered: page.toggleSectionEnd()
        }
        OndaMenuItem {
            text: bridge.translate("Ajustar tom")
            onTriggered: pitchPopup.open()
        }
        OndaMenuItem {
            text: bridge.translate("Equalizador")
            onTriggered: equalizer.open()
        }
    }
    TapHandler {
        enabled: !workspace.optionValue(workspace.optionsRevision, "jukeboxQueueOpen") && !bridge.stateValue(bridge.stateRevision, "results").length
        acceptedButtons: Qt.RightButton
        onTapped: jukeboxActions.popup()
    }

    FileDialog {
        id: fileDialog
        title: bridge.translate("Abrir arquivo")
        nameFilters: [bridge.translate("Áudio") + " (*.mp3 *.m4a *.flac *.wav *.ogg *.opus *.aac *.webm)", bridge.translate("Todos os arquivos") + " (*)"]
        onAccepted: bridge.openFile(selectedFile)
    }
    property bool adjustmentsExpanded: true
    property string currentLyric: ""
    property string currentLine: ""
    Timer {
        interval: 100
        running: page.visible
        repeat: true
        onTriggered: {
            var frame = workspace.lyricsClock(true);
            page.currentLyric = frame.text;
            page.currentLine = String(frame.active);
        }
    }
    Popup {
        id: pitchPopup
        objectName: "playbackPitchPopup"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(360, parent.width - 32)
        modal: true
        focus: true
        padding: 16
        background: Card { tintPopup: true }
        contentItem: ColumnLayout {
            RowLayout {
                Layout.fillWidth: true
                Label {
                    Layout.fillWidth: true
                    text: bridge.translate("Tom") + " · " + (toneControl.value > 0 ? "+" : "") + Math.round(toneControl.value) + " st"
                    color: bridge.palette.text
                }
                ActionButton {
                    text: bridge.translate("Restaurar tom")
                    objectName: "unifiedPitchReset"
                    enabled: toneControl.value !== 0
                    onClicked: workspace.setOption("pitch_shift", 0)
                }
            }
            OndaSlider {
                id: toneControl
                objectName: "unifiedPitchSlider"
                Layout.fillWidth: true
                from: -12
                to: 12
                stepSize: 1
                value: workspace.optionValue(workspace.optionsRevision, "pitch_shift")
                Accessible.name: bridge.translate("Tom")
                onMoved: if (!pressed) workspace.setOption("pitch_shift", Math.round(value))
                onPressedChanged: if (!pressed) workspace.setOption("pitch_shift", Math.round(value))
            }
            Label {
                Layout.fillWidth: true
                text: bridge.translate("Altera o tom sem mudar a velocidade.")
                color: bridge.palette.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
        }
    }
    EqualizerPopup {
        id: equalizer
    }
    TimerPopup {
        id: timerPopup
    }
    ColumnLayout {
        width: page.availableWidth
        spacing: Math.round(16 * bridge.spacing)
        GridLayout {
            Layout.fillWidth: true
            columns: page.availableWidth < 680 * bridge.fontScale ? 2 : 3
            columnSpacing: Math.round(10 * bridge.spacing)
            rowSpacing: 8
            OndaTextField {
                id: query
                objectName: "playbackSearchField"
                Layout.columnSpan: page.availableWidth < 680 * bridge.fontScale ? 2 : 1
                Layout.minimumWidth: 0
                Layout.fillWidth: true
                implicitHeight: 44
                placeholderText: bridge.translate("Música, artista ou link de música, álbum ou playlist")
                selectByMouse: true
                color: bridge.palette.text
                placeholderTextColor: Qt.tint(bridge.palette.muted, Qt.alpha(bridge.palette.text, .45 * (query.Window.window?.controlTintLevel ?? 0)))
                font.pixelSize: Math.round(14 * bridge.fontScale)
                background: Rectangle {
                    radius: 8
                    color: Qt.alpha(bridge.palette.surface, 1 - .36 * (query.Window.window?.controlTintLevel ?? 0))
                    border.color: query.activeFocus ? bridge.palette.accent : bridge.palette.line
                    border.width: query.activeFocus ? 2 : 1
                }
                onAccepted: if (!bridge.stateValue(bridge.stateRevision, "busy"))
                    bridge.search(text)
            }
            ActionButton {
                Layout.fillWidth: page.availableWidth < 680 * bridge.fontScale
                objectName: "playbackSearchButton"
                primary: true
                text: bridge.translate(bridge.stateValue(bridge.stateRevision, "busy") ? "Cancelar" : "Pesquisar")
                enabled: true
                onClicked: if (bridge.stateValue(bridge.stateRevision, "busy"))
                    bridge.cancelOperation()
                else
                    bridge.search(query.text)
            }
            ActionButton {
                Layout.fillWidth: page.availableWidth < 680 * bridge.fontScale
                text: bridge.translate("Abrir arquivo")
                enabled: !bridge.stateValue(bridge.stateRevision, "busy")
                onClicked: fileDialog.open()
            }
        }
        Card {
            Layout.fillWidth: true
            implicitHeight: resultList.count ? Math.min(282, resultList.contentHeight + 58) : 0
            visible: implicitHeight > 0
            clip: true
            Behavior on implicitHeight {
                NumberAnimation {
                    duration: bridge.animations ? 160 : 0
                    easing.type: Easing.OutCubic
                }
            }
            RowLayout {
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: 8
                Label {
                    Layout.fillWidth: true
                    text: bridge.translate("Resultados")
                    color: bridge.palette.text
                }
                PlaybackButton {
                    objectName: "closeJukeboxSearch"
                    glyph: "close"
                    Accessible.name: bridge.translate("Fechar pesquisa")
                    ToolTip.visible: hovered
                    ToolTip.text: Accessible.name
                    onClicked: bridge.closeSearch()
                }
            }
            OndaListView {
                id: resultList
                objectName: "playbackSearchResults"
                anchors.fill: parent
                anchors.margins: 6
                anchors.topMargin: 56
                clip: true
                model: bridge.playbackSearchResults
                delegate: ItemDelegate {
                    required property var entry
                    readonly property var modelData: entry
                    required property int index
                    Component.onCompleted: workspace.invoke("request_card_details", {
                        model: "jukeboxSearch",
                        source: modelData.source_url || ""
                    })
                    ListView.onReused: workspace.invoke("request_card_details", {
                        model: "jukeboxSearch",
                        source: modelData.source_url || ""
                    })
                    OndaMenu {
                        id: resultActions
                        OndaMenuItem {
                            text: bridge.translate("Reproduzir")
                            onTriggered: bridge.selectResult(index)
                        }
                        OndaMenuItem {
                            text: bridge.translate("Adicionar à fila")
                            onTriggered: bridge.enqueueResult(index)
                        }
                        OndaMenuItem {
                            text: bridge.translate("Ver no catálogo")
                            onTriggered: workspace.invoke("open_url", {
                                url: modelData.source_url
                            })
                        }
                        OndaMenuItem {
                            text: bridge.translate("Copiar link")
                            onTriggered: workspace.invoke("copy_link", {
                                url: modelData.source_url
                            })
                        }
                    }
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: resultActions.popup()
                    }

                    width: resultList.contentAreaWidth
                    height: 84
                    background: Rectangle {
                        radius: 6
                        color: parent.hovered || parent.down || parent.activeFocus ? bridge.palette.hover : "transparent"
                    }
                    contentItem: RowLayout {
                        Rectangle {
                            Layout.preferredWidth: 56
                            Layout.preferredHeight: 56
                            radius: 6
                            color: bridge.palette.input
                            RoundedArtwork {
                                id: searchCover
                                objectName: "jukeboxSearchArtwork"
                                anchors.fill: parent
                                source: modelData.cover || ""
                                fillMode: Image.PreserveAspectFit
                                sourceSize.width: 128
                                sourceSize.height: 128
                                asynchronous: true
                            }
                            LineIcon {
                                anchors.centerIn: parent
                                visible: searchCover.status !== Image.Ready
                                glyph: "music"
                                ink: bridge.palette.muted
                                width: 24
                                height: 24
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 4
                            Label {
                                Layout.fillWidth: true
                                text: modelData.title
                                font.weight: Font.DemiBold
                                color: bridge.palette.text
                                elide: Text.ElideRight
                            }
                            Label {
                                Layout.fillWidth: true
                                text: modelData.artist
                                color: bridge.palette.muted
                                elide: Text.ElideRight
                            }
                            Label {
                                Layout.fillWidth: true
                                text: workspace.albumReleaseText(modelData)
                                color: bridge.palette.muted
                                elide: Text.ElideRight
                            }
                        }
                        ActionButton {
                            text: bridge.translate("Adicionar à fila")
                            onClicked: {
                                bridge.enqueueResult(index);
                            }
                        }
                    }
                    onClicked: bridge.selectResult(index)
                }
            }
        }
        OndaProgressBar {
            objectName: "playbackPreparationProgress"
            Layout.fillWidth: true
            readonly property var selectedProgress: bridge.queuePreparation[bridge.searchPlaybackEntry]
            visible: bridge.stateValue(bridge.stateRevision, "busy") || selectedProgress !== undefined
            from: 0
            to: 100
            value: selectedProgress === undefined ? bridge.stateValue(bridge.stateRevision, "progress") : selectedProgress
            indeterminate: value === 0
        }
        Card {
            objectName: "playbackTrackCard"
            color: page.adjustmentSurface
            Layout.fillWidth: true
            implicitHeight: trackLayout.implicitHeight + (page.trackCardSize === "Muito pequeno" ? 8 : 20)
            clip: true
            GridLayout {
                id: trackLayout
                columns: page.trackColumns
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: page.trackCardSize === "Muito pequeno" ? 4 : 10
                columnSpacing: Math.round((page.trackCardSize === "Muito pequeno" ? 6 : 16) * bridge.spacing)
                rowSpacing: page.trackCardSize === "Muito pequeno" ? 2 : 12
                Rectangle {
                    Layout.preferredWidth: page.trackArtworkSize
                    objectName: "playbackMainArtwork"
                    Layout.preferredHeight: Layout.preferredWidth
                    radius: 8
                    color: bridge.palette.input
                    clip: true
                    RoundedArtwork {
                        id: playbackArtwork
                        anchors.fill: parent
                        source: bridge.currentMetadata.cover_url || bridge.stateValue(bridge.stateRevision, "cover")
                        fallbackSource: bridge.stateValue(bridge.stateRevision, "cover")
                        sourceSize.width: 768
                        sourceSize.height: 768
                        fillMode: Image.PreserveAspectCrop
                        visible: source.toString().length > 0
                    }
                    LineIcon {
                        anchors.centerIn: parent
                        visible: playbackArtwork.status !== Image.Ready
                        glyph: "music"
                        ink: bridge.palette.muted
                        width: 38
                        height: 38
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: Math.round((page.trackCardSize === "Muito pequeno" ? 1 : 5) * bridge.spacing)
                    Text {
                        Layout.fillWidth: true
                        text: bridge.stateValue(bridge.stateRevision, "title")
                        wrapMode: Text.Wrap
                        color: bridge.palette.text
                        font.pixelSize: Math.round((page.trackCardSize === "Muito pequeno" ? 11 : page.trackCardSize === "Pequeno" ? 19 : page.trackCardSize === "Grande" ? 28 : 23) * bridge.fontScale)
                        font.weight: Font.DemiBold
                    }
                    Text {
                        Layout.fillWidth: true
                        text: bridge.stateValue(bridge.stateRevision, "artist")
                        visible: text.length > 0
                        wrapMode: Text.Wrap
                        color: bridge.palette.text
                        font.pixelSize: Math.round((page.trackCardSize === "Muito pequeno" ? 9 : page.trackCardSize === "Pequeno" ? 14 : page.trackCardSize === "Grande" ? 20 : 17) * bridge.fontScale)
                    }
                    Text {
                        Layout.fillWidth: true
                        text: workspace.albumReleaseText(bridge.currentMetadata)
                        visible: text.length > 0
                        wrapMode: Text.Wrap
                        color: bridge.palette.muted
                        font.pixelSize: Math.round((page.trackCardSize === "Muito pequeno" ? 9 : page.trackCardSize === "Pequeno" ? 9 : page.trackCardSize === "Grande" ? 18 : 16) * bridge.fontScale)
                    }
                    Text {
                        Layout.fillWidth: true
                        text: bridge.stateValue(bridge.stateRevision, "paused") ? bridge.translate("Pausado.") : bridge.stateValue(bridge.stateRevision, "status")
                        wrapMode: Text.Wrap
                        color: bridge.stateValue(bridge.stateRevision, "playing") ? bridge.palette.accent : bridge.palette.muted
                        font.pixelSize: Math.round((page.trackCardSize === "Muito pequeno" ? 9 : 14) * bridge.fontScale)
                    }
                }
                AnimatedLyric {
                    Layout.columnSpan: page.trackColumns === 2 ? 2 : 1
                    Layout.fillWidth: true
                    Layout.preferredWidth: 300
                    Layout.maximumHeight: page.trackCardSize === "Muito pequeno" ? 40 : 100
                    font.pixelSize: Math.round((page.trackCardSize === "Muito pequeno" ? 10 : 20) * bridge.fontScale)
                    Layout.alignment: Qt.AlignVCenter
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    clip: true
                    lineKey: page.currentLine
                    text: page.currentLyric
                    textFormat: Text.RichText
                    visible: text.length > 0
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                text: bridge.translate("Ajustes de reprodução")
                Layout.minimumWidth: 0
                wrapMode: Text.Wrap
                color: bridge.palette.text
                font.weight: Font.DemiBold
            }
            ActionButton {
                objectName: "playbackAdjustmentsToggle"
                text: bridge.translate(page.adjustmentsExpanded ? "Ocultar ajustes" : "Mostrar ajustes")
                onClicked: page.adjustmentsExpanded = !page.adjustmentsExpanded
            }
            ChoiceBox {
                objectName: "playbackTrackCardSize"
                Layout.preferredWidth: 140
                model: ["Muito pequeno", "Pequeno", "Padrão", "Grande"]
                currentIndex: Math.max(0, model.indexOf(page.trackCardSize))
                onActivated: workspace.setSetting("playback_card_size", currentText)
                Accessible.name: bridge.translate("Tamanho do card principal")
                ToolTip.visible: hovered
                ToolTip.text: bridge.translate("Tamanho do card principal")
            }
        }
        ActionButton {
            readonly property int pitch: workspace.optionValue(workspace.optionsRevision, "pitch_shift")
            visible: pitch !== 0
            text: bridge.translate("Tom") + " " + (pitch > 0 ? "+" : "") + pitch + " st"
            onClicked: pitchPopup.open()
        }
        GridLayout {
            Layout.fillWidth: true
            columns: page.availableWidth >= 1100 ? 3 : page.availableWidth >= 700 ? 2 : 1
            columnSpacing: 16
            rowSpacing: 16
            UnifiedEffectsCard {
                color: page.adjustmentSurface
                visible: page.adjustmentsExpanded
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 330
            }
            Card {
                objectName: "playbackJukeboxCard"
                color: page.adjustmentSurface
                visible: page.adjustmentsExpanded
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 330
                implicitHeight: 405
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 20
                    spacing: 12
                    OndaSwitch {
                        objectName: "unifiedJukeboxEnabled"
                        Layout.fillWidth: true
                        text: bridge.translate("Jukebox infinito")
                        checked: !bridge.playbackParams.normal
                        onToggled: bridge.setParams(variation.value, smooth.value, page.volume, !checked)
                    }
                    Item {
                        id: sharedGraph
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumHeight: 100
                        BeatGraph {
                            anchors.fill: parent
                            graphData: page.visible ? bridge.graph : ({
                                    count: 64,
                                    links: [],
                                    flow: []
                                })
                            accent: bridge.palette.accent
                            muted: bridge.palette.muted
                        }
                        Rectangle {
                            readonly property real radiusOrbit: Math.min(sharedGraph.width, sharedGraph.height) * .42
                            x: sharedGraph.width / 2 + bridge.cursor.x * radiusOrbit - width / 2
                            y: sharedGraph.height / 2 + bridge.cursor.y * radiusOrbit - height / 2
                            width: 12
                            height: 12
                            radius: 6
                            color: bridge.palette.accent
                        }
                        MouseArea {
                            anchors.fill: parent
                            enabled: bridge.stateValue(bridge.stateRevision, "ready")
                            onClicked: function (mouse) {
                                const dx = mouse.x - width / 2, dy = mouse.y - height / 2, r = Math.min(width, height) * .42;
                                if (Math.abs(Math.sqrt(dx * dx + dy * dy) - r) < 22)
                                    bridge.seek(Math.round(((Math.atan2(dy, dx) + Math.PI / 2 + 2 * Math.PI) % (2 * Math.PI)) / (2 * Math.PI) * bridge.graph.count) % bridge.graph.count);
                            }
                        }
                    }
                    Label {
                        text: bridge.translate("Variação") + " · " + Math.round(variation.value) + "%"
                        color: bridge.palette.text
                    }
                    OndaSlider {
                        id: variation
                        Layout.fillWidth: true
                        value: bridge.playbackParams.variation
                        enabled: !bridge.playbackParams.normal
                        Accessible.name: bridge.translate("Variação")
                        onMoved: if (!pressed)
                            page.updateParams()
                        onPressedChanged: if (!pressed)
                            page.updateParams()
                    }
                    Label {
                        text: bridge.translate("Transição suave") + " · " + Math.round(smooth.value) + "%"
                        color: bridge.palette.text
                    }
                    OndaSlider {
                        id: smooth
                        Layout.fillWidth: true
                        value: bridge.playbackParams.smooth
                        enabled: !bridge.playbackParams.normal
                        Accessible.name: bridge.translate("Transição suave")
                        onMoved: if (!pressed)
                            page.updateParams()
                        onPressedChanged: if (!pressed)
                            page.updateParams()
                    }
                }
            }
            UnifiedQueue {
                color: page.adjustmentSurface
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: 330
                Layout.columnSpan: page.availableWidth >= 700 && page.availableWidth < 1100 ? 2 : 1
            }
        }
        Item {
            height: 8
        }
    }
    readonly property real volume: bridge.playbackParams.volume
    function updateParams() {
        bridge.setParams(variation.value, smooth.value, volume, bridge.playbackParams.normal);
    }
}
