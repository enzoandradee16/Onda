import QtQuick
import QtQuick.Window
import QtQuick.Controls
import QtQuick.Layouts
Rectangle {
    id: side
    objectName: "sidebar"
    signal settingsRequested()
    property bool albumTinted: false
    readonly property color secondaryInk: albumTinted ? bridge.palette.text : bridge.palette.muted
    readonly property color activeInk: albumTinted ? bridge.palette.text : bridge.palette.accent
    property bool collapsed: false
    property bool narrowWindow: false
    property bool expandedWhileNarrow: false
    readonly property bool compact: collapsed || (narrowWindow && !expandedWhileNarrow)
    onNarrowWindowChanged: if (!narrowWindow) expandedWhileNarrow = false
    function setCollapsed(value) {
        collapsed = value
        expandedWhileNarrow = narrowWindow && !value
    }
    property bool resizing: false
    property real resizeWidth: 220
    clip: true
    property real panelWidth: compact ? 76 : (resizing ? resizeWidth : (workspace.preferences.sidebar_width || 220))
    Layout.preferredWidth: panelWidth
    Layout.fillHeight: true
    color: bridge.palette.bg
    Behavior on panelWidth { enabled: !side.resizing; NumberAnimation { duration: bridge.animations ? 240 : 0; easing.type: Easing.InOutCubic } }
    Rectangle { width: 1; color: bridge.palette.line; anchors.right: parent.right; anchors.top: parent.top; anchors.bottom: parent.bottom }
    ColumnLayout {
        anchors.fill: parent; anchors.margins: 8; spacing: Math.round(12*bridge.spacing)
        RowLayout {
            objectName: "sidebarBrand"
            Layout.alignment: Qt.AlignHCenter; Layout.preferredHeight: 62; spacing: 8
            BrandMark { ink: side.activeInk; Layout.preferredWidth: side.compact ? 48 : Math.min(76,side.width*0.28); Layout.preferredHeight: side.compact ? 38 : 50 }
            Text { text: "ONDA"; color: side.activeInk; font.family: "Century Gothic"; font.pixelSize: Math.min(34,Math.max(22,(side.width-72)*0.23)); font.weight: Font.Bold; font.letterSpacing: -1; visible: !side.compact }
        }
        PlaybackButton {
            objectName: "sidebarToggle"
            Layout.preferredWidth: 48; Layout.alignment: side.compact ? Qt.AlignHCenter : Qt.AlignLeft; implicitHeight: 32; glyph: side.compact ? "menu" : "back"
            background: Rectangle { radius: 6; color: parent.hovered ? bridge.palette.hover : "transparent" }
            onClicked: side.setCollapsed(!side.compact)
            Accessible.name: bridge.translate(side.compact ? "Expandir menu" : "Recolher menu")
            ToolTip.visible: hovered; ToolTip.text: Accessible.name
        }
        OndaScrollView {
            id: navScroll; rightPadding: 0; contentHeight: navColumn.implicitHeight
            ScrollBar.vertical.policy: ScrollBar.AlwaysOff
            Layout.fillWidth: true; Layout.fillHeight: true; contentWidth: availableWidth; clip: true
        Column {
            id: navColumn; height: implicitHeight; width: navScroll.availableWidth; spacing: Math.round(3*bridge.spacing)
            Repeater {
                model: workspace.navigation
                Rectangle {
                    id: nav
                    required property var modelData
                    readonly property bool active: modelData.key === workspace.currentPage || (modelData.key === "effects" && workspace.currentPage === "jukebox")
                    visible: modelData.group ? !side.compact || !!modelData.canMoveUp
                        : !!modelData.key && workspace.hiddenTabs.indexOf(modelData.key) < 0
                    width: parent.width
                    height: !visible ? 0 : modelData.group ? (side.compact ? 14 : modelData.canMoveUp ? 48 : 30)
                        : Math.max(43, side.compact ? navIcon.height + 16 : navLabel.implicitHeight + 16)
                    radius: 8
                    clip: true; color: nav.active ? Qt.alpha(bridge.palette.selected, 1 - .36 * (side.Window.window?.controlTintLevel ?? 0)) : "transparent"
                    Rectangle { visible: nav.active; width: 3; height: 24; radius: 2; color: bridge.palette.accent; anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter }
                    Rectangle { visible: !!nav.modelData.group && !!nav.modelData.canMoveUp; width: parent.width-20; height: 1; anchors.top: parent.top; anchors.topMargin: 8; anchors.horizontalCenter: parent.horizontalCenter; color: bridge.palette.line }
                    Text {
                        visible: !!nav.modelData.group && !side.compact; text: bridge.translate(nav.modelData.group || "")
                        anchors.left: parent.left; anchors.leftMargin: 10; anchors.verticalCenter: parent.verticalCenter
                        color: side.secondaryInk; font.pixelSize: Math.round(10*bridge.fontScale); font.weight: Font.Medium; font.letterSpacing: 1
                    }
                    Row {
                        visible: !!nav.modelData.key
                        x: side.compact ? (parent.width - navIcon.width) / 2 : 8
                        width: side.compact ? navIcon.width : Math.max(0, parent.width - 16)
                        height: parent.height
                        spacing: Math.round(8*bridge.spacing)
                        LineIcon { id: navIcon; objectName: "sidebarIcon_" + nav.modelData.key; glyph: nav.modelData.key || ""; width: Math.round(20*bridge.fontScale); height: width; anchors.verticalCenter: parent.verticalCenter; ink: nav.active ? side.activeInk : side.secondaryInk }
                        Text { id: navLabel; objectName: "sidebarLabel_" + nav.modelData.key; text: side.compact ? "" : bridge.translate(nav.modelData.name || ""); width: Math.max(0,parent.width-28*bridge.fontScale); wrapMode: Text.Wrap; visible: !side.compact; font.pixelSize: Math.round(13*bridge.fontScale); font.weight: nav.active ? Font.Bold : Font.DemiBold; anchors.verticalCenter: parent.verticalCenter; color: nav.active ? side.activeInk : side.secondaryInk }
                    }
                    MouseArea { id: navMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: nav.modelData.key ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: if (nav.modelData.key) workspace.selectNavigationPage(nav.modelData.key) }
                    ToolTip.visible: navMouse.containsMouse && side.compact && !!nav.modelData.key
                    ToolTip.text: bridge.translate(nav.modelData.name || "")
                }
            }
        }
        }
        PlaybackButton { Layout.fillWidth: true; glyph: "settings"; Accessible.name: bridge.translate("Configurações"); text: side.compact ? "" : bridge.translate("Configurações"); ToolTip.visible: hovered && side.compact; ToolTip.text: Accessible.name; onClicked: side.settingsRequested() }
    }
}
