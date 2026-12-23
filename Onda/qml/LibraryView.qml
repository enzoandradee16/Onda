import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: page
    property string mode: workspace.currentPage
    property bool catalog: mode === "catalog"
    property real catalogScrollOffset: 0
    property bool trackCatalogScroll: false
    signal catalogScrolled(real position)
    readonly property bool catalogSearching: catalog && workspace.activityValue(workspace.statusRevision, "busy").includes("search")
    function restoreCatalogScroll() {
        trackCatalogScroll = false;
        if (!catalog)
            return;
        Qt.callLater(function () {
            if (!page.catalog)
                return;
            libraryList.forceLayout();
            const available = Math.max(0, libraryList.contentHeight + libraryList.bottomMargin - libraryList.height);
            libraryList.contentY = libraryList.originY + Math.min(page.catalogScrollOffset, available);
            page.trackCatalogScroll = true;
        });
    }
    onCatalogChanged: restoreCatalogScroll()
    Component.onCompleted: restoreCatalogScroll()
    property bool history: mode === "history"
    readonly property bool spotifyBrowsing: !catalog && !history && !!workspace.optionValue(workspace.optionsRevision, "spotifyPlaylistsVisible")
    readonly property string cardSizeKey: history ? "history_card_size" : catalog ? "catalog_card_size" : "playlist_card_size"
    readonly property string cardSize: workspace.preferences[cardSizeKey] || "Grande"
    readonly property bool tinyCards: cardSize === "Muito pequeno"
    readonly property bool smallCards: tinyCards || cardSize === "Pequeno"
    property bool collectionOptionsCollapsed: false
    readonly property bool collectionPage: !catalog && !history && !spotifyBrowsing
    readonly property string collectionTitleText: workspace.optionValue(workspace.optionsRevision, "playlistTitle") || ""
    readonly property bool collectionOpen: collectionPage && (!!collectionTitleText || workspace.playlistModel.count > 0)
    readonly property string collectionCoverageText: workspace.optionValue(workspace.optionsRevision, "collectionCoverage") || ""
    readonly property string collectionReferenceText: workspace.optionValue(workspace.optionsRevision, "collectionReference") || ""
    property bool trackFiltersOpen: false
    property bool collectionDetailsOpen: false
    property string collectionQuery: ""
    property string creationQuery: ""
    property string collectionSort: ""
    property bool collectionDescending: false
    function sortedCollections(rows) {
        var result = rows.filter(function (row) {
            return page.collectionMatch(row);
        });
        if (!collectionSort)
            return result;
        return result.sort(function (a, b) {
            var key = page.collectionSort;
            var av = String(key === "date" ? a.created_at || a.creation_date || "" : a[key] || "");
            var bv = String(key === "date" ? b.created_at || b.creation_date || "" : b[key] || "");
            if (!av || !bv)
                return av ? -1 : bv ? 1 : 0;
            var comparison = av.localeCompare(bv);
            return page.collectionDescending ? -comparison : comparison;
        });
    }
    function collectionMatch(row) {
        var text = ((row.title || "") + " " + (row.owner || "")).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
        var date = String(row.created_at || row.creation_date || "");
        var term = page.creationQuery;
        if (term && date.indexOf(term) !== 0)
            return false;
        return page.collectionQuery.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim().split(/\s+/).every(function (term) {
            return text.indexOf(term) >= 0;
        });
    }
    spacing: Math.round(14 * bridge.spacing)
    Card {
        objectName: "collectionSummaryCard"
        visible: page.collectionOpen
        Layout.fillWidth: true
        implicitHeight: summary.implicitHeight + 20
        RowLayout {
            id: summary
            anchors.fill: parent
            anchors.margins: 10
            spacing: 10
            Card {
                Layout.preferredWidth: 64
                Layout.preferredHeight: 64
                LineIcon {
                    anchors.centerIn: parent
                    width: 28
                    height: 28
                    glyph: "music"
                    ink: bridge.palette.muted
                }
                RoundedArtwork {
                    anchors.fill: parent
                    visible: status === Image.Ready
                    source: page.collectionOpen ? workspace.optionValue(workspace.optionsRevision, "collectionCover") || "" : ""
                    fillMode: Image.PreserveAspectCrop
                    asynchronous: true
                    sourceSize.width: 128
                    sourceSize.height: 128
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2
                Label {
                    Layout.fillWidth: true
                    text: page.collectionTitleText || bridge.translate("Coleção")
                    textFormat: Text.PlainText
                    color: bridge.palette.text
                    elide: Text.ElideRight
                    font.weight: Font.DemiBold
                }
                Label {
                    Layout.fillWidth: true
                    visible: !!text
                    text: workspace.optionValue(workspace.optionsRevision, "collectionSubtitle") || ""
                    textFormat: Text.PlainText
                    color: bridge.palette.muted
                    elide: Text.ElideRight
                }
                Label {
                    Layout.fillWidth: true
                    text: bridge.translate(workspace.optionValue(workspace.optionsRevision, "collectionKind") === "album" ? "Álbum" : "Playlist") + " · " + workspace.playlistModel.count + " " + bridge.translate("faixas")
                    color: bridge.palette.muted
                    elide: Text.ElideRight
                }
            }
            CardSizeControl {
                objectName: "collapsedCollectionCardSizeControl"
                compact: page.width < 850 * bridge.fontScale
                settingKey: page.cardSizeKey
            }
            PlaybackButton {
                id: collectionToggle
                objectName: "collectionOptionsToggle"
                implicitWidth: Math.ceil(collectionToggleMetrics.advanceWidth) + 64
                Layout.minimumWidth: implicitWidth
                TextMetrics {
                    id: collectionToggleMetrics
                    text: collectionToggle.text
                    font.family: collectionToggle.font.family
                    font.pixelSize: Math.round(14 * bridge.fontScale)
                }
                glyph: page.collectionOptionsCollapsed ? "down" : "up"
                text: bridge.translate(page.collectionOptionsCollapsed ? "Expandir opções" : "Recolher opções")
                Accessible.name: text
                onClicked: page.collectionOptionsCollapsed = !page.collectionOptionsCollapsed
            }
            PlaybackButton {
                id: summaryActions
                objectName: "collectionSummaryActions"
                glyph: "more"
                Accessible.name: bridge.translate("Mais ações")
                onClicked: collectionActions.popup(summaryActions, Math.min(0, summaryActions.width - collectionActions.width), summaryActions.height + 6)
            }
        }
    }
    ColumnLayout {
        objectName: "collectionOptionsPanel"
        Layout.fillWidth: true
        Layout.fillHeight: page.spotifyBrowsing
        visible: page.catalog || page.history || page.spotifyBrowsing || !page.collectionOptionsCollapsed
        spacing: page.catalog || page.history ? page.spacing : Math.round(8 * bridge.spacing)
        GridLayout {
            Layout.fillWidth: true
            columns: page.catalog ? (page.width < 900 * bridge.fontScale ? 3 : 4) : 2
            columnSpacing: Math.round(10 * bridge.spacing)
            rowSpacing: 8
            OndaTextField {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.columnSpan: page.catalog && page.width < 900 * bridge.fontScale ? 3 : 1
                placeholderText: bridge.translate(page.history ? "Buscar no histórico" : page.catalog ? "Pesquise uma música ou cole um link" : "Link do álbum ou playlist")
                text: page.history ? workspace.optionValue(workspace.optionsRevision, "historyQuery") : page.catalog ? workspace.optionValue(workspace.optionsRevision, "query") : workspace.optionValue(workspace.optionsRevision, "playlistUrl")
                onTextEdited: workspace.setOption(page.history ? "historyQuery" : page.catalog ? "query" : "playlistUrl", text)
                onAccepted: if (!page.history && workspace.activityValue(workspace.statusRevision, "busy").indexOf(page.catalog ? "search" : "collection") < 0)
                    workspace.invoke(page.catalog ? "search" : "load_playlist", {})
            }
            ChoiceBox {
                Layout.fillWidth: page.width < 900 * bridge.fontScale
                visible: page.catalog
                model: ["Deezer", "Apple / iTunes", "Spotify", "Todos"]
                currentIndex: Math.max(0, model.indexOf(workspace.optionValue(workspace.optionsRevision, "provider")))
                onActivated: workspace.setOption("provider", currentText)
            }
            TaskButton {
                Layout.fillWidth: page.catalog && page.width < 900 * bridge.fontScale
                objectName: "libraryLoadButton"
                visible: !page.history
                primary: true
                idleText: bridge.translate(page.catalog ? "Pesquisar" : workspace.optionValue(workspace.optionsRevision, "playlistTitle") && workspace.optionValue(workspace.optionsRevision, "loadedPlaylistUrl") === workspace.optionValue(workspace.optionsRevision, "playlistUrl") ? "Atualizar" : "Carregar")
                operation: page.catalog ? "search" : "load_playlist"
                taskNames: page.catalog ? ["search"] : ["collection", "compare_collection", "check_matches"]
            }
            TaskButton {
                visible: page.catalog
                idleText: bridge.translate("Atualizar busca")
                operation: "search"
                parameters: ({
                        refresh: true
                    })
            }
        }
        RowLayout {
            visible: !page.catalog && !page.history
            Layout.fillWidth: true
            ActionButton {
                objectName: "spotifyPlaylistsButton"
                text: bridge.translate("Playlists do Spotify")
                primary: page.spotifyBrowsing
                onClicked: {
                    if (!workspace.activityValue(workspace.statusRevision, "spotifyConnected"))
                        workspace.invoke("configure_spotify", {});
                    else if (workspace.optionValue(workspace.optionsRevision, "spotifyPlaylistsLoaded"))
                        workspace.setOption("spotifyPlaylistsVisible", !page.spotifyBrowsing);
                    else
                        workspace.invoke("spotify_playlists", {});
                }
            }
            TaskButton {
                visible: page.spotifyBrowsing
                idleText: bridge.translate("Atualizar")
                operation: "spotify_playlists"
                taskNames: ["spotify_playlists"]
            }
            Label {
                visible: !workspace.activityValue(workspace.statusRevision, "spotifyConnected")
                Layout.fillWidth: true
                text: bridge.translate("Conecte sua conta Spotify para ver suas playlists.")
                color: bridge.palette.muted
                wrapMode: Text.Wrap
            }
        }
        Loader {
            visible: page.spotifyBrowsing
            Layout.fillWidth: true
            Layout.fillHeight: visible
            property bool opened: false
            active: opened || page.spotifyBrowsing
            onLoaded: opened = true
            sourceComponent: ColumnLayout {
                GridLayout {
                    objectName: "spotifyCollectionFilters"
                    Layout.fillWidth: true
                    columns: page.width >= 590 * bridge.fontScale ? 3 : 2
                    OndaTextField {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.columnSpan: parent.columns === 3 ? 1 : 2
                        placeholderText: bridge.translate("Buscar por nome ou dono")
                        text: page.collectionQuery
                        onTextEdited: page.collectionQuery = text
                    }
                    CollectionDateField {
                        id: creationDate
                        objectName: "spotifyCollectionDateFilter"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        dateLabel: "Data de criação"
                        value: page.creationQuery
                        onDateEdited: date => page.creationQuery = date
                    }
                    ActionButton {
                        text: bridge.translate("Limpar filtros")
                        onClicked: {
                            page.collectionQuery = "";
                            page.creationQuery = "";
                            creationDate.clear();
                        }
                    }
                }
                Label {
                    visible: page.creationQuery !== ""
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    text: bridge.translate("Somente coleções com data informada pelo serviço.")
                    color: bridge.palette.muted
                }
                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        text: bridge.translate("Ordenar por")
                        color: bridge.palette.muted
                    }
                    ChoiceBox {
                        Layout.fillWidth: true
                        model: ["Ordem original", "Nome", "Data de criação"]
                        onActivated: page.collectionSort = ["", "title", "date"][currentIndex]
                    }
                    ChoiceBox {
                        enabled: page.collectionSort !== ""
                        model: ["Crescente", "Decrescente"]
                        onActivated: page.collectionDescending = currentIndex === 1
                    }
                }
                OndaListView {
                    id: spotifyLists
                    objectName: "spotifyAccountPlaylists"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 10
                    reuseItems: true
                    model: page.sortedCollections(workspace.optionValue(workspace.optionsRevision, "spotifyPlaylists") || [])

                    EmptyState {
                        anchors.fill: parent
                        visible: spotifyLists.count === 0
                        heading: bridge.translate(workspace.activityValue(workspace.statusRevision, "busy").indexOf("spotify_playlists") >= 0 ? "Carregando playlists…" : "Nenhuma playlist encontrada")
                        description: bridge.translate("As playlists da conta conectada aparecerão aqui.")
                    }
                    delegate: Card {
                        required property var modelData
                        width: ListView.view.contentAreaWidth
                        height: 108
                        RowLayout {
                            anchors.fill: parent
                            anchors.margins: 12
                            spacing: 12
                            RoundedArtwork {
                                Layout.preferredWidth: 80
                                Layout.preferredHeight: 80
                                source: modelData.cover_url || ""
                                fillMode: Image.PreserveAspectFit
                                asynchronous: true
                                sourceSize.width: 160
                                sourceSize.height: 160
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.title
                                    textFormat: Text.PlainText
                                    color: bridge.palette.text
                                    font.bold: true
                                    elide: Text.ElideRight
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.owner || ""
                                    textFormat: Text.PlainText
                                    color: bridge.palette.muted
                                    elide: Text.ElideRight
                                }
                                Label {
                                    text: modelData.count === null ? "" : modelData.count + " " + bridge.translate("faixas")
                                    color: bridge.palette.muted
                                }
                            }
                            ActionButton {
                                text: bridge.translate("Abrir coleção")
                                enabled: workspace.activityValue(workspace.statusRevision, "busy").indexOf("collection") < 0
                                onClicked: workspace.invoke("spotify_playlist_open", {
                                    id: modelData.id
                                })
                            }
                            ActionButton {
                                visible: spotifyLists.contentAreaWidth >= 760
                                text: bridge.translate("Usar em reprodução")
                                enabled: workspace.activityValue(workspace.statusRevision, "busy").indexOf("collection") < 0
                                onClicked: workspace.invoke("spotify_playlist_playback", {
                                    id: modelData.id
                                })
                            }
                            ActionButton {
                                id: spotifyMore
                                text: bridge.translate("Mais ações")
                                onClicked: spotifyActions.popup(spotifyMore, 0, spotifyMore.height)
                            }
                            OndaMenu {
                                id: spotifyActions
                                OndaMenuItem {
                                    visible: spotifyLists.contentAreaWidth < 760
                                    text: bridge.translate("Usar em reprodução")
                                    enabled: workspace.activityValue(workspace.statusRevision, "busy").indexOf("collection") < 0
                                    onTriggered: workspace.invoke("spotify_playlist_playback", {
                                        id: modelData.id
                                    })
                                }
                                OndaMenuItem {
                                    text: bridge.translate("Baixar agora")
                                    enabled: workspace.activityValue(workspace.statusRevision, "busy").indexOf("collection") < 0
                                    onTriggered: workspace.invoke("spotify_playlist_download", {
                                        id: modelData.id
                                    })
                                }
                                OndaMenuItem {
                                    text: bridge.translate("Adicionar aos downloads")
                                    enabled: workspace.activityValue(workspace.statusRevision, "busy").indexOf("collection") < 0
                                    onTriggered: workspace.invoke("spotify_playlist_add", {
                                        id: modelData.id
                                    })
                                }
                            }
                        }
                    }
                }
                TaskButton {
                    visible: Number(workspace.optionValue(workspace.optionsRevision, "spotifyPlaylistsNext")) >= 0
                    idleText: bridge.translate("Carregar mais")
                    operation: "spotify_playlists"
                    parameters: ({
                            more: true
                        })
                    taskNames: ["spotify_playlists"]
                }
            }
        }
        RowLayout {
            visible: page.history
            Layout.fillWidth: true
            spacing: 8
            Repeater {
                model: ["Todos", "Áudio", "Vídeo", "Imagens"]
                SegmentButton {
                    required property string modelData
                    objectName: "historyFilter_" + modelData
                    text: bridge.translate(modelData)
                    primary: workspace.optionValue(workspace.optionsRevision, "historyKind") === modelData
                    onClicked: workspace.setOption("historyKind", modelData)
                }
            }
        }
        RowLayout {
            objectName: "spotifySetupNotice"
            visible: page.catalog && workspace.optionValue(workspace.optionsRevision, "provider") === "Spotify" && !workspace.activityValue(workspace.statusRevision, "spotifySearchReady")
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                color: bridge.palette.muted
                text: bridge.translate("Configure a API em Configurações → Contas para pesquisar músicas no Spotify.")
            }
            ActionButton {
                text: bridge.translate("Configurar Spotify")
                onClicked: workspace.invoke("configure_spotify", {})
            }
        }
        RowLayout {
            visible: page.catalog
            Layout.fillWidth: true
            OndaTextField {
                Layout.fillWidth: true
                placeholderText: bridge.translate("Artista")
                onTextEdited: workspace.setOption("filterArtist", text)
            }
            OndaTextField {
                Layout.fillWidth: true
                placeholderText: bridge.translate("Álbum")
                onTextEdited: workspace.setOption("filterAlbum", text)
            }
            OndaTextField {
                Layout.fillWidth: true
                placeholderText: bridge.translate("Versão")
                onTextEdited: workspace.setOption("filterVersion", text)
            }
        }
        Flow {
            visible: !page.catalog && !page.spotifyBrowsing
            Layout.fillWidth: true
            spacing: 6
            ActionButton {
                visible: !page.history
                compact: true
                text: bridge.translate("Importar lista")
                onClicked: workspace.invoke("import_playlist", {})
            }
            ActionButton {
                visible: !page.history
                compact: true
                text: bridge.translate("Adicionar aos downloads")
                enabled: workspace.collectionFilterModel.count > 0
                onClicked: workspace.invoke("playlist_add", {})
            }
            ActionButton {
                visible: !page.history
                compact: true
                primary: true
                text: bridge.translate("Usar em reprodução")
                enabled: workspace.collectionFilterModel.count > 0
                onClicked: workspace.invoke("playlist_playback", {})
            }
            ActionButton {
                visible: page.history && !!workspace.optionValue(workspace.optionsRevision, "historyUndo")
                text: bridge.translate("Desfazer remoção")
                onClicked: workspace.invoke("history_undo", {})
            }
            ActionButton {
                visible: page.history
                text: bridge.translate("Limpar histórico")
                onClicked: workspace.invoke("history_clear", {})
            }
            ActionButton {
                id: collectionActionsButton
                objectName: "openCollectionActions"
                compact: !page.history
                visible: page.history || !page.collectionOpen
                text: bridge.translate(page.history ? "Exportar histórico" : "Mais ações")
                onClicked: if (page.history)
                    workspace.invoke("export_history", {})
                else
                    collectionActions.popup(collectionActionsButton, 0, collectionActionsButton.height + 6)
            }
            OndaMenu {
                id: collectionActions
                objectName: "collectionActionsMenu"
                OndaMenuItem {
                    text: bridge.translate("Exportar")
                    onTriggered: workspace.invoke(page.history ? "export_history" : "export_playlist", {})
                }
                OndaMenuItem {
                    visible: page.collectionOpen
                    text: bridge.translate("Conferir lista importada")
                    enabled: workspace.playlistModel.count > 0 && workspace.activityValue(workspace.statusRevision, "busy").length === 0
                    onTriggered: workspace.invoke("compare_imported_collection", {})
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Selecionar todas")
                    onTriggered: workspace.invoke("check_all", {
                        model: "playlists",
                        checked: true
                    })
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Desmarcar todas")
                    onTriggered: workspace.invoke("check_all", {
                        model: "playlists",
                        checked: false
                    })
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Conferir versões")
                    enabled: workspace.activityValue(workspace.statusRevision, "busy").length === 0
                    onTriggered: workspace.invoke("check_matches", {})
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Conferir arquivos locais")
                    enabled: workspace.activityValue(workspace.statusRevision, "busy").length === 0
                    onTriggered: workspace.invoke("compare_playlist", {})
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Selecionar ausentes")
                    onTriggered: workspace.invoke("playlist_missing", {})
                }
            }
        }
        RowLayout {
            visible: page.collectionPage
            Layout.fillWidth: true
            OndaTextField {
                id: collectionTitle
                objectName: "collectionTitleFilter"
                Layout.fillWidth: true
                placeholderText: bridge.translate("Título")
                text: workspace.collectionFilterModel.filters.title
                onTextEdited: collectionFilterTimer.restart()
            }
            ActionButton {
                objectName: "collectionFiltersToggle"
                text: bridge.translate("Filtros")
                checkable: true
                checked: page.trackFiltersOpen
                primary: checked
                onClicked: page.trackFiltersOpen = checked
            }
        }
        GridLayout {
            objectName: "collectionTrackFilters"
            visible: page.collectionPage && page.trackFiltersOpen
            Layout.fillWidth: true
            columns: page.width >= 660 * bridge.fontScale ? 4 : 2
            OndaTextField {
                id: collectionArtist
                objectName: "collectionArtistFilter"
                Layout.fillWidth: true
                placeholderText: bridge.translate("Artista")
                text: workspace.collectionFilterModel.filters.artist
                onTextEdited: collectionFilterTimer.restart()
            }
            OndaTextField {
                id: collectionAlbum
                objectName: "collectionAlbumFilter"
                Layout.fillWidth: true
                placeholderText: bridge.translate("Álbum")
                text: workspace.collectionFilterModel.filters.album
                onTextEdited: collectionFilterTimer.restart()
            }
            CollectionDateField {
                id: collectionDate
                objectName: "collectionDateFilter"
                Layout.fillWidth: true
                Layout.columnSpan: 1
                dateLabel: workspace.optionValue(workspace.optionsRevision, "collectionKind") === "album" ? "Data de lançamento" : "Data de criação"
                value: workspace.collectionFilterModel.filters.date
                onDateEdited: collectionFilterTimer.restart()
            }
            ActionButton {
                text: bridge.translate("Limpar filtros")
                onClicked: {
                    collectionFilterTimer.stop();
                    workspace.collectionFilterModel.setFilters("", "", "", "");
                    collectionDate.clear();
                }
            }
        }
        RowLayout {
            visible: page.collectionPage && page.trackFiltersOpen
            Layout.fillWidth: true
            Label {
                text: bridge.translate("Ordenar por")
                color: bridge.palette.muted
            }
            ChoiceBox {
                id: trackSort
                Layout.fillWidth: true
                model: ["Ordem original", "Título", "Artista", "Álbum", "Data de lançamento"]
                onActivated: workspace.collectionFilterModel.setOrdering(["", "title", "artist", "album", "release_date"][currentIndex], trackDirection.currentIndex === 1)
            }
            ChoiceBox {
                id: trackDirection
                enabled: trackSort.currentIndex > 0
                model: ["Crescente", "Decrescente"]
                onActivated: workspace.collectionFilterModel.setOrdering(["", "title", "artist", "album", "release_date"][trackSort.currentIndex], currentIndex === 1)
            }
        }
        RowLayout {
            visible: page.collectionOpen
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                text: workspace.collectionFilterModel.count + " / " + workspace.playlistModel.count
                color: bridge.palette.muted
            }
            ActionButton {
                compact: true
                visible: !!page.collectionCoverageText
                text: bridge.translate(page.collectionDetailsOpen ? "Fechar" : "Ver detalhes")
                onClicked: page.collectionDetailsOpen = !page.collectionDetailsOpen
            }
        }
        Label {
            objectName: "collectionCoverage"
            visible: page.collectionOpen && page.collectionDetailsOpen && !!text
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: bridge.palette.muted
            text: bridge.translate(page.collectionCoverageText)
        }
        Label {
            visible: page.collectionOpen && !!text
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            color: bridge.palette.muted
            text: bridge.translate(page.collectionReferenceText)
        }
        Timer {
            id: collectionFilterTimer
            interval: 150
            onTriggered: workspace.collectionFilterModel.setFilters(collectionTitle.text, collectionArtist.text, collectionAlbum.text, collectionDate.filterDate)
        }
    }
    RowLayout {
        visible: !page.spotifyBrowsing && (page.catalog || page.history || !page.collectionOpen)
        Layout.alignment: Qt.AlignRight
        PlaybackButton {
            objectName: "catalogScrollToTop"
            visible: page.catalog
            enabled: !libraryList.atYBeginning
            glyph: "up"
            Accessible.name: bridge.translate("Voltar ao início")
            onClicked: libraryList.positionViewAtBeginning()
        }
        CardSizeControl {
            objectName: "collectionCardSizeControl"
            settingKey: page.cardSizeKey
        }
    }
    Card {
        id: batchActions
        objectName: "librarySelectionActions"
        parent: libraryList
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 24
        anchors.bottomMargin: 8
        z: 10
        width: Math.min(parent.width - 32, batchRow.implicitWidth + 16)
        height: batchRow.implicitHeight + 12
        readonly property string selectionModel: page.history ? "history" : page.catalog ? "catalog" : "playlists"
        property int selectionRevision: 0
        readonly property int selectedCount: workspace.checkedMusicCount(selectionRevision, selectionModel)
        function updateSelectionCount() {
            selectionRevision++;
        }
        Connections {
            target: page.history ? workspace.historyModel : page.catalog ? workspace.catalogModel : workspace.collectionFilterModel
            function onDataChanged() { Qt.callLater(batchActions.updateSelectionCount); }
            function onModelReset() { Qt.callLater(batchActions.updateSelectionCount); }
            function onRowsInserted() { Qt.callLater(batchActions.updateSelectionCount); }
            function onRowsRemoved() { Qt.callLater(batchActions.updateSelectionCount); }
        }
        visible: !page.spotifyBrowsing && selectedCount > 0
        RowLayout {
            id: batchRow
            anchors.fill: parent
            anchors.margins: 6
            spacing: 6
            Label {
                Layout.fillWidth: true
                elide: Text.ElideRight
                text: bridge.translate("Selecionados") + " " + batchActions.selectedCount
                color: bridge.palette.text
            }
            ActionButton {
                visible: !page.history
                compact: true
                text: bridge.translate("Ações")
                onClicked: batchMenu.popup()
                OndaMenu {
                    id: batchMenu
                    OndaMenuItem {
                        text: bridge.translate("Adicionar à fila")
                        onTriggered: workspace.invoke("music_batch", {model: batchActions.selectionModel, command: "queue"})
                    }
                    OndaMenuItem {
                        text: bridge.translate("Baixar agora")
                        onTriggered: workspace.invoke("music_batch", {model: batchActions.selectionModel, command: "download"})
                    }
                }
            }
            ActionButton {
                compact: true
                text: "×"
                Accessible.name: bridge.translate("Limpar seleção")
                onClicked: workspace.invoke("music_batch", {model: batchActions.selectionModel, command: "clear"})
            }
        }
    }
    OndaListView {
        id: libraryList
        visible: !page.spotifyBrowsing
        objectName: "libraryScrollList"
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        bottomMargin: batchActions.height + 16
        spacing: Math.round((page.tinyCards ? 2 : 10) * bridge.spacing)
        reuseItems: true
        boundsBehavior: page.catalog ? Flickable.StopAtBounds : Flickable.DragAndOvershootBounds
        onContentYChanged: {
            if (page.catalog && page.trackCatalogScroll && page.visible && count > 0)
                page.catalogScrolled(Math.max(0, contentY - originY));
        }
        model: page.catalog ? workspace.catalogModel : page.history ? workspace.historyModel : workspace.collectionFilterModel
        BusyIndicator {
            parent: libraryList
            anchors.top: parent.top
            anchors.right: parent.right
            anchors.rightMargin: 24
            anchors.topMargin: 8
            width: 30
            height: 30
            running: page.catalogSearching && libraryList.count > 0
            visible: running
            Accessible.name: bridge.translate("Pesquisando músicas…")
            objectName: "catalogSearchLoading"
        }
        EmptyState {
            objectName: "libraryEmptyState"
            anchors.fill: parent
            visible: parent.count === 0
            heading: bridge.translate(page.history ? (workspace.optionValue(workspace.optionsRevision, "historyQuery") || workspace.optionValue(workspace.optionsRevision, "historyKind") !== "Todos" ? "Nenhum arquivo encontrado" : "Seu histórico está vazio") : page.catalog ? (workspace.activityValue(workspace.statusRevision, "busy").indexOf("search") >= 0 ? "Pesquisando músicas…" : workspace.optionValue(workspace.optionsRevision, "catalogSearched") ? "Nenhuma música encontrada" : "Encontre sua próxima música") : (workspace.activityValue(workspace.statusRevision, "busy").indexOf("collection") >= 0 ? "Carregando álbum ou playlist…" : "Nenhuma faixa para mostrar"))
            description: bridge.translate(page.history ? (workspace.optionValue(workspace.optionsRevision, "historyQuery") || workspace.optionValue(workspace.optionsRevision, "historyKind") !== "Todos" ? "Tente outro termo para buscar no histórico." : "Seus downloads e arquivos exportados aparecerão aqui.") : page.catalog ? (workspace.activityValue(workspace.statusRevision, "busy").indexOf("search") >= 0 ? "Aguarde os resultados ou clique em Cancelar." : workspace.optionValue(workspace.optionsRevision, "catalogSearched") ? "Tente outra busca ou ajuste os filtros de artista, álbum e versão." : "Pesquise por música ou artista, ou cole um link de faixa.") : workspace.collectionFilterModel.count < workspace.playlistModel.count ? "Tente outros filtros." : "Cole o link de um álbum ou playlist e clique em Carregar, ou importe uma lista.")
        }

        ScrollToTop {
            target: libraryList
            viewport: libraryList
            visible: !page.catalog && libraryList.contentY > libraryList.originY
        }
        delegate: Card {
            id: rowCard
            objectName: "libraryTrackCard"
            required property var entry
            required property int index
            readonly property int actionIndex: page.catalog || page.history ? index : entry._source_row
            readonly property bool previewing: page.catalog
                && workspace.optionValue(workspace.optionsRevision, "previewKind") === "catalog"
                && workspace.optionValue(workspace.optionsRevision, "previewSource") === entry.source_url
                && (workspace.optionValue(workspace.optionsRevision, "previewActive")
                    || workspace.activityValue(workspace.statusRevision, "busy").includes("catalog_preview"))
            width: ListView.view.contentAreaWidth
            height: page.tinyCards ? Math.round(64 * bridge.fontScale) : Math.max(page.history ? (page.smallCards ? 76 : page.cardSize === "Médio" ? 104 : 132) : page.catalog ? (page.smallCards ? 120 : page.cardSize === "Médio" ? 148 : 168) : (page.smallCards ? 132 : page.cardSize === "Médio" ? 160 : 192), trackDetails.implicitHeight + 24)
            color: rowCard.modifierSelected ? bridge.palette.selected : rowCard.surfaceColor
            border.width: page.tinyCards ? 0 : (bridge.palette.flat_black ? 0 : 1)
            readonly property string selectionModel: page.history ? "history" : page.catalog ? "catalog" : "playlists"
            readonly property bool modifierSelected: !!rowCard.entry && workspace.musicRowSelected(workspace.musicSelectionRevision, selectionModel, rowCard.actionIndex)
            function requestDetails() {
                if (!page.visible || typeof entry === "undefined" || !entry)
                    return;
                if (page.history)
                    workspace.invoke("request_history_details", {
                        id: entry.id
                    });
                else if (entry.source_url && !entry._details_checked && (!entry.cover_url || !entry.release_date))
                    workspace.invoke("request_card_details", {
                        model: page.catalog ? "catalog" : "playlists",
                        source: entry.source_url,
                        index: rowCard.actionIndex
                    });
            }
            Component.onCompleted: requestDetails()
            ListView.onReused: requestDetails()
            onEntryChanged: if (page.history)
                requestDetails()
            Connections {
                target: page
                function onVisibleChanged() {
                    if (page.visible)
                        rowCard.requestDetails();
                }
            }
            OndaMenu {
                id: historyContext
                objectName: "libraryCardActions"
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Reproduzir")
                    onTriggered: workspace.invoke("catalog_playback", {
                        model: page.catalog ? "catalog" : "playlists",
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Adicionar à fila")
                    onTriggered: workspace.invoke("jukebox_add", {
                        model: rowCard.selectionModel,
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Baixar agora")
                    onTriggered: workspace.invoke("catalog_download", {
                        model: page.catalog ? "catalog" : "playlists",
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Adicionar aos downloads")
                    onTriggered: workspace.invoke("catalog_add", {
                        model: page.catalog ? "catalog" : "playlists",
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: page.catalog
                    text: bridge.translate(rowCard.previewing ? "Parar prévia" : "Ouvir prévia")
                    onTriggered: workspace.invoke("preview_catalog", {
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Ver no catálogo")
                    onTriggered: workspace.invoke("open_url", {
                        url: rowCard.entry.source_url
                    })
                }
                OndaMenuItem {
                    visible: !page.history
                    text: bridge.translate("Copiar link")
                    onTriggered: workspace.invoke("copy_link", {
                        url: rowCard.entry.source_url
                    })
                }
                OndaMenuItem {
                    visible: page.catalog
                    text: bridge.translate("Comparar resultados")
                    onTriggered: workspace.invoke("compare_results", {
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: page.history
                    text: bridge.translate("Abrir arquivo")
                    onTriggered: workspace.invoke(rowCard.entry.is_image ? "history_preview" : "open_file", {
                        path: rowCard.entry.path,
                        id: rowCard.entry.id
                    })
                }
                OndaMenuItem {
                    visible: page.history
                    text: bridge.translate("Editar metadados")
                    onTriggered: workspace.invoke("history_edit", rowCard.entry.checked ? {} : {
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: page.history && !rowCard.entry.is_image
                    text: bridge.translate("Usar em reprodução")
                    onTriggered: workspace.invoke("history_effects", {
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    visible: page.history
                    text: bridge.translate("Baixar novamente")
                    enabled: !!rowCard.entry.source
                    onTriggered: workspace.invoke("history_retry", {
                        index: rowCard.actionIndex
                    })
                }
                OndaMenuItem {
                    objectName: "removeHistoryContext"
                    visible: page.history
                    text: bridge.translate("Remover")
                    onTriggered: workspace.invoke("history_remove", {
                        id: rowCard.entry.id
                    })
                }
            }
            Keys.onPressed: function (event) {
                if (event.key === Qt.Key_Menu || (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier))) {
                    historyContext.popup();
                    event.accepted = true;
                }
            }
            TapHandler {
                acceptedButtons: Qt.RightButton
                onTapped: historyContext.popup()
            }
            MouseArea {
                objectName: "openHistoryImages"
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton
                enabled: page.history && !!rowCard.entry.is_image
                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: workspace.invoke("history_preview", {
                    id: rowCard.entry.id
                })
            }
            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.LeftButton
                onPressed: function (mouse) {
                    mouse.accepted = !!(mouse.modifiers & (Qt.ControlModifier | Qt.ShiftModifier));
                }
                onClicked: function (mouse) {
                    workspace.selectMusicRows(rowCard.selectionModel, rowCard.index, mouse.modifiers);
                }
            }
            RowLayout {
                visible: page.tinyCards
                anchors.fill: parent
                anchors.margins: 8
                spacing: 12
                CheckBox {
                    checked: !!rowCard.entry.checked
                    onToggled: workspace.invoke("check", {
                        model: rowCard.selectionModel,
                        index: rowCard.actionIndex,
                        checked: checked
                    })
                }
                RoundedArtwork {
                    Layout.preferredWidth: 40
                    Layout.preferredHeight: 40
                    source: page.tinyCards ? rowCard.entry.cover_url || "" : ""
                    sourceSize.width: 80
                    sourceSize.height: 80
                    fillMode: Image.PreserveAspectCrop
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 2
                    Label {
                        Layout.fillWidth: true
                        text: rowCard.entry.title || rowCard.entry.name || ""
                        color: bridge.palette.text
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    Label {
                        Layout.fillWidth: true
                        text: rowCard.entry.artist || ""
                        color: bridge.palette.muted
                        elide: Text.ElideRight
                    }
                }
                Label {
                    visible: rowCard.width > 850
                    Layout.preferredWidth: rowCard.width * .22
                    text: rowCard.entry.album || ""
                    color: bridge.palette.muted
                    elide: Text.ElideRight
                }
                Label {
                    visible: rowCard.width > 1100
                    Layout.preferredWidth: 150
                    text: rowCard.entry.date_display || rowCard.entry.release_date || ""
                    color: bridge.palette.muted
                    elide: Text.ElideRight
                }
                Label {
                    text: rowCard.entry.duration > 0 ? workspace.clock(rowCard.entry.duration) : ""
                    color: bridge.palette.muted
                }
                PlaybackButton {
                    objectName: page.catalog ? "catalogDownloadButton" : ""
                    glyph: page.history ? "play" : "down"
                    Accessible.name: bridge.translate(page.history ? "Abrir arquivo" : "Baixar agora")
                    ToolTip.visible: hovered
                    ToolTip.text: Accessible.name
                    onClicked: workspace.invoke(page.history ? (rowCard.entry.is_image ? "history_preview" : "open_file") : "catalog_download", page.history ? {
                        path: rowCard.entry.path,
                        id: rowCard.entry.id
                    } : {
                        model: page.catalog ? "catalog" : "playlists",
                        index: rowCard.actionIndex
                    })
                }
                PlaybackButton {
                    objectName: "catalogPreviewButton"
                    visible: page.catalog
                    glyph: rowCard.previewing ? "stop" : "play"
                    Accessible.name: bridge.translate(rowCard.previewing ? "Parar prévia" : "Ouvir prévia")
                    ToolTip.visible: hovered
                    ToolTip.text: Accessible.name
                    onClicked: workspace.invoke("preview_catalog", {index: rowCard.actionIndex})
                }
                PlaybackButton {
                    glyph: "more"
                    Accessible.name: bridge.translate("Mais ações")
                    onClicked: historyContext.popup()
                }
            }
            RowLayout {
                id: trackBody
                visible: !page.tinyCards
                anchors.fill: parent
                anchors.margins: 12
                spacing: Math.round(18 * bridge.spacing)
                CheckBox {
                    checked: rowCard.entry.checked || false
                    onToggled: workspace.invoke("check", {
                        model: rowCard.selectionModel,
                        index: rowCard.actionIndex,
                        checked: checked
                    })
                }
                RoundedArtwork {
                    objectName: "libraryArtwork"
                    readonly property bool artworkReady: status === Image.Ready
                    source: page.tinyCards ? "" : rowCard.entry.cover_url || ""
                    sourceSize.width: 440
                    sourceSize.height: 440
                    Layout.preferredWidth: Math.min(rowCard.height - 24, page.smallCards ? 76 : page.cardSize === "Médio" ? 112 : page.catalog ? 128 : 168, rowCard.width * 0.25)
                    Layout.preferredHeight: Layout.preferredWidth
                    fillMode: Image.PreserveAspectFit
                    asynchronous: true
                    TapHandler {
                        acceptedModifiers: Qt.NoModifier
                        enabled: page.history && !!rowCard.entry.is_image
                        onTapped: workspace.invoke("history_preview", {
                            id: rowCard.entry.id
                        })
                    }
                    LineIcon {
                        anchors.centerIn: parent
                        visible: parent.status !== Image.Ready && !!rowCard.entry.is_image
                        glyph: "images"
                        width: 30
                        height: 30
                        ink: bridge.palette.muted
                    }
                    Label {
                        anchors.centerIn: parent
                        visible: parent.status !== Image.Ready && !rowCard.entry.is_image
                        text: "♪"
                        font.pixelSize: Math.round(36 * bridge.fontScale)
                        color: bridge.palette.muted
                    }
                }
                ColumnLayout {
                    id: trackDetails
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: Math.round((page.smallCards ? 3 : 7) * bridge.spacing)
                    Label {
                        text: rowCard.entry.title || rowCard.entry.name || ""
                        font.pixelSize: Math.round((page.smallCards ? 14 : page.cardSize === "Médio" ? 16 : 17) * bridge.fontScale)
                        font.weight: Font.DemiBold
                        color: bridge.palette.text
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    Label {
                        text: page.history ? (rowCard.entry.date_display || rowCard.entry.date) + " · " + rowCard.entry.mode : (rowCard.entry.artist || "")
                        color: bridge.palette.muted
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    Label {
                        visible: page.history && (!!rowCard.entry.artist || !!rowCard.entry.album)
                        text: [rowCard.entry.artist || "", rowCard.entry.album || ""].filter(Boolean).join(" · ")
                        color: bridge.palette.muted
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    Label {
                        id: catalogMetadataLine
                        visible: page.catalog || (!page.history && !!text)
                        Layout.preferredHeight: page.catalog ? catalogLine.height : implicitHeight
                        FontMetrics { id: catalogLine; font: catalogMetadataLine.font }
                        text: workspace.albumReleaseText(rowCard.entry)
                        color: bridge.palette.muted
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                    }
                    PlatformBadge {
                        visible: page.catalog || imageMedia || (!!platformKey && !!label)
                        Layout.preferredHeight: page.catalog ? Math.max(20, catalogLine.height) : implicitHeight
                        imageMedia: !!rowCard.entry.is_image
                        platformKey: rowCard.entry.platform_key || ""
                        label: rowCard.entry.platform || ""
                    }
                    Label {
                        Layout.fillWidth: true
                        elide: Text.ElideRight
                        Layout.preferredHeight: page.catalog ? catalogLine.height : implicitHeight
                        visible: page.catalog || (!page.history && !!text)
                        text: rowCard.entry.comparison || (rowCard.entry.service !== rowCard.entry.platform ? rowCard.entry.service || "" : "")
                        color: bridge.palette.muted
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: Math.round(10 * bridge.spacing)
                        ActionButton {
                            objectName: page.catalog ? "catalogDownloadButton" : ""
                            primary: true
                            text: bridge.translate(page.history ? "Abrir arquivo" : "Baixar agora")
                            onClicked: workspace.invoke(page.history ? (rowCard.entry.is_image ? "history_preview" : "open_file") : "catalog_download", page.history ? {
                                path: rowCard.entry.path,
                                id: rowCard.entry.id
                            } : {
                                model: page.catalog ? "catalog" : "playlists",
                                index: rowCard.actionIndex
                            })
                        }
                        ActionButton {
                            visible: page.catalog
                            text: bridge.translate("Adicionar")
                            onClicked: destinations.popup()
                            QueueDestinationMenu {
                                id: destinations
                                recordIndex: rowCard.actionIndex
                            }
                        }
                        ActionButton {
                            objectName: "catalogPreviewButton"
                            visible: page.catalog
                            text: bridge.translate(rowCard.previewing ? "Parar prévia" : "Ouvir prévia")
                            onClicked: workspace.invoke("preview_catalog", {
                                index: rowCard.actionIndex
                            })
                        }
                        ActionButton {
                            visible: false
                            text: bridge.translate("Ver no catálogo")
                            onClicked: workspace.invoke("open_url", {
                                url: rowCard.entry.source_url
                            })
                        }
                        ActionButton {
                            visible: false
                            text: bridge.translate("Comparar resultados")
                            onClicked: workspace.invoke("compare_results", {
                                index: rowCard.actionIndex
                            })
                        }
                        ActionButton {
                            visible: false
                            text: bridge.translate("Editar metadados")
                            onClicked: workspace.invoke("history_edit", {
                                index: rowCard.actionIndex
                            })
                        }
                        ActionButton {
                            visible: false
                            text: bridge.translate("Efeitos")
                            onClicked: workspace.invoke("history_effects", {
                                index: rowCard.actionIndex
                            })
                        }
                        ActionButton {
                            objectName: "removeHistoryButton"
                            visible: page.history
                            text: bridge.translate("Remover")
                            onClicked: workspace.invoke("history_remove", {
                                id: rowCard.entry.id
                            })
                        }
                        ActionButton {
                            visible: false
                            text: bridge.translate("Baixar novamente")
                            enabled: !!rowCard.entry.source
                            onClicked: workspace.invoke("history_retry", {
                                index: rowCard.actionIndex
                            })
                        }
                        ActionButton {
                            text: bridge.translate("Mais ações")
                            onClicked: historyContext.popup()
                        }
                    }
                }
            }
        }
    }
}
