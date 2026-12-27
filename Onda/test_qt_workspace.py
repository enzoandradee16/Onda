"""Functional regression tests for the all-Qt desktop. No public network."""

import functools, http.server, json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
TOOLS = (
    Path(os.environ['ONDA_FFMPEG'])
    if os.environ.get('ONDA_FFMPEG')
    else Path(os.environ.get('LOCALAPPDATA', '')) / 'Onda/tools/ffmpeg/9.0.2'
)
sys.path.insert(0, str(ROOT.parent / '.venv/qt-packages'))


@unittest.skipUnless(os.environ.get('ONDA_QT_TESTS'), 'Optional Qt desktop tests')
class NativeDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = patch.dict(
            os.environ,
            {
                'LOCALAPPDATA': self.temp.name,
                'ONDA_ALIAS_CACHE_ROOT': str(self.root / 'cache'),
                'NO_PROXY': '127.0.0.1,localhost',
            },
        )
        self.env.start()
        from preferences import PreferenceStore

        self.store = PreferenceStore()
        self.store.save(
            {
                'check_updates': False,
                'clipboard_links': False,
                'folder': str(self.root / 'out'),
                'ffmpeg': str(TOOLS),
                'mode': 'Áudio · MP3 (320 kbps)',
                'finish_action': 'Nenhuma',
            }
        )
        from qt_jukebox_ui import JukeboxBridge
        from qt_workspace_ui import DesktopWorkspace

        self.bridge = JukeboxBridge(self.store)
        self.ws = DesktopWorkspace(self.bridge)
        self.ws.settings['ffmpeg'] = str(TOOLS)

    def test_library_rows_notify_only_when_library_content_changes(self):
        notifications = []
        self.ws.folderLibraryRowsChanged.connect(lambda: notifications.append(True))
        rows = [dict(path='fixture.wav', title='Fixture', cover='original artwork')]
        self.ws.setOption('folderLibraryRows', rows)
        self.assertEqual(self.ws.folderLibraryRows, rows)
        self.ws.setOption('jukeboxQuery', 'another search')
        self.ws.selectPage('jukebox')
        self.ws.selectPage('folder_library')
        self.assertEqual(notifications, [True])
        self.assertIs(self.ws.folderLibraryRows, rows)

    def test_effect_speed_matches_the_rounded_percentage_shown_in_the_ui(self):
        self.ws.options['speed'] = 99.8
        self.ws.sync_unified_effects()
        self.assertEqual(self.ws.options['speed'], 100)
        self.assertEqual(self.bridge._effects['speed'], 100)
        self.ws.setOption('effectsEnabled', True)
        self.ws.setOption('reverb', 0)
        for value, expected in ((99.8, 100), (100.2, 100), (84.8, 85)):
            self.ws.setOption('speed', value)
            self.assertEqual(self.ws.options['speed'], expected)
            self.assertEqual(self.bridge._effects['speed'], expected)

    def test_qml_library_navigation_preserves_loaded_cards_and_model(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject
        from PySide6.QtTest import QSignalSpy

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        def find_card(item):
            if item.objectName() == 'localLibraryTrack':
                return item
            for child in item.childItems():
                found = find_card(child)
                if found is not None:
                    return found
        try:
            ws.selectPage('folder_library')
            self.settle()
            self.wait_for(lambda: 'folder_library_scan' not in ws.tasks)
            ws.setOption('folderLibraryRows', [dict(
                path=f'fixture-{i}.wav', title=f'Fixture {i}', artist='', album='',
                genre='', format='WAV', duration=240, added=0, modified=0, cover='',
            ) for i in range(303)])
            self.settle()
            tracks = window.findChild(QObject, 'localLibraryTracks')
            card = find_card(tracks)
            self.assertIsNotNone(card)
            count_changed = QSignalSpy(tracks.countChanged)
            for i in range(3):
                ws.selectPage('jukebox')
                self.settle()
                ws.setOption('jukeboxQuery', str(i))
                ws.selectPage('folder_library')
                self.settle()
                self.assertIs(window.findChild(QObject, 'localLibraryTracks'), tracks)
                self.assertIs(find_card(tracks), card)
                self.assertEqual(tracks.property('count'), 303)
            self.assertEqual(count_changed.count(), 0)
        finally:
            close_application(engine, bridge)

    def tearDown(self):
        self.ws.shutdown()
        self.bridge.shutdown()
        self.env.stop()
        self.temp.cleanup()

    def wait_for(self, predicate, timeout=10000):
        from PySide6.QtCore import QTimer, QEventLoop

        deadline = time.monotonic() + timeout / 1000
        while not predicate():
            self.assertLess(
                time.monotonic(),
                deadline,
                self.ws.status + ' ' + str(self.ws.logs[-3:]),
            )
            loop = QEventLoop()
            QTimer.singleShot(15, loop.quit)
            loop.exec()

    def settle(self):
        from PySide6.QtCore import QTimer, QEventLoop

        loop = QEventLoop()
        QTimer.singleShot(50, loop.quit)
        loop.exec()

    def task_done(self, name):
        self.wait_for(lambda: name not in self.ws.tasks, 30000)

    def tone(self, name='source.wav'):
        from test_jukebox import song

        path = self.root / name
        song(path)
        return path

    def test_folder_library_reuses_saved_index_until_manual_refresh(self):
        from folder_library import scan_folders

        music = self.root / 'music'
        music.mkdir()
        self.tone('music/track.wav')
        with patch('folder_library.scan_folders', wraps=scan_folders) as scan:
            self.ws.folder_library_action('folder_library_add', {'folders': [str(music)]})
            self.task_done('folder_library_scan')
            self.assertEqual(len(self.ws.options['folderLibraryRows']), 1)
            self.assertEqual(scan.call_count, 1)
            self.ws.setOption('folderLibraryRows', [])
            self.ws.folder_library_action('folder_library_reload', {'cached': True})
            self.task_done('folder_library_scan')
            self.assertEqual(len(self.ws.options['folderLibraryRows']), 1)
            self.assertEqual(scan.call_count, 1)
            self.ws.folder_library_action('folder_library_reload', {})
            self.task_done('folder_library_scan')
            self.assertEqual(scan.call_count, 2)

    def test_restore_unminimizes_existing_window(self):
        from unittest.mock import Mock
        from PySide6.QtCore import Qt

        self.ws.window = Mock()
        self.ws.window.windowState.return_value = Qt.WindowMinimized
        self.ws.restore()
        self.ws.window.showNormal.assert_called_once()
        self.ws.window.requestActivate.assert_called_once()

    def test_file_drop_uses_the_current_page_and_metadata_tab(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtTest import QSignalSpy

        audio = self.tone().resolve()
        image = (self.root / 'cover.png').resolve()
        playlist = (self.root / 'playlist.m3u').resolve()
        image.touch()
        playlist.touch()
        urls = [QUrl.fromLocalFile(str(path)) for path in (audio, image, playlist)]
        for page, batch, kind, path in (
            ('converter', False, 'converter', audio),
            ('metadata', False, 'metadata', audio),
            ('metadata', True, 'metadata_batch', audio),
            ('jukebox', False, 'effects', audio),
            ('images', False, 'image', image),
            ('playlists', False, 'playlist_import', playlist),
            ('catalog', False, None, None),
        ):
            with self.subTest(page=page, batch=batch):
                self.ws.selectPage(page)
                warnings = QSignalSpy(self.ws.message)
                with patch.object(self.ws, 'accept_files') as accept:
                    handled = self.ws.receiveDrop({'urls': urls, 'metadataBatch': batch})
                    self.assertEqual(handled, kind is not None)
                    self.assertEqual(self.ws.currentPage, page)
                    if kind == 'converter':
                        accept.assert_called_once_with(kind, [str(path)], append=True)
                    elif kind:
                        accept.assert_called_once_with(kind, [str(path)])
                    else:
                        accept.assert_not_called()
                self.assertEqual(warnings.count(), 1)
                message = warnings.at(0)[1]
                self.assertIn(path.suffix if path else 'não aceita', message)
                self.assertEqual(
                    message.splitlines()[2:],
                    [f'• {item.name}' for item in (audio, image, playlist) if item != path],
                )
        self.ws.selectPage('folder_library')
        warnings = QSignalSpy(self.ws.message)
        self.assertFalse(self.ws.receiveDrop({'urls': urls}))
        self.assertEqual(warnings.count(), 1)
        self.assertIn('Pastas', warnings.at(0)[1])
        self.assertIn(f'• {image.name}', warnings.at(0)[1])

    def test_converter_drop_appends_unique_files_and_preserves_format(self):
        from PySide6.QtCore import QUrl

        one = str(self.tone('one.wav').resolve())
        two = str(self.tone('two.wav').resolve())
        self.ws.selectPage('converter')
        self.ws.accept_files('converter', [one])
        self.ws.setOption('converterFormat', 'AAC')
        self.assertTrue(self.ws.receiveDrop({
            'urls': [QUrl.fromLocalFile(path) for path in (one, two, two)],
        }))
        self.assertEqual(self.ws.options['converterSources'], [one, two])
        self.assertEqual(self.ws.options['converterFormat'], 'AAC')
        three = str(self.tone('three.wav').resolve())
        with patch('PySide6.QtWidgets.QFileDialog.getOpenFileNames', return_value=([two, three], '')):
            self.ws.pick('converter')
        self.assertEqual(self.ws.options['converterSources'], [one, two, three])
        self.assertEqual(self.ws.options['converterFormat'], 'AAC')

    def test_tools_progress_ignores_stale_events_and_preserves_byte_counts(self):
        self.ws.generations['prepare_tools'] = 2
        self.ws.on_event(
            'task_progress',
            {
                'action': 'prepare_tools',
                'revision': 1,
                'event': {'done': 99, 'total': 100},
            },
        )
        self.assertEqual(self.ws.activity['tools'], {})
        self.ws.on_event(
            'task_progress',
            {
                'action': 'prepare_tools',
                'revision': 2,
                'event': {'done': 25, 'total': 100, 'message': 'Download'},
            },
        )
        self.assertEqual(self.ws.activity['tools']['done'], 25)
        self.assertEqual(self.ws.activity['tools']['total'], 100)

    def test_spotify_developers_opens_official_dashboard(self):
        with patch('qt_workspace_ui.QDesktopServices.openUrl') as opened:
            self.ws.invoke('spotify_developers', {})
        self.assertEqual(
            opened.call_args.args[0].toString(),
            'https://developer.spotify.com/dashboard',
        )

    def test_spotify_account_is_created_on_connect_without_a_saved_session(self):
        self.assertIsNone(self.ws.account)
        self.assertFalse(self.ws.activity['spotifyConnected'])
        self.assertIsNone(self.ws.config()['_account'])
        self.ws.settings['spotify_client_id'] = 'public-client-id'
        with (
            patch('spotify_account.SpotifyAccount') as account,
            patch.object(self.ws, 'run_task') as run,
        ):
            account.return_value.connected = False
            self.ws.invoke('spotify_connect', {})
            account.assert_called_once_with(
                self.store.path.with_name('spotify-account.dpapi')
            )
            run.assert_called_once()
            self.assertIs(self.ws.config()['_account'], account.return_value)
            self.assertIs(self.ws.title_lookup.spotify_account, account.return_value)

    def test_saved_spotify_account_is_available_at_startup(self):
        from qt_jukebox_ui import JukeboxBridge
        from qt_workspace_ui import DesktopWorkspace

        account_file = self.store.path.with_name('spotify-account.dpapi')
        account_file.touch()
        bridge = JukeboxBridge(self.store)
        with patch('spotify_account.SpotifyAccount') as account:
            account.return_value.connected = True
            workspace = DesktopWorkspace(bridge)
            try:
                account.assert_called_once_with(account_file)
                self.assertTrue(workspace.activity['spotifyConnected'])
                self.assertIs(workspace.title_lookup.spotify_account, account.return_value)
            finally:
                workspace.shutdown()
                bridge.shutdown()

    def test_account_buttons_and_tools_progress_in_qml(self):
        from unittest.mock import Mock
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            popup = window.findChild(QObject, 'settingsPopup')
            QMetaObject.invokeMethod(popup, 'open')
            popup.setProperty('category', 'Contas')
            self.settle()
            ws.account = Mock(connected=False)
            ws.statusChanged.emit()
            self.settle()

            def find(name):
                def walk(item):
                    if item.objectName() == name:
                        return item
                    return next(
                        (
                            result
                            for child in item.childItems()
                            if (result := walk(child)) is not None
                        ),
                        None,
                    )

                return walk(popup.property('contentItem'))

            self.assertIsNotNone(find('spotify_connect'))
            self.assertIsNone(find('spotify_disconnect'))
            self.assertIsNone(find('forget_credentials'))
            self.assertIsNotNone(find('spotify_developers'))
            ws.saved_credentials = ('id', 'secret')
            ws.statusChanged.emit()
            self.settle()
            self.assertIsNone(find('forget_credentials'))
            ws.saved_credentials = ('', '')
            ws.account.connected = True
            ws.statusChanged.emit()
            self.settle()
            self.assertIsNone(find('spotify_connect'))
            self.assertIsNotNone(find('spotify_disconnect'))
            self.assertIsNotNone(find('forget_credentials'))
            popup.setProperty('category', 'Ferramentas')
            for action in ('prepare_tools', 'update_tools'):
                ws.tasks = {action: threading.Event()}
                ws.tool_progress = {
                    'action': action,
                    'done': 25,
                    'total': 100,
                    'message': 'Test',
                }
                ws.statusChanged.emit()
                self.settle()
                button = find(action)
                self.assertFalse(button.property('enabled'))
                self.assertNotIn('Cancelar', button.property('text'))
                self.assertTrue(
                    window.findChild(QObject, 'toolsProgressCard').property('visible')
                )
            ws.tasks.clear()
            ws.statusChanged.emit()
            self.settle()
            self.assertFalse(
                window.findChild(QObject, 'toolsProgressCard').property('visible')
            )
        finally:
            close_application(engine, bridge)

    def test_spotify_search_warns_before_starting_without_api(self):
        from unittest.mock import Mock

        self.ws.account = Mock(connected=False)
        self.ws.settings.update(spotify_client_id='', spotify_client_secret='')
        self.ws.options.update(provider='Spotify', query='Song')
        messages = []
        self.ws.message.connect(lambda *values: messages.append(values))
        with patch.object(self.ws, 'run_task') as run:
            self.ws.invoke('search', {})
            run.assert_not_called()
        self.assertEqual(messages[0][0], 'Configure a API do Spotify')
        for connected, identity, secret in ((True, '', ''), (False, 'id', 'secret')):
            self.ws.account.connected = connected
            self.ws.settings.update(
                spotify_client_id=identity, spotify_client_secret=secret
            )
            with patch.object(self.ws, 'run_task') as run:
                self.ws.invoke('search', {})
                run.assert_called_once()
        self.ws.account.connected = False
        self.ws.settings.update(spotify_client_id='', spotify_client_secret='')
        for provider, query in (
            ('Deezer', 'Song'),
            ('Todos', 'Song'),
            ('Spotify', 'https://open.spotify.com/track/' + 'A' * 22),
        ):
            self.ws.options.update(provider=provider, query=query)
            with patch.object(self.ws, 'run_task') as run:
                self.ws.invoke('search', {})
                run.assert_called_once()

    def test_spotify_id_autosaves_with_preferences_and_can_be_removed(self):
        self.ws.setSetting('remember_settings', True)
        self.ws.setSetting('spotify_client_id', 'public-client-id')
        self.ws.persist()
        self.assertEqual(self.store.load()['spotify_client_id'], 'public-client-id')
        from qt_jukebox_ui import JukeboxBridge
        from qt_workspace_ui import DesktopWorkspace

        restored_bridge = JukeboxBridge(self.store)
        restored = DesktopWorkspace(restored_bridge)
        try:
            self.assertEqual(restored.settings['spotify_client_id'], 'public-client-id')
        finally:
            restored.shutdown()
            restored_bridge.shutdown()
        self.assertNotIn('spotify_client_secret', self.store.load())
        self.ws.invoke('forget_credentials', {})
        self.assertEqual(self.store.load()['spotify_client_id'], '')
        self.ws.setSetting('spotify_client_id', 'session-only')
        self.ws.setSetting('remember_settings', False)
        self.ws.persist()
        self.assertIsNone(self.store.load())

    def test_shortcut_recorder_captures_keys_without_editing_text(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject, QPointF, Qt
        from PySide6.QtTest import QTest

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            ws.bind_shortcuts()
            popup = window.findChild(QObject, 'shortcutsPopup')
            QMetaObject.invokeMethod(popup, 'open')
            self.settle()
            self.assertTrue(all(not shortcut.isEnabled() for shortcut in ws.shortcuts))

            def find(item, name='shortcutRecorder_links'):
                if item.objectName() == name:
                    return item
                return next(
                    (
                        result
                        for child in item.childItems()
                        if (result := find(child, name)) is not None
                    ),
                    None,
                )

            recorder = find(popup.property('contentItem'))
            self.assertTrue(recorder.property('readOnly'))
            QTest.mouseClick(
                window,
                Qt.LeftButton,
                Qt.NoModifier,
                recorder.mapToScene(QPointF(15, 15)).toPoint(),
            )
            self.settle()
            self.assertTrue(recorder.property('recording'))
            QTest.keyClick(window, Qt.Key_B, Qt.ControlModifier | Qt.AltModifier)
            self.settle()
            self.assertEqual(
                json.loads(ws.settings['shortcut_keys'])['links'], '<Control-Alt-b>'
            )
            self.assertTrue(all(not shortcut.isEnabled() for shortcut in ws.shortcuts))
            recorder = find(popup.property('contentItem'))
            QTest.mouseClick(
                window,
                Qt.LeftButton,
                Qt.NoModifier,
                recorder.mapToScene(QPointF(15, 15)).toPoint(),
            )
            QTest.keyClick(window, Qt.Key_Escape)
            self.settle()
            self.assertFalse(recorder.property('recording'))
            self.assertTrue(popup.property('opened'))
            self.assertEqual(
                json.loads(ws.settings['shortcut_keys'])['links'], '<Control-Alt-b>'
            )
            recorder.forceActiveFocus()
            QTest.keyClick(window, Qt.Key_Return)
            self.settle()
            self.assertTrue(recorder.property('recording'))
            QTest.keyClick(window, Qt.Key_Escape)
            disable = find(popup.property('contentItem'), 'disableShortcut_links')
            QMetaObject.invokeMethod(disable, 'clicked')
            self.settle()
            self.assertEqual(json.loads(ws.settings['shortcut_keys'])['links'], '')
            reset = find(popup.property('contentItem'), 'resetShortcut_links')
            QMetaObject.invokeMethod(reset, 'clicked')
            self.settle()
            self.assertNotIn('links', json.loads(ws.settings['shortcut_keys']))
            QMetaObject.invokeMethod(popup, 'close')
            self.settle()
            self.assertTrue(all(shortcut.isEnabled() for shortcut in ws.shortcuts))
        finally:
            close_application(engine, bridge)

    def test_shortcut_capture_rejects_reserved_and_duplicate_combinations(self):
        from PySide6.QtCore import Qt

        previous = self.ws.settings['shortcut_keys']
        self.assertFalse(
            self.ws.captureShortcut('links', Qt.Key_C, Qt.ControlModifier.value)
        )
        self.assertFalse(
            self.ws.captureShortcut('links', Qt.Key_J, Qt.ControlModifier.value)
        )
        self.assertEqual(self.ws.settings['shortcut_keys'], previous)
        self.assertTrue(self.ws.captureShortcut('links', Qt.Key_F12, 0))
        self.assertEqual(
            json.loads(self.ws.settings['shortcut_keys'])['links'], '<F12>'
        )

    def test_tray_menu_is_retained_attached_and_can_open(self):
        from unittest.mock import Mock
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QSignalSpy

        tray_type = Mock()
        tray_type.isSystemTrayAvailable.return_value = True
        with (
            patch('PySide6.QtWidgets.QSystemTrayIcon', tray_type),
            patch('windows_shell.WindowsShell'),
        ):
            self.ws.setup_shell()
        menu = self.ws.tray_menu
        if sys.platform == 'win32':
            tray_type.return_value.setContextMenu.assert_not_called()
        else:
            tray_type.return_value.setContextMenu.assert_called_once_with(menu)
        self.assertEqual(len(menu.actions()), 4)
        for theme in ('Escuro', 'Claro puro', 'Preto puro'):
            self.bridge.setAppearance(theme, 'Azul', False)
            self.app.processEvents()
            self.assertIn(self.bridge.palette['surface'], menu.styleSheet())
            self.assertIn(self.bridge.palette['accent'], menu.styleSheet())

        shown = QSignalSpy(menu.aboutToShow)
        with patch.object(self.ws, 'restore') as restore:
            menu.popup(QPoint(20, 20))
            self.app.processEvents()
            self.assertTrue(menu.isVisible())
            from PySide6.QtCore import Qt

            self.assertTrue(
                menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            )
            self.assertTrue(menu.windowFlags() & Qt.WindowType.FramelessWindowHint)
            picture = menu.grab().toImage()
            self.assertEqual(picture.pixelColor(0, 0).alpha(), 0)
            self.assertGreater(
                picture.pixelColor(picture.width() // 2, picture.height() // 2).alpha(),
                0,
            )

            self.assertEqual(shown.count(), 1)
            restore.assert_not_called()
        menu.close()
        menu.deleteLater()

    def test_windows_right_click_opens_the_themed_popup(self):
        from unittest.mock import Mock
        from PySide6.QtWidgets import QSystemTrayIcon

        self.ws.tray_menu = Mock()
        with (
            patch('qt_workspace_ui.sys.platform', 'win32'),
            patch.object(self.ws, 'restore') as restore,
        ):
            self.ws.tray_activated(QSystemTrayIcon.ActivationReason.Context)
            self.ws.tray_menu.popup.assert_called_once()
            self.ws.tray_menu.activateWindow.assert_called_once()
            restore.assert_not_called()

    def test_tray_context_menu_does_not_restore_window(self):
        from PySide6.QtWidgets import QSystemTrayIcon

        reasons = QSystemTrayIcon.ActivationReason
        with patch.object(self.ws, 'restore') as restore:
            for reason in (reasons.Context, reasons.MiddleClick, reasons.Unknown):
                self.ws.tray_activated(reason)
            restore.assert_not_called()
            self.ws.tray_activated(reasons.Trigger)
            self.ws.tray_activated(reasons.DoubleClick)
            self.assertEqual(restore.call_count, 2)

    def test_selected_lrc_enables_display_and_invalid_file_preserves_lyrics(self):
        path = self.root / 'song.lrc'
        path.write_text('[00:01.20]Canção', encoding='utf-16')
        self.ws.options['position'] = 2
        self.ws.accept_files('effectLyrics', [str(path)])
        self.assertTrue(self.ws.settings['synced_lyrics'])
        self.assertEqual(self.ws.options['lyricText'], 'Canção')
        self.assertEqual(self.ws.options['effectLyricsName'], 'song.lrc')
        notices = []
        self.ws.message.connect(lambda title, body: notices.append(body))
        path.write_text('No timestamps', encoding='utf-8')
        self.ws.accept_files('effectLyrics', [str(path)])
        self.assertEqual(self.ws.lyrics, [(1.2, 'Canção')])
        self.assertTrue(notices)

    def test_retired_confirmation_setting_does_not_override_automatic_choice(self):
        from preferences import PreferenceStore

        self.assertFalse(
            PreferenceStore.clean({'confirm_version': True})['confirm_version']
        )
        for automatic in (False, True):
            self.ws.setSetting('auto_match', automatic)
            self.assertEqual(self.ws.config()['auto_match'], automatic)
            self.assertFalse(self.ws.config().get('confirm_version', False))
        self.assertNotIn(
            'Confirmar a versão do YouTube de cada música antes de baixar',
            (Path(__file__).parent / 'settings_schema/desktop.json').read_text('utf-8'),
        )

    def test_audio_background_controls_are_independent(self):
        self.ws.selectPage('jukebox')
        self.bridge.update_state(playing=True, paused=False)
        self.ws.setSetting('background_preview', False)
        with patch.object(self.bridge, 'playPause') as pause:
            self.ws.selectPage('catalog')
            pause.assert_not_called()
            self.ws.selectPage('jukebox')
            self.ws.setSetting('jukebox_background', False)
            self.ws.selectPage('catalog')
            pause.assert_not_called()
        self.ws.setSetting('background_preview', True)
        self.ws.persist()
        saved = self.store.load()
        self.assertNotIn(
            'Continuar Jukebox em outras abas',
            (Path(__file__).parent / 'settings_schema/desktop.json').read_text('utf-8'),
        )
        self.ws.setSetting('jukebox_transition_seconds', 8)
        self.assertEqual(self.ws.settings['jukebox_transition_seconds'], 8)

    def test_effects_timers_pause_and_control_only_effects(self):
        from unittest.mock import Mock

        player = Mock(active=True)
        player.messages.return_value = []
        player.position_snapshot.return_value = 0
        player.stop.side_effect = lambda: setattr(player, 'active', False)
        self.ws.preview_kind = 'effects'
        self.ws.effects_timer_clock = 99
        with (
            patch.object(self.ws, 'player', player),
            patch.object(self.bridge, 'setSleep') as jukebox_sleep,
        ):
            self.ws.invoke('effects_timer', {'minutes': 1})
            with patch('qt_workspace_ui.time.monotonic', return_value=100):
                self.ws.tick()
            self.assertEqual(self.ws.options['effectsStopRemaining'], 59)
            player.active = False
            with patch('qt_workspace_ui.time.monotonic', return_value=120):
                self.ws.tick()
            self.assertEqual(self.ws.options['effectsStopRemaining'], 59)
            player.active = True
            with patch('qt_workspace_ui.time.monotonic', return_value=180):
                self.ws.tick()
            self.assertFalse(player.active)
            jukebox_sleep.assert_not_called()
            player.active = True
            self.ws.preview_kind = 'effects'
            self.ws.options['effectsQueue'] = [
                dict(source='next.wav', record={}, duration=60)
            ]
            self.ws.invoke('effects_timer', {'next': True, 'minutes': 1})
            with (
                patch.object(self.ws, 'play_effects_entry') as next_track,
                patch('qt_workspace_ui.time.monotonic', return_value=241),
            ):
                self.ws.tick()
                next_track.assert_called_once_with(0)

    def test_playback_navigation_routes_legacy_settings_to_the_unified_player(self):
        for order in ('Jukebox infinito primeiro', 'Efeitos primeiro'):
            self.ws.setSetting('playback_tab_order', order)
            self.ws.selectNavigationPage('effects')
            self.assertEqual(self.ws.currentPage, 'jukebox')
            self.ws.selectPage('catalog')
            self.ws.selectPage('effects')
            self.assertEqual(self.ws.currentPage, 'jukebox')

    def test_settings_persist_preserve_and_disable_remembering(self):
        self.ws.setSetting('theme_accent', 'Turquesa')
        self.ws.setSetting('concurrent_downloads', '3')
        self.ws.persist()
        data = self.store.load()
        self.assertEqual(data['theme_accent'], 'Turquesa')
        self.assertEqual(data['concurrent_downloads'], '3')
        self.ws.setSetting('remember_settings', False)
        self.ws.setSetting('theme_mode', 'Escuro')
        self.ws.persist()
        self.assertFalse(self.store.path.exists())
        self.assertFalse(self.store.remember_enabled())

    def test_hidden_tabs_and_order_keep_required_navigation(self):
        self.ws.setSetting(
            'hidden_tabs', ['catalog', 'downloads', 'queue', 'images', 'metadata']
        )
        self.assertEqual(self.ws.hiddenTabs, ['images', 'metadata'])
        current_page = self.ws.currentPage
        self.ws.selectPage('images')
        self.assertEqual(self.ws.currentPage, current_page)
        self.ws.invoke('tab_move', {'key': 'history', 'direction': -1})
        self.assertLess(
            self.ws.settings['tab_order'].index('history'),
            self.ws.defaults['tab_order'].index('history'),
        )

    def test_category_order_preserves_tabs_visibility_selection_and_saved_order(self):
        from preferences import PreferenceStore

        self.ws.selectPage('history')
        self.ws.setSetting('hidden_tabs', ['images'])
        self.ws.invoke('tab_move', {'key': 'history', 'direction': -1})
        tabs = list(self.ws.settings['tab_order'])
        self.ws.invoke('tab_group_move', {'key': 'tools', 'direction': -1})
        groups = [row for row in self.ws.navigation if row.get('group')]
        self.assertEqual([row['groupKey'] for row in groups], ['tools', 'library'])
        self.assertFalse(groups[0]['canMoveUp'])
        self.assertFalse(groups[1]['canMoveDown'])
        self.assertEqual(self.ws.settings['tab_order'], tabs)
        self.assertEqual(self.ws.hiddenTabs, ['images'])
        self.assertEqual(self.ws.currentPage, 'history')
        self.ws.persist()
        self.assertEqual(self.ws.store.load()['tab_group_order'], ['tools', 'library'])
        self.ws.invoke('tab_group_move', {'key': 'tools', 'direction': -1})
        self.assertEqual(self.ws.settings['tab_group_order'], ['tools', 'library'])
        self.assertEqual(
            PreferenceStore.clean({'tab_group_order': ['tools', 'tools', 'invalid']})[
                'tab_group_order'
            ],
            ['tools', 'library'],
        )
        self.ws.invoke('reset_tab_order', {})
        self.assertEqual(self.ws.settings['tab_group_order'], ['library', 'tools'])
        self.assertEqual(self.ws.settings['tab_order'], self.ws.defaults['tab_order'])
        self.assertEqual(self.ws.hiddenTabs, ['images'])

    def test_tab_order_moves_only_inside_its_category(self):
        self.ws.setSetting(
            'tab_order',
            [
                'images',
                'catalog',
                'converter',
                'downloads',
                'queue',
                'playlists',
                'history',
                'effects',
                'metadata',
            ],
        )
        self.ws.invoke('tab_move', {'key': 'downloads', 'direction': -1})
        groups = {}
        current = None
        for row in self.ws.navigation:
            if row.get('group'):
                current = row['group']
                groups[current] = []
            else:
                groups[current].append(row['key'])
        self.assertEqual(
            groups['BIBLIOTECA'],
            ['downloads', 'catalog', 'queue', 'playlists', 'history', 'effects'],
        )
        self.assertEqual(groups['FERRAMENTAS'], ['images', 'converter', 'metadata'])
        before = list(self.ws.settings['tab_order'])
        self.ws.invoke('tab_move', {'key': 'images', 'direction': -1})
        self.assertEqual(self.ws.settings['tab_order'], before)
        self.ws.invoke('tab_move', {'key': 'images', 'direction': 1})
        tools = [
            row for row in self.ws.navigation if row.get('key') in groups['FERRAMENTAS']
        ]
        self.assertEqual(
            [row['key'] for row in tools],
            ['converter', 'images', 'metadata'],
        )
        self.assertFalse(tools[0]['canMoveUp'])
        self.assertFalse(tools[-1]['canMoveDown'])

    def test_playback_belongs_to_library_for_defaults_saved_order_and_reset(self):
        from tab_order import DEFAULT_ORDER

        self.assertEqual(list(DEFAULT_ORDER), self.ws.defaults['tab_order'])

        def group_members():
            result = {}
            current = None
            for row in self.ws.navigation:
                if row.get('groupKey'):
                    current = row['groupKey']
                    result[current] = []
                else:
                    result[current].append(row['key'])
            return result

        self.assertIn('effects', group_members()['library'])
        self.assertNotIn('effects', group_members()['tools'])
        legacy = [
            'catalog',
            'downloads',
            'queue',
            'images',
            'converter',
            'playlists',
            'history',
            'effects',
            'metadata',
        ]
        self.ws.setSetting('tab_order', legacy)
        self.assertEqual(self.ws.settings['tab_order'], legacy)
        self.ws.invoke('tab_move', {'key': 'effects', 'direction': -1})
        self.assertEqual(group_members()['library'][-2:], ['effects', 'history'])
        self.assertEqual(group_members()['tools'], ['images', 'converter', 'metadata'])
        self.ws.invoke('reset_tab_order', {})
        self.assertEqual(self.ws.settings['tab_order'], list(DEFAULT_ORDER))
        self.assertEqual(
            group_members()['library'],
            ['effects', 'catalog', 'playlists', 'queue', 'downloads', 'history'],
        )

    def test_queue_duplicate_filters_order_and_persistence(self):
        urls = ['https://example.com/b.mp3', 'https://example.com/a.mp3']
        self.ws.enqueue(urls)
        self.ws.enqueue(urls)
        self.assertEqual(len(self.ws.jobs), 2)
        self.ws.jobs[0]['display_name'] = 'B'
        self.ws.jobs[1]['display_name'] = 'A'
        self.ws.queue_action('sort:Título')
        self.assertEqual(self.ws.jobs[0]['display_name'], 'A')
        self.ws.setOption('queueQuery', 'b.mp3')
        self.assertEqual(self.ws.queueModel.count, 1)
        self.ws.toggle_row('queue', 0, True)
        self.ws.queue_action('remove')
        self.assertEqual(len(self.ws.jobs), 1)
        self.assertEqual(len(self.ws.library.load_queue()), 1)

    def test_search_uses_existing_service_and_filters(self):
        rows = [
            {
                'title': 'One',
                'artists': ['A'],
                'album': 'First',
                'source_url': 'https://www.deezer.com/track/1',
            },
            {
                'title': 'Two',
                'artists': ['B'],
                'album': 'Second',
                'source_url': 'https://www.deezer.com/track/2',
            },
        ]
        with patch('qt_operations_ui.perform', return_value={'tracks': rows}):
            self.ws.setOption('query', 'test')
            self.ws.invoke('search', {})
            self.task_done('search')
        self.assertEqual(self.ws.catalogModel.count, 2)
        self.ws.setOption('filterArtist', 'B')
        self.assertEqual(self.ws.catalogModel.count, 1)
        self.assertEqual(self.ws.catalogModel.rows[0]['title'], 'Two')

    def test_cancelled_task_cannot_apply_result(self):
        release = threading.Event()
        applied = []

        def work(*args):
            release.wait(2)
            return 'stale'

        with patch('qt_operations_ui.perform', side_effect=work):
            self.ws.run_task('probe', {}, applied.append)
            self.ws.cancel_task('probe')
            release.set()
            self.task_done('probe')
        self.assertEqual(applied, [])

    def test_new_task_ignores_old_generation(self):
        release = threading.Event()
        applied = []

        def work(action, config, *args):
            if config['source'] == 'old':
                release.wait(2)
            return config['source']

        with patch('qt_operations_ui.perform', side_effect=work):
            self.ws.run_task('probe', {'source': 'old'}, applied.append)
            self.ws.run_task('probe', {'source': 'new'}, applied.append)
            self.task_done('probe')
            release.set()
            self.settle()
        self.assertEqual(applied, ['new'])

    def test_background_update_does_not_hide_manual_task(self):
        pending = []
        with patch.object(self.ws, 'launch_thread', side_effect=pending.append):
            self.ws.run_task('app_update', background=True)
            self.assertIn('app_update', self.ws.activity['busy'])
            self.assertIn('app_update', self.ws.activity['background'])
            old_revision = self.ws.generations['app_update']
            self.ws.run_task('app_update')
            self.assertNotIn('app_update', self.ws.activity['background'])
            self.ws.on_event(
                'task_finished', {'action': 'app_update', 'revision': old_revision}
            )
            self.assertIn('app_update', self.ws.activity['busy'])
            self.ws.on_event(
                'task_finished',
                {'action': 'app_update', 'revision': self.ws.generations['app_update']},
            )
            self.assertNotIn('app_update', self.ws.activity['busy'])
            self.assertEqual(self.ws.activity['background'], [])

    def test_card_sizes_change_geometry_and_persist_for_each_list(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject, Q_ARG

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]

        def visible_item(name):
            def visit(item):
                if item.objectName() == name and item.isVisible():
                    return item
                for child in item.childItems():
                    result = visit(child)
                    if result is not None:
                        return result

            return visit(window.contentItem())

        try:
            ws.searched(
                {
                    'tracks': [
                        {
                            'title': 'Track',
                            'artists': ['Artist'],
                            'album': 'Album',
                            'source_url': 'https://example.com/track',
                        }
                    ]
                }
            )
            ws.enqueue(['https://example.com/download.mp3'])
            ws.models['playlists'].replace(
                [{'title': 'Track', 'artist': 'Artist', 'album': 'Album'}]
            )
            ws.models['history'].replace(
                [{'title': 'Track', 'date': '2026-10-20', 'mode': 'MP3'}]
            )
            for page, key, card_name in [
                ('catalog', 'catalog_card_size', 'libraryTrackCard'),
                ('playlists', 'playlist_card_size', 'libraryTrackCard'),
                ('history', 'history_card_size', 'libraryTrackCard'),
                ('queue', 'queue_card_size', 'downloadQueueCard'),
            ]:
                ws.selectPage(page)
                if page == 'history':
                    ws.models['history'].replace(
                        [{'title': 'Track', 'date': '2026-10-20', 'mode': 'MP3'}]
                    )
                self.settle()
                sizes = []
                for index, size in enumerate(('Pequeno', 'Médio', 'Grande')):
                    choice = visible_item('cardSizeChoice')
                    self.assertIsNotNone(choice)
                    choice.setProperty('currentIndex', index)
                    QMetaObject.invokeMethod(choice, 'activated', Q_ARG(int, index))
                    self.settle()
                    self.assertEqual(ws.preferences[key], size)
                    card = visible_item(card_name)
                    self.assertIsNotNone(card, page)
                    sizes.append(card.height())
                self.assertLess(sizes[0], sizes[2], (page, sizes))
                self.assertLessEqual(sizes[0], sizes[1])
                self.assertLessEqual(sizes[1], sizes[2])
                ws.setSetting(key, 'Médio')
            ws.persist()
            for key in (
                'catalog_card_size',
                'playlist_card_size',
                'history_card_size',
                'queue_card_size',
            ):
                self.assertEqual(ws.store.load()[key], 'Médio')
        finally:
            close_application(engine, bridge)

    def test_links_and_queue_have_separate_controls_and_navigation(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            ws.selectPage('downloads')
            self.settle()

            def control(name):
                return window.findChild(QObject, name)

            for name in (
                'downloadQueueList',
                'downloadQueueTools',
                'downloadQueueFilters',
            ):
                self.assertFalse(control(name).property('visible'))
            self.assertFalse(control('addLinksButton').property('enabled'))
            ws.setOption('links', 'https://example.com/test.mp3')
            QMetaObject.invokeMethod(control('addLinksButton'), 'clicked')
            self.settle()
            self.assertEqual(ws.currentPage, 'downloads')
            self.assertFalse(ws.running)
            self.assertEqual(ws.linksModel.count, 1)
            self.assertEqual(
                ws.linksModel.rows[0]['url'], 'https://example.com/test.mp3'
            )
            self.assertFalse(control('linksQueueNotice').property('visible'))
            self.assertTrue(control('linksInlineQueueButton').property('visible'))
            QMetaObject.invokeMethod(control('linksInlineQueueButton'), 'clicked')
            self.settle()
            self.assertEqual(ws.currentPage, 'queue')
            for name in (
                'downloadQueueList',
                'downloadQueueTools',
                'downloadQueueFilters',
            ):
                self.assertTrue(control(name).property('visible'))
            self.assertFalse(control('addLinksButton').property('visible'))
            ws.selectPage('downloads')
            self.settle()
            ws.setOption('links', 'https://example.com/other.mp3')
            with patch.object(ws, 'start_queue') as start:
                QMetaObject.invokeMethod(control('downloadLinksNowButton'), 'clicked')
                start.assert_called_once()
            self.assertEqual(ws.currentPage, 'downloads')
            self.assertEqual(ws.linksModel.count, 2)
            self.assertEqual(
                ws.linksModel.rows[-1]['url'], 'https://example.com/other.mp3'
            )
            self.assertEqual(len(ws.jobs), 2)
        finally:
            close_application(engine, bridge)

    def test_queue_context_opens_with_right_click(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, Qt, QPointF
        from PySide6.QtTest import QTest
        from PySide6.QtQml import QQmlExpression

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            ws.enqueue(['https://example.com/a.mp3'])
            ws.selectPage('queue')
            self.settle()

            def find(item):
                if item.objectName() == 'downloadQueueCard' and item.isVisible():
                    return item
                for child in item.childItems():
                    result = find(child)
                    if result is not None:
                        return result

            card = find(window.contentItem())
            self.assertIsNotNone(card)
            for _ in range(10):
                self.settle()
            window.requestActivate()
            self.settle()
            position = card.mapToScene(
                QPointF(card.width() / 2, card.height() / 2)
            ).toPoint()
            QTest.mouseClick(window, Qt.RightButton, Qt.NoModifier, position)
            self.settle()
            menu = next(
                menu
                for menu in window.findChildren(QObject, 'queueContextMenu')
                if QQmlExpression(engine.rootContext(), menu, 'visible').evaluate()[0]
            )
            self.wait_for(
                lambda: QQmlExpression(engine.rootContext(), menu, 'opened').evaluate()[
                    0
                ]
            )
            self.assertEqual(ws.activity['selected'], 0)
            self.assertEqual(menu.property('targetId'), ws.jobs[0]['id'])
            ws.invoke(
                'queue_action', {'name': 'remove', 'id': menu.property('actionId')}
            )
            self.assertEqual(len(ws.jobs), 0)
        finally:
            close_application(engine, bridge)

    def test_queue_context_preserves_selected_rows_and_copies_links(self):
        self.ws.enqueue(
            [
                'https://example.com/a.mp3',
                'https://example.com/b.mp3',
                'https://example.com/c.mp3',
            ]
        )
        self.ws.jobs[0]['checked'] = True
        self.ws.jobs[1]['checked'] = True
        self.assertEqual(self.ws.activity['selected'], 2)
        self.ws.invoke('queue_copy_links', {})
        self.assertEqual(
            self.app.clipboard().text(),
            'https://example.com/a.mp3\nhttps://example.com/b.mp3',
        )
        identity = self.ws.jobs[2]['id']
        self.ws.invoke('queue_copy_links', {'id': identity})
        self.assertEqual(self.app.clipboard().text(), 'https://example.com/c.mp3')
        self.assertEqual([job['checked'] for job in self.ws.jobs], [True, True, False])
        self.ws.invoke('queue_action', {'name': 'remove', 'id': identity})
        self.assertEqual(len(self.ws.jobs), 2)
        self.ws.invoke('undo_queue', {})
        self.assertEqual(len(self.ws.jobs), 3)

    def test_clipboard_requires_confirmation_and_deduplicates(self):
        from types import SimpleNamespace

        self.ws.settings['clipboard_links'] = True
        with (
            patch(
                'qt_workspace_ui.QGuiApplication.clipboard',
                return_value=SimpleNamespace(
                    text=lambda: 'https://www.youtube.com/watch?v=abcdefghijk'
                ),
            ),
            patch.object(self.ws, 'enqueue') as add,
        ):
            self.ws.clipboard_changed()
            add.assert_not_called()
            self.assertEqual(self.ws.choice['type'], 'confirm')
            self.ws.replyChoice(self.ws.choice['identity'], {'yes': True})
            add.assert_called_once()
            self.ws.clipboard_changed()
            self.assertFalse(self.ws.choice)

    def test_media_selection_and_duplicate_choices_forward_replies(self):
        self.ws.present_choice(
            'media',
            {
                'type': 'choose_media',
                'candidates': [{'id': 'a', 'kind': 'Vídeo', 'title': 'A'}],
            },
        )
        self.assertTrue(self.ws.choice['candidates'][0]['outputCodes'])
        self.ws.replyChoice('media', {'cancel': True})
        self.assertFalse(self.ws.choice)
        picked = []
        self.ws.confirm('Dup', 'file', lambda: picked.append(True))
        self.ws.replyChoice(self.ws.choice['identity'], {'yes': False})
        self.assertEqual(picked, [])

    def test_converter_real_audio_and_original_preserved(self):
        if not TOOLS.is_dir():
            self.skipTest('FFmpeg required')
        source = self.tone()
        original = source.read_bytes()
        target = self.root / 'result.mp3'
        self.ws.accept_files('converter', [str(source)])
        self.assertEqual(self.ws.options['converterFormat'], 'MP3')
        self.ws.convert_to([str(source)], str(target))
        self.task_done('convert')
        self.assertTrue(target.is_file(), self.ws.status)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(len(self.ws.library.history()), 1)

    def test_metadata_single_and_batch_use_existing_editor(self):
        if not TOOLS.is_dir():
            self.skipTest('FFmpeg required')
        source = self.tone()
        target = self.root / 'taggable.mp3'
        self.ws.options['converterFormat'] = 'MP3'
        self.ws.convert_to([str(source)], str(target))
        self.task_done('convert')
        self.ws.accept_files('metadata', [str(target)])
        self.task_done('audio_read')
        self.ws.options['metadata']['title'] = 'Edited'
        self.ws.edit_audio()
        self.task_done('audio_edit')
        from audio_library import read_audio

        results = [
            row for row in self.ws.library.history() if row['path'] != str(target)
        ]
        self.assertTrue(results, self.ws.status)
        self.assertEqual(read_audio(results[0]['path'])['title'], 'Edited')
        self.assertNotEqual(read_audio(target)['title'], 'Edited')
        other = self.root / 'second.mp3'
        other.write_bytes(target.read_bytes())
        self.ws.accept_files('metadata', [str(target), str(other)])
        self.task_done('audio_read')
        self.ws.options['metadata']['album'] = 'Batch album'
        self.ws.options['metadataFields'] = {'album': True}
        self.ws.edit_audio()
        self.task_done('audio_edit')
        self.assertIn('2 arquivos salvos', self.ws.status)

    def test_metadata_batch_tab_only_writes_selected_files(self):
        import wave
        from audio_library import read_audio

        for name in ('one.wav', 'two.wav', 'three.wav'):
            with wave.open(str(self.root / name), 'wb') as audio:
                audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                audio.writeframes(bytes(1600))
        self.ws.load_metadata_batch(directory=str(self.root))
        self.task_done('metadata_batch_read')
        rows = self.ws.options['metadataBatchRows']
        self.assertEqual([row['filename'] for row in rows], ['one.wav', 'three.wav', 'two.wav'])
        self.ws.accept_files('metadata_batch', [str(self.root / 'two.wav')])
        self.task_done('metadata_batch_read')
        self.assertEqual(len(self.ws.options['metadataBatchRows']), 3)
        sources = [row['source'] for row in rows if row['filename'] != 'three.wav']
        self.ws.edit_metadata_batch(dict(sources=sources, changes={'album': 'Batch album'}, overwrite=True))
        self.task_done('metadata_changes_preview')
        review = self.ws.choice
        self.assertEqual([row['source'] for row in review['entries']], sources)
        self.ws.replyChoice(review['identity'], {'selected': {'0': ['album'], '1': ['album']}})
        self.task_done('audio_edit')
        self.task_done('metadata_batch_read')
        self.assertEqual([read_audio(path)['album'] for path in sources], ['Batch album', 'Batch album'])
        self.assertFalse(read_audio(str(self.root / 'three.wav')).get('album'))
        self.assertEqual(self.ws.options['metadataSources'], [])

    def test_metadata_batch_folder_subfolders_are_optional(self):
        import wave

        nested = self.root / 'album' / 'disc'
        nested.mkdir(parents=True)
        for path in (self.root / 'one.wav', nested.parent / 'two.wav', nested / 'three.WAV'):
            with wave.open(str(path), 'wb') as audio:
                audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                audio.writeframes(bytes(1600))
        (nested / 'notes.txt').touch()

        with patch('PySide6.QtWidgets.QFileDialog.getExistingDirectory', return_value=str(self.root)):
            params = {'kind': 'metadata_batch_folder'}
            self.ws.invoke('pick', params)
            self.task_done('metadata_batch_read')
            self.assertEqual([row['filename'] for row in self.ws.options['metadataBatchRows']], ['one.wav'])

            self.ws.invoke('pick', dict(params, includeSubfolders=True))
            self.task_done('metadata_batch_read')
            self.assertEqual(
                [row['filename'] for row in self.ws.options['metadataBatchRows']],
                ['one.wav', 'two.wav', 'three.WAV'],
            )

    def test_metadata_batch_renames_plays_and_pastes_tags(self):
        from audio_library import read_audio, write_audio

        self.addCleanup(self.app.clipboard().clear)
        source = self.tone('source.wav').resolve()
        target = self.tone('target.wav').resolve()
        write_audio(str(source), {'album': 'Source album'})
        self.ws.load_metadata_batch([str(source), str(target)])
        self.task_done('metadata_batch_read')
        row = self.ws.options['metadataBatchRows'][0]
        with self.assertRaises(ValueError):
            self.ws.rename_metadata_batch_file(row, 'target')
        with self.assertRaises(ValueError):
            self.ws.rename_metadata_batch_file(row, '../bad')
        self.ws.invoke('metadata_batch_rename', {'source': str(source), 'name': 'renamed'})
        self.task_done('metadata_batch_read')
        renamed = source.with_name('renamed.wav')
        self.assertFalse(source.exists())
        self.assertEqual(read_audio(str(renamed))['album'], 'Source album')
        self.assertEqual(self.ws.options['metadataBatchRows'][0]['filename'], renamed.name)
        with patch.object(self.ws.player, 'play') as play:
            self.ws.invoke('metadata_batch_play', {'source': str(renamed), 'start': 0.05})
            self.assertEqual(play.call_args.args[0], str(renamed))
            self.assertEqual(play.call_args.kwargs['start'], 0.05)
            self.assertTrue(play.call_args.kwargs['full_track'])
            self.ws.invoke('metadata_batch_stop', {})

        self.ws.invoke('metadata_batch_copy', {'source': str(renamed)})
        self.task_done('audio_tags_copy')
        self.ws.invoke('metadata_batch_paste', {'source': str(target)})
        self.assertEqual(self.ws.options['metadataBatchClipboardFields']['album'], 'Source album')
        self.assertFalse(read_audio(str(target)).get('album'))
        self.ws.edit_metadata_batch(dict(sources=[str(target)], overwrite=True))
        self.task_done('metadata_changes_preview')
        review = self.ws.choice
        self.ws.replyChoice(review['identity'], {'selected': {'0': ['album']}})
        self.task_done('audio_edit')
        self.task_done('metadata_batch_read')
        self.assertEqual(read_audio(str(target))['album'], 'Source album')

    def test_metadata_batch_pastes_tags_or_cover_only_to_selected_files(self):
        from audio_library import read_audio, write_audio
        from batch_artwork import load
        from PySide6.QtGui import QImage

        self.addCleanup(self.app.clipboard().clear)
        origin, first, second, unselected = [
            str(self.tone(name).resolve())
            for name in ('origin.wav', 'first.wav', 'second.wav', 'unselected.wav')
        ]
        targets = [first, second]
        self.ws.load_metadata_batch([origin, *targets, unselected])
        self.task_done('metadata_batch_read')

        def save(sources, field):
            self.ws.edit_metadata_batch(dict(sources=sources, overwrite=True))
            self.task_done('metadata_changes_preview')
            choice = self.ws.choice
            selection = {
                str(index): [field]
                for index, entry in enumerate(choice['entries'])
                if entry['source'] in targets
            }
            self.assertEqual(len(selection), len(targets))
            self.assertTrue(all(not entry['fields'] for entry in choice['entries']
                                if entry['source'] not in targets))
            self.ws.replyChoice(choice['identity'], {'selected': selection})
            self.task_done('audio_edit')
            self.task_done('metadata_batch_read')

        write_audio(origin, {'album': 'Copied album'})
        self.ws.invoke('metadata_batch_copy', {'source': origin})
        self.task_done('audio_tags_copy')
        self.ws.invoke('metadata_batch_paste', {'sources': targets})
        save([*targets, unselected], 'album')
        self.assertTrue(all(read_audio(source)['album'] == 'Copied album' for source in targets))
        self.assertFalse(read_audio(unselected).get('album'))

        self.ws.invoke('metadata_batch_clear_paste', {})
        image = QImage(24, 24, QImage.Format.Format_RGB32)
        image.fill(0xffaa2200)
        self.app.clipboard().setImage(image)
        self.ws.invoke('metadata_batch_paste', {'sources': targets})
        self.task_done('metadata_batch_paste_cover')
        self.assertEqual(set(self.ws.options['metadataBatchArtworkChanges']), set(targets))
        self.assertTrue(all(not load(source)['pictures'] for source in targets))
        save([*targets, unselected], '__cover__')
        self.assertTrue(all(load(source)['pictures'] for source in targets))
        self.assertFalse(load(unselected)['pictures'])

        cover = self.root / 'unselected.png'
        self.assertTrue(image.save(str(cover)))
        write_audio(unselected, {}, cover_path=str(cover))
        self.ws.invoke('metadata_batch_remove_cover', {'sources': [*targets, origin]})
        self.task_done('metadata_batch_remove_cover')
        self.assertEqual(set(self.ws.options['metadataBatchArtworkChanges']), set(targets))
        self.assertTrue(all(load(source)['pictures'] for source in targets))
        save([*targets, origin, unselected], '__cover__')
        self.assertTrue(all(not load(source)['pictures'] for source in targets))
        self.assertTrue(load(unselected)['pictures'])

    def test_metadata_batch_identifies_and_stages_results_per_file(self):
        one = self.tone('Artist - One.wav').resolve()
        two = self.tone('Two.wav').resolve()
        self.ws.load_metadata_batch([str(one), str(two)])
        self.task_done('metadata_batch_read')
        candidate = dict(title='Matched one', artists=['Artist'], source_url='catalog:one')
        result = dict(anchor=dict(title='One', artists=['Artist']), candidates=[candidate])
        with patch('filename_metadata.search', return_value=result) as search, patch(
            'filename_metadata.details', return_value={'changes': {'title': 'Matched one'}}
        ):
            self.ws.invoke('metadata_batch_identify_name', {'source': str(one)})
            self.task_done('audio_name_search')
            self.assertEqual(search.call_args.args[0]['filename'], one.name)
            self.ws.replyChoice(self.ws.choice['identity'], {'selected_id': 'catalog:one'})
            self.task_done('audio_name_details')
        with patch('audio_identification.identify_audio', return_value={'title': 'Matched two', '_recording_id': 'two'}):
            self.ws.invoke('metadata_batch_identify_audio', {'source': str(two)})
            self.task_done('audio_identify')
            self.ws.replyChoice(self.ws.choice['identity'], {'selected_id': 'acoustid:two'})
        matches = self.ws.options['metadataBatchMatches']
        self.assertEqual(matches[str(one)]['changes']['title'], 'Matched one')
        self.assertEqual(matches[str(two)]['changes']['title'], 'Matched two')
        self.ws.edit_metadata_batch(dict(sources=[str(one), str(two)], overwrite=True))
        self.task_done('metadata_changes_preview')
        self.assertEqual([row['fields'][0]['after'] for row in self.ws.choice['entries']], ['Matched one', 'Matched two'])

    def test_metadata_batch_cover_menu_stages_multiple_images_and_removal(self):
        from mutagen.wave import WAVE
        from PIL import Image

        self.addCleanup(self.app.clipboard().clear)
        source = str(self.tone('cover.wav').resolve())
        untouched = str(self.tone('untouched.wav').resolve())
        self.ws.load_metadata_batch([source, untouched])
        self.task_done('metadata_batch_read')
        self.ws.metadata_batch_artwork(source)
        self.task_done('metadata_batch_artwork')
        red = self.root / 'red.png'
        blue = self.root / 'blue.png'
        Image.new('RGB', (24, 24), 'red').save(red)
        Image.new('RGB', (32, 20), 'blue').save(blue)

        def action(command, **params):
            self.ws.dispatch('metadata_batch_cover', dict(params, command=command, source=source))

        def save():
            self.ws.edit_metadata_batch(dict(sources=[source], overwrite=True))
            self.task_done('metadata_changes_preview')
            review = self.ws.choice
            self.assertEqual(review['entries'][0]['fields'][0]['key'], '__cover__')
            self.ws.replyChoice(review['identity'], {'selected': {'0': ['__cover__']}})
            self.task_done('audio_edit')
            self.task_done('metadata_batch_read')
            self.task_done('metadata_batch_artwork')

        with patch('PySide6.QtWidgets.QFileDialog.getOpenFileName', side_effect=[(str(red), ''), (str(blue), '')]):
            action('add')
            action('add')
        action('type', type=4)
        action('cut')
        action('paste')
        self.assertEqual(len(self.ws.options['metadataBatchArtwork']['items']), 1)
        with patch('PySide6.QtWidgets.QFileDialog.getOpenFileName', return_value=(str(red), '')):
            action('add')
        action('crop', zoom=1, x=0, y=0)
        self.task_done('cover_crop')
        save()
        self.assertEqual(sorted(int(frame.type) for frame in WAVE(source).tags.getall('APIC')), [3, 4])
        self.assertIsNone(WAVE(untouched).tags)
        action('remove')
        action('remove')
        save()
        self.assertEqual(WAVE(source).tags.getall('APIC'), [])

    def test_images_export_preserves_source(self):
        from PIL import Image

        source = self.root / 'source.png'
        Image.new('RGB', (160, 90), 'blue').save(source)
        original = source.read_bytes()
        self.ws.accept_files('image', [str(source)])
        self.ws.setSetting('image_format', 'JPG')
        self.ws.invoke('image_export', {})
        self.task_done('image_export')
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(len(list((self.root / 'out').glob('*.jpg'))), 1)

    def test_remote_image_preview_direct_and_page(self):
        from PIL import Image

        source = self.root / 'remote.png'
        Image.new('RGB', (160, 90), 'blue').save(source)
        (self.root / 'page.html').write_text(
            '<meta property="og:image" content="/remote.png">'
        )

        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(
            ('127.0.0.1', 0), functools.partial(Handler, directory=str(self.root))
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.ws.accept_files('image', [str(source)])
            for name in ('remote.png', 'page.html'):
                self.ws.setOption(
                    'imageUrl', f'http://127.0.0.1:{server.server_port}/{name}'
                )
                self.assertEqual(self.ws.options['imageSource'], '')
                before = self.ws.library.history()
                self.ws.invoke('image_preview', {})
                self.task_done('image_gallery_manifest')
                self.task_done('image_gallery_thumbnail')
                images = self.ws.options.get('imageGallery', [])
                self.assertEqual(len(images), 1, self.ws.status)
                with Image.open(images[0]['path']) as preview:
                    self.assertEqual(preview.size, (160, 90))
                self.assertTrue(self.ws.options['imageGalleryEmbedded'])
                self.assertEqual(self.ws.options['imagePreview'], images[0]['url'])
                self.assertEqual(self.ws.library.history(), before)
                self.ws.dispatch('preview_images', {'url': self.ws.options['imageUrl']})
                self.task_done('image_gallery_manifest')
                self.task_done('image_gallery_thumbnail')
                self.assertFalse(self.ws.options['imageGalleryEmbedded'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_embedded_artwork_is_a_qt_image_url(self):
        import base64, io
        from PIL import Image

        data = io.BytesIO()
        Image.new('RGB', (80, 80), 'red').save(data, format='PNG')
        self.ws.audio_loaded(
            {
                'record': {'title': 'Artwork'},
                'cover': base64.b64encode(data.getvalue()).decode('ascii'),
            }
        )
        from PySide6.QtGui import QImage

        cover = self.ws.options['metadataCover']
        self.assertTrue(cover.startswith('data:image/png;base64,'))
        self.assertFalse(
            QImage.fromData(base64.b64decode(cover.split(',', 1)[1])).isNull()
        )
        self.ws.invoke('undo_cover', {})
        self.assertEqual(self.ws.options['metadataCover'], cover)

    def test_sidebar_groups_do_not_mix_tools_and_library(self):
        rows = self.ws.navigation
        self.assertEqual(
            [row['group'] for row in rows if 'group' in row],
            ['BIBLIOTECA', 'FERRAMENTAS'],
        )
        split = next(
            i for i, row in enumerate(rows) if row.get('group') == 'FERRAMENTAS'
        )
        self.assertEqual(
            {row['key'] for row in rows[1:split]},
            {'catalog', 'downloads', 'queue', 'playlists', 'folder_library', 'history', 'effects'},
        )
        self.assertEqual(
            {row['key'] for row in rows[split + 1 :]},
            {'images', 'converter', 'metadata'},
        )
        keys = [row['key'] for row in rows if 'key' in row]
        self.assertEqual(keys.index('folder_library'), keys.index('playlists') + 1)

    def test_comparison_summary_is_readable_and_notifications_can_be_disabled(self):
        messages = []
        self.ws.message.connect(lambda title, text: messages.append((title, text)))
        result = {
            'counts': {'present': 2, 'missing': 11, 'review': 1, 'queued': 3},
            'has_previous': True,
            'new_count': 4,
            'removed_count': 1,
        }
        self.ws.collection_compared(result)
        self.assertIn('Ausentes: 11', messages[-1][1])
        self.assertIn('Já disponíveis: 2', messages[-1][1])
        self.assertIn('Adicionadas à playlist: 4', messages[-1][1])
        self.assertNotIn('"counts"', messages[-1][1])
        self.assertEqual(self.ws.taskLabel('collection'), 'carregamento da playlist')
        self.assertNotIn('unknown', self.ws.taskLabel('unknown'))
        self.ws.setSetting('notifications_enabled', False)
        self.ws.persist()
        self.assertIs(self.store.load()['notifications_enabled'], False)
        messages.clear()
        self.ws.collection_compared(result)
        self.ws.show_result({'message': 'Concluído'})
        self.assertEqual(messages, [])
        self.assertEqual(self.ws.status, 'Concluído')
        self.ws.show_result({'message': 'Consulta solicitada'}, notification=False)
        self.assertEqual(messages[-1][1], 'Consulta solicitada')
        self.ws.invoke('invalid_action', {})
        self.assertGreater(len(messages), 1)
        self.ws.setSetting('notifications_enabled', True)
        self.ws.show_result({'message': 'Pronto'})
        self.assertEqual(messages[-1][1], 'Pronto')

    def test_notifications_toggle_controls_queue_sound_and_system_notice(self):
        from unittest.mock import Mock

        with (
            patch.object(self.ws, 'tray', Mock()) as tray,
            patch('winsound.PlaySound') as sound,
        ):
            self.ws.settings.update(
                finish_action='Som e notificação', notifications_enabled=False
            )
            self.ws.queue_finished()
            tray.showMessage.assert_not_called()
            sound.assert_not_called()
            self.ws.settings['notifications_enabled'] = True
            self.ws.queue_finished()
            tray.showMessage.assert_called_once()
            sound.assert_called_once()

    def test_collection_comparison_selects_only_missing(self):
        self.ws.collection_loaded(
            {
                'title': 'List',
                'tracks': [
                    {
                        'title': 'A',
                        'artists': ['X'],
                        'source_url': 'https://www.deezer.com/track/1',
                    },
                    {
                        'title': 'B',
                        'artists': ['X'],
                        'source_url': 'https://www.deezer.com/track/2',
                    },
                ],
            }
        )
        self.ws.collection_compared(
            {
                'items': [
                    {'index': 0, 'state': 'present'},
                    {'index': 1, 'state': 'missing'},
                ],
                'counts': {'present': 1, 'missing': 1},
            }
        )
        self.ws.invoke('playlist_missing', {})
        self.assertFalse(self.ws.playlistModel.rows[0]['checked'])
        self.assertTrue(self.ws.playlistModel.rows[1]['checked'])

    def test_engine_real_download_from_local_server(self):
        if not TOOLS.is_dir():
            self.skipTest('FFmpeg required')
        source = self.tone()

        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def copyfile(self, *args):
                try:
                    super().copyfile(*args)
                except ConnectionError:
                    pass

        server = http.server.ThreadingHTTPServer(
            ('127.0.0.1', 0), functools.partial(Handler, directory=str(self.root))
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.ws.enqueue(
                [f'http://127.0.0.1:{server.server_port}/{source.name}'],
                {'mode': 'original', 'playlist': False, 'synced_lyrics': False},
                start=True,
            )
            self.wait_for(lambda: not self.ws.active, 30000)
            self.assertEqual(
                self.ws.jobs[0]['state'], 'Concluído', self.ws.jobs[0].get('last_error')
            )
            self.assertTrue(self.ws.library.history())
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_parallel_duplicate_downloads_publish_two_complete_files(self):
        if not TOOLS.is_dir():
            self.skipTest('FFmpeg required')
        source = self.tone()

        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def copyfile(self, *args):
                try:
                    super().copyfile(*args)
                except ConnectionError:
                    pass

        server = http.server.ThreadingHTTPServer(
            ('127.0.0.1', 0), functools.partial(Handler, directory=str(self.root))
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.ws.settings.update(
                detect_duplicates=False,
                concurrent_downloads='2',
                memory_reserve='Sem reserva',
            )
            url = f'http://127.0.0.1:{server.server_port}/{source.name}'
            self.ws.enqueue(
                [url, url],
                {'mode': 'original', 'playlist': False, 'duplicate_policy': 'keep'},
                start=True,
            )
            self.assertEqual(len(self.ws.active), 2)
            self.wait_for(lambda: not self.ws.active, 30000)
            self.assertEqual(
                [job['state'] for job in self.ws.jobs],
                ['Concluído', 'Concluído'],
                self.ws.logs,
            )
            files = [Path(row['path']) for row in self.ws.library.history()]
            self.assertEqual(len(set(files)), 2)
            for path in files:
                self.assertEqual(path.read_bytes(), source.read_bytes())
            self.assertFalse((Path(self.ws.settings['folder']) / '.onda-work').exists())
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_waiting_for_youtube_version_releases_slot_until_choice_can_resume(self):
        from unittest.mock import Mock

        self.ws.settings.update(concurrent_downloads=1, memory_reserve='Nenhuma')
        first, second, third = self.ws.enqueue(
            [f'https://example.com/{index}.mp3' for index in range(3)]
        )
        with patch.object(self.ws, 'launch_thread') as launch:
            self.ws.begin_queue(manual=True)
            self.assertEqual(launch.call_count, 1)
            self.ws.on_event(first['id'], {'type': 'choose_version', 'candidates': []})
            self.assertEqual(first['state'], 'Aguardando escolha')
            self.assertEqual(second['state'], 'Em andamento')
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(self.ws.library.load_queue()[0]['state'], 'Na fila')

            process = Mock()
            process.poll.return_value = None
            self.ws.on_event('process', {'id': first['id'], 'process': process})
            self.ws.replyChoice(first['id'], {'selected_id': 'video'})
            self.assertEqual(first['state'], 'Na fila')
            process.stdin.write.assert_not_called()

            self.ws.on_event('finished', {'id': second['id'], 'success': True, 'cancelled': False})
            process.stdin.write.assert_called_once_with('{"selected_id": "video"}\n')
            self.assertEqual(first['state'], 'Em andamento')
            self.assertEqual(third['state'], 'Na fila')
            self.assertEqual(launch.call_count, 2)
            self.ws.on_event('finished', {'id': first['id'], 'success': True, 'cancelled': False})
            self.assertEqual(third['state'], 'Em andamento')
            self.assertEqual(launch.call_count, 3)
            self.ws.on_event('finished', {'id': third['id'], 'success': True, 'cancelled': False})

    def test_worker_interactive_protocol_and_cancellation(self):
        fixture = self.root / 'worker.py'
        fixture.write_text(
            'import json,sys\njson.loads(sys.stdin.readline())\nprint(json.dumps({"type":"choose_media","candidates":[{"id":"a","kind":"Foto","title":"A"}]}),flush=True)\nreply=json.loads(sys.stdin.readline())\nassert reply["selected_ids"]==["a"]\nprint(json.dumps({"type":"done"}),flush=True)\n',
            encoding='utf-8',
        )
        job = self.ws.enqueue(['https://example.com/a.mp3'])[0]
        identity = job['id']
        cancel = threading.Event()
        self.ws.active[identity] = {'cancel': cancel, 'process': None}
        job['state'] = 'Em andamento'
        self.ws.launch_thread(
            lambda: self.ws.process_worker(identity, {}, cancel, str(fixture))
        )
        self.wait_for(lambda: bool(self.ws.choice))
        self.ws.replyChoice(identity, {'selected_ids': ['a']})
        self.wait_for(lambda: not self.ws.active)
        self.assertEqual(job['state'], 'Concluído')

    def test_effects_queue_auto_advance_waits_for_transition_boundary(self):
        row = {'source': 'next.mp3', 'record': {'title': 'Next'}, 'duration': 120}
        self.ws.options.update(
            effectsQueue=[row, row],
            effectsQueueIndex=0,
            duration=100,
            speed=50,
            previewActive=True,
            effectsPaused=False,
        )
        self.ws.effects_transport = True
        self.ws.preview_kind = 'effects'
        self.ws.player.active = True
        self.ws.settings.update(
            jukebox_gradual_transition=True, jukebox_transition_seconds=3
        )
        with (
            patch.object(self.ws, 'play_effects_entry') as advance,
            patch.object(self.ws.player, 'position_snapshot', return_value=98),
        ):
            self.ws.tick()
            advance.assert_not_called()
        with (
            patch.object(self.ws, 'play_effects_entry') as advance,
            patch.object(self.ws.player, 'position_snapshot', return_value=99),
        ):
            self.ws.tick()
            advance.assert_called_once_with(1)
        self.ws.settings['jukebox_gradual_transition'] = False
        with (
            patch.object(self.ws, 'play_effects_entry') as advance,
            patch.object(self.ws.player, 'position_snapshot', return_value=99),
        ):
            self.ws.tick()
            advance.assert_not_called()
            self.ws.player.active = False
            self.ws.tick()
            advance.assert_called_once_with(1)

    def test_effects_queue_switch_respects_gradual_setting(self):
        from audio_tools import PreviewPlayer

        for gradual in (False, True):
            self.ws.stop_preview()
            self.ws.settings.update(
                jukebox_gradual_transition=gradual, jukebox_transition_seconds=3
            )
            row = {
                'source': 'next.mp3',
                'record': {'title': 'Next', 'artists': []},
                'duration': 120,
                'cover_url': '',
            }
            self.ws.options.update(
                effectsQueue=[row],
                effectsQueueIndex=-1,
                effectsSource='old.mp3',
                effectsRecord={'title': 'Old'},
                duration=100,
                position=20,
            )
            self.ws.preview_kind = 'effects'
            old = self.ws.player
            old.active = True
            old.position = 20
            incoming = PreviewPlayer()

            def play(*args, **kwargs):
                self.ws.player.active = True

            with (
                patch('audio_tools.PreviewPlayer', return_value=incoming),
                patch.object(old, 'play') as outgoing,
                patch.object(self.ws, 'run_task'),
                patch.object(
                    incoming if gradual else old, 'play', side_effect=play
                ) as started,
            ):
                self.ws.play_effects_entry(0)
                self.assertEqual(self.ws.options['effectsQueueIndex'], 0)
                self.assertEqual(self.ws.options['effectsSource'], 'next.mp3')
                self.assertEqual(
                    started.call_args.kwargs['fade_in'], 3 if gradual else 0
                )
                self.assertEqual(
                    started.call_args.kwargs['fade_out'], 3 if gradual else 0
                )
                self.assertEqual(len(self.ws.effects_tails), 1 if gradual else 0)
                if gradual:
                    self.assertEqual(outgoing.call_args.kwargs['fade_out'], 3)
            self.ws.stop_preview()
            incoming.close()

    def test_effects_transport_aliases_use_the_unified_playback_controls(self):
        with (
            patch.object(self.ws.player, 'play') as legacy_play,
            patch.object(self.bridge, 'playPause') as toggle,
            patch.object(self.bridge, 'nextTrack') as next_track,
            patch.object(self.bridge, 'previousTrack') as previous,
        ):
            self.ws.invoke('effects_play_pause', {})
            self.ws.invoke('effects_play_pause', {})
            self.ws.invoke('effects_next', {})
            self.ws.invoke('effects_previous', {})
            self.assertEqual(toggle.call_count, 2)
            next_track.assert_called_once_with()
            previous.assert_called_once_with()
            legacy_play.assert_not_called()

    def test_jukebox_resume_pauses_effects_and_preserves_source_position(self):
        from unittest.mock import Mock

        player = Mock(active=True)
        player.position_snapshot.return_value = 47
        player.stop.side_effect = lambda: setattr(player, 'active', False)
        self.ws.preview_kind = 'effects'
        self.ws.options.update(effectsSource='effects.wav', duration=180, position=10)
        self.bridge.paused.set()
        self.bridge.update_state(playing=True, paused=True)
        with patch.object(self.ws, 'player', player):
            self.bridge.playPause()
            self.assertFalse(player.active)
            self.assertTrue(self.ws.options['effectsPaused'])
            self.assertEqual(self.ws.options['position'], 47)
            self.assertEqual(self.ws.options['effectsSource'], 'effects.wav')
            self.assertFalse(self.bridge.state['paused'])

    def test_unified_playback_search_and_file_preparation_can_be_cancelled(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject, QUrl

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        source = self.tone()

        def searching(query, client, config, account, cancelled):
            while not cancelled():
                time.sleep(0.01)
            return {'tracks': [{'title': 'Stale'}]}

        def preparing(source, config, cancel, progress):
            cancel.wait(3)
            return {}

        try:
            ws.selectPage('effects')
            self.settle()
            button = window.findChild(QObject, 'playbackSearchButton')
            progress = window.findChild(QObject, 'playbackPreparationProgress')
            self.assertIsNotNone(progress)
            self.assertFalse(progress.property('visible'))
            with (
                patch('playback_input.resolve_input', side_effect=searching),
                patch.object(bridge, 'prepare_local', side_effect=preparing),
            ):
                for lookup in (True, False):
                    if lookup:
                        bridge.search('Fixture song')
                    else:
                        bridge.openFile(QUrl.fromLocalFile(str(source)))
                    self.settle()
                    self.assertTrue(progress.property('visible'))
                    self.assertTrue(button.property('enabled'))
                    self.assertEqual(button.property('text'), 'Cancelar')
                    cancel = bridge.lookup_cancelled if lookup else bridge.cancelled
                    QMetaObject.invokeMethod(button, 'clicked')
                    self.assertTrue(cancel.is_set())
                    self.wait_for(
                        lambda: not any(worker.is_alive() for worker in bridge.workers)
                    )
                    self.settle()
                    self.assertFalse(progress.property('visible'))
                    self.assertFalse(bridge.state['busy'])
                    self.assertEqual(bridge.state['results'], [])
                    self.assertIsNone(bridge.model)
        finally:
            close_application(engine, bridge)

    def test_window_layout_is_persisted_independently_of_settings(self):
        from PySide6.QtGui import QWindow

        window = QWindow()
        window.setGeometry(40, 50, 600, 400)
        self.ws.attach(window)
        self.ws.capture_window_layout()
        self.ws.save_window_layout()
        data = json.loads(self.ws.store.path.with_name('window.json').read_text())
        self.assertEqual(
            (data['x'], data['y'], data['width'], data['height']), (40, 50, 600, 400)
        )
        restored = QWindow()
        self.ws.attach(restored)
        self.assertEqual(
            (restored.x(), restored.y(), restored.width(), restored.height()),
            (40, 50, 600, 400),
        )
        self.ws.window_save_timer.stop()

    def open_floating_player(self, window):
        from PySide6.QtCore import QObject, QMetaObject

        self.assertIsNone(window.findChild(QObject, 'miniPlayer'))
        button = window.findChild(QObject, 'compactFloatingPlayerButton')
        self.assertTrue(QMetaObject.invokeMethod(button, 'clicked'))
        self.settle()
        player = window.findChild(QObject, 'miniPlayer')
        self.assertTrue(player.isVisible())
        return player

    def test_miniplayer_lyrics_and_queue_resize_without_clipping(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject

        app, engine, bridge = create_application(complete=False)
        try:
            for name in ('miniPlayer',):
                mini = self.open_floating_player(engine.rootObjects()[0])
                for mode in (
                    'lyricsVisible',
                    'queueVisible',
                    'lyricsVisible',
                    'queueVisible',
                ):
                    mini.setProperty(mode, True)
                    self.wait_for(lambda: mini.height() >= 450)
                    self.assertGreaterEqual(mini.height(), 450)
                    if mode == 'lyricsVisible':
                        lyrics = mini.findChild(QObject, 'miniPlayerLyrics')
                        self.assertGreater(lyrics.property('height'), 100)
                        self.assertLess(
                            lyrics.property('y') + lyrics.property('height'),
                            mini.height(),
                        )
                    mini.setProperty(mode, False)
                    self.wait_for(lambda: mini.height() <= 310)
                    self.assertLessEqual(mini.height(), 310)
        finally:
            close_application(engine, bridge)

    def test_miniplayer_remains_independent_and_obeys_current_minimize_setting(self):
        from qt_desktop_ui import create_application, close_application
        from preferences import PreferenceStore
        from PySide6.QtCore import QMetaObject, Qt

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            for name in ('miniPlayer',):
                mini = self.open_floating_player(window)
                for minimize in (True, False, True, False):
                    window.showNormal()
                    mini.hide()
                    ws.setSetting('minimize_on_miniplayer', minimize)
                    self.settle()
                    QMetaObject.invokeMethod(mini, 'openPlayer')
                    self.settle()
                    self.assertIsNone(mini.transientParent())
                    self.assertEqual(
                        window.windowState() == Qt.WindowMinimized, minimize
                    )
                    self.assertTrue(mini.isVisible())
                    self.assertEqual(mini.windowState(), Qt.WindowNoState)
                    window.showMinimized()
                    self.settle()
                    self.assertTrue(mini.isVisible())
                    self.assertEqual(mini.windowState(), Qt.WindowNoState)
                    if (
                        os.name == 'nt'
                        and os.environ.get('QT_QPA_PLATFORM') == 'windows'
                    ):
                        import ctypes
                        from ctypes import wintypes

                        user32 = ctypes.windll.user32
                        user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
                        user32.GetWindow.restype = wintypes.HWND
                        user32.IsWindowVisible.argtypes = [wintypes.HWND]
                        user32.IsWindowVisible.restype = wintypes.BOOL
                        user32.IsIconic.argtypes = [wintypes.HWND]
                        user32.IsIconic.restype = wintypes.BOOL
                        handle = int(mini.winId())
                        self.assertFalse(user32.GetWindow(handle, 4))  # GW_OWNER
                        self.assertTrue(user32.IsWindowVisible(handle))
                        self.assertFalse(user32.IsIconic(handle))
                    QMetaObject.invokeMethod(mini, 'restoreMain')
                    self.settle()
                    self.assertFalse(mini.isVisible())
                    self.assertNotEqual(window.windowState(), Qt.WindowMinimized)
            ws.persist()
            self.assertIs(
                PreferenceStore.clean({'minimize_on_miniplayer': False})[
                    'minimize_on_miniplayer'
                ],
                False,
            )
        finally:
            close_application(engine, bridge)

    def test_unified_miniplayer_uses_current_track_transport_and_audio_volume(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject

        app, engine, bridge = create_application(complete=False)
        window = engine.rootObjects()[0]
        try:
            bridge.update_state(title='Unified song', artist='Artist', album='Album')
            mini = self.open_floating_player(window)
            self.assertIsNone(window.findChild(QObject, 'effectsFloatingPlayer'))
            drag = mini.findChild(QObject, 'miniPlayerDragArea')
            self.assertEqual(drag.property('width'), mini.width())
            self.assertEqual(mini.property('trackTitle'), 'Unified song')
            self.assertEqual(mini.property('trackAlbum'), 'Album')
            with patch.object(bridge, 'nextTrack') as play:
                QMetaObject.invokeMethod(mini.findChild(QObject, 'miniNext'), 'clicked')
                play.assert_called_once()
            volume = mini.findChild(QObject, 'miniVolume')
            volume.setProperty('value', 33)
            QMetaObject.invokeMethod(volume, 'moved')
            self.settle()
            self.assertAlmostEqual(bridge.playbackParams['volume'], 33)
        finally:
            close_application(engine, bridge)

    def test_qml_all_pages_settings_and_decisions_have_no_runtime_warnings(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject, qInstallMessageHandler

        warnings = []
        old = qInstallMessageHandler(lambda kind, context, msg: warnings.append(msg))
        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            for name in (
                'comparisonPopup',
                'coverCropPopup',
                'decisionPopup',
                'imageGalleryPopup',
                'lyricsWindow',
                'metadataChangesPopup',
                'spotifyAccountPlaylists',
            ):
                self.assertIsNone(window.findChild(QObject, name))
            for name in (
                'catalog',
                'downloads',
                'queue',
                'playlists',
                'history',
                'images',
                'converter',
                'effects',
                'metadata',
                'jukebox',
            ):
                ws.selectPage(name)
                self.settle()
                self.assertFalse(window.grabWindow().isNull())
            ws.showSettings()
            self.settle()
            settings = window.findChild(QObject, 'settingsPopup')
            self.assertTrue(settings.property('visible'))
            for category in (
                'Geral',
                'Aparência',
                'Downloads',
                'Imagens',
                'Áudio',
                'Contas',
                'Ferramentas',
                'Desempenho',
            ):
                settings.setProperty('category', category)
                self.settle()
            QMetaObject.invokeMethod(settings, 'close')
            ws.searched(
                {
                    'tracks': [
                        {
                            'title': 'A',
                            'artists': ['X'],
                            'source_url': 'https://www.deezer.com/track/1',
                        },
                        {
                            'title': 'B',
                            'artists': ['X'],
                            'source_url': 'https://www.deezer.com/track/2',
                        },
                    ]
                }
            )
            ws.invoke('compare_results', {'index': 0})
            self.settle()
            QMetaObject.invokeMethod(
                window.findChild(QObject, 'comparisonPopup'), 'close'
            )
            from PIL import Image

            cover = self.root / 'gui-cover.png'
            Image.new('RGB', (100, 80), 'green').save(cover)
            ws.accept_files('cover_path', [str(cover)])
            ws.invoke('crop_cover', {})
            self.settle()
            QMetaObject.invokeMethod(
                window.findChild(QObject, 'coverCropPopup'), 'close'
            )
            ws.showShortcuts()
            self.settle()
            self.assertTrue(window.findChild(QObject, 'shortcutsPopup').property('visible'))
            QMetaObject.invokeMethod(
                window.findChild(QObject, 'shortcutsPopup'), 'close'
            )
            QMetaObject.invokeMethod(window.findChild(QObject, 'resetPopup'), 'open')
            self.settle()
            QMetaObject.invokeMethod(window.findChild(QObject, 'resetPopup'), 'close')
            ws.present_choice(
                'link',
                {
                    'type': 'confirm',
                    'title': 'Link copiado',
                    'message': 'Deseja iniciar o download?\nhttps://example.com/image.jpg',
                },
            )
            self.settle()
            popup = window.findChild(QObject, 'decisionPopup')
            self.assertLess(popup.property('height'), 300)
            self.assertGreater(popup.property('height'), 120)
            ws.replyChoice('link', {'cancel': True})
            self.settle()
            ws.present_choice(
                'media',
                {
                    'type': 'choose_media',
                    'candidates': [{'id': 'a', 'kind': 'Foto', 'title': 'A'}],
                },
            )
            self.settle()
            ws.replyChoice('media', {'cancel': True})
            self.settle()
            ws.present_choice(
                'metadata', {'type': 'review_metadata_changes', 'entries': []}
            )
            self.settle()
            review = window.findChild(QObject, 'metadataChangesPopup')
            self.assertTrue(review.property('visible'))
            ws.replyChoice('metadata', {'cancel': True})
            self.settle()
            ws.selectPage('jukebox')
            self.settle()
            lyrics_button = window.findChild(QObject, 'playbackLyricsButton')
            self.assertTrue(QMetaObject.invokeMethod(lyrics_button, 'clicked'))
            self.settle()
            lyrics = window.findChild(QObject, 'lyricsWindow')
            self.assertTrue(lyrics.property('visible'))
            ws.selectPage('catalog')
            self.settle()
            lyrics_button = window.findChild(QObject, 'compactPlaybackLyricsButton')
            self.assertTrue(QMetaObject.invokeMethod(lyrics_button, 'clicked'))
            self.settle()
            self.assertFalse(lyrics.property('visible'))
            ws.setOption('imageGallery', [{'name': 'Teste'}])
            self.settle()
            gallery = window.findChild(QObject, 'imageGalleryPopup')
            self.assertTrue(gallery.property('visible'))
            ws.setOption('imageGallery', [])
            self.settle()
            self.assertFalse(gallery.property('visible'))
            import tkinter

            self.assertIsNone(tkinter._default_root)
            self.assertNotIn('qt_workspace_server_ui', sys.modules)
        finally:
            close_application(engine, bridge)
            qInstallMessageHandler(old)
        self.assertEqual(warnings, [])

    def test_warning_sizes_follow_message_in_light_and_pure_black(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject, qInstallMessageHandler

        warnings = []
        old = qInstallMessageHandler(lambda kind, context, msg: warnings.append(msg))
        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            for theme in ('Claro', 'Preto puro'):
                ws.setSetting('theme_mode', theme)
                ws.message.emit('ONDA', 'Concluído.')
                self.settle()
                popup = window.findChild(QObject, 'messagePopup')
                short = (popup.property('width'), popup.property('height'))
                self.assertLess(short[0], 400)
                self.assertLess(short[1], 230)
                ws.message.emit(
                    'Conferência de arquivos locais',
                    'Já disponíveis: 2'
                    + chr(10)
                    + 'Ausentes: 11'
                    + chr(10)
                    + 'Precisam de revisão: 1'
                    + chr(10)
                    + 'Já na fila: 0',
                )
                self.settle()
                self.assertGreater(popup.property('height'), short[1])
                self.assertGreater(popup.property('width'), short[0])
                ws.message.emit(
                    'Aviso longo',
                    (
                        'Texto longo para conferir a rolagem e o limite de tamanho. '
                        + chr(10)
                    )
                    * 100,
                )
                self.settle()
                self.assertLessEqual(popup.property('height'), 500)
                self.assertLessEqual(popup.property('width'), window.width() - 48)
                self.assertFalse(window.grabWindow().isNull())
                QMetaObject.invokeMethod(popup, 'close')
                ws.present_choice(
                    'short',
                    {'type': 'confirm', 'title': 'Confirmar', 'message': 'Continuar?'},
                )
                self.settle()
                decision = window.findChild(QObject, 'decisionPopup')
                small = decision.property('width')
                self.assertLess(small, 400)
                ws.replyChoice('short', {'cancel': True})
                ws.present_choice(
                    'long',
                    {
                        'type': 'confirm',
                        'title': 'Link copiado',
                        'message': 'Deseja iniciar o download? '
                        + ('https://example.com/long-image-name.jpg' * 5),
                    },
                )
                self.settle()
                self.assertGreater(decision.property('width'), small)
                self.assertLessEqual(decision.property('height'), window.height() - 70)
                ws.replyChoice('long', {'cancel': True})
        finally:
            close_application(engine, bridge)
            qInstallMessageHandler(old)
        self.assertEqual(warnings, [])

    def test_preview_controls_respect_durations_background_and_owner(self):
        from unittest.mock import Mock

        player = Mock(active=False)
        player.messages.return_value = []
        player.position_snapshot.return_value = 12
        player.play.side_effect = lambda *args, **kwargs: setattr(
            player, 'active', True
        )
        player.stop.side_effect = lambda: setattr(player, 'active', False)
        with patch.object(self.ws, 'player', player):
            self.ws.searched(
                {
                    'tracks': [
                        {
                            'title': 'Song',
                            'artists': ['Artist'],
                            'source_url': 'https://www.deezer.com/track/1',
                            'preview_url': 'https://example.com/preview.mp3',
                        }
                    ]
                }
            )
            self.ws.setSetting('search_preview_duration', '15 segundos')
            self.ws.invoke('preview_catalog', {'index': 0})
            self.assertEqual(player.play.call_args.kwargs['duration'], 15)
            self.assertTrue(self.ws.options['previewActive'])
            self.ws.setOption('speed', 90)
            self.assertFalse(self.ws.preview_timer.isActive())
            self.ws.invoke('preview_catalog', {'index': 0})
            self.assertFalse(self.ws.options['previewActive'])
            self.ws.selectPage('effects')
            self.ws.options['effectsSource'] = 'test.wav'
            self.ws.setSetting('effects_preview_duration', '180 segundos')
            self.ws.setSetting('effects_keep_pitch', True)
            self.ws.invoke('effects_preview', {'processed': True})
            self.assertEqual(player.play.call_args.kwargs['duration'], 25)
            self.assertTrue(player.play.call_args.kwargs['keep_pitch'])
            self.ws.setSetting('background_preview', True)
            self.ws.selectPage('downloads')
            self.assertTrue(player.active)
            self.ws.setSetting('background_preview', False)
            self.assertTrue(player.active)
            self.ws.selectPage('effects')
            self.ws.invoke('effects_preview', {'processed': False})
            self.assertFalse(self.ws.options['previewProcessed'])
            self.ws.invoke('effects_preview', {'processed': False})
            self.assertFalse(player.active)
            self.ws.invoke('effects_preview', {'processed': True})
            self.ws.selectPage('catalog')
            self.assertTrue(player.active)

    def test_platform_icons_are_tinted_and_load_in_both_themes(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtQml import QQmlComponent
        from PySide6.QtCore import QUrl
        from qt_platform_icons_ui import PlatformIcons
        from PySide6.QtGui import QColor

        app, engine, bridge = create_application(complete=False)
        try:
            for theme in ('Claro', 'Preto puro'):
                engine.workspace.setSetting('theme_mode', theme)
                color = bridge.palette['text']
                provider = PlatformIcons()
                for key in ('deezer', 'spotify', 'apple_music', 'youtube'):
                    image = provider.requestImage(
                        key + '/' + color.lstrip('#'), None, None
                    )
                    self.assertFalse(image.isNull())
                    pixels = [
                        image.pixelColor(x, y)
                        for x in range(image.width())
                        for y in range(image.height())
                        if image.pixelColor(x, y).alpha() > 200
                    ]
                    self.assertTrue(pixels)
                    self.assertLessEqual(
                        max(
                            abs(a - b)
                            for a, b in zip(
                                pixels[0].getRgb()[:3], QColor(color).getRgb()[:3]
                            )
                        ),
                        1,
                    )
                component = QQmlComponent(engine)
                component.setData(
                    (
                        'import QtQuick; Image { property bool ready: status === Image.Ready; width: 24; height: 24; source: "image://platform/deezer/'
                        + color.lstrip('#')
                        + '" }'
                    ).encode(),
                    QUrl(),
                )
                icon = component.create()
                self.assertIsNotNone(icon)
                self.settle()
                self.assertTrue(icon.property('ready'))
                icon.deleteLater()
        finally:
            close_application(engine, bridge)

    def test_empty_catalog_search_warns_without_starting_a_worker(self):
        messages = []
        self.ws.message.connect(lambda title, text: messages.append((title, text)))
        self.ws.options['query'] = '   '
        with patch.object(self.ws, 'run_task') as run:
            self.ws.invoke('search', {})
        run.assert_not_called()
        self.assertTrue(messages)
        self.assertEqual(self.ws.catalogModel.count, 0)

    def test_primary_search_and_load_buttons_cancel_their_real_tasks(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject, qInstallMessageHandler

        warnings = []
        old = qInstallMessageHandler(lambda kind, context, msg: warnings.append(msg))
        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]

        def operation(action, config, cancel, emit):
            cancel.wait(3)
            return {
                'tracks': [
                    {'title': 'Stale', 'source_url': 'https://example.com/stale'}
                ]
            }

        try:
            with patch('qt_operations_ui.perform', side_effect=operation):
                for page, label, task in [
                    ('catalog', 'Pesquisar', 'search'),
                    ('playlists', 'Carregar', 'collection'),
                ]:
                    ws.selectPage(page)
                    self.settle()
                    button = window.findChild(QObject, 'libraryLoadButton')
                    self.assertEqual(button.property('text'), label)
                    ws.setOption(
                        'query' if page == 'catalog' else 'playlistUrl',
                        (
                            'Fixture song'
                            if page == 'catalog'
                            else 'https://example.com/list'
                        ),
                    )
                    QMetaObject.invokeMethod(button, 'clicked')
                    self.settle()
                    self.assertEqual(button.property('text'), 'Cancelar')
                    cancel = ws.tasks[task]
                    QMetaObject.invokeMethod(button, 'clicked')
                    self.assertTrue(cancel.is_set())
                    self.wait_for(lambda: task not in ws.tasks)
                    self.settle()
                    self.assertEqual(button.property('text'), label)
                    self.assertEqual(ws.catalogModel.count, 0)
                    self.assertEqual(ws.playlistModel.count, 0)
        finally:
            close_application(engine, bridge)
            qInstallMessageHandler(old)
        self.assertEqual(warnings, [])

    def test_export_cancel_targets_only_its_worker(self):
        own = threading.Event()
        other = threading.Event()
        self.ws.active = {
            'export': {'cancel': own, 'process': None, 'operation': 'effects_export'},
            'download': {'cancel': other, 'process': None},
        }
        self.assertIn('effects_export', self.ws.activity['busy'])
        self.ws.cancel_task('effects_export')
        self.assertTrue(own.is_set())
        self.assertFalse(other.is_set())
        self.ws.active.clear()

    def test_image_information_reports_original_and_output_not_thumbnail(self):
        from PIL import Image
        from PySide6.QtCore import QUrl

        source = self.root / 'large.png'
        Image.new('RGB', (2000, 1000), 'blue').save(source)
        self.ws.accept_files('image', [str(source)])
        self.task_done('image_info')
        self.assertEqual(
            self.ws.options['imageInfo']['source'],
            {'width': 2000, 'height': 1000, 'format': 'PNG'},
        )
        self.ws.invoke('image_preview', {})
        self.task_done('image_preview')
        self.assertEqual(self.ws.options['imageInfo']['output']['width'], 2000)
        with Image.open(QUrl(self.ws.options['imagePreview']).toLocalFile()) as preview:
            self.assertEqual(preview.size, (1400, 700))
        self.ws.setSetting('image_format', 'JPG')
        self.ws.setSetting('image_size', 'Até 1280 × 720')
        self.ws.invoke('image_preview', {})
        self.task_done('image_preview')
        self.assertEqual(self.ws.options['imageInfo']['source']['width'], 2000)
        self.assertEqual(
            self.ws.options['imageInfo']['output'],
            {'width': 1280, 'height': 640, 'format': 'JPEG'},
        )
        self.ws.setOption('imageUrl', 'https://example.com/next.png')
        self.assertEqual(self.ws.options['imageInfo'], {})

    def test_library_empty_states_change_with_results_and_page(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            ws.selectPage('catalog')
            self.settle()
            empty = window.findChild(QObject, 'libraryEmptyState')
            self.assertTrue(empty.property('visible'))
            self.assertEqual(empty.property('heading'), 'Encontre sua próxima música')
            ws.searched({'tracks': []})
            self.settle()
            self.assertEqual(empty.property('heading'), 'Nenhuma música encontrada')
            ws.searched(
                {
                    'tracks': [
                        {'title': 'Song', 'source_url': 'https://example.com/song'}
                    ]
                }
            )
            self.settle()
            self.assertFalse(empty.property('visible'))
            ws.selectPage('history')
            self.settle()
            empty = window.findChild(QObject, 'libraryEmptyState')
            self.assertTrue(empty.property('visible'))
            self.assertEqual(empty.property('heading'), 'Seu histórico está vazio')
            ws.setOption('historyQuery', 'missing')
            self.settle()
            self.assertEqual(empty.property('heading'), 'Nenhum arquivo encontrado')
        finally:
            close_application(engine, bridge)

    def test_effects_read_embedded_artwork_and_clear_it_for_next_file(self):
        import io
        from PIL import Image
        from mutagen.wave import WAVE
        from mutagen.id3 import TIT2, TPE1, TALB, APIC

        source = self.tone('tagged.wav')
        cover = io.BytesIO()
        Image.new('RGB', (80, 80), 'red').save(cover, format='PNG')
        audio = WAVE(source)
        audio.add_tags()
        audio.tags.add(TIT2(encoding=3, text=['Song title']))
        audio.tags.add(TPE1(encoding=3, text=['Artist']))
        audio.tags.add(TALB(encoding=3, text=['Album']))
        audio.tags.add(
            APIC(
                encoding=3,
                mime='image/png',
                type=3,
                desc='Front',
                data=cover.getvalue(),
            )
        )
        audio.save()
        original = source.read_bytes()
        self.ws.accept_files('effects', [str(source)])
        self.wait_for(
            lambda: self.bridge.state['ready'] and not self.bridge.state['busy'], 20000
        )
        self.assertEqual(self.bridge.state['title'], 'Song title')
        self.assertEqual(self.bridge.state['artist'], 'Artist')
        self.assertEqual(self.bridge.state['album'], 'Album')
        self.assertTrue(self.bridge.state['cover'].startswith('data:image/png;base64,'))
        self.assertGreater(self.bridge.sourceDuration, 0)
        self.assertEqual(self.ws.currentPage, 'jukebox')
        self.assertEqual(source.read_bytes(), original)
        plain = self.tone('plain.wav')
        self.ws.accept_files('effects', [str(plain)])
        self.wait_for(
            lambda: not self.bridge.state['busy']
            and Path((self.bridge.model or {}).get('source', '')).resolve()
            == plain.resolve(),
            20000,
        )
        self.assertEqual(self.bridge.state['title'], 'plain')
        self.assertEqual(self.bridge.state['cover'], '')

    def test_silence_detection_and_conversion_trim_only_edges(self):
        import math, wave
        from array import array
        from silence import detect, cached
        from video_converter import convert_video, probe_video

        if not TOOLS.is_dir():
            self.skipTest('FFmpeg required')
        source = self.root / 'padded.wav'
        rate = 44100
        samples = array('h')
        for length, tone in [
            (1, False),
            (1, True),
            (0.5, False),
            (1, True),
            (1, False),
        ]:
            samples.extend(
                round(math.sin(i * 2 * math.pi * 440 / rate) * 12000) if tone else 0
                for i in range(round(rate * length))
            )
        with wave.open(str(source), 'wb') as out:
            out.setparams((1, 2, rate, 0, 'NONE', ''))
            out.writeframes(samples.tobytes())
        original = source.read_bytes()
        result = detect(source, str(TOOLS))
        self.assertAlmostEqual(result['leading'], 1, places=2)
        self.assertAlmostEqual(result['trailing'], 1, places=2)
        self.assertEqual(len(result['intervals']), 3)
        target = self.root / 'trimmed.mp3'
        with patch(
            'silence.detect',
            side_effect=AssertionError('Cached analysis should be reused'),
        ):
            convert_video(
                {
                    'source': str(source),
                    'output': str(target),
                    'video_format': 'MP3',
                    'ffmpeg': str(TOOLS),
                    'trim_silence': True,
                    'silence_results': [result],
                }
            )
        self.assertAlmostEqual(
            probe_video(target, str(TOOLS), audio_only=True)['duration'],
            2.5,
            delta=0.15,
        )
        self.assertEqual(source.read_bytes(), original)
        source.write_bytes(original + b'0')
        self.assertIsNone(cached(source, [result]))

    def test_queue_undo_restores_clear_and_order(self):
        self.ws.enqueue(['https://example.com/one.mp3', 'https://example.com/two.mp3'])
        ids = [job['id'] for job in self.ws.jobs]
        self.ws.jobs[0]['checked'] = True
        self.ws.queue_action('up')
        self.assertFalse(self.ws.undo_history.entries)
        self.ws.jobs[0]['checked'] = False
        self.ws.jobs[1]['checked'] = True
        self.ws.queue_action('up')
        self.assertNotEqual([job['id'] for job in self.ws.jobs], ids)
        self.ws.invoke('undo_queue', {})
        self.assertEqual([job['id'] for job in self.ws.jobs], ids)
        self.ws.queue_action('clear')
        self.assertFalse(self.ws.jobs)
        self.ws.invoke('undo_queue', {})
        self.assertEqual([job['id'] for job in self.ws.jobs], ids)

    def test_search_queues_remote_playback_and_requests_early_preparation(self):
        record = {
            'title': 'Remote song',
            'artists': ['Artist'],
            'album': 'Album',
            'source_url': 'https://www.deezer.com/track/1',
            'cover_url': 'https://example.com/cover.png',
            'duration_ms': 180000,
        }
        self.ws.searched({'tracks': [record]})
        with patch.object(self.bridge, 'prepare_next_queued') as prepare:
            self.ws.invoke('jukebox_add', {'index': 0})
            prepare.assert_called_once()
        entry = self.bridge.queuedTracks[0]
        self.assertEqual(entry['kind'], 'catalog')
        self.assertEqual(entry['artist'], 'Artist')
        self.assertEqual(entry['album'], 'Album')
        self.assertEqual(entry['cover'], record['cover_url'])
        self.assertEqual(entry['duration'], 180)
        self.assertEqual(self.ws.jobs, [])
        self.ws.invoke('catalog_add', {'index': 0})
        row = self.ws.queueModel.rows[0]
        self.assertEqual(row['track_title'], 'Remote song')
        self.assertEqual(row['track_artist'], 'Artist')
        self.assertEqual(row['track_album'], 'Album')
        self.assertEqual(row['track_cover'], record['cover_url'])

    def test_download_format_uses_saved_defaults_and_keeps_the_selected_track(self):
        self.ws.settings.update(
            playlist_mode='Áudio · M4A (AAC)',
            playlist_m4a_quality='192 kbps',
            simple_download_ui=True,
        )
        record = {
            'title': 'Selected song',
            'artists': ['Artist'],
            'source_url': 'https://www.deezer.com/track/1',
        }
        self.ws.searched({'tracks': [record]})
        self.ws.invoke('catalog_download', {'index': 0})
        self.assertEqual(self.ws.jobs, [])
        choice = self.ws.choice
        self.assertEqual(choice['mode'], 'm4a')
        self.assertEqual(choice['savedQualities']['m4a'], '192 kbps')
        self.ws.models['catalog'].replace([])
        self.ws.replyChoice(
            choice['identity'], {'mode': 'm4a', 'quality': '128 kbps', 'start': False}
        )
        self.assertEqual(len(self.ws.jobs), 1)
        job = self.ws.jobs[0]
        self.assertEqual(
            (job['mode'], job['audio_quality'], job['url']),
            ('m4a', '128 kbps', record['source_url']),
        )
        self.assertEqual(job['catalog_record']['title'], 'Selected song')
        self.assertEqual(self.ws.settings['playlist_m4a_quality'], '192 kbps')

    def test_download_format_cancel_validation_and_start_only_after_confirmation(self):
        record = {
            'title': 'Song',
            'artists': [],
            'source_url': 'https://www.deezer.com/track/1',
        }
        for reply in (
            {'cancel': True},
            {'mode': 'video', 'start': True},
            {'mode': 'm4a', 'quality': '320 kbps', 'start': True},
        ):
            self.ws.choose_download_format(record)
            self.ws.replyChoice(self.ws.choice['identity'], reply)
            self.assertEqual(self.ws.jobs, [])
        self.ws.invoke('catalog_download', {'index': -1})
        self.assertEqual(self.ws.choice, {})
        for mode, quality in (('mp3', '96 kbps'), ('flac', ''), ('original', '')):
            self.ws.choose_download_format(record)
            with patch.object(self.ws, 'start_queue') as start:
                self.ws.replyChoice(
                    self.ws.choice['identity'],
                    {'mode': mode, 'quality': quality, 'start': True},
                )
                start.assert_called_once_with({self.ws.jobs[-1]['id']})
            self.assertEqual(self.ws.jobs[-1]['mode'], mode)

    def test_catalog_download_now_starts_an_existing_queued_track(self):
        self.ws.settings['detect_duplicates'] = True
        record = {
            'title': 'Song',
            'artists': ['Artist'],
            'source_url': 'https://www.deezer.com/track/1',
        }
        self.ws.searched({'tracks': [record]})
        reply = {'mode': 'mp3', 'quality': '128 kbps'}
        self.ws.invoke('catalog_download', {'index': 0})
        self.ws.replyChoice(self.ws.choice['identity'], dict(reply, start=False))
        job = self.ws.jobs[0]
        self.ws.invoke('catalog_download', {'index': 0})
        with patch.object(self.ws, 'start_queue') as start:
            self.ws.replyChoice(self.ws.choice['identity'], dict(reply, start=True))
            start.assert_called_once_with({job['id']})
        self.assertEqual(self.ws.jobs, [job])

    def test_search_card_clicks_preview_catalog_audio_and_open_downloads(self):
        from PySide6.QtCore import QObject, QPoint, QPointF, Qt
        from PySide6.QtTest import QTest
        from qt_desktop_ui import create_application, close_application

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            window.resize(1000, 740)
            window.requestActivate()
            ws.setSetting('catalog_card_size', 'Grande')
            url = 'https://open.spotify.com/track/' + 'A' * 22
            ws.searched({'tracks': [dict(title='Song', artists=['Artist'], source_url=url)]})
            self.settle()
            view = window.findChild(QObject, 'libraryScrollList')
            card = next(item for item in view.property('contentItem').childItems()
                        if item.objectName() == 'libraryTrackCard')

            def button(name):
                return next(item for item in card.findChildren(QObject, name) if item.isVisible())

            def click(item):
                point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
                QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier,
                                 QPoint(round(point.x()), round(point.y())))
                self.settle()

            stream = dict(url='https://example.com/audio', headers={'User-Agent': 'Preview test'})
            with (
                patch('online_audio.resolve', return_value={'_stream': stream}) as resolve,
                patch.object(ws.player, 'play') as play,
            ):
                click(button('catalogPreviewButton'))
                self.wait_for(lambda: play.called)
                self.assertEqual(resolve.call_args.args[1]['source_url'], url)
                self.assertEqual(play.call_args.args[0], stream['url'])
                self.assertEqual(play.call_args.kwargs['http_headers'], stream['headers'])

            click(button('catalogDownloadButton'))
            popup = window.findChild(QObject, 'downloadFormatPopup')
            self.assertTrue(popup.property('visible'))
            with patch.object(ws, 'start_queue') as start:
                click(popup.findChild(QObject, 'confirmTrackDownload'))
                start.assert_called_once_with({ws.jobs[0]['id']})
            self.assertEqual(ws.currentPage, 'queue')
            self.assertEqual(ws.queueModel.count, 1)
        finally:
            close_application(engine, bridge)

    def test_download_sections_separate_completed_and_preserve_search(self):
        from PySide6.QtCore import QObject, QMetaObject
        from qt_desktop_ui import create_application, close_application

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            pending, finished, failed = ws.enqueue(
                ['https://example.com/' + name + '.mp3'
                 for name in ('demo-pending', 'demo-finished', 'other-failed')]
            )
            finished['state'] = 'Concluído'
            failed['state'] = 'Falhou'
            ws.selectPage('queue')
            ws.setOption('queueQuery', 'demo')
            ws.setOption('queueState', 'Na fila')
            ws.toggle_row('queue', 0, True)
            self.settle()
            current = window.findChild(QObject, 'currentDownloadsTab')
            completed = window.findChild(QObject, 'completedDownloadsTab')
            self.assertTrue(current.property('primary'))
            self.assertEqual([row['id'] for row in ws.queueModel.rows], [pending['id']])

            QMetaObject.invokeMethod(completed, 'clicked')
            self.assertTrue(completed.property('primary'))
            self.assertEqual(ws.options['queueState'], 'Todos')
            self.assertEqual(ws.options['queueQuery'], 'demo')
            self.assertFalse(pending['checked'])
            self.assertEqual([row['id'] for row in ws.queueModel.rows], [finished['id']])

            QMetaObject.invokeMethod(current, 'clicked')
            ws.setOption('queueQuery', '')
            self.assertEqual(
                [row['id'] for row in ws.queueModel.rows], [pending['id'], failed['id']]
            )
            ws.toggle_row('queue', 0, True)
            pending['state'] = 'Concluído'
            ws.refresh_queue()
            self.assertFalse(pending['checked'])
            self.assertEqual([row['id'] for row in ws.queueModel.rows], [failed['id']])
        finally:
            close_application(engine, bridge)

    def test_downloads_show_and_use_format_and_quality_with_simple_controls(self):
        from PySide6.QtCore import QObject, QMetaObject, Q_ARG
        from qt_desktop_ui import create_application, close_application

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            ws.setSetting('simple_download_ui', True)
            ws.selectPage('queue')
            self.settle()
            output = window.findChild(QObject, 'downloadQueueOutput')
            self.assertTrue(output.property('visible'))
            for key, count, index in (('mode', 8, 4), ('m4a_quality', 4, 2)):
                field = output.findChild(QObject, 'settingField_' + key)
                self.assertTrue(field.property('visible'))
                box = next(
                    child for child in field.findChildren(QObject)
                    if child.property('count') == count
                )
                QMetaObject.invokeMethod(box, 'activated', Q_ARG(int, index))
                self.settle()
            pending, completed = ws.enqueue(
                ['https://www.deezer.com/track/21', 'https://www.deezer.com/track/22'],
                overrides={'mode': 'mp3', 'audio_quality': '320 kbps', 'simple_download_ui': False,
                           'catalog_record': {'title': 'Queued song'}},
            )
            completed['state'] = 'Concluído'
            with patch.object(ws, 'start_queue') as start:
                QMetaObject.invokeMethod(
                    output.findChild(QObject, 'startPendingDownloadsButton'), 'clicked'
                )
                start.assert_called_once_with()
            self.assertEqual((pending['mode'], pending['audio_quality']), ('m4a', '128 kbps'))
            self.assertEqual((completed['mode'], completed['audio_quality']), ('mp3', '320 kbps'))
            self.assertEqual(ws.library.load_queue()[0]['audio_quality'], '128 kbps')
            ws.selectPage('downloads')
            self.settle()
            ws.setOption('links', 'https://example.com/audio')
            QMetaObject.invokeMethod(window.findChild(QObject, 'addLinksButton'), 'clicked')
            job = ws.jobs[-1]
            self.assertEqual((job['mode'], job['audio_quality']), ('m4a', '128 kbps'))
        finally:
            close_application(engine, bridge)

    def test_download_format_qml_selection_queue_and_cancel(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject, Q_ARG, qInstallMessageHandler

        warnings = []
        old = qInstallMessageHandler(lambda kind, context, msg: warnings.append(msg))
        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            ws.settings.update(
                playlist_mode='Áudio · M4A (AAC)', playlist_m4a_quality='192 kbps'
            )
            ws.searched(
                {
                    'tracks': [
                        {
                            'title': 'Song',
                            'artists': ['Artist'],
                            'album': 'Album',
                            'source_url': 'https://www.deezer.com/track/1',
                        }
                    ]
                }
            )
            ws.invoke('catalog_download', {'index': 0})
            self.settle()
            popup = window.findChild(QObject, 'downloadFormatPopup')
            self.assertTrue(popup.property('visible'))
            self.assertIsNone(window.findChild(QObject, 'decisionPopup'))
            self.assertLessEqual(popup.property('height'), window.height() - 48)
            formatbox = popup.findChild(QObject, 'downloadFormatChoice')
            qualitybox = popup.findChild(QObject, 'downloadQualityChoice')
            self.assertEqual(formatbox.property('currentIndex'), 1)
            self.assertEqual(qualitybox.property('currentText'), '192 kbps')
            formatbox.setProperty('currentIndex', 0)
            QMetaObject.invokeMethod(formatbox, 'activated', Q_ARG(int, 0))
            self.settle()
            qualitybox.setProperty('currentIndex', 3)
            QMetaObject.invokeMethod(qualitybox, 'activated', Q_ARG(int, 3))
            QMetaObject.invokeMethod(
                popup.findChild(QObject, 'queueTrackDownload'), 'clicked'
            )
            self.settle()
            self.assertFalse(popup.property('visible'))
            self.assertEqual(len(ws.jobs), 1)
            self.assertEqual(
                (ws.jobs[0]['mode'], ws.jobs[0]['audio_quality']), ('mp3', '128 kbps')
            )
            ws.invoke('catalog_download', {'index': 0})
            self.settle()
            QMetaObject.invokeMethod(
                popup.findChild(QObject, 'cancelTrackDownload'), 'clicked'
            )
            self.settle()
            self.assertEqual(len(ws.jobs), 1)
            self.assertFalse(popup.property('visible'))
            for track in (2, 3):
                ws.searched({'tracks': [dict(
                    title=f'Song {track}', artists=['Artist'],
                    source_url=f'https://www.deezer.com/track/{track}',
                )]})
                ws.invoke('catalog_download', {'index': 0})
                self.settle()
                self.assertTrue(popup.property('visible'))
                self.assertEqual(qualitybox.property('currentText'), '192 kbps')
                with patch.object(ws, 'start_queue') as start:
                    QMetaObject.invokeMethod(
                        popup.findChild(QObject, 'confirmTrackDownload'), 'clicked'
                    )
                    self.assertEqual(len(ws.jobs), track)
                    start.assert_called_once_with({ws.jobs[-1]['id']})
                self.assertEqual(ws.jobs[-1]['audio_quality'], '192 kbps')
                self.assertTrue(ws.jobs[-1]['url'].endswith(f'/{track}'))
        finally:
            close_application(engine, bridge)
            qInstallMessageHandler(old)
        self.assertEqual(warnings, [])

    def test_queue_destination_menu_routes_playback_and_download_separately(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QUrl, QMetaObject
        from PySide6.QtQml import QQmlComponent

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        try:
            ws.searched(
                {
                    'tracks': [
                        {
                            'title': 'Song',
                            'artists': ['Artist'],
                            'source_url': 'https://www.deezer.com/track/1',
                        }
                    ]
                }
            )
            component = QQmlComponent(
                engine, QUrl.fromLocalFile(str(ROOT / 'qml/QueueDestinationMenu.qml'))
            )
            menu = component.create()
            self.assertIsNotNone(menu, component.errors())
            menu.setProperty('recordIndex', 0)
            playback = menu.findChild(QObject, 'playbackDestination')
            QMetaObject.invokeMethod(playback, 'triggered')
            self.assertEqual(len(bridge.queuedTracks), 1)
            self.assertEqual(ws.jobs, [])
            download = menu.findChild(QObject, 'downloadDestination')
            QMetaObject.invokeMethod(download, 'triggered')
            self.assertEqual(len(ws.jobs), 1)
            self.assertEqual(len(bridge.queuedTracks), 1)
            menu.deleteLater()
        finally:
            close_application(engine, bridge)

    def test_metadata_artwork_is_next_to_controls_and_full_artist_is_visible(self):
        import io, base64
        from PIL import Image
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QPointF

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            cover = io.BytesIO()
            Image.new('RGB', (100, 100), 'blue').save(cover, format='PNG')
            window.resize(1360, 900)
            ws.selectPage('metadata')
            ws.audio_loaded(
                {
                    'record': {
                        'title': 'Song',
                        'artists': ['Stardust', 'Other Artist'],
                        'album': 'Album',
                    },
                    'cover': base64.b64encode(cover.getvalue()).decode(),
                }
            )
            self.settle()

            def find(item, name):
                if item.objectName() == name:
                    return item
                return next(
                    (
                        result
                        for child in item.childItems()
                        if (result := find(child, name)) is not None
                    ),
                    None,
                )

            self.assertEqual(
                find(window.contentItem(), 'metadataField_artists').property('text'),
                'Stardust, Other Artist',
            )
            art = window.findChild(QObject, 'metadataArtwork')
            self.assertTrue(art.property('visible'))
            self.assertGreater(
                art.mapToScene(QPointF(0, 0)).x(),
                find(window.contentItem(), 'metadataField_title')
                .mapToScene(QPointF(0, 0))
                .x()
                + 400,
            )
            self.assertLess(art.mapToScene(QPointF(0, 0)).x(), 900)
        finally:
            close_application(engine, bridge)

    def test_queue_metadata_update_keeps_the_model_and_selection(self):
        self.ws.enqueue(['https://example.com/one.mp3'])
        job = self.ws.jobs[0]
        self.ws.toggle_row('queue', 0, True)
        with patch.object(
            self.ws.models['queue'], 'replace', wraps=self.ws.models['queue'].replace
        ) as reset:
            self.ws.on_event(
                job['id'],
                {
                    'type': 'queue_title',
                    'title': 'Artist - Song',
                    'queue_info': {
                        'title': 'Song',
                        'artists': ['Artist'],
                        'album': 'Album',
                        'cover_url': 'https://example.com/cover.png',
                        'duration_ms': 180000,
                    },
                },
            )
            reset.assert_not_called()
        row = self.ws.queueModel.rows[0]
        self.assertTrue(row['checked'])
        self.assertEqual(row['track_artist'], 'Artist')
        self.assertEqual(row['track_duration'], 180)

    def test_close_exits_qt_without_second_click(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QTimer

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(ws.requestClose)
        timer.start(100)
        watchdog = QTimer()
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(lambda: app.exit(99))
        watchdog.start(4000)
        try:
            self.assertEqual(app.exec(), 0)
        finally:
            timer.stop()
            watchdog.stop()
            close_application(engine, bridge)

    def test_comparison_rejects_same_record_and_displays_differences(self):
        self.ws.searched(
            {
                'tracks': [
                    {
                        'title': 'Song',
                        'artists': ['Artist'],
                        'album': 'One',
                        'source_url': 'https://www.deezer.com/track/1',
                    },
                    {
                        'title': 'Song live',
                        'artists': ['Artist'],
                        'album': 'Two',
                        'source_url': 'https://www.deezer.com/track/2',
                    },
                ]
            }
        )
        self.assertIn('já foi selecionada', self.ws.compareText(0, 0))
        text = self.ws.compareText(0, 1)
        self.assertIn('Song live', text)
        self.assertIn('Two', text)

    def test_cover_crop_is_square_and_does_not_change_original(self):
        from PIL import Image

        source = self.root / 'cover.png'
        Image.new('RGB', (700, 400), 'green').save(source)
        original = source.read_bytes()
        self.ws.accept_files('cover_path', [str(source)])
        self.ws.invoke('apply_cover_crop', {'zoom': 2, 'x': 0.1, 'y': -0.1})
        self.task_done('cover_crop')
        target = Path(self.ws.options['cover_path'])
        self.assertNotEqual(target, source)
        with Image.open(target) as image:
            self.assertEqual(image.size, (1000, 1000))
        self.assertEqual(source.read_bytes(), original)

    def test_worker_cancel_stops_blocked_process(self):
        fixture = self.root / 'blocked.py'
        fixture.write_text(
            'import sys,json,time\njson.loads(sys.stdin.readline())\nprint(json.dumps({"type":"stage","message":"ready"}),flush=True)\ntime.sleep(60)\n',
            encoding='utf-8',
        )
        job = self.ws.enqueue(['https://example.com/cancel.mp3'])[0]
        identity = job['id']
        cancel = threading.Event()
        self.ws.active[identity] = {'cancel': cancel, 'process': None}
        job['state'] = 'Em andamento'
        self.ws.launch_thread(
            lambda: self.ws.process_worker(identity, {}, cancel, str(fixture))
        )
        self.wait_for(lambda: self.ws.active[identity]['process'] is not None)
        process = self.ws.active[identity]['process']
        self.ws.stop_job(identity)
        self.wait_for(lambda: not self.ws.active)
        self.assertIsNotNone(process.poll())
        self.assertEqual(job['state'], 'Cancelado')

    def test_effects_export_real_worker(self):
        if not TOOLS.is_dir():
            self.skipTest('FFmpeg required')
        source = self.tone()
        target = self.root / 'effects.mp3'
        self.ws.accept_files('effects', [str(source)])
        self.wait_for(
            lambda: self.bridge.state['ready'] and not self.bridge.state['busy'], 20000
        )
        self.assertGreater(self.bridge.sourceDuration, 0)
        self.assertEqual(self.ws.currentPage, 'jukebox')
        with patch(
            'PySide6.QtWidgets.QFileDialog.getSaveFileName',
            return_value=(str(target), ''),
        ):
            self.ws.export_effects()
        self.wait_for(lambda: not self.ws.active, 20000)
        self.assertTrue(target.is_file(), self.ws.logs)
        from mutagen.mp3 import MP3

        self.assertAlmostEqual(
            MP3(target).info.length, self.bridge.sourceDuration, delta=0.3
        )
        self.assertTrue(self.ws.library.history())

    def test_settings_import_export_keeps_secrets_out(self):
        path = self.root / 'settings.json'
        self.ws.settings['spotify_client_secret'] = 'private-secret'
        self.ws.settings['social_cookies'] = 'private-cookies.txt'
        with patch(
            'PySide6.QtWidgets.QFileDialog.getSaveFileName',
            return_value=(str(path), ''),
        ):
            self.ws.settings_file_action('export_settings')
        raw = path.read_text(encoding='utf-8')
        self.assertNotIn('private-secret', raw)
        self.assertNotIn('private-cookies', raw)
        self.ws.setSetting('theme_accent', 'Azul')
        with patch(
            'PySide6.QtWidgets.QFileDialog.getOpenFileName',
            return_value=(str(path), ''),
        ):
            self.ws.settings_file_action('import_settings')
        self.assertNotEqual(self.ws.settings['theme_accent'], 'Azul')

    def test_schedule_does_not_override_manual_stop(self):
        self.ws.settings.update(
            schedule_enabled=True, schedule_start='00:00', schedule_stop='23:59'
        )
        self.ws.enqueue(['https://example.com/queued.mp3'])
        self.ws.stop_queue()
        with patch.object(self.ws, 'fill_queue') as fill:
            self.ws.tick()
            fill.assert_not_called()

    def test_power_countdown_can_be_cancelled_without_system_command(self):
        with patch('qt_workspace_ui.subprocess.run') as command:
            self.ws.shutdown_countdown()
            self.assertTrue(self.ws.shutdown_timer.isActive())
            self.ws.replyChoice(self.ws.choice['identity'], {'cancel': True})
            self.assertFalse(self.ws.shutdown_timer.isActive())
            command.assert_not_called()

    def test_qml_buttons_add_links_and_convert_real_file(self):
        if not TOOLS.is_dir():
            self.skipTest('FFmpeg required')
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject, QMetaObject

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]
        try:
            ws.selectPage('downloads')
            self.settle()
            ws.setOption('links', 'https://example.com/test.mp3')
            button = window.findChild(QObject, 'addLinksButton')
            self.assertIsNotNone(button)
            self.assertTrue(button.property('enabled'))
            QMetaObject.invokeMethod(button, 'clicked')
            self.assertEqual(len(ws.jobs), 1)
            self.assertFalse(ws.running)
            ws.selectPage('converter')
            self.settle()
            source = self.tone()
            target = self.root / 'qml-converted.mp3'
            ws.accept_files('converter', [str(source)])
            self.settle()
            button = window.findChild(QObject, 'convertButton')
            self.assertIsNotNone(button)
            self.assertTrue(button.property('enabled'))
            with patch(
                'PySide6.QtWidgets.QFileDialog.getSaveFileName',
                return_value=(str(target), ''),
            ):
                QMetaObject.invokeMethod(button, 'clicked')
            self.wait_for(lambda: 'convert' not in ws.tasks, 20000)
            self.assertTrue(target.is_file(), ws.status)
        finally:
            close_application(engine, bridge)

    def test_worker_prepares_connected_account_metadata_before_serializing(self):
        fixture = self.root / 'engine.py'
        fixture.write_text(
            'import sys,json\nconfig=json.loads(sys.stdin.readline())\nassert config["catalog_record"]["title"]=="Prepared"\nprint(json.dumps({"type":"done"}),flush=True)\n',
            encoding='utf-8',
        )
        job = self.ws.enqueue(['https://example.com/account.mp3'])[0]
        identity = job['id']
        cancel = threading.Event()
        self.ws.active[identity] = {'cancel': cancel, 'process': None}
        job['state'] = 'Em andamento'
        with patch(
            'spotify_metadata.prepare_spotify_config',
            return_value={'catalog_record': {'title': 'Prepared'}},
        ) as prepare:
            self.ws.launch_thread(
                lambda: self.ws.process_worker(identity, {}, cancel, str(fixture))
            )
            self.wait_for(lambda: not self.ws.active)
            prepare.assert_called_once_with({}, self.ws.account)
        self.assertEqual(job['state'], 'Concluído')

    def test_native_file_picker_translates_labels_without_changing_extensions(self):
        from i18n import set_language

        try:
            for language, images, all_files in (
                ('en', 'Images', 'All files'),
                ('es', 'Imágenes', 'Todos los archivos'),
            ):
                set_language(language)
                with patch(
                    'PySide6.QtWidgets.QFileDialog.getOpenFileName',
                    return_value=('', ''),
                ) as picker:
                    self.ws.pick('image')
                    file_filter = picker.call_args.args[3]
                    self.assertTrue(file_filter.startswith(images))
                    self.assertIn('*.png *.jpg *.jpeg *.webp *.gif *.svg', file_filter)
                    self.ws.pick('unrecognized')
                    self.assertEqual(picker.call_args.args[3], all_files + ' (*)')
                with patch(
                    'PySide6.QtWidgets.QFileDialog.getOpenFileNames',
                    return_value=([], ''),
                ) as picker:
                    self.ws.pick('converter')
                    self.assertIn(all_files, picker.call_args.args[3])
                    self.assertIn('*.mp3', picker.call_args.args[3])
        finally:
            set_language('pt-BR')

    def test_startup_opens_first_visible_tab_in_custom_category_order(self):
        from qt_jukebox_ui import JukeboxBridge
        from qt_workspace_ui import DesktopWorkspace

        defaults = dict(self.ws.defaults)
        collection_first = ['playlists'] + [
            key for key in defaults['tab_order'] if key != 'playlists'
        ]
        converter_first = ['converter'] + [
            key for key in defaults['tab_order'] if key != 'converter'
        ]
        for changes, expected in (
            ({}, 'jukebox'),
            ({'hidden_tabs': ['effects']}, 'catalog'),
            ({'tab_order': collection_first}, 'playlists'),
            (
                {'tab_group_order': ['tools', 'library'], 'tab_order': converter_first},
                'converter',
            ),
            (
                {
                    'tab_group_order': ['tools', 'library'],
                    'tab_order': converter_first,
                    'hidden_tabs': ['converter'],
                },
                'images',
            ),
        ):
            self.store.save(
                dict(defaults, **changes, check_updates=False, clipboard_links=False)
            )
            bridge = JukeboxBridge(self.store)
            workspace = DesktopWorkspace(bridge)
            try:
                self.assertEqual(workspace.currentPage, expected)
            finally:
                workspace.shutdown()
                bridge.shutdown()


if __name__ == '__main__':
    unittest.main()
