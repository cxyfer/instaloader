"""Regression tests for GraphQL rate-limit handling, web API login check, and stories/highlights/tagged fixes."""
import unittest
from contextlib import closing
from unittest.mock import Mock, call, patch

from instaloader import AbortDownloadException, ConnectionException, InstaloaderContext, Profile
from instaloader.structures import _normalize_highlight, _normalize_story_item


THROTTLE_200 = {'errors': [{'message': 'Rate limit exceeded', 'severity': 'CRITICAL', 'code': 1675004}]}


def _make_response(payload, status=200, url='https://www.instagram.com/api/graphql'):
    result = Mock(
        status_code=status,
        is_redirect=False,
        headers={'Content-Type': 'application/json'},
        reason='Too Many Requests' if status == 429 else 'OK',
        url=url,
        text='{}',
    )
    result.json.return_value = payload
    return result


class GraphQLRateLimitTests(unittest.TestCase):
    def _context(self, attempts=3, fatal=None):
        context = InstaloaderContext(sleep=False, quiet=True, max_connection_attempts=attempts,
                                     fatal_status_codes=fatal)
        context._rate_controller = Mock()
        context.error = Mock()
        return context

    def test_http_200_graphql_rate_limit_retries_and_preserves_post(self):
        for path in ('graphql/query', 'api/graphql'):
            for use_post in (True, False):
                with self.subTest(path=path, post=use_post), closing(self._context()) as context:
                    session = Mock()
                    method = session.post if use_post else session.get
                    success = {'data': {'items': [{'id': '123'}]}}
                    method.side_effect = [_make_response(THROTTLE_200), _make_response(success)]
                    params = {'doc_id': '123', 'variables': '{"shortcode":"ABC"}'}
                    headers = {}
                    self.assertEqual(
                        context.get_json(path, params, session=session, use_post=use_post, response_headers=headers),
                        success,
                    )
                    argument = {'data' if use_post else 'params': params}
                    expected_url = f'https://www.instagram.com/{path}'
                    self.assertEqual(
                        method.call_args_list,
                        [call(expected_url, allow_redirects=False, **argument)] * 2,
                    )
                    (session.get if use_post else session.post).assert_not_called()
                    context._rate_controller.handle_429.assert_called_once_with('123')
                    self.assertEqual(headers['Content-Type'], 'application/json')

    def test_http_200_graphql_rate_limit_exhaustion(self):
        for attempts in (1, 3):
            with self.subTest(attempts=attempts), closing(self._context(attempts)) as context:
                session = Mock()
                session.post.return_value = _make_response(THROTTLE_200)
                with self.assertRaisesRegex(ConnectionException, 'GraphQL rate limit exceeded'):
                    context.get_json('api/graphql', {'doc_id': '123'}, session=session, use_post=True)
                self.assertEqual(session.post.call_count, attempts)
                self.assertEqual(context._rate_controller.handle_429.call_count, attempts - 1)

    def test_unrelated_errors_and_non_graphql_paths_are_unchanged(self):
        payloads = [
            {'data': {}},
            {'errors': None},
            {'errors': {}},
            {'errors': 'invalid'},
            {'errors': [None, 'invalid', {'code': 42}, {'message': 'Rate limit exceeded'}]},
        ]
        for payload in payloads:
            with self.subTest(payload=payload), closing(self._context()) as context:
                session = Mock()
                session.post.return_value = _make_response(payload)
                self.assertEqual(
                    context.get_json('api/graphql', {'doc_id': '123'}, session=session, use_post=True),
                    payload,
                )
                context._rate_controller.handle_429.assert_not_called()
        with closing(self._context()) as context:
            session = Mock()
            session.get.return_value = _make_response(THROTTLE_200)
            self.assertEqual(context.get_json('api/v1/test/', {}, session=session), THROTTLE_200)
            context._rate_controller.handle_429.assert_not_called()

    def test_http_429_fatal_status_policy_preserved(self):
        with closing(self._context(fatal=[429])) as context:
            session = Mock()
            session.post.return_value = _make_response({}, status=429)
            with self.assertRaises(AbortDownloadException):
                context.get_json('api/graphql', {'doc_id': '123'}, session=session, use_post=True)
            context._rate_controller.handle_429.assert_not_called()


