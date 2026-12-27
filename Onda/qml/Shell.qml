import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
Pane {
    readonly property alias metadataBatchActive: workspaceArea.metadataBatchActive
    component DeferredObject: QtObject {
        required property url source
        property var instance: null
        function load() {
            if (!instance) {
                const component = Qt.createComponent(source)
                if (component.status !== Component.Ready) {
                    console.error(component.errorString())
                    return null
                }
                instance = component.createObject(app)
            }
            return instance
        }
    }
    DeferredObject { id: downloadFormat; source: "DownloadFormatPopup.qml" }
    DeferredObject { id: imageGallery; source: "ImageGalleryPopup.qml" }
    DeferredObject { id: lyrics; source: "LyricsWindow.qml" }
    DeferredObject { id: decision; source: "DecisionPopup.qml" }
    DeferredObject { id: metadataChanges; source: "MetadataChangesPopup.qml" }
    DeferredObject { id: comparison; source: "ComparisonPopup.qml" }
    DeferredObject { id: coverCrop; source: "CoverCropPopup.qml" }
    function toggleLyrics() {
        const popup = lyrics.load()
        if (popup?.visible)
            popup.close()
        else
            popup?.open()
    }
    RemoteControlPopup {
        id: devicesPopup
        z: 10
        playerBottomSpace: sharedPlaybackBar.visible ? sharedPlaybackBar.height
            : compactPlaybackBar.visible ? compactPlaybackBar.height + 20 : 0
    }
    readonly property var incomingShare: workspace.optionValue(workspace.optionsRevision, "folderLibraryIncoming") || ({})
    readonly property var incomingConnection: workspace.optionValue(workspace.optionsRevision, "remoteConnectionRequest") || ({})
    component RequestBanner: Card {
        id: requestBanner
        property string detail: ""
        property int seconds: 0
        signal answered(bool accepted)
        Layout.fillWidth: true
        Layout.leftMargin: 24
        Layout.rightMargin: 24
        Layout.bottomMargin: 6
        implicitHeight: requestRow.implicitHeight + 8
        RowLayout {
            id: requestRow
            anchors.fill: parent
            anchors.margins: 4
            Label { Layout.fillWidth: true; text: requestBanner.detail; textFormat: Text.PlainText; elide: Text.ElideRight }
            Label { text: requestBanner.seconds + " s" }
            ActionButton { text: bridge.translate("Aceitar"); onClicked: requestBanner.answered(true) }
            ActionButton { text: bridge.translate("Recusar"); onClicked: requestBanner.answered(false) }
        }
    }
    EffectsQueueDrawer {parent: Overlay.overlay; effects: false}
    readonly property bool galleryRequested: workspace.currentPage !== "images"
        && (workspace.optionValue(workspace.optionsRevision, "imageGallery") || []).length > 0
        && !workspace.optionValue(workspace.optionsRevision, "imageGalleryEmbedded")
    onGalleryRequestedChanged: if (galleryRequested) imageGallery.load()
    property var floatingPlayer: null
    Component {
        id: floatingPlayerComponent
        MiniPlayer {
            mainWindow: app.Window.window
            volumeValue: bridge.playbackParams.volume
            onVolumeMoved: function(value) {
                bridge.setParams(bridge.playbackParams.variation, bridge.playbackParams.smooth, value, bridge.playbackParams.normal)
            }
        }
    }
    function openFloatingPlayer() {
        if (!floatingPlayer)
            floatingPlayer = floatingPlayerComponent.createObject(app)
        floatingPlayer.openPlayer()
    }
    id: app
    width: 1360; height: 900
    readonly property var inlineTasks: ({downloads:["image_gallery_manifest"],queue:["image_gallery_manifest"],catalog:["search"],playlists:["collection","compare_collection","check_matches"],converter:["convert","detect_silence"],effects:["effects_export","effects_search","effects_load","effects_queue_info","effects_collection"],images:["image_preview","image_export","image_gallery_manifest"],metadata:["audio_edit","audio_identify","normalize_preview"]})[workspace.currentPage] || []
    readonly property var remainingTasks: workspace.activityValue(workspace.statusRevision,"busy").filter(function(name) { return app.inlineTasks.indexOf(name)<0 && workspace.activityValue(workspace.statusRevision,"background").indexOf(name)<0 })
    readonly property list<Item> popupTintLayers: [firstLayer, secondLayer]
    readonly property real controlTintLevel: Math.min(1, firstLayer.opacity + secondLayer.opacity)
    readonly property color cardSurface: {
        const background = workspace.preferences.theme_background
        if (bridge.palette.mode === "Alto contraste")
            return bridge.palette.surface
        return Qt.tint(bridge.palette.surface, Qt.alpha(background || bridge.palette.accent, background ? .21 : .12))
    }
    component TransportButton: PlaybackButton { secondaryTintStrength: .72 }
    padding: 0
    background: Rectangle {
        color: bridge.palette.bg
        Item {
            id: albumBackground
            objectName: "albumPageBackground"
            anchors.fill: parent
            readonly property color baseColor: bridge.palette.bg
            readonly property bool dark: .2126 * baseColor.r + .7152 * baseColor.g + .0722 * baseColor.b < .5
            readonly property string artwork: bridge.stateValue(bridge.stateRevision, "cover") || bridge.currentMetadata.cover_url || ""
            readonly property string requestedSource: {
                if (workspace.preferences.album_player_background) {
                    const mode = dark ? "album-dark" : "album-light"
                    return artwork ? workspace.backdropUrl(artwork).replace("image://backdrop/", "image://backdrop/" + mode + "/") : ""
                }
                const hex = workspace.preferences.theme_background
                if (!hex || bridge.palette.mode === "Alto contraste")
                    return ""
                return "image://backdrop/" + (dark ? "color-dark/" : "color-light/") + hex.slice(1)
            }
            property Image currentLayer: null
            readonly property bool tinted: firstLayer.opacity > 0 || secondLayer.opacity > 0

            function loadArtwork() {
                if (!workspace.preferences.album_player_background || !requestedSource)
                    bridge.setAlbumAccentSource("")
                if (!requestedSource) {
                    currentLayer = null
                    return
                }
                if (currentLayer && currentLayer.source.toString() === requestedSource)
                    return
                let incoming = currentLayer === firstLayer ? secondLayer : firstLayer
                incoming.source = requestedSource
                activate(incoming)
            }

            function activate(layer) {
                if (layer.source.toString() !== requestedSource || layer === currentLayer)
                    return
                if (layer.status === Image.Error) {
                    bridge.setAlbumAccentSource("")
                    currentLayer = null
                } else if (layer.status === Image.Ready) {
                    layer.z = 1
                    if (currentLayer)
                        currentLayer.z = 0
                    currentLayer = layer
                    if (workspace.preferences.album_player_background)
                        bridge.setAlbumAccentSource(layer.source.toString())
                }
            }

            onRequestedSourceChanged: loadArtwork()
            Component.onCompleted: loadArtwork()

            component AlbumLayer: Image {
                anchors.fill: parent
                asynchronous: true
                opacity: albumBackground.currentLayer === this ? 1 : 0
                onStatusChanged: albumBackground.activate(this)
                Behavior on opacity {
                    NumberAnimation { duration: bridge.animations ? 700 : 0; easing.type: Easing.InOutCubic }
                }
            }
            AlbumLayer { id: firstLayer }
            AlbumLayer { id: secondLayer }
        }
    }
    readonly property color playbackSurface: albumBackground.tinted
        ? Qt.alpha(bridge.palette.surface, .32) : bridge.palette.surface
    readonly property color adjustmentSurface: albumBackground.tinted
        ? Qt.alpha(bridge.palette.surface, .42) : bridge.palette.surface
    font.family: bridge.interfaceFamily; font.pixelSize: Math.round(14*bridge.fontScale)
    palette.window: bridge.palette.bg
    palette.windowText: bridge.palette.text
    palette.base: bridge.palette.surface
    palette.text: bridge.palette.text
    palette.button: bridge.palette.surface
    palette.buttonText: bridge.palette.text
    palette.highlight: bridge.palette.accent
    palette.highlightedText: bridge.palette.accent_text
    palette.mid: bridge.palette.line
    palette.dark: bridge.palette.muted
    palette.light: bridge.palette.surface
    palette.placeholderText: bridge.palette.muted
    RowLayout {
        id: shell; anchors.fill: parent; spacing: Math.round(0*bridge.spacing)
        opacity: 0
        Component.onCompleted: opacity=1
        Behavior on opacity { NumberAnimation { duration: bridge.animations ? 220 : 0; easing.type: Easing.OutCubic } }
        Sidebar {
            id: sidebar
            narrowWindow: app.width < 1000
            albumTinted: albumBackground.tinted
            color: albumTinted ? "transparent" : bridge.palette.bg
            resizing: resizeMouse.pressed
            resizeWidth: resizeMouse.draftWidth
            onSettingsRequested: workspace.showSettings()
        }
        Rectangle {
            Layout.preferredWidth: 6; Layout.fillHeight: true; color: resizeMouse.containsMouse ? bridge.palette.accent : bridge.palette.line
            MouseArea { id: resizeMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.SplitHCursor; property real initialX; property real initialWidth; property real draftWidth: 220
                onPressed: function(mouse) { initialX=mapToGlobal(mouse.x,mouse.y).x;initialWidth=sidebar.width;draftWidth=initialWidth }
                onReleased: workspace.setSetting("sidebar_width",draftWidth)
                onCanceled: workspace.setSetting("sidebar_width",draftWidth)
                onPositionChanged: function(mouse) { if(pressed) { var requested=initialWidth+mapToGlobal(mouse.x,mouse.y).x-initialX;sidebar.setCollapsed(requested<160);if(!sidebar.collapsed){draftWidth=Math.max(160,Math.min(420,requested));} } }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: Math.round(0*bridge.spacing)
            ColumnLayout {
                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.topMargin: 24; Layout.bottomMargin: 18; spacing: Math.round(5*bridge.spacing)
                GridLayout {
                id: pageHeading; columns: width<700*bridge.fontScale ? 2 : 4
                Layout.fillWidth: true; columnSpacing: 6; rowSpacing: 8
                Text { Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.columnSpan: pageHeading.columns===2 ? 2 : 1; wrapMode: Text.Wrap; text: workspace.title; font.pixelSize: Math.round(28*bridge.fontScale); font.weight: Font.Bold; color: bridge.palette.text }
                ActionButton { Layout.fillWidth: pageHeading.columns===2; text: bridge.translate("Aparência"); onClicked: appearance.open() }
                ActionButton { Layout.fillWidth: pageHeading.columns===2; text: bridge.translate("Atalhos"); onClicked: workspace.showShortcuts() }
                ActionButton { text: bridge.translate("Dispositivos"); onClicked: devicesPopup.open() }
                }
                Text { visible: workspace.currentPage === "effects" || workspace.currentPage === "jukebox"; text: bridge.translate("Sua música, do seu jeito."); font.pixelSize: Math.round(15*bridge.fontScale); color: bridge.palette.muted }

            }
            OndaProgressBar {
                objectName: "globalOperationProgress"
                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 12
                visible: app.remainingTasks.some(function(name) { return name !== "prepare_tools" && name !== "update_tools" })
                indeterminate: true
                Accessible.name: bridge.translate("Operação em andamento")
            }
            Card {
                objectName: "toolsProgressCard"
                visible: workspace.activityValue(workspace.statusRevision,"busy").indexOf("prepare_tools") >= 0 || workspace.activityValue(workspace.statusRevision,"busy").indexOf("update_tools") >= 0
                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 16
                implicitHeight: toolProgressBody.implicitHeight+32
                ColumnLayout {
                    id: toolProgressBody; anchors.fill: parent; anchors.margins: 16; spacing: 10
                    Label { visible: !!workspace.activityValue(workspace.statusRevision,"tools").message && !/^Preparando/i.test(workspace.activityValue(workspace.statusRevision,"tools").message); Layout.fillWidth: true; wrapMode: Text.Wrap; color: bridge.palette.text; text: bridge.translate(workspace.activityValue(workspace.statusRevision,"tools").message || "") }
                    OndaProgressBar { Layout.fillWidth: true; from: 0; to: Math.max(1,workspace.activityValue(workspace.statusRevision,"tools").total || 0); value: workspace.activityValue(workspace.statusRevision,"tools").done || 0; indeterminate: !(workspace.activityValue(workspace.statusRevision,"tools").total > 0) }
                    Label { visible: workspace.activityValue(workspace.statusRevision,"tools").total > 0; color: bridge.palette.muted; text: Math.min(100,Math.round(100*(workspace.activityValue(workspace.statusRevision,"tools").done || 0)/Math.max(1,workspace.activityValue(workspace.statusRevision,"tools").total || 0)))+"%" }
                }
            }
            RequestBanner {
                objectName: "globalTransferRequest"
                visible: !!app.incomingShare.id
                detail: (app.incomingShare.sender || "") + " · " + (app.incomingShare.name || "")
                seconds: app.incomingShare.seconds || 0
                onAnswered: function(accepted) {
                    workspace.invoke(accepted ? "folder_library_receive" : "folder_library_decline", {id: app.incomingShare.id})
                }
            }
            RequestBanner {
                objectName: "globalConnectionRequest"
                visible: !!app.incomingConnection.id
                detail: bridge.translate("Pedido de conexão") + " · " + (app.incomingConnection.sender || "")
                seconds: app.incomingConnection.seconds || 0
                onAnswered: function(accepted) { remoteControl.answerConnection(app.incomingConnection.id, accepted) }
            }
            WorkspaceView { id: workspaceArea; objectName: "workspaceArea"; visible: workspace.currentPage !== "jukebox" && workspace.currentPage !== "folder_library"; Layout.fillWidth: true; Layout.fillHeight: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 16 }
            Loader {
                visible: workspace.currentPage === "folder_library"
                active: opened
                property bool opened: false
                onVisibleChanged: if (visible) opened = true
                Component.onCompleted: if (visible) opened = true
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.leftMargin: 24
                Layout.rightMargin: 24
                Layout.bottomMargin: 16
                sourceComponent: FolderLibraryPopup { onDevicesRequested: devicesPopup.open() }
            }
            Loader {
                visible: workspace.currentPage === "jukebox"
                active: opened
                property bool opened: false
                onVisibleChanged: if (visible) opened = true
                Component.onCompleted: if (visible) opened = true
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.leftMargin: 24
                Layout.rightMargin: 24
                sourceComponent: JukeboxView { adjustmentSurface: app.adjustmentSurface }
            }
            Card {
                id: compactPlaybackBar
                objectName: "jukeboxMiniPlayer"
                color: app.playbackSurface
                visible: workspace.currentPage !== "jukebox" && bridge.stateValue(bridge.stateRevision,"playing")
                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.bottomMargin: 20
                implicitHeight: width<1000 ? 180 : 76
                MouseArea {
                    objectName: "openJukeboxFromMiniPlayer"
                    anchors.fill: parent; cursorShape: Qt.PointingHandCursor
                    Accessible.role: Accessible.Button
                    Accessible.name: bridge.translate("Jukebox infinito")
                    onClicked: workspace.selectPage("jukebox")
                }
                GridLayout {
                    columns: parent.width<1000 ? 5 : 11
                    anchors.fill: parent; anchors.margins: 10; columnSpacing: 12; rowSpacing: 8
                    Rectangle { Layout.preferredWidth: 54; Layout.preferredHeight: 54; radius: 6; color: bridge.palette.input; clip: true
                        RoundedArtwork { id: miniCover; anchors.fill: parent; source: bridge.stateValue(bridge.stateRevision,"cover"); fillMode: Image.PreserveAspectCrop; asynchronous: true }
                        Label { anchors.centerIn: parent; visible: miniCover.status !== Image.Ready; text: "♪"; color: bridge.palette.muted; font.pixelSize: 25 }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.columnSpan: parent.columns===5 ? 4 : 1; spacing: 3
                        Label { Layout.fillWidth: true; text: bridge.stateValue(bridge.stateRevision,"title"); color: bridge.palette.text; elide: Text.ElideRight; font.bold: true }
                        Label { Layout.fillWidth: true; text: [bridge.stateValue(bridge.stateRevision,"artist"),bridge.stateValue(bridge.stateRevision,"album")].filter(Boolean).join(" · "); color: bridge.palette.muted; elide: Text.ElideRight }
                    }
                    TransportButton {
                        glyph: bridge.stateValue(bridge.stateRevision,"paused") ? "play" : "pause"
                        Accessible.name: bridge.translate(bridge.stateValue(bridge.stateRevision,"paused") ? "Retomar" : "Pausar")
                        onClicked: bridge.playPause()
                    }
                    TransportButton { glyph: "next"; Accessible.name: bridge.translate("Próxima música"); ToolTip.visible: hovered; ToolTip.text: Accessible.name; enabled: bridge.queueCount>0 && (bridge.queueRepeat==="Todas" || bridge.playbackControls.current+1<bridge.queueCount); onClicked: bridge.nextTrack() }
                    TransportButton { glyph: "stop"; Accessible.name: bridge.translate("Parar"); ToolTip.visible: hovered; ToolTip.text: Accessible.name; onClicked: bridge.stop() }
                    ActionButton {
                        implicitWidth: 44; Accessible.name: bridge.translate("Equalizador")
                        ToolTip.visible: hovered; ToolTip.text: Accessible.name
                        onClicked: miniEqualizer.open()
                        contentItem: Item {
                            Canvas {
                                anchors.centerIn: parent; width: 23; height: 23
                                property color ink: bridge.palette.text
                                onInkChanged: requestPaint()
                                onPaint: {
                                    const ctx=getContext("2d");ctx.reset();ctx.scale(width/24,height/24)
                                    ctx.strokeStyle=ink;ctx.fillStyle=ink;ctx.lineWidth=1.7;ctx.lineCap="round"
                                    const xs=[5,12,19],ys=[8,16,10]
                                    for(let i=0;i<3;i++) {
                                        ctx.beginPath();ctx.moveTo(xs[i],3);ctx.lineTo(xs[i],21);ctx.stroke()
                                        ctx.beginPath();ctx.arc(xs[i],ys[i],2.5,0,Math.PI*2);ctx.fill()
                                    }
                                }
                            }
                        }
                    }
                    MicrophoneButton { objectName: "compactPlaybackLyricsButton"; onClicked: app.toggleLyrics() }
                    TimerButton { onClicked: miniTimers.open() }
                    TransportButton { objectName: "compactFloatingPlayerButton"; glyph: "mini"; Accessible.name: bridge.translate("Mini player"); ToolTip.visible: hovered; ToolTip.text: Accessible.name; onClicked: app.openFloatingPlayer() }
                    TransportButton { glyph: "queue"; Accessible.name: bridge.translate("Fila"); ToolTip.visible: hovered; ToolTip.text: Accessible.name; onClicked: {workspace.setOption("jukeboxQueueOpen",true)} }
                    TransportButton {objectName:"compactPlaybackDevicesButton";glyph:"devices";primary:remoteControl.state.connected;Accessible.name:bridge.translate("Dispositivos");ToolTip.visible:hovered;ToolTip.text:Accessible.name;property bool devicesOpenOnPress:false;onPressed:devicesOpenOnPress=devicesPopup.visible || Date.now()-devicesPopup.closedAt<100;onClicked:{if(devicesOpenOnPress||devicesPopup.visible)devicesPopup.close();else devicesPopup.open();devicesOpenOnPress=false}}
                }
            }
            Rectangle {
                id: sharedPlaybackBar
                readonly property bool compact:width<1100
                objectName: "jukeboxPlaybackBar"
                visible: workspace.currentPage === "jukebox"; Layout.fillWidth: true; implicitHeight: playbackControls.height + 48; color: app.playbackSurface
                Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: bridge.palette.line }
                Item {
                    id: playbackControls
                    objectName: "jukeboxPlaybackControls"
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                    height: sharedPlaybackBar.compact ? playbackExtras.y + playbackExtras.height + 8 : 70
                    RowLayout {
                        id: playbackMetadata; objectName: "playbackMetadata"
                        anchors.left: parent.left; anchors.leftMargin: 24; width: sharedPlaybackBar.compact ? parent.width-48 : Math.max(140,Math.min(250,jukeboxTransport.x-48)); y: sharedPlaybackBar.compact ? 8 : 11; spacing: Math.round(12*bridge.spacing)
                    Rectangle {Layout.preferredWidth:48;Layout.preferredHeight:48;radius:6;color:bridge.palette.input
                        RoundedArtwork {anchors.fill:parent;source:bridge.stateValue(bridge.stateRevision,"cover");fillMode:Image.PreserveAspectCrop}
                    }
                    ColumnLayout {Layout.fillWidth:true;Layout.minimumWidth:0;Layout.maximumWidth:sharedPlaybackBar.compact ? 10000 : Math.max(80,Math.min(190,jukeboxTransport.x-110))
                        Label {Layout.fillWidth:true;text:bridge.stateValue(bridge.stateRevision,"title");color:bridge.palette.text;elide:Text.ElideRight}
                        Label {Layout.fillWidth:true;text:bridge.stateValue(bridge.stateRevision,"artist");color:bridge.palette.muted;elide:Text.ElideRight}
                    }
                    }
                    RowLayout {
                        id: jukeboxTransport
                        objectName: "jukeboxPlaybackControlsTransport"
                        anchors.horizontalCenter: parent.horizontalCenter; anchors.horizontalCenterOffset:sharedPlaybackBar.compact ? 0 : -Math.max(0,jukeboxTransport.width/2+playbackExtras.width+36-parent.width/2); y: sharedPlaybackBar.compact ? playbackMetadata.y + playbackMetadata.height + 8 : (parent.height-height)/2; spacing: Math.round(12*bridge.spacing)
                    TransportButton {objectName:"playbackEqualizerButton";implicitWidth:44;glyph:"equalizer";Accessible.name:bridge.translate("Equalizador");ToolTip.visible:hovered;ToolTip.text:Accessible.name;onClicked:miniEqualizer.open()}
                    TimerButton {secondaryTintStrength:.72;implicitWidth:44;onClicked:miniTimers.open()}
                    TransportButton {implicitWidth:44;glyph:"shuffle";primary:bridge.queueShuffle;Accessible.name:bridge.translate("Reprodução aleatória");onClicked:bridge.setQueueShuffle(!bridge.queueShuffle)}
                    TransportButton {implicitWidth:44; glyph: "previous"; Accessible.name: bridge.translate("Retroceder"); enabled: bridge.stateValue(bridge.stateRevision,"ready"); onClicked: bridge.previousTrack() }
                    TransportButton {implicitWidth:44;
                        primary: true
                        glyph: bridge.stateValue(bridge.stateRevision,"playing") && !bridge.stateValue(bridge.stateRevision,"paused") ? "pause" : "play"
                        Accessible.name: bridge.translate(bridge.stateValue(bridge.stateRevision,"playing") ? (bridge.stateValue(bridge.stateRevision,"paused") ? "Retomar" : "Pausar") : "Reproduzir")
                        enabled: (bridge.stateValue(bridge.stateRevision,"ready") || bridge.queueCount>0) && (!bridge.stateValue(bridge.stateRevision,"busy") || bridge.stateValue(bridge.stateRevision,"playing"))
                        onClicked: bridge.playPause()
                    }
                    TransportButton {implicitWidth:44; glyph: "next"; Accessible.name: bridge.translate("Avançar"); enabled: bridge.queueCount>0 && (bridge.queueRepeat==="Todas" || bridge.playbackControls.current+1<bridge.queueCount); onClicked: bridge.nextTrack() }
                    TransportButton {objectName:"playbackRepeatButton";implicitWidth:44;glyph:bridge.queueRepeat==="Uma"?"repeat-one":"repeat";primary:bridge.queueRepeat!=="Desativada";Accessible.name:bridge.translate("Repetição")+": "+bridge.translate(bridge.queueRepeat);ToolTip.visible:hovered;ToolTip.text:Accessible.name;onClicked:bridge.setQueueRepeat(bridge.queueRepeat==="Desativada"?"Todas":bridge.queueRepeat==="Todas"?"Uma":"Desativada")}
                    }
                    RowLayout {
                        id:playbackExtras;objectName:"unifiedPlaybackExtras"
                        readonly property real minimumWidth: implicitWidth - volume.Layout.preferredWidth + volume.Layout.minimumWidth
                        anchors.right: parent.right; anchors.rightMargin: 24
                        y: sharedPlaybackBar.compact ? jukeboxTransport.y + jukeboxTransport.height + 10 : (parent.height-height)/2
                        width: sharedPlaybackBar.compact ? Math.min(parent.width-48, implicitWidth) : Math.max(minimumWidth, parent.width/2-jukeboxTransport.width/2-48)
                        spacing: Math.round(6*bridge.spacing)
                    MicrophoneButton {secondaryTintStrength:.72;objectName:"playbackLyricsButton";implicitWidth:44;onClicked:app.toggleLyrics()}
                    TransportButton {implicitWidth:44;glyph:"queue";Accessible.name:bridge.translate("Fila");onClicked:{workspace.setOption("jukeboxQueueOpen",true)}}
                    TransportButton {objectName:"playbackDevicesButton";implicitWidth:44;glyph:"devices";primary:remoteControl.state.connected;Accessible.name:bridge.translate("Dispositivos");ToolTip.visible:hovered;ToolTip.text:Accessible.name;property bool devicesOpenOnPress:false;onPressed:devicesOpenOnPress=devicesPopup.visible || Date.now()-devicesPopup.closedAt<100;onClicked:{if(devicesOpenOnPress||devicesPopup.visible)devicesPopup.close();else devicesPopup.open();devicesOpenOnPress=false}}
                    TransportButton {objectName:"floatingPlayerButton"; implicitWidth:44; glyph: "mini"; Accessible.name: bridge.translate("Mini player"); ToolTip.visible: hovered; ToolTip.text: Accessible.name; onClicked: app.openFloatingPlayer() }
                    TransportButton {glyph:"volume";implicitWidth:36;Accessible.name:bridge.translate("Volume");onClicked:compactVolume.open()}
                    OndaSlider { id: volume;  Layout.fillWidth: true; Layout.preferredWidth: 150; Layout.maximumWidth: 200; Layout.minimumWidth: 50; value: bridge.playbackParams.volume; Accessible.name: bridge.translate("Volume");onMoved:bridge.setParams(bridge.playbackParams.variation,bridge.playbackParams.smooth,value,bridge.playbackParams.normal) }
                    Item {Layout.fillWidth:true;Layout.minimumWidth:0;Layout.preferredWidth:0}
                    RowLayout {
                        id: sectionActions
                        spacing: 4
                        enabled: bridge.stateValue(bridge.stateRevision, "ready") && bridge.sourceDuration > 0
                        readonly property var marks: bridge.repeatSectionMarks
                        Repeater {
                            model: ["section-start", "section-end", "close"]
                            delegate: TransportButton {
                                required property int index
                                required property string modelData
                                implicitWidth: 36
                                glyph: modelData
                                readonly property bool marked: (sectionActions.marks[index] ?? -1) >= 0
                                primary: marked
                                enabled: index < 2 || sectionActions.marks.length > 0
                                Accessible.name: bridge.translate(index === 0 ? (marked ? "Limpar início" : "Marcar início") : index === 1 ? (marked ? "Limpar fim" : "Marcar fim") : "Limpar trecho")
                                ToolTip.visible: hovered
                                ToolTip.text: Accessible.name
                                onClicked: {
                                    if (index === 0) {
                                        if (marked) bridge.clearSectionStart();
                                        else bridge.markSectionStart();
                                    } else if (index === 1) {
                                        if (marked) bridge.clearSectionEnd();
                                        else bridge.markSectionEnd();
                                    } else {
                                        bridge.clearSection();
                                    }
                                }
                            }
                        }
                    }
                    }
                }
                RowLayout {
                    id: timelineRow
                    anchors.left:parent.left;anchors.right:parent.right;anchors.bottom:parent.bottom;anchors.leftMargin:24;anchors.rightMargin:24;anchors.bottomMargin:10;height:28;spacing:12
                    Label {text:workspace.clock(playbackTimeline.pressed?playbackTimeline.previewPosition:bridge.sourcePosition);color:bridge.palette.muted}
                    OndaSlider {
                        id:playbackTimeline;objectName:"playbackTimeline";property real previewPosition:0;bufferedValue:bridge.sourceBufferedEnd
                        showTimePreview: true
                        Layout.fillWidth:true;from:0;to:Math.max(1,bridge.sourceDuration)
                        markedRange: bridge.repeatSection
                        markedPoints: bridge.repeatSectionMarks
                        onMarkedPointMoved: function (index, value) { bridge.moveSectionPoint(index, value); }
                        enabled:bridge.stateValue(bridge.stateRevision,"ready");Accessible.name:bridge.translate("Posição na música")
                        Binding {target:playbackTimeline;property:"value";value:bridge.sourcePosition;when:!playbackTimeline.pressed;restoreMode:Binding.RestoreNone}
                        onMoved:{previewPosition=value;if(!pressed)bridge.seekSeconds(value)}
                        onPressedChanged:{if(pressed)previewPosition=value;else bridge.seekSeconds(previewPosition)}
                    }
                    Label {text:workspace.clock(bridge.sourceDuration);color:bridge.palette.muted}
                }
            }
        }
    }
    Connections {
        target: app.Window.window
        function onVisibilityChanged() {
            if (app.Window.window.visibility === Window.Minimized || app.Window.window.visibility === Window.Hidden) workspace.pause_background_jukebox()
        }
    }
    Popup {
        id:compactVolume;parent:Overlay.overlay;anchors.centerIn:parent;padding:20;focus:true
        background: Card { tintPopup: true }
        contentItem:RowLayout {
            Label {text:bridge.translate("Volume");color:bridge.palette.text}
            OndaSlider {implicitWidth:240;value:bridge.playbackParams.volume;Accessible.name:bridge.translate("Volume");onMoved:bridge.setParams(bridge.playbackParams.variation,bridge.playbackParams.smooth,value,bridge.playbackParams.normal)}
        }
    }
    EqualizerPopup { id: miniEqualizer }
    TimerPopup { id: miniTimers }
    Popup {
        id: appearance
        objectName: "appearancePopup"
        parent: Overlay.overlay; anchors.centerIn: parent
        width: 390; padding: 24; modal: true; focus: true
        background: Card { tintPopup: true }
        enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: bridge.animations ? 160 : 0 } }
        contentItem: ColumnLayout {
            spacing: Math.round(14*bridge.spacing)
            Text { text: bridge.translate("Aparência"); color: bridge.palette.text; font.pixelSize: Math.round(22*bridge.fontScale); font.weight: Font.DemiBold }
            Label { text: bridge.translate("Modo de aparência"); color: bridge.palette.muted }
            ChoiceBox { Layout.fillWidth: true; model: bridge.themes; currentIndex: model.indexOf(bridge.theme); displayText: bridge.translate(bridge.theme); onActivated: bridge.setAppearance(model[index],bridge.accent,bridge.animations) }
            OndaSwitch { objectName:"appearanceBlackSeparators"; visible:bridge.theme==="Preto puro"; Layout.fillWidth:true; text:bridge.translate("Mostrar bordas e separações no Preto puro"); checked:workspace.preferences.pure_black_separators===true; onToggled:workspace.setSetting("pure_black_separators",checked) }
            OndaSwitch { objectName:"appearanceLightBorders"; visible:bridge.theme==="Claro puro"; Layout.fillWidth:true; text:bridge.translate("Mostrar bordas no modo Claro Puro"); checked:workspace.preferences.pure_light_borders!==false; onToggled:workspace.setSetting("pure_light_borders",checked) }
            Label { text: bridge.translate("Cor de destaque"); color: bridge.palette.muted }
            AccentSelector { Layout.fillWidth: true; value: bridge.accent; onSelected: function(color) {bridge.setAppearance(bridge.theme,color,bridge.animations)} }
            OndaSwitch { text: bridge.translate("Animações da interface"); checked: bridge.animations; onToggled: bridge.setAppearance(bridge.theme,bridge.accent,checked) }
            OndaSwitch { objectName:"appearanceGlassToggle"; text: bridge.translate("Efeitos translúcidos e liquid glass"); checked: workspace.preferences.translucent_effects !== false; onToggled: workspace.setSetting("translucent_effects",checked) }
            ActionButton { Layout.alignment: Qt.AlignRight; primary: true; text: bridge.translate("Pronto"); onClicked: appearance.close() }
        }
    }
    property var settingsPopup: null
    Component { id: settingsComponent; SettingsPopup {} }
    function openSettings(category) {
        if (!settingsPopup)
            settingsPopup = settingsComponent.createObject(app)
        if (category)
            settingsPopup.category = category
        settingsPopup.open()
    }
    property var shortcutsPopup: null
    Component { id: shortcutsComponent; ShortcutsPopup {} }
    Popup {
        id: messagePopup; objectName: "messagePopup"; parent: Overlay.overlay; anchors.centerIn: parent; width: Math.min(parent.width-48,Math.max(300,Math.min(680,messageMeasure.boundingRect.width+60),headingMeasure.boundingRect.width+48)); height: Math.min(500,parent.height-48,messageText.contentHeight+messageHeading.implicitHeight+messageDone.implicitHeight+72); padding: 24; modal: true; focus: true
        property string heading: ""; property string body: ""
        TextMetrics { id: messageMeasure; font: messageText.font; text: messagePopup.body }
        TextMetrics { id: headingMeasure; font: messageHeading.font; text: messagePopup.heading }
        background: Card { tintPopup: true }
        contentItem: ColumnLayout { spacing: 12
            Label { id: messageHeading; wrapMode: Text.Wrap; text: messagePopup.heading; font.pixelSize: Math.round(22*bridge.fontScale); color: bridge.palette.text; Layout.fillWidth: true }
            OndaScrollView { Layout.fillWidth: true; Layout.fillHeight: true; contentWidth: availableWidth; clip: true; TextArea { id: messageText; width: parent.availableWidth; padding: 0; textFormat: Text.PlainText; text: bridge.translate(messagePopup.body); readOnly: true; wrapMode: Text.Wrap; selectByMouse: true; color: bridge.palette.text } }
            ActionButton { id: messageDone; primary: true; text: bridge.translate("Pronto"); Layout.alignment: Qt.AlignRight; onClicked: messagePopup.close() }
        }
    }
    Connections { target: workspace
        function onChoiceChanged() {
            const choice = workspace.choice
            const active = !choice.identity ? null
                : choice.type === "choose_download_format" ? downloadFormat
                : choice.type === "review_metadata_changes" ? metadataChanges : decision
            for (const popup of [decision, downloadFormat, metadataChanges]) {
                if (popup !== active && popup.instance)
                    popup.instance.close()
            }
            if (active)
                active.load()?.openChoice()
        }
        function onComparisonRequested(index) { comparison.load()?.openComparison(index) }
        function onCropRequested() { coverCrop.load()?.openCrop() }
        function onLyricsRequested() { app.toggleLyrics() }
        function onSettingsRequested() { app.openSettings("") }
        function onSettingsCategoryRequested(category) { app.openSettings(category) }
        function onShortcutsRequested() {
            if (!app.shortcutsPopup)
                app.shortcutsPopup = shortcutsComponent.createObject(app)
            app.shortcutsPopup.open()
        }
        function onMessage(title,text) { messagePopup.heading=title;messagePopup.body=text;messagePopup.open() }
    }
    Popup {
        parent:Overlay.overlay
        x:Math.max(12,(parent.width-width)/2);y:Math.max(12,parent.height-height-140)
        width:Math.min(400,parent.width-24);padding:14;modal:false;closePolicy:Popup.NoAutoClose
        visible:bridge.canUndoQueueRemoval
        background: Card { tintPopup: true }
        contentItem:RowLayout {
            Label {text:bridge.translate("Música removida da fila");color:bridge.palette.text;Layout.fillWidth:true;wrapMode:Text.Wrap}
            ActionButton {text:bridge.translate("Desfazer");onClicked:bridge.undoQueueRemoval()}
        }
    }

}
