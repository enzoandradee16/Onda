import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Popup {
    id: library
    objectName: "folderLibraryPopup"
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(900, parent.width - 44)
    height: Math.min(680, parent.height - 44)
    padding: 20
    modal: true
    focus: true
    property var selected: []
    readonly property var folders: workspace.optionValue(workspace.optionsRevision, "folderLibraryFolders") || []
    readonly property var rows: visible ? workspace.optionValue(workspace.optionsRevision, "folderLibraryRows") || [] : []
    readonly property bool scanning: workspace.activityValue(workspace.statusRevision, "busy").includes("folder_library_scan")
    onOpened: workspace.invoke("folder_library_reload", {})
    background: Card { tintPopup: true }
    contentItem: ColumnLayout {
        Label { text: bridge.translate("Biblioteca de pastas"); font.pixelSize: 24 }
        RowLayout {
            ActionButton { text: bridge.translate("Adicionar pasta"); onClicked: workspace.invoke("folder_library_add", {}) }
            ActionButton { text: bridge.translate("Atualizar"); enabled: !library.scanning; onClicked: workspace.invoke("folder_library_reload", {}) }
            ChoiceBox { id: folder; Layout.fillWidth: true; model: library.folders }
            ActionButton {
                text: bridge.translate("Remover pasta")
                enabled: folder.currentIndex >= 0
                onClicked: {
                    library.selected = []
                    workspace.invoke("folder_library_remove", {folder: folder.currentText})
                }
            }
        }
        OndaTextField {
            id: search
            Layout.fillWidth: true
            placeholderText: bridge.translate("Buscar por faixa, artista, álbum, gênero ou formato")
        }
        OndaListView {
            id: tracks
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 6
            model: {
                const term = search.text.trim().toLowerCase()
                return term ? library.rows.filter(row =>
                    [row.title, row.artist, row.album, row.genre, row.format].join(" ").toLowerCase().includes(term)
                ) : library.rows
            }
            delegate: Card {
                required property var modelData
                width: tracks.contentAreaWidth
                implicitHeight: track.implicitHeight + 12
                RowLayout {
                    id: track
                    anchors.fill: parent
                    anchors.margins: 6
                    CheckBox {
                        checked: library.selected.includes(modelData.path)
                        Accessible.name: modelData.title
                        onToggled: library.selected = checked
                            ? library.selected.concat([modelData.path])
                            : library.selected.filter(path => path !== modelData.path)
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Label { Layout.fillWidth: true; text: modelData.title; elide: Text.ElideRight; textFormat: Text.PlainText }
                        Label { Layout.fillWidth: true; text: [modelData.artist, modelData.album, modelData.format].filter(Boolean).join(" · "); elide: Text.ElideRight; textFormat: Text.PlainText }
                    }
                    ActionButton { text: bridge.translate("Reproduzir"); onClicked: { workspace.invoke("folder_library_play", {path: modelData.path}); library.close() } }
                    ActionButton { text: bridge.translate("Editar"); onClicked: { workspace.invoke("folder_library_edit", {path: modelData.path}); library.close() } }
                }
            }
        }
        Label {
            Layout.fillWidth: true
            text: library.scanning ? bridge.translate("Carregando músicas…") : tracks.count + " · " + library.selected.length + " " + bridge.translate("selecionadas")
        }
        Label {
            visible: remoteControl.state.paired && !!workspace.optionValue(workspace.optionsRevision, "folderLibraryShareCount")
            text: bridge.translate("Transferência disponível no Android.")
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            ActionButton {
                text: bridge.translate("Cancelar envio")
                onClicked: workspace.invoke("folder_library_clear_share", {})
            }
            ActionButton {
                text: bridge.translate("Enviar ao Android")
                primary: true
                enabled: library.selected.length > 0 && library.selected.length <= 100
                    && remoteControl.state.paired
                    && !workspace.activityValue(workspace.statusRevision, "busy").includes("folder_library_transfer")
                onClicked: workspace.invoke("folder_library_share", {paths: library.selected})
            }
            ActionButton { text: bridge.translate("Pronto"); onClicked: library.close() }
        }
    }
}
