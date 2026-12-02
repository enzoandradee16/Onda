import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

OndaTextField {
    id: field
    required property string dateLabel
    property string value: ""
    readonly property var parsedDate: parseDate(text)
    readonly property string filterDate: parsedDate ?? value
    readonly property bool monthFirst: workspace.preferences.language === "en"
    readonly property var calendarLocale: Qt.locale({
        "pt-BR": "pt_BR", "es": "es_ES", "en": "en_US"
    }[workspace.preferences.language] || "pt_BR")
    property var calendar: null
    signal dateEdited(string date)

    placeholderText: bridge.translate(dateLabel) + " · " + (monthFirst ? "MMDDYYYY" : "DDMMAAAA")
    Accessible.name: placeholderText
    maximumLength: 10
    color: text.replace(/\//g, "").length >= 8 && parsedDate === null ? bridge.palette.error : bridge.palette.text
    inputMethodHints: Qt.ImhDigitsOnly
    validator: RegularExpressionValidator { regularExpression: /[0-9/]{0,10}/ }
    rightPadding: calendarButton.width + 8
    onValueChanged: if (parseDate(text) !== value) syncValue()
    onMonthFirstChanged: syncValue()
    Component.onCompleted: syncValue()

    function syncValue() {
        text = displayDate(value)
    }

    function displayDate(iso) {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(iso))
            return iso
        const [year, month, day] = iso.split("-")
        return (monthFirst ? month + day : day + month) + year
    }

    function dayOf(year, month, day) {
        const date = new Date(2000, 0, 1, 12)
        date.setFullYear(year, month, day)
        return date
    }

    function parseDate(digits) {
        if (!digits)
            return ""
        const match = /^(\d{2})\/?(\d{2})\/?(\d{4})$/.exec(digits)
        if (!match)
            return null
        const dayText = monthFirst ? match[2] : match[1]
        const monthText = monthFirst ? match[1] : match[2]
        const day = Number(dayText)
        const month = Number(monthText) - 1
        const year = Number(match[3])
        const date = dayOf(year, month, day)
        if (year < 1 || date.getFullYear() !== year || date.getMonth() !== month || date.getDate() !== day)
            return null
        return match[3] + "-" + monthText + "-" + dayText
    }

    onTextEdited: {
        const date = parseDate(text)
        if (date !== null)
            dateEdited(date)
    }

    ToolButton {
        id: calendarButton
        objectName: field.objectName + "CalendarButton"
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.rightMargin: 4
        text: "▦"
        Accessible.name: bridge.translate("Abrir calendário")
        ToolTip.visible: hovered
        ToolTip.text: field.placeholderText
        onClicked: {
            if (!field.calendar)
                field.calendar = calendarComponent.createObject(field)
            field.calendar.open()
        }
    }

    Component {
        id: calendarComponent
        Popup {
            id: picker
            objectName: field.objectName + "Calendar"
            y: field.height + 4
            margins: 8
            padding: 10
            focus: true
            background: Card { tintPopup: true }
            onAboutToShow: {
                const parts = field.filterDate.split("-")
                const today = new Date()
                monthBox.currentIndex = parts.length === 3 ? Number(parts[1]) - 1 : today.getMonth()
                yearBox.value = parts.length === 3 ? Number(parts[0]) : today.getFullYear()
            }
            contentItem: ColumnLayout {
                RowLayout {
                    ChoiceBox {
                        id: monthBox
                        objectName: field.objectName + "CalendarMonth"
                        Accessible.name: bridge.translate("Mês")
                        Layout.fillWidth: true
                        model: ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"]
                        formatChoice: value => value === "" ? "" : field.calendarLocale.monthName(Number(value), Locale.LongFormat)
                    }
                    SpinBox {
                        id: yearBox
                        Accessible.name: bridge.translate("Ano")
                        from: 1
                        to: 9999
                        editable: true
                        textFromValue: value => String(value)
                    }
                }
                GridLayout {
                    columns: 7
                    Repeater {
                        model: 7
                        Label {
                            required property int index
                            objectName: "collectionCalendarWeekday_" + index
                            Layout.alignment: Qt.AlignHCenter
                            text: field.calendarLocale.dayName((field.calendarLocale.firstDayOfWeek + index) % 7, Locale.ShortFormat)
                            color: bridge.palette.muted
                        }
                    }
                    Repeater {
                        model: 42
                        ActionButton {
                            required property int index
                            readonly property int offset: (field.dayOf(yearBox.value, monthBox.currentIndex, 1).getDay() - field.calendarLocale.firstDayOfWeek + 7) % 7
                            readonly property int day: index - offset + 1
                            readonly property bool inMonth: day >= 1 && day <= field.dayOf(yearBox.value, monthBox.currentIndex + 1, 0).getDate()
                            objectName: inMonth ? "collectionCalendarDay_" + day : ""
                            compact: true
                            enabled: inMonth
                            opacity: inMonth ? 1 : 0
                            text: inMonth ? String(day) : ""
                            onClicked: {
                                const iso = String(yearBox.value).padStart(4, "0") + "-" + String(monthBox.currentIndex + 1).padStart(2, "0") + "-" + String(day).padStart(2, "0")
                                field.text = field.displayDate(iso)
                                field.dateEdited(iso)
                                picker.close()
                            }
                        }
                    }
                }
            }
        }
    }
}
