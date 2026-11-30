"""Logged-out post metadata via the logged-out post page's query, falling back to the web info query."""
import unittest
from unittest.mock import Mock

from instaloader import BadResponseException, ConnectionException, Post

MEDIA = {
    'pk': '3963546979937206990',
    'code': 'DcBWPp9usLO',
    'media_type': 2,
    'taken_at': 1786711774,
    'user': {'pk': '1', 'username': 'someone', 'full_name': 'Some One'},
    'image_versions2': {'candidates': [{'url': 'https://example.com/img.jpg'}]},
    'video_versions': [{'url': 'https://example.com/video.mp4'}],
    'caption': {'text': 'hello #world'},
    'like_count': 3,
    'comment_count': 2,
}
LOGGED_OUT = {'data': {'xig_polaris_media': {'if_not_gated_logged_out': MEDIA}}}
WEB_INFO = {'data': {'xdt_api__v1__media__shortcode__web_info': {'items': [MEDIA]}}}
THROTTLED = {'errors': [{'message': 'Rate limit exceeded', 'severity': 'CRITICAL', 'code': 1675004}]}


def _context(logged_in=False, responses=()):
    context = Mock(is_logged_in=logged_in)
    context.doc_id_graphql_query.side_effect = list(responses)
    return context


def _post(logged_in=False, responses=()):
    context = _context(logged_in, responses)
    return Post.from_shortcode(context, 'DcBWPp9usLO'), context


class LoggedOutPostMetadataTests(unittest.TestCase):
    def test_logged_out_uses_post_page_query(self):
        post, context = _post(responses=[LOGGED_OUT])
        self.assertEqual(post.owner_username, 'someone')
        self.assertEqual(post.typename, 'GraphVideo')
        self.assertEqual(post.video_url, 'https://example.com/video.mp4')
        self.assertEqual(post.caption, 'hello #world')
        context.doc_id_graphql_query.assert_called_once()
        doc_id, variables = context.doc_id_graphql_query.call_args.args
        self.assertEqual(doc_id, '27130156389949648')
        self.assertEqual(variables, {'media_id': str(Post.shortcode_to_mediaid('DcBWPp9usLO'))})
        self.assertTrue(context.doc_id_graphql_query.call_args.kwargs['web_api'])

    def test_logged_out_falls_back_to_web_info_without_media(self):
        for first in ({'data': {'xig_polaris_media': None}}, {'data': {}}, THROTTLED):
            with self.subTest(first=first):
                post, context = _post(responses=[first, WEB_INFO])
                self.assertEqual(post.owner_username, 'someone')
                self.assertEqual([c.args[0] for c in context.doc_id_graphql_query.call_args_list],
                                 ['27130156389949648', '27128499623469141'])

    def test_logged_out_falls_back_on_connection_error(self):
        for err in (ConnectionException('rate limited'), BadResponseException('bad')):
            with self.subTest(err=err):
                post, context = _post(responses=[err, WEB_INFO])
                self.assertEqual(post.owner_username, 'someone')
                self.assertEqual(context.doc_id_graphql_query.call_count, 2)

    def test_logged_in_keeps_web_info_query(self):
        post, context = _post(logged_in=True, responses=[WEB_INFO])
        self.assertEqual(post.owner_username, 'someone')
        context.doc_id_graphql_query.assert_called_once()
        self.assertEqual(context.doc_id_graphql_query.call_args.args[0], '27128499623469141')

    def test_both_empty_still_fails(self):
        with self.assertRaises(BadResponseException):
            Post.from_shortcode(_context(responses=[{'data': {}}, {'data': {}}]), 'DcBWPp9usLO')


if __name__ == '__main__':
    unittest.main()
