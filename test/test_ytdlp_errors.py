import unittest
from unittest.mock import patch

import music_bot
from music_bot import (
    STALE_COOKIE_MARKER,
    extract_info_sync,
    has_truncated_stream,
    is_age_restricted_error,
)


class TestAgeRestrictedDetection(unittest.TestCase):
    def test_age_gate_messages(self):
        self.assertTrue(is_age_restricted_error(Exception(
            "ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate for some users.")))
        self.assertTrue(is_age_restricted_error(
            Exception('This video is age-restricted; some formats may be missing without authentication.')))

    def test_other_failures_are_not_age_restricted(self):
        # Bot check: a cookie problem, not an age gate.
        self.assertFalse(is_age_restricted_error(Exception(
            "Sign in to confirm you're not a bot. This helps protect our community.")))
        self.assertFalse(is_age_restricted_error(Exception('Unable to download webpage: HTTP Error 429')))
        self.assertFalse(is_age_restricted_error(Exception('Unable to extract page config')))


class TestCookieFallback(unittest.TestCase):
    def test_extracts_anonymously_by_default(self):
        calls = []

        class FakeYDL:
            def __init__(self, options):
                self.options = options
                calls.append(options)

            def extract_info(self, url, download=False):
                return {'url': 'stream-anonymous'}

        with patch.object(music_bot.yt_dlp, 'YoutubeDL', FakeYDL), \
                patch.dict(music_bot.ytdl_format_options, {'cookiefile': './cookies.txt'}):
            info = extract_info_sync('https://example.com/watch?v=x')

        self.assertEqual(len(calls), 1)
        self.assertNotIn('cookiefile', calls[0])
        self.assertEqual(calls[0]['extractor_args']['youtube']['player_client'], ['tv_simply'])
        self.assertEqual(info['url'], 'stream-anonymous')

    def test_retries_with_cookies_when_age_restricted(self):
        calls = []

        class FakeYDL:
            def __init__(self, options):
                self.options = options
                calls.append(options)

            def extract_info(self, url, download=False):
                if self.options.get('cookiefile'):
                    return {'url': 'stream-with-cookies'}
                raise RuntimeError(
                    'Sign in to confirm your age. This video may be inappropriate for some users.')

        with patch.object(music_bot.yt_dlp, 'YoutubeDL', FakeYDL), \
                patch.object(music_bot, 'COOKIES_AVAILABLE', True), \
                patch.dict(music_bot.ytdl_format_options, {}):
            info = extract_info_sync('https://example.com/watch?v=x')

        self.assertEqual(len(calls), 2)
        self.assertNotIn('cookiefile', calls[0])
        self.assertEqual(calls[1]['cookiefile'], music_bot.COOKIE_FILE)
        self.assertEqual(calls[1]['extractor_args']['youtube']['player_client'], ['web_music'])
        self.assertEqual(info['url'], 'stream-with-cookies')

    def test_retries_with_cookies_when_sign_in_required(self):
        calls = []

        class FakeYDL:
            def __init__(self, options):
                self.options = options
                calls.append(options)

            def extract_info(self, url, download=False):
                if self.options.get('cookiefile'):
                    return {'url': 'stream-with-cookies'}
                raise RuntimeError(
                    'Please sign in. This helps protect our community.')

        with patch.object(music_bot.yt_dlp, 'YoutubeDL', FakeYDL), \
                patch.object(music_bot, 'COOKIES_AVAILABLE', True), \
                patch.dict(music_bot.ytdl_format_options, {}):
            info = extract_info_sync('https://example.com/watch?v=x')

        self.assertEqual(len(calls), 2)
        self.assertNotIn('cookiefile', calls[0])
        self.assertEqual(calls[1]['extractor_args']['youtube']['player_client'], ['web_music'])
        self.assertEqual(info['url'], 'stream-with-cookies')

    def test_falls_back_to_second_auth_client(self):
        calls = []

        class FakeYDL:
            def __init__(self, options):
                self.options = options
                calls.append(options)

            def extract_info(self, url, download=False):
                if not self.options.get('cookiefile'):
                    raise RuntimeError(
                        'Sign in to confirm your age. This video may be inappropriate for some users.')
                if self.options['extractor_args']['youtube']['player_client'] == ['web_music']:
                    return None
                return {'url': 'stream-mweb'}

        with patch.object(music_bot.yt_dlp, 'YoutubeDL', FakeYDL), \
                patch.object(music_bot, 'COOKIES_AVAILABLE', True), \
                patch.dict(music_bot.ytdl_format_options, {}):
            info = extract_info_sync('https://example.com/watch?v=x')

        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[1]['extractor_args']['youtube']['player_client'], ['web_music'])
        self.assertEqual(calls[2]['extractor_args']['youtube']['player_client'], ['mweb'])
        self.assertEqual(info['url'], 'stream-mweb')

    def test_age_restriction_without_cookies_raises(self):
        calls = []

        class FakeYDL:
            def __init__(self, options):
                calls.append(options)

            def extract_info(self, url, download=False):
                raise RuntimeError(
                    'Sign in to confirm your age. This video may be inappropriate for some users.')

        with patch.object(music_bot.yt_dlp, 'YoutubeDL', FakeYDL), \
                patch.object(music_bot, 'COOKIES_AVAILABLE', False), \
                patch.dict(music_bot.ytdl_format_options, {}):
            with self.assertRaises(music_bot.AgeRestrictedError):
                extract_info_sync('https://example.com/watch?v=x')

        self.assertEqual(len(calls), 1)

    def test_stale_cookies_on_age_gate_raise_original_error(self):
        calls = []

        class FakeYDL:
            def __init__(self, options):
                self.options = options
                calls.append(options)

            def extract_info(self, url, download=False):
                if self.options.get('cookiefile'):
                    self.options['logger'].warning(f"WARNING: {STALE_COOKIE_MARKER}")
                    return {'url': 'stream-stale'}
                raise RuntimeError(
                    'Sign in to confirm your age. This video may be inappropriate for some users.')

        with patch.object(music_bot.yt_dlp, 'YoutubeDL', FakeYDL), \
                patch.object(music_bot, 'COOKIES_AVAILABLE', True), \
                patch.dict(music_bot.ytdl_format_options, {}):
            with self.assertRaises(music_bot.AgeRestrictedError):
                extract_info_sync('https://example.com/watch?v=x')

        self.assertEqual(len(calls), 2)


