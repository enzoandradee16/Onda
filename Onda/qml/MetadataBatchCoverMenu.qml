import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: panel
    required property var artwork
    required property string preview
    property bool keepAspectRatio: true
    property bool hasSelection: false
    readonly property var pictures: artwork.items || []
    readonly property bool hasCover: pictures.length > 0
    readonly property bool canDescribe: hasCover && artwork.family !== "mp4"
    readonly property var types: [
        "Outro", "Ícone de arquivo", "Outro ícone", "Capa frontal", "Contracapa", "Encarte",
        "Mídia", "Artista principal", "Artista", "Regente", "Banda", "Compositor", "Letrista",
        "Local da gravação", "Durante a gravação", "Durante a apresentação", "Captura de vídeo",
        "Peixe ilustrativo", "Ilustração", "Logotipo do artista", "Logotipo da gravadora"
    ]
    signal command(string action, var parameters)
    function popup() { menu.popup(); }

    OndaMenu {
        id: menu
        objectName: "metadataBatchCoverMenu"
        OndaMenuItem { text: bridge.translate("Adicionar capa"); enabled: !!panel.artwork.source; onTriggered: panel.command("add", {}) }
        OndaMenuItem { text: bridge.translate("Remover capa"); enabled: panel.hasCover || panel.hasSelection; onTriggered: panel.command("remove", {}) }
        OndaMenuItem { text: bridge.translate("Substituir capa"); enabled: panel.hasCover; onTriggered: panel.command("replace", {}) }
        OndaMenuItem { text: bridge.translate("Extrair capa"); enabled: panel.hasCover; onTriggered: panel.command("extract", {}) }
        OndaMenuItem {
            text: bridge.translate("Ajustar capa")
            enabled: !!panel.preview
            onTriggered: { crop.imageSource = panel.preview; crop.openCrop(); }
        }
        MenuSeparator {}
        OndaMenuItem { text: bridge.translate("Gerenciar capas"); enabled: panel.hasCover; onTriggered: manager.open() }
        OndaMenuItem { text: bridge.translate("Definir tipo de capa"); enabled: panel.canDescribe; onTriggered: typeDialog.open() }
        OndaMenuItem { text: bridge.translate("Definir descrição da capa"); enabled: panel.canDescribe; onTriggered: panel.command("description", {}) }
        MenuSeparator {}
        OndaMenuItem { text: bridge.translate("Recortar capa"); enabled: panel.hasCover; onTriggered: panel.command("cut", {}) }
        OndaMenuItem { text: bridge.translate("Copiar capa"); enabled: panel.hasCover; onTriggered: panel.command("copy", {}) }
        OndaMenuItem { text: bridge.translate("Colar capa"); enabled: !!panel.artwork.source; onTriggered: panel.command("paste", {}) }
        MenuSeparator {}
        OndaMenuItem {
            id: aspectRatioItem
            objectName: "metadataBatchKeepAspectRatio"
            text: bridge.translate("Manter proporção da capa")
            checkable: true
            checked: panel.keepAspectRatio
            leftPadding: 36
            indicator: LineIcon {
                x: 10
                y: (aspectRatioItem.height - height) / 2
                width: 18
                height: 18
                glyph: "check"
                visible: aspectRatioItem.checked
                ink: aspectRatioItem.highlighted ? bridge.palette.accent_text : bridge.palette.text
            }
            onTriggered: panel.keepAspectRatio = checked
        }
        OndaMenuItem { text: bridge.translate("Descartar alterações da capa"); visible: !!panel.artwork.draft; onTriggered: panel.command("discard", {}) }
    }

    CoverCropPopup {
        id: crop
        listenToEditor: false
        onApplyCrop: parameters => panel.command("crop", parameters)
    }

    Dialog {
        id: manager
        objectName: "metadataBatchArtworkManager"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(460, parent.width - 32)
        title: bridge.translate("Gerenciar capas")
        modal: true
        standardButtons: Dialog.Close
        background: Card {}
        contentItem: ColumnLayout {
            RoundedArtwork {
                visible: !!panel.preview
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: 144
                Layout.preferredHeight: 144
                source: panel.preview
                fillMode: Image.PreserveAspectFit
            }
            OndaListView {
                Layout.fillWidth: true
                Layout.preferredHeight: Math.min(190, count * 36)
                model: panel.pictures
                delegate: ActionButton {
                    required property int index
                    required property var modelData
                    width: ListView.view.contentAreaWidth
                    height: 36
                    compact: true
                    primary: index === panel.artwork.index
                    text: (index + 1) + " · " + bridge.translate(panel.types[modelData.type]) +
                          (modelData.description ? " · " + modelData.description : "")
                    onClicked: panel.command("select", { index: index })
                }
            }
        }
    }

    Dialog {
        id: typeDialog
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(420, parent.width - 32)
        title: bridge.translate("Definir tipo de capa")
        modal: true
        standardButtons: Dialog.Ok | Dialog.Cancel
        background: Card {}
        onOpened: typeChoice.currentIndex = panel.pictures[panel.artwork.index]?.type || 0
        onAccepted: panel.command("type", { type: typeChoice.currentIndex })
        contentItem: ChoiceBox {
            id: typeChoice
            model: panel.types.map(label => bridge.translate(label))
        }
    }
}
