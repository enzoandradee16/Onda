from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from folder_library import load_folder_index


class FolderLibraryIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.index = Path(self.temp.name) / 'index'
        self.cancel = Event()

    def load(self, folders, refresh=False):
        return load_folder_index(folders, self.cancel, self.index, refresh)

    def test_reopening_restores_metadata_and_original_cover_without_scanning(self):
        saved = [dict(path='one.mp3', title='One', cover='original-cover', duration=240)]
        with patch('folder_library.scan_folders', return_value=saved) as scan:
            self.assertEqual(self.load(['music']), saved)
            scan.assert_called_once()
        with patch('folder_library.scan_folders', side_effect=AssertionError('Unexpected scan')):
            self.assertEqual(self.load(['music']), saved)

    def test_adding_scans_only_new_folder_and_removing_discards_its_index(self):
        with patch('folder_library.scan_folders', side_effect=lambda folders, _: [dict(path=folders[0], title=folders[0])]) as scan:
            self.load(['one'])
            scan.reset_mock()
            self.assertEqual(len(self.load(['one', 'two'])), 2)
            scan.assert_called_once_with(['two'], self.cancel)
            scan.reset_mock()
            self.assertEqual(self.load(['two']), [dict(path='two', title='two')])
            scan.assert_not_called()
            self.load(['one', 'two'])
            scan.assert_called_once_with(['one'], self.cancel)

    def test_manual_refresh_replaces_changed_and_deleted_tracks(self):
        with patch('folder_library.scan_folders', return_value=[dict(path='old', title='Old')]):
            self.load(['music'])
        current = [dict(path='new', title='Updated')]
        with patch('folder_library.scan_folders', return_value=current) as scan:
            self.assertEqual(self.load(['music'], refresh=True), current)
            scan.assert_called_once()
        with patch('folder_library.scan_folders', side_effect=AssertionError('Unexpected scan')):
            self.assertEqual(self.load(['music']), current)

    def test_empty_folder_is_cached_and_corrupt_snapshot_is_rebuilt(self):
        with patch('folder_library.scan_folders', return_value=[]) as scan:
            self.load(['empty'])
            self.load(['empty'])
            self.assertEqual(scan.call_count, 1)
            target = next(self.index.glob('*.json.gz'))
            target.write_bytes(b'incomplete')
            self.load(['empty'])
            self.assertEqual(scan.call_count, 2)

    def test_cancelled_or_failed_refresh_preserves_previous_snapshot(self):
        saved = [dict(path='old', title='Old')]
        with patch('folder_library.scan_folders', return_value=saved):
            self.load(['music'])
        def interrupted(*_):
            self.cancel.set()
            return []
        with patch('folder_library.scan_folders', side_effect=interrupted):
            self.assertEqual(self.load(['music'], refresh=True), [])
        self.cancel.clear()
        with patch('folder_library.scan_folders', side_effect=OSError('offline')):
            with self.assertRaises(OSError):
                self.load(['music'], refresh=True)
            self.assertEqual(self.load(['music']), saved)

    def test_overlapping_folders_do_not_duplicate_tracks(self):
        saved = [dict(path='shared', title='Shared')]
        with patch('folder_library.scan_folders', return_value=saved):
            self.assertEqual(self.load(['music', 'music/subfolder']), saved)


if __name__ == '__main__':
    unittest.main()
