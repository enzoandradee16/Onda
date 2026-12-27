import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from matching import AmbiguousMatch, _find_youtube, select_candidate
from search_evidence import artist_topic_channel, video_identity
from search_choices import ChoiceStore
from test_automation import catalog, candidate


class TopicPriorityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        environment = patch.dict(os.environ, ONDA_ALIAS_CACHE_ROOT=temporary.name)
        environment.start()
        self.addCleanup(environment.stop)
        self.record = catalog()
        self.other = candidate(id='other123456', channel='Music channel')

    def test_tema_and_topic_win_over_a_higher_scoring_general_channel(self):
        for suffix in ('Tema', 'Topic', 'TOPIC', 'tema'):
            topic = candidate(channel='Artista Exemplo - ' + suffix, duration=202)
            for automatic in (False, True):
                with self.subTest(suffix=suffix, automatic=automatic):
                    result = select_candidate(self.record, [self.other, topic], prefer_best=automatic)
                    self.assertEqual(result['id'], topic['id'])
                    self.assertIn('Canal Tema/Topic correspondente ao artista', result['match_reasons'])

    def test_fallback_uses_general_channels_when_topic_is_missing_or_incompatible(self):
        for changes in ({'duration': 400}, {'title': 'Artista Exemplo Canção Azul Remix'},
                        {'channel': 'Outro Artista - Topic'}, {'channel': 'Artista Exemplo Fans - Tema'}):
            result = select_candidate(self.record, [self.other, candidate(**changes)], prefer_best=True)
            self.assertEqual(result['id'], self.other['id'])
        self.assertEqual(select_candidate(self.record, [self.other])['id'], self.other['id'])

    def test_equal_topic_results_keep_the_existing_manual_review(self):
        with self.assertRaises(AmbiguousMatch):
            select_candidate(self.record, [candidate(), candidate(id='other123456', channel='Artista Exemplo - Tema')])

    def test_explicit_user_choice_still_takes_precedence(self):
        ChoiceStore().set(self.record, self.other['id'], True)
        self.assertEqual(select_candidate(self.record, [candidate(), self.other])['id'], self.other['id'])

    def test_rejected_topic_is_not_selected_again(self):
        ChoiceStore().set(self.record, candidate()['id'], False)
        self.assertEqual(select_candidate(self.record, [candidate(), self.other])['id'], self.other['id'])

    def test_localized_topic_metadata_and_uploader_are_recognized(self):
        topic = candidate(channel='', uploader='Artista Exemplo – Tema', track='Canção Azul', artist='Artista Exemplo')
        self.assertTrue(artist_topic_channel(self.record, topic))
        self.assertEqual(video_identity(topic)['title'], 'Canção Azul')
        self.assertFalse(artist_topic_channel(self.record, candidate(channel='Artista Exemplo Topic Fans')))

    def test_search_prioritizes_topic_and_falls_back_without_extra_requests(self):
        for entries, expected in (([self.other, candidate()], candidate()['id']), ([self.other], self.other['id'])):
            downloader = Mock()
            downloader.extract_info.return_value = {'entries': entries}
            result = _find_youtube(self.record, downloader, prefer_best=True)
            self.assertEqual(result['id'], expected)
            downloader.extract_info.assert_called_once()
            self.assertFalse(downloader.extract_info.call_args.kwargs['download'])

    def test_streaming_playback_uses_the_same_priority_and_fallback(self):
        from online_audio import resolve

        record = dict(self.record, source_url='https://open.spotify.com/track/example')
        for suffix in ('Tema', 'Topic', None):
            topic = candidate(channel='Artista Exemplo - ' + suffix) if suffix else None
            entries = [self.other, topic] if topic else [self.other]
            selected = topic or self.other
            query = Mock()
            query.extract_info.return_value = dict(entries=entries)
            def search(row, logger, *, prefer_best=False):
                return _find_youtube(row, query, prefer_best=prefer_best)
            with (
                self.subTest(suffix=suffix),
                patch('matching.find_youtube', side_effect=search),
                patch('validated_audio.ValidatedAudioStore') as cache,
                patch('catalog_details.track_artwork', side_effect=lambda row, *_: row),
                patch('yt_dlp.YoutubeDL') as extractor,
            ):
                cache.return_value.get.return_value = None
                extractor.return_value.__enter__.return_value.extract_info.return_value = dict(
                    selected, url='https://media.example/audio', duration=200,
                )
                model = resolve(dict(folder='.'), record)
                self.assertTrue(model['_stream']['source_url'].endswith(selected['id']))
                query.extract_info.assert_called_once()


if __name__ == '__main__':
    unittest.main()
