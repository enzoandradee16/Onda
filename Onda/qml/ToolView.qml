import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
OndaScrollView {
    property bool showOriginalImage:false
    property int metadataTab: 0
    property bool metadataBatchOpened: false
    readonly property string imageInputKey:String(workspace.optionValue(workspace.optionsRevision,"imageSource") || "")+"|"+String(workspace.optionValue(workspace.optionsRevision,"imageUrl") || "")+"|"+JSON.stringify([workspace.preferences.image_remove_background,workspace.preferences.image_crop,workspace.preferences.image_rotation,workspace.preferences.image_background,workspace.preferences.image_background_color,workspace.preferences.image_background_image])
    onImageInputKeyChanged:showOriginalImage=false
    CustomAccentPopup {
        id:imageBackgroundColorPicker
        objectName:"imageBackgroundColorPicker"
        initialColor:workspace.preferences.image_background_color || "#FFFFFF"
        titleText:"Cor do fundo";themePreview:false
        onSelected:function(color){workspace.setSetting("image_background_color",color)}
    }
    Shortcut {sequence:"Ctrl+V";enabled:page.visible && page.mode==="images";onActivated:{
        var field=page.Window.window.activeFocusItem
        if(!workspace.clipboardHasImage() && field && typeof field.paste === "function")field.paste()
        else workspace.invoke("image_paste",{})
    }}
    Shortcut {sequence:"Ctrl+Shift+C";enabled:page.visible && page.mode==="metadata" && page.metadataTab===0;onActivated:workspace.invoke("metadata_copy",{})}
    Shortcut {sequence:"Ctrl+Shift+V";enabled:page.visible && page.mode==="metadata" && page.metadataTab===0 && workspace.metadataClipboardAvailable;onActivated:workspace.invoke("metadata_paste",{})}
    Shortcut {sequence:"Ctrl+Alt+Z";enabled:page.visible && page.mode==="metadata" && !!workspace.optionValue(workspace.optionsRevision,"metadataUndoAvailable");onActivated:workspace.invoke("metadata_undo",{})}
    property var effectsLyricFrame: ({})
    Timer { interval: 100; running: page.visible && page.mode === "effects"; repeat: true; onTriggered: page.effectsLyricFrame=workspace.lyricsClock(true) }
    signal lyricsRequested()
    id: page

    property var scrollTopButton: ScrollToTop { target: page.contentItem; viewport: page }
    property string mode: workspace.currentPage
    readonly property bool effectsSearching: workspace.activityValue(workspace.statusRevision,"busy").indexOf("effects_collection")>=0 || workspace.activityValue(workspace.statusRevision,"busy").indexOf("effects_search")>=0 || workspace.activityValue(workspace.statusRevision,"busy").indexOf("effects_load")>=0 || workspace.activityValue(workspace.statusRevision,"busy").indexOf("effects_queue_info")>=0
    readonly property var inlineImages: workspace.optionValue(workspace.optionsRevision,"imageGalleryEmbedded") ? (workspace.optionValue(workspace.optionsRevision,"imageGallery") || []) : []
    readonly property int inlineImageIndex: workspace.optionValue(workspace.optionsRevision,"imageGalleryIndex") || 0
    readonly property var inlineImage: inlineImages[inlineImageIndex] || ({})
    function navigateImage(delta) { var next=inlineImageIndex+delta; if(next>=0 && next<inlineImages.length)workspace.setOption("imageGalleryIndex",next) }
    readonly property var converterSources: workspace.optionValue(workspace.optionsRevision, "converterSources") || []
    property bool audioOnly: converterSources.some(function(path) { return /\.(mp3|m4a|aac|flac|wav|ogg|opus)$/i.test(path) })
    clip: true
    contentWidth: availableWidth
    OndaMenu {id:toolActions;objectName:"toolContextMenu"
        OndaMenuItem {text:bridge.translate("Abrir arquivo");onTriggered:workspace.invoke("pick",{kind:page.mode==="images" ? "image" : page.mode})}
        OndaMenuItem {visible:page.mode==="effects";text:bridge.translate("Fila de reprodução");onTriggered:workspace.setOption("effectsQueueOpen",true)}
        OndaMenuItem {visible:page.mode==="effects";text:bridge.translate("Reproduzir / Pausar");enabled:!!workspace.optionValue(workspace.optionsRevision,"effectsSource");onTriggered:workspace.invoke("effects_play_pause",{})}
        OndaMenuItem {visible:page.mode==="effects";text:bridge.translate("Buscar letra online");enabled:!!workspace.optionValue(workspace.optionsRevision,"effectsSource");onTriggered:workspace.invoke("lyrics_online",{jukebox:false})}
        OndaMenuItem {visible:page.mode==="converter";text:bridge.translate("Converter");enabled:workspace.optionValue(workspace.optionsRevision,"converterSources").length>0;onTriggered:workspace.invoke("convert",{})}
        OndaMenuItem {visible:page.mode==="images";text:bridge.translate("Prévia");enabled:!!workspace.optionValue(workspace.optionsRevision,"imageSource");onTriggered:workspace.invoke("image_preview",{})}
        OndaMenuItem {visible:page.mode==="metadata";text:bridge.translate("Identificar pelo nome");enabled:workspace.optionValue(workspace.optionsRevision,"metadataSources").length>0;onTriggered:workspace.invoke("audio_identify_name",{})}
        OndaMenuItem {visible:page.mode==="metadata";text:bridge.translate("Identificar pelo áudio");enabled:workspace.optionValue(workspace.optionsRevision,"metadataSources").length===1;onTriggered:workspace.invoke("audio_identify",{})}
        OndaMenuItem {visible:page.mode==="metadata";text:bridge.translate("Copiar tags");enabled:workspace.optionValue(workspace.optionsRevision,"metadataSources").length>0;onTriggered:workspace.invoke("metadata_copy",{})}
        OndaMenuItem {visible:page.mode==="metadata";text:bridge.translate("Colar tags");enabled:workspace.metadataClipboardAvailable && workspace.optionValue(workspace.optionsRevision,"metadataSources").length>0;onTriggered:workspace.invoke("metadata_paste",{})}
        OndaMenuItem {visible:page.mode==="metadata";text:bridge.translate("Salvar");enabled:workspace.optionValue(workspace.optionsRevision,"metadataSources").length>0;onTriggered:workspace.invoke("audio_edit",{})}
        OndaMenuItem {visible:page.mode==="metadata";text:bridge.translate("Desfazer última edição")+" · Ctrl+Alt+Z";enabled:!!workspace.optionValue(workspace.optionsRevision,"metadataUndoAvailable");onTriggered:workspace.invoke("metadata_undo",{})}
    }
    TapHandler {enabled:(page.mode!=="metadata" || page.metadataTab===0) && (page.mode!=="effects" || !(workspace.optionValue(workspace.optionsRevision,"effectsResults") || []).length);acceptedButtons:Qt.RightButton;onTapped:toolActions.popup()}

    ColumnLayout { width: page.availableWidth; spacing: Math.round(18*bridge.spacing)
        RowLayout {
            visible: page.mode === "metadata"
            ActionButton {
                objectName: "metadataEditorTab"
                text: bridge.translate("Editor")
                primary: page.metadataTab === 0
                onClicked: page.metadataTab = 0
            }
            ActionButton {
                objectName: "metadataBatchTab"
                text: bridge.translate("Edição em lote")
                primary: page.metadataTab === 1
                onClicked: {
                    page.metadataBatchOpened = true;
                    page.metadataTab = 1;
                }
            }
        }
        Card { visible: page.mode !== "effects" && (page.mode !== "metadata" || page.metadataTab === 0); Layout.fillWidth: true; implicitHeight: sourceBody.implicitHeight+36
            ColumnLayout { id: sourceBody; anchors.fill: parent; anchors.margins: 18; spacing: Math.round(12*bridge.spacing)
                GridLayout { Layout.fillWidth: true; columns: page.mode==="images" && page.availableWidth<800 ? 2 : 3; columnSpacing: Math.round(10*bridge.spacing); rowSpacing: 8
                    ActionButton { Layout.row: page.mode==="images" && page.availableWidth<800 ? 1 : 0; Layout.column: 0; Layout.fillWidth: page.mode==="images" && page.availableWidth<800; objectName: "toolChooseFile"; primary: true; text: bridge.translate("Escolher arquivo"); onClicked: workspace.invoke("pick",{kind: page.mode === "effects" ? "effects" : page.mode === "images" ? "image" : page.mode}) }
                    OndaTextField { Layout.row: 0; Layout.column: page.availableWidth<800 ? 0 : 1; Layout.columnSpan: page.availableWidth<800 ? 2 : 1; Layout.preferredWidth: page.availableWidth; objectName:"imageLinkInput"; visible:page.mode==="images"; Layout.fillWidth:true; Layout.minimumWidth:100; placeholderText:bridge.translate("Link da imagem ou publicação");text:workspace.optionValue(workspace.optionsRevision,"imageUrl");onTextEdited:workspace.setOption("imageUrl",text) }
                    ActionButton { Layout.row: page.availableWidth<800 ? 1 : 0; Layout.column: page.availableWidth<800 ? 1 : 2; Layout.fillWidth: page.availableWidth<800; visible:page.mode==="images";text:bridge.translate("Colar imagem ou link");onClicked:workspace.invoke("image_paste",{}) }
                    Label { visible:page.mode==="metadata"; Layout.fillWidth: true; wrapMode: Text.Wrap; color: bridge.palette.muted; text: workspace.optionValue(workspace.optionsRevision,"metadataSources").join(" · ") }
                    Label {
                        visible: page.mode === "converter" && page.converterSources.length > 0
                        Layout.fillWidth: true
                        color: bridge.palette.muted
                        text: page.converterSources.length + " " + bridge.translate(page.converterSources.length === 1 ? "arquivo selecionado" : "arquivos selecionados")
                    }
                }
                OndaListView {
                    id: converterFiles
                    objectName: "converterSelectedFiles"
                    visible: page.mode === "converter" && count > 0
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(count, 4) * rowHeight + Math.max(0, Math.min(count, 4) - 1) * spacing
                    readonly property real rowHeight: Math.round(48 * bridge.fontScale)
                    model: page.mode === "converter" ? page.converterSources : []
                    spacing: 4
                    clip: true
                    delegate: Card {
                        id: converterFile
                        required property string modelData
                        required property int index
                        readonly property string normalizedPath: modelData.replace(/\\/g, "/")
                        readonly property int separator: normalizedPath.lastIndexOf("/")
                        width: converterFiles.contentAreaWidth
                        height: converterFiles.rowHeight
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            LineIcon { glyph: "converter"; ink: bridge.palette.muted }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 1
                                Label {
                                    Layout.fillWidth: true
                                    color: bridge.palette.text
                                    font.bold: true
                                    elide: Text.ElideRight
                                    textFormat: Text.PlainText
                                    text: converterFile.normalizedPath.slice(converterFile.separator + 1)
                                }
                                Label {
                                    Layout.fillWidth: true
                                    color: bridge.palette.muted
                                    elide: Text.ElideMiddle
                                    textFormat: Text.PlainText
                                    text: converterFile.normalizedPath.slice(0, converterFile.separator + 1)
                                }
                            }
                            QueueIconButton {
                                objectName: "removeConverterFile"
                                glyph: "close"
                                text: bridge.translate("Remover") + " " + converterFile.normalizedPath.slice(converterFile.separator + 1)
                                onClicked: workspace.invoke("converter_remove_source", {
                                    index: converterFile.index,
                                    source: converterFile.modelData
                                })
                            }
                        }
                    }
                }
                Label {visible:page.mode==="images" && !!workspace.optionValue(workspace.optionsRevision,"imageSource");Layout.fillWidth:true;elide:Text.ElideMiddle;text:workspace.optionValue(workspace.optionsRevision,"imageSource");color:bridge.palette.muted}
                Label { text: bridge.translate(page.mode === "converter" ? "Selecione um ou vários arquivos para converter em lote." : page.mode === "metadata" ? "Edite os metadados e a capa do áudio." : page.mode === "images" ? "Converta imagens ou baixe fotos por link." : "Ajuste os efeitos e exporte a música inteira."); color: bridge.palette.muted; Layout.fillWidth: true; wrapMode: Text.Wrap }
            }
        }
        Loader {
            active: page.mode === "effects"
            visible: active
            Layout.fillWidth: true
            sourceComponent: ColumnLayout {
                spacing: 16
                RowLayout { Layout.fillWidth: true; spacing: Math.round(10*bridge.spacing)
                    ActionButton { primary: true; text: bridge.translate("Abrir arquivo"); enabled: !page.effectsSearching; onClicked: workspace.invoke("pick",{kind:"effects"}) }
                    OndaTextField {
                        id: effectsQuery; Layout.fillWidth: true; implicitHeight: 44; placeholderText: bridge.translate("Música, artista ou link de música, álbum ou playlist"); selectByMouse: true
                        color: bridge.palette.text; placeholderTextColor: bridge.palette.muted; font.pixelSize: Math.round(14*bridge.fontScale)
                        background: Rectangle { radius: 8; color: bridge.palette.surface; border.color: effectsQuery.activeFocus ? bridge.palette.accent : bridge.palette.line; border.width: effectsQuery.activeFocus ? 2 : 1 }
                        text: workspace.optionValue(workspace.optionsRevision,"effectsQuery") || ""; onTextEdited: workspace.setOption("effectsQuery",text)
                        onAccepted: if(!page.effectsSearching && text.trim().length)workspace.invoke("effects_search",{})
                    }
                    TaskButton { objectName: "effectsSearchButton"; idleText: bridge.translate("Pesquisar"); primary: true; operation: "effects_search"; taskNames: ["effects_search","effects_load","effects_queue_info","effects_collection"] }
                }
                Flow { Layout.fillWidth: true; spacing: 8
                    ActionButton {text: bridge.translate("Próxima"); enabled: workspace.optionValue(workspace.optionsRevision,"effectsQueue").length>0 && (workspace.optionValue(workspace.optionsRevision,"effectsRepeat")==="Todas" || workspace.optionValue(workspace.optionsRevision,"effectsQueueIndex")+1<workspace.optionValue(workspace.optionsRevision,"effectsQueue").length); onClicked: workspace.invoke("effects_next",{})}
                    ChoiceBox {model:["Desativada","Todas","Uma"];currentIndex:model.indexOf(workspace.optionValue(workspace.optionsRevision,"effectsRepeat"));onActivated:workspace.setOption("effectsRepeat",currentText);Accessible.name:bridge.translate("Repetição")}
                    OndaSwitch {text: bridge.translate("Transição gradual"); checked: workspace.preferences.jukebox_gradual_transition; onToggled: workspace.setSetting("jukebox_gradual_transition",checked)}
                }
                Card {
                    Layout.fillWidth: true; visible: (workspace.optionValue(workspace.optionsRevision,"effectsResults") || []).length>0
                    implicitHeight: Math.min(282,effectsResultsList.contentHeight+58); clip: true
                    Behavior on implicitHeight { NumberAnimation { duration: bridge.animations ? 160 : 0; easing.type: Easing.OutCubic } }
                    RowLayout { anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 8
                        Label { Layout.fillWidth: true; text: bridge.translate("Resultados"); color: bridge.palette.text }
                        PlaybackButton { glyph: "close"; Accessible.name: bridge.translate("Fechar pesquisa"); onClicked: workspace.setOption("effectsResults",[]) }
                    }
                    OndaListView {
                        id: effectsResultsList; anchors.fill: parent; anchors.margins: 6; anchors.topMargin: 56; clip: true
                        model: workspace.optionValue(workspace.optionsRevision,"effectsResults") || [];
                        delegate: ItemDelegate {
                            required property var modelData; required property int index
                            Component.onCompleted: workspace.invoke("request_card_details",{model:"effectsResults",source:modelData.source_url || ""})
                            ListView.onReused: workspace.invoke("request_card_details",{model:"effectsResults",source:modelData.source_url || ""})
                            OndaMenu {id:resultActions
                                OndaMenuItem {text:bridge.translate("Reproduzir");onTriggered:workspace.invoke("effects_load",{index:index})}
                                OndaMenuItem {text:bridge.translate("Adicionar à fila");onTriggered:workspace.invoke("effects_enqueue_result",{index:index})}
                                OndaMenuItem {text:bridge.translate("Ver no catálogo");onTriggered:workspace.invoke("open_url",{url:modelData.source_url})}
                                OndaMenuItem {text:bridge.translate("Copiar link");onTriggered:workspace.invoke("copy_link",{url:modelData.source_url})}
                            }
                            TapHandler {acceptedButtons:Qt.RightButton;onTapped:resultActions.popup()}

                            width: effectsResultsList.contentAreaWidth; height: modelData.release_date ? 108 : 84
                            contentItem: RowLayout {
                                Rectangle { Layout.preferredWidth: 64; Layout.preferredHeight: 64; radius: 6; color: bridge.palette.input
                                    RoundedArtwork { id: effectResultCover; anchors.fill: parent; source: modelData.cover_url || ""; fillMode: Image.PreserveAspectFit; sourceSize.width: 128; sourceSize.height: 128; asynchronous: true }
                                    Label { anchors.centerIn: parent; visible: effectResultCover.status !== Image.Ready; text: "♪"; color: bridge.palette.muted }
                                }
                                ColumnLayout { Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                                    Label { Layout.fillWidth: true; text: modelData.title; color: bridge.palette.text; elide: Text.ElideRight }
                                    Label { Layout.fillWidth: true; text: (modelData.artists || []).join(", "); color: bridge.palette.muted; elide: Text.ElideRight }
                                    Label { Layout.fillWidth: true; text: workspace.albumReleaseText(modelData); color: bridge.palette.muted; elide: Text.ElideRight }
                                }
                                ActionButton { text: bridge.translate("Adicionar à fila"); enabled: workspace.activityValue(workspace.statusRevision,"busy").indexOf("effects_load")<0; onClicked: {workspace.invoke("effects_enqueue_result",{index:index})} }
                            }
                            enabled: workspace.activityValue(workspace.statusRevision,"busy").indexOf("effects_load")<0
                            onClicked: workspace.invoke("effects_load",{index:index})
                        }
                    }
                }
                OndaProgressBar { objectName: "effectsSearchProgress"; Layout.fillWidth: true; visible: page.effectsSearching; from: 0; to: 100; indeterminate: true }
            }
        }
        Loader {
            active: page.mode === "converter"
            visible: active
            Layout.fillWidth: true
            sourceComponent: ColumnLayout {
                spacing: Math.round(16*bridge.spacing)
                GridLayout { Layout.fillWidth: true; columns: page.availableWidth > 800 ? 3 : 2; columnSpacing: 16; rowSpacing: 16
                    OptionField { Layout.fillWidth: true; field: ({key:"converterFormat",label:"Formato",kind:"select",choices:page.audioOnly ? ["MP3","M4A","AAC"] : ["MP4","MKV","MOV","MP3","M4A","AAC"]}) }
                    OptionField { visible: !page.audioOnly && ["MP4","MKV","MOV"].indexOf(workspace.optionValue(workspace.optionsRevision,"converterFormat")) >= 0; Layout.fillWidth: true; field: ({key:"video_quality",label:"Qualidade",kind:"select",choices:["Equilibrada","Alta qualidade","Arquivo menor"]}) }
                    OptionField { visible: !page.audioOnly && ["MP4","MKV","MOV"].indexOf(workspace.optionValue(workspace.optionsRevision,"converterFormat")) >= 0; Layout.fillWidth: true; field: ({key:"video_resolution",label:"Resolução máxima",kind:"select",choices:["Original","1080p","720p","480p"]}) }
                    OptionField { visible: !page.audioOnly && ["MP4","MKV","MOV"].indexOf(workspace.optionValue(workspace.optionsRevision,"converterFormat")) >= 0; Layout.fillWidth: true; field: ({key:"video_bitrate",label:"Bitrate de vídeo",kind:"select",choices:["Automático","1000k","2500k","5000k","8000k","12000k","20000k"]}) }
                    OptionField { Layout.fillWidth: true; field: ({key:"audio_bitrate",label:"Bitrate de áudio",kind:"select",choices:["96k","128k","192k","256k","320k"]}) }
                    OptionField { visible: !page.audioOnly && ["MP4","MKV","MOV"].indexOf(workspace.optionValue(workspace.optionsRevision,"converterFormat")) >= 0; Layout.fillWidth: true; field: ({key:"video_fps",label:"FPS",kind:"select",choices:["Original","24","25","30","50","60"]}) }
                    OptionField { visible: !page.audioOnly; Layout.fillWidth: true; field: ({key:"video_audio",label:"Áudio",kind:"select",choices:["Manter áudio","Sem áudio"]}) }
                }
                OndaSwitch { text: bridge.translate("Remover silêncio no início e no fim ao converter"); checked: workspace.optionValue(workspace.optionsRevision,"trimSilence"); onToggled: workspace.setOption("trimSilence",checked) }
                Label { Layout.fillWidth: true; wrapMode: Text.Wrap; color: bridge.palette.muted; text: bridge.translate("Detecta trechos abaixo de −45 dB por pelo menos 0,3 segundo. O corte é opcional, preserva as pausas internas e mantém o arquivo original.") }
                RowLayout {
                    TaskButton { objectName: "detectConverterSilence"; idleText: bridge.translate("Detectar silêncio"); operation: "detect_silence"; enabled: taskRunning || page.converterSources.length > 0 }
                    TaskButton { objectName: "convertButton"; primary: true; idleText: bridge.translate(page.converterSources.length > 1 ? "Converter em lote" : "Converter"); enabled: taskRunning || page.converterSources.length > 0; operation: "convert"; taskNames: ["convert"] }
                }
                Repeater { model: workspace.optionValue(workspace.optionsRevision,"silenceResults") || []
                    Label { required property var modelData; Layout.fillWidth: true; wrapMode: Text.Wrap; color: modelData.error ? bridge.palette.error : bridge.palette.muted
                        text: modelData.source.split(/[\\/]/).pop()+": "+((modelData.error ? bridge.translateError(modelData.error) : "") || (modelData.silent ? bridge.translate("Arquivo inteiramente silencioso; recorte automático indisponível.") : bridge.translate("Silêncio inicial")+": "+modelData.leading.toFixed(2)+" s · "+bridge.translate("Silêncio final")+": "+modelData.trailing.toFixed(2)+" s"))
                    }
                }
            }
        }
        Loader {
            active: page.mode === "effects"
            visible: active
            Layout.fillWidth: true
            sourceComponent: ColumnLayout {
                spacing: Math.round(18*bridge.spacing)
                Card {
                    visible: !!workspace.optionValue(workspace.optionsRevision,"effectsSource")
                    Layout.fillWidth: true; implicitHeight: 166
                    RowLayout {
                        anchors.fill: parent; anchors.margins: 10; spacing: 16
                        Rectangle {
                            Layout.preferredWidth: 146; Layout.preferredHeight: 146; radius: 8; color: bridge.palette.input
                            RoundedArtwork { id: effectsArtwork; objectName: "effectsArtwork"; anchors.fill: parent; source: workspace.optionValue(workspace.optionsRevision,"effectsCover") || ""; sourceSize.width: 292; sourceSize.height: 292; fillMode: Image.PreserveAspectFit }
                            Label { anchors.centerIn: parent; visible: !workspace.optionValue(workspace.optionsRevision,"effectsCover"); text: "♪"; color: bridge.palette.muted; font.pixelSize: 40 }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 7
                            Label { Layout.fillWidth: true; text: (workspace.optionValue(workspace.optionsRevision,"effectsRecord") || {}).title || ""; color: bridge.palette.text; font.pixelSize: Math.round(19*bridge.fontScale); font.weight: Font.DemiBold; elide: Text.ElideRight }
                            Label { Layout.fillWidth: true; visible: !!text; text: ((workspace.optionValue(workspace.optionsRevision,"effectsRecord") || {}).artists || []).join(", "); color: bridge.palette.muted; elide: Text.ElideRight }
                            Label { Layout.fillWidth: true; visible: !!text; text: (workspace.optionValue(workspace.optionsRevision,"effectsRecord") || {}).album || ""; color: bridge.palette.muted; elide: Text.ElideRight }
                            Label { visible: workspace.optionValue(workspace.optionsRevision,"duration") > 0; text: workspace.clock(Math.floor(workspace.optionValue(workspace.optionsRevision,"duration"))); color: bridge.palette.muted }
                        }
                    }
                }

                RowLayout { Layout.fillWidth: true; spacing: Math.round(10*bridge.spacing)
                    Label { text: bridge.translate("Preset"); color: bridge.palette.text }
                    ChoiceBox { id: effectsPreset; objectName: "effectsPreset"; Layout.preferredWidth: Math.round(240*bridge.fontScale); Layout.maximumWidth: Math.max(80,page.availableWidth-80); model: ["Original","Slowed leve","Slowed intenso","Sped Up leve","Sped Up intenso","Sped Up + Reverb","Só Reverb","Clássico","Atmosférico"]
                        delegate: ItemDelegate {
                            id: presetOption
                            width: effectsPreset.width
                            text: bridge.translate(modelData)
                            highlighted: effectsPreset.highlightedIndex === index
                            readonly property bool selected: effectsPreset.currentIndex === index
                            contentItem: Label { text: presetOption.text; font: presetOption.font; color: presetOption.highlighted || presetOption.selected ? bridge.palette.accent_text : bridge.palette.text; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { color: presetOption.highlighted || presetOption.selected ? bridge.palette.accent : bridge.palette.surface }
                        }
                        onActivated: { var values=[[100,0],[90,0],[75,0],[115,0],[130,0],[120,25],[100,30],[85,25],[75,50]]; workspace.setOption("speed",values[index][0]); workspace.setOption("reverb",values[index][1]) }
                    }
                }
                Label { text: bridge.translate("Velocidade")+" · "+Math.round(legacySpeedSlider.value)+"%"; color: bridge.palette.text }
                OndaSlider { id:legacySpeedSlider; Layout.fillWidth: true; from: 50; to: 150; value: workspace.optionValue(workspace.optionsRevision,"speed"); onMoved: if(!pressed)workspace.setOption("speed",value); onPressedChanged: if(!pressed)workspace.setOption("speed",value) }
                Label { text: bridge.translate("Reverb")+" · "+Math.round(legacyReverbSlider.value)+"%"; color: bridge.palette.text }
                OndaSlider { id:legacyReverbSlider; Layout.fillWidth: true; value: workspace.optionValue(workspace.optionsRevision,"reverb"); onMoved: if(!pressed)workspace.setOption("reverb",value); onPressedChanged: if(!pressed)workspace.setOption("reverb",value) }
                OndaSwitch { text: bridge.translate("Manter tom (pitch) ao alterar a velocidade"); checked: workspace.optionValue(workspace.optionsRevision,"keep_pitch"); onToggled: workspace.setOption("keep_pitch",checked) }
                AnimatedLyric { visible: workspace.preferences.synced_lyrics; text: effectsLyricFrame.text || ""; lineKey: String(effectsLyricFrame.active); textFormat: Text.RichText; Layout.fillWidth: true }
                Label { visible: !!workspace.optionValue(workspace.optionsRevision,"effectLyricsName"); text: workspace.optionValue(workspace.optionsRevision,"effectLyricsName") || ""; color: bridge.palette.muted; Layout.fillWidth: true; elide: Text.ElideMiddle }
                Card { Layout.fillWidth: true; implicitHeight: exportRow.implicitHeight+32
                    RowLayout { id: exportRow; anchors.fill: parent; anchors.margins: 16; spacing: 12
                        Label { text: bridge.translate("Exportar música"); color: bridge.palette.text; Layout.fillWidth: true }
                        ChoiceBox { model: ["MP3","M4A","FLAC","WAV"]; onActivated: workspace.setOption("effectFormat",currentText) }
                        TaskButton { primary: true; idleText: bridge.translate("Exportar música"); enabled: taskRunning || !!workspace.optionValue(workspace.optionsRevision,"effectsSource"); operation: "effects_export"; taskNames: ["effects_export"] }
                    }
                }
            }
        }
        Loader {
            active: page.mode === "images"
            visible: active
            Layout.fillWidth: true
            sourceComponent: GridLayout {
                id: imagePanels
                readonly property bool twoColumns: width >= Math.round(860 * bridge.fontScale)
                columns: twoColumns ? 2 : 1
                columnSpacing: Math.round(16 * bridge.spacing)
                rowSpacing: Math.round(14 * bridge.spacing)

                Card {
                    objectName: "imagePreviewPanel"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: imagePanels.twoColumns ? 560 : 1
                    Layout.alignment: Qt.AlignTop
                    implicitHeight: previewContents.implicitHeight + 24

                    ColumnLayout {
                        id: previewContents
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 8
                        EmptyState { Layout.fillWidth: true; Layout.preferredHeight: 220; visible: !workspace.optionValue(workspace.optionsRevision,"imagePreview") && (!workspace.optionValue(workspace.optionsRevision,"imageGalleryEmbedded") || !page.inlineImages.length); heading: bridge.translate((workspace.activityValue(workspace.statusRevision,"busy").indexOf("image_preview")>=0 || workspace.activityValue(workspace.statusRevision,"busy").indexOf("image_gallery_manifest")>=0 || workspace.activityValue(workspace.statusRevision,"busy").indexOf("image_gallery_thumbnail")>=0) ? "Carregando imagem…" : "Sua imagem aparecerá aqui"); description: bridge.translate("Escolha um arquivo ou cole um link. A prévia será atualizada automaticamente.") }
                        Image { objectName:"inlineImagePreview"; visible: !!workspace.optionValue(workspace.optionsRevision,"imagePreview") || (workspace.optionValue(workspace.optionsRevision,"imageGalleryEmbedded") && page.inlineImages.length>0); source: page.showOriginalImage ? workspace.optionValue(workspace.optionsRevision,"imageOriginalPreview") : workspace.optionValue(workspace.optionsRevision,"imagePreview"); Layout.fillWidth: true; Layout.preferredHeight: imagePanels.twoColumns ? Math.max(360, Math.min(600, page.availableHeight - 140)) : 360; fillMode: Image.PreserveAspectFit; horizontalAlignment:Image.AlignHCenter;verticalAlignment:Image.AlignVCenter;asynchronous: true; cache: false
                            focus: false
                            BusyIndicator {anchors.centerIn:parent;running:workspace.optionValue(workspace.optionsRevision,"imageGalleryEmbedded") && !workspace.optionValue(workspace.optionsRevision,"imagePreview") && !page.inlineImage.error;visible:running}
                            Keys.onLeftPressed:page.navigateImage(-1)
                            Keys.onRightPressed:page.navigateImage(1)
                            MouseArea {
                                anchors.fill:parent;property real startX:0;property real startY:0
                                onPressed:function(mouse){parent.forceActiveFocus();startX=mouse.x;startY=mouse.y}
                                onReleased:function(mouse){var dx=mouse.x-startX,dy=mouse.y-startY;if(Math.abs(dx)>=48 && Math.abs(dx)>Math.abs(dy))page.navigateImage(dx<0 ? 1 : -1)}
                            }
                        }
                        Label {visible:!!page.inlineImage.error;Layout.fillWidth:true;wrapMode:Text.Wrap;color:bridge.palette.error;text:page.inlineImage.error ? bridge.translateError(page.inlineImage.error) : ""}
                        ActionButton {visible:!!page.inlineImage.error;text:bridge.translate("Tentar novamente");onClicked:workspace.invoke("image_gallery_retry",{})}
                        RowLayout {visible:page.inlineImages.length>1;Layout.alignment:Qt.AlignHCenter;spacing:12
                            ActionButton {text:"‹";Accessible.name:bridge.translate("Anterior");enabled:page.inlineImageIndex>0;onClicked:page.navigateImage(-1)}
                            Label {text:(page.inlineImageIndex+1)+" / "+page.inlineImages.length;color:bridge.palette.muted}
                            ActionButton {text:"›";Accessible.name:bridge.translate("Próxima");enabled:page.inlineImageIndex+1<page.inlineImages.length;onClicked:page.navigateImage(1)}
                        }
                        ActionButton {text:bridge.translate(page.showOriginalImage ? "Mostrar resultado" : "Mostrar original");enabled:!!workspace.optionValue(workspace.optionsRevision,"imageOriginalPreview");onClicked:page.showOriginalImage=!page.showOriginalImage}
                        Label {
                            objectName: "imageInformation"
                            readonly property var original: (workspace.optionValue(workspace.optionsRevision,"imageInfo") || {}).source || ({})
                            readonly property var output: (workspace.optionValue(workspace.optionsRevision,"imageInfo") || {}).output || ({})
                            function summary(info) { return info.width+" × "+info.height+" px · "+info.format }
                            visible: !!original.width || !!output.width
                            Layout.fillWidth: true; wrapMode: Text.Wrap; color: bridge.palette.muted
                            text: (original.width ? bridge.translate("Original")+": "+summary(original) : "")+(output.width ? "\n"+bridge.translate("Resultado")+": "+summary(output) : "")
                        }
                    }
                }
                Card {
                    objectName: "imageOptionsPanel"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    Layout.preferredWidth: imagePanels.twoColumns ? 440 : 1
                    Layout.alignment: Qt.AlignTop
                    implicitHeight: optionContents.implicitHeight + 24

                    ColumnLayout {
                        id: optionContents
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: Math.round(14 * bridge.spacing)
                        GridLayout {
                            Layout.fillWidth: true
                            columns: imagePanels.twoColumns ? 1 : 2
                            columnSpacing: Math.round(10 * bridge.spacing)
                            rowSpacing: 8
                            OptionField { Layout.fillWidth: true; settings: true; field: ({key:"image_format",label:"Formato",kind:"select",choices:["Original","JPG","PNG","WebP","SVG"]}) }
                            OptionField { Layout.fillWidth: true; settings: true; field: ({key:"image_size",label:"Tamanho máximo",kind:"select",choices:["Original","Até 1920 × 1080","Até 1280 × 720","Até 1080 × 1080","Personalizado"]}) }
                            OptionField { Layout.fillWidth: true; visible: workspace.preferences.image_size === "Personalizado"; settings: true; field: ({key:"image_width",label:"Largura",kind:"text"}) }
                            OptionField { Layout.fillWidth: true; visible: workspace.preferences.image_size === "Personalizado"; settings: true; field: ({key:"image_height",label:"Altura",kind:"text"}) }
                        }
                        Flow {
                            objectName:"imageGeometryControls"
                            Layout.fillWidth:true;spacing:Math.round(16*bridge.spacing)
                            OndaSwitch { text:bridge.translate("Manter proporção");checked:workspace.preferences.image_keep_ratio;onToggled:workspace.setSetting("image_keep_ratio",checked) }
                            RowLayout {spacing:10
                                Label {text:bridge.translate("Recorte central");color:bridge.palette.muted}
                                ChoiceBox {model:["Original","1:1","4:3","16:9","9:16"];currentIndex:model.indexOf(workspace.preferences.image_crop || "Original");onActivated:workspace.setSetting("image_crop",currentText)}
                            }
                            ActionButton {text:bridge.translate("Girar 90°");onClicked:workspace.setSetting("image_rotation",((workspace.preferences.image_rotation || 0)+90)%360)}
                        }
                        Flow {
                            objectName:"imageBackgroundControls"
                            Layout.fillWidth:true;spacing:Math.round(16*bridge.spacing)
                            OndaSwitch {objectName:"imageRemoveBackground";text:bridge.translate("Remover fundo");checked:!!workspace.preferences.image_remove_background;onToggled:workspace.setSetting("image_remove_background",checked)}
                            RowLayout {spacing:10
                                Label {text:bridge.translate("Fundo");color:bridge.palette.muted}
                                ChoiceBox {property var keys:["transparent","color","image"];model:[bridge.translate("Transparente"),bridge.translate("Cor sólida"),bridge.translate("Outra imagem")];currentIndex:keys.indexOf(workspace.preferences.image_background || "transparent");onActivated:workspace.setSetting("image_background",keys[index])}
                            }
                            ActionButton {
                                objectName:"imageBackgroundColorButton"
                                visible:workspace.preferences.image_background==="color"
                                text:bridge.translate("Cor do fundo")
                                implicitWidth:imageColorContent.implicitWidth+32
                                leftPadding:16;rightPadding:16
                                contentItem:RowLayout {
                                    id:imageColorContent
                                    spacing:8
                                    Rectangle {implicitWidth:22;implicitHeight:22;radius:4;color:workspace.preferences.image_background_color || "#FFFFFF";border.color:bridge.palette.line}
                                    Label {text:bridge.translate("Cor do fundo");color:bridge.palette.text;font.pixelSize:Math.round(14*bridge.fontScale);font.weight:Font.Medium}
                                }
                                onClicked:imageBackgroundColorPicker.open()
                            }
                            OndaTextField {visible:workspace.preferences.image_background==="color";width:130;text:workspace.preferences.image_background_color || "#ffffff";placeholderText:"#RRGGBB";onEditingFinished:workspace.setSetting("image_background_color",text)}
                            ActionButton {visible:workspace.preferences.image_background==="image";text:bridge.translate("Escolher fundo");onClicked:workspace.invoke("image_background_pick",{})}
                        }
                        Label {text:bridge.translate("Processamento local. No primeiro uso, baixa um recurso de aproximadamente 5 MB. A transparência é salva em PNG, WebP ou SVG.");color:bridge.palette.muted;Layout.fillWidth:true;wrapMode:Text.WordWrap}
                        TaskButton { Layout.fillWidth: imagePanels.twoColumns; primary: true; idleText: bridge.translate("Exportar / baixar"); operation: "image_export"; taskNames: ["image_export"] }
                    }
                }
            }
        }
        Loader {
            active: page.mode === "metadata" && page.metadataBatchOpened
            visible: active && page.metadataTab === 1
            Layout.fillWidth: true
            sourceComponent: MetadataBatchView {}
        }
        Loader {
            active: page.mode === "metadata"
            visible: active && page.metadataTab === 0
            Layout.fillWidth: true
            sourceComponent: ColumnLayout {
                spacing: Math.round(14*bridge.spacing)
                ColumnLayout {visible:workspace.optionValue(workspace.optionsRevision,"metadataSources").length>1;Layout.fillWidth:true;spacing:10
                    Label {text:bridge.translate("Ações em lote");color:bridge.palette.text;font.bold:true}
                    RowLayout {Layout.fillWidth:true
                        ChoiceBox {model:["Título","Artista","Álbum"];property var keys:["title","artists","album"];onActivated:workspace.setOption("batchTarget",keys[index])}
                        ChoiceBox {Layout.fillWidth:true;model:["Manter texto","Iniciais maiúsculas","MAIÚSCULAS","minúsculas"];property var keys:["none","title","upper","lower"];onActivated:workspace.setOption("batchCase",keys[index])}
                    }
                    RowLayout {Layout.fillWidth:true
                        OndaTextField {Layout.fillWidth:true;placeholderText:bridge.translate("Localizar texto");onTextEdited:workspace.setOption("batchFind",text)}
                        OndaTextField {Layout.fillWidth:true;placeholderText:bridge.translate("Substituir por");onTextEdited:workspace.setOption("batchReplace",text)}
                    }
                    RowLayout {OndaSwitch {text:bridge.translate("Numerar faixas");onToggled:workspace.setOption("batchNumber",checked)} OndaTextField {Layout.preferredWidth:90;text:"1";Accessible.name:bridge.translate("Número inicial");onTextEdited:workspace.setOption("batchStart",text)}}
                    Label {Layout.fillWidth:true;wrapMode:Text.Wrap;text:bridge.translate("A numeração segue a ordem dos arquivos selecionados. Confira cada faixa na prévia.");color:bridge.palette.muted;font.pixelSize:12}
                }
                RowLayout { Layout.fillWidth: true; spacing: 12
                TaskButton {
                    idleText: bridge.translate("Identificar pelo nome")
                    enabled: taskRunning || workspace.optionValue(workspace.optionsRevision,"metadataSources").length>0
                    operation: "audio_identify_name"
                    taskNames: ["audio_name_search","audio_name_details"]
                }
                TaskButton {
                    idleText: bridge.translate("Identificar pelo áudio")
                    enabled: taskRunning || workspace.optionValue(workspace.optionsRevision, "metadataSources").length === 1
                    operation: "audio_identify"
                    taskNames: ["audio_identify"]
                }
                }
                GridLayout { columns: 2; Layout.fillWidth: true; columnSpacing: 16; rowSpacing: 14
                    Repeater { model: [{key:"title",label:"Título"},{key:"artists",label:"Artista"},{key:"album",label:"Álbum"},{key:"genre",label:"Gênero"},{key:"release_date",label:"Data de lançamento"},{key:"track_number",label:"Número da faixa"},{key:"disc_number",label:"Disco"},{key:"isrc",label:"ISRC"},{key:"album_artist",label:"Artista do álbum"},{key:"composer",label:"Compositor"}]
                        ColumnLayout { required property var modelData; Layout.fillWidth: true
                            RowLayout {
                                CheckBox { visible: workspace.optionValue(workspace.optionsRevision,"metadataSources").length > 1; checked: workspace.optionValue(workspace.optionsRevision,"metadataFields")[modelData.key] || false; onToggled: { var values=workspace.optionValue(workspace.optionsRevision,"metadataFields");values[modelData.key]=checked;workspace.setOption("metadataFields",values) } }
                                Label { text: bridge.translate(modelData.label); color: bridge.palette.muted }
                            }
                            OndaTextField { objectName: "metadataField_"+modelData.key; Layout.fillWidth: true; text: workspace.optionValue(workspace.optionsRevision,"metadata")[modelData.key] && typeof workspace.optionValue(workspace.optionsRevision,"metadata")[modelData.key].join === "function" ? workspace.optionValue(workspace.optionsRevision,"metadata")[modelData.key].join(", ") : workspace.optionValue(workspace.optionsRevision,"metadata")[modelData.key] || ""; onEditingFinished: { var record=workspace.optionValue(workspace.optionsRevision,"metadata"); record[modelData.key]=text;workspace.setOption("metadata",record) } }
                        }
                    }
                }
                RowLayout { Layout.fillWidth: true; spacing: 22; Layout.alignment: Qt.AlignTop
                    ColumnLayout { id: metadataControls; Layout.minimumWidth: 0; Layout.maximumWidth: Layout.preferredWidth; Layout.preferredWidth: Math.min(520,page.availableWidth-(workspace.optionValue(workspace.optionsRevision,"metadataCover") ? Math.min(220,page.availableWidth*0.33)+22 : 0)); Layout.alignment: Qt.AlignTop; spacing: 14
                Flow { Layout.fillWidth: true; spacing: Math.round(10*bridge.spacing)
                    ActionButton { text: bridge.translate("Escolher capa"); onClicked: workspace.invoke("pick",{kind:"cover_path"}) }
                    ActionButton { text: bridge.translate("Ajustar capa"); enabled: !!workspace.optionValue(workspace.optionsRevision,"cover_path"); onClicked: workspace.invoke("crop_cover",{}) }
                    ActionButton { text: bridge.translate("Desfazer capa"); enabled: !!workspace.optionValue(workspace.optionsRevision,"cover_path"); onClicked: workspace.invoke("undo_cover",{}) }
                    Label { visible: !!workspace.optionValue(workspace.optionsRevision,"cover_path") || !!workspace.optionValue(workspace.optionsRevision,"lyrics_path"); width: Math.min(implicitWidth,metadataControls.width); wrapMode: Text.WrapAnywhere; text: [workspace.optionValue(workspace.optionsRevision,"cover_path"),workspace.optionValue(workspace.optionsRevision,"lyrics_path")].filter(function(value) { return !!value }).map(function(value) { return value.startsWith("data:") ? "MusicBrainz" : value }).join(" · "); color: bridge.palette.muted }
                }
                Flow { Layout.fillWidth: true; spacing: Math.round(10*bridge.spacing)
                    ActionButton { text: bridge.translate(workspace.optionValue(workspace.optionsRevision,"previewActive") && workspace.optionValue(workspace.optionsRevision,"previewKind") === "metadata" && !workspace.optionValue(workspace.optionsRevision,"previewProcessed") ? "Parar prévia" : "Ouvir original"); enabled: workspace.optionValue(workspace.optionsRevision,"metadataSources").length > 0; onClicked: workspace.invoke("metadata_preview",{normalized:false}) }
                    TaskButton { idleText: bridge.translate(workspace.optionValue(workspace.optionsRevision,"previewActive") && workspace.optionValue(workspace.optionsRevision,"previewKind") === "metadata" && workspace.optionValue(workspace.optionsRevision,"previewProcessed") ? "Parar prévia" : "Ouvir normalizado"); enabled: taskRunning || workspace.optionValue(workspace.optionsRevision,"metadataSources").length > 0; operation: "metadata_preview"; parameters: ({normalized:true}); taskNames: ["normalize_preview"] }
                    ActionButton { text: bridge.translate("Parar"); onClicked: workspace.invoke("stop_preview",{}) }
                }
                OndaSwitch { text: bridge.translate("Normalizar volume"); checked: workspace.optionValue(workspace.optionsRevision,"normalize_volume"); onToggled: workspace.setOption("normalize_volume",checked) }
                OndaSwitch { text: bridge.translate("Substituir arquivo original"); checked: workspace.optionValue(workspace.optionsRevision,"overwrite_original"); onToggled: workspace.setOption("overwrite_original",checked) }
                TaskButton { primary: true; idleText: bridge.translate("Salvar alterações"); enabled: taskRunning || workspace.optionValue(workspace.optionsRevision,"metadataSources").length > 0; operation: "audio_edit"; taskNames: ["audio_edit"] }
                TaskButton {idleText:bridge.translate("Desfazer última edição")+" · Ctrl+Alt+Z";operation:"metadata_undo";enabled:taskRunning || !!workspace.optionValue(workspace.optionsRevision,"metadataUndoAvailable")}
                    }
                    RoundedArtwork { objectName: "metadataArtwork"; visible: !!workspace.optionValue(workspace.optionsRevision,"metadataCover"); source: workspace.optionValue(workspace.optionsRevision,"metadataCover") || ""; Layout.preferredWidth: Math.min(220,page.availableWidth*0.33); Layout.preferredHeight: Layout.preferredWidth; Layout.alignment: Qt.AlignTop; fillMode: Image.PreserveAspectFit }
                    Item { Layout.fillWidth: true }
                }
            }
        }
        Item { Layout.preferredHeight: 20 }
    }
}
