import QtQuick
import QtQuick.Window
import QtQuick.Controls

ComboBox {
    id: control
    property var formatChoice: text => bridge.translate(text)
    displayText: control.formatChoice(currentText)
    implicitWidth: Math.max(implicitBackgroundWidth,
                            Math.min(320 * bridge.fontScale, selectedText.width + leftPadding + rightPadding + 4))
    ToolTip.visible: hovered && !popup.visible && selectedText.width > availableWidth
    ToolTip.text: displayText
    TextMetrics {
        id: selectedText
        font: control.font
        text: control.displayText
    }
    background: Rectangle {
        radius: 14
        color: Qt.alpha(bridge.palette.input, 1 - .36 * (control.Window.window?.controlTintLevel ?? 0))
        border.color: control.activeFocus ? bridge.palette.accent : bridge.palette.line
        implicitWidth: 140
        implicitHeight: 40
    }
    popup: Popup {
        y: control.height + 4
        width: control.width
        padding: 6
        implicitHeight: Math.min(contentItem.implicitHeight + topPadding + bottomPadding, 320)
        background: Rectangle {
            radius: 14
            color: bridge.palette.surface
            border.color: bridge.palette.line
        }
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            ScrollIndicator.vertical: ScrollIndicator {}
        }
    }
    delegate: ItemDelegate {
        id: option
        width: Math.max(0, control.popup.availableWidth - 8)
        highlighted: control.highlightedIndex === index
        readonly property bool selected: control.currentIndex === index
        text: control.formatChoice(String(control.textRole ? modelData[control.textRole] : modelData))
        contentItem: Label {
            text: option.text
            font: option.font
            color: option.highlighted || option.selected ? bridge.palette.accent_text : bridge.palette.text
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
        }
        background: Rectangle {
            radius: 9
            color: option.highlighted || option.selected ? bridge.palette.accent : bridge.palette.surface
        }
    }
}
