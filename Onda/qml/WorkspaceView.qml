import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Loader {
    id: page
    property string lastWorkspacePage: "catalog"
    property real catalogScrollOffset: 0
    readonly property string current: workspace.currentPage
    property bool opened: current !== "jukebox"
    onCurrentChanged: {
        if (current !== "jukebox") {
            lastWorkspacePage = current
            opened = true
        }
    }
    readonly property string activeWorkspacePage: current === "jukebox" ? lastWorkspacePage : current
    active: opened
    sourceComponent: ["catalog", "playlists", "history"].includes(activeWorkspacePage) ? library : ["downloads", "queue"].includes(activeWorkspacePage) ? downloads : tools
    asynchronous: false
    Component {
        id: library
        LibraryView {
            mode: page.activeWorkspacePage
            catalogScrollOffset: page.catalogScrollOffset
            onCatalogScrolled: position => page.catalogScrollOffset = position
        }
    }
    Component {
        id: downloads
        DownloadsView { queuePage: page.activeWorkspacePage === "queue" }
    }
    Component {
        id: tools
        ToolView { mode: page.activeWorkspacePage }
    }
    opacity: 1
    onLoaded: {
        if (bridge.animations)
            appear.restart();
    }
    NumberAnimation {
        id: appear
        target: page
        property: "opacity"
        from: 0
        to: 1
        duration: 150
    }
}
