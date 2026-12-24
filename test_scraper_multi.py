"""Tests for scraper_multi.py. Run: python3 -m unittest test_scraper_multi

Each test writes a small feed into a temp directory and reads it with parse_rss, so nothing
downloads a feed or touches the real data.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

import scraper_multi as scraper


class DescriptionTest(unittest.TestCase):
    def read(self, markup):
        """The stored description of an episode whose feed text is this HTML; None leaves the field out."""
        field = '' if markup is None else f'<description>{escape(markup)}</description>'
        with tempfile.TemporaryDirectory() as folder:
            feed = Path(folder) / 'feed.xml'
            feed.write_text(f'<rss><channel><item><title>An episode</title>{field}</item></channel></rss>', encoding='utf-8')
            (episode,) = scraper.parse_rss(feed)
        return episode['description']

    def test_a_long_text_is_kept_whole(self):
        text = ' '.join(f'word{n}' for n in range(400))
        self.assertGreater(len(text), 3000)
        self.assertEqual(self.read(f'<p>{text}</p>'), text)

    def test_paragraphs_have_one_blank_line_between_them(self):
        self.assertEqual(self.read('<p>One.</p> <p>\xa0</p><p>Two.</p><div><div>Three.</div></div>'), 'One.\n\nTwo.\n\nThree.')

    def test_breaks_and_list_items_start_a_new_line(self):
        self.assertEqual(self.read('<p>X: @one<br /> Site: two</p><ul> <li>First</li> <li>Second</li> </ul>'),
                         'X: @one\nSite: two\n\nFirst\nSecond')

    def test_tags_inside_a_sentence_leave_no_space_and_no_line(self):
        self.assertEqual(self.read('<p>A <strong>str</strong>ong <span class="x">word</span> and <a href="https://example.org/">a link</a>.</p>'),
                         'A strong word and a link.')

    def test_runs_of_whitespace_become_one_space(self):
        self.assertEqual(self.read('<p>One  two\nthree\xa0 \tfour \xa0</p>'), 'One two three four')

    def test_no_description_is_an_empty_text(self):
        self.assertEqual([self.read(None), self.read(''), self.read('<p>\xa0</p>')], ['', '', ''])

    def test_a_tag_that_never_closes_is_removed(self):
        self.assertEqual(self.read('ok <img src=x onerror=alert(1) '), 'ok')
        self.assertEqual(self.read('x</script foo'), 'x')
        self.assertEqual(self.read('a < b and c <3'), 'a < b and c <3')

    def test_a_tag_written_as_text_stays_text(self):
        self.assertEqual(self.read('<p>Use &lt;b&gt; here</p>'), 'Use &lt;b&gt; here')


class StoredVideoTest(unittest.TestCase):
    LINK = 'https://example.libsyn.com/fear'
    STORED = {
        'title': 'Fear',
        'libsyn_link': LINK,
        'youtube_url': 'https://www.youtube.com/watch?v=ccccccccccc',
        'youtube_id': 'ccccccccccc',
        'youtube_name': 'Fear',
        'scraped_date': '2026-01-02T03:04:05',
    }

    def merge(self, stored):
        """The address, id, name and date of an episode in the feed, once merged with this stored entry."""
        with tempfile.TemporaryDirectory() as folder:
            feed = Path(folder) / 'feed.xml'
            feed.write_text(f'<rss><channel><item><title>Fear</title><link>{self.LINK}</link></item></channel></rss>', encoding='utf-8')
            episodes = scraper.parse_rss(feed)
        (episode,), new_count = scraper.merge_episodes(episodes, {self.LINK: stored})
        self.assertEqual(new_count, 0)
        return [episode[field] for field in ('youtube_url', 'youtube_id', 'youtube_name', 'scraped_date')]

    def test_a_stored_video_is_kept(self):
        self.assertEqual(self.merge(self.STORED),
                         ['https://www.youtube.com/watch?v=ccccccccccc', 'ccccccccccc', 'Fear', '2026-01-02T03:04:05'])

    def test_a_video_with_a_field_that_is_not_text_is_left_out(self):
        for field in ('youtube_url', 'youtube_id', 'youtube_name'):
            without = {key: value for key, value in self.STORED.items() if key != field}
            for wrong in ({field: 7}, {field: ['x']}, {field: None}, {}):
                with self.subTest(field=field, stored=wrong or 'missing'):
                    self.assertEqual(self.merge({**without, **wrong}), ['', '', '', '2026-01-02T03:04:05'])

    def test_a_video_without_an_address_is_kept_as_stored(self):
        self.assertEqual(self.merge({**self.STORED, 'youtube_url': ''}), ['', 'ccccccccccc', 'Fear', '2026-01-02T03:04:05'])

    def test_a_video_with_a_field_that_cannot_be_written_is_left_out(self):
        for field in ('youtube_url', 'youtube_id', 'youtube_name'):
            with self.subTest(field):
                self.assertEqual(self.merge({**self.STORED, field: '\ud800'}), ['', '', '', '2026-01-02T03:04:05'])

    def test_a_date_that_cannot_be_written_is_replaced(self):
        for wrong in ('\ud800', ['\ud800']):
            with self.subTest(wrong):
                *video, date = self.merge({**self.STORED, 'scraped_date': wrong})
                self.assertEqual(video, ['https://www.youtube.com/watch?v=ccccccccccc', 'ccccccccccc', 'Fear'])
                self.assertRegex(str(date), r'^\d{4}-\d\d-\d\dT')

    def test_a_video_title_beyond_ascii_is_kept(self):
        for title in ('Women\u2019s Work', '\U0001f600'):
            with self.subTest(title):
                self.assertEqual(self.merge({**self.STORED, 'youtube_name': title})[2], title)


class SaveTest(unittest.TestCase):
    def test_a_failed_save_leaves_the_old_file(self):
        with tempfile.TemporaryDirectory() as folder:
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(folder)
            self.assertTrue(scraper.save_episodes('fear', [{'title': 'Fear'}]))
            file = Path(folder) / 'shows/fear/data/episodes.json'
            before = file.read_bytes()
            self.assertEqual(json.loads(before), [{'title': 'Fear'}])
            with self.assertRaises(UnicodeEncodeError):
                scraper.save_episodes('fear', [{'title': 'Doom'}, {'title': '\ud800'}])
            self.assertEqual(file.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
