import json
import unittest
from unittest.mock import MagicMock, Mock, patch
from album_import import finish
from metadata import MetadataError
from playlist_import import spotify_playlist, load_playlist
from spotify_account import SpotifyAccount


class CollectionCardTests(unittest.TestCase):
    def test_album_card_keeps_artist_and_album_artwork(self):
        result = finish(
            "Album", [{"artists": ["Artist"], "cover_url": "album-cover"}], 1, 100, ""
        )
        self.assertEqual(result["cover_url"], "album-cover")
        self.assertEqual(result["subtitle"], "Artist")
        self.assertEqual(result["folder_title"], "Artist - Album")

    def test_public_playlist_uses_its_own_cover(self):
        identity = "A" * 22
        entity = {
            "id": identity,
            "type": "playlist",
            "title": "List",
            "subtitle": "Owner",
            "trackList": [{"uri": "spotify:track:" + "B" * 22, "title": "Song"}],
            "visualIdentity": {
                "image": [
                    {"url": "large", "maxHeight": 640},
                    {"url": "small", "maxHeight": 64},
                ]
            },
        }
        html = (
            '<script id="__NEXT_DATA__" type="application/json">'
            + json.dumps(
                {"props": {"pageProps": {"state": {"data": {"entity": entity}}}}}
            )
            + '</script>'
        )
        result = spotify_playlist(html, identity)
        self.assertEqual(result["cover_url"], "large")
        self.assertEqual(result["subtitle"], "Owner")
        self.assertEqual(len(result["tracks"]), 1)

    def test_deezer_playlist_does_not_use_a_track_album_cover(self):
        client = Mock()
        client.get_json.side_effect = [
            {
                "title": "List",
                "picture_xl": "playlist-cover",
                "creator": {"name": "Owner"},
            },
            {
                "data": [
                    {
                        "id": 1,
                        "title": "Song",
                        "artist": {"name": "Artist"},
                        "album": {"cover_xl": "different-album"},
                    }
                ]
            },
        ]
        result = load_playlist("https://www.deezer.com/playlist/123", client)
        self.assertEqual(result["cover_url"], "playlist-cover")
        self.assertEqual(result["subtitle"], "Owner")

    def test_connected_spotify_playlist_without_artwork_has_placeholder_data(self):
        account = Mock(spec=SpotifyAccount)
        account.get.side_effect = [
            {"name": "List", "owner": {"display_name": "Owner"}},
            {"items": [], "total": 0},
        ]
        result = SpotifyAccount.playlist(account, "A" * 22)
        self.assertIsNone(result["cover_url"])
        self.assertEqual(result["subtitle"], "Owner")
        self.assertEqual(result["tracks"], [])

    def test_followed_playlist_uses_public_tracks_when_api_denies_access(self):
        identity, track_id = "A" * 22, "B" * 22
        url = "https://open.spotify.com/playlist/" + identity
        entity = {
            "id": identity,
            "type": "playlist",
            "title": "List",
            "trackList": [
                {"uri": "spotify:track:" + track_id, "title": "Song", "subtitle": "Artist"}
            ],
        }
        account = Mock(spec=SpotifyAccount, connected=True)
        account.playlist.side_effect = lambda *args, **kwargs: SpotifyAccount.playlist(
            account, *args, **kwargs
        )
        account.get.side_effect = lambda path, params=None: SpotifyAccount.get(
            account, path, params
        )
        with patch("spotify_account.requests.get") as request:
            request.return_value.__enter__.side_effect = [
                Mock(status_code=200, json=Mock(return_value={"name": "List"})),
                Mock(status_code=403),
            ]
            client = Mock()
            client.request.return_value = MagicMock()
            client.request.return_value.__enter__.return_value.text = (
                '<script id="__NEXT_DATA__">'
                + json.dumps({"props": {"pageProps": {"state": {"data": {"entity": entity}}}}})
                + '</script>'
            )
            account.token.return_value = "test"
            result = load_playlist(url, client, account=account)
            self.assertEqual(request.call_count, 2)
        client.request.assert_called_once_with("https://open.spotify.com/embed/playlist/" + identity)
        track = result["tracks"][0]
        self.assertEqual(track["source_url"], "https://open.spotify.com/track/" + track_id)
        self.assertEqual(track["platform"], "Spotify")
        self.assertEqual(track["artists"], ["Artist"])
        self.assertEqual(result["coverage"]["state"], "unknown")

    def test_other_api_errors_do_not_trigger_public_playlist_fallback(self):
        account = Mock(spec=SpotifyAccount, connected=True)
        account.playlist.side_effect = MetadataError("Limite temporário")
        client = Mock()
        with self.assertRaisesRegex(MetadataError, "Limite temporário"):
            load_playlist("https://open.spotify.com/playlist/" + "A" * 22, client, account=account)
        client.request.assert_not_called()