class LoginCheckAndWebApiTests(unittest.TestCase):
    def test_login_requires_user_id_and_fb_dtsg(self):
        with closing(InstaloaderContext(sleep=False, quiet=True)) as context:
            self.assertIsNone(context.test_login())

            context._session.cookies.set('ds_user_id', '42')
            with patch.object(context, '_web_api_tokens', return_value={'lsd': 'tok'}), \
                    patch.object(context, 'doc_id_graphql_query') as query_mock:
                self.assertIsNone(context.test_login())
                query_mock.assert_not_called()

            with patch.object(context, '_web_api_tokens', return_value={'fb_dtsg': 'dtsg', 'lsd': 'tok'}), \
                    patch.object(context, 'doc_id_graphql_query', return_value={'data': {'user': {'username': 'alice'}}}):
                self.assertEqual(context.test_login(), 'alice')

            with patch.object(context, '_web_api_tokens', return_value={'fb_dtsg': 'dtsg', 'lsd': 'tok'}), \
                    patch.object(context, 'doc_id_graphql_query', return_value={'data': None}):
                self.assertIsNone(context.test_login())

    def test_normalize_story_item_and_highlight(self):
        story_item = _normalize_story_item({
            'pk': 999,
            'media_type': 2,
            'user': {'pk': 123},
            'taken_at': 1700000000,
            'expiring_at': 1700086400,
            'image_versions2': {'candidates': [
                {'url': 'https://example.com/big.jpg', 'width': 1080, 'height': 1920},
                {'url': 'https://example.com/small.jpg', 'width': 320, 'height': 568},
            ]},
            'video_versions': [
                {'url': 'https://example.com/v_best.mp4'},
                {'url': 'https://example.com/v_low.mp4'},
            ],
            'caption': {'text': 'hello'},
        })
        self.assertEqual(story_item['id'], '999')
        self.assertEqual(story_item['owner'], {'id': '123'})
        self.assertTrue(story_item['is_video'])
        self.assertEqual(story_item['display_resources'][-1]['src'], 'https://example.com/big.jpg')
        self.assertEqual(story_item['video_resources'][-1]['src'], 'https://example.com/v_best.mp4')
        self.assertEqual(story_item['caption'], 'hello')

        highlight = _normalize_highlight({
            'id': 'highlight:1789',
            'title': 'Trips',
            'user': {'id': '123', 'username': 'alice'},
            'cover_media': {'cropped_image_version': {'url': 'https://example.com/cover.jpg'}},
        })
        self.assertEqual(highlight['id'], '1789')
        self.assertEqual(highlight['cover_media']['thumbnail_src'], 'https://example.com/cover.jpg')
        self.assertEqual(highlight['cover_media_cropped_thumbnail']['url'], 'https://example.com/cover.jpg')

    def test_has_public_story_uses_latest_reel_media(self):
        with closing(InstaloaderContext(sleep=False, quiet=True)) as context:
            profile_with = Profile(context, {'id': 1, 'username': 'alice', 'latest_reel_media': 1700000000})
            profile_with._has_full_metadata = True
            self.assertTrue(profile_with.has_public_story)

            profile_without = Profile(context, {'id': 2, 'username': 'bob', 'latest_reel_media': 0})
            profile_without._has_full_metadata = True
            self.assertFalse(profile_without.has_public_story)

    def test_tagged_posts_uses_web_api_when_logged_in(self):
        with closing(InstaloaderContext(sleep=False, quiet=True)) as context:
            context.username = 'alice'
            profile = Profile(context, {'id': 42, 'username': 'target'})
            profile._has_full_metadata = True
            with patch.object(context, 'doc_id_graphql_query', return_value={
                'data': {'xdt_api__v1__usertags__user_id__feed_connection': {
                    'edges': [], 'page_info': {'has_next_page': False, 'end_cursor': None},
                }},
            }) as query_mock:
                self.assertEqual(list(profile.get_tagged_posts()), [])
                self.assertEqual(query_mock.call_args.args[0], '29092174377082390')
                self.assertTrue(query_mock.call_args.args[3])


if __name__ == '__main__':
    unittest.main()
