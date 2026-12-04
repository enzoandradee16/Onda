"""Geometry regressions for desktop window resizing, without network/audio."""

import os
import unittest


@unittest.skipUnless(os.environ.get('ONDA_QT_TESTS'), 'Optional Qt desktop tests')
class ResponsiveLayoutTests(unittest.TestCase):
    def setUp(self):
        from test_qt_playback_queue import PlaybackQueueDrawerTests

        self.case = PlaybackQueueDrawerTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_playback_controls_remain_visible_and_separate(self):
        from PySide6.QtCore import QObject

        self.case.ws.selectPage('jukebox')
        for sidebar in (160, 220, 420):
            self.case.ws.setSetting('sidebar_width', sidebar)
            for width in (920, 1100, 1360):
                with self.subTest(sidebar=sidebar, width=width):
                    self.case.window.setWidth(width)
                    self.case.window.setHeight(680)
                    for _ in range(5):
                        self.case.settle()
                    bar = self.case.window.findChild(QObject, 'jukeboxPlaybackBar')
                    groups = [
                        self.case.window.findChild(QObject, name)
                        for name in (
                            'jukeboxPlaybackControlsTransport',
                            'unifiedPlaybackExtras',
                        )
                    ]
                    rectangles = []
                    for group in groups:
                        for item in group.childItems():
                            if (
                                not any(
                                    item.metaObject().indexOfProperty(key) >= 0
                                    for key in ('glyph', 'value', 'text')
                                )
                                or not item.isVisible()
                            ):
                                continue
                            point = item.mapToItem(bar, 0, 0)
                            w, h = item.width(), item.height()
                            self.assertGreater(w, 0)
                            self.assertGreaterEqual(point.x(), 0)
                            self.assertLessEqual(point.x() + w, bar.width() + 1)
                            self.assertLessEqual(point.y() + h, bar.height() - 32)
                            for x, y, r, b in rectangles:
                                self.assertFalse(
                                    point.x() < r - 1
                                    and point.x() + w > x + 1
                                    and point.y() < b - 1
                                    and point.y() + h > y + 1
                                )
                            rectangles.append(
                                (point.x(), point.y(), point.x() + w, point.y() + h)
                            )
                    self.assertGreaterEqual(len(rectangles), 13)
                    field = self.case.window.findChild(QObject, 'playbackSearchField')
                    self.assertGreater(field.width(), 250)

    def test_search_image_and_compact_player_fit_narrow_content(self):
        from PySide6.QtCore import QObject, QMetaObject

        self.case.window.setWidth(920)
        self.case.window.setHeight(680)
        self.case.ws.setSetting('sidebar_width', 420)
        toggle = self.case.window.findChild(QObject, 'sidebarToggle')
        self.assertTrue(QMetaObject.invokeMethod(toggle, 'click'))
        self.case.bridge.update_state(
            playing=True, title='A long track title', artist='Artist'
        )
        for page in ('catalog', 'images'):
            self.case.ws.selectPage(page)
            for _ in range(5):
                self.case.settle()
            name = 'libraryLoadButton' if page == 'catalog' else 'toolChooseFile'
            action = self.case.window.findChild(QObject, name)
            point = action.mapToItem(self.case.window.contentItem(), 0, 0)
            self.assertGreaterEqual(point.x(), 420)
            self.assertLessEqual(point.x() + action.width(), 920)
            if page == 'images':
                field = self.case.window.findChild(QObject, 'imageLinkInput')
                self.assertGreater(field.width(), 250)
            mini = self.case.window.findChild(QObject, 'jukeboxMiniPlayer')
            self.assertTrue(mini.isVisible())
            grid = next(
                item
                for item in mini.childItems()
                if 'GridLayout' in item.metaObject().className()
            )
            for item in grid.childItems():
                if not item.isVisible():
                    continue
                self.assertGreaterEqual(item.x(), 0)
                self.assertLessEqual(item.x() + item.width(), grid.width() + 1)
                self.assertLessEqual(item.y() + item.height(), grid.height() + 1)

    def test_image_preview_and_options_switch_between_columns_and_stack(self):
        from PySide6.QtCore import QObject

        window = self.case.window
        self.case.ws.setSetting('sidebar_width', 220)
        self.case.ws.selectPage('images')
        window.setWidth(1440)
        self.case.settle()
        preview = window.findChild(QObject, 'imagePreviewPanel')
        options = window.findChild(QObject, 'imageOptionsPanel')
        self.assertTrue(preview.isVisible())
        self.assertTrue(options.isVisible())
        self.assertAlmostEqual(preview.y(), options.y(), delta=1)
        self.assertLessEqual(preview.x() + preview.width(), options.x())
        self.assertGreater(preview.width(), options.width())

        window.setWidth(920)
        self.case.settle()
        self.assertAlmostEqual(preview.x(), options.x(), delta=1)
        self.assertLessEqual(preview.y() + preview.height(), options.y())
        self.assertAlmostEqual(preview.width(), options.width(), delta=1)

    def test_narrow_sidebar_preserves_icon_sizes_and_compacts_rows(self):
        from PySide6.QtCore import QObject

        window = self.case.window
        window.setWidth(1360)
        self.case.settle()
        sidebar = window.findChild(QObject, 'sidebar')

        def find(item, name):
            if item.objectName() == name:
                return item
            return next(
                (found for child in item.childItems() if (found := find(child, name))),
                None,
            )

        icon = find(sidebar, 'sidebarIcon_catalog')
        label = find(sidebar, 'sidebarLabel_catalog')
        self.assertTrue(label.isVisible())
        original = (icon.width(), icon.height())

        window.setWidth(920)
        for _ in range(5):
            self.case.settle()
        self.assertTrue(sidebar.property('compact'))
        self.assertFalse(label.isVisible())
        self.assertEqual((icon.width(), icon.height()), original)
        self.assertAlmostEqual(
            icon.mapToItem(sidebar, icon.width() / 2, 0).x(),
            sidebar.width() / 2,
            delta=2,
        )
        self.assertLessEqual(icon.parentItem().height(), max(43, original[1] + 16))

        window.setWidth(1360)
        for _ in range(5):
            self.case.settle()
        self.assertTrue(label.isVisible())
        self.assertEqual((icon.width(), icon.height()), original)

    def test_cover_and_track_text_stay_together_after_resizing(self):
        from PySide6.QtCore import QObject

        self.case.ws.selectPage('jukebox')
        self.case.bridge.update_state(
            title='Music Sounds Better With You', artist='Stardust'
        )
        for width in (1800, 920, 1800, 1100, 1360):
            self.case.window.setWidth(width)
            for _ in range(4):
                self.case.settle()
            metadata = self.case.window.findChild(QObject, 'playbackMetadata')
            children = metadata.childItems()
            cover, details = children[:2]
            self.assertAlmostEqual(
                details.x() - (cover.x() + cover.width()), 12, delta=1
            )

    def test_playback_search_keeps_drag_position_when_metadata_arrives(self):
        from PySide6.QtCore import QObject, QPoint, QPointF, Qt
        from PySide6.QtTest import QTest

        root = self.case.window
        root.show()
        self.case.ws.selectPage('jukebox')
        bridge = self.case.bridge
        bridge.records = [
            dict(title=f'Found {i}', artists=['Artist'], source_url='') for i in range(35)
        ]
        bridge.refreshSearchResults()
        for _ in range(4):
            self.case.settle()
        listing = root.findChild(QObject, 'playbackSearchResults')
        listing.setProperty('contentY', 880)
        self.case.settle()
        start = listing.mapToScene(QPointF(12, listing.height() * .7)).toPoint()
        QTest.mousePress(root, Qt.LeftButton, Qt.NoModifier, start)
        for distance in (35, 70, 105):
            QTest.mouseMove(root, start - QPoint(0, distance), 35)
        self.assertTrue(listing.property('dragging'))
        before = listing.property('contentY')
        self.assertGreater(before, 880)
        bridge.records[10]['album'] = 'Loaded during the drag'
        bridge.refreshSearchResults()
        self.case.settle()
        self.assertTrue(listing.property('dragging'))
        self.assertAlmostEqual(listing.property('contentY'), before, delta=1)
        self.assertEqual(bridge.playbackSearchResults.get(10)['album'], 'Loaded during the drag')
        QTest.mouseRelease(root, Qt.LeftButton, Qt.NoModifier, start - QPoint(0, 105))
        listing.cancelFlick()
        self.case.settle()
        self.assertGreater(listing.property('contentY'), 880)
        bridge.closeSearch()
        self.assertEqual(bridge.playbackSearchResults.count, 0)

    def test_dragging_in_catalog_does_not_trigger_back_to_top(self):
        from PySide6.QtCore import QObject, QPoint, QPointF, Qt
        from PySide6.QtTest import QTest

        self.case.ws.selectPage('catalog')
        self.case.ws.catalogModel.replace([
            dict(id=str(i), title=f'Track {i}', artist='Artist') for i in range(50)
        ])
        root = self.case.window
        root.show()
        self.case.settle()
        listing = root.findChild(QObject, 'libraryScrollList')
        old_button = listing.findChild(QObject, 'scrollToTop')
        old_position = old_button.mapToScene(QPointF(old_button.width() / 2, old_button.height() / 2)).toPoint()
        listing.setProperty('contentY', listing.property('originY') + 1800)
        self.case.settle()
        QTest.mousePress(root, Qt.LeftButton, Qt.NoModifier, old_position)
        QTest.mouseMove(root, old_position + QPoint(0, -20), 35)
        QTest.mouseRelease(root, Qt.LeftButton, Qt.NoModifier, old_position + QPoint(0, -20))
        self.case.settle()
        self.assertGreater(listing.property('contentY') - listing.property('originY'), 1500)

        listing.cancelFlick()
        start = listing.mapToScene(QPointF(8, listing.height() * .65)).toPoint()
        before = listing.property('contentY') - listing.property('originY')
        QTest.mousePress(root, Qt.LeftButton, Qt.NoModifier, start)
        for distance in (50, 100, 150):
            QTest.mouseMove(root, start - QPoint(0, distance), 35)
        QTest.mouseRelease(root, Qt.LeftButton, Qt.NoModifier, start - QPoint(0, 150))
        listing.cancelFlick()
        self.case.settle()
        self.assertGreater(listing.property('contentY') - listing.property('originY'), before)

        top_button = root.findChild(QObject, 'catalogScrollToTop')
        point = top_button.mapToScene(QPointF(top_button.width() / 2, top_button.height() / 2)).toPoint()
        QTest.mouseClick(root, Qt.LeftButton, Qt.NoModifier, point)
        self.case.settle()
        self.assertAlmostEqual(listing.property('contentY'), listing.property('originY'), delta=1)

    def test_catalog_restores_scroll_after_navigation_and_metadata_updates(self):
        from PySide6.QtCore import QObject, QPoint, QPointF, Qt
        from PySide6.QtTest import QTest

        self.case.ws.selectPage('catalog')
        model = self.case.ws.catalogModel
        model.replace([dict(id=str(i), title=f'Track {i}', artist='Artist') for i in range(50)])
        self.case.ws.setOption('query', 'Artist')
        for _ in range(4):
            self.case.settle()
        root = self.case.window
        root.show()
        listing = root.findChild(QObject, 'libraryScrollList')
        listing.setProperty('contentY', listing.property('originY') + 1700)
        self.case.settle()
        scrollbar = listing.findChild(QObject, 'ondaScrollBar')
        thumb = scrollbar.property('contentItem')
        start = thumb.mapToScene(QPointF(thumb.width() / 2, thumb.height() / 2)).toPoint()
        end = start + QPoint(0, 44)
        QTest.mousePress(root, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(root, end, 30)
        QTest.mouseRelease(root, Qt.LeftButton, Qt.NoModifier, end)
        self.case.settle()
        offset = listing.property('contentY') - listing.property('originY')
        self.assertGreater(offset, 1700)
        height = listing.property('contentHeight')
        for i in range(12):
            model.update(i, album='Discovery', release_date='2001', platform='Deezer', platform_key='deezer', service='YouTube')
        self.case.settle()
        self.assertAlmostEqual(height, listing.property('contentHeight'), delta=1)
        self.assertAlmostEqual(offset, listing.property('contentY') - listing.property('originY'), delta=1)
        for other_page in ('downloads', 'playlists'):
            self.case.ws.selectPage(other_page)
            self.case.settle()
            self.case.ws.selectPage('catalog')
            for _ in range(4):
                self.case.settle()
            listing = root.findChild(QObject, 'libraryScrollList')
            self.assertAlmostEqual(offset, listing.property('contentY') - listing.property('originY'), delta=1)
            self.assertEqual(self.case.ws.options['query'], 'Artist')

    def test_playback_timeline_shows_time_only_while_dragging(self):
        from PySide6.QtCore import QObject, QPoint, QPointF, Qt
        from PySide6.QtTest import QTest

        root = self.case.window
        root.show()
        root.setWidth(1360)
        self.case.ws.selectPage('jukebox')
        self.case.bridge.model = {
            'duration': 120, 'beats': [0, 60, 120], 'neighbors': [[], []],
            'links': 0, 'source': 'timeline-fixture.wav', 'cache': 'test-cache',
        }
        self.case.bridge.update_state(ready=True, playing=True)
        self.case.settle()
        timeline = root.findChild(QObject, 'playbackTimeline')
        self.assertTrue(timeline.isVisible())
        bubble = timeline.findChild(QObject, 'seekTimeBubble')
        self.assertFalse(bubble.isVisible())
        pos = timeline.mapToScene(QPointF(timeline.width() * .25, timeline.height() / 2)).toPoint()
        QTest.mousePress(root, Qt.LeftButton, Qt.NoModifier, pos)
        QTest.mouseMove(root, pos + QPoint(round(timeline.width() * .25), 0))
        self.case.settle()
        self.assertTrue(bubble.isVisible())
        self.assertAlmostEqual(bubble.property('seconds'), 60, delta=5)
        QTest.mouseRelease(root, Qt.LeftButton, Qt.NoModifier, pos + QPoint(round(timeline.width() * .25), 0))
        self.case.settle()
        self.assertFalse(bubble.isVisible())

    def test_selection_toolbar_preserves_list_geometry_and_scroll(self):
        from PySide6.QtCore import QObject

        self.case.ws.selectPage('catalog')
        self.case.ws.catalogModel.replace(
            [dict(title=f'Track {i}', artists=['Artist'], checked=False) for i in range(40)]
        )
        for _ in range(4):
            self.case.settle()
        tracks = self.case.window.findChild(QObject, 'libraryScrollList')
        toolbar = self.case.window.findChild(QObject, 'librarySelectionActions')
        tracks.setProperty('contentY', 180)
        before = (tracks.y(), tracks.height(), tracks.property('contentY'))
        self.assertFalse(toolbar.isVisible())
        for checked in (True, False):
            self.case.ws.toggle_row('catalog', 3, checked)
            for _ in range(4):
                self.case.settle()
            self.assertEqual(toolbar.isVisible(), checked)
            self.assertEqual((tracks.y(), tracks.height(), tracks.property('contentY')), before)
        tracks.setProperty('contentY', tracks.property('contentHeight') - tracks.height() + tracks.property('bottomMargin'))
        self.case.settle()
        self.assertGreater(tracks.property('bottomMargin'), toolbar.height())

    def test_collection_options_collapse_preserves_tracks_filters_and_selection(self):
        from PySide6.QtCore import QObject, QMetaObject

        self.case.ws.selectPage('playlists')
        self.case.ws.playlistModel.replace(
            [
                dict(title=f'Track {i}', artists=['Artist'], checked=i == 3)
                for i in range(50)
            ]
        )
        self.case.ws.collectionFilterModel.setFilters('Track', '', '')
        for _ in range(4):
            self.case.settle()
        root = self.case.window
        button = root.findChild(QObject, 'collectionOptionsToggle')
        panel = root.findChild(QObject, 'collectionOptionsPanel')
        tracks = root.findChild(QObject, 'libraryScrollList')
        height = tracks.height()
        before = list(self.case.ws.collectionFilterModel.visible_rows())
        self.assertTrue(button.isVisible())
        self.assertGreaterEqual(
            button.width(), button.property('contentItem').implicitWidth() + 24
        )
        self.assertTrue(QMetaObject.invokeMethod(button, 'click'))
        for _ in range(4):
            self.case.settle()
        self.assertFalse(panel.isVisible())
        self.assertTrue(
            root.findChild(QObject, 'collapsedCollectionCardSizeControl').isVisible()
        )
        self.assertGreater(tracks.height(), height + 100)
        self.assertEqual(self.case.ws.collectionFilterModel.visible_rows(), before)
        self.assertTrue(self.case.ws.playlistModel.rows[3]['checked'])
        self.assertIs(tracks, root.findChild(QObject, 'libraryScrollList'))
        self.assertTrue(QMetaObject.invokeMethod(button, 'click'))
        self.case.settle()
        self.assertTrue(panel.isVisible())
        self.assertEqual(self.case.ws.collectionFilterModel.filters['title'], 'Track')

    def test_very_small_cards_and_collapsed_size_control_share_header(self):
        from PySide6.QtCore import QObject, QMetaObject

        for key in (
            'catalog_card_size',
            'playlist_card_size',
            'history_card_size',
            'queue_card_size',
        ):
            self.case.ws.setSetting(key, 'Muito pequeno')
            self.assertEqual(self.case.ws.preferences[key], 'Muito pequeno')
        self.case.ws.store.save(self.case.ws.settings)
        saved = self.case.ws.store.load()
        for key in (
            'catalog_card_size',
            'playlist_card_size',
            'history_card_size',
            'queue_card_size',
        ):
            self.assertEqual(saved[key], 'Muito pequeno')
        self.case.ws.selectPage('playlists')
        self.case.ws.playlistModel.replace(
            [dict(title='Track', artist='Artist', checked=False)]
        )
        for _ in range(4):
            self.case.settle()
        root = self.case.window
        button = root.findChild(QObject, 'collectionOptionsToggle')
        QMetaObject.invokeMethod(button, 'click')
        for _ in range(4):
            self.case.settle()
        size = root.findChild(QObject, 'collapsedCollectionCardSizeControl')
        self.assertTrue(size.isVisible())
        self.assertLessEqual(size.x() + size.width(), button.x())
        self.assertAlmostEqual(
            size.y() + size.height() / 2, button.y() + button.height() / 2, delta=1
        )
        self.assertFalse(
            root.findChild(QObject, 'collectionCardSizeControl').isVisible()
        )
        view = root.findChild(QObject, 'libraryScrollList')
        cards = [
            item
            for item in view.property('contentItem').childItems()
            if item.objectName() == 'libraryTrackCard'
        ]
        self.assertTrue(cards)
        self.assertLessEqual(cards[0].height(), 70)
