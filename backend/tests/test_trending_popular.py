"""The «Популярні» tab: every competitor's most viewed films of all time (user, 3 December 2026)."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import store
import trending_popular as popular
import trending_videos as trends

NOW = 1800000000


def lockup(identity, title, views_label, age_label, length):
    return {'lockupViewModel': {'contentId': identity, 'contentType': 'LOCKUP_CONTENT_TYPE_VIDEO',
            'contentImage': {'thumbnailViewModel': {'overlays': [{'thumbnailBottomOverlayViewModel': {'badges': [{'thumbnailBadgeViewModel': {'text': length}}]}}]}},
            'metadata': {'lockupMetadataViewModel': {'title': {'content': title}, 'metadata': {'contentMetadataViewModel': {'metadataRows': [
                {'metadataParts': [{'text': {'content': '25M'}, 'accessibilityLabel': views_label}, {'text': {'content': '6y ago'}, 'accessibilityLabel': age_label}]}]}}}}}}


class PopularTests(unittest.TestCase):
    def test_cards_read_views_age_and_length_in_the_page_order(self):
        page = {'items': [lockup('AAAAAAAAAAA', 'First', '25 million views', '6 years ago', '7:48'),
                          lockup('BBBBBBBBBBB', 'Second', '1.2 million views', '3 months ago', '1:02:03'),
                          lockup('CCCCCCCCCCC', 'No views shown', 'Members only', '1 day ago', '3:00')]}
        cards = popular.popular_cards(page, NOW)
        self.assertEqual([c['id'] for c in cards], ['AAAAAAAAAAA', 'BBBBBBBBBBB'])
        self.assertEqual((cards[0]['views'], cards[0]['duration'], cards[0]['title']), (25000000, 468, 'First'))
        self.assertEqual((cards[1]['views'], cards[1]['duration']), (1200000, 3723))
        self.assertAlmostEqual(cards[0]['published_ts'], NOW - 6 * 365 * 86400)
        self.assertTrue(cards[0]['approximate'])

    def test_the_popular_sort_is_found_in_the_menu_and_in_chips(self):
        menu = {'chipViewModel': {'text': 'Latest', 'sheet': [
            {'listItemViewModel': {'title': {'content': 'Latest'}, 'c': {'continuationCommand': {'token': 'latest'}}}},
            {'listItemViewModel': {'title': {'content': 'Popular'}, 'c': {'continuationCommand': {'token': 'popular'}}}}]}}
        self.assertEqual(popular.popular_token(menu), 'popular')
        chips = {'chips': [{'chipViewModel': {'text': 'Latest', 'c': {'continuationCommand': {'token': 'latest'}}}},
                           {'chipViewModel': {'text': 'Popular', 'c': {'continuationCommand': {'token': 'pop2'}}}}]}
        self.assertEqual(popular.popular_token(chips), 'pop2')
        self.assertIsNone(popular.popular_token({'chips': []}))

    def test_view_puts_every_channel_together_by_views_and_hides_used_films(self):
        with tempfile.TemporaryDirectory() as root, patch.object(store, 'DATA_ROOT', Path(root)), \
                patch.object(trends, 'sources', return_value={'UC' + 'a' * 22: {'name': 'A'}, 'UC' + 'b' * 22: {'name': 'B'}}), \
                patch.object(trends, 'hidden_ids', return_value={'hiddenvideo'}):
            store.atomic_json(popular.cache_path(), {
                'UC' + 'a' * 22: {'name': 'A', 'updated_at': NOW, 'videos': [{'id': 'aaaaaaaaaaa', 'title': 'a1', 'views': 900}, {'id': 'hiddenvideo', 'title': 'h', 'views': 800}]},
                'UC' + 'b' * 22: {'name': 'B', 'updated_at': NOW, 'videos': [{'id': 'bbbbbbbbbbb', 'title': 'b1', 'views': 5000}]},
                'UC' + 'c' * 22: {'name': 'gone', 'updated_at': NOW, 'videos': [{'id': 'ccccccccccc', 'title': 'c1', 'views': 9999}]}})
            view = popular.view()
            self.assertEqual([v['id'] for v in view['videos']], ['bbbbbbbbbbb', 'aaaaaaaaaaa'])
            self.assertEqual(view['videos'][0]['competitor_name'], 'B')
            self.assertEqual((view['checked'], view['competitors']), (2, 2))
            self.assertEqual(popular.find('aaaaaaaaaaa')[1], 'A')
            self.assertEqual(popular.find('ccccccccccc'), (None, None))   # a competitor no longer in the list

    def test_a_channel_keeps_ten_films_sorted_by_exact_views(self):
        page = {'items': [lockup('%011d' % i, 't%d' % i, '%d views' % (1000 - i), '1 year ago', '5:00') for i in range(30)]}
        raw = 'ytcfg.set({"INNERTUBE_CONTEXT": {"client": {}}});'
        initial = {'metadata': {'channelMetadataRenderer': {'externalId': 'UC' + 'a' * 22, 'title': 'A'}},
                   'chips': [{'chipViewModel': {'text': 'Popular', 'c': {'continuationCommand': {'token': 't'}}}}]}
        with patch.object(popular.yp, 'page', return_value=raw), patch.object(popular.yp, 'embedded', return_value=initial), \
                patch.object(popular.yp, 'continuation', return_value=page):
            entry = popular.collect('UC' + 'a' * 22)
        self.assertEqual(len(entry['videos']), popular.PER_CHANNEL)
        self.assertEqual(entry['videos'][0]['views'], 1000)

    def test_a_small_channel_without_a_sort_menu_gives_its_page_sorted_by_views(self):
        initial = {'metadata': {'channelMetadataRenderer': {'externalId': 'UC' + 'a' * 22, 'title': 'Small'}},
                   'items': [lockup('AAAAAAAAAAA', 'low', '120 views', '1 week ago', '5:00'), lockup('BBBBBBBBBBB', 'high', '9,400 views', '2 weeks ago', '6:00')]}
        with patch.object(popular.yp, 'page', return_value=''), patch.object(popular.yp, 'embedded', return_value=initial), \
                patch.object(popular.yp, 'continuation', side_effect=AssertionError('no request')):
            entry = popular.collect('UC' + 'a' * 22)
        self.assertEqual([v['id'] for v in entry['videos']], ['BBBBBBBBBBB', 'AAAAAAAAAAA'])
        self.assertEqual(entry['videos'][0]['views'], 9400)


if __name__ == '__main__':
    unittest.main()