class TestTruncatedStreamFallback(unittest.TestCase):
    def test_detects_init_segment_url(self):
        self.assertTrue(has_truncated_stream({
            'url': 'https://x/videoplayback?clen=24996',
            'filesize_approx': 1868397,
        }))

    def test_normal_stream_is_not_truncated(self):
        self.assertFalse(has_truncated_stream({
            'url': 'https://x/videoplayback?clen=11829048',
            'filesize_approx': 11832459,
        }))
        self.assertFalse(has_truncated_stream({'url': 'https://x/videoplayback'}))
        self.assertFalse(has_truncated_stream(None))

    def test_search_results_are_left_alone(self):
        # The search result itself has no stream URL; its entries do.
        self.assertFalse(has_truncated_stream({
            'entries': [{'url': 'https://x/videoplayback?clen=24996'}],
            'filesize_approx': 1868397,
        }))

    def _run(self, primary_info):
        calls = []

        class FakeYDL:
            def __init__(self, options):
                self.options = options
                calls.append(options)

            def extract_info(self, url, download=False):
                clients = self.options.get('extractor_args', {}).get('youtube', {}).get('player_client')
                if clients == ['web_embedded']:
                    return {'url': 'https://x/videoplayback?clen=788798'}
                return primary_info

        with patch.object(music_bot.yt_dlp, 'YoutubeDL', FakeYDL), \
                patch.dict(music_bot.ytdl_format_options, {'cookiefile': './cookies.txt'}):
            info = extract_info_sync('https://example.com/watch?v=x')
        return calls, info

    def test_retries_with_embedded_client_for_truncated_stream(self):
        truncated = {'url': 'https://x/videoplayback?clen=24996', 'filesize_approx': 1868397}
        calls, info = self._run(truncated)

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]['extractor_args']['youtube']['player_client'], ['web_embedded'])
        self.assertNotIn('cookiefile', calls[1])
        self.assertEqual(info['url'], 'https://x/videoplayback?clen=788798')

    def test_no_fallback_for_complete_stream(self):
        complete = {'url': 'https://x/videoplayback?clen=11829048', 'filesize_approx': 11832459}
        calls, info = self._run(complete)

        self.assertEqual(len(calls), 1)
        self.assertEqual(info['url'], complete['url'])


if __name__ == '__main__':
    unittest.main()
