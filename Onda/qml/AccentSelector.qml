import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: root
    property string value: bridge.accent
    readonly property bool custom: /^#[0-9a-fA-F]{6}$/.test(value)
    property var picker: null
    signal selected(string color)
    ChoiceBox {
        Layout.fillWidth: true
        model: bridge.accents
        currentIndex: root.custom ? -1 : model.indexOf(root.value)
        displayText: bridge.translate(root.custom ? "Cor personalizada" : root.value) + (root.custom ? " · " + root.value : "")
        onActivated: root.selected(model[index])
    }
    ActionButton {
        objectName: "customAccentButton"
        text: bridge.translate("Cor personalizada")
        onClicked: {
            if (!root.picker)
                root.picker = pickerComponent.createObject(root)
            root.picker.open()
        }
    }
    Component {
        id: pickerComponent
        CustomAccentPopup {
            initialColor: root.custom ? root.value : bridge.accentHex
            onSelected: function (color) {
                root.selected(color);
            }
        }
    }
}
