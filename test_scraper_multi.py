"""Tests for scraper_multi.py. Run: python3 -m unittest test_scraper_multi

Each test writes a small feed into a temp directory and reads it with parse_rss, so nothing
downloads a feed or touches the real data.
"""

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


if __name__ == '__main__':
    unittest.main()
