"""Controller/UI coverage for collection controls and player input isolation."""

import os, unittest
from unittest.mock import Mock, patch
import test_qt_workspace as fixture


@unittest.skipUnless(os.environ.get('ONDA_QT_TESTS'), 'Optional Qt desktop tests')
class CollectionInputTests(unittest.TestCase):
    setUpClass = classmethod(fixture.NativeDesktopTests.setUpClass.__func__)
    setUp = fixture.NativeDesktopTests.setUp
    tearDown = fixture.NativeDesktopTests.tearDown
    settle = fixture.NativeDesktopTests.settle

    def test_spotify_album_queue_preserves_provider_track_ids(self):
        from metadata import base_record
        from spotify_search import cached_record

        tracks = []
        for prefix in ('A', 'B'):
            identity = prefix * 22
            url = 'https://open.spotify.com/track/' + identity
            record = base_record('Spotify', identity, url, 'Spotify Web API')
            tracks.append(dict(record, title=prefix, artists=['Artist'], album='Edition'))
        self.ws.collection_loaded(dict(title='Edition', kind='album', tracks=tracks))

        rows = self.ws.models['playlists'].rows
        self.assertEqual([row['id'] for row in rows], ['0', '1'])
        jobs = self.ws.enqueue_tracks(rows)
        self.assertEqual(len(jobs), 2)
        for job, track in zip(jobs, tracks):
            record = cached_record(job['catalog_record'], job['url'])
            self.assertEqual(record['id'], track['id'])
            self.assertEqual(record['album'], 'Edition')

    def test_album_and_release_date_share_a_line_without_empty_separators(self):
        self.assertEqual(
            self.ws.albumReleaseText(
                {'album': 'Discovery', 'release_date': '2001-03-12'}
            ),
            'Discovery · 12/03/2001',
        )
        self.assertEqual(self.ws.albumReleaseText({'release_date': '2001'}), '2001')
        self.assertEqual(self.ws.albumReleaseText({'album': 'Discovery'}), 'Discovery')
        self.assertEqual(self.ws.albumReleaseText({}), '')

    def test_collection_date_supports_digits_and_calendar(self):
        from PySide6.QtCore import QObject, QMetaObject
        from PySide6.QtTest import QTest
        from qt_desktop_ui import create_application, close_application

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        window = engine.rootObjects()[0]

        def find(item, name):
            if item.objectName() == name:
                return item
            return next(
                (found for child in item.childItems() if (found := find(child, name))),
                None,
            )

        try:
            ws.selectPage('playlists')
            self.settle()
            filters = find(window.contentItem(), 'collectionTrackFilters')
            toggle = find(window.contentItem(), 'collectionFiltersToggle')
            self.assertFalse(filters.isVisible())
            self.assertTrue(QMetaObject.invokeMethod(toggle, 'click'))
            self.settle()
            self.assertTrue(filters.isVisible())
            field = find(window.contentItem(), 'collectionDateFilter')
            field.setProperty('text', '29022024')
            QMetaObject.invokeMethod(field, 'textEdited')
            QTest.qWait(200)
            self.assertEqual(ws.collectionFilterModel.filters['date'], '2024-02-29')
            field.setProperty('text', '29022023')
            QMetaObject.invokeMethod(field, 'textEdited')
            QTest.qWait(200)
            self.assertEqual(ws.collectionFilterModel.filters['date'], '2024-02-29')

            button = find(field, 'collectionDateFilterCalendarButton')
            self.assertTrue(QMetaObject.invokeMethod(button, 'clicked'))
            self.settle()
            popup = field.findChild(QObject, 'collectionDateFilterCalendar')
            self.assertTrue(popup.property('visible'))
            calendar = popup.property('contentItem')
            weekday = find(calendar, 'collectionCalendarWeekday_0')
            month = find(calendar, 'collectionDateFilterCalendarMonth')
            for language, short_name, thursday_column, month_name, typed_date in (
                ('en', 'Sun', 4, 'February', '02292024'),
                ('es', 'lun', 3, 'febrero', '29022024'),
                ('pt-BR', 'dom.', 4, 'fevereiro', '29022024'),
            ):
                ws.setSetting('language', language)
                self.settle()
                self.assertEqual(weekday.property('text'), short_name)
                self.assertEqual(month.property('displayText'), month_name)
                self.assertEqual(field.property('text'), typed_date)
                first = find(calendar, 'collectionCalendarDay_1')
                thursday = find(calendar, f'collectionCalendarWeekday_{thursday_column}')
                self.assertAlmostEqual(
                    first.x() + first.width() / 2,
                    thursday.x() + thursday.width() / 2,
                    delta=1,
                )

            day = find(calendar, 'collectionCalendarDay_14')
            self.assertTrue(QMetaObject.invokeMethod(day, 'clicked'))
            QTest.qWait(200)
            self.assertEqual(field.property('text'), '14022024')
            self.assertEqual(ws.collectionFilterModel.filters['date'], '2024-02-14')
            for language, digits, iso in (
                ('pt-BR', '15/02/2024', '2024-02-15'),
                ('es', '16/02/2024', '2024-02-16'),
                ('en', '02/17/2024', '2024-02-17'),
                ('en', '02182024', '2024-02-18'),
            ):
                ws.setSetting('language', language)
                field.setProperty('text', digits)
                self.assertTrue(field.property('acceptableInput'))
                QMetaObject.invokeMethod(field, 'textEdited')
                QTest.qWait(200)
                self.assertEqual(ws.collectionFilterModel.filters['date'], iso)
                self.assertEqual(field.property('text'), digits)

            ws.setSetting('language', 'pt-BR')
            ws.options.update(
                spotifyPlaylistsVisible=True,
                spotifyPlaylists=[
                    {'id': 'a', 'title': 'A', 'created_at': '2024-02-14'},
                    {'id': 'b', 'title': 'B', 'created_at': '2024-02-15'},
                ],
            )
            ws.optionsChanged.emit()
            self.settle()
            spotify_date = find(window.contentItem(), 'spotifyCollectionDateFilter')
            spotify_list = find(window.contentItem(), 'spotifyAccountPlaylists')
            self.assertEqual(spotify_list.property('count'), 2)
            spotify_date.setProperty('text', '14022024')
            QMetaObject.invokeMethod(spotify_date, 'textEdited')
            self.settle()
            self.assertEqual(spotify_list.property('count'), 1)
        finally:
            close_application(engine, bridge)

    def test_effects_destination_adds_selected_catalog_track_without_opening_or_playing(
        self,
    ):
        record = {
            'title': 'Selected',
            'artists': ['Artist'],
            'source_url': 'https://example.com/selected',
        }
        self.ws.models['catalog'].replace([record])
        self.ws.options['effectsResults'] = [dict(record, title='Different search')]
        self.ws.setOption('effectsQueueOpen', False)
        self.ws.selectPage('catalog')
        with (
            patch.object(self.bridge, 'enqueueRecord') as enqueue,
            patch.object(self.bridge, 'playPause') as play,
        ):
            self.ws.dispatch('effects_add', {'index': 0})
            enqueue.assert_called_once_with(record)
            play.assert_not_called()
        self.assertFalse(self.ws.options['effectsQueueOpen'])
        self.assertEqual(self.ws.currentPage, 'catalog')

    def test_playlist_card_actions_use_playlist_record(self):
        catalog = {
            'title': 'Catalog',
            'source_url': 'https://example.com/catalog',
            'artists': [],
        }
        playlist = {
            'title': 'Playlist',
            'source_url': 'https://example.com/playlist',
            'artists': [],
        }
        self.ws.models['catalog'].replace([catalog])
        self.ws.models['playlists'].replace([playlist])
        with patch.object(self.ws, 'choose_download_format') as download:
            self.ws.dispatch('catalog_download', {'model': 'playlists', 'index': 0})
        self.assertEqual(
            download.call_args.args[0]['source_url'], playlist['source_url']
        )
        self.ws.selectPage('playlists')
        with patch.object(self.ws, 'enqueue') as enqueue:
            self.ws.dispatch('catalog_add', {'model': 'playlists', 'index': 0})
        self.assertEqual(enqueue.call_args.args[0], [playlist['source_url']])
        self.assertEqual(self.ws.currentPage, 'playlists')

    def test_sidebar_collection_keeps_current_page_and_drawer_state(self):
        rows = [
            {'title': 'A', 'source_url': 'https://example.com/a'},
            {'title': 'B', 'source_url': 'https://example.com/b'},
        ]
        self.ws.selectPage('catalog')
        self.ws.setOption('jukeboxQueueOpen', False)
        with (
            patch.object(self.ws, 'run_task') as task,
            patch.object(self.bridge, 'enqueueRecords', return_value=2) as enqueue,
        ):
            self.ws.dispatch(
                'playback_queue_search', {'effects': False, 'query': 'collection'}
            )
            task.call_args.args[2]({'is_collection': True, 'tracks': rows})
        enqueue.assert_called_once_with(rows)
        self.assertEqual(self.ws.currentPage, 'catalog')
        self.assertFalse(self.ws.options['jukeboxQueueOpen'])

    def test_effects_sidebar_add_keeps_actual_download_metadata_and_stays_closed(self):
        record = {'title': 'URL', 'source_url': 'https://example.com/a'}
        self.ws.setOption('effectsQueueResults', [record])
        self.ws.setOption('effectsQueueOpen', False)
        with (
            patch.object(self.bridge, 'prepare_next_queued'),
            patch.object(self.bridge, 'playPause') as play,
        ):
            self.ws.dispatch('playback_queue_add', {'effects': True, 'index': 0})
            entry = self.bridge.playlist[0]
            self.bridge.handle_event(
                0,
                'queue_prepared',
                dict(
                    id=entry['id'],
                    model=dict(
                        title='Actual song',
                        media_title='Actual song',
                        cache='cache',
                        duration=4,
                    ),
                ),
            )
            play.assert_not_called()
        self.assertEqual(entry['title'], 'Actual song')
        self.assertFalse(self.ws.options['effectsQueueOpen'])

    def test_metadata_callback_matches_url_after_rows_reorder(self):
        original = {
            'title': 'A',
            'artists': [],
            'source_url': 'https://www.deezer.com/track/1',
            'checked': True,
        }
        other = {
            'title': 'B',
            'artists': [],
            'source_url': 'https://www.deezer.com/track/2',
            'checked': False,
        }
        self.ws.models['playlists'].replace([original, other])
        self.ws.dispatch(
            'request_card_details',
            {'model': 'playlists', 'source': original['source_url'], 'index': 1},
        )
        self.assertIn(('playlists', original['source_url']), self.ws.card_requests)
        self.ws.dispatch(
            'request_card_details',
            {'model': 'playlists', 'source': other['source_url'], 'index': 1},
        )
        with patch.object(self.ws, 'run_task') as task:
            self.ws.flush_card_details()
            self.ws.models['playlists'].replace([other, original])
            task.call_args.args[2](
                [
                    {
                        'model': 'playlists',
                        'source': original['source_url'],
                        'record': dict(
                            original,
                            cover_url='cover',
                            release_date='1998-07-20',
                            _details_checked=True,
                        ),
                    },
                    {
                        'model': 'playlists',
                        'source': other['source_url'],
                        'record': dict(other, album='Segundo álbum'),
                    },
                ]
            )
        rows = self.ws.models['playlists'].rows
        self.assertNotIn('cover_url', rows[0])
        self.assertEqual(rows[0]['album'], 'Segundo álbum')
        self.assertEqual(rows[1]['cover_url'], 'cover')
        self.assertTrue(rows[1]['checked'])

    def test_qml_views_load_without_errors_and_collection_button_tracks_state(self):
        from qt_desktop_ui import create_application, close_application
        from PySide6.QtCore import QObject
        from PySide6.QtQuick import QQuickItem

        app, engine, bridge = create_application(complete=False)
        ws = engine.workspace
        warnings = []
        engine.warnings.connect(
            lambda rows: warnings.extend(row.toString() for row in rows)
        )

        def find(name):
            def walk(item):
                if item.objectName() == name:
                    return item
                for child in item.childItems():
                    result = walk(child)
                    if result is not None:
                        return result

            return walk(engine.rootObjects()[0].contentItem())

        try:
            ws.selectPage('playlists')
            self.settle()
            button = find('libraryLoadButton')
            self.assertIsNotNone(button)
            self.assertEqual(button.property('text'), 'Carregar')
            ws.setOption('playlistUrl', 'https://example.com/list')
            ws.collection_loaded(
                {
                    'title': 'Album',
                    '_collection_url': 'https://example.com/list',
                    'tracks': [],
                }
            )
            self.settle()
            self.assertEqual(button.property('text'), 'Atualizar')
            ws.tasks['collection'] = Mock()
            ws.statusChanged.emit()
            self.settle()
            self.assertEqual(button.property('text'), 'Cancelar')
            ws.tasks.clear()
            ws.statusChanged.emit()
            for page in (
                'effects',
                'jukebox',
                'converter',
                'images',
                'metadata',
                'catalog',
                'history',
                'downloads',
                'queue',
            ):
                ws.selectPage(page)
                self.settle()
            self.assertFalse(warnings, '\n'.join(warnings))
        finally:
            close_application(engine, bridge)

    def test_collection_bulk_actions_include_only_visible_selected_tracks(self):
        self.ws.collection_loaded(
            dict(
                title='Collection',
                kind='album',
                release_date='1990-05-25',
                tracks=[
                    dict(
                        title='Hidden',
                        artists=['Other'],
                        source_url='https://example.com/hidden',
                    ),
                    dict(
                        title='Visible',
                        artists=['Cindy'],
                        source_url='https://example.com/visible',
                    ),
                ],
            )
        )
        self.ws.collection_filter.setFilters('visible', 'cindy', '', '1990')
        with patch.object(self.ws, 'enqueue_tracks') as enqueue:
            self.ws.dispatch('playlist_add', {})
        self.assertEqual(
            [row['title'] for row in enqueue.call_args.args[0]], ['Visible']
        )
        self.assertTrue(self.ws.models['playlists'].rows[0]['checked'])
        self.ws.collection_loaded(dict(title='Next', tracks=[]))
        self.assertEqual(self.ws.collection_filter.filters['title'], '')
