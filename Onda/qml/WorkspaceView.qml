import QtQuick
Item {
    id: page
    property real catalogScrollOffset: 0
    property string libraryMode: "catalog"
    property string toolsMode: "images"
    property bool queueMode: false
    property string activeGroup: ""
    readonly property bool metadataBatchActive: current === "metadata" && toolsLoader.item?.metadataTab === 1
    onActiveGroupChanged: if (bridge.animations) appear.restart()
    NumberAnimation {
        id: appear
        target: page
        property: "opacity"
        from: 0
        to: 1
        duration: 150
    }
    readonly property string current: workspace.currentPage
    function selectCurrentPage() {
        if (["catalog", "playlists", "history"].includes(current)) {
            libraryMode = current
            activeGroup = "library"
            libraryLoader.active = true
        } else if (["downloads", "queue"].includes(current)) {
            queueMode = current === "queue"
            activeGroup = "downloads"
            downloadsLoader.active = true
        } else if (current !== "jukebox") {
            toolsMode = current
            activeGroup = "tools"
            toolsLoader.active = true
        }
    }
    onCurrentChanged: selectCurrentPage()
    Component.onCompleted: selectCurrentPage()
    Loader {
        id: libraryLoader
        objectName: "workspaceLibraryLoader"
        anchors.fill: parent
        visible: page.activeGroup === "library"
        active: false
        sourceComponent: LibraryView {
            mode: page.libraryMode
            catalogScrollOffset: page.catalogScrollOffset
            onCatalogScrolled: position => page.catalogScrollOffset = position
        }
    }
    Loader {
        id: downloadsLoader
        objectName: "workspaceDownloadsLoader"
        anchors.fill: parent
        visible: page.activeGroup === "downloads"
        active: false
        sourceComponent: DownloadsView { queuePage: page.queueMode }
    }
    Loader {
        id: toolsLoader
        objectName: "workspaceToolsLoader"
        anchors.fill: parent
        visible: page.activeGroup === "tools"
        active: false
        sourceComponent: ToolView { mode: page.toolsMode }
    }
}
