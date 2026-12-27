"""Native Qt controller; shared media engines execute off the UI thread."""

import json, os, queue, subprocess, sys, threading, time, uuid
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QGuiApplication, QShortcut, QKeySequence
from qt_models_ui import RowsModel
from preferences import PreferenceStore
from library import LibraryStore
from error_localization import error_text
from i18n import tr
from app_version import VERSION

ROOT = Path(__file__).resolve().parent
PAGES = {
    'catalog': 'Pesquisar músicas',
    'downloads': 'Links',
    'queue': 'Downloads',
    'images': 'Imagens',
    'converter': 'Conversor',
    'folder_library': 'Biblioteca local',
    'playlists': 'Coleção',
    'history': 'Histórico',
    'effects': 'Reprodução',
    'metadata': 'Editar metadados',
    'jukebox': 'Reprodução',
}
TAB_GROUPS = [
    (
        'BIBLIOTECA',
        ('catalog', 'downloads', 'queue', 'playlists', 'history', 'effects'),
    ),
    ('FERRAMENTAS', ('images', 'converter', 'metadata')),
]
CHOICES = {
    'choose_flac',
    'choose_media',
    'choose_version',
    'choose_catalog',
    'choose_duplicate',
    'review_metadata',
}


class DesktopWorkspace(QObject):
    @Property(str, constant=True)
    def appVersion(self):
        return VERSION

    @Property(str, constant=True)
    def licensePath(self):
        return str(ROOT.parent / 'THIRD_PARTY_NOTICES.md')

    changed = Signal()
    optionsChanged = Signal()
    folderLibraryRowsChanged = Signal()
    metadataClipboardChanged = Signal()
    settingsChanged = Signal()
    discordPresenceChanged = Signal()
    navigationChanged = Signal()
    shortcutFieldsChanged = Signal()
    choiceChanged = Signal()
    statusChanged = Signal()
    lyricsRequested = Signal()
    comparisonRequested = Signal(int)
    cropRequested = Signal()
    settingsRequested = Signal()
    settingsCategoryRequested = Signal(str)
    shortcutsRequested = Signal()
    message = Signal(str, str)
    musicSelectionChanged = Signal()
    _event = Signal(str, object)

    def __init__(self, bridge, parent=None):
        super().__init__(parent)
        self.bridge = bridge
        self._status_revision = 0
        self._activity_snapshot = None
        self.statusChanged.connect(self._invalidate_activity)
        self._options_revision = 0
        self.optionsChanged.connect(self._advance_options_revision)
        bridge.messageRequested.connect(self.message.emit)
        self.window = None
        self.prepare_tools = False
        self.restart_requested = False
        self.closed = False
        schema = json.loads(
            (ROOT / 'settings_schema/desktop.json').read_text(encoding='utf-8')
        )
        self.defaults = schema['defaults']
        self.fields = schema['fields']
        from performance import thread_choices

        for field in self.fields:
            if field['key'] == 'conversion_threads':
                field['choices'] = list(thread_choices())
        self.fields = [
            field for field in self.fields if field['key'] != 'playback_tab_order'
        ]
        self.settings = dict(self.defaults, **bridge.preferences)
        if 'folder_library_filters' not in bridge.preferences:
            self.settings['folder_library_filters'] = bridge.store.load_display().get(
                'folder_library_filters', {}
            )
        self.settings['remember_settings'] = bridge.store.remember_enabled()
        self.settings['language'] = bridge.store.load_language()
        self._startup_language = self.settings['language']
        self.settings['folder'] = self.settings.get('folder') or str(
            Path.home() / 'Downloads/Onda'
        )
        self.store = bridge.store
        from session_cookies import migrate_windows_session

        try:
            instagram_cookie_file = migrate_windows_session(
                self.store.path.parent / 'instagram-browser'
            )
        except (OSError, ValueError):
            instagram_cookie_file = None
        self.settings['instagram_cookies'] = (
            str(instagram_cookie_file) if instagram_cookie_file else ''
        )
        self.library = LibraryStore(self.store.path.parent / 'library.sqlite3')
        self.account = None
        if self.store.path.with_name('spotify-account.dpapi').exists():
            self._init_spotify_account()
        from credentials import CredentialStore, CredentialError

        self.credentials = CredentialStore()
        try:
            identity, secret = self.credentials.load() or ('', '')
        except CredentialError:
            identity, secret = '', ''
        self.saved_credentials = (identity, secret)
        self.settings.update(
            spotify_client_id=os.environ.get(
                'SPOTIFY_CLIENT_ID',
                (
                    bridge.preferences.get('spotify_client_id', identity)
                    if self.settings['remember_settings']
                    else ''
                ),
            ),
            spotify_client_secret=os.environ.get(
                'SPOTIFY_CLIENT_SECRET',
                secret if self.settings['remember_settings'] else '',
            ),
        )
        self._page = 'catalog'
        self._status = tr('Pronto para começar')
        self._choice = {}
        self.choice_callbacks = {}
        self.pending_choices = []
        self.logs = []
        self.models = {
            key: RowsModel(self)
            for key in ('queue', 'links', 'catalog', 'playlists', 'history')
        }
        self._music_selections = {}
        self._music_anchors = {}
        self._music_selection_revision = 0
        for name, model in self.models.items():
            model.modelReset.connect(lambda name=name: self.clear_music_selection(name))
        from qt_collection_filter import CollectionFilterModel

        self.collection_filter = CollectionFilterModel(self.models['playlists'], self)
        from queue_undo import QueueUndo

        self.undo_history = QueueUndo()
        self.removed_history = None
        self.history_undo_timer = QTimer(self)
        self.history_undo_timer.setSingleShot(True)
        self.history_undo_timer.setInterval(8000)
        self.history_undo_timer.timeout.connect(self.expire_history_undo)
        self.jobs = []
        self.active = {}
        self.tasks = {}
        self.background_tasks = set()
        self.tool_progress = {}
        self.generations = {}
        self.callbacks = {}
        self.running = False
        self.closing = False
        self.paused_all = False
        self.schedule_blocked = False
        self.manual_queue = False
        self.clipboard_seen = set()
        self.syncing = False
        self.card_requests = {}
        self.card_timer = QTimer(self)
        self.card_timer.setSingleShot(True)
        self.card_timer.setInterval(120)
        self.card_timer.timeout.connect(self.flush_card_details)
        self.history_requests = {}
        self.history_requested = set()
        self.history_timer = QTimer(self)
        self.history_timer.setSingleShot(True)
        self.history_timer.setInterval(120)
        self.history_timer.timeout.connect(self.flush_history_details)
        self.memory_waiting = False
        self.queue_scope = None
        self.queue_attempted = set()
        self.restore_state = Qt.WindowState.WindowNoState
        self.lyrics = []
        self.last_preview_processed = True
        self.preview_kind = ''
        self.preview_source = ''
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(150)
        self.preview_timer.timeout.connect(self.play_effects_preview)
        self._batch_artwork_drafts = {}
        self._batch_artwork = None
        self.image_preview_timer = QTimer(self)
        self.image_preview_timer.setSingleShot(True)
        self.image_preview_timer.setInterval(400)
        self.image_preview_timer.timeout.connect(self.auto_image_preview)
        self.options = {
            'spotifyPlaylists': [],
            'spotifyPlaylistsNext': -1,
            'spotifyPlaylistsLoaded': False,
            'spotifyPlaylistsVisible': False,
            'effectsRepeat': 'Desativada',
            'effectsShuffle': False,
            'effectsStopMinutes': 0,
            'effectsStopRemaining': 0,
            'effectsTrackMinutes': 0,
            'effectsSwitchRemaining': 0,
            'effectsQueue': [],
            'effectsQueueIndex': -1,
            'effectsPaused': False,
            'effectsVolume': 80,
            'effectsQuery': '',
            'effectsResults': [],
            'effectsOnlineRecord': {},
            'previewActive': False,
            'previewKind': '',
            'previewSource': '',
            'previewProcessed': False,
            'metadataFields': {},
            'lyricText': '',
            'effectLyricsName': '',
            'query': '',
            'provider': self.settings.get('catalog_provider', 'Deezer'),
            'links': '',
            'linksNotice': '',
            'playlistUrl': '',
            'playlistTitle': '',
            'queueQuery': '',
            'queueState': 'Todos',
            'queueCompleted': False,
            'historyQuery': '',
            'historyKind': 'Todos',
            'silenceResults': [],
            'trimSilence': False,
            'converterSources': [],
            'converterFormat': 'MP4',
            'video_quality': 'Equilibrada',
            'video_resolution': 'Original',
            'video_bitrate': 'Automático',
            'audio_bitrate': '192k',
            'video_fps': 'Original',
            'video_audio': 'Manter áudio',
            'effectsSource': '',
            'effectsRecord': {},
            'effectsCover': '',
            'speed': 85,
            'reverb': 25,
            'keep_pitch': self.settings.get('effects_keep_pitch', False),
            'pitch_shift': 0,
            'effectFormat': 'MP3',
            'position': 0,
            'duration': 0,
            'imageInfo': {},
            'catalogSearched': False,
            'imageSource': '',
            'imageUrl': '',
            'imagePreview': '',
            'imageGalleryEmbedded': False,
            'metadataSources': [],
            'metadataBatchRows': [],
            'metadataBatchCover': '',
            'metadataBatchCoverPath': '',
            'metadataBatchArtwork': {},
            'metadataBatchArtworkChanges': [],
            'metadataBatchDirectory': '',
            'metadataBatchRename': {},
            'metadataBatchMatches': {},
            'metadataBatchPaste': False,
            'metadataBatchClipboardFields': {},
            'metadataBatchClipboardSources': [],
            'metadata': {},
            'cover_path': '',
            'lyrics_path': '',
            'normalize_volume': False,
            'overwrite_original': False,
            'comparison': {},
            'selectedCatalog': -1,
            'selectedPlaylist': -1,
            'filterArtist': '',
            'filterAlbum': '',
            'filterVersion': '',
        }
        from audio_tools import PreviewPlayer

        self.effects_tails = []
        self.player = PreviewPlayer()
        self.tray = None
        self.shell = None
        self._metadata_transfer = None
        self._metadata_transfer_cover = ''
        self._metadata_clipboard_available = False
        self._batch_cover_clipboard_available = False
        self.options['metadataUndoAvailable'] = __import__('metadata_undo').available()
        QGuiApplication.clipboard().dataChanged.connect(self.refresh_metadata_clipboard)
        self.refresh_metadata_clipboard()
        self.shortcuts = []
        self.shortcuts_suspended = False
        self.tasks_threads = []
        self._task_workers = {}
        bridge.playbackRequested.connect(self.pause_effects_for_jukebox)
        self.shutdown_timer = QTimer(self)
        self.shutdown_timer.setSingleShot(True)
        self.shutdown_timer.setInterval(60000)
        self.shutdown_timer.timeout.connect(self.perform_shutdown)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(400)
        self.save_timer.timeout.connect(self.persist)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.tick)
        self._event.connect(self.on_event, Qt.ConnectionType.QueuedConnection)
        bridge.appearanceChanged.connect(self.from_bridge)
        bridge.appearanceChanged.connect(self.refresh_open_tray_style)
        bridge.equalizerChanged.connect(self.from_bridge)
        bridge.config_provider = self.config
        for index, job in enumerate(self.library.load_queue()):
            # Persisted work IDs survive restarts; UI IDs are session-local.
            job['work_id'] = job.get('work_id') or uuid.uuid4().hex
            self.jobs.append(
                dict(
                    job,
                    id=uuid.uuid4().hex,
                    checked=False,
                    percent=job.get("percent", 0),
                    queue_original=index,
                )
            )
        from queue_titles import TitleLookup
        from queue_timing import QueueTiming

        self.title_events = queue.SimpleQueue()
        self.title_lookup = TitleLookup(self.title_events)
        self.title_lookup.spotify_account = self.account
        self.timing = QueueTiming()
        self.refresh_queue()
        from playback_session import restore

        self.options['effectsEnabled'] = False
        restore(self)
        self.bridge.queueChanged.connect(self.invalidate_session_queue)
        self.sync_unified_effects()
        self.media_owner = 'jukebox'
        self.bridge.media_state_provider = self.effects_media_state
        self.bridge.media_command_handler = self.media_command
        from discord_presence import DiscordPresence

        self.discord_presence = DiscordPresence(self.discord_snapshot, self)
        self.discord_presence.changed.connect(self.discordPresenceChanged)
        self.settingsChanged.connect(
            lambda: self.discord_presence.configure(
                self.settings.get('discord_presence_enabled', False)
            )
        )
        self.discord_presence.configure(
            self.settings.get('discord_presence_enabled', False)
        )
        self.session_timer = QTimer(self)
        self.session_timer.setInterval(5000)
        self.session_timer.timeout.connect(
            lambda: self.save_playback_session(background=True)
        )
        self.session_timer.start()
        self.session_seek_timer = QTimer(self)
        self.session_seek_timer.setSingleShot(True)
        self.session_seek_timer.setInterval(250)
        self.session_seek_timer.timeout.connect(
            lambda: self.save_playback_session(background=True)
        )
        self.bridge.seekRequested.connect(self.session_seek_timer.start)
        from qt_remote_ui import RemoteControl

        self.remote_control = RemoteControl(self)
        self.bridge.changed.connect(self.load_opened_file_lyrics)

        first_page = next(
            (
                row['key']
                for row in self.navigation
                if row.get('key') and row['key'] not in self.hiddenTabs
            ),
            'catalog',
        )
        self.selectNavigationPage(first_page)

    def invalidate_session_queue(self):
        self._session_queue_snapshot = None

    def _init_spotify_account(self):
        from spotify_account import SpotifyAccount

        self.account = SpotifyAccount(self.store.path.with_name('spotify-account.dpapi'))

    @property
    def spotify_connected(self):
        return self.account is not None and self.account.connected

    def save_playback_session(self, strict=False, background=False):
        from playback_session import save

        save(self, strict=strict, background=background)

    @Property(str, notify=changed)
    def currentPage(self):
        return self._page

    @Property(str, notify=changed)
    def title(self):
        return tr(
            'Reprodução' if self._page in ('effects', 'jukebox') else PAGES[self._page]
        )

    @Property(bool, notify=changed)
    def ready(self):
        return True

    @Property(str, notify=statusChanged)
    def error(self):
        return ''

    @Property(str, notify=statusChanged)
    def status(self):
        return (
            error_text(self._status)
            if getattr(self, "_status_error", False)
            else tr(self._status)
        )

    def _advance_options_revision(self):
        self._options_revision += 1

    @Property(int, notify=optionsChanged)
    def optionsRevision(self):
        return self._options_revision

    @Slot(int, str, result='QVariant')
    def optionValue(self, revision, key):
        # A binding reads one option, not all queues, search results and images.
        return self.options.get(key)

    @Property('QVariantList', notify=folderLibraryRowsChanged)
    def folderLibraryRows(self):
        return self.options.get('folderLibraryRows', [])

    @Property('QVariantMap', notify=optionsChanged)
    def values(self):
        return dict(self.options)

    @Property('QVariantMap', notify=settingsChanged)
    def preferences(self):
        return dict(self.settings)

    @Property(str, notify=discordPresenceChanged)
    def discordStatus(self):
        return tr(self.discord_presence.status)

    def discord_snapshot(self):
        state = self.bridge.media_state()
        if state.get('owner') == 'effects':
            record = self.options.get('effectsRecord') or {}
            return dict(
                state,
                album=record.get('album', ''),
                cover_url=record.get('cover_url', ''),
                position=self.options.get('position', 0),
                duration=self.options.get('duration', 0),
                track_id=self.options.get('effectsSource', ''),
                speed=(
                    self.options.get('speed', 100) / 100
                    if self.options.get('effectsEnabled')
                    else 1
                ),
                paused_label=tr('Pausado'),
            )
        model = self.bridge.model or {}
        return dict(
            state,
            album=model.get('album', ''),
            cover_url=model.get('cover_url', ''),
            position=self.bridge.sourcePosition,
            duration=self.bridge.sourceDuration,
            track_id=(
                self.bridge.playlist[self.bridge.queue_index]['id']
                if 0 <= self.bridge.queue_index < len(self.bridge.playlist)
                else model.get('source', '')
            ),
            speed=(
                self.options.get('speed', 100) / 100
                if self.options.get('effectsEnabled')
                and not state.get('effects_pending')
                else 1
            ),
            paused_label=tr('Pausado'),
        )

    @Property('QVariantList', constant=True)
    def settingsFields(self):
        return self.fields

    @Slot(str, 'QVariantMap', result=bool)
    def settingsSearchMatches(self, query, field):
        from settings_search_index import matches

        return matches(query, field)

    @Property('QStringList', notify=settingsChanged)
    def hiddenTabs(self):
        return list(self.settings.get('hidden_tabs', []))

    @Property('QVariantMap', notify=choiceChanged)
    def choice(self):
        return dict(self._choice)

    @Property('QVariantMap', notify=statusChanged)
    def activity(self):
        return self._activity_values()

    def _invalidate_activity(self):
        self._status_revision += 1
        self._activity_snapshot = None
        self.activityRevisionChanged.emit()

    activityRevisionChanged = Signal()

    @Property(int, notify=activityRevisionChanged)
    def statusRevision(self):
        return self._status_revision

    @Slot(int, str, result='QVariant')
    def activityValue(self, revision, key):
        if key == 'logs':
            return '\n'.join(self.logs[-200:])
        if self._activity_snapshot is None:
            self._activity_snapshot = self._activity_values(include_logs=False)
        return self._activity_snapshot.get(key)

    def _activity_values(self, include_logs=True):
        spotify_connected = self.spotify_connected
        selected = interrupted = remaining = 0
        queued_operations = []
        for job in self.jobs:
            state = job.get('state')
            selected += bool(job.get('checked'))
            interrupted += bool(job.get('interrupted')) and state not in (
                'Concluído',
                'Em andamento',
            )
            remaining += state in ('Na fila', 'Em andamento')
            if job.get('ui_operation') and state == 'Na fila':
                queued_operations.append(job['ui_operation'])
        return {
            'hasCredentials': any(self.saved_credentials)
            or bool(
                self.settings.get('spotify_client_id', '')
                or self.settings.get('spotify_client_secret', '')
            ),
            'spotifyConnected': spotify_connected,
            'spotifySearchReady': spotify_connected
            or bool(
                self.settings.get('spotify_client_id', '').strip()
                and self.settings.get('spotify_client_secret', '').strip()
            ),
            'credentialsSaved': any(self.saved_credentials)
            and self.saved_credentials
            == (
                self.settings.get('spotify_client_id', ''),
                self.settings.get('spotify_client_secret', ''),
            ),
            'tools': dict(self.tool_progress),
            'selected': selected,
            'visibleSelected': sum(
                bool(row.get('checked')) for row in self.models['queue'].rows
            ),
            'total': len(self.jobs),
            'undoCount': len(self.undo_history.entries),
            'interrupted': interrupted,
            'running': self.running,
            'active': len(self.active),
            'background': list(self.background_tasks),
            'busy': list(
                dict.fromkeys(
                    list(self.tasks)
                    + [
                        state['operation']
                        for state in self.active.values()
                        if state.get('operation')
                    ]
                    + queued_operations
                )
            ),
            'logs': '\n'.join(self.logs[-200:]) if include_logs else '',
            'spotify': spotify_connected,
            'elapsed': (
                self.timing.snapshot(remaining)[0] if hasattr(self, 'timing') else 0
            ),
        }

    @Property(QObject, constant=True)
    def queueModel(self):
        return self.models['queue']

    @Property(QObject, constant=True)
    def linksModel(self):
        return self.models['links']

    @Property(QObject, constant=True)
    def catalogModel(self):
        return self.models['catalog']

    @Property(QObject, constant=True)
    def playlistModel(self):
        return self.models['playlists']

    @Property(QObject, constant=True)
    def collectionFilterModel(self):
        return self.collection_filter

    @Property(QObject, constant=True)
    def historyModel(self):
        return self.models['history']

    def attach(self, window, area=None):
        self.window = window
        self.window_bounds = None
        self.window_save_timer = QTimer(self)
        self.window_save_timer.setSingleShot(True)
        self.window_save_timer.setInterval(400)
        self.window_save_timer.timeout.connect(self.save_window_layout)
        self.restore_window_layout()
        for signal in (
            window.xChanged,
            window.yChanged,
            window.widthChanged,
            window.heightChanged,
            window.windowStateChanged,
        ):
            signal.connect(self.capture_window_layout)
        self.remember_window_state(window.windowState())
        window.windowStateChanged.connect(self.remember_window_state)
        self.capture_window_layout()

    def restore_window_layout(self):
        try:
            data = json.loads(
                self.store.path.with_name('window.json').read_text(encoding='utf-8')
            )
            x, y, w, h = [int(data[key]) for key in ('x', 'y', 'width', 'height')]
            screens = QGuiApplication.screens()
            screen = next(
                (
                    screen
                    for screen in screens
                    if screen.availableGeometry().contains(x + 40, y + 40)
                ),
                self.window.screen(),
            )
            area = screen.availableGeometry()
            w = max(self.window.minimumWidth(), min(w, area.width()))
            h = max(self.window.minimumHeight(), min(h, area.height()))
            x = max(area.x(), min(x, area.right() - w + 1))
            y = max(area.y(), min(y, area.bottom() - h + 1))
            self.window.setGeometry(x, y, w, h)
            self.window_bounds = {'x': x, 'y': y, 'width': w, 'height': h}
            if data.get('maximized') is True:
                self.window.showMaximized()
        except (OSError, ValueError, TypeError, KeyError):
            pass

    def capture_window_layout(self, *args):
        if self.window.windowState() == Qt.WindowState.WindowNoState:
            rect = self.window.geometry()
            self.window_bounds = {
                'x': rect.x(),
                'y': rect.y(),
                'width': rect.width(),
                'height': rect.height(),
            }
        self.window_save_timer.start()

    def save_window_layout(self):
        if not getattr(self, 'window_bounds', None) or self.window is None:
            return
        state = self.window.windowState()
        if state == Qt.WindowState.WindowMinimized:
            state = self.restore_state
        data = dict(
            self.window_bounds, maximized=state == Qt.WindowState.WindowMaximized
        )
        target = self.store.path.with_name('window.json')
        temporary = target.with_suffix('.json.tmp')
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(data), encoding='utf-8')
            temporary.replace(target)
        except OSError:
            pass

    def remember_window_state(self, state):
        if state == Qt.WindowState.WindowMinimized:
            return
        if (
            state == Qt.WindowState.WindowNoState
            and self.restore_state == Qt.WindowState.WindowFullScreen
        ):
            # Windows briefly reports normal while minimizing a full-screen window.
            window = self.window

            def settled():
                if self.closed or self.window is not window:
                    return
                current = window.windowState()
                if current != Qt.WindowState.WindowMinimized:
                    self.restore_state = current

            QTimer.singleShot(0, settled)
        else:
            self.restore_state = state

    def start(self):
        self.timer.start()
        self.setup_shell()
        self.remote_control.resume_if_enabled()
        QGuiApplication.clipboard().dataChanged.connect(self.clipboard_changed)
        from ffmpeg_runtime import existing_folder

        tools = existing_folder()
        if tools:
            self.settings['ffmpeg'] = str(tools)
        elif self.prepare_tools:
            self.run_task(
                'prepare_tools', {}, lambda result: self.setSetting('ffmpeg', result)
            )
        if self.settings.get('resume_queue') and not self.settings.get(
            'schedule_enabled'
        ):
            QTimer.singleShot(500, self.start_queue)
        QTimer.singleShot(5000, self.clean_idle_temporaries)
        if self.settings.get('check_updates'):
            QTimer.singleShot(
                3000,
                lambda: self.run_task(
                    'app_update', {}, self.update_available, background=True
                ),
            )
        self.from_bridge()
        self.bind_shortcuts()

    def update_available(self, result):
        self.options['appUpdate'] = result
        self.optionsChanged.emit()
        if result.get('available'):
            self.notify(result.get('message', ''))

    def clean_idle_temporaries(self):
        if self.closed or not self.settings.get('automatic_cache_cleanup', True):
            return
        if (
            self.active
            or self.tasks
            or self.player.active
            or self.bridge.state.get('playing')
            or self.options.get('imageGallery')
            or self.currentPage == 'images'
            and self.options.get('imagePreview')
        ):
            QTimer.singleShot(60000, self.clean_idle_temporaries)
            return
        self.run_task(
            'cache_auto',
            {},
            lambda result: QTimer.singleShot(6 * 3600000, self.clean_idle_temporaries),
            background=True,
        )

    def config(self):
        from engine import MODES, HEIGHTS, FPS_OPTIONS
        from file_output import DUPLICATES

        config = dict(self.settings)
        config.update(
            mode=MODES.get(config.get('mode'), 'mp3'),
            height=HEIGHTS.get(config.get('height')),
            fps=FPS_OPTIONS.get(config.get('fps')),
            duplicate_policy=DUPLICATES.get(config.get('duplicates'), 'ask'),
            playlist_limit=int(config.get('playlist_limit', 1000)),
            _root=str(self.store.path.parent),
            _account=self.account,
        )
        config['audio_quality'] = (
            config.get('m4a_quality')
            if config['mode'] == 'm4a'
            else config.get('mp3_quality')
        )
        config['youtube_cookies_file'] = config.get('youtube_cookies', '')
        config['cookies_file'] = config.get('social_cookies', '')
        config['instagram_cookies_file'] = config.get('instagram_cookies', '')
        config['image_options'] = self.image_options()
        return config

    @Slot(str, str, result=bool)
    def canPreviewImages(self, url, mode):
        from online_image_preview import can_preview
        from engine import MODES

        return can_preview(dict(mode=MODES.get(mode, mode), url=url))

    def image_options(self):
        from image_output import IMAGE_SIZES

        size = IMAGE_SIZES.get(self.settings.get('image_size', 'Original'))
        width, height = (
            size
            if size is not None
            else (
                int(self.settings.get('image_width', 1920)),
                int(self.settings.get('image_height', 1080)),
            )
        )
        return {
            'format': self.settings.get('image_format', 'Original'),
            'width': width,
            'height': height,
            'keep_ratio': self.settings.get('image_keep_ratio', True),
            'remove_background': self.settings.get('image_remove_background', False),
            'rotation': self.settings.get('image_rotation', 0),
            'crop': self.settings.get('image_crop', 'Original'),
            'background': self.settings.get('image_background', 'transparent'),
            'background_color': self.settings.get('image_background_color', '#ffffff'),
            'background_image': self.settings.get('image_background_image', ''),
        }

    def notify(self, text, error=False):
        self._status = str(text)
        self._status_error = error or isinstance(text, Exception)
        self.statusChanged.emit()

    def log(self, text):
        self.logs.append(str(text))
        self.logs = self.logs[-400:]
        self.statusChanged.emit()

    @Slot(str, 'QVariant')
    def setOption(self, key, value):
        if key == 'pitch_shift':
            from playback_effects import clean

            value = clean({'pitch_shift': value})['pitch_shift']
        original_key = key
        if key == 'effectsQueueOpen':
            key = 'jukeboxQueueOpen'
        if key == 'effectsQueueResults':
            key = 'jukeboxQueueResults'
        if key != original_key:
            self.options[original_key] = value
        self.options[key] = value
        if key == 'folderLibraryRows':
            self.folderLibraryRowsChanged.emit()
        if key in ('speed', 'reverb', 'keep_pitch', 'effectsEnabled', 'pitch_shift'):
            self.sync_unified_effects()
        if key == 'imageUrl':
            self.schedule_image_preview()
            self.cancel_task('image_info')
            self.cancel_task('image_preview')
            self.options['imageInfo'] = {}
            self.options['imageSource'] = ''
            self.options['imagePreview'] = ''
            self.options['imageOriginalPreview'] = ''
            if self.options.get('imageGalleryEmbedded'):
                self.cancel_task('image_gallery_manifest')
                self.cancel_task('image_gallery_thumbnail')
                self.options.update(
                    imageGallery=[],
                    imageGalleryToken='',
                    imageGallerySource='',
                    imageGalleryEmbedded=False,
                )
        self.optionsChanged.emit()
        if key == 'imageGalleryIndex' and self.options.get('imageGalleryToken'):
            self.load_online_gallery_image()
        if key in ('queueQuery', 'queueState'):
            self.refresh_queue()
        if key in ('historyQuery', 'historyKind'):
            self.refresh_history()
        if key.startswith('filter'):
            self.filter_catalog()
        if (
            key
            in (
                'speed',
                'reverb',
                'keep_pitch',
                'pitch_shift',
                'position',
                'effectsVolume',
            )
            and self.player.active
            and self.preview_kind == 'effects'
        ):
            self.preview_timer.start()

    def sync_unified_effects(self):
        from playback_effects import clean

        try:
            speed = int(float(self.options['speed']) + 0.5)
        except (ValueError, TypeError, OverflowError):
            speed = 85
        self.options['speed'] = clean({'speed': speed})['speed']
        self.bridge.setEffects(
            dict(
                enabled=self.options.get('effectsEnabled', False),
                speed=self.options['speed'],
                reverb=self.options['reverb'],
                keep_pitch=self.options['keep_pitch'],
                pitch_shift=self.options['pitch_shift'],
            )
        )

    @Slot(str, 'QVariant')
    def setSetting(self, key, value):
        if key in (
            "background_preview",
            "jukebox_background",
            "effects_preview_duration",
        ):
            return
        if key not in self.defaults:
            return
        if key == 'remember_settings':
            self.settings[key] = bool(value)
            if not value:
                self.store.forget()
                self.credentials.forget()
                self.saved_credentials = ('', '')
        elif key in (
            'spotify_client_id',
            'spotify_client_secret',
            'social_cookies',
            'instagram_cookies',
            'youtube_cookies',
        ):
            self.settings[key] = str(value)
            self.statusChanged.emit()
        elif key in ('tab_order', 'hidden_tabs'):
            from tab_order import normalize_hidden, normalize_order

            self.settings[key] = (
                normalize_hidden if key == 'hidden_tabs' else normalize_order
            )(value)
        else:
            cleaned = PreferenceStore.clean({key: value})
            if key not in cleaned:
                return
            self.settings[key] = cleaned[key]
            if key == 'theme_background' and cleaned[key]:
                self.settings['album_player_background'] = False
            if key == 'album_player_background' and cleaned[key]:
                self.settings['theme_background'] = ''
        if key in (
            'image_format',
            'image_size',
            'image_width',
            'image_height',
            'image_keep_ratio',
            'image_remove_background',
            'image_rotation',
            'image_crop',
            'image_background',
            'image_background_color',
            'image_background_image',
        ):
            self.schedule_image_preview()
        if (
            key in ('jukebox_gradual_transition', 'jukebox_transition_seconds')
            and self.player.active
            and self.preview_kind == 'effects'
        ):
            self.options['position'] = self.player.position_snapshot()
            self.preview_timer.start()
        if key == 'synced_lyrics' and not self.settings[key]:
            self.options['lyricText'] = ''
            self.optionsChanged.emit()
        if key == 'effects_keep_pitch':
            self.setOption('keep_pitch', self.settings[key])
        if (
            key == 'background_preview'
            and not self.settings[key]
            and self.preview_kind == 'effects'
            and self._page != 'effects'
        ):
            self.stop_preview()
        if (
            key == 'jukebox_background'
            and not self.settings[key]
            and self._page != 'jukebox'
        ):
            self.pause_background_jukebox()
        if key == 'language':
            self.store.save_language(value)
            if self.languageRestartRequired:
                self.notify('Reinicie o ONDA para aplicar o idioma.')
            elif self._status == 'Reinicie o ONDA para aplicar o idioma.':
                self.notify('')
        if key == 'shortcut_keys':
            self.bind_shortcuts()
        self.syncing = True
        try:
            self.bridge.preferences.update(
                {k: v for k, v in self.settings.items() if k in self.defaults}
            )
            if key in (
                'theme_mode', 'theme_accent', 'theme_background',
                'album_player_background', 'pure_black_separators',
                'pure_light_borders', 'interface_font', 'interface_font_size',
                'interface_spacing', 'qt_animations',
            ):
                self.bridge.appearanceChanged.emit()
        finally:
            self.syncing = False
        if key == 'playback_prepare_ahead':
            self.bridge.prepare_next_queued()
            self.bridge.effect_prepare_timer.start()
        if key == 'discord_presence_enabled':
            self.discord_presence.configure(self.settings[key])
        if (
            self._page in self.hiddenTabs
            or self._page == 'jukebox'
            and 'effects' in self.hiddenTabs
        ):
            self.selectPage('catalog')
        self.settingsChanged.emit()
        if key in ('tab_order', 'tab_group_order', 'hidden_tabs'):
            self.navigationChanged.emit()
        if key == 'shortcut_keys':
            self.shortcutFieldsChanged.emit()
        self.save_timer.start()

    @Slot()
    def from_bridge(self):
        if self.syncing:
            return
        updates = {}
        for key in (
            'theme_mode',
            'theme_accent',
            'qt_animations',
            'jukebox_equalizer',
            'jukebox_gradual_transition',
            'jukebox_transition_seconds',
        ):
            value = self.bridge.preferences.get(key, self.settings.get(key))
            if self.settings.get(key) != value:
                updates[key] = value
        if not updates:
            return
        self.settings.update(updates)
        self.settingsChanged.emit()
        self.save_timer.start()

    def persist(self, strict=False):
        self.save_timer.stop()
        try:
            self.store.save_display(self.settings)
            if self.settings.get('remember_settings'):
                self.store.save(self.settings)
                pair = (
                    self.settings.get('spotify_client_id', '').strip(),
                    self.settings.get('spotify_client_secret', '').strip(),
                )
                if all(pair) and pair != self.saved_credentials:
                    self.credentials.save(*pair)
                    self.saved_credentials = pair
                    self.statusChanged.emit()
                elif not all(pair) and any(self.saved_credentials):
                    self.credentials.forget()
                    self.saved_credentials = ('', '')
                    self.statusChanged.emit()
        except (OSError, ValueError) as error:
            self.notify(error)
            if strict:
                raise

    @Slot()
    def pause_background_jukebox(self):
        if getattr(self, "_mini_active", False):
            return
        return

    @Slot(str)
    def selectNavigationPage(self, key):
        if key == 'effects':
            key = 'jukebox'
        self.selectPage(key)

    @Slot(str)
    def selectPage(self, key):
        if key == 'effects':
            key = 'jukebox'
        if key not in PAGES or key in self.hiddenTabs:
            return
        if key != self._page:
            if key != 'jukebox':
                self.pause_background_jukebox()
            if self.preview_kind != 'effects':
                self.stop_preview()
        if self._page == 'history' and key != 'history':
            self.cancel_task('history_details')
            self.history_timer.stop()
            self.history_requests.clear()
            self.history_requested.clear()
        self._page = key
        self.changed.emit()
        if key == 'history':
            self.refresh_history()
        if (
            key == 'playlists'
            and self.spotify_connected
            and not self.options['spotifyPlaylistsLoaded']
            and 'spotify_playlists' not in self.tasks
        ):
            self.load_spotify_playlists()

    def load_spotify_playlists(self, more=False):
        if not self.spotify_connected:
            self.settingsCategoryRequested.emit('Contas')
            self.notify('Conecte sua conta Spotify primeiro.')
            return
        offset = self.options['spotifyPlaylistsNext'] if more else 0
        if offset < 0:
            return
        self.setOption('spotifyPlaylistsVisible', True)

        def loaded(result):
            rows = (self.options['spotifyPlaylists'] if more else []) + result.get(
                'playlists', []
            )
            self.options.update(
                spotifyPlaylists=list({row['id']: row for row in rows}.values()),
                spotifyPlaylistsNext=result.get('next_offset', -1),
                spotifyPlaylistsLoaded=True,
            )
            self.optionsChanged.emit()

        self.run_task('spotify_playlists', {'offset': offset}, loaded)

    @Slot()
    def showSettings(self):
        self.settingsRequested.emit()

    @Slot()
    def showShortcuts(self):
        self.shortcutsRequested.emit()

    @Slot()
    def showMetadata(self):
        self.selectPage('metadata')

    def run_task(self, action, overrides=None, callback=None, *, background=False):
        if background and action in ('tools_status', 'cache_report') and action in self.tasks:
            return
        if action in ('prepare_tools', 'update_tools') and any(
            name in self.tasks for name in ('prepare_tools', 'update_tools')
        ):
            self.notify('Aguarde a preparação ou atualização das ferramentas terminar.')
            return
        self.cancel_task(action)
        revision = self.generations.get(action, 0) + 1
        self.generations[action] = revision
        cancel = threading.Event()
        self.tasks[action] = cancel
        self.callbacks[action] = callback
        if background:
            self.background_tasks.add(action)
        else:
            self.background_tasks.discard(action)
        if action in ('prepare_tools', 'update_tools'):
            self.tool_progress = {
                'action': action,
                'message': self.taskLabel(action),
                'done': 0,
                'total': 0,
            }
        config = dict(self.config(), **(overrides or {}))
        if action == 'image_gallery_manifest':
            self.options['imageGalleryPendingSource'] = config.get('url', '')
            self.optionsChanged.emit()
        self.statusChanged.emit()

        def work():
            try:
                from qt_operations_ui import perform

                result = perform(
                    action,
                    config,
                    cancel,
                    lambda kind, **values: self._event.emit(
                        'task_progress',
                        {
                            'action': action,
                            'revision': revision,
                            'event': dict(type=kind, **values),
                        },
                    ),
                )
                if not cancel.is_set():
                    self._event.emit(
                        'task_result',
                        {'action': action, 'revision': revision, 'result': result},
                    )
            except Exception as error:
                if not cancel.is_set():
                    if hasattr(error, 'candidates'):
                        self._event.emit(
                            'task_result',
                            {
                                'action': action,
                                'revision': revision,
                                'result': {'tracks': error.candidates},
                            },
                        )
                    else:
                        self._event.emit(
                            'task_error',
                            {
                                'action': action,
                                'revision': revision,
                                'error': str(error),
                            },
                        )
            finally:
                self._event.emit(
                    'task_finished', {'action': action, 'revision': revision}
                )

        self._task_workers = {
            key: value
            for key, value in self._task_workers.items()
            if value[0].is_alive()
        }
        self._task_workers[(action, revision)] = (self.launch_thread(work), cancel)

    def launch_thread(self, work):
        self.tasks_threads = [
            thread for thread in self.tasks_threads if thread.is_alive()
        ]
        thread = threading.Thread(target=work, daemon=True)
        self.tasks_threads.append(thread)
        thread.start()
        return thread

    def cache_blocking_operations(self):
        rows = []
        for identity, state in self.active.items():
            job = self.job_by_id(identity) or {}
            title = (
                job.get('display_name')
                or (job.get('queue_info') or {}).get('title')
                or 'Item em andamento'
            )
            rows.append('Download — ' + str(title))
        tasks = set(self.tasks)
        tasks.update(
            key[0]
            for key, (worker, _) in self._task_workers.items()
            if worker.is_alive()
        )
        for key in sorted(tasks):
            label = self.taskLabel(key)
            rows.append(label[:1].upper() + label[1:])
        return rows

    def stop_operations_for_cache(self):
        if getattr(self, '_cache_stop_pending', False):
            return
        self._cache_stop_pending = True
        # Pause the queue and cancel app workers; wait for actual worker exits.
        for job in self.jobs:
            if job['id'] in self.active:
                job['_paused'] = True
                job['_pause_reason'] = 'manual'
                job.pop('_resume_requested', None)
        self.stop_queue()
        self.card_timer.stop()
        self.history_timer.stop()
        for _, cancel in self._task_workers.values():
            cancel.set()
        for action in list(self.tasks):
            self.cancel_task(action)
        self.stop_preview()
        self.notify('Encerrando as operações antes de limpar o cache…')
        started = time.monotonic()
        timer = QTimer(self)
        timer.setInterval(150)
        self._cache_stop_timer = timer

        def check():
            if self.closed:
                timer.stop()
                timer.deleteLater()
                self._cache_stop_pending = False
                return
            remaining = self.cache_blocking_operations()
            if remaining and time.monotonic() - started < 30:
                return
            timer.stop()
            timer.deleteLater()
            self._cache_stop_pending = False
            if remaining:
                self.message.emit(
                    tr('Operações ainda em andamento'),
                    'Aguarde a finalização segura destas operações:\n\n'
                    + '\n'.join('• ' + label for label in remaining),
                )
            else:
                self.dispatch('cache_clear', {})

        timer.timeout.connect(check)
        timer.start()

    def cancel_task(self, action):
        if action == 'image_gallery_manifest' and action in self.tasks:
            self.options['imageGalleryPendingSource'] = ''
            self.optionsChanged.emit()
        cancel = self.tasks.pop(action, None)
        if cancel is not None:
            cancel.set()
            # Results can already be queued on the GUI thread when cancellation wins.
            self.generations[action] = self.generations.get(action, 0) + 1
        self.callbacks.pop(action, None)
        self.background_tasks.discard(action)
        for identity, state in list(self.active.items()):
            if state.get('operation') == action:
                self.stop_job(identity)
        changed = False
        for job in self.jobs:
            if job.get('ui_operation') == action and job['state'] == 'Na fila':
                job['state'] = 'Cancelado'
                changed = True
        if changed:
            self.refresh_queue()
            self.save_queue()
        self.statusChanged.emit()

    @Property(bool, notify=settingsChanged)
    def languageRestartRequired(self):
        return self.settings['language'] != self._startup_language

    @Slot(str, 'QVariantMap')
    def invoke(self, action, params):
        try:
            self.dispatch(action, dict(params))
        except Exception as error:
            if action in ('effects_queue_play', 'effects_play_pause'):
                rows = self.options.get('effectsQueue', [])
                index = int(
                    params.get('index', self.options.get('effectsQueueIndex', -1))
                )
                if 0 <= index < len(rows):
                    rows[index]['error'] = str(error)
                    self.optionsChanged.emit()
            self.notify(error)
            self.message.emit(tr('ONDA'), error_text(error))

    def dispatch(self, action, p):
        if action.startswith('folder_library_'):
            self.folder_library_action(action, p)
            return
        if action in ('instagram_connect', 'instagram_disconnect'):
            if not getattr(self, 'instagram_session', None):
                from instagram_session import InstagramSession

                self.instagram_session = InstagramSession(self)
            self.instagram_session.launch(disconnect=action == 'instagram_disconnect')
            return
        if action == 'playback_queue_close_search':
            self.cancel_task('playback_input')
            self.setOption('jukeboxQueueResults', [])
            return
        if action == 'unified_effects_export':
            if not self.bridge.model:
                return
            self.export_effects(unified=True)
            return
        # Legacy entry points remain usable, but all new audio belongs to one queue.
        if action in ('effects_add', 'effects_enqueue_result'):
            rows = (
                self.models['catalog'].rows
                if action == 'effects_add'
                else self.options['effectsResults']
            )
            index = int(p.get('index', -1))
            if 0 <= index < len(rows):
                self.bridge.enqueueRecord(rows[index])
            return
        if action in ('playback_queue_search', 'playback_queue_add'):
            p = dict(p, effects=False)
        if action == 'playback_collection':
            p = dict(p, destination='jukebox')
        if action == 'effects_play_pause':
            self.bridge.playPause()
            return
        if action == 'effects_next':
            self.bridge.nextTrack()
            return
        if action == 'effects_previous':
            self.bridge.previousTrack()
            return
        if action in ('restart_app', 'restart_language'):
            if action == 'restart_language':
                if not self.languageRestartRequired:
                    return
            else:
                from tool_status import read, display

                if not display(read(self.store.path.parent)).get('can_restart'):
                    raise ValueError('Verifique as ferramentas antes de reiniciar.')
            if self.active or self.tasks or self.bridge.state.get('busy'):
                raise ValueError(
                    'Aguarde as operações em andamento antes de reiniciar.'
                )
            from app_restart import schedule

            self.save_playback_session(strict=True)
            self.save_window_layout()
            self.persist(strict=True)
            self.save_queue()
            schedule(ROOT)
            self.restart_requested = False
            self.shutdown_timer.stop()
            QGuiApplication.exit(0)
        elif action == 'compare_imported_collection':
            self.pick('collection_reference')
        elif action == 'effects_queue_retry':
            index = int(p.get('index', -1))
            rows = self.options['effectsQueue']
            if not 0 <= index < len(rows):
                return
            if any(key in self.tasks for key in ('effects_info', 'effects_load')):
                return
            source = rows[index]['source']
            retry_record = dict(rows[index].get('record') or {})

            def loaded(result):
                row = next(
                    (
                        row
                        for row in self.options['effectsQueue']
                        if row['source'] == source
                    ),
                    None,
                )
                if row is not None:
                    row.update(result)
                    row.pop('error', None)
                    row.pop('remote', None)
                    self.optionsChanged.emit()

            if rows[index].get('remote'):

                def fetched(result):
                    target = result['source']
                    self.run_task(
                        'effects_info',
                        {
                            'source': target,
                            'record': result.get('record') or retry_record,
                        },
                        lambda info: loaded(dict(info, source=target)),
                    )

                self.run_task('effects_load', {'record': retry_record}, fetched)
            else:
                self.run_task('effects_info', {'source': source}, loaded)
        elif action == 'preview_images':
            url = p.get('url') or self.options.get('links', '')
            self.cancel_task('image_gallery_thumbnail')
            self.options.update(
                imageGallery=[],
                imageGalleryToken='',
                imageGallerySource='',
                imageGalleryEmbedded=bool(p.get('embedded')),
            )
            if p.get('embedded'):
                self.options['imagePreview'] = ''
            self.setOption('imageGalleryPendingSource', url)
            self.run_task(
                'image_gallery_manifest',
                {'url': url},
                lambda result: self.online_gallery_loaded(
                    result, embedded=bool(p.get('embedded'))
                ),
            )
        elif action == 'image_gallery_retry':
            self.load_online_gallery_image()
        elif action == 'image_gallery_close':
            self.cancel_task('image_gallery_thumbnail')
            self.options.update(
                imageGallery=[],
                imageGalleryToken='',
                imageGallerySource='',
                imageGalleryEmbedded=False,
            )
            self.optionsChanged.emit()
        elif action == 'image_gallery_download':
            source = self.options.get('imageGallerySource', '')
            if source:
                self.enqueue(
                    [source],
                    overrides={
                        'mode': 'photos',
                        'playlist': False,
                        'social_best_quality': False,
                        'simple_download_ui': False,
                    },
                    start=True,
                )
        elif action == 'request_history_details':
            self.request_history_details(p.get('id'))
        elif action == 'request_card_details':
            key = p.get('model', 'catalog')
            source = p.get('source', '')
            rows = (
                self.models[key].rows
                if key in self.models
                else (
                    self.bridge.records
                    if key == 'jukeboxSearch'
                    else self.options.get(key, [])
                )
            )
            index = p.get('index')
            if (
                type(index) is int
                and 0 <= index < len(rows)
                and rows[index].get('source_url') == source
            ):
                row = rows[index]
            else:
                row = next((r for r in rows if r.get('source_url') == source), None)
            if (
                row
                and not row.get('_details_checked')
                and (not row.get('cover_url') or not row.get('release_date'))
            ):
                self.card_requests[(key, source)] = {
                    'model': key,
                    'source': source,
                    'record': dict(row),
                }
                self.card_timer.start()
        elif action == 'playback_queue_search':
            if not str(p.get('query', '')).strip():
                self.message.emit(
                    tr('Pesquisar'), tr('Informe uma música, álbum, playlist ou link.')
                )
                return
            effects = p.get('effects', True)
            key = 'effectsQueueResults' if effects else 'jukeboxQueueResults'

            def loaded(result):
                if result.get('is_collection'):
                    self.setOption(key, [])
                    if effects:
                        self.effects_input_loaded(result)
                    else:
                        for row in result.get('tracks', []):
                            row['_queue_collection'] = result.get('title') or 'Playlist'
                        count = self.bridge.enqueueRecords(result.get('tracks', []))
                        self.notify(
                            tr('{count} músicas adicionadas à fila.').replace(
                                '{count}', str(count)
                            )
                        )
                else:
                    self.setOption(key, result.get('tracks', []))

            self.run_task('playback_input', {'query': p.get('query', '')}, loaded)
        elif action == 'playback_queue_add':
            effects = p.get('effects', True)
            rows = self.options.get(
                'effectsQueueResults' if effects else 'jukeboxQueueResults', []
            )
            index = int(p.get('index', -1))
            record = (
                next(
                    (row for row in rows if row.get('source_url') == p['source']), None
                )
                if p.get('source')
                else rows[index] if 0 <= index < len(rows) else None
            )
            if record is None:
                return
            if not effects:
                self.bridge.enqueueRecord(record)
            else:
                record = dict(record)

                def loaded(result):
                    if not hasattr(self, 'effects_catalog_records'):
                        self.effects_catalog_records = {}
                    self.effects_catalog_records[result['source']] = dict(
                        result.get('record') or record
                    )
                    self.accept_files('effects_queue', [result['source']])

                self.run_task('effects_load', {'record': record}, loaded)
        elif action == 'copy_link':
            QGuiApplication.clipboard().setText(str(p.get('url', '')))
        elif action == 'playback_collection':
            destination = p.get('destination', 'effects')
            records = [
                dict(row)
                for row in self.collection_filter.visible_rows()
                if row.get('checked')
            ]
            if not records:
                records = [dict(row) for row in self.collection_filter.visible_rows()]
            for row in records:
                row['_queue_collection'] = (
                    self.options.get('playlistTitle') or 'Playlist'
                )
            if destination == 'jukebox':
                self.bridge.enqueueRecords(records)
            else:

                def loaded(rows):
                    self.options['effectsQueue'].extend(rows)
                    self.optionsChanged.emit()
                    failures = [row['error'] for row in rows if row.get('error')]
                    if failures:
                        self.notify(failures[0], error=True)

                self.run_task('effects_collection', {'tracks': records}, loaded)
        elif action == 'effects_search':
            query = self.options['effectsQuery'].strip()
            if not query:
                self.message.emit(
                    tr('Pesquisar'), tr('Informe uma música, álbum, playlist ou link.')
                )
                return
            if query:
                self.run_task(
                    'effects_search', {'query': query}, self.effects_input_loaded
                )
        elif action in ('effects_enqueue_result', 'effects_add'):
            records = (
                self.models['catalog'].rows
                if action == 'effects_add'
                else self.options['effectsResults']
            )
            index = int(p.get('index', -1))
            if not 0 <= index < len(records):
                return
            record = dict(records[index])

            def enqueued(result):
                if not hasattr(self, 'effects_catalog_records'):
                    self.effects_catalog_records = {}
                self.effects_catalog_records[result['source']] = dict(
                    result.get('record') or record
                )
                self.accept_files('effects_queue', [result['source']])

            self.run_task('effects_load', {'record': record}, enqueued)
        elif action == 'effects_queue_play':
            self.play_effects_entry(int(p.get('index', 0)))
        elif action == 'effects_timer':
            minutes = max(0, min(180, int(p.get('minutes', 0))))
            key = 'effectsTrackMinutes' if p.get('next') else 'effectsStopMinutes'
            remaining = (
                'effectsSwitchRemaining' if p.get('next') else 'effectsStopRemaining'
            )
            self.options.update({key: minutes, remaining: minutes * 60})
            self.optionsChanged.emit()
        elif action == 'effects_next':
            self.advance_effects()
        elif action == 'effects_previous':
            index = self.options['effectsQueueIndex']
            if index > 0:
                self.play_effects_entry(index - 1)
            else:
                self.setOption('position', 0)
        elif action == 'effects_queue_remove':
            index = int(p.get('index', -1))
            rows = self.options['effectsQueue']
            current = self.options['effectsQueueIndex']
            if 0 <= index < len(rows):
                rows.pop(index)
                if index <= current:
                    self.options['effectsQueueIndex'] = current - 1
                self.optionsChanged.emit()
        elif action == 'effects_queue_move':
            index = int(p.get('index', -1))
            target = index + int(p.get('direction', 0))
            rows = self.options['effectsQueue']
            if 0 <= index < len(rows) and 0 <= target < len(rows):
                current = self.options['effectsQueueIndex']
                source = rows[current]['source'] if 0 <= current < len(rows) else None
                rows.insert(target, rows.pop(index))
                self.options['effectsQueueIndex'] = next(
                    (i for i, row in enumerate(rows) if row['source'] == source), -1
                )
                self.optionsChanged.emit()
        elif action == 'effects_queue_clear':
            self.options.update(effectsQueue=[], effectsQueueIndex=-1)
            self.optionsChanged.emit()
        elif action == 'effects_load':
            records = self.options['effectsResults']
            index = int(p.get('index', -1))
            if not 0 <= index < len(records):
                return

            def loaded(result):
                self.accept_files('effects', [result['source']])
                self.options['effectsOnlineRecord'] = result['record']
                self.options['effectsResults'] = []
                self.optionsChanged.emit()

            self.run_task('effects_load', {'record': records[index]}, loaded)
        elif action == 'lyrics_online':
            jukebox = p.get('jukebox', True)
            automatic = p.get('automatic', False)
            record = (
                dict(self.bridge.model or {})
                if jukebox
                else dict(self.options['effectsRecord'])
            )
            source = (
                self.jukebox_lyrics_source()
                if jukebox
                else self.options['effectsSource']
            )
            if not str(source).strip():
                text = tr('Selecione uma música antes de buscar a letra online.')
                self.notify(text)
                self.message.emit(tr('Buscar letra online'), text)
                return

            def loaded(result):
                if not result:
                    return
                if 'candidates' in result:
                    candidates = result['candidates']
                    if not candidates:
                        self.notify(tr('Letra não encontrada para esta gravação.'))
                        return

                    def selected(reply):
                        if reply.get('cancel'):
                            return
                        choice = next(
                            (
                                row
                                for row in candidates
                                if row['id'] == str(reply.get('selected_id'))
                            ),
                            None,
                        )
                        if choice:
                            loaded(choice)

                    self.present_choice(
                        uuid.uuid4().hex,
                        {
                            'type': 'choose_catalog',
                            'title': tr('Buscar letra online'),
                            'candidates': candidates,
                        },
                        selected,
                    )
                    return
                if jukebox:
                    if self.jukebox_lyrics_source() != source:
                        return
                    if automatic and getattr(self, '_jukebox_lyrics', []):
                        return
                    self._lyric_source = source
                    self._jukebox_lyrics = result['lines']
                else:
                    if self.options['effectsSource'] != source:
                        return
                    if automatic and self.lyrics:
                        return
                    self.lyrics = result['lines']
                    self.options['effectLyricsName'] = ''
                    self.setSetting('synced_lyrics', True)
                    self.optionsChanged.emit()
                self.notify(
                    tr('Letra carregada.')
                    if result['synced']
                    else tr('Letra sem sincronização.')
                )

            if not record.get('duration') and not record.get('duration_ms'):
                record['duration'] = (
                    self.options['duration']
                    if not jukebox
                    else (self.bridge.model or {}).get('duration', 0)
                )
            self.run_task(
                'lyrics_online',
                {
                    'source': source,
                    'record': record,
                    'automatic': automatic,
                    'alternatives': not automatic,
                },
                loaded,
                background=automatic,
            )
        elif action == 'configure_spotify':
            self.settingsCategoryRequested.emit('Contas')
        elif action == 'search':
            query = self.options['query'].strip()
            if not query:
                self.message.emit(
                    tr('Pesquisar'), tr('Informe uma música, álbum, playlist ou link.')
                )
                return
            if (
                self.options['provider'] == 'Spotify'
                and not self.activity['spotifySearchReady']
                and not query.startswith(('https://', 'http://', 'spotify:'))
            ):
                self.message.emit(
                    tr('Configure a API do Spotify'),
                    tr(
                        'Para pesquisar músicas no Spotify, configure a API em Configurações → Contas. Informe o Client ID e conecte sua conta, ou preencha Client ID e Client Secret. Você também pode pesquisar no Deezer ou Apple / iTunes.'
                    ),
                )
                return
            self.run_task(
                'search',
                dict(
                    query=query,
                    provider=self.options['provider'],
                    refresh=p.get('refresh', False),
                ),
                self.searched,
            )
        elif action == 'cancel_task':
            self.cancel_task(p['name'])
        elif action == 'queue_playback':
            identity = p.get('id', '')
            job = next((row for row in self.jobs if row['id'] == identity), None)
            if not job or not self.queuePlaybackEnabled(identity):
                return
            from video_converter import AUDIO_INPUT_EXTENSIONS, VIDEO_EXTENSIONS

            playable = (
                AUDIO_INPUT_EXTENSIONS
                | VIDEO_EXTENSIONS
                | {'.wma', '.aiff', '.aif', '.alac'}
            )
            sources = [
                path
                for path in job.get('output_files', [])
                if Path(path).is_file() and Path(path).suffix.lower() in playable
            ]
            if not sources:
                saved = self.library.find_duplicate(job['url'], job['mode'])
                if (
                    saved
                    and Path(saved).is_file()
                    and Path(saved).suffix.lower() in playable
                ):
                    sources = [saved]
            if sources:
                self.accept_files('effects', sources[:1])
            else:
                record = dict(job.get('catalog_record') or job.get('queue_info') or {})
                if not record.get('source_url'):
                    record['source_url'] = job['url']
                record.setdefault('title', job.get('display_name') or job['url'])
                self.bridge.openRecord(record)
                self.selectPage('jukebox')
        elif action == 'music_batch':
            model = p.get('model')
            if model not in ('catalog', 'playlists', 'history'):
                return
            rows = self.models[model].rows
            indices = [i for i, row in enumerate(rows) if row.get('checked')]
            command = p.get('command')
            if command == 'clear':
                for i in indices:
                    self.toggle_row(model, i, False, notify=False)
                self.clear_music_selection(model)
                self.statusChanged.emit()
            elif model != 'history':
                candidates = (
                    self.collection_filter.visible_rows() if model == 'playlists' else rows
                )
                records = [
                    dict(row) for row in candidates
                    if row.get('checked') and row.get('source_url')
                ]
                if records and command == 'queue':
                    self.bridge.enqueueRecords(records)
                elif records and command == 'download':
                    self.enqueue_tracks(records, start=True)
        elif action == 'catalog_playback':
            model = p.get('model', 'catalog')
            index = int(p.get('index', -1))
            if model not in ('catalog', 'playlists'):
                return
            rows = self.models[model].rows
            if 0 <= index < len(rows):
                self.bridge.openRecord(dict(rows[index]))
                self.selectPage('jukebox')
        elif action == 'queue_copy_links':
            QGuiApplication.clipboard().setText(
                '\n'.join(
                    job['url']
                    for job in self.jobs
                    if (job['id'] == p['id'] if p.get('id') else job.get('checked'))
                )
            )
        elif action == 'queue_open_folder':
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.settings['folder']))
        elif action == 'undo_queue':
            self.jobs = self.undo_history.restore(self.jobs, self.active)
            self.refresh_queue()
            self.save_queue()
            self.statusChanged.emit()
            self.notify('Ação desfeita.')
        elif action == 'add_links':
            if not self.options['links'].strip():
                return
            overrides = {'ui_origin': 'links', 'simple_download_ui': False}
            if self.settings.get('simple_download_ui'):
                overrides['fps'] = None
            added = self.enqueue(
                self.options['links'].splitlines(),
                overrides=overrides,
                start=bool(p.get('start')),
            )
            self.options['linksNotice'] = (
                (str(len(added)) + ' ' + tr('itens adicionados à fila'))
                if added
                else tr('Nenhum novo item adicionado à fila.')
            )
            self.optionsChanged.emit()

        elif action == 'resume_interrupted':
            ids = {
                job['id']
                for job in self.jobs
                if job.get('interrupted')
                and job['state'] not in ('Concluído', 'Em andamento', 'Aguardando escolha')
            }
            for job in self.jobs:
                if job['id'] in ids:
                    job['state'] = 'Na fila'
            self.start_queue(ids)
        elif action == 'queue_retry_now':
            self.queue_action('retry', p['id'])
            self.queue_action('resume', p['id'])
        elif action == 'start_queue':
            self.start_queue()
        elif action == 'start_pending_downloads':
            self.start_pending_downloads()
        elif action == 'stop_queue':
            self.stop_queue()
        elif action == 'queue_reorder':
            source = next((job for job in self.jobs if job['id'] == p.get('id')), None)
            target = next(
                (job for job in self.jobs if job['id'] == p.get('target')), None
            )
            if (
                source
                and target
                and source['state'] == 'Na fila'
                and target['state'] == 'Na fila'
                and source['id'] not in self.active
                and target['id'] not in self.active
            ):
                from copy import deepcopy

                before = deepcopy(self.jobs)
                destination = self.jobs.index(target)
                self.jobs.remove(source)
                self.jobs.insert(destination, source)
                self.undo_history.remember(before, 'reorder', [source['id']])
                self.refresh_queue()
                self.save_queue()
        elif action == 'queue_action':
            self.queue_action(p['name'], p.get('id', ''))
        elif action == 'check':
            self.toggle_row(p['model'], p['index'], p['checked'])
        elif action == 'check_all':
            self.clear_music_selection(p['model'])
            for index in range(len(self.models[p['model']].rows)):
                self.toggle_row(p['model'], index, p['checked'], notify=False)
            self.statusChanged.emit()
        elif action == 'catalog_select':
            self.options['selectedCatalog'] = p['index']
            self.optionsChanged.emit()
            record = self.models['catalog'].rows[p['index']]
            if (
                record.get('platform') or record.get('service')
            ) == 'Deezer' and not record.get('release_date'):
                self.run_task(
                    'release_date',
                    {'record': record},
                    lambda result: self.models['catalog'].update(
                        p['index'],
                        release_date=(
                            __import__('metadata').display_release_date(result)
                            if result
                            else ''
                        ),
                    ),
                )
        elif action in ('catalog_add', 'catalog_download'):
            index = int(p.get('index', self.options['selectedCatalog']))
            rows = self.models[p.get('model', 'catalog')].rows
            if not 0 <= index < len(rows):
                return
            record = dict(rows[index])
            if action == 'catalog_download':
                self.choose_download_format(record)
            else:
                self.enqueue(
                    [record['source_url']], overrides=self.music_overrides(record)
                )
        elif action == 'jukebox_add':
            model = p.get('model', 'catalog')
            index = int(p.get('index', self.options['selectedCatalog']))
            if model not in ('catalog', 'playlists'):
                return
            rows = self.models[model].rows
            if not 0 <= index < len(rows):
                return
            self.bridge.enqueueRecord(dict(rows[index]))
            self.notify('Música adicionada à fila de reprodução do Jukebox.')
        elif action == 'compare_results':
            self.comparisonRequested.emit(int(p.get('index', 0)))
        elif action == 'open_url':
            QDesktopServices.openUrl(QUrl(p['url']))
        elif action == 'open_file':
            QDesktopServices.openUrl(QUrl.fromLocalFile(p['path']))
        elif action == 'preview_catalog':
            rows = self.models['catalog'].rows
            index = int(p.get('index', self.options['selectedCatalog']))
            if 0 <= index < len(rows):
                self.preview_catalog_track(dict(rows[index]))
        elif action == 'stop_preview':
            self.stop_preview()
        elif action == 'load_playlist':
            self.run_task(
                'collection',
                {'url': self.options['playlistUrl']},
                self.collection_loaded,
            )
        elif action == 'playlist_add':
            self.enqueue_tracks(
                [
                    row
                    for row in self.collection_filter.visible_rows()
                    if row.get('checked')
                ],
                start=bool(p.get('start')),
            )
        elif action == 'compare_playlist':
            self.run_task(
                'compare_collection',
                {
                    'url': self.options['playlistUrl'],
                    'tracks': self.models['playlists'].rows,
                    'history': self.library.comparison_history(),
                    'queued': self.jobs,
                    'database': str(self.library.path),
                },
                self.collection_compared,
            )
        elif action == 'playlist_missing':
            for i, row in enumerate(self.models['playlists'].rows):
                self.models['playlists'].update(
                    i, checked=row.get('comparison') == 'missing'
                )
        elif action == 'image_paste':
            path = self.clipboard_image_path()
            if path:
                self.accept_files('image', [path])
                return
            clipboard = QGuiApplication.clipboard()
            image = clipboard.image()
            if not image.isNull():
                folder = self.store.path.parent / 'image-preview'
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / ('clipboard-' + uuid.uuid4().hex + '.png')
                if not image.save(str(path), 'PNG'):
                    raise ValueError('Não foi possível abrir este arquivo.')
                self.setOption('imageUrl', '')
                self.options['imageSource'] = str(path)
                self.options['imageOriginalPreview'] = QUrl.fromLocalFile(
                    str(path)
                ).toString()
                self.optionsChanged.emit()
                self.schedule_image_preview()
            elif clipboard.text().strip():
                self.setOption('imageUrl', clipboard.text().strip())
        elif action == 'image_background_pick':
            from PySide6.QtWidgets import QFileDialog

            path, _ = QFileDialog.getOpenFileName(
                None, tr('Imagem de fundo'), '', 'Images (*.png *.jpg *.jpeg *.webp)'
            )
            if path:
                self.setSetting('image_background_image', path)
                self.setSetting('image_background', 'image')
        elif action == 'pick':
            self.pick(p['kind'], include_subfolders=p.get('includeSubfolders', False))
        elif action == 'convert':
            self.convert()
        elif action == 'converter_remove_source':
            sources = list(self.options['converterSources'])
            index = p.get('index', -1)
            if 0 <= index < len(sources) and sources[index] == p.get('source'):
                removed = sources.pop(index)
                self.cancel_task('detect_silence')
                if removed not in sources:
                    self.options['silenceResults'] = [
                        row for row in self.options['silenceResults']
                        if row['source'] != removed
                    ]
                self.setOption('converterSources', sources)
        elif action == 'detect_silence':
            if not self.options['converterSources']:
                raise ValueError('Escolha um arquivo para analisar.')
            self.run_task(
                action,
                {'sources': self.options['converterSources']},
                lambda rows: self.setOption('silenceResults', rows),
            )
        elif action == 'effects_play_pause':
            if self.player.active and self.preview_kind == 'effects':
                self.options['position'] = self.player.position_snapshot()
                self.player.stop()
                self.preview_timer.stop()
                for tail in self.effects_tails:
                    tail.stop()
                self.effects_tails = []
                self.options.update(previewActive=False, effectsPaused=True)
                self.optionsChanged.emit()
            else:
                if self.options['position'] >= self.options['duration']:
                    self.options['position'] = 0
                self.last_preview_processed = True
                self.effects_transport = True
                if self.bridge.state.get('playing') and not self.bridge.state.get(
                    'paused'
                ):
                    self.bridge.playPause()
                self.play_effects_preview()
        elif action == 'effects_stop':
            if self.preview_kind == 'effects':
                self.stop_preview()
            self.options.update(position=0, effectsPaused=False)
            self.optionsChanged.emit()
        elif action == 'effects_skip':
            self.setOption(
                'position',
                max(
                    0,
                    min(
                        self.options['duration'],
                        self.options['position'] + float(p.get('seconds', 0)),
                    ),
                ),
            )
        elif action == 'effects_preview':
            processed = p.get('processed', True)
            if (
                self.player.active
                and self.preview_kind == 'effects'
                and self.last_preview_processed == processed
            ):
                self.stop_preview()
            else:
                self.last_preview_processed = processed
                self.play_effects_preview()
        elif action == 'effects_export':
            self.export_effects()
        elif action in ('image_preview', 'image_export'):
            if (
                action == 'image_preview'
                and self.options.get('imageUrl')
                and not self.settings.get('image_remove_background')
                and not __import__('image_output').has_image_edits(self.image_options())
            ):
                self.dispatch(
                    'preview_images',
                    {'url': self.options['imageUrl'].strip(), 'embedded': True},
                )
                return
            if action == 'image_preview':
                self.cancel_task('image_gallery_manifest')
                self.cancel_task('image_gallery_thumbnail')
                self.options.update(
                    imageGallery=[],
                    imageGalleryToken='',
                    imageGallerySource='',
                    imageGalleryEmbedded=True,
                )
                self.optionsChanged.emit()
            if not self.options['imageSource']:
                if action == 'image_preview':
                    if not self.options['imageUrl'].strip():
                        raise ValueError(
                            'Escolha um arquivo ou informe um link de imagem.'
                        )
                    self.run_task(
                        action,
                        {'source': self.options['imageUrl'].strip()},
                        self.image_result,
                    )
                    return
                added = self.enqueue(
                    [self.options['imageUrl']],
                    overrides={
                        'mode': 'photos',
                        'playlist': False,
                        'social_best_quality': False,
                        'simple_download_ui': False,
                    },
                    start=True,
                )
                for job in added:
                    job['ui_operation'] = 'image_export'
                    if job['id'] in self.active:
                        self.active[job['id']]['operation'] = 'image_export'
                self.statusChanged.emit()
            else:
                self.run_task(
                    action, {'source': self.options['imageSource']}, self.image_result
                )
        elif action == 'app_update_download':

            def downloaded(result):
                if result.get('installer'):
                    self.confirm(
                        'Atualização do ONDA',
                        tr('Instalar atualização agora?'),
                        lambda: QDesktopServices.openUrl(
                            QUrl.fromLocalFile(result['installer'])
                        ),
                    )
                else:
                    self.show_result(result)

            self.run_task(action, {}, downloaded)
        elif action == 'audio_identify_name':
            self.identify_metadata_names()
        elif action == 'audio_identify':
            sources = list(self.options['metadataSources'])
            if len(sources) != 1:
                return

            def identified(fields):
                if sources != self.options['metadataSources']:
                    return
                if not fields:
                    self.message.emit(
                        tr('Identificar pelo áudio'),
                        tr('Nenhuma gravação correspondente foi encontrada.'),
                    )
                    return
                cover = fields.get('cover') or fields.get('cover_url') or ''
                identity = 'acoustid:' + str(
                    fields.get('_recording_id') or uuid.uuid4().hex
                )
                row = dict(
                    fields,
                    id=identity,
                    source_url=identity,
                    cover_url=cover,
                    platform='AcoustID / MusicBrainz',
                )

                def selected(reply):
                    if (
                        reply.get('selected_id') == identity
                        and sources == self.options['metadataSources']
                    ):
                        from audio_library import FIELDS

                        self.options['metadata'].update(
                            {
                                key: value
                                for key, value in fields.items()
                                if key in FIELDS
                            }
                        )
                        if cover:
                            self.options.update(
                                metadataCover=cover,
                                metadataCoverUrl=cover,
                                cover_path='',
                            )
                        self.optionsChanged.emit()

                self.present_choice(
                    uuid.uuid4().hex,
                    dict(
                        type='choose_catalog',
                        title=tr('Identificar pelo áudio'),
                        candidates=[row],
                    ),
                    selected,
                )

            self.run_task(action, {'source': sources[0]}, identified)
        elif action == 'metadata_copy':
            self.copy_metadata_tags()
        elif action == 'metadata_paste':
            self.paste_metadata_tags()
        elif action == 'audio_edit':
            self.edit_audio()
        elif action == 'metadata_batch_artwork':
            self.metadata_batch_artwork(str(p.get('source', '')))
        elif action == 'metadata_batch_cover':
            self.metadata_batch_cover_action(p)
        elif action == 'metadata_batch_edit':
            self.edit_metadata_batch(p)
        elif action == 'metadata_batch_paste':
            self.paste_metadata_batch(p)
        elif action == 'metadata_batch_remove_cover':
            self.stage_selected_batch_covers(self.metadata_batch_targets(p))
        elif action == 'metadata_batch_clear_paste':
            self._metadata_batch_transfer = None
            self.options['metadataBatchClipboardFields'] = {}
            self.options['metadataBatchClipboardSources'] = []
            self.setOption('metadataBatchPaste', False)
        elif action.startswith('metadata_batch_'):
            self.metadata_batch_file_action(action, p)
        elif action == 'metadata_undo':
            if self.choice or any(
                key in self.tasks for key in ('audio_edit', 'metadata_changes_preview')
            ):
                raise ValueError('Aguarde a edição atual terminar antes de desfazer.')

            def undone(result):
                self.options['metadataUndoAvailable'] = __import__(
                    'metadata_undo'
                ).available()
                self.optionsChanged.emit()
                self.show_result(result)
                if self.options['metadataSources']:
                    self.accept_files('metadata', self.options['metadataSources'])

            self.run_task('metadata_undo', {}, undone)
        elif action == 'metadata_preview':
            source = self.options['metadataSources'][0]
            normalized = p.get('normalized', False)
            if (
                self.player.active
                and self.preview_kind == 'metadata'
                and self.options['previewProcessed'] == normalized
            ):
                self.stop_preview()
            elif normalized:
                self.stop_preview()
                self.run_task(
                    'normalize_preview',
                    {'source': source},
                    lambda result: self.start_preview(
                        result['path'], 'metadata', processed=True, duration=20
                    ),
                )
            else:
                self.start_preview(source, 'metadata', processed=False, duration=20)
        elif action == 'crop_cover':
            if self.options['cover_path']:
                self.cropRequested.emit()
        elif action == 'apply_cover_crop':
            self.run_task(
                'cover_crop',
                dict(p, source=self.options['cover_path']),
                self.cover_cropped,
            )
        elif action == 'undo_cover':
            self.options['cover_path'] = ''
            self.options['metadataCover'] = self.options.get('originalCover', '')
            self.options['metadataCoverUrl'] = ''
            self.optionsChanged.emit()
        elif action == 'reset_selected':
            for key in p.get('keys', []):
                if key in self.defaults:
                    self.setSetting(key, self.defaults[key])
        elif action == 'check_matches':
            self.run_task(
                'check_matches',
                {
                    'tracks': [
                        row
                        for row in self.models['playlists'].rows
                        if row.get('checked')
                    ]
                },
                self.matches_checked,
            )
        elif action == 'update_playlist':
            self.update_playlist()
        elif action in ('history_edit', 'queue_edit'):
            sources = []
            if action == 'history_edit':
                rows = self.models['history'].rows
                selected = [row for row in rows if row.get('checked')]
                sources = (
                    [row['path'] for row in selected]
                    if len(selected) > 1 or 'index' not in p
                    else [rows[p['index']]['path']]
                )
            else:
                selected = (
                    [job for job in self.jobs if job['id'] == p.get('id')]
                    if p.get('id')
                    else [job for job in self.jobs if job.get('checked')]
                )
                for job in selected:
                    if job['id'] in self.active:
                        continue
                    sources.extend(job.get('output_files', []))
                    if not job.get('output_files'):
                        saved = self.library.find_duplicate(job['url'], job['mode'])
                        if saved:
                            sources.append(saved)
            sources = list(
                dict.fromkeys(
                    str(Path(path).resolve())
                    for path in sources
                    if Path(path).is_file()
                    and Path(path).suffix.lower()
                    in (
                        '.mp3',
                        '.flac',
                        '.m4a',
                        '.ogg',
                        '.opus',
                        '.wav',
                        '.aac',
                        '.wma',
                        '.aiff',
                        '.aif',
                    )
                )
            )
            if sources:
                self.accept_files('metadata', sources)
                self.selectPage('metadata')
            else:
                self.notify('Escolha um arquivo de áudio.')
        elif action == 'history_effects':
            self.accept_files(
                'effects', [self.models['history'].rows[p['index']]['path']]
            )
            self.selectPage('effects')
        elif action == 'history_retry':
            row = self.models['history'].rows[p['index']]
            self.enqueue(
                [row['source']], overrides={'mode': row.get('mode', 'mp3')}, start=True
            )
        elif action == 'failure_action':
            job = next((j for j in self.jobs if j['id'] == p.get('id')), None)
            if job:
                from download_feedback import failure_advice

                cause, action = failure_advice(job.get('last_error', ''))
                if action == 'Tentar novamente':
                    job['state'] = 'Na fila'
                    self.refresh_queue()
                    self.save_queue()
                    self.start_queue({job['id']})
                elif action == 'Atualizar link':
                    from PySide6.QtWidgets import QInputDialog
                    from engine import validate_url

                    url, accepted = QInputDialog.getText(
                        None,
                        tr('Atualizar link'),
                        tr('Cole o link atualizado.'),
                        text=job.get('url', ''),
                    )
                    if accepted and url.strip():
                        url = validate_url(url.strip())
                        job.update(
                            url=url,
                            display_name=url,
                            state='Na fila',
                            last_error='',
                            percent=0,
                        )
                        for key in (
                            'queue_info',
                            'catalog_record',
                            'selected_catalog_url',
                        ):
                            job.pop(key, None)
                        self.refresh_queue()
                        self.save_queue()
                        self.start_queue({job['id']})
                else:
                    QDesktopServices.openUrl(QUrl(job.get('url', '')))
        elif action == 'history_remove':
            identity = p.get('id')
            if identity is not None:
                self.removed_history = self.library.remove_history(identity)
                self.history_undo_timer.start()
                self.setOption('historyUndo', bool(self.removed_history))
                self.refresh_history()
        elif action == 'history_undo':
            if self.removed_history and self.history_undo_timer.isActive():
                self.library.restore_history(self.removed_history)
                self.refresh_history()
            self.expire_history_undo()
        elif action == 'history_preview':
            rows = self.library.history(kind='Imagens')
            row = next((r for r in rows if r['id'] == p.get('id')), None)
            if row:
                self.open_image_gallery(rows, row)
        elif action == 'download_preview':
            job = next((j for j in self.jobs if j['id'] == p.get('id')), None)
            if job:
                paths = self.download_images(job)
                if paths:
                    self.local_gallery(
                        [
                            dict(
                                path=path,
                                url=QUrl.fromLocalFile(path).toString(),
                                name=Path(path).name,
                            )
                            for path in paths
                        ],
                        0,
                    )
                else:
                    self.notify('Nenhuma imagem disponível para prévia.')
        elif action == 'share_image':
            from PySide6.QtCore import QMimeData
            from PySide6.QtGui import QImageReader

            path = Path(p.get('path', ''))
            if not path.is_file():
                raise ValueError('Não foi possível abrir este arquivo.')
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(path))])
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            picture = reader.read()
            if not picture.isNull():
                mime.setImageData(picture)
            QGuiApplication.clipboard().setMimeData(mime)
            self.notify('Imagem copiada. Cole no aplicativo para compartilhar.')
        elif action == 'history_clear':
            self.confirm(
                'Limpar histórico',
                'Limpar o histórico? Os arquivos serão preservados.',
                self.clear_history,
            )
        elif action in (
            'export_playlist',
            'import_playlist',
            'export_settings',
            'import_settings',
            'restore_settings',
            'export_history',
        ):
            self.settings_file_action(action)
        elif action == 'save_credentials':
            self.credentials.save(
                self.settings['spotify_client_id'],
                self.settings['spotify_client_secret'],
            )
            self.saved_credentials = (
                self.settings['spotify_client_id'],
                self.settings['spotify_client_secret'],
            )
            self.statusChanged.emit()
            self.notify('Credenciais salvas neste computador.')
        elif action == 'forget_credentials':
            self.credentials.forget()
            self.saved_credentials = ('', '')
            self.settings.update(spotify_client_id='', spotify_client_secret='')
            self.persist()
            self.settingsChanged.emit()
            self.statusChanged.emit()
        elif action == 'spotify_developers':
            QDesktopServices.openUrl(QUrl('https://developer.spotify.com/dashboard'))
        elif action == 'spotify_playlists':
            self.load_spotify_playlists(bool(p.get('more')))
        elif action in (
            'spotify_playlist_open',
            'spotify_playlist_playback',
            'spotify_playlist_download',
            'spotify_playlist_add',
        ):
            row = next(
                (
                    row
                    for row in self.options['spotifyPlaylists']
                    if row['id'] == p.get('id')
                ),
                None,
            )
            if row is None:
                return
            url = row['source_url']
            self.setOption('playlistUrl', url)

            def loaded(result):
                self.collection_loaded(result)
                self.setOption('spotifyPlaylistsVisible', False)
                tracks = result.get('tracks', [])
                if action == 'spotify_playlist_playback':
                    start = len(self.bridge.playlist)
                    added = self.bridge.enqueueRecords(
                        [
                            dict(
                                track,
                                _queue_collection=result.get(
                                    'title', 'Playlist Spotify'
                                ),
                            )
                            for track in tracks
                        ]
                    )
                    if added:
                        self.bridge.playQueued(start)
                    self.selectPage('jukebox')
                elif action in ('spotify_playlist_download', 'spotify_playlist_add'):
                    self.enqueue_tracks(
                        tracks, start=action == 'spotify_playlist_download'
                    )

            self.run_task('collection', {'url': url}, loaded)
        elif action == 'playlist_playback':
            visible = list(self.collection_filter.visible_rows())
            selected = [row for row in visible if row.get('checked')]
            tracks = [dict(row) for row in (selected or visible)]
            if not tracks:
                self.notify('Nenhuma música encontrada.')
                return
            start = len(self.bridge.playlist)
            added = self.bridge.enqueueRecords(
                [
                    dict(
                        track,
                        _queue_collection=self.options.get('playlistTitle', 'Playlist'),
                    )
                    for track in tracks
                ]
            )
            if added:
                self.bridge.playQueued(start)
            self.selectPage('jukebox')
        elif action == 'spotify_connect':
            if not self.settings.get('spotify_client_id', '').strip():
                self.notify('Informe o Client ID do Spotify.')
                return
            if self.account is None:
                self._init_spotify_account()
                self.title_lookup.spotify_account = self.account

            def connected(result):
                self.show_result(result)
                if self.spotify_connected and self._page == 'playlists':
                    self.load_spotify_playlists()

            self.run_task(action, {}, connected)
        elif action == 'spotify_disconnect':
            self.cancel_task('spotify_playlists')
            if self.account is not None:
                self.account.disconnect()
            self.options.update(
                spotifyPlaylists=[],
                spotifyPlaylistsLoaded=False,
                spotifyPlaylistsNext=-1,
            )
            self.optionsChanged.emit()
            self.statusChanged.emit()
        elif action == 'logs':
            self.message.emit(
                tr('Detalhes'), '\n'.join(self.logs[-200:]) or tr('Sem registros.')
            )
        elif action == 'failures':
            self.message.emit(
                tr('Falhas da fila'),
                '\n'.join(
                    job.get('display_name', job['url'])
                    + ': '
                    + error_text(job.get('last_error', ''))
                    for job in self.jobs
                    if job['state'] == 'Falhou'
                )
                or tr('Nenhuma falha.'),
            )
        elif action == 'reset_tab_order':
            self.setSetting('tab_order', self.defaults['tab_order'])
            self.setSetting('tab_group_order', self.defaults['tab_group_order'])
        elif action == 'tab_group_move':
            values = list(self.settings['tab_group_order'])
            key = p.get('key')
            if key in values:
                source = values.index(key)
                target = source + int(p['direction'])
                if 0 <= target < len(values):
                    values[source], values[target] = values[target], values[source]
                    self.setSetting('tab_group_order', values)
        elif action == 'toggle_tab':
            values = list(self.hiddenTabs)
            key = p['key']
            if key in ('catalog', 'downloads', 'queue'):
                return
            if key in values:
                values.remove(key)
            else:
                values.append(key)
            self.setSetting('hidden_tabs', values)
        elif action == 'tab_move':
            values = list(self.settings['tab_order'])
            keys = next((keys for label, keys in TAB_GROUPS if p['key'] in keys), ())
            positions = [index for index, key in enumerate(values) if key in keys]
            if p['key'] in values and values.index(p['key']) in positions:
                offset = positions.index(values.index(p['key']))
                target = offset + int(p['direction'])
                if 0 <= target < len(positions):
                    source, destination = positions[offset], positions[target]
                    values[source], values[destination] = (
                        values[destination],
                        values[source],
                    )
                    self.setSetting('tab_order', values)
        elif action == 'shortcuts_reset':
            self.setSetting('shortcut_keys', '{}')
        elif action == 'shortcut_reset':
            from shortcut_options import validate_overrides

            values = json.loads(self.settings.get('shortcut_keys', '{}'))
            values.pop(p['key'], None)
            self.setSetting('shortcut_keys', json.dumps(validate_overrides(values)))
        elif action == 'shortcut_set':
            from shortcut_options import validate_overrides

            values = json.loads(self.settings.get('shortcut_keys', '{}'))
            sequence = p['sequence']
            sequence = (
                sequence
                if sequence.startswith('<') or not sequence
                else '<'
                + sequence.replace('Ctrl+', 'Control-')
                .replace('Alt+', 'Alt-')
                .replace('Shift+', 'Shift-')
                .replace('Enter', 'Return')
                .replace(',', 'comma')
                + '>'
            )
            values[p['key']] = sequence
            self.setSetting('shortcut_keys', json.dumps(validate_overrides(values)))
        elif action in ('cache_report', 'cache_remove'):
            from playback_cache_budget import model_paths

            background = action == 'cache_report' and p.get('background') is True
            overrides = {key: value for key, value in p.items() if key != 'background'}
            protected = model_paths(
                list(self.bridge._prepared.values()) + [self.bridge.model]
            )

            def cache_updated(result):
                if action == 'cache_remove':
                    self.notify(result.get('message', ''))
                    self.dispatch('cache_report', {})
                else:
                    self.setOption('cacheReport', result)

            models = list(self.bridge._prepared.values()) + [self.bridge.model]
            models += [
                dict(row.get('prepared_cache') or {}, media_title=row.get('title', ''))
                for row in self.bridge.playlist
                if row.get('prepared_cache')
            ]
            self.run_task(
                action,
                dict(_protected_cache=protected, _cache_models=models, **overrides),
                cache_updated,
                background=background,
            )
        elif action in (
            'cache_info',
            'cache_clear',
            'prepare_tools',
            'verify_tools',
            'tools_status',
            'app_update',
            'update_tools',
        ):
            if action == 'cache_clear' and self.cache_blocking_operations():
                labels = self.cache_blocking_operations()
                self.present_choice(
                    uuid.uuid4().hex,
                    {
                        'type': 'confirm',
                        'title': tr('Operações em andamento'),
                        'confirm_label': 'Parar operações e continuar',
                        'message': 'Para limpar o cache, estas operações precisam encerrar:\n\n'
                        + '\n'.join('• ' + label for label in labels)
                        + '\n\nOs downloads ativos serão pausados e poderão ser retomados.',
                    },
                    lambda reply: (
                        self.stop_operations_for_cache() if reply.get('yes') else None
                    ),
                )
                return
            if action == 'cache_clear' and not p.get('confirmed'):
                size = (self.options.get('cacheReport') or {}).get('removable_bytes')
                text = 'A música atual, as próximas preparadas e as últimas músicas ouvidas serão preservadas. Os áudios removidos precisarão ser preparados novamente.'
                if size is not None:
                    text = f'Até {size/1048576:.1f} MB podem ser liberados.\n\n' + text
                self.confirm(
                    'Limpar arquivos dispensáveis',
                    text,
                    lambda: self.dispatch('cache_clear', {'confirmed': True}),
                )
                return

            def completed(result):
                if action == 'prepare_tools':
                    self.setSetting('ffmpeg', result)
                elif action in ('verify_tools', 'tools_status', 'update_tools'):
                    self.setOption('toolStatus', result.get('message', ''))
                    self.setOption(
                        'toolReport',
                        result.get('display')
                        or __import__('tool_status').display(
                            result.get('report') or {}
                        ),
                    )
                else:
                    self.show_result(result, notification=False)
                    if action == 'cache_clear':
                        self.dispatch('cache_report', {})

            from playback_cache_budget import model_paths

            protected = model_paths(
                list(self.bridge._prepared.values()) + [self.bridge.model]
            )
            self.run_task(
                action,
                {'_protected_cache': protected},
                completed,
                background=action == 'tools_status',
            )
        else:
            raise ValueError('Ação desconhecida: ' + action)

    @Slot(str, result=str)
    def taskLabel(self, key):
        labels = {
            'image_gallery_manifest': 'Consulta das imagens',
            'image_gallery_thumbnail': 'Carregamento da imagem',
            'collection': 'Carregamento da playlist',
            'search': 'Pesquisa',
            'catalog_preview': 'Ouvir prévia',
            'compare_collection': 'Conferência de arquivos locais',
            'check_matches': 'Conferência de versões',
            'release_date': 'Data de lançamento',
            'convert': 'Conversão',
            'probe': 'Leitura do áudio',
            'audio_read': 'Leitura dos metadados',
            'metadata_batch_read': 'Leitura dos metadados',
            'card_details': 'Carregamento de capas e metadados',
            'history_details': 'Carregamento de detalhes do histórico',
            'effects_collection': 'Carregamento da lista para reprodução',
            'effects_info': 'Leitura do arquivo de áudio',
            'effects_load': 'Preparação do áudio',
            'playback_input': 'Pesquisa para reprodução',
            'audio_tags_copy': 'Copiar tags',
            'audio_name_search': 'Identificar pelo nome',
            'audio_name_details': 'Consulta dos metadados selecionados',
            'audio_edit': 'Edição dos metadados',
            'metadata_changes_preview': 'Prévia das alterações',
            'metadata_undo': 'Desfazer última edição',
            'cache_report': 'Detalhamento do cache',
            'cache_remove': 'Remover cache da música',
            'normalize_preview': 'Prévia normalizada',
            'cover_crop': 'Ajuste da capa',
            'image_preview': 'Prévia da imagem',
            'image_export': 'Exportação da imagem',
            'spotify_connect': 'Conexão com Spotify',
            'spotify_playlists': 'Playlists do Spotify',
            'prepare_tools': 'Preparação das ferramentas',
            'verify_tools': 'Verificação das ferramentas',
            'app_update': 'Verificação de atualização',
            'app_update_download': 'Baixando atualização do ONDA',
            'update_tools': 'Atualização das ferramentas',
            'cache_info': 'Consulta ao cache',
            'cache_clear': 'Limpeza do cache',
        }
        label = tr(labels.get(key, 'Operação em andamento'))
        return label[:1].lower() + label[1:]

    @Slot(str, str, result=bool)
    def queueActionEnabled(self, action, identity):
        from workflow_status import can_act

        if identity:
            job = self.job_by_id(identity)
            return job is not None and can_act(job['state'], action)
        return any(
            can_act(job['state'], action)
            for job in self.jobs
            if job.get('checked')
        )

    @Slot(str, result=str)
    def preparationAdvice(self, message):
        from download_feedback import failure_advice

        return tr(failure_advice(message)[0])

    @Slot(str, result=str)
    def workflowLabel(self, state):
        from workflow_status import label

        return tr(label(state))

    @Slot(str, result=str)
    def pageLabel(self, key):
        return tr(PAGES.get(key, key))

    @Property('QVariantList', notify=shortcutFieldsChanged)
    def shortcutFields(self):
        from shortcut_options import PRIMARY, load_overrides, display_shortcut

        names = {
            'next': 'Próxima aba',
            'previous': 'Aba anterior',
            'links': 'Links',
            'queue': 'Downloads',
            'history': 'Histórico',
            'search': 'Pesquisar',
            'download': 'Baixar agora',
            'add': 'Adicionar à fila',
            'start': 'Baixar pendentes',
            'stop': 'Parar downloads',
            'settings': 'Configurações',
            'metadata': 'Metadados',
            'help': 'Atalhos',
            'retry': 'Tentar novamente',
            'up': 'Subir',
            'down': 'Descer',
            'prioritize': 'Priorizar',
            'folder': 'Abrir pasta',
            'clear': 'Limpar fila',
            'log': 'Detalhes',
            'failures': 'Falhas',
            'view': 'Alternar visualização',
            'select-all': 'Selecionar todas',
            'scroll-up': 'Rolar para cima',
            'scroll-down': 'Rolar para baixo',
        }
        values = load_overrides(self.settings.get('shortcut_keys', '{}'))
        return [
            {
                'key': key,
                'label': tr(
                    names.get(
                        key, 'Abrir aba ' + key[4:] if key.startswith('tab:') else key
                    )
                ),
                'sequence': display_shortcut(values.get(key, default)),
            }
            for key, default in PRIMARY.items()
        ]

    def searched(self, result):
        self.options['catalogSearched'] = True
        self.catalog_records = result.get('tracks', [])
        self.filter_catalog()
        self.notify(str(len(self.catalog_records)) + ' ' + tr('resultados'))

    def filter_catalog(self):
        rows = getattr(self, 'catalog_records', [])
        for option, key in (
            ('filterArtist', 'artists'),
            ('filterAlbum', 'album'),
            ('filterVersion', 'title'),
        ):
            query = str(self.options.get(option, '')).casefold().strip()
            if query:
                rows = [
                    row for row in rows if query in str(row.get(key, '')).casefold()
                ]
        self.models['catalog'].replace(
            [self.decorate_record(row, index) for index, row in enumerate(rows)]
        )
        self.options['selectedCatalog'] = -1
        self.optionsChanged.emit()

    def record_name(self, record):
        return ' - '.join(
            filter(
                None, [', '.join(record.get('artists', [])), record.get('title', '')]
            )
        )

    def collection_loaded(self, result):
        self.options['collectionKind'] = result.get('kind', 'playlist')
        self.collection_filter.collection_kind = self.options['collectionKind']
        self.collection_filter.collection_date = (
            str(result.get('release_date') or '')
            if self.options['collectionKind'] == 'album'
            else str(result.get('created_at') or result.get('creation_date') or '')
        )
        self.options['collectionDate'] = self.collection_filter.collection_date
        self.collection_filter.setFilters('', '', '')
        self.setOption('collectionCoverage', result.get('coverage_summary', ''))
        self.setOption('collectionReference', '')
        self.options['playlistTitle'] = result.get('title', '')
        self.options['collectionSubtitle'] = result.get('subtitle') or ''
        self.options['collectionCover'] = result.get('cover_url') or ''
        self.options['loadedPlaylistUrl'] = result.get(
            '_collection_url', self.options['playlistUrl']
        )
        self.optionsChanged.emit()
        self.models['playlists'].replace(
            [
                dict(self.decorate_record(row, index), checked=True)
                for index, row in enumerate(result.get('tracks', []))
            ]
        )
        self.notify(
            result.get('note')
            or str(self.models['playlists'].count) + ' ' + tr('faixas')
        )

    def effects_input_loaded(self, result):
        if not result.get('is_collection'):
            self.setOption('effectsResults', result.get('tracks', []))
            return
        self.setOption('effectsResults', [])

        def loaded(rows):
            self.options['effectsQueue'].extend(rows)
            self.optionsChanged.emit()
            errors = [row['error'] for row in rows if row.get('error')]
            self.notify(
                (
                    errors[0]
                    if errors
                    else tr('{count} músicas adicionadas à fila.').replace(
                        '{count}', str(len(rows))
                    )
                ),
                error=bool(errors),
            )

        self.run_task(
            'effects_collection', {'tracks': result.get('tracks', [])}, loaded
        )

    def folder_library_action(self, action, params):
        if action in ('folder_library_receive', 'folder_library_stop_receive', 'folder_library_decline'):
            server = self.remote_control.server
            if server is None:
                return
            destination = None
            if action == 'folder_library_receive':
                from PySide6.QtWidgets import QFileDialog

                folder = QFileDialog.getExistingDirectory(None, tr('Escolher pasta para receber do Android'))
                if not folder or server is not self.remote_control.server:
                    return
                destination = Path(folder).resolve()
            with server.lock:
                request = server.library_sharing.upload()
                if action != 'folder_library_stop_receive':
                    if not request or request['id'] != params.get('id') or request['state'] != 'waiting':
                        return
                    request['state'] = 'accepted' if destination else 'declined'
                elif request:
                    request['state'] = 'declined'
                server.library_destination = destination
                server.library_receive_status = 'Aguardando envio' if destination else 'Envio recusado' if action == 'folder_library_decline' else ''
            self.setOption('folderLibraryReceiveFolder', str(destination) if destination else '')
            return
        if action == 'folder_library_play':
            self.selectPage('jukebox')
            self.bridge.openFile(QUrl.fromLocalFile(params['path']))
            return
        if action == 'folder_library_enqueue':
            self.bridge.enqueueFiles([QUrl.fromLocalFile(params['path'])])
            return
        if action == 'folder_library_open_folder':
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(params['path']).parent)))
            return
        if action == 'folder_library_edit':
            self.selectPage('metadata')
            self.accept_files('metadata', [params['path']])
            return
        if action == 'folder_library_share':
            server = self.remote_control.server
            target = params.get('device')
            if server is None:
                raise ValueError('Dispositivo indisponível.')
            with server.lock:
                if target not in server.library_sharing.active_peers():
                    raise ValueError('Dispositivo indisponível.')
            available = {row['path'] for row in self.options.get('folderLibraryRows', [])}
            paths = list(dict.fromkeys(params.get('paths', [])))
            if not 1 <= len(paths) <= 100 or any(path not in available for path in paths):
                raise ValueError('Selecione entre 1 e 100 faixas da biblioteca.')

            def publish(files):
                if self.remote_control.server is server and not server.revoked:
                    import secrets
                    from folder_library import SHARE_LIFETIME

                    with server.lock:
                        if target not in server.library_sharing.active_peers():
                            server.library_send_status = 'Dispositivo indisponível.'
                            return
                        server.library_files = files
                        server.library_sent.clear()
                        server.library_offer_id = secrets.token_hex(16)
                        server.library_sharing.target = target
                        server.library_sharing.outgoing_accepted = False
                        server.library_sharing.outgoing_deadline = time.monotonic() + SHARE_LIFETIME
                        server.library_send_status = 'Aguardando recebimento'

            with server.lock:
                server.library_files = {}
                server.library_sent.clear()
                server.library_sharing.target = ''
                server.library_send_status = 'Preparando envio'
            self.run_task('folder_library_transfer', {'paths': paths}, publish)
            return
        if action == 'folder_library_clear_share':
            server = self.remote_control.server
            self.cancel_task('folder_library_transfer')
            if server is not None:
                with server.lock:
                    server.library_files = {}
                    server.library_sent.clear()
                    server.library_sharing.target = ''
                    server.library_send_status = 'Envio cancelado'
            return

        path = self.store.path.with_name('folder-library.json')
        folders = json.loads(path.read_text(encoding='utf8')) if path.exists() else []
        if action == 'folder_library_add':
            if 'folders' in params:
                incoming = params['folders']
            else:
                from PySide6.QtWidgets import QFileDialog

                folder = QFileDialog.getExistingDirectory(None, tr('Abrir pasta'))
                if not folder:
                    return
                incoming = [folder]
            known = {os.path.normcase(os.path.realpath(folder)) for folder in folders}
            added = False
            for folder in incoming:
                if not Path(folder).is_dir():
                    continue
                key = os.path.normcase(os.path.realpath(folder))
                if key not in known:
                    known.add(key)
                    folders.append(folder)
                    added = True
            if added:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(folders), encoding='utf8')
        elif action == 'folder_library_remove':
            folders = [folder for folder in folders if folder != params.get('folder')]
            path.write_text(json.dumps(folders), encoding='utf8')
        self.setOption('folderLibraryFolders', folders)
        self.run_task(
            'folder_library_scan', {
                'folders': folders,
                'index_directory': str(path.with_name('folder-library-index')),
                'refresh': action == 'folder_library_reload' and not params.get('cached', False),
            },
            lambda rows: self.setOption('folderLibraryRows', rows),
        )

    def flush_card_details(self):
        if self.closed or 'card_details' in self.tasks or not self.card_requests:
            return
        batch = []
        for key in list(self.card_requests)[:8]:
            batch.append(self.card_requests.pop(key))

        def loaded(rows):
            records_by_model = {}
            for row in rows:
                records_by_model.setdefault(row['model'], {})[row['source']] = row['record']

            for key, updates in records_by_model.items():
                if key in self.models:
                    model = self.models[key]
                    for i, old in enumerate(model.rows):
                        record = updates.get(old.get('source_url'))
                        if record is not None:
                            values = self.decorate_record(record, i)
                            values['checked'] = old.get('checked', False)
                            model.update(i, **values)
                    if key == 'catalog':
                        self.catalog_records = [
                            dict(old, **updates[old['source_url']])
                            if old.get('source_url') in updates else old
                            for old in getattr(self, 'catalog_records', [])
                        ]
                elif key == 'jukeboxSearch':
                    self.bridge.records = [
                        dict(old, **updates[old['source_url']])
                        if old.get('source_url') in updates else old
                        for old in self.bridge.records
                    ]
                    self.bridge.refreshSearchResults()
                else:
                    records = [
                        dict(old, **updates[old['source_url']])
                        if old.get('source_url') in updates else old
                        for old in self.options.get(key, [])
                    ]
                    self.setOption(key, records)

        self.run_task('card_details', {'requests': batch}, loaded, background=True)

    def collection_compared(self, result):
        self.options['comparison'] = result
        self.optionsChanged.emit()
        for index, row in enumerate(result.get('items', result.get('tracks', []))):
            if index < len(self.models['playlists'].rows):
                self.models['playlists'].update(
                    index, comparison=row.get('state', 'review')
                )
        counts = result.get('counts', {})
        labels = {
            'present': 'Já disponíveis',
            'missing': 'Ausentes',
            'review': 'Precisam de revisão',
            'queued': 'Já na fila',
        }
        lines = [
            tr(label) + ': ' + str(counts.get(key, 0)) for key, label in labels.items()
        ]
        if result.get('has_previous'):
            lines.extend(
                [
                    tr('Adicionadas à playlist')
                    + ': '
                    + str(result.get('new_count', 0)),
                    tr('Removidas da playlist')
                    + ': '
                    + str(result.get('removed_count', 0)),
                ]
            )
        self.notify('Conferência concluída.')
        if self.settings.get('notifications_enabled', True):
            self.message.emit(tr('Conferência de arquivos locais'), '\n'.join(lines))

    def refresh_history(self):
        self.image_history_by_source = None
        from datetime import datetime

        selected = {
            row['id'] for row in self.models['history'].rows if row.get('checked')
        }
        self.cancel_task('history_details')
        self.history_requests.clear()
        self.history_requested.clear()
        self.history_timer.stop()
        rows = self.library.history(
            self.options.get('historyQuery', ''),
            self.options.get('historyKind', 'Todos'),
        )
        from platform_info import platform_info, history_kind

        for row in rows:
            row.update(platform_info(row.get('source', '')))
            row['is_image'] = (
                history_kind(row.get('mode', ''), row.get('path', '')) == 'Imagens'
            )
            if row['is_image']:
                row['cover_url'] = QUrl.fromLocalFile(row['path']).toString()
            if row['id'] in selected:
                row['checked'] = True
            try:
                row['date_display'] = (
                    datetime.fromisoformat(row['date'])
                    .astimezone()
                    .strftime('%d/%m/%Y %H:%M')
                )
            except (ValueError, TypeError):
                row['date_display'] = row['date']
        self.models['history'].replace(rows)

    def refresh_history_after_write(self):
        if self.currentPage == 'history':
            self.refresh_history()
        else:
            self.image_history_by_source = None

    def request_history_details(self, identity):
        if self.currentPage != 'history' or identity in self.history_requested:
            return
        model = self.models['history']
        index = model.index_for_id(identity)
        row = model.rows[index] if index >= 0 else None
        if row is None or row.get('_details_checked'):
            return
        from audio_library import AUDIO_TYPES

        if Path(row['path']).suffix.lower() not in AUDIO_TYPES:
            return
        self.history_requested.add(identity)
        self.history_requests[identity] = dict(row)
        self.history_timer.start()

    def flush_history_details(self):
        if self.closed or 'history_details' in self.tasks or not self.history_requests:
            return
        batch = [
            self.history_requests.pop(key) for key in list(self.history_requests)[:16]
        ]
        self.run_task(
            'history_details',
            {'rows': batch},
            self.history_details_loaded,
            background=True,
        )

    def history_details_loaded(self, rows):
        model = self.models['history']
        for row in rows:
            index = model.index_for_id(row['id'])
            if index >= 0:
                model.update(index, **row, _details_checked=True)

    def expire_history_undo(self):
        self.history_undo_timer.stop()
        self.removed_history = None
        self.setOption('historyUndo', False)

    def online_gallery_loaded(self, result, embedded=False):
        self.options.update(
            imageGallery=result['images'],
            imageGalleryIndex=0,
            imageGalleryToken=result['token'],
            imageGallerySource=result['source_url'],
            imageGalleryEmbedded=embedded,
        )
        if embedded:
            self.options['imagePreview'] = ''
        self.optionsChanged.emit()
        self.load_online_gallery_image()

    def load_online_gallery_image(self):
        token = self.options.get('imageGalleryToken', '')
        index = int(self.options.get('imageGalleryIndex', 0))
        rows = self.options.get('imageGallery', [])
        if not token or not 0 <= index < len(rows):
            return
        self.cancel_task('image_gallery_thumbnail')
        if rows[index].get('url'):
            if self.options.get('imageGalleryEmbedded'):
                self.setOption('imagePreview', rows[index]['url'])
            return
        rows = [dict(row) for row in rows]
        rows[index].pop('error', None)
        self.options['imageGallery'] = rows
        if self.options.get('imageGalleryEmbedded'):
            self.options['imagePreview'] = ''
        self.optionsChanged.emit()

        def loaded(result):
            if token != self.options.get('imageGalleryToken') or index != int(
                self.options.get('imageGalleryIndex', 0)
            ):
                return
            rows = [dict(row) for row in self.options['imageGallery']]
            if result.get('path'):
                rows[index].update(
                    path=result['path'],
                    url=QUrl.fromLocalFile(result['path']).toString(),
                )
            else:
                rows[index]['error'] = result.get(
                    'error', 'Não foi possível abrir este arquivo.'
                )
            self.options['imageGallery'] = rows
            if self.options.get('imageGalleryEmbedded'):
                self.options['imagePreview'] = rows[index].get('url', '')
            self.optionsChanged.emit()

        self.run_task(
            'image_gallery_thumbnail',
            {'token': token, 'index': index},
            loaded,
            background=True,
        )

    def local_gallery(self, images, index):
        self.cancel_task('image_gallery_thumbnail')
        self.options.update(
            imageGallery=images,
            imageGalleryIndex=index,
            imageGalleryToken='',
            imageGallerySource='',
            imageGalleryEmbedded=False,
        )
        self.optionsChanged.emit()

    def open_image_gallery(self, rows, row):
        images = sorted(
            (
                r
                for r in rows
                if r['id'] == row['id']
                or row.get('source')
                and r.get('source') == row['source']
            ),
            key=lambda r: r['id'],
        )
        self.local_gallery(
            [
                dict(
                    path=r['path'],
                    url=QUrl.fromLocalFile(r['path']).toString(),
                    name=r['name'],
                )
                for r in images
            ],
            images.index(row),
        )

    def clear_history(self):
        self.expire_history_undo()
        self.library.clear_history()
        self.refresh_history()

    @Property(int, notify=musicSelectionChanged)
    def musicSelectionRevision(self):
        return self._music_selection_revision

    @staticmethod
    def music_row_key(row, index, model):
        for field in ('id', 'source_url', 'path', 'source'):
            if row.get(field) is not None and row.get(field) != '':
                identity = (field, str(row[field]))
                return (
                    identity + (index,)
                    if model in ('catalog', 'playlists')
                    else identity
                )
        return ('index', index)

    def clear_music_selection(self, model):
        self._music_selections.pop(model, None)
        self._music_anchors.pop(model, None)
        self._music_selection_revision += 1
        self.musicSelectionChanged.emit()

    @Slot(int, str, int, result=bool)
    def musicRowSelected(self, revision, model, index):
        rows = self.models[model].rows
        return (
            0 <= index < len(rows)
            and bool(rows[index].get('checked'))
            and self.music_row_key(rows[index], index, model)
            in self._music_selections.get(model, set())
        )

    @Slot(int, str, result=int)
    def checkedMusicCount(self, revision, model):
        rows = (
            self.collection_filter.visible_rows()
            if model == 'playlists'
            else self.models[model].rows
        )
        return sum(bool(row.get('checked')) for row in rows)

    @Slot(str, int, int)
    def selectMusicRows(self, model, index, modifiers):
        if model not in self.models:
            return
        ctrl = bool(modifiers & Qt.ControlModifier.value)
        shift = bool(modifiers & Qt.ShiftModifier.value)
        if not (ctrl or shift):
            return
        rows = self.models[model].rows
        visible = (
            [
                self.collection_filter.sourceRow(i)
                for i in range(self.collection_filter.count)
            ]
            if model == 'playlists'
            else list(range(len(rows)))
        )
        if not 0 <= index < len(visible):
            return
        keys = [self.music_row_key(rows[i], i, model) for i in visible]
        key = keys[index]
        selected = set(self._music_selections.get(model, set()))
        if shift:
            anchor = self._music_anchors.get(model, key)
            start = keys.index(anchor) if anchor in keys else index
            span = set(keys[min(start, index) : max(start, index) + 1])
            selected = selected | span if ctrl else span
            self._music_anchors[model] = anchor if anchor in keys else key
        else:
            if key in selected:
                selected.remove(key)
            else:
                selected.add(key)
            self._music_anchors[model] = key
        self._music_selections[model] = selected
        for source_index, identity in zip(visible, keys):
            checked = identity in selected
            if bool(rows[source_index].get('checked')) != checked:
                self.toggle_row(model, source_index, checked, notify=False)
        self._music_selection_revision += 1
        self.musicSelectionChanged.emit()
        self.statusChanged.emit()

    def toggle_row(self, model, index, checked, notify=True):
        row = self.models[model].rows[index]
        self.models[model].update(index, checked=checked)
        identity = self.music_row_key(row, index, model)
        selected = self._music_selections.get(model, set())
        if not checked and identity in selected:
            selected.remove(identity)
            self._music_selection_revision += 1
            self.musicSelectionChanged.emit()
        if model in ('queue', 'links'):
            job = self.job_by_id(row['id'])
            if job:
                job['checked'] = checked
            other_name = 'links' if model == 'queue' else 'queue'
            other = self.models[other_name]
            other_index = other.index_for_id(row['id'])
            if other_index >= 0:
                if not checked:
                    self._music_selections.get(other_name, set()).discard(
                        self.music_row_key(
                            other.rows[other_index], other_index, other_name
                        )
                    )
                other.update(other_index, checked=checked)
            if notify:
                self.statusChanged.emit()

    def job_by_id(self, identity):
        if getattr(self, '_jobs_index_source', None) is not self.jobs or getattr(
            self, '_jobs_index_count', -1
        ) != len(self.jobs):
            self._index_jobs()
        return self._jobs_index.get(identity)

    def _index_jobs(self):
        self._jobs_index = {job['id']: job for job in self.jobs}
        self._jobs_index_source = self.jobs
        self._jobs_index_count = len(self.jobs)

    @Slot(bool)
    def selectDownloadSection(self, completed):
        if self.options['queueCompleted'] == completed:
            return
        self.options.update(queueCompleted=completed, queueState='Todos')
        for job in self.jobs:
            job['checked'] = False
        self.clear_music_selection('queue')
        self.clear_music_selection('links')
        self.refresh_queue()

    def refresh_queue(self):
        self._index_jobs()
        query = self.options.get('queueQuery', '').casefold()
        state = self.options.get('queueState', 'Todos')
        completed = self.options['queueCompleted']
        rows, links = [], []
        self._scheduled_pauses = []
        for job in self.jobs:
            if job['state'] == 'Pausado' and job.get('_pause_reason') == 'schedule':
                self._scheduled_pauses.append(job)
            is_link = job.get('ui_origin') == 'links'
            matches = (
                (job['state'] == 'Concluído') == completed
                and (state == 'Todos' or job['state'] == state)
                and (
                    not query
                    or query in (job.get('display_name', '') + ' ' + job['url']).casefold()
                )
            )
            if self._page == 'queue' and not matches and job.get('checked'):
                job['checked'] = False
                key = ('id', job['id'])
                for model in ('queue', 'links'):
                    self._music_selections.get(model, set()).discard(key)
                    if self._music_anchors.get(model) == key:
                        self._music_anchors.pop(model)
            if matches or is_link:
                record = self.queue_record(job)
                if matches:
                    rows.append(record)
                if is_link:
                    links.append(record)
        self.models['queue'].replace(rows)
        self.models['links'].replace(links)
        self.refresh_queue_summary()

    def refresh_queue_summary(self):
        from queue_control import storage_report

        total, unknown, required, low = storage_report(
            self.jobs,
            int(self.settings.get('concurrent_downloads', 1)),
            check_space=False,
        )
        self.options['queueStorage'] = (
            str(round(total / 1048576, 1))
            + ' MB · '
            + str(unknown)
            + ' '
            + tr('sem estimativa')
        )
        self.optionsChanged.emit()
        self.statusChanged.emit()

    def download_images(self, job):
        from platform_info import history_kind

        paths = [
            str(path)
            for path in job.get('output_files', [])
            if history_kind('', path) == 'Imagens'
        ]
        if not paths:
            if getattr(self, 'image_history_by_source', None) is None:
                self.image_history_by_source = {}
                for row in reversed(self.library.history(kind='Imagens')):
                    if row.get('source'):
                        self.image_history_by_source.setdefault(
                            row['source'], []
                        ).append(row['path'])
            paths = self.image_history_by_source.get(job.get('url', ''), [])
        return list(dict.fromkeys(paths))

    @Slot(str, result=bool)
    def queuePlaybackEnabled(self, identity):
        job = self.job_by_id(identity)
        return bool(
            job
            and job.get('mode') in ('mp3', 'm4a', 'flac', 'original', 'mp4', 'video')
        )

    def queue_record(self, job):
        info = dict(job.get('catalog_record') or {})
        info.update(
            {
                key: value
                for key, value in (job.get('queue_info') or {}).items()
                if value
            }
        )
        artists = info.get('artists') or []
        images = (
            self.download_images(job)
            if job.get('state') == 'Concluído' or job.get('output_files')
            else []
        )
        from platform_info import platform_info, history_kind

        origin = platform_info(job.get('url', ''), info.get('platform', ''))
        from download_feedback import failure_advice

        cause, action = failure_advice(job.get('last_error', ''))
        return dict(
            job,
            failure_cause=cause,
            failure_action=action,
            **origin,
            is_image=bool(images) or history_kind(job.get('mode', '')) == 'Imagens',
            has_images=bool(images),
            can_preview_images=__import__('online_image_preview').can_preview(job),
            track_title=info.get('title') or job.get('display_name') or job['url'],
            track_artist=(
                ', '.join(artists) if isinstance(artists, list) else str(artists)
            ),
            track_album=info.get('album') or '',
            track_release_date=__import__('metadata').display_release_date(
                info.get('release_date') or ''
            ),
            track_cover=(
                QUrl.fromLocalFile(images[0]).toString()
                if images
                else info.get('cover_url') or ''
            ),
            track_duration=int(
                info.get('duration') or float(info.get('duration_ms') or 0) / 1000
            ),
        )

    def save_queue(self, background=False):
        from queue_persistence import QueuePersistence

        if getattr(self, '_queue_writer', None) is None:
            self._queue_writer = QueuePersistence(self.library)
        future = self._queue_writer.submit(self.jobs)
        if not background:
            future.result()
        else:

            def finished(result):
                error = result.exception()
                if error is not None:
                    self._event.emit(
                        'queue_save_error', {'type': 'error', 'message': str(error)}
                    )

            future.add_done_callback(finished)

    def enqueue_tracks(self, records, start=False):
        from contextlib import ExitStack

        added = []
        try:
            with ExitStack() as connections:
                batch = {'connections': connections}
                for record in records:
                    added.extend(
                        self.enqueue(
                            [record['source_url']],
                            overrides=dict(
                                self.music_overrides(record),
                                playlist_title=self.options['playlistTitle'],
                            ),
                            start=start,
                            defer_start=True,
                            batch=batch,
                        )
                    )
        finally:
            # One visual/database update for a playlist, including partial failure.
            if added:
                self.refresh_queue()
                self.save_queue(background=True)
                self.notify(str(len(added)) + ' ' + tr('itens adicionados à fila'))
        if start:
            self.start_queue({job['id'] for job in added})
        return added

    def enqueue(
        self, urls, overrides=None, start=False, *, defer_start=False, batch=None
    ):
        from engine import validate_url
        from metadata import is_streaming_link
        from download_defaults import effective_download
        from duplicate_links import queue_duplicate_key

        # Validate the whole input before mutating the queue or scheduling lookups.
        validated = []
        for url in urls:
            url = url.strip()
            if not url:
                continue
            streaming = is_streaming_link(url)
            validated.append((url if streaming else validate_url(url), streaming))
        if batch is not None and 'config' in batch:
            config = batch['config']
        else:
            config = self.config()
            if batch is not None:
                batch['config'] = config
        config.pop('_account', None)
        config.pop('_root', None)
        added = []
        start_ids = set()
        queued_by_key = (
            {
                queue_duplicate_key(job): job['id']
                for job in self.jobs
                if job['state'] == 'Na fila'
            }
            if start and not defer_start and config.get('detect_duplicates')
            else {}
        )
        duplicate_keys = batch.get('duplicate_keys') if batch is not None else None
        if duplicate_keys is None:
            duplicate_keys = (
                {
                    queue_duplicate_key(job)
                    for job in self.jobs
                    if job['state'] in ('Na fila', 'Em andamento', 'Aguardando escolha', 'Concluído')
                }
                if config.get('detect_duplicates')
                else set()
            )
            if batch is not None:
                batch['duplicate_keys'] = duplicate_keys
        for url, streaming in validated:
            job = dict(config, **(overrides or {}))
            job.update(
                url=url, streaming=streaming, simple_download_mode=config['mode']
            )
            job = effective_download(job)
            duplicate_key = (
                queue_duplicate_key(job) if config.get('detect_duplicates') else None
            )
            if duplicate_key is not None and duplicate_key in duplicate_keys:
                if duplicate_key in queued_by_key:
                    start_ids.add(queued_by_key[duplicate_key])
                elif start and not defer_start:
                    self.notify('Este download já está em andamento ou foi concluído.')
                continue
            job.update(
                id=uuid.uuid4().hex,
                work_id=uuid.uuid4().hex,
                state='Na fila',
                percent=0,
                checked=False,
                queue_original=len(self.jobs),
            )
            job.setdefault('display_name', url)
            duplicate = None
            if config.get('detect_duplicates'):
                if batch is None:
                    duplicate = self.library.find_duplicate(url, job['mode'])
                else:
                    if 'db' not in batch:
                        batch['db'] = batch['connections'].enter_context(
                            self.library.connect()
                        )
                    duplicate = self.library.find_duplicate(
                        url, job['mode'], db=batch['db']
                    )
            if duplicate:
                self.confirm(
                    'Duplicata encontrada',
                    duplicate,
                    lambda job=job: self.add_duplicate(job, start),
                )
                continue
            self.jobs.append(job)
            added.append(job)
            if duplicate_key is not None:
                duplicate_keys.add(duplicate_key)
            from queue_titles import supports_lookup

            if not job.get('catalog_record') and supports_lookup(url):
                self.title_lookup.submit(
                    job['id'],
                    url,
                    (
                        self.settings.get('spotify_client_id', ''),
                        self.settings.get('spotify_client_secret', ''),
                    ),
                    config.get('cookies_file', ''),
                )
        if batch is None:
            self.refresh_queue()
            self.save_queue()
            if added:
                self.notify(str(len(added)) + ' ' + tr('itens adicionados à fila'))
        if start and not defer_start and (added or start_ids):
            self.start_queue(start_ids | {job['id'] for job in added})
        return added

    def add_duplicate(self, job, start):
        self.jobs.append(job)
        self.refresh_queue()
        self.save_queue()
        if start:
            self.start_queue({job['id']})

    def start_pending_downloads(self):
        from metadata import is_streaming_link

        config = self.config()
        qualities = {'mp3': config['mp3_quality'], 'm4a': config['m4a_quality']}
        changed = False
        for job in self.jobs:
            if (
                job['state'] != 'Na fila'
                or job['id'] in self.active
                or job.get('ui_operation')
                or job.get('_operation')
            ):
                continue
            mode = config['mode']
            if is_streaming_link(job['url']):
                if mode in ('photos', 'social'):
                    continue
                if mode in ('video', 'mp4'):
                    mode = 'mp3'
            output = dict(
                mode=mode,
                height=config['height'] if mode in ('video', 'mp4') else None,
                audio_quality=qualities.get(mode),
                simple_download_ui=False,
            )
            if any(job.get(key) != value for key, value in output.items()):
                job.update(output)
                job.pop('_queue_estimate', None)
                changed = True
        if changed:
            self.refresh_queue()
            self.save_queue()
        self.start_queue()

    @Slot()
    def start_queue(self, scope=None):
        from queue_control import storage_report

        scope = None if scope is None else set(scope)
        if scope == set():
            return
        total, unknown, required, low = storage_report(
            [
                job
                for job in self.jobs
                if job['state'] == 'Na fila' and (scope is None or job['id'] in scope)
            ],
            int(self.settings.get('concurrent_downloads', 1)),
        )
        if low:
            self.confirm(
                'Espaço em disco',
                'O espaço livre pode não ser suficiente. Continuar?',
                lambda: self.begin_queue(scope, manual=True),
            )
        else:
            self.begin_queue(scope, manual=True)

    def begin_queue(self, scope=None, *, manual=False):
        self.manual_queue = manual or (self.running and self.manual_queue)
        if not self.running:
            self.queue_scope = None if scope is None else set(scope)
            self.queue_attempted = set()
        elif self.queue_scope is not None:
            if scope is None:
                self.queue_scope = None
            else:
                self.queue_scope.update(scope)
        self.schedule_blocked = False
        self.running = True
        self.paused_all = False
        self.timing.set_running(True)
        self.fill_queue()

    def in_queue_scope(self, job):
        return self.queue_scope is None or job['id'] in self.queue_scope

    def fill_queue(self):
        from advanced_options import schedule_allowed
        from performance import available_memory_mb, RESERVES

        if not self.running or (
            not self.manual_queue and not schedule_allowed(self.settings)
        ):
            return
        limit = int(self.settings.get('concurrent_downloads', 1))
        occupied = sum(not worker.get('waiting_version') for worker in self.active.values())
        if occupied >= limit:
            return
        started = False
        reserve = RESERVES.get(self.settings.get('memory_reserve'), 0)
        available = (
            available_memory_mb()
            if reserve and any(
                job['state'] == 'Na fila' and self.in_queue_scope(job)
                for job in self.jobs
            )
            else None
        )
        waiting = available is not None and available < reserve
        if waiting:
            if not self.memory_waiting:
                self.notify('Aguardando memória livre para iniciar o próximo download.')
            self.memory_waiting = True
            return
        self.memory_waiting = False
        for job in self.jobs:
            if occupied >= limit:
                break
            if job['state'] != 'Na fila' or not self.in_queue_scope(job):
                continue
            identity = job['id']
            worker = self.active.get(identity)
            if worker is not None:
                if worker['cancel'].is_set() or 'version_reply' not in worker:
                    continue
                reply = worker.pop('version_reply')
                worker.pop('waiting_version', None)
                job['state'] = 'Em andamento'
                self.send_worker_reply(identity, reply)
                started = True
                occupied += 1
                continue
            started = True
            occupied += 1
            cancel = threading.Event()
            self.active[identity] = {
                'cancel': cancel,
                'process': None,
                'operation': job.get('ui_operation', ''),
            }
            job['state'] = 'Em andamento'
            job.pop('last_error', None)
            self.queue_attempted.add(identity)
            for key in ('_paused', '_pause_reason', '_resume_requested'):
                job.pop(key, None)
            config = dict(job)
            config.update(
                {
                    key: value
                    for key, value in self.config().items()
                    if key
                    in (
                        'auto_metadata',
                        'auto_match',
                        'review_failed_youtube_match',
                        'confirm_version',
                        'ffmpeg',
                        'cookies_file',
                        'youtube_cookies_file',
                        'instagram_cookies_file',
                        'spotify_client_id',
                        'spotify_client_secret',
                        'worker_priority',
                        'conversion_threads',
                    )
                }
            )
            config['_cleanup_work'] = True
            from download_defaults import download_cookies

            config['cookies_file'] = download_cookies(
                config['url'],
                config.get('cookies_file', ''),
                config.get('youtube_cookies_file', ''),
                config.get('instagram_cookies_file', ''),
            )
            self.launch_thread(
                lambda identity=identity, config=config, cancel=cancel: self.process_worker(
                    identity, config, cancel, 'engine.py'
                )
            )
        if started:
            self.refresh_queue()
            self.save_queue()
        if not self.active and not any(
            job['state'] == 'Na fila' and self.in_queue_scope(job) for job in self.jobs
        ):
            self.running = False
            self.timing.set_running(False)
            states = {job['id']: job['state'] for job in self.jobs}
            paused = any(
                job['state'] == 'Pausado' and self.in_queue_scope(job)
                for job in self.jobs
            )
            if (
                not paused
                and self.queue_attempted
                and all(
                    states.get(identity) in ('Concluído', 'Falhou')
                    for identity in self.queue_attempted
                )
            ):
                self.notify('Fila finalizada')
                self.queue_finished()

    def process_worker(self, identity, config, cancel, script):
        from audio_tools import process_options
        from performance import priority_flags
        from engine import stop_process

        process = None
        success = False
        last_progress = 0.0
        try:
            if str(script).endswith('engine.py'):
                from spotify_metadata import prepare_spotify_config, spotify_track

                record = config.get('catalog_record') or {}
                link = spotify_track(config.get('url'))
                row_id = str(record.get('id', ''))
                # Older Qt jobs persisted the display row number as the track ID.
                if (
                    link
                    and record.get('source_url') == link[1]
                    and record.get('platform_key') == 'spotify'
                    and 'platform_icon' in record
                    and len(row_id) < 22
                    and row_id.isascii()
                    and row_id.isdecimal()
                ):
                    config = dict(config, catalog_record=dict(record, id=link[0]))
                config = prepare_spotify_config(config, self.account)
            flags = process_options()
            flags['creationflags'] = flags.get('creationflags', 0) | priority_flags(
                config
            )
            process = subprocess.Popen(
                [
                    str(Path(sys.executable).with_name('python.exe')),
                    '-u',
                    str(ROOT / script),
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                env=dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8'),
                **flags,
            )
            self._event.emit('process', {'id': identity, 'process': process})
            if cancel.is_set():
                stop_process(process)
            else:
                process.stdin.write(json.dumps(config) + '\n')
                process.stdin.flush()
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if event.get('type') == 'progress':
                        now = time.monotonic()
                        if (
                            now - last_progress < 0.12
                            and event.get('status') != 'finished'
                        ):
                            continue
                        last_progress = now
                    self._event.emit(identity, event)
                    if event.get('type') == 'done':
                        success = True
            success = process.wait() == 0 and success
        except Exception as error:
            self._event.emit(identity, {'type': 'error', 'message': str(error)})
        finally:
            if process:
                if process.poll() is None:
                    stop_process(process)
                    process.wait()
                for stream in (process.stdin, process.stdout):
                    if stream:
                        stream.close()
            self._event.emit(
                'finished',
                {'id': identity, 'success': success, 'cancelled': cancel.is_set()},
            )

    def stop_queue(self):
        self.schedule_blocked = True
        self.running = False
        self.paused_all = True
        self.timing.set_running(False)
        for identity in list(self.active):
            self.stop_job(identity)
        self.statusChanged.emit()

    def stop_job(self, identity):
        state = self.active.get(identity)
        if not state:
            return
        state['cancel'].set()
        process = state.get('process')
        if process:
            from engine import stop_process

            threading.Thread(target=stop_process, args=(process,), daemon=True).start()

    def queue_action(self, action, identity=''):
        selected = (
            [job for job in self.jobs if job['id'] == identity]
            if identity
            else [job for job in self.jobs if job.get('checked')]
        )
        from workflow_status import can_act

        if action in ('retry', 'resume', 'pause'):
            selected = [
                job
                for job in selected
                if can_act(job['state'], action)
                or action == 'resume'
                and job.get('_paused')
            ]
        if action in ('clear', 'cancel_all'):
            selected = list(self.jobs)
        if action in ('cancel', 'cancel_all'):
            selected = [
                job
                for job in selected
                if job['id'] in self.active or job['state'] in ('Na fila', 'Pausado')
            ]
        undo_before = None
        if (
            self.jobs
            and (
                action.startswith('sort')
                or action
                in ('up', 'down', 'priority', 'remove', 'clear', 'cancel', 'cancel_all')
            )
            and (selected or action.startswith('sort'))
        ):
            from copy import deepcopy

            undo_before = deepcopy(self.jobs)
        if action.startswith('sort'):
            from queue_control import sorted_keys

            jobs = {job['id']: job for job in self.jobs}
            order = action.partition(':')[2] or 'Título'
            keys = sorted_keys(list(jobs), jobs, order)
            self.jobs = [jobs[key] for key in keys]
        elif action in ('up', 'down', 'priority'):
            identities = {job['id'] for job in selected}
            if action == 'priority':
                self.jobs = selected + [
                    job for job in self.jobs if job['id'] not in identities
                ]
            else:
                step = -1 if action == 'up' else 1
                positions = (
                    range(len(self.jobs))
                    if step < 0
                    else range(len(self.jobs) - 1, -1, -1)
                )
                for index in positions:
                    target = index + step
                    if (
                        self.jobs[index]['id'] in identities
                        and 0 <= target < len(self.jobs)
                        and self.jobs[target]['id'] not in identities
                    ):
                        self.jobs[index], self.jobs[target] = (
                            self.jobs[target],
                            self.jobs[index],
                        )
        else:
            for job in selected:
                if action in ('cancel', 'cancel_all', 'remove', 'clear'):
                    for key in ('_paused', '_pause_reason', '_resume_requested'):
                        job.pop(key, None)
                    if job['id'] in self.active:
                        job['_remove'] = action in ('remove', 'clear')
                        self.stop_job(job['id'])
                    elif action in ('remove', 'clear'):
                        self.jobs.remove(job)
                    else:
                        job['state'] = 'Cancelado'
                elif action == 'pause' and job['state'] in (
                    'Na fila',
                    'Em andamento',
                    'Pausado',
                ):
                    job['_pause_reason'] = 'manual'
                    job.pop('_resume_requested', None)
                    if job['id'] in self.active:
                        job['_paused'] = True
                        self.stop_job(job['id'])
                    else:
                        job['state'] = 'Pausado'
                elif action in ('retry', 'resume'):
                    if job['id'] not in self.active:
                        for key in ('_paused', '_pause_reason', '_resume_requested'):
                            job.pop(key, None)
                        job['state'] = 'Na fila'
                    elif action == 'resume' and job.get('_paused'):
                        job['_resume_requested'] = True
        if undo_before is not None and undo_before != self.jobs:
            self.undo_history.remember(
                undo_before, action, [job['id'] for job in selected]
            )
            self.statusChanged.emit()
        self.refresh_queue()
        self.save_queue()
        if action == 'resume':
            self.start_queue({job['id'] for job in selected})

    @Slot(str, 'QVariantMap')
    def replyChoice(self, identity, reply):
        if self._choice.get('identity') != identity:
            return
        callback = self.choice_callbacks.pop(identity, None)
        if callback:
            callback(reply)
        elif identity in self.active:
            worker = self.active[identity]
            if reply.get('cancel'):
                self.stop_job(identity)
            elif worker.get('waiting_version'):
                job = self.job_by_id(identity)
                if job and not worker['cancel'].is_set():
                    worker['version_reply'] = dict(reply)
                    job['state'] = 'Na fila'
                    self.refresh_queue()
                    self.save_queue()
            else:
                self.send_worker_reply(identity, reply)
        self._choice = {}
        self.choiceChanged.emit()
        self.next_choice()
        if identity in self.active and 'version_reply' in self.active[identity]:
            self.fill_queue()

    def send_worker_reply(self, identity, reply):
        process = self.active[identity].get('process')
        if process and process.poll() is None:
            try:
                process.stdin.write(json.dumps(reply) + '\n')
                process.stdin.flush()
            except (OSError, ValueError):
                self.stop_job(identity)

    def present_choice(self, identity, event, callback=None):
        if event.get('type') == 'choose_media':
            from media_selection import output_choices

            event = dict(
                event,
                candidates=[
                    dict(
                        row,
                        outputLabels=list(output_choices(row)),
                        outputCodes=list(output_choices(row).values()),
                    )
                    for row in event.get('candidates', [])
                ],
            )
        if callback:
            self.choice_callbacks[identity] = callback
        self.pending_choices.append(dict(event, identity=identity))
        self.next_choice()

    def next_choice(self):
        if not self._choice and self.pending_choices:
            self._choice = self.pending_choices.pop(0)
            self.choiceChanged.emit()

    def confirm(self, title, text, callback):
        identity = uuid.uuid4().hex
        self.present_choice(
            identity,
            {'type': 'confirm', 'title': tr(title), 'message': str(text)},
            lambda reply: callback() if reply.get('yes') else None,
        )

    @Slot(str, object)
    def on_event(self, identity, event):
        if self.closed:
            return
        if identity.startswith('task_'):
            action = event['action']
            if self.generations.get(action) != event['revision']:
                return
            if identity == 'task_result':
                callback = self.callbacks.get(action)
                try:
                    if callback:
                        callback(event['result'])
                    else:
                        self.show_result(event['result'])
                except Exception as error:
                    self.notify(error)
            elif identity == 'task_error':
                if action == 'folder_library_transfer' and self.remote_control.server is not None:
                    server = self.remote_control.server
                    with server.lock:
                        server.library_send_status = 'Falha no envio'
                if action == 'update_tools':
                    from tool_status import updated, present, display

                    report = updated(self.store.path.parent, False)
                    self.setOption('toolStatus', present(report))
                    self.setOption('toolReport', display(report))
                self.notify(event['error'], error=True)
                self.log(event['error'])
            elif identity == 'task_progress':
                progress = event['event']
                if action in ('prepare_tools', 'update_tools'):
                    self.tool_progress = dict(progress, action=action)
                self.notify(progress.get('message', ''))
            else:
                self.tasks.pop(action, None)
                self.background_tasks.discard(action)
                self.statusChanged.emit()
                if action == 'card_details':
                    self.card_timer.start()
                if action == 'history_details':
                    self.history_timer.start()
                if action == 'image_gallery_manifest':
                    self.options['imageGalleryPendingSource'] = ''
                    self.optionsChanged.emit()
            return
        if identity == 'process':
            if event['id'] in self.active:
                self.active[event['id']]['process'] = event['process']
            return
        if identity == 'finished':
            key = event['id']
            self.active.pop(key, None)
            job = self.job_by_id(key)
            if job:
                job['interrupted'] = bool(event['cancelled'])
                if event['success']:
                    self.timing.record_completion()
                job['state'] = (
                    'Pausado'
                    if job.pop('_paused', False)
                    else (
                        'Cancelado'
                        if event['cancelled']
                        else 'Concluído' if event['success'] else 'Falhou'
                    )
                )
                if job.pop('_resume_requested', False):
                    job['state'] = 'Na fila'
                if job['state'] != 'Pausado':
                    job.pop('_pause_reason', None)
                if job.pop('_remove', False):
                    self.undo_history.record_finished_removal(job, event['success'])
                    self.jobs.remove(job)
            self.pending_choices = [
                row for row in self.pending_choices if row['identity'] != key
            ]
            if self._choice.get('identity') == key:
                self._choice = {}
                self.choiceChanged.emit()
                self.next_choice()
            self.refresh_queue()
            self.save_queue()
            self.fill_queue()
            self.statusChanged.emit()
            if self.closing and not self.active:
                self.requestClose()
            return
        job = self.job_by_id(identity)
        kind = event.get('type')
        if kind == 'queue_title' and job:
            job['display_name'] = event.get('title', job['url'])
            job['queue_info'] = event.get('queue_info', {})
            if self.options.get('queueQuery'):
                self.refresh_queue()
            else:
                record = self.queue_record(job)
                for model in (self.models['queue'], self.models['links']):
                    index = model.index_for_id(identity)
                    if index >= 0:
                        model.update(index, **record)
                self.refresh_queue_summary()
            return
        if kind in CHOICES:
            worker = self.active.get(identity)
            if worker and not worker['cancel'].is_set():
                if kind == 'choose_version' and job:
                    worker['waiting_version'] = True
                    job['state'] = 'Aguardando escolha'
                    self.refresh_queue()
                    self.save_queue()
                self.present_choice(identity, event)
                if worker.get('waiting_version'):
                    self.fill_queue()
            return
        if kind == 'done' and event.get('path') and job is None:
            self.library.add_history(
                event['path'], Path(event['path']).suffix.lstrip('.')
            )
            self.refresh_history_after_write()
            self.notify('Arquivo exportado.')
        if kind == 'file' and event.get('path'):
            if job:
                paths = job.setdefault('output_files', [])
                if event['path'] not in paths:
                    paths.append(event['path'])
                self.save_queue()
            self.library.add_history(
                event['path'],
                event.get('mode') or (job or {}).get('mode', ''),
                (job or {}).get('url', ''),
            )
            self.refresh_history_after_write()
        if job:
            updates = {}
            if kind in ('progress', 'stage', 'processing', 'file', 'done'):
                from download_feedback import download_detail

                job['download_detail'] = download_detail(event)
                updates['download_detail'] = job['download_detail']
            if kind == 'progress':
                total = (
                    event.get('total')
                    or event.get('total_bytes')
                    or event.get('total_bytes_estimate')
                    or 0
                )
                job['percent'] = (
                    min(
                        100,
                        float(event.get('downloaded', event.get('downloaded_bytes', 0)))
                        / total
                        * 100,
                    )
                    if total
                    else float(event.get('percent', 0) or 0)
                )
                updates['percent'] = job['percent']
            if updates:
                for model in (self.models['queue'], self.models['links']):
                    index = model.index_for_id(identity)
                    if index >= 0:
                        model.update(index, **updates)
            if (
                kind == 'progress'
                and time.monotonic() - getattr(self, '_last_checkpoint', 0) > 5
            ):
                self._last_checkpoint = time.monotonic()
                self.save_queue(background=True)
            if kind == 'error':
                job['last_error'] = event.get('message', '')
        if kind in ('error', 'log', 'stage'):
            self.log(event.get('message', ''))

    def show_result(self, result, notification=True):
        if isinstance(result, dict) and result.get('error'):
            reason = str(result['error'])
            self.notify(reason, error=True)
            self.log(reason)
            if not notification or self.settings.get('notifications_enabled', True):
                self.message.emit(tr('ONDA'), error_text(reason))
            return
        if isinstance(result, dict) and result.get('available'):
            self.options['appUpdate'] = result
            self.optionsChanged.emit()
            self.confirm(
                'Atualização do ONDA',
                result.get('message', '') + '\n' + tr('Baixar nova versão?'),
                lambda: self.dispatch('app_update_download', {}),
            )
            return
        if isinstance(result, dict) and result.get('path'):
            self.library.add_history(
                result['path'], Path(result['path']).suffix.lstrip('.')
            )
            self.refresh_history_after_write()
        text = (
            result.get('message')
            if isinstance(result, dict)
            else result if isinstance(result, str) else None
        )
        if not text and isinstance(result, dict) and result.get('path'):
            text = tr('Arquivo salvo:') + '\n' + str(result['path'])
        if isinstance(result, dict) and 'bytes' in result and not text:
            from operation_feedback import cache_message

            text = cache_message(result, tr)
        if not isinstance(text, str) or not text.strip():
            self.log(json.dumps(result, ensure_ascii=False, default=str))
            text = tr('Concluído')
        self.notify(text)
        if not notification or self.settings.get('notifications_enabled', True):
            self.message.emit(tr('ONDA'), text)

    def pick(self, kind, *, include_subfolders=False):
        from PySide6.QtWidgets import QFileDialog

        if kind in ('folder', 'ffmpeg'):
            path = QFileDialog.getExistingDirectory(
                None, tr('Escolher pasta'), self.settings['folder']
            )
            if path:
                self.setSetting(kind, path)
            return
        if kind == 'metadata_batch_folder':
            path = QFileDialog.getExistingDirectory(None, tr('Abrir pasta'), '')
            if path:
                self.load_metadata_batch(directory=path, include_subfolders=include_subfolders)
            return
        multiple = kind in ('converter', 'metadata', 'metadata_batch', 'effects_queue')
        filters = {
            'converter': 'Mídia (*.mp3 *.m4a *.aac *.flac *.wav *.ogg *.opus *.mp4 *.mkv *.mov *.avi *.webm);;Todos os arquivos (*)',
            'effects': 'Áudio (*.mp3 *.m4a *.aac *.flac *.wav *.ogg *.opus)',
            'metadata': 'Áudio (*.mp3 *.m4a *.flac *.ogg *.opus *.wav)',
            'metadata_batch': 'Áudio (*.mp3 *.m4a *.flac *.ogg *.opus *.wav)',
            'image': 'Imagens (*.png *.jpg *.jpeg *.webp *.gif *.svg)',
            'cover_path': 'Imagens (*.png *.jpg *.jpeg *.webp)',
            'metadataBatchCoverPath': 'Imagens (*.png *.jpg *.jpeg *.webp)',
            'jukeboxLyrics': 'Letras sincronizadas (*.lrc *.txt);;Todos os arquivos (*)',
            'effectLyrics': 'Letras sincronizadas (*.lrc *.txt);;Todos os arquivos (*)',
            'lyrics_path': 'Letras (*.lrc *.txt)',
            'youtube_cookies': 'Cookies (*.txt)',
            'social_cookies': 'Cookies (*.txt)',
        }
        if multiple:
            paths, _ = QFileDialog.getOpenFileNames(
                None,
                tr('Escolher arquivo'),
                '',
                tr(filters.get(kind, 'Todos os arquivos (*)')),
            )
        else:
            path, _ = QFileDialog.getOpenFileName(
                None,
                tr('Escolher arquivo'),
                '',
                tr(filters.get(kind, 'Todos os arquivos (*)')),
            )
            paths = [path] if path else []
        if not paths:
            return
        if kind == 'converter':
            self.accept_files(kind, paths, append=True)
        else:
            self.accept_files(kind, paths)

    def accept_files(self, kind, paths, *, append=False):
        if kind == 'metadata_batch':
            self.load_metadata_batch(paths)
            return
        if kind == 'playlist_import':
            from playlist_import import load_text
            from playlist_files import load_csv

            path = Path(paths[0])
            raw = path.read_text(encoding='utf-8-sig')
            loader = load_csv if path.suffix.lower() == '.csv' else load_text
            self.collection_loaded(loader(raw, int(self.settings['playlist_limit'])))
            return
        if kind in ('effects', 'effects_queue'):
            if kind == 'effects' and paths:
                self.bridge.openFile(QUrl.fromLocalFile(str(paths[0])))
                if len(paths) > 1:
                    self.bridge.enqueueFiles(
                        [QUrl.fromLocalFile(str(path)) for path in paths[1:]]
                    )
                self.selectPage('jukebox')
            else:
                self.bridge.enqueueFiles(
                    [QUrl.fromLocalFile(str(path)) for path in paths]
                )
            return
        if kind == 'collection_reference':
            self.run_task(
                'compare_collection_file',
                {
                    'source': paths[0],
                    'tracks': [dict(row) for row in self.models['playlists'].rows],
                },
                lambda result: self.setOption('collectionReference', result['message']),
            )
            return
        if kind == 'effects_queue':
            if (
                not self.options['effectsQueue']
                and self.options['effectsSource']
                and self.options['duration'] > 0
            ):
                self.options['effectsQueue'] = [
                    dict(
                        source=self.options['effectsSource'],
                        record=dict(self.options['effectsRecord']),
                        duration=self.options['duration'],
                        cover_url=self.options['effectsCover'],
                    )
                ]
                self.options['effectsQueueIndex'] = 0

            def loaded(rows):
                for row in rows:
                    if row.get('error'):
                        row.setdefault('record', {'title': Path(row['source']).stem})
                        row.setdefault('duration', 0)
                        self.notify(row['error'], error=True)
                    row['cover_url'] = (
                        'data:image/png;base64,' + row['cover']
                        if row.get('cover')
                        else row.get('record', {}).get('cover_url', '')
                    )
                    self.options['effectsQueue'].append(row)
                self.optionsChanged.emit()

            self.run_task(
                'effects_queue_info',
                {
                    'sources': paths,
                    'records': getattr(self, 'effects_catalog_records', {}),
                },
                loaded,
            )
            return
        if kind == 'flac_import':
            self.replyChoice(self._choice['identity'], {'path': paths[0]})
        elif kind in ('social_cookies', 'youtube_cookies'):
            self.setSetting(kind, paths[0])
        elif kind == 'converter':
            from video_converter import AUDIO_INPUT_EXTENSIONS

            previous = self.options['converterSources']
            if append:
                merged = list(previous)
                known = {os.path.normcase(os.path.realpath(path)) for path in previous}
                for path in paths:
                    key = os.path.normcase(os.path.realpath(path))
                    if key not in known:
                        known.add(key)
                        merged.append(path)
                if len(merged) == len(previous):
                    return
                paths = merged
            self.cancel_task('detect_silence')
            self.options['converterSources'] = paths
            audio_only = any(
                Path(path).suffix.lower() in AUDIO_INPUT_EXTENSIONS for path in paths
            )
            if not append or not previous:
                self.options['silenceResults'] = []
                self.options['converterFormat'] = 'MP3' if audio_only else 'MP4'
            elif audio_only and self.options['converterFormat'] not in ('MP3', 'M4A', 'AAC'):
                self.options['converterFormat'] = 'MP3'
        elif kind == 'effects':
            self.cancel_task('effects_load')
            self.stop_preview()
            self.options.update(
                effectsQueueIndex=next(
                    (
                        i
                        for i, row in enumerate(self.options['effectsQueue'])
                        if row['source'] == paths[0]
                    ),
                    -1,
                ),
                effectsOnlineRecord={},
                effectsSource=paths[0],
                effectsRecord={'title': Path(paths[0]).stem},
                effectsCover='',
                position=0,
                duration=0,
            )
            self.load_lyrics(str(Path(paths[0]).with_suffix('.lrc')))
            self.run_task('effects_info', {'source': paths[0]}, self.effects_loaded)
        elif kind == 'cover_path':
            self.options['metadataCoverUrl'] = ''
            self.options['cover_path'] = paths[0]
            self.options['metadataCover'] = QUrl.fromLocalFile(paths[0]).toString()
        elif kind == 'jukeboxLyrics':
            from synced_lyrics import read_lrc

            self._jukebox_lyrics = read_lrc(paths[0])
            self._lyric_source = self.jukebox_lyrics_source()
        elif kind == 'effectLyrics':
            self.load_lyrics(paths[0], selected=True)
        elif kind == 'metadata':
            self.cancel_task('cover_crop')
            self._metadata_name_token = uuid.uuid4().hex
            self.cancel_task('audio_name_search')
            self.cancel_task('audio_name_details')
            self.options.update(metadataMatches={}, metadataCoverUrl='')
            if self._metadata_transfer_cover:
                Path(self._metadata_transfer_cover).unlink(missing_ok=True)
            self._metadata_transfer = None
            self._metadata_transfer_cover = ''
            self.options.update(
                metadataFields={},
                metadataSources=paths,
                metadata={},
                cover_path='',
                lyrics_path='',
                metadataCover='',
                originalCover='',
            )
            self.run_task('audio_read', {'source': paths[0]}, self.audio_loaded)
        elif kind == 'image':
            if self.options.get('imageGalleryEmbedded'):
                self.cancel_task('image_gallery_manifest')
                self.cancel_task('image_gallery_thumbnail')
                self.options.update(
                    imageGallery=[],
                    imageGalleryToken='',
                    imageGallerySource='',
                    imageGalleryEmbedded=False,
                )
            self.cancel_task('image_preview')
            self.options['imageInfo'] = {}
            self.options['imageUrl'] = ''
            self.options['imageOriginalPreview'] = QUrl.fromLocalFile(
                paths[0]
            ).toString()
            self.options['imageSource'] = paths[0]
            self.options['imagePreview'] = QUrl.fromLocalFile(paths[0]).toString()
            self.schedule_image_preview()
            self.run_task(
                'image_info',
                {'source': paths[0]},
                lambda result: self.setOption(
                    'imageInfo', dict(self.options.get('imageInfo', {}), **result)
                ),
            )
        else:
            self.options[kind] = paths[0]
        self.optionsChanged.emit()

    def convert(self):
        from PySide6.QtWidgets import QFileDialog

        sources = list(self.options['converterSources'])
        if not sources:
            raise ValueError('Escolha um arquivo para converter.')
        fmt = self.options['converterFormat']
        if len(sources) > 1:
            target = QFileDialog.getExistingDirectory(
                None, tr('Pasta de destino'), self.settings['folder']
            )
        else:
            target, _ = QFileDialog.getSaveFileName(
                None,
                tr('Salvar arquivo'),
                str(
                    Path(self.settings['folder'])
                    / (Path(sources[0]).stem + ' - convertido.' + fmt.lower())
                ),
                fmt + ' (*.' + fmt.lower() + ')',
            )
        if target:
            self.convert_to(sources, target)

    def convert_to(self, sources, target):
        config = {
            key: self.options[key]
            for key in (
                'video_quality',
                'video_resolution',
                'video_bitrate',
                'audio_bitrate',
                'video_fps',
                'video_audio',
            )
        }
        config.update(
            source=sources[0],
            output=target,
            video_format=self.options['converterFormat'],
            trim_silence=self.options['trimSilence'],
            silence_results=self.options['silenceResults'],
        )
        if len(sources) > 1:
            config.update(sources=sources, output_folder=target)
        self.run_task('convert', config, self.show_result)

    def effects_loaded(self, result):
        if self.options.get('effectsOnlineRecord'):
            result['record'].update(self.options['effectsOnlineRecord'])
        self.options.update(
            effectsRecord=result['record'],
            effectsCover=(
                ('data:image/png;base64,' + result['cover'])
                if result.get('cover')
                else ''
            ),
            duration=result['duration'],
        )
        if not self.options['effectsCover'] and self.options.get('effectsOnlineRecord'):
            self.options['effectsCover'] = self.options['effectsOnlineRecord'].get(
                'cover_url', ''
            )
        if not self.lyrics:
            self.dispatch('lyrics_online', {'automatic': True, 'jukebox': False})
        self.optionsChanged.emit()

    def audio_loaded(self, result):
        cover = (
            ('data:image/png;base64,' + result['cover']) if result.get('cover') else ''
        )
        self.options['metadata'] = result['record']
        self.options['metadataOriginal'] = dict(result['record'])
        self.options['metadataCover'] = cover
        self.options['originalCover'] = cover
        self.optionsChanged.emit()

    def load_metadata_batch(self, paths=(), directory='', *, include_subfolders=False):
        def loaded(rows):
            if directory:
                self.options.update(metadataBatchDirectory=directory, metadataBatchMatches={})
            if not rows:
                if directory:
                    self.setOption('metadataBatchRows', [])
                self.notify(tr('Escolha um arquivo de áudio.'))
                return
            merged = {} if directory else {
                row['source']: row for row in self.options['metadataBatchRows']
            }
            merged.update((row['source'], row) for row in rows)
            self.setOption('metadataBatchRows', list(merged.values()))

        self.run_task('metadata_batch_read', dict(
            batch_paths=list(paths), batch_directory=directory,
            batch_include_subfolders=include_subfolders,
        ), loaded)

    @Slot(result=float)
    def metadataBatchPosition(self):
        return self.player.position_snapshot() if self.preview_kind == 'metadata_batch' else 0.0

    def metadata_batch_file_action(self, action, params):
        if action == 'metadata_batch_stop':
            if self.preview_kind == 'metadata_batch':
                self.stop_preview()
            return
        source = params.get('source')
        rows = self.options['metadataBatchRows']
        row = next((row for row in rows if row['source'] == source), None)
        if row is None:
            return
        path = Path(source)
        if action == 'metadata_batch_folder':
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        elif action == 'metadata_batch_path':
            QGuiApplication.clipboard().setText(source)
        elif action == 'metadata_batch_reload':
            self.load_metadata_batch([source])
        elif action == 'metadata_batch_remove':
            if self.preview_kind == 'metadata_batch' and self.preview_source == source:
                self.stop_preview()
            self.options['metadataBatchMatches'].pop(source, None)
            self._batch_artwork_drafts.pop(source, None)
            self.options['metadataBatchArtworkChanges'] = list(self._batch_artwork_drafts)
            self.options['metadataBatchClipboardSources'] = [
                target for target in self.options['metadataBatchClipboardSources'] if target != source
            ]
            self.setOption('metadataBatchRows', [item for item in rows if item is not row])
        elif action == 'metadata_batch_rename':
            self.rename_metadata_batch_file(row, params.get('name', ''))
        elif row.get('error'):
            return
        elif action == 'metadata_batch_play':
            if self.player.active and self.preview_kind == 'metadata_batch' and self.preview_source == source and 'start' not in params:
                self.stop_preview()
                return
            duration = min(86400.0, float(row['record'].get('duration') or 0))
            if duration <= 0:
                raise ValueError(tr('Não foi possível ler a duração do áudio.'))
            start = max(0.0, min(float(params.get('start', 0)), duration - min(.1, duration)))
            if self.bridge.state.get('playing') and not self.bridge.state.get('paused'):
                self.bridge.playPause()
            self.stop_preview()
            self.start_preview(source, 'metadata_batch', start=start, duration=duration - start, full_track=True)
        elif action == 'metadata_batch_copy':
            self.run_task('audio_tags_copy', {'source': source}, self.store_metadata_clipboard)
        elif action in ('metadata_batch_identify_name', 'metadata_batch_identify_audio'):
            self.identify_metadata_batch_file(row, by_audio=action.endswith('_audio'))

    def rename_metadata_batch_file(self, row, name):
        from PySide6.QtCore import QFile

        if self.choice or any(key in self.tasks for key in ('metadata_batch_read', 'metadata_undo', 'metadata_changes_preview', 'audio_edit')):
            raise ValueError(tr('Aguarde a operação atual ou cancele.'))
        source = Path(row['source'])
        name = str(name).strip()
        if (not name or name.endswith('.') or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
                or (hasattr(os.path, 'isreserved') and os.path.isreserved(name + source.suffix))):
            raise ValueError(tr('Nome de arquivo inválido.'))
        target = source.with_name(name + source.suffix)
        if source.name == target.name:
            return
        if self.preview_kind == 'metadata_batch' and self.preview_source == str(source):
            self.stop_preview()
        if source == target and os.name == 'nt':
            # Windows can change only the case without replacing another entry.
            source.rename(target)
        elif not QFile.rename(str(source), str(target)):
            raise ValueError(tr('Não foi possível renomear. Verifique se o nome já existe ou se o arquivo está em uso.'))
        previous, updated = str(source), str(target)
        matches = self.options['metadataBatchMatches']
        if previous in matches:
            matches[updated] = matches.pop(previous)
        if previous in self._batch_artwork_drafts:
            self._batch_artwork_drafts[updated] = self._batch_artwork_drafts.pop(previous)
            self._batch_artwork_drafts[updated]['source'] = updated
            self.options['metadataBatchArtworkChanges'] = list(self._batch_artwork_drafts)
        self.options['metadataBatchClipboardSources'] = [
            updated if source == previous else source
            for source in self.options['metadataBatchClipboardSources']
        ]
        self.options['metadataBatchRename'] = {'source': previous, 'target': updated}
        self.setOption('metadataBatchRows', [
            dict(item, source=updated, filename=target.name) if item is row else item
            for item in self.options['metadataBatchRows']
        ])
        self.setOption('metadataBatchRename', {})
        self.load_metadata_batch([updated])
        editor_sources = self.options['metadataSources']
        if previous in editor_sources:
            self.accept_files('metadata', [updated if path == previous else path for path in editor_sources])

    def identify_metadata_batch_file(self, row, *, by_audio):
        from audio_library import FIELDS
        from catalog_match import picker_event

        source = row['source']
        action = 'audio_identify' if by_audio else 'audio_name_search'
        title = tr('Identificar pelo áudio' if by_audio else 'Identificar pelo nome')

        def stage(result):
            if not any(item['source'] == source for item in self.options['metadataBatchRows']):
                return
            self.setOption('metadataBatchMatches', {
                **self.options['metadataBatchMatches'],
                source: dict(changes={
                    key: value for key, value in result.get('changes', result).items() if key in FIELDS
                }, cover_url=result.get('cover_url') or result.get('cover') or ''),
            })
            self.notify(tr('Metadados prontos para revisar e salvar.'))

        def found(result):
            candidates = result['candidates'] if not by_audio else []
            if by_audio and result:
                identity = 'acoustid:' + str(result.get('_recording_id') or uuid.uuid4().hex)
                candidates = [dict(result, id=identity, source_url=identity,
                                   cover_url=result.get('cover') or result.get('cover_url') or '',
                                   platform='AcoustID / MusicBrainz')]
            if not candidates:
                self.message.emit(title, tr('Nenhuma gravação correspondente foi encontrada.'))
                return

            def selected(reply):
                chosen = next((item for item in candidates if item['source_url'] == reply.get('selected_id')), None)
                if chosen is not None and not reply.get('cancel'):
                    if by_audio:
                        stage(chosen)
                    else:
                        self.run_task('audio_name_details', {'record': chosen}, stage)

            event = dict(title=title, candidates=candidates) if by_audio else picker_event(result['anchor'], candidates)
            self.present_choice(uuid.uuid4().hex, dict(event, type='choose_catalog'), selected)

        self.run_task(action, dict(source=source, filename=row['filename']), found)

    def metadata_batch_artwork(self, source):
        self.cancel_task('metadata_batch_artwork')
        self._batch_artwork = None
        self.options.update(metadataBatchCover='', metadataBatchArtwork={})
        self.optionsChanged.emit()
        if source and any(row['source'] == source and not row.get('error') for row in self.options['metadataBatchRows']):
            if source in self._batch_artwork_drafts:
                self._batch_artwork = self._batch_artwork_drafts[source]
                self.publish_batch_artwork()
                return

            def loaded(artwork):
                self._batch_artwork = self._batch_artwork_drafts.get(source) or dict(artwork, source=source, index=next(
                    (index for index, picture in enumerate(artwork['pictures']) if picture['type'] == 3), 0
                ))
                self.publish_batch_artwork()

            self.run_task(
                'metadata_batch_artwork',
                {'source': source},
                loaded,
                background=True,
            )

    def publish_batch_artwork(self):
        from batch_artwork import preview

        artwork = self._batch_artwork
        pictures, index = artwork['pictures'], artwork['index']
        self.options.update(
            metadataBatchCover=preview(pictures[index]) if pictures else '',
            metadataBatchArtwork=dict(source=artwork['source'], family=artwork['family'], index=index,
                                      items=[dict(type=p['type'], description=p['description']) for p in pictures],
                                      draft=artwork['source'] in self._batch_artwork_drafts),
            metadataBatchArtworkChanges=list(self._batch_artwork_drafts),
        )
        self.optionsChanged.emit()

    def validate_batch_artwork(self, artwork, pictures):
        if sum(len(picture['data']) for picture in pictures) > 14 * 1024 * 1024:
            raise ValueError(tr('As capas excedem o limite de tamanho.'))
        if artwork['family'] == 'id3' and len({picture['description'] for picture in pictures}) != len(pictures):
            raise ValueError(tr('As capas ID3 precisam ter descrições diferentes.'))

    def stage_batch_artwork(self, artwork, pictures, index):
        self.validate_batch_artwork(artwork, pictures)
        artwork.update(pictures=pictures, index=max(0, min(index, len(pictures) - 1)))
        self._batch_artwork_drafts[artwork['source']] = artwork
        self.publish_batch_artwork()

    def metadata_batch_cover_action(self, params):
        import json
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QFileDialog, QInputDialog
        from batch_artwork import CLIPBOARD_MIME, from_file, image_bytes, image_url

        artwork = self._batch_artwork
        if not artwork or artwork['source'] != params.get('source'):
            return
        action = params.get('command')
        pictures, index = list(artwork['pictures']), artwork['index']
        picture = pictures[index] if pictures else None
        clipboard = QGuiApplication.clipboard()
        parent = None

        if action == 'select':
            requested = int(params.get('index', -1))
            if 0 <= requested < len(pictures):
                artwork['index'] = requested
                self.publish_batch_artwork()
            return
        if action == 'discard':
            self._batch_artwork_drafts.pop(artwork['source'], None)
            self.options['metadataBatchArtworkChanges'] = list(self._batch_artwork_drafts)
            self.metadata_batch_artwork(artwork['source'])
            return
        if action in ('add', 'replace'):
            path, _ = QFileDialog.getOpenFileName(parent, tr('Escolher capa'), '', 'Imagens (*.png *.jpg *.jpeg)')
            if not path:
                return
            added = from_file(path)
            if action == 'replace' and picture:
                pictures[index] = dict(picture, data=added['data'], mime=added['mime'])
            else:
                index = len(pictures)
                if any(item['description'] == added['description'] for item in pictures):
                    used = {item['description'] for item in pictures}
                    added['description'] = next(str(number) for number in range(1, len(used) + 1) if str(number) not in used)
                pictures.append(added)
        elif action == 'paste':
            added = self.metadata_batch_clipboard_cover()
            if picture:
                pictures[index] = added
            else:
                pictures.append(added)
        elif picture is None:
            return
        elif action in ('copy', 'cut'):
            data = QMimeData()
            data.setData(CLIPBOARD_MIME, json.dumps(picture).encode('utf-8'))
            image = QImage.fromData(image_bytes(picture))
            if not image.isNull():
                data.setImageData(image)
            clipboard.setMimeData(data)
            if action == 'copy':
                return
            pictures.pop(index)
        elif action == 'remove':
            pictures.pop(index)
        elif action == 'extract':
            import mimetypes

            extension = mimetypes.guess_extension(picture['mime']) or '.img'
            name = Path(artwork['source']).stem + extension
            path, _ = QFileDialog.getSaveFileName(parent, tr('Extrair capa'), name, f'*{extension}')
            if path:
                Path(path).write_bytes(image_bytes(picture))
            return
        elif action == 'type' and artwork['family'] != 'mp4':
            kind = int(params['type'])
            if not 0 <= kind <= 20:
                return
            pictures[index] = dict(picture, type=kind)
        elif action == 'description' and artwork['family'] != 'mp4':
            description, accepted = QInputDialog.getText(parent, tr('Definir descrição da capa'),
                                                          tr('Descrição'), text=picture['description'])
            if not accepted:
                return
            pictures[index] = dict(picture, description=description[:4096])
        elif action == 'crop':
            def cropped(result):
                try:
                    added = from_file(result['path'])
                    if (self._batch_artwork is artwork and index < len(artwork['pictures'])
                            and artwork['pictures'][index] is picture):
                        pictures[index] = dict(picture, data=added['data'], mime=added['mime'])
                        self.stage_batch_artwork(artwork, pictures, index)
                finally:
                    Path(result['path']).unlink(missing_ok=True)

            self.run_task('cover_crop', dict(params, source=image_url(picture)), cropped)
            return
        else:
            return
        self.stage_batch_artwork(artwork, pictures, index)

    def metadata_batch_clipboard_cover(self):
        import base64
        import json
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage
        from batch_artwork import CLIPBOARD_MIME, image_bytes

        clipboard = QGuiApplication.clipboard()
        data = clipboard.mimeData()
        invalid = tr('A área de transferência não contém uma capa válida.')
        if data and data.hasFormat(CLIPBOARD_MIME):
            try:
                raw = bytes(data.data(CLIPBOARD_MIME))
                if len(raw) > 14 * 1024 * 1024:
                    raise ValueError()
                picture = json.loads(raw)
                if (type(picture['type']) is not int or not 0 <= picture['type'] <= 20
                        or not isinstance(picture['description'], str)
                        or not isinstance(picture['mime'], str)
                        or QImage.fromData(image_bytes(picture)).isNull()):
                    raise ValueError()
                return picture
            except (ValueError, TypeError, KeyError):
                raise ValueError(invalid) from None
        path = self.clipboard_image_path()
        image = QImage(path) if path else clipboard.image()
        if image.isNull():
            raise ValueError(invalid)
        encoded = QByteArray()
        buffer = QBuffer(encoded)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buffer, 'PNG'):
            raise ValueError(invalid)
        return dict(data=base64.b64encode(bytes(encoded)).decode('ascii'),
                    mime='image/png', type=3, description='')

    def metadata_batch_targets(self, params):
        selected = set(params.get('sources', [params.get('source')]))
        return [
            row['source'] for row in self.options['metadataBatchRows']
            if row['source'] in selected and not row.get('error')
        ]

    def paste_metadata_batch(self, params):
        from tag_transfer import decode

        sources = self.metadata_batch_targets(params)
        if not sources:
            return
        if not params.get('coverOnly') and self.metadataClipboardAvailable:
            transfer = decode(self.metadata_clipboard_text())
            self._metadata_batch_transfer = transfer
            self.options.update(metadataBatchClipboardFields=transfer['tags'],
                                metadataBatchClipboardSources=sources)
            self.setOption('metadataBatchPaste', True)
            return

        self.stage_selected_batch_covers(sources, self.metadata_batch_clipboard_cover())

    def stage_selected_batch_covers(self, sources, picture=None):
        if not sources:
            return
        drafts = self._batch_artwork_drafts
        focused_artwork = self._batch_artwork or {}
        focused_source = focused_artwork.get('source')

        def loaded(artworks):
            available = {row['source'] for row in self.options['metadataBatchRows'] if not row.get('error')}
            updates = {}
            for source in sources:
                if source not in available:
                    continue
                artwork = drafts.get(source) or (
                    focused_artwork if source == focused_source else artworks.get(source)
                )
                if artwork is None:
                    continue
                pictures = list(artwork['pictures'])
                index = artwork.get('index', next(
                    (index for index, item in enumerate(pictures) if item['type'] == 3), 0
                ))
                if picture is None:
                    if not pictures:
                        continue
                    pictures.pop(index)
                    index = min(index, max(0, len(pictures) - 1))
                else:
                    replacement = picture
                    if artwork['family'] == 'id3' and any(
                        position != index and item['description'] == picture['description']
                        for position, item in enumerate(pictures)
                    ):
                        replacement = dict(picture, description=pictures[index]['description'])
                    pictures[index:index + 1] = [replacement]
                self.validate_batch_artwork(artwork, pictures)
                updates[source] = dict(artwork, source=source, pictures=pictures, index=index)
            drafts.update(updates)
            focused = (self._batch_artwork or {}).get('source')
            if focused in updates:
                self._batch_artwork = updates[focused]
                self.publish_batch_artwork()
            else:
                self.setOption('metadataBatchArtworkChanges', list(drafts))

        action = 'metadata_batch_remove_cover' if picture is None else 'metadata_batch_paste_cover'
        self.run_task(action, {'sources': [
            source for source in sources if source not in drafts and source != focused_source
        ]}, loaded)

    def edit_metadata_batch(self, params):
        from audio_library import FIELDS

        selected = set(params.get('sources') or [])
        sources = [
            row['source'] for row in self.options['metadataBatchRows']
            if row['source'] in selected and not row.get('error')
        ]
        if not sources:
            raise ValueError(tr('Escolha um arquivo de áudio.'))
        transfer = getattr(self, '_metadata_batch_transfer', None)
        pasted_sources = set(self.options['metadataBatchClipboardSources'])
        changes = {
            key: str(value)
            for key, value in dict(params.get('changes') or {}).items()
            if key in FIELDS
        }
        if 'artists' in changes:
            artists = changes['artists']
            changes['artists'] = [value.strip() for value in artists.split(';') if value.strip()]
        matches = self.options['metadataBatchMatches']
        if not pasted_sources.intersection(sources):
            transfer = None
        cover_path = self.options['metadataBatchCoverPath']
        drafts = self._batch_artwork_drafts
        if not changes and not cover_path and not transfer and not any(source in matches or source in drafts for source in sources):
            return
        entries = []
        for source in sources:
            entry = dict(matches.get(source, {}), source=source)
            if transfer and source in pasted_sources:
                entry['changes'] = dict(entry.get('changes', {}), **transfer['tags'])
            elif transfer:
                entry['tag_transfer'] = None
            if source in drafts:
                entry.update(batch_artwork=drafts[source]['pictures'], artwork_signature=drafts[source]['signature'])
            entries.append(entry)

        def saved(result, chosen):
            completed = {entry['path'] for entry in result.get('results', [result]) if entry.get('overwritten')}
            for source in completed:
                if '__cover__' in chosen['preview_selection'].get(source, []):
                    drafts.pop(source, None)
                elif source in drafts:
                    stat = Path(source).stat()
                    drafts[source]['signature'] = [stat.st_size, stat.st_mtime_ns]
            self.options['metadataBatchArtworkChanges'] = list(drafts)
            if self._batch_artwork and self._batch_artwork['source'] in completed:
                self.metadata_batch_artwork(self._batch_artwork['source'])
            self.load_metadata_batch(sources)

        self.review_metadata_edit(
            dict(
                source=sources[0],
                sources=entries,
                changes=changes,
                edit_metadata=True,
                overwrite_original=bool(params.get('overwrite')),
                normalize_volume=False,
                cover_path=cover_path,
                cover_url='',
                lyrics_path='',
                tag_transfer=transfer,
                batch_actions={},
            ),
            on_saved=saved,
        )

    @Slot(str, result=str)
    def positionText(self, value):
        from effects_export import position_text

        try:
            return position_text(value)
        except ValueError:
            return value

    @Slot(result=bool)
    def clipboardHasImage(self):
        data = QGuiApplication.clipboard().mimeData()
        return bool(data and (data.hasImage() or self.clipboard_image_path()))

    def clipboard_image_path(self):
        clipboard = QGuiApplication.clipboard()
        data = clipboard.mimeData()
        if data is None:
            return ''
        paths = [url.toLocalFile() for url in data.urls() if url.isLocalFile()]
        text = clipboard.text().strip().strip('"')
        if text:
            url = QUrl(text)
            if url.isLocalFile():
                paths.append(url.toLocalFile())
            elif not url.scheme() or len(url.scheme()) == 1:
                paths.append(text)
        for value in paths:
            path = Path(value)
            if (
                path.suffix.lower()
                in (
                    '.png',
                    '.jpg',
                    '.jpeg',
                    '.webp',
                    '.gif',
                    '.svg',
                    '.bmp',
                    '.tif',
                    '.tiff',
                    '.avif',
                    '.ico',
                )
                and path.is_file()
            ):
                return str(path)
        return ''

    def schedule_image_preview(self):
        for action in (
            'image_preview',
            'image_gallery_manifest',
            'image_gallery_thumbnail',
        ):
            self.cancel_task(action)
        self.image_preview_timer.start()

    def auto_image_preview(self):
        if (
            self.settings.get('image_background') == 'image'
            and not Path(self.settings.get('image_background_image', '')).is_file()
        ):
            return
        from urllib.parse import urlparse

        try:
            url = urlparse(self.options.get('imageUrl', '').strip())
        except ValueError:
            return
        if self.closed or not (
            self.options.get('imageSource')
            or (url.scheme in ('http', 'https') and url.netloc)
        ):
            return
        self.invoke('image_preview', {})

    def image_result(self, result):
        if result.get('original_preview'):
            self.options['imageOriginalPreview'] = (
                QUrl.fromLocalFile(result['original_preview']).toString()
                + '?v='
                + str(time.time())
            )
        if result.get('image_info'):
            self.options['imageInfo'] = result['image_info']
            self.optionsChanged.emit()
        if result.get('preview'):
            self.options['imagePreview'] = (
                QUrl.fromLocalFile(result['path']).toString() + '?v=' + str(time.time())
            )
            self.optionsChanged.emit()
        else:
            self.show_result(result)

    @Property(bool, notify=metadataClipboardChanged)
    def metadataClipboardAvailable(self):
        return self._metadata_clipboard_available

    @Property(bool, notify=metadataClipboardChanged)
    def metadataBatchCoverClipboardAvailable(self):
        return self._batch_cover_clipboard_available

    def metadata_clipboard_text(self):
        from tag_transfer import MIME

        mime = QGuiApplication.clipboard().mimeData()
        return (
            bytes(mime.data(MIME)).decode('utf-8')
            if mime and mime.hasFormat(MIME)
            else QGuiApplication.clipboard().text()
        )

    def refresh_metadata_clipboard(self):
        from batch_artwork import CLIPBOARD_MIME
        from tag_transfer import decode

        try:
            decode(self.metadata_clipboard_text())
            available = True
        except (ValueError, UnicodeError):
            available = False
        mime = QGuiApplication.clipboard().mimeData()
        cover_available = bool(mime and (mime.hasFormat(CLIPBOARD_MIME) or self.clipboardHasImage()))
        if (available, cover_available) != (self._metadata_clipboard_available, self._batch_cover_clipboard_available):
            self._metadata_clipboard_available = available
            self._batch_cover_clipboard_available = cover_available
            self.metadataClipboardChanged.emit()

    def copy_metadata_tags(self):
        sources = self.options['metadataSources']
        if not sources:
            raise ValueError('Escolha um arquivo de áudio.')

        config = dict(
            source=sources[0],
            record=dict(self.options['metadata']),
            base_transfer=self._metadata_transfer,
            cover_path=(
                ''
                if self.options['cover_path'] == self._metadata_transfer_cover
                else self.options['cover_path']
            ),
            cover_url=self.options.get('metadataCoverUrl', ''),
            lyrics_path=self.options.get('lyrics_path', ''),
        )
        self.run_task('audio_tags_copy', config, self.store_metadata_clipboard)

    def store_metadata_clipboard(self, payload):
        from tag_transfer import MIME, encode
        from PySide6.QtCore import QMimeData

        mime = QMimeData()
        mime.setData(MIME, encode(payload).encode('utf-8'))
        QGuiApplication.clipboard().setMimeData(mime)

    def paste_metadata_tags(self):
        from tag_transfer import decode, cover_file

        if not self.options['metadataSources'] or not self.options['metadata']:
            raise ValueError('Aguarde a leitura dos metadados.')
        payload = decode(self.metadata_clipboard_text())
        from cache_cleanup import root_path

        folder = root_path() / 'metadata-tags'
        preview = cover_file(payload, folder)
        previous = self._metadata_transfer_cover
        if (
            preview
            and previous
            and Path(previous).parent.resolve() == folder.resolve()
            and Path(previous).name.startswith('tag-cover-')
        ):
            Path(previous).unlink(missing_ok=True)
        self._metadata_transfer, self._metadata_transfer_cover = payload, preview
        self.options['metadata'] = dict(self.options['metadata'], **payload['tags'])
        self.options['metadataFields'] = dict(
            self.options['metadataFields'], **dict.fromkeys(payload['tags'], True)
        )
        self.options['lyrics_path'] = ''
        if preview:
            self.options.update(
                cover_path=preview,
                metadataCover=QUrl.fromLocalFile(preview).toString(),
                metadataCoverUrl='',
            )
        self.optionsChanged.emit()

    def identify_metadata_names(self):
        from catalog_match import picker_event

        sources = list(self.options['metadataSources'])
        if not sources or not self.options['metadata']:
            raise ValueError('Aguarde a leitura dos metadados.')
        token = self._metadata_name_token = uuid.uuid4().hex
        self.cancel_task('audio_name_search')
        self.cancel_task('audio_name_details')
        pending, matches, missing = list(sources), {}, []

        def current():
            return (
                not self.closed
                and token == self._metadata_name_token
                and sources == self.options['metadataSources']
            )

        def advance():
            if not current():
                return
            if not pending:
                if not matches:
                    self.message.emit(
                        tr('Identificar pelo nome'),
                        tr('Nenhuma gravação correspondente foi encontrada.'),
                    )
                    return
                self.options['metadataMatches'] = matches if len(sources) > 1 else {}
                first = next(iter(matches.values()))
                self.options['metadata'].update(first['changes'])
                self.options['metadataFields'] = {}
                self.options['metadataCoverUrl'] = (
                    first.get('cover_url', '') if len(sources) == 1 else ''
                )
                if first.get('cover_url'):
                    self.options.update(metadataCover=first['cover_url'], cover_path='')
                self.optionsChanged.emit()
                self.notify(
                    f"{len(matches)}/{len(sources)} · "
                    + tr('Metadados prontos para revisar e salvar.')
                )
                return
            source = pending.pop(0)

            def found(result):
                if not current():
                    return
                if not result['candidates']:
                    missing.append(source)
                    advance()
                    return

                def selected(reply):
                    if not current() or reply.get('cancel'):
                        return
                    chosen = next(
                        (
                            row
                            for row in result['candidates']
                            if row['source_url'] == reply.get('selected_id')
                        ),
                        None,
                    )
                    if chosen is None:
                        return

                    def completed(value):
                        if current():
                            matches[source] = value
                            advance()

                    self.run_task('audio_name_details', {'record': chosen}, completed)

                event = dict(
                    picker_event(result['anchor'], result['candidates']),
                    type='choose_catalog',
                )
                self.present_choice(uuid.uuid4().hex, event, selected)

            config = {'source': source, 'filename': Path(source).name}
            if len(sources) == 1:
                config['record'] = dict(self.options['metadata'])
            self.run_task('audio_name_search', config, found)

        advance()

    def edit_audio(self):
        if 'metadata_undo' in getattr(self, 'tasks', {}):
            raise ValueError('Aguarde o desfazer terminar antes de editar.')
        sources = self.options['metadataSources']
        if not sources:
            raise ValueError('Escolha um arquivo de áudio.')
        from audio_library import FIELDS

        changes = {
            key: value
            for key, value in self.options['metadata'].items()
            if key in FIELDS
            and (len(sources) == 1 or self.options['metadataFields'].get(key, False))
            and (
                len(sources) > 1
                or key not in ('album_artist', 'composer', 'comment')
                or value != self.options.get('metadataOriginal', {}).get(key)
            )
        }
        if isinstance(changes.get('artists'), str):
            original = self.options.get('metadataOriginal', {}).get('artists', [])
            if changes['artists'] == ', '.join(original):
                changes['artists'] = list(original)
            else:
                changes['artists'] = [
                    value.strip()
                    for value in changes['artists'].split(
                        ';' if ';' in changes['artists'] else ','
                    )
                    if value.strip()
                ]
        config = dict(
            source=sources[0],
            changes=changes,
            edit_metadata=True,
            overwrite_original=self.options['overwrite_original'],
            normalize_volume=self.options['normalize_volume'],
            cover_path=(
                ''
                if getattr(self, '_metadata_transfer_cover', '')
                and self.options['cover_path']
                == getattr(self, '_metadata_transfer_cover', '')
                else self.options['cover_path']
            ),
            tag_transfer=getattr(self, '_metadata_transfer', None),
            tag_transfer_cover=bool(
                getattr(self, '_metadata_transfer_cover', '')
                and self.options['cover_path']
                == getattr(self, '_metadata_transfer_cover', '')
            ),
            lyrics_path=self.options['lyrics_path'],
            cover_url=self.options.get('metadataCoverUrl', ''),
        )
        if len(sources) > 1:
            config['sources'] = [
                dict(
                    self.options.get('metadataMatches', {}).get(source, {}),
                    source=source,
                )
                for source in sources
            ]
        config['batch_actions'] = (
            {
                'case': self.options.get('batchCase', 'none'),
                'find': self.options.get('batchFind', ''),
                'replace': self.options.get('batchReplace', ''),
                'fields': [self.options.get('batchTarget', 'title')],
                'number_tracks': self.options.get('batchNumber', False),
                'start': int(self.options.get('batchStart', '1') or 1),
            }
            if len(sources) > 1
            else {}
        )

        self.review_metadata_edit(config)

    def review_metadata_edit(self, config, on_saved=None):
        if self.choice or any(
            key in self.tasks for key in ('metadata_undo', 'metadata_changes_preview', 'audio_edit')
        ):
            raise ValueError(tr('Aguarde a operação atual ou cancele.'))

        def reviewed(report):
            def selected(reply):
                if reply.get('cancel'):
                    return
                from metadata_editing import select

                chosen = select(config, report, reply)
                if not chosen['sources']:
                    return
                chosen['_metadata_transaction'] = str(uuid.uuid4())

                def saved(result):
                    self.options['metadataUndoAvailable'] = __import__(
                        'metadata_undo'
                    ).available()
                    self.optionsChanged.emit()
                    self.show_result(result)
                    if on_saved:
                        on_saved(result, chosen)

                self.run_task('audio_edit', chosen, saved)

            self.present_choice(
                uuid.uuid4().hex,
                dict(type='review_metadata_changes', **report),
                selected,
            )

        self.run_task('metadata_changes_preview', config, reviewed)

    def export_effects(self, unified=None):
        from PySide6.QtWidgets import QFileDialog
        from effects_export import export_config

        model = dict(self.bridge.model or {})
        if unified is None:
            unified = self._page == 'jukebox' and self.bridge.model is not None
        entry = (
            self.bridge.playlist[self.bridge.queue_index]
            if unified and 0 <= self.bridge.queue_index < len(self.bridge.playlist)
            else {}
        )
        record = dict(entry.get('record') or {})
        stream = model.get('_stream') or {}
        source = (
            model.get('source')
            or stream.get('source_url')
            or record.get('source_url')
            or stream.get('url')
            if unified
            else self.options['effectsSource']
        )
        if not source:
            raise ValueError('Abra um arquivo de áudio primeiro.')
        if unified:
            record.update(
                media_title=model.get('media_title') or self.bridge.state['title'],
                media_artist=model.get('media_artist') or self.bridge.state['artist'],
            )
            if model.get('album'):
                record['album'] = model['album']
            if model.get('cover_url'):
                record['cover_url'] = model['cover_url']
            effects = dict(self.bridge._effects)
            config = export_config(
                source, record, cover_data=self.bridge.state['cover'], **effects
            )
        else:
            config = export_config(
                source,
                self.options['effectsRecord'],
                cover_data=self.options['effectsCover'],
                **{
                    key: self.options[key]
                    for key in ('speed', 'reverb', 'keep_pitch', 'pitch_shift')
                },
            )
        if self.options.get('exportSegment'):
            from effects_export import segment_times

            config['segment_start'], config['segment_end'] = segment_times(
                self.options.get('exportStart', ''), self.options.get('exportEnd', '')
            )
            config['export_name'] += ' - trecho'
        fmt = self.options['effectFormat'].lower()
        folder = Path(self.settings.get('folder') or Path.home() / 'Downloads' / 'Onda')
        target, _ = QFileDialog.getSaveFileName(
            None,
            tr('Exportar música'),
            str(folder / (config['export_name'] + '.' + fmt)),
            tr('Áudio') + ' (*.' + fmt + ')',
        )
        if not target:
            return
        if not Path(target).suffix:
            target += '.' + fmt
        if Path(source).resolve() == Path(target).resolve():
            raise ValueError('Escolha outro nome para preservar o original.')
        identity = uuid.uuid4().hex
        cancel = threading.Event()
        self.active[identity] = {
            'cancel': cancel,
            'process': None,
            'operation': 'effects_export',
        }
        self.statusChanged.emit()
        config.update(
            output=target,
            ffmpeg=self.settings.get('ffmpeg', ''),
            replace=Path(target).exists(),
            bitrate=320,
            conversion_threads=self.settings.get('conversion_threads', 'Automático'),
            youtube_cookies_file=self.config().get('youtube_cookies_file', ''),
            youtube_user_agent=self.config().get('youtube_user_agent', ''),
        )
        self.launch_thread(
            lambda: self.process_worker(identity, config, cancel, 'effects_worker.py')
        )
        self.notify('Exportando a música inteira…')

    def settings_file_action(self, action):
        from PySide6.QtWidgets import QFileDialog
        from advanced_options import export_settings, import_settings

        if action == 'restore_settings':
            self.confirm(
                'Restaurar configurações',
                'Restaurar todas as configurações?',
                self.reset_settings,
            )
            return
        if action in ('import_settings', 'import_playlist'):
            path, _ = QFileDialog.getOpenFileName(
                None,
                tr('Importar arquivo'),
                '',
                tr('Arquivos (*.json *.txt *.csv *.m3u *.m3u8)'),
            )
            if not path:
                return
            if action == 'import_settings':
                raw = Path(path).read_text(encoding='utf-8-sig')
                for key, value in import_settings(json.loads(raw), 'windows').items():
                    self.setSetting(key, value)
            else:
                self.accept_files('playlist_import', [path])
            return
        path, _ = QFileDialog.getSaveFileName(
            None,
            tr('Exportar arquivo'),
            'onda.json' if action == 'export_settings' else 'onda.m3u',
            (
                'JSON (*.json)'
                if action == 'export_settings'
                else tr('M3U (*.m3u);;Texto (*.txt)')
            ),
        )
        if not path:
            return
        if action == 'export_settings':
            text = json.dumps(
                export_settings(self.settings, 'windows'), ensure_ascii=False, indent=2
            )
        else:
            from playlist_files import export_text, export_local_text

            if action == 'export_playlist':
                text = export_text(
                    self.models['playlists'].rows,
                    m3u=Path(path).suffix.lower() == '.m3u',
                )
            else:
                text = export_local_text(
                    self.models['history'].rows, m3u=Path(path).suffix.lower() == '.m3u'
                )
        Path(path).write_text(text, encoding='utf-8')
        self.notify('Arquivo exportado.')

    def reset_settings(self):
        for key, value in self.defaults.items():
            self.setSetting(key, value)

    def queue_finished(self):
        action = self.settings.get('finish_action', 'Nenhuma')
        if (
            self.settings.get('notifications_enabled', True)
            and action in ('Som', 'Som e notificação')
            and os.name == 'nt'
        ):
            import winsound

            winsound.PlaySound(
                'SystemNotification', winsound.SND_ALIAS | winsound.SND_ASYNC
            )
        if (
            self.settings.get('notifications_enabled', True)
            and self.tray
            and action in ('Notificação', 'Som e notificação')
        ):
            self.tray.show()
            self.tray.showMessage('ONDA', tr('Fila finalizada'))
        if action == 'Desligar PC':
            self.confirm(
                'Desligar PC',
                'A fila terminou. Desligar o PC após 60 segundos?',
                self.shutdown_countdown,
            )

    def shutdown_countdown(self):
        self.shutdown_timer.start()
        self.present_choice(
            uuid.uuid4().hex,
            {
                'type': 'power_countdown',
                'title': tr('Desligar PC'),
                'message': tr('O PC será desligado após 60 segundos.'),
            },
            lambda reply: self.shutdown_timer.stop(),
        )

    def perform_shutdown(self):
        if not self.active and not self.tasks:
            subprocess.run(
                ['shutdown.exe', '/s', '/t', '0'],
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )

    def clipboard_changed(self):
        if not self.settings.get('clipboard_links'):
            return
        from clipboard_links import recognize_link

        candidate = recognize_link(QGuiApplication.clipboard().text())
        if candidate and candidate['key'] not in self.clipboard_seen:
            self.clipboard_seen.add(candidate['key'])
            self.confirm(
                'Link copiado',
                'Deseja iniciar o download?\n' + candidate['url'],
                lambda: self.enqueue([candidate['url']], start=True),
            )

    def tick(self):
        now = time.monotonic()
        elapsed = max(0, now - getattr(self, 'effects_timer_clock', now))
        self.effects_timer_clock = now
        if self.player.active and self.preview_kind == 'effects':
            stop = self.options['effectsStopRemaining']
            switch = self.options['effectsSwitchRemaining']
            if stop > 0:
                self.options['effectsStopRemaining'] = max(0, stop - elapsed)
                if self.options['effectsStopRemaining'] == 0:
                    self.invoke('effects_stop', {})
                    self.options['effectsStopMinutes'] = 0
            if switch > 0 and self.player.active:
                self.options['effectsSwitchRemaining'] = max(0, switch - elapsed)
                if self.options['effectsSwitchRemaining'] == 0:
                    self.advance_effects(automatic=True)
                    self.options['effectsSwitchRemaining'] = (
                        self.options['effectsTrackMinutes'] * 60
                    )
            if stop > 0 or switch > 0:
                self.optionsChanged.emit()
        if self.running and time.monotonic() - getattr(self, 'last_clock', 0) > 1:
            self.last_clock = time.monotonic()
            self.statusChanged.emit()
        for _ in range(30):
            try:
                identity, event = self.title_events.get_nowait()
            except queue.Empty:
                break
            self.on_event(identity, event)
        from advanced_options import schedule_allowed

        allowed = schedule_allowed(self.settings)
        if not allowed:
            self.schedule_blocked = False
        if self.running and not allowed and not self.manual_queue:
            for identity in list(self.active):
                job = self.job_by_id(identity)
                if job is not None and not job.get('_paused'):
                    job['_paused'] = True
                    job['_pause_reason'] = 'schedule'
                    self.stop_job(identity)
        elif (
            allowed or (self.running and self.manual_queue)
        ) and not self.schedule_blocked:
            if allowed and self._scheduled_pauses:
                for job in self._scheduled_pauses:
                    job['state'] = 'Na fila'
                    job.pop('_pause_reason', None)
                self.refresh_queue()
            if self.running:
                self.fill_queue()
            elif self.settings.get('schedule_enabled') and any(
                job['state'] == 'Na fila' for job in self.jobs
            ):
                self.begin_queue()
        if self.shell:
            self.sync_taskbar_media()
            active = [
                job['percent']
                for identity in self.active
                if (job := self.job_by_id(identity)) is not None
            ]
            self.shell.progress(
                sum(active) / len(active) if active else None,
                self.paused_all,
                self.settings.get('taskbar_progress', True),
            )
        self.effects_tails = [tail for tail in self.effects_tails if tail.active]
        if (
            self.preview_kind == 'effects'
            and getattr(self, 'effects_transport', False)
            and not self.options['effectsPaused']
        ):
            remaining = (
                self.options['duration'] - self.player.position_snapshot()
            ) / max(0.5, self.options['speed'] / 100)
            fade = self.effects_transition_seconds()
            if (
                self.player.active
                and remaining <= fade
                or self.options['previewActive']
                and not self.player.active
            ):
                self.advance_effects(automatic=True)
        for text in self.player.messages():
            self.notify(text)
        if self.options['previewActive'] != self.player.active:
            if (
                not self.player.active
                and self.preview_kind == 'effects'
                and getattr(self, 'effects_transport', False)
                and not self.options['effectsPaused']
            ):
                self.options['position'] = self.options['duration']
            self.options['previewActive'] = self.player.active
            self.optionsChanged.emit()
        if self.shutdown_timer.isActive() and (self.active or self.tasks):
            self.shutdown_timer.stop()
        if (
            self.player.active
            and self.preview_kind == 'effects'
            and not self.preview_timer.isActive()
        ):
            self.options['position'] = self.player.position_snapshot()
            from synced_lyrics import line_at

            self.options['lyricText'] = (
                line_at(self.lyrics, self.options['position'])
                if self.settings.get('synced_lyrics')
                else ''
            )
            self.optionsChanged.emit()

    def sync_taskbar_media(self):
        if not self.shell:
            return
        opened = bool(self.bridge.model)
        can_next = opened and (
            self.bridge.normal_next_index() is not None
            or bool(getattr(self.bridge, '_queue_priority', None))
        )
        commands = {
            'previous': self.bridge.previousTrack,
            'toggle': self.bridge.playPause,
            'next': self.bridge.nextTrack,
        }
        for _ in range(8):
            try:
                command = self.shell.thumbnail_events.get_nowait()
            except queue.Empty:
                break
            if opened and command in commands and (command != 'next' or can_next):
                commands[command]()
                opened = bool(self.bridge.model)
                can_next = opened and (
                    self.bridge.normal_next_index() is not None
                    or bool(getattr(self.bridge, '_queue_priority', None))
                )
        try:
            self.shell.thumbnail(
                opened,
                playing=self.bridge._state['playing']
                and not self.bridge.paused.is_set(),
                previous=opened,
                next=can_next,
            )
        except OSError:
            pass  # Shell controls must never interrupt audio or the main window.

    def setup_shell(self):
        from PySide6.QtWidgets import QSystemTrayIcon, QMenu
        from types import SimpleNamespace

        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(QGuiApplication.windowIcon(), self)
            self.tray_menu = QMenu()
            self.tray_menu.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            self.tray_menu.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
            self.tray_menu.setAttribute(
                Qt.WidgetAttribute.WA_TranslucentBackground, True
            )
            self.tray_menu.addAction(tr('Abrir ONDA'), self.restore)
            self.tray_menu.addAction(tr('Baixar pendentes'), self.start_queue)
            self.tray_menu.addAction(tr('Parar downloads'), self.stop_queue)
            self.tray_menu.addAction(tr('Sair'), lambda: self.requestClose(True))
            self.tray_menu.aboutToShow.connect(self.refresh_tray_style)
            # Windows' native tray menu ignores QWidget styles and rounded corners.
            # Use our Qt popup there; other platforms retain their tray integration.
            if sys.platform != 'win32':
                self.tray.setContextMenu(self.tray_menu)
            self.tray.activated.connect(self.tray_activated)
        try:
            from windows_shell import WindowsShell

            self.shell = WindowsShell(
                SimpleNamespace(winfo_id=lambda: int(self.window.winId()))
            )
        except OSError:
            self.shell = None

    def refresh_open_tray_style(self):
        menu = getattr(self, 'tray_menu', None)
        if menu is not None and menu.isVisible():
            self.refresh_tray_style()

    def refresh_tray_style(self):
        menu = getattr(self, 'tray_menu', None)
        if menu is None:
            return
        colors = self.bridge.palette
        scale = self.bridge.spacing
        font = QGuiApplication.font()
        font.setPointSizeF(10 * self.bridge.fontScale)
        menu.setFont(font)
        menu.setStyleSheet(
            'QMenu { background-color: %(surface)s; color: %(text)s; '
            'border: 1px solid %(line)s; border-radius: 9px; padding: 6px; }'
            'QMenu::item { padding: %(vertical)spx %(horizontal)spx; '
            'margin: 2px; border-radius: 6px; }'
            'QMenu::item:selected { background-color: %(selected)s; color: %(accent)s; }'
            'QMenu::item:disabled { color: %(disabled)s; }'
            'QMenu::separator { height: 1px; background: %(line)s; margin: 5px 8px; }'
            % dict(colors, vertical=round(8 * scale), horizontal=round(16 * scale))
        )

    def tray_activated(self, reason):
        from PySide6.QtWidgets import QSystemTrayIcon

        if (
            reason == QSystemTrayIcon.ActivationReason.Context
            and sys.platform == 'win32'
        ):
            menu = getattr(self, 'tray_menu', None)
            if menu is not None:
                from PySide6.QtGui import QCursor

                menu.popup(QCursor.pos())
                menu.activateWindow()
            return
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.restore()

    @Slot(bool)
    def suspendShortcuts(self, value):
        self.shortcuts_suspended = value
        for shortcut in self.shortcuts:
            shortcut.setEnabled(not value)

    @Slot(str, int, int, result=bool)
    def captureShortcut(self, action, key, modifiers):
        from shortcut_options import canonical

        keys = {
            Qt.Key.Key_Return: 'Return',
            Qt.Key.Key_Enter: 'Return',
            Qt.Key.Key_Tab: 'Tab',
            Qt.Key.Key_Backtab: 'Tab',
            Qt.Key.Key_Up: 'Up',
            Qt.Key.Key_Down: 'Down',
            Qt.Key.Key_Left: 'Left',
            Qt.Key.Key_Right: 'Right',
            Qt.Key.Key_Home: 'Home',
            Qt.Key.Key_End: 'End',
            Qt.Key.Key_PageUp: 'Prior',
            Qt.Key.Key_PageDown: 'Next',
            Qt.Key.Key_Delete: 'Delete',
            Qt.Key.Key_Backspace: 'BackSpace',
            Qt.Key.Key_Comma: 'comma',
            Qt.Key.Key_Space: 'space',
        }
        name = keys.get(key)
        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
            name = 'F' + str(key - Qt.Key.Key_F1 + 1)
        elif Qt.Key.Key_A <= key <= Qt.Key.Key_Z or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
            name = chr(key).lower()
        mods = [
            name
            for flag, name in (
                (Qt.KeyboardModifier.ControlModifier, 'Control'),
                (Qt.KeyboardModifier.AltModifier, 'Alt'),
                (Qt.KeyboardModifier.ShiftModifier, 'Shift'),
            )
            if modifiers & flag.value
        ]
        if key == Qt.Key.Key_Backtab and 'Shift' not in mods:
            mods.append('Shift')
        try:
            if not name or modifiers & Qt.KeyboardModifier.MetaModifier.value:
                raise ValueError('Atalho inválido.')
            self.dispatch(
                'shortcut_set',
                {
                    'key': action,
                    'sequence': canonical('<' + '-'.join(mods + [name]) + '>'),
                },
            )
            return True
        except ValueError as error:
            self.notify(error)
            self.message.emit(tr('Atalhos'), error_text(error))
            return False

    def bind_shortcuts(self):
        from shortcut_options import effective_bindings, display_shortcut

        for shortcut in self.shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self.shortcuts = []
        if self.window is None:
            return
        for sequence, action in effective_bindings(
            self.settings.get('shortcut_keys', '{}')
        ).items():
            shortcut = QShortcut(
                QKeySequence(
                    display_shortcut(sequence)
                    .replace('Prior', 'PgUp')
                    .replace('Next', 'PgDown')
                ),
                self.window,
            )
            shortcut.activated.connect(lambda action=action: self.shortcut(action))
            shortcut.setEnabled(not self.shortcuts_suspended)
            self.shortcuts.append(shortcut)

    def shortcut(self, action):
        pages = self.settings.get('tab_order', list(PAGES))
        visible = [key for key in pages if key not in self.hiddenTabs]
        if action.startswith('tab:'):
            index = int(action[4:])
            if index < len(visible):
                self.selectNavigationPage(visible[index])
        elif action in ('next', 'previous'):
            key = 'effects' if self._page == 'jukebox' else self._page
            self.selectNavigationPage(
                visible[
                    (visible.index(key) + (1 if action == 'next' else -1))
                    % len(visible)
                ]
            )
        elif action in ('links', 'queue', 'history', 'search'):
            self.selectPage(
                {'links': 'downloads', 'search': 'catalog'}.get(action, action)
            )
        elif action == 'settings':
            self.showSettings()
        elif action == 'metadata':
            self.showMetadata()
        elif action == 'help':
            self.showShortcuts()
        elif action == 'start':
            self.start_queue()
        elif action == 'stop':
            self.stop_queue()
        elif action == 'download':
            self.enqueue(self.options['links'].splitlines(), start=True)
        elif action == 'add':
            self.enqueue(self.options['links'].splitlines())
        elif action in ('retry', 'up', 'down', 'prioritize', 'clear'):
            self.queue_action('priority' if action == 'prioritize' else action)
        elif action == 'folder':
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.settings['folder']))
        elif action in ('log', 'failures'):
            self.dispatch('logs' if action == 'log' else action, {})

    @Slot()
    def restore(self):
        state = self.window.windowState()
        if state != Qt.WindowState.WindowMinimized:
            self.remember_window_state(state)
        if self.restore_state == Qt.WindowState.WindowMaximized:
            self.window.showMaximized()
        elif self.restore_state == Qt.WindowState.WindowFullScreen:
            if state == Qt.WindowState.WindowMinimized:
                self.window.showNormal()
            self.window.showFullScreen()
        else:
            self.window.showNormal()
        self.window.raise_()
        self.window.requestActivate()
        if self.tray:
            self.tray.hide()

    @Slot()
    @Slot(bool)
    def requestClose(self, force=False):
        self.save_playback_session()
        self.save_window_layout()
        if (
            not force
            and self.settings.get('close_behavior') == 'Minimizar para a bandeja'
            and self.tray
        ):
            self.persist()
            self.save_queue()
            self.tray.show()
            self.window.hide()
            return
        if set(self.tasks) - self.background_tasks:
            self.notify('Cancele ou aguarde as operações antes de fechar o ONDA.')
            return
        for action in list(self.background_tasks):
            self.cancel_task(action)
        if self.active:
            self.closing = True
            self.stop_queue()
            return
        self.shutdown_timer.stop()
        self.persist()
        self.save_queue()
        QGuiApplication.exit(0)

    def shutdown(self):
        if self.closed:
            return
        if getattr(self, 'instagram_session', None):
            self.instagram_session.close()
        self.discord_presence.close()
        self.remote_control.stop(remember_disabled=False)
        self.save_playback_session()
        self.session_timer.stop()
        self.session_seek_timer.stop()
        if getattr(self, '_session_writer', None):
            self._session_writer.close()
        for tail in self.effects_tails:
            tail.close()
        self.save_window_layout()
        if hasattr(self, 'window_save_timer'):
            self.window_save_timer.stop()
        self.closed = True
        self.card_timer.stop()
        self.card_requests.clear()
        self.history_timer.stop()
        self.history_requests.clear()
        self.history_requested.clear()
        self.shutdown_timer.stop()
        self.title_lookup.shutdown()
        self.preview_timer.stop()
        self.timer.stop()
        self.save_timer.stop()
        self.player.close()
        self.persist()
        self.save_queue()
        for cancel in self.tasks.values():
            cancel.set()
        for identity in list(self.active):
            self.stop_job(identity)
        self.bridge.config_provider = None
        self.bridge.media_state_provider = None
        self.bridge.media_command_handler = None
        if self.shell:
            self.shell.close()
            self.shell = None
        if self.tray:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
        deadline = time.monotonic() + 3
        for thread in self.tasks_threads:
            thread.join(timeout=max(0, deadline - time.monotonic()))
        if getattr(self, '_queue_writer', None):
            self._queue_writer.close()

    def music_overrides(self, record):
        from engine import MODES

        mode = MODES.get(self.settings.get('playlist_mode'), 'mp3')
        if mode not in ('mp3', 'm4a', 'flac', 'original'):
            mode = 'mp3'
        catalog_record = dict(record)
        if '_catalog_id' in catalog_record:
            catalog_record['id'] = catalog_record.pop('_catalog_id')
        return {
            'catalog_record': catalog_record,
            'display_name': self.record_name(record),
            'playlist': False,
            'mode': mode,
            'audio_quality': (
                self.settings.get('playlist_m4a_quality', '256 kbps')
                if mode == 'm4a'
                else self.settings.get('playlist_mp3_quality', '320 kbps')
            ),
        }

    def choose_download_format(self, record):
        from engine import MP3_QUALITIES, M4A_QUALITIES

        defaults = self.music_overrides(record)
        qualities = {'mp3': list(MP3_QUALITIES), 'm4a': list(M4A_QUALITIES)}
        saved = {
            mode: self.settings.get('playlist_' + mode + '_quality', choices[0])
            for mode, choices in qualities.items()
        }
        saved = {
            mode: value if value in qualities[mode] else qualities[mode][0]
            for mode, value in saved.items()
        }

        def chosen(reply):
            if reply.get('cancel'):
                return
            mode = reply.get('mode')
            if mode not in ('mp3', 'm4a', 'flac', 'original'):
                return
            overrides = dict(defaults, mode=mode, simple_download_ui=False)
            if mode in qualities:
                quality = reply.get('quality')
                if quality not in qualities[mode]:
                    return
                overrides['audio_quality'] = quality
            self.enqueue(
                [record['source_url']],
                overrides=overrides,
                start=reply.get('start') is True,
            )
            if reply.get('start') is True:
                self.selectDownloadSection(False)
                self.selectPage('queue')

        self.present_choice(
            uuid.uuid4().hex,
            {
                'type': 'choose_download_format',
                'record': record,
                'mode': defaults['mode'],
                'qualities': qualities,
                'savedQualities': saved,
            },
            chosen,
        )

    def update_playlist(self):
        def loaded(result):
            self.collection_loaded(result)

            def compared(value):
                self.collection_compared(value)
                self.enqueue_tracks(
                    [
                        self.models['playlists'].rows[item['index']]
                        for item in value['items']
                        if item['state'] == 'missing'
                    ],
                    start=True,
                )

            self.run_task(
                'compare_collection',
                {
                    'url': self.options['playlistUrl'],
                    'tracks': self.models['playlists'].rows,
                    'history': self.library.comparison_history(),
                    'queued': self.jobs,
                    'database': str(self.library.path),
                },
                compared,
            )

        self.run_task('collection', {'url': self.options['playlistUrl']}, loaded)

    @Slot(bool)
    def setMiniPlayerActive(self, active):
        self._mini_active = active
        self.bridge._mini_active = active

    @Slot(str, result=str)
    def backdropUrl(self, source):
        import base64

        return (
            'image://backdrop/'
            + base64.urlsafe_b64encode(source.encode('utf-8'))
            .decode('ascii')
            .rstrip('=')
            if source
            else ''
        )

    @Slot(QObject)
    def roundMiniPlayer(self, window):
        from PySide6.QtGui import QPainterPath, QRegion

        # Rectangle.clip only clips to a rectangle in Qt Quick. Mask the window
        # itself so the artwork and glass layers also respect its rounded edge.
        outline = QPainterPath()
        outline.addRoundedRect(0, 0, window.width(), window.height(), 20, 20)
        window.setMask(QRegion(outline.toFillPolygon().toPolygon()))

    @Slot(QObject)
    def openMiniPlayer(self, window):
        # Owned windows are minimized with their owner on Windows.
        window.setTransientParent(None)
        if self.settings.get('minimize_on_miniplayer', True):
            self.window.showMinimized()
        window.showNormal()
        self.roundMiniPlayer(window)
        window.raise_()
        window.requestActivate()

    @Slot(QObject, bool)
    def pinPlayer(self, window, pinned):
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes

            function = ctypes.windll.user32.SetWindowPos
            function.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
            ]
            function.restype = wintypes.BOOL
            if not function(
                int(window.winId()),
                -1 if pinned else -2,
                0,
                0,
                0,
                0,
                0x0001 | 0x0002 | 0x0010,
            ):
                raise ctypes.WinError()
        else:
            geometry = window.geometry()
            window.setFlag(Qt.WindowStaysOnTopHint, pinned)
            window.show()
            window.setGeometry(geometry)

    @Slot()
    def openLyrics(self):
        self.lyricsRequested.emit()

    def jukebox_lyrics_source(self):
        model = self.bridge.model or {}
        source = str(model.get('source') or '')
        if not source and model.get('_stream'):
            import hashlib

            identity = str(
                model['_stream'].get('source_url') or model['_stream'].get('url') or ''
            )
            source = 'onda-stream-' + hashlib.sha256(identity.encode()).hexdigest()
        return source

    def load_opened_file_lyrics(self):
        index = self.bridge.queue_index
        if not 0 <= index < len(self.bridge.playlist) or self.bridge.playlist[index].get('kind') != 'file':
            return
        source = self.jukebox_lyrics_source()
        if source and getattr(self, '_lyric_source', None) != source:
            self.lyricsFrame(True, include_lines=False)
        elif source and not getattr(self, '_jukebox_lyrics', []):
            self._jukebox_lyrics = self.bridge.local_track_lyrics(source)

    @Slot(result='QVariantMap')
    @Slot(bool, result='QVariantMap')
    def lyricsClock(self, jukebox=True):
        return self.lyricsFrame(jukebox, include_lines=False)

    @Slot(result='QVariantList')
    def lyricsDocument(self):
        return getattr(self, '_lyrics_display_lines', [])

    @Slot(bool, result='QVariantMap')
    def lyricsFrame(self, jukebox=None, include_lines=True):
        from synced_lyrics import karaoke_at

        if jukebox is None:
            jukebox = True
        source = (
            self.jukebox_lyrics_source() if jukebox else self.options['effectsSource']
        )
        position = self.options['position']
        duration = self.options['duration']
        if jukebox:
            model = self.bridge.model or {}
            beats = model.get('beats', [])
            index = min(int(self.bridge._position), max(0, len(beats) - 2))
            position = (
                beats[index] + (beats[index + 1] - beats[index]) * self.bridge._phase
                if len(beats) > 1
                else 0
            )
            duration = model.get('duration', 0)
            if model.get('_stream'):
                position = self.bridge.sourcePosition
        key = source if jukebox else 'effects'
        if jukebox and getattr(self, '_lyric_source', None) != key:
            self._lyric_source = key
            from synced_lyrics import read_lrc

            try:
                self._jukebox_lyrics = self.bridge.local_track_lyrics(source) or (
                    read_lrc(str(Path(source).with_suffix('.lrc')))
                    if (self.bridge.model or {}).get('source')
                    else []
                )
            except (OSError, ValueError):
                self._jukebox_lyrics = []
            if not self._jukebox_lyrics and source:
                QTimer.singleShot(
                    0,
                    lambda: self.dispatch(
                        'lyrics_online', {'automatic': True, 'jukebox': True}
                    ),
                )
        rows = (
            (
                getattr(self, '_jukebox_lyrics', [])
                or (self.lyrics if source == self.options['effectsSource'] else [])
            )
            if jukebox
            else self.lyrics
        )
        import bisect

        lyric_position = position
        if (
            jukebox
            and duration > 0
            and position >= duration
            and not self.bridge.state['playing']
        ):
            lyric_position = next(
                (at for at, text in reversed(rows) if text.strip()), position
            )
        active = bisect.bisect_right(rows, lyric_position, key=lambda row: row[0]) - 1
        import re

        # The 100 ms playback clock changes the active verse, not the whole
        # lyric document. Avoid stripping every line on each clock update.
        display_key = (key, tuple(rows))
        if display_key != getattr(self, '_lyrics_display_key', None):
            self._lyrics_display_key = display_key
            self._lyrics_revision = getattr(self, '_lyrics_revision', 0) + 1
            self._lyrics_display_lines = [
                dict(time=row[0], text=re.sub(r'<[^>]+>', '', row[1])) for row in rows
            ]
        lines = self._lyrics_display_lines
        return dict(
            text=karaoke_at(rows, lyric_position),
            **({'lines': lines} if include_lines else {}),
            revision=getattr(self, '_lyrics_revision', 0),
            active=active,
            position=position,
            duration=duration,
            jukebox=jukebox,
        )

    @Slot(float, bool)
    def seekLyrics(self, seconds, jukebox):
        if jukebox:
            import bisect

            beats = (self.bridge.model or {}).get('beats', [])
            if beats:
                self.bridge.seek(max(0, bisect.bisect_right(beats, seconds) - 1))
        else:
            self.setOption('position', seconds)

    def load_lyrics(self, path, selected=False):
        from synced_lyrics import read_lrc, line_at

        try:
            rows = read_lrc(path) if selected or Path(path).is_file() else []
            if selected and not rows:
                raise ValueError('Nenhum tempo válido na letra LRC.')
        except (ValueError, OSError) as error:
            if selected:
                self.message.emit(tr('Importar letra LRC'), error_text(error))
                return
            rows = []
        self.lyrics = rows
        self.options['effectLyricsName'] = Path(path).name if rows else ''
        if selected:
            self.setSetting('synced_lyrics', True)
        self.options['lyricText'] = (
            line_at(rows, self.options['position'])
            if self.settings.get('synced_lyrics')
            else ''
        )
        self.optionsChanged.emit()

    def effects_media_state(self):
        if (
            self.closed
            or self.media_owner != 'effects'
            or not self.options['effectsSource']
        ):
            return None
        record = self.options.get('effectsRecord') or {}
        active = self.preview_kind == 'effects' and self.player.active
        paused = bool(self.options.get('effectsPaused'))
        return dict(
            owner='effects',
            title=record.get('title') or Path(self.options['effectsSource']).stem,
            artist=', '.join(record.get('artists') or []),
            cover=self.options.get('effectsCover', ''),
            playing=active or paused,
            paused=paused and not active,
            previous=True,
            next=bool(self.options['effectsQueue'])
            and (
                self.options['effectsRepeat'] == 'Todas'
                or self.options['effectsQueueIndex'] + 1
                < len(self.options['effectsQueue'])
            ),
        )

    def media_command(self, button):
        state = self.effects_media_state()
        if not state:
            return False
        if button == 0 and not self.player.active:
            self.dispatch('effects_play_pause', {})
        elif button == 1 and self.player.active:
            self.dispatch('effects_play_pause', {})
        elif button == 2:
            self.dispatch('effects_stop', {})
        elif button == 6:
            self.dispatch('effects_next', {})
        elif button == 7:
            self.dispatch('effects_previous', {})
        return True

    def pause_effects_for_jukebox(self):
        self.media_owner = 'jukebox'
        if self.preview_kind != 'effects':
            return
        if self.player.active:
            self.options['position'] = self.player.position_snapshot()
        self.player.stop()
        self.preview_timer.stop()
        for tail in self.effects_tails:
            tail.stop()
        self.effects_tails = []
        self.options.update(previewActive=False, effectsPaused=True)
        self.optionsChanged.emit()

    def preview_catalog_track(self, record):
        source = record['source_url']
        if (
            self.preview_kind == 'catalog'
            and self.preview_source == source
            and (self.player.active or 'catalog_preview' in self.tasks)
        ):
            self.stop_preview()
            return
        self.stop_preview()
        duration = int(self.settings['search_preview_duration'].split()[0])
        if record.get('preview_url'):
            self.start_preview(record['preview_url'], 'catalog', identity=source,
                               duration=duration)
            return

        self.preview_kind = 'catalog'
        self.preview_source = source
        self.options.update(previewKind='catalog', previewSource=source)
        self.optionsChanged.emit()

        def resolved(stream):
            self.start_preview(stream['url'], 'catalog', identity=source, duration=duration,
                               http_headers=stream['headers'])

        self.notify('Procurando áudio para a prévia…')
        self.run_task('catalog_preview', {'record': record}, resolved)

    def start_preview(self, source, kind, identity=None, processed=None, **options):
        self.preview_timer.stop()
        self.cancel_task('normalize_preview')
        self.preview_kind = kind
        self.preview_source = identity or source
        self.player.play(source, self.settings.get('ffmpeg', ''), **options)
        if kind == 'effects':
            self.media_owner = 'effects'
            self.bridge.sync_media()
        self.options.update(
            previewActive=self.player.active,
            previewKind=kind,
            previewSource=self.preview_source,
            previewProcessed=(
                self.last_preview_processed if kind == 'effects' else bool(processed)
            ),
        )
        self.optionsChanged.emit()

    def stop_preview(self):
        for tail in self.effects_tails:
            tail.stop()
        self.effects_tails = []
        self.preview_timer.stop()
        self.cancel_task('normalize_preview')
        if 'catalog_preview' in self.tasks:
            self.cancel_task('catalog_preview')
        self.player.stop()
        self.preview_kind = ''
        self.preview_source = ''
        self.options.update(previewActive=False, previewKind='', previewSource='')
        self.optionsChanged.emit()

    def effects_transition_seconds(self):
        return (
            max(1, min(10, int(self.settings.get('jukebox_transition_seconds', 2))))
            if self.settings.get('jukebox_gradual_transition', True)
            else 0
        )

    def advance_effects(self, automatic=False):
        import random

        rows = self.options['effectsQueue']
        current = self.options['effectsQueueIndex']
        repeat = self.options['effectsRepeat']
        if automatic and repeat == 'Uma' and self.options['effectsSource']:
            self.options['position'] = 0
            self.play_effects_preview()
            return
        target = current + 1
        if target >= len(rows):
            if repeat != 'Todas' or not rows:
                return
            target = 0
        if self.options['effectsShuffle'] and target < len(rows):
            choices = [i for i in range(target, len(rows)) if i != current]
            chosen = random.choice(choices) if choices else target
            rows[target], rows[chosen] = rows[chosen], rows[target]
        self.play_effects_entry(target)

    def play_effects_entry(self, index):
        rows = self.options['effectsQueue']
        if not 0 <= index < len(rows):
            return
        if self.bridge.state.get('playing') and not self.bridge.state.get('paused'):
            self.bridge.playPause()
        row = rows[index]
        if row.get('error'):
            self.dispatch('effects_queue_retry', {'index': index})
            return
        fade = min(self.effects_transition_seconds(), row['duration'] / 2)
        from audio_tools import PreviewPlayer

        if self.player.active and self.preview_kind == 'effects' and fade:
            outgoing = self.player
            position = outgoing.position_snapshot()
            remaining = (self.options['duration'] - position) / max(
                0.5, self.options['speed'] / 100
            )
            if remaining > fade + 0.5:
                outgoing.play(
                    self.options['effectsSource'],
                    self.settings.get('ffmpeg', ''),
                    speed=self.options['speed'],
                    reverb=self.options['reverb'],
                    start=position,
                    duration=fade,
                    keep_pitch=self.options['keep_pitch'],
                    full_track=True,
                    volume=self.options['effectsVolume'],
                    fade_out=fade,
                )
            self.effects_tails.append(outgoing)
            self.player = PreviewPlayer()
        else:
            self.player.stop()
        self.preview_timer.stop()
        self.options.update(
            effectsSource=row['source'],
            effectsRecord=row['record'],
            effectsCover=row.get('cover_url', ''),
            duration=row['duration'],
            position=0,
            effectsQueueIndex=index,
            effectsPaused=False,
        )
        self.load_lyrics(str(Path(row['source']).with_suffix('.lrc')))
        self.effects_transport = True
        self.last_preview_processed = True
        self.effects_fade_in = fade
        self.play_effects_preview()
        self.effects_fade_in = 0
        self.dispatch('lyrics_online', {'automatic': True, 'jukebox': False})

    def play_effects_preview(self):
        processed = self.last_preview_processed
        if not self.options['effectsSource']:
            raise ValueError('Escolha um arquivo de áudio.')
        transport = getattr(self, 'effects_transport', False)
        duration = (
            max(
                0.1,
                (self.options['duration'] - self.options['position'])
                / (self.options['speed'] / 100),
            )
            if transport
            else 25
        )
        self.options['effectsPaused'] = False
        self.start_preview(
            self.options['effectsSource'],
            'effects',
            speed=self.options['speed'] if processed else 100,
            reverb=self.options['reverb'] if processed else 0,
            start=self.options['position'],
            duration=duration,
            keep_pitch=self.options['keep_pitch'],
            full_track=transport,
            volume=self.options['effectsVolume'],
            fade_in=getattr(self, 'effects_fade_in', 0),
            fade_out=self.effects_transition_seconds() if transport else 0,
            pitch_shift=self.options['pitch_shift'] if processed else 0,
        )

    @Slot('QVariantMap', result=bool)
    def receiveDrop(self, payload):
        paths = [
            Path(url.toLocalFile())
            for value in payload.get('urls') or []
            if (url := QUrl(value)).isLocalFile()
        ]
        if paths:
            if self._page == 'folder_library':
                folders = [path for path in paths if path.is_dir()]
                if folders:
                    self.invoke('folder_library_add', {'folders': [str(path) for path in folders]})
                if len(folders) != len(paths):
                    self.warn_incompatible_drop(paths, folders, tr('Pastas'))
                return bool(folders)
            from audio_library import AUDIO_TYPES
            from video_converter import AUDIO_INPUT_EXTENSIONS, VIDEO_EXTENSIONS

            target = {
                'converter': ('converter', AUDIO_INPUT_EXTENSIONS | VIDEO_EXTENSIONS),
                'metadata': ('metadata_batch' if payload.get('metadataBatch') else 'metadata', AUDIO_TYPES),
                'jukebox': ('effects', AUDIO_INPUT_EXTENSIONS),
                'images': ('image', {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg',
                                     '.bmp', '.tif', '.tiff', '.avif', '.ico'}),
                'playlists': ('playlist_import', {'.m3u', '.m3u8', '.csv', '.txt'}),
            }.get(self._page)
            if not target:
                self.warn_incompatible_drop(paths, [])
                return False
            kind, extensions = target
            compatible = [path for path in paths
                          if path.suffix.lower() in extensions and path.is_file()]
            if compatible:
                try:
                    files = [str(path) for path in compatible]
                    if kind == 'converter':
                        self.accept_files(kind, files, append=True)
                    else:
                        self.accept_files(kind, files)
                except (OSError, ValueError) as error:
                    self.notify(error, error=True)
            if len(compatible) != len(paths):
                self.warn_incompatible_drop(paths, compatible, ', '.join(sorted(extensions)))
            return bool(compatible)
        from clipboard_links import recognize_link

        links = []
        for line in payload.get('text', '').splitlines():
            candidate = recognize_link(line)
            if candidate:
                links.append(candidate['url'])
        if links:
            self.confirm(
                'Adicionar à fila', '\n'.join(links), lambda: self.enqueue(links)
            )
        return bool(links)

    def warn_incompatible_drop(self, paths, compatible, accepted_types=None):
        accepted = set(compatible)
        names = '\n'.join(f'• {path.name or path}' for path in paths if path not in accepted)
        message = (
            tr('Itens incompatíveis ignorados. Aceitos nesta página: {types}.').format(types=accepted_types)
            if accepted_types else tr('Esta página não aceita arquivos ou pastas por arraste.')
        )
        self.message.emit(tr('ONDA'), f'{message}\n\n{names}')

    def decorate_record(self, row, index):
        from metadata import display_release_date
        from platform_info import platform_info

        origin = platform_info(row.get('source_url', ''), row.get('platform', ''))
        return dict(
            row,
            **dict(
                origin,
                id=str(index),
                _catalog_id=row.get('_catalog_id', row.get('id')),
                artist=', '.join(row.get('artists', [])),
                platform_icon=(
                    QUrl.fromLocalFile(
                        str(
                            ROOT
                            / 'assets/platforms'
                            / (origin['platform_key'] + '.png')
                        )
                    ).toString()
                    if origin['platform_key']
                    else ''
                ),
                release_date=display_release_date(row.get('release_date', '')),
            ),
        )

    @Property('QVariantList', notify=optionsChanged)
    def catalogChoices(self):
        return [
            {'label': self.record_name(row), 'index': index}
            for index, row in enumerate(self.models['catalog'].rows)
        ]

    @Slot(int, int, result=str)
    def compareText(self, left, right):
        rows = self.models['catalog'].rows
        if not (0 <= left < len(rows) and 0 <= right < len(rows)):
            return tr('Busque pelo menos dois resultados para comparar.')
        a, b = rows[left], rows[right]
        from duplicate_links import source_key

        if left == right or source_key(a.get('source_url')) == source_key(
            b.get('source_url')
        ):
            return tr(
                'Essa música já foi selecionada. Escolha outro resultado para comparar.'
            )
        from edition_evidence import differences

        lines = []
        for key, label in (
            ('title', 'Título'),
            ('artists', 'Artistas'),
            ('album', 'Álbum'),
            ('release_date', 'Data'),
            ('duration_ms', 'Duração (ms)'),
            ('isrc', 'ISRC'),
            ('platform', 'Catálogo'),
        ):
            values = [
                (
                    ', '.join(row.get(key) or [])
                    if key == 'artists'
                    else str(row.get(key) or '—')
                )
                for row in (a, b)
            ]
            lines.append(tr(label) + ': ' + values[0] + '  |  ' + values[1])
        return '\n\n'.join(
            lines
            + [
                '; '.join(differences(a, b))
                or tr(
                    'Sem divergências explícitas; isso não comprova a mesma gravação.'
                )
            ]
        )

    def cover_cropped(self, result):
        self.options['cover_path'] = result['path']
        self.options['metadataCover'] = QUrl.fromLocalFile(result['path']).toString()
        self.optionsChanged.emit()

    def matches_checked(self, result):
        for index, row in enumerate(self.models['playlists'].rows):
            if row['source_url'] in result:
                self.models['playlists'].update(
                    index, comparison=result[row['source_url']]
                )
        self.notify('Conferência concluída.')

    @Property('QVariantList', notify=navigationChanged)
    def navigation(self):
        icons = {
            'catalog': 'E721',
            'downloads': 'E71B',
            'queue': 'E8FD',
            'playlists': 'E93C',
            'history': 'E81C',
            'images': 'EB9F',
            'converter': 'E8AB',
            'effects': 'E768',
            'metadata': 'E8D2',
        }
        order = self.settings.get('tab_order', self.defaults['tab_order'])
        rows = []
        for group_index, group_key in enumerate(self.settings['tab_group_order']):
            label, keys = TAB_GROUPS[0 if group_key == 'library' else 1]
            rows.append(
                {
                    'group': label,
                    'groupKey': group_key,
                    'canMoveUp': group_index > 0,
                    'canMoveDown': group_index < 1,
                }
            )
            members = [key for key in order if key in keys]
            rows.extend(
                {
                    'name': PAGES[key],
                    'key': key,
                    'icon': chr(int(icons[key], 16)),
                    'canMoveUp': index > 0,
                    'canMoveDown': index < len(members) - 1,
                }
                for index, key in enumerate(members)
            )
            if group_key == 'library':
                position = next(
                    (index + 1 for index, row in enumerate(rows) if row.get('key') == 'playlists'),
                    len(rows),
                )
                rows.insert(position, {'name': PAGES['folder_library'], 'key': 'folder_library',
                                       'icon': chr(0xE8B7), 'canMoveUp': False, 'canMoveDown': False})
        return rows

    @Slot(str, result=str)
    def releaseDateText(self, value):
        from metadata import display_release_date

        return display_release_date(value)

    @Slot('QVariantMap', result=str)
    def albumReleaseText(self, record):
        return ' · '.join(
            str(value)
            for value in (
                record.get('album') or '',
                self.releaseDateText(record.get('release_date') or ''),
            )
            if value
        )

    @Slot(int, result=str)
    def clock(self, seconds):
        from queue_timing import duration_text

        return duration_text(seconds)
