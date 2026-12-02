import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: root
    objectName: "settingField_" + field.key
    required property var field
    property color secondaryText: bridge.palette.muted
    property bool settings: false
    property bool showCategory: false
    signal categoryRequested(string category)
    readonly property bool timeField: field.key === "schedule_start" || field.key === "schedule_stop"
    readonly property bool transitionDuration: field.key === "jukebox_transition_seconds"
    readonly property var choiceValues: field.values || field.choices || []
    property var current: settings ? workspace.preferences[field.key] : workspace.optionValue(workspace.optionsRevision, field.key)
    function save(value) {
        if (settings)
            workspace.setSetting(field.key, value);
        else
            workspace.setOption(field.key, value);
    }
    implicitWidth: 220
    Layout.minimumWidth: 0
    spacing: Math.round(6 * bridge.spacing)
    ToolButton {
        objectName: "settingCategory_" + root.field.key
        visible: root.settings && root.showCategory
        text: bridge.translate("Configurações") + " › " + bridge.translate(root.field.category || "")
        Layout.alignment: Qt.AlignLeft
        leftPadding: 0
        rightPadding: 8
        topPadding: 4
        bottomPadding: 4
        contentItem: Text {
            text: parent.text
            color: bridge.palette.accent
            font.pixelSize: Math.round(12 * bridge.fontScale)
            font.weight: Font.DemiBold
        }
        background: Rectangle {
            radius: 6
            color: parent.hovered ? bridge.palette.hover : "transparent"
            border.width: parent.visualFocus ? 1 : 0
            border.color: bridge.palette.accent
        }
        onClicked: root.categoryRequested(root.field.category)
    }
    Label {
        visible: !!root.field.section
        text: bridge.translate(root.field.section || "")
        color: bridge.palette.text
        font.pixelSize: Math.round(18 * bridge.fontScale)
        font.bold: true
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        Layout.bottomMargin: 8
    }
    Label {
        visible: root.field.kind !== "bool"
        text: bridge.translate(root.field.label)
        color: root.secondaryText
        wrapMode: Text.Wrap
        Layout.fillWidth: true
        Layout.minimumWidth: 0
    }
    Loader {
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        sourceComponent: {
            if (root.field.kind === "bool")
                return toggleEditor;
            if (root.transitionDuration)
                return transitionEditor;
            if (root.field.key === "theme_accent")
                return accentEditor;
            if (root.field.key === "theme_background")
                return backgroundEditor;
            if (root.field.kind === "select")
                return choiceEditor;
            return root.timeField ? timeEditor : textEditor;
        }
    }
    Loader {
        active: root.settings && root.field.key === "language"
        visible: active && workspace.languageRestartRequired
        sourceComponent: restartButton
    }
    Component {
        id: toggleEditor
        OndaSwitch {
            text: bridge.translate(root.field.label)
            checked: root.current === true
            onToggled: root.save(checked)
            Layout.fillWidth: true
            Layout.minimumWidth: 0
        }
    }
    Component {
        id: transitionEditor
        RowLayout {
            Layout.fillWidth: true
            OndaSlider {
                id: transitionSlider
                Layout.fillWidth: true
                from: 1
                to: 10
                stepSize: 1
                snapMode: Slider.SnapAlways
                value: Number(root.current || 2)
                onMoved: root.save(Math.round(value))
                Accessible.name: bridge.translate(root.field.label)
            }
            Label {
                text: Math.round(transitionSlider.value) + " s"
                color: bridge.palette.text
            }
        }
    }
    Component {
        id: choiceEditor
        ChoiceBox {
            objectName: root.field.key === "language" ? "settingsLanguageChoice" : ""
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            model: root.field.choices || []
            currentIndex: Math.max(0, root.choiceValues.indexOf(root.current))
            displayText: bridge.translate(currentText).replace(" (320 kbps)", "")
            onActivated: root.save(root.choiceValues[index])
        }
    }
    Component {
        id: restartButton
        ActionButton {
            objectName: "restartAfterLanguageChange"
            text: bridge.translate("Reiniciar ONDA")
            primary: true
            enabled: workspace.activityValue(workspace.statusRevision, "active") === 0 && workspace.activityValue(workspace.statusRevision, "busy").length === 0 && !bridge.stateValue(bridge.stateRevision, "busy")
            onClicked: workspace.invoke("restart_language", {})
        }
    }
    Component {
        id: accentEditor
        ColumnLayout {
            AccentSelector {
                Layout.fillWidth: true
                enabled: !workspace.preferences.album_player_background
                value: String(root.current || "Verde-Água")
                onSelected: function (color) { root.save(color) }
            }
            Label {
                visible: workspace.preferences.album_player_background
                text: bridge.translate("O destaque acompanha a cor do álbum.")
                color: root.secondaryText
                Layout.fillWidth: true
                wrapMode: Text.Wrap
            }
        }
    }
    Component {
        id: backgroundEditor
        RowLayout {
            id: backgroundRow
            property var picker: null
            spacing: Math.round(8 * bridge.spacing)
            ActionButton {
                Layout.fillWidth: false
                text: bridge.translate("Escolher cor") + (root.current ? " · " + root.current : "")
                onClicked: {
                    if (!backgroundRow.picker)
                        backgroundRow.picker = backgroundPicker.createObject(backgroundRow)
                    backgroundRow.picker.open()
                }
            }
            ActionButton {
                Layout.fillWidth: false
                visible: !!root.current
                text: bridge.translate("Restaurar padrão")
                onClicked: root.save("")
            }
            Item { Layout.fillWidth: true }
            Component {
                id: backgroundPicker
                CustomAccentPopup {
                    titleText: "Cor de fundo"
                    themePreview: false
                    initialColor: String(root.current || bridge.palette.bg)
                    onSelected: function (color) { root.save(color) }
                }
            }
        }
    }
    Component {
        id: timeEditor
        OndaTextField {
            id: scheduleTime
            Layout.fillWidth: true
            inputMask: "99:99"
            inputMethodHints: Qt.ImhTime
            validator: RegularExpressionValidator {
                regularExpression: /([01][0-9]|2[0-3]):[0-5][0-9]/
            }
            text: root.timeField ? String(root.current || (root.field.key === "schedule_start" ? "22:00" : "07:00")) : ""
            Accessible.name: bridge.translate(root.field.label)
            function restoreTime() {
                text = String(root.current || (root.field.key === "schedule_start" ? "22:00" : "07:00"));
            }
            onTextEdited: {
                if (acceptableInput)
                    root.save(text);
                else {
                    var position = cursorPosition;
                    restoreTime();
                    cursorPosition = position;
                }
            }
            onEditingFinished: {
                if (acceptableInput)
                    root.save(text);
                else
                    restoreTime();
            }
            Keys.onPressed: function (event) {
                if (event.key === Qt.Key_Delete || event.key === Qt.Key_Backspace || (event.key === Qt.Key_X && (event.modifiers & Qt.ControlModifier))) {
                    event.accepted = true;
                    return;
                }
                if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
                    var hour = cursorPosition < 3;
                    var parts = text.split(":");
                    var index = hour ? 0 : 1;
                    var limit = hour ? 24 : 60;
                    parts[index] = String((Number(parts[index]) + (event.key === Qt.Key_Up ? 1 : -1) + limit) % limit).padStart(2, "0");
                    text = parts.join(":");
                    root.save(text);
                    select(hour ? 0 : 3, hour ? 2 : 5);
                    event.accepted = true;
                }
            }
        }
    }
    Component {
        id: textEditor
        RowLayout {
            Layout.fillWidth: true
            spacing: Math.round(8 * bridge.spacing)
            OndaTextField {
                objectName: "settingInput_" + root.field.key
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: root.current === undefined ? "" : String(root.current)
                Accessible.name: bridge.translate(root.field.label)
                echoMode: root.field.key === "spotify_client_secret" ? TextInput.Password : TextInput.Normal
                onEditingFinished: root.save(text)
                selectByMouse: true
                color: bridge.palette.text
                background: Rectangle {
                    radius: 14
                    color: bridge.palette.input
                    border.color: parent.activeFocus ? bridge.palette.accent : bridge.palette.line
                }
            }
            ActionButton {
                objectName: root.field.key === "folder" ? "changeDownloadDestination" : ""
                visible: root.settings && root.field.key === "folder"
                primary: true
                text: bridge.translate("Alterar destino")
                onClicked: workspace.invoke("pick", {
                    kind: "folder"
                })
            }
        }
    }
    Label {
        visible: !!root.field.hint
        text: bridge.translate(root.field.hint || "")
        color: root.secondaryText
        wrapMode: Text.Wrap
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        font.pixelSize: Math.round(12 * bridge.fontScale)
    }
    Label {
        visible: root.settings && root.field.key === "discord_presence_enabled"
        text: workspace.discordStatus
        color: root.secondaryText
        wrapMode: Text.Wrap
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        font.pixelSize: Math.round(12 * bridge.fontScale)
    }
}
