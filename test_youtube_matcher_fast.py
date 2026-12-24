"""Tests for youtube_matcher_fast.py. Run: python3 -m unittest test_youtube_matcher_fast

Each test works in a temp directory with its own shows/ folder and confirmed_videos.json, and a
stand-in for yt_dlp, so nothing reads the real data or calls YouTube.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

import youtube_matcher_fast as matcher

SCRIPT = Path(matcher.__file__).resolve()
SHOW = 'economic-update'


def episode(title, video='', video_title='', link=None):
    return {
        'title': title,
        'libsyn_link': link or f'https://example.libsyn.com/{abs(hash(title))}',
        'youtube_url': f'https://www.youtube.com/watch?v={video}' if video else '',
        'youtube_id': video,
        'youtube_name': video_title,
    }


def video(video_id, title):
    return {'id': video_id, 'title': title}


class MatcherTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        self.confirm({})

    def confirm(self, pairs):
        data = {link: {'video': v, 'video_title': t, 'episode': ''} for link, (v, t) in pairs.items()}
        (self.root / 'confirmed_videos.json').write_text(json.dumps(data), encoding='utf-8')

    def file(self, show=SHOW):
        return self.root / 'shows' / show / 'data' / 'episodes.json'

    def store(self, episodes, show=SHOW):
        self.file(show).parent.mkdir(parents=True, exist_ok=True)
        self.file(show).write_text(json.dumps(episodes, indent=2, ensure_ascii=False), encoding='utf-8')

    def run_show(self, episodes, playlist, error=None):
        """Runs process_show on these episodes; returns the video ids it leaves and what it printed."""
        self.store(episodes)

        class YoutubeDL:
            def __init__(self, options): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def extract_info(self, url, download):
                if error:
                    raise RuntimeError(error)
                return {'entries': playlist}

        before = sys.modules.get('yt_dlp')
        sys.modules['yt_dlp'] = types.SimpleNamespace(YoutubeDL=YoutubeDL)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                matcher.process_show(SHOW)
        finally:
            sys.modules.pop('yt_dlp')
            if before:
                sys.modules['yt_dlp'] = before
        self.after = json.loads(self.file().read_text(encoding='utf-8'))
        return [e['youtube_id'] for e in self.after], out.getvalue()

    def run_script(self, *args, playlist=()):
        """Runs the file itself, as the nightly job does, with a yt_dlp.py that lists this playlist."""
        (self.root / 'yt_dlp.py').write_text(
            'class YoutubeDL:\n'
            '    def __init__(self, options): pass\n'
            '    def __enter__(self): return self\n'
            '    def __exit__(self, *args): pass\n'
            f'    def extract_info(self, url, download): return {{"entries": {list(playlist)!r}}}\n',
            encoding='utf-8')
        env = {**os.environ, 'PYTHONPATH': str(self.root), 'PYTHONDONTWRITEBYTECODE': '1'}
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_a_similar_title_is_not_a_match(self):
        ids, _ = self.run_show(
            [episode('Economic Implications of the U.S. War on Iran')],
            [video('0BYGv8t3bbc', 'Economic Update: Economic/Social Costs of Prisons [2017.01.12]')])
        self.assertEqual(ids, [''])

    def test_a_stored_wrong_video_is_emptied_when_no_episode_misses_one(self):
        ids, _ = self.run_show([episode('Higher Education in Crisis', 'a3YbdHAi0uM', 'Higher Education Labor United Rises')], [])
        self.assertEqual(ids, [''])
        self.assertEqual((self.after[0]['youtube_url'], self.after[0]['youtube_name']), ('', ''))

    def test_a_stored_wrong_video_is_emptied_when_the_download_fails(self):
        ids, _ = self.run_show(
            [episode('Higher Education in Crisis', 'a3YbdHAi0uM', 'Higher Education Labor United Rises'), episode('New')],
            [], error='no network')
        self.assertEqual(ids, ['', ''])

    def test_a_stored_right_video_stays_when_the_playlist_does_not_hold_it(self):
        ids, _ = self.run_show([episode('What is Class?', 'aaaaaaaaaaa', 'What is Class?'), episode('New')],
                               [video('bbbbbbbbbbb', 'Something Else')])
        self.assertEqual(ids, ['aaaaaaaaaaa', ''])

    def test_an_equal_title_matches_in_another_spelling(self):
        cases = [
            ('Capitalism versus Democracy', 'Economic Update: Capitalism vs. Democracy'),
            ('ECONOMIC UPDATE: Profits, Families and Sex', 'Economic Update:  Profits, Families & Sex (2016.08.04)'),
            ('The Capitalist Corporation [REPEAT]', 'Economic Update: The Capitalist Corporation'),
            ('Inequality in the US', 'Economic Update : Inequality in the U.S.'),
        ]
        for title, video_title in cases:
            with self.subTest(title):
                ids, _ = self.run_show([episode(title)], [video('ccccccccccc', video_title), video('ddddddddddd', title + ' and More')])
                self.assertEqual(ids, ['ccccccccccc'])

    def test_every_show_name_is_left_out_of_a_title(self):
        for show in matcher.SHOWS:
            with self.subTest(show):
                name = show.replace('-', ' ').title()
                ids, _ = self.run_show([episode('Fear')], [video('ccccccccccc', f'{name}: Fear')])
                self.assertEqual(ids, ['ccccccccccc'])

    def test_a_clip_loses_to_the_full_video(self):
        ids, _ = self.run_show([episode('Morality and Economics')], [
            video('ccccccccccc', 'Morality and Economics [CLIP]'), video('ddddddddddd', 'Morality and Economics')])
        self.assertEqual(ids, ['ddddddddddd'])

    def test_a_stored_clip_gives_way_to_the_full_video(self):
        for mark in ('[CLIP]', '[Clip]', '(clip)'):
            with self.subTest(mark):
                clip = f'Economic Update: Morality & Economics {mark}'
                ids, _ = self.run_show([episode('Morality and Economics', 'ccccccccccc', clip)], [
                    video('ccccccccccc', clip), video('ddddddddddd', 'Economic Update: Morality & Economics')])
                self.assertEqual(ids, ['ddddddddddd'])
                self.assertEqual(self.after[0]['youtube_url'], 'https://www.youtube.com/watch?v=ddddddddddd')
                self.assertEqual(self.after[0]['youtube_name'], 'Economic Update: Morality & Economics')

    def test_a_stored_clip_stays_when_no_full_video_is_sure(self):
        self.confirm({'https://example.libsyn.com/other': ('eeeeeeeeeee', 'Fear')})
        cases = {
            'two full videos': ([video('ddddddddddd', 'Fear'), video('fffffffffff', 'Economic Update: Fear')], None),
            'only another clip': ([video('ddddddddddd', 'Economic Update: Fear [CLIP]')], None),
            'neither': ([video('ddddddddddd', 'Fear and More')], None),
            'confirmed for another episode': ([video('eeeeeeeeeee', 'Fear')], None),
            'no download': ([], 'no network'),
        }
        for name, (playlist, error) in cases.items():
            with self.subTest(name):
                ids, _ = self.run_show([episode('Fear', 'ccccccccccc', 'Fear [CLIP]')], playlist, error)
                self.assertEqual(ids, ['ccccccccccc'])

    def test_a_confirmed_clip_stays(self):
        link = 'https://example.libsyn.com/one'
        for confirmed_id in ('ccccccccccc', 'not an id'):
            with self.subTest(confirmed_id):
                self.confirm({link: (confirmed_id, 'Fear [CLIP]')})
                ids, _ = self.run_show([episode('Fear', 'ccccccccccc', 'Fear [CLIP]', link)], [video('ddddddddddd', 'Fear')])
                self.assertEqual(ids, ['ccccccccccc'])

    def test_a_stored_full_video_is_not_exchanged(self):
        ids, _ = self.run_show([episode('Fear', 'ccccccccccc', 'Fear'), episode('New')], [video('ddddddddddd', 'Fear')])
        self.assertEqual(ids, ['ccccccccccc', ''])

    def test_two_full_videos_with_one_title_leave_the_episode_empty(self):
        ids, _ = self.run_show([episode('Inflation and Labor Shortage')], [
            video('ccccccccccc', 'Inflation and Labor Shortage'), video('ddddddddddd', 'Inflation & Labor Shortage')])
        self.assertEqual(ids, [''])

    def test_two_titles_without_a_word_do_not_match(self):
        ids, _ = self.run_show([episode('???')], [video('ccccccccccc', '!!!')])
        self.assertEqual(ids, [''])

    def test_a_confirmed_pair_wins_over_an_equal_title(self):
        self.confirm({'https://example.libsyn.com/2018': ('yioV28rsO3U', 'We Can Do Better Than Capitalism')})
        ids, _ = self.run_show(
            [episode('Doing Better Than Capitalism', 'ccccccccccc', 'Doing Better Than Capitalism', 'https://example.libsyn.com/2018'),
             episode('We Can Do Better Than Capitalism', link='https://example.libsyn.com/2016')],
            [video('yioV28rsO3U', 'We Can Do Better Than Capitalism')])
        self.assertEqual(ids, ['yioV28rsO3U', ''])
        self.assertEqual(self.after[0]['youtube_url'], 'https://www.youtube.com/watch?v=yioV28rsO3U')
        self.assertEqual(self.after[0]['youtube_name'], 'We Can Do Better Than Capitalism')

    def test_an_id_that_is_not_a_video_id_is_never_stored(self):
        bad = 'x" onclick="y'
        self.confirm({'https://example.libsyn.com/bad': (bad, 'Confirmed')})
        ids, _ = self.run_show([episode('Fear'), episode('Other', link='https://example.libsyn.com/bad')], [video(bad, 'Fear')])
        self.assertEqual(ids, ['', ''])

    def test_titles_and_errors_cannot_give_the_log_a_command(self):
        nasty = 'A\n::error::x ##[error]y'
        _, wrong = self.run_show([episode(nasty, 'ccccccccccc', nasty + ' B')], [])
        _, failed = self.run_show([episode('New')], [], error=nasty)
        for out in (wrong, failed):
            self.assertIn('error', out)
            self.assertNotIn('##[', out)
            self.assertFalse([line for line in out.splitlines() if line.lstrip().startswith('::')], out)

    def test_the_file_is_written_in_the_form_the_scraper_uses(self):
        self.run_show([episode('Women’s Work')], [video('ccccccccccc', 'Women’s Work')])
        self.assertEqual(self.after[0]['youtube_id'], 'ccccccccccc')
        self.assertIn('Women’s', self.file().read_text(encoding='utf-8'))

    def test_a_failed_save_leaves_the_old_file(self):
        self.store([episode('Fear')])
        before = self.file().read_bytes()
        with self.assertRaises(UnicodeEncodeError):
            matcher.save_episodes(self.file(), [episode('Doom'), {**episode('Dread'), 'title': '\ud800'}])
        self.assertEqual(self.file().read_bytes(), before)

    def ids(self):
        return [e['youtube_id'] for e in json.loads(self.file().read_text(encoding='utf-8'))]

    def warnings(self, run):
        return [line for line in run.stdout.splitlines() if line.startswith('::warning::')]

    def test_a_broken_list_changes_nothing(self):
        stored = [episode('Dread', 'ccccccccccc', 'Fear'), episode('New')]
        for text in ('{"https://example.libsyn.com/a": {"video": "ccccccccccc"},}', '[]', None):
            with self.subTest(text):
                self.store(stored)
                file = self.root / 'confirmed_videos.json'
                file.unlink(missing_ok=True) if text is None else file.write_text(text, encoding='utf-8')
                nightly = self.run_script(playlist=[video('ddddddddddd', 'New')])
                self.assertEqual(nightly.returncode, 0, nightly.stderr)
                self.assertEqual(self.ids(), ['ccccccccccc', ''])
                self.assertEqual(len(self.warnings(nightly)), 1, nightly.stdout)
                check = self.run_script('--check')
                self.assertEqual((check.returncode, check.stdout.splitlines()[-1:]), (1, ['check: 1 problems']), check.stderr)

    def test_a_bad_entry_leaves_its_episode_alone(self):
        link = 'https://example.libsyn.com/one'
        for entry in ({'video_title': 'Fear'}, {'video': 'too-short'}, {'video': None}, 'ccccccccccc'):
            with self.subTest(entry):
                (self.root / 'confirmed_videos.json').write_text(json.dumps({link: entry}), encoding='utf-8')
                self.store([episode('Dread', 'ccccccccccc', 'Fear', link), episode('Doom', 'ddddddddddd', 'Gloom'), episode('New')])
                nightly = self.run_script(playlist=[video('eeeeeeeeeee', 'New')])
                self.assertEqual(nightly.returncode, 0, nightly.stderr)
                self.assertEqual(self.ids(), ['ccccccccccc', '', 'eeeeeeeeeee'])
                self.assertEqual(len(self.warnings(nightly)), 1, nightly.stdout)
                check = self.run_script('--check')
                self.assertEqual((check.returncode, check.stdout.splitlines()[-1:]), (1, ['check: 1 problems']), check.stderr)

    def broken_title(self, link):
        return f'confirmed_videos.json: "video_title" cannot be written as UTF-8 for "{link}"'

    def test_a_confirmed_title_that_cannot_be_written_is_a_mistake(self):
        link = 'https://example.libsyn.com/one'
        cases = {
            'ddddddddddd': self.broken_title(link),
            '': self.broken_title(link),
            'too-short': f'confirmed_videos.json: "video" is not a video id for "{link}"',
        }
        for video_id, line in cases.items():
            with self.subTest(video_id):
                self.confirm({link: (video_id, 'Fear \ud800')})
                self.store([episode('Dread', 'ccccccccccc', 'Fear', link), episode('New')])
                check = self.run_script('--check')
                self.assertEqual((check.returncode, check.stdout.splitlines()), (1, [line, 'check: 1 problems']), check.stderr)
                nightly = self.run_script(playlist=[video('eeeeeeeeeee', 'New')])
                self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, ['::warning::' + line]), nightly.stderr)
                self.assertEqual(self.ids(), ['ccccccccccc', 'eeeeeeeeeee'])

    def test_a_video_with_a_broken_confirmed_title_stays_taken(self):
        link = 'https://example.libsyn.com/2018'
        self.confirm({link: ('ccccccccccc', '\ud800')})
        self.store([episode('Doing Better', link=link), episode('We Can Do Better')])
        nightly = self.run_script(playlist=[video('ccccccccccc', 'We Can Do Better')])
        self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, ['::warning::' + self.broken_title(link)]), nightly.stderr)
        self.assertEqual(self.ids(), ['', ''])

    def test_a_shared_video_with_a_broken_confirmed_title_is_one_mistake(self):
        a, b = 'https://example.libsyn.com/a', 'https://example.libsyn.com/b'
        self.confirm({a: ('ccccccccccc', 'Three Kinds'), b: ('ccccccccccc', '\ud800')})
        self.store([episode('3 Kinds', 'ccccccccccc', 'Three Kinds', a), episode('Three Sorts', 'ccccccccccc', 'Three Kinds', b)])
        check = self.run_script('--check')
        self.assertEqual((check.returncode, check.stdout.splitlines()), (1, [self.broken_title(b), 'check: 1 problems']), check.stderr)

    def test_a_broken_confirmed_title_cannot_give_the_log_a_command(self):
        self.confirm({'A\n::error::x ##[error]y \ud800': ('ccccccccccc', '\ud800')})
        self.store([episode('New')])
        nightly = self.run_script()
        # The second one: no episode has this link.
        self.assertEqual((nightly.returncode, len(self.warnings(nightly))), (0, 2), nightly.stdout + nightly.stderr)
        self.assertNotIn('##[', nightly.stdout)
        self.assertFalse([line for line in nightly.stdout.splitlines() if line.lstrip().startswith('::error')], nightly.stdout)

    def test_a_playlist_title_that_cannot_be_written_is_left_out(self):
        self.store([episode('Fear'), episode('New')])
        nightly = self.run_script(playlist=[video('ddddddddddd', 'Fear \ud800'), video('eeeeeeeeeee', 'New')])
        self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, []), nightly.stderr)
        self.assertEqual(self.ids(), ['', 'eeeeeeeeeee'])

    def test_a_pair_without_a_title_is_used(self):
        link = 'https://example.libsyn.com/one'
        (self.root / 'confirmed_videos.json').write_text(json.dumps({link: {'video': 'ccccccccccc'}}), encoding='utf-8')
        self.store([episode('Dread', link=link)])
        nightly = self.run_script()
        self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, []), nightly.stderr)
        self.assertEqual(self.ids(), ['ccccccccccc'])

    def test_an_empty_video_means_none(self):
        link = 'https://example.libsyn.com/one'
        self.confirm({link: ('', '')})
        self.store([episode('Fear', 'ccccccccccc', 'Fear', link), episode('New')])
        nightly = self.run_script(playlist=[video('ccccccccccc', 'Fear')])
        self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, []), nightly.stderr)
        self.assertEqual(self.ids(), ['', ''])

    def test_a_confirmed_link_without_an_episode_is_reported(self):
        link, typo = 'https://example.libsyn.com/one', 'https://example.libsyn.com/onne'
        for video_id, mistakes in (('ddddddddddd', 1), ('', 1), ('not an id', 2)):
            with self.subTest(video_id):
                self.confirm({link: ('ccccccccccc', 'Fear'), typo: (video_id, 'Gloom')})
                self.store([episode('Dread', 'ccccccccccc', 'Fear', link), episode('New')])
                check = self.run_script('--check')
                self.assertEqual((check.returncode, check.stdout.splitlines()[-1:]), (1, [f'check: {mistakes} problems']), check.stderr)
                nightly = self.run_script()
                self.assertEqual(nightly.returncode, 0, nightly.stderr)
                self.assertEqual(self.ids(), ['ccccccccccc', ''])
                for lines in (check.stdout.splitlines()[:-1], self.warnings(nightly)):
                    self.assertEqual(len(lines), mistakes, lines)
                    self.assertTrue(all(f'"{typo}"' in line for line in lines), lines)
                    self.assertEqual(sum('matches no episode' in line for line in lines), 1, lines)

    def test_a_confirmed_link_may_be_in_any_show(self):
        links = {show: f'https://example.libsyn.com/{show}' for show in matcher.SHOWS}
        self.confirm({link: ('ccccccccccc', 'Fear') for link in links.values()})
        for show, link in links.items():
            self.store([episode('Dread', 'ccccccccccc', 'Fear', link)], show)
        check = self.run_script('--check')
        self.assertEqual((check.returncode, check.stdout.splitlines()), (0, ['check: 0 problems']), check.stderr)
        nightly = self.run_script()
        self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, []), nightly.stderr)

    def test_a_confirmed_link_cannot_give_the_log_a_command(self):
        self.confirm({'A\n::error::x ##[error]y': ('ccccccccccc', 'Fear')})
        self.store([episode('New')])
        nightly = self.run_script()
        self.assertEqual((nightly.returncode, len(self.warnings(nightly))), (0, 1), nightly.stdout)
        self.assertIn('::error::x', self.warnings(nightly)[0])
        self.assertNotIn('##[', nightly.stdout)
        self.assertFalse([line for line in nightly.stdout.splitlines() if line.lstrip().startswith('::error')], nightly.stdout)

    def spoil(self, text, show=SHOW):
        self.store([], show)
        self.file(show).write_text(text, encoding='utf-8')

    def unreadable(self, reason, show=SHOW):
        return f'{show}: the episode data cannot be read, so its videos were not changed: {reason}'

    def test_a_spoiled_episode_file_is_reported_and_its_show_skipped(self):
        good, cut_off = episode('Fear'), '[{"title": "Fear",'
        stored = episode('Fear', 'ccccccccccc', 'Fear')
        with self.assertRaises(ValueError) as broken:
            json.loads(cut_off)
        cases = {
            '{}': 'expected a list of episodes',
            'null': 'expected a list of episodes',
            '[null]': 'entry 1 of 1 is not an object',
            '[7]': 'entry 1 of 1 is not an object',
            '[[]]': 'entry 1 of 1 is not an object',
            json.dumps([good, None]): 'entry 2 of 2 is not an object',
            json.dumps([good, {**good, 'libsyn_link': ['a']}]): 'the libsyn_link of entry 2 of 2 is not text',
            json.dumps([{**good, 'libsyn_link': None}]): 'the libsyn_link of entry 1 of 1 is not text',
            json.dumps([good, {**stored, 'youtube_id': ['a']}]): 'the youtube_id of entry 2 of 2 is not text',
            json.dumps([{**stored, 'youtube_id': None}]): 'the youtube_id of entry 1 of 1 is not text',
            json.dumps([{**stored, 'youtube_id': 7}]): 'the youtube_id of entry 1 of 1 is not text',
            json.dumps([{**stored, 'title': None}]): 'the title of entry 1 of 1 is not text',
            json.dumps([{**good, 'title': None}]): 'the title of entry 1 of 1 is not text',
            json.dumps([good, {**good, 'title': 7}]): 'the title of entry 2 of 2 is not text',
            json.dumps([{**stored, 'youtube_name': None}]): 'the youtube_name of entry 1 of 1 is not text',
            json.dumps([good, {**stored, 'title': '\ud800'}]): 'the "title" of entry 2 of 2 cannot be written as UTF-8',
            json.dumps([{**good, 'description': 'a \ud800 b'}]): 'the "description" of entry 1 of 1 cannot be written as UTF-8',
            json.dumps([{**good, 'extra': ['a', '\ud800']}]): 'the "extra" of entry 1 of 1 cannot be written as UTF-8',
            json.dumps([{**good, 'A\n::error::x ##[error]\ud800': ''}]):
                r'the "A\n::error::x ## [error]\ud800" of entry 1 of 1 cannot be written as UTF-8',
            cut_off: json.dumps(str(broken.exception)),
        }
        other = 'ask-prof-wolff'
        # The show's confirmed links cannot be looked up, so they are not reported as matching no episode.
        self.confirm({'https://example.libsyn.com/one': ('ccccccccccc', 'Fear')})
        for text, reason in cases.items():
            with self.subTest(text):
                self.spoil(text)
                self.store([episode('Doom')], other)
                check = self.run_script('--check')
                self.assertEqual((check.returncode, check.stdout.splitlines()), (1, [self.unreadable(reason), 'check: 1 problems']), check.stderr)
                nightly = self.run_script(playlist=[video('ddddddddddd', 'Doom')])
                self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, ['::warning::' + self.unreadable(reason)]), nightly.stderr)
                self.assertEqual(self.file().read_text(encoding='utf-8'), text)
                self.assertEqual(json.loads(self.file(other).read_text(encoding='utf-8'))[0]['youtube_id'], 'ddddddddddd')

    def test_every_spoiled_show_is_reported(self):
        self.spoil('[null]')
        self.spoil('{}', 'capitalism-hits-home')
        self.store([episode('Fear', 'ccccccccccc', 'Fear'), episode('Doom', 'ccccccccccc', 'Doom')], 'ask-prof-wolff')
        lines = [
            self.unreadable('entry 1 of 1 is not an object'),
            self.unreadable('expected a list of episodes', 'capitalism-hits-home'),
            'ask-prof-wolff: video "ccccccccccc" is on different episodes: "Fear", "Doom"',
        ]
        check = self.run_script('--check')
        self.assertEqual((check.returncode, check.stdout.splitlines()), (1, [*lines, 'check: 3 problems']), check.stderr)
        nightly = self.run_script()
        self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, ['::warning::' + line for line in lines]), nightly.stderr)

    def test_a_broken_list_and_a_spoiled_show_together(self):
        (self.root / 'confirmed_videos.json').write_text('[]', encoding='utf-8')
        self.spoil('[{"title": "Fear",')
        check = self.run_script('--check')
        self.assertEqual((check.returncode, check.stdout.splitlines()[-1:]), (1, ['check: 1 problems']), check.stderr)
        nightly = self.run_script()
        self.assertEqual((nightly.returncode, len(self.warnings(nightly))), (0, 1), nightly.stderr)
        self.assertIn('confirmed_videos.json cannot be read', self.warnings(nightly)[0])

    def test_an_episode_without_a_link_is_used(self):
        entry = episode('Fear')
        del entry['libsyn_link']
        self.store([entry])
        check = self.run_script('--check')
        self.assertEqual((check.returncode, check.stdout.splitlines()), (0, ['check: 0 problems']), check.stderr)
        nightly = self.run_script(playlist=[video('ccccccccccc', 'Fear')])
        self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, []), nightly.stderr)
        self.assertEqual(self.ids(), ['ccccccccccc'])

    def test_a_missing_field_is_used_as_an_empty_one(self):
        ids_afterwards = {'title': '', 'youtube_id': 'ddddddddddd', 'youtube_name': 'ddddddddddd'}
        for field, video_id in ids_afterwards.items():
            with self.subTest(field):
                entry = episode('Fear', 'ccccccccccc', 'Fear')
                del entry[field]
                self.store([entry])
                check = self.run_script('--check')
                self.assertEqual((check.returncode, check.stdout.splitlines()), (0, ['check: 0 problems']), check.stderr)
                nightly = self.run_script(playlist=[video('ddddddddddd', 'Fear')])
                self.assertEqual((nightly.returncode, self.warnings(nightly)), (0, []), nightly.stderr)
                self.assertEqual(self.ids(), [video_id])

    def test_the_script_reports_two_titles_with_one_video(self):
        shared = 'https://example.libsyn.com/one'
        self.confirm({shared: ('ccccccccccc', 'Fear')})
        # The second entry got the video before the first was confirmed.
        self.store([episode('Dread', 'ccccccccccc', 'Fear', shared), episode('Fear', 'ccccccccccc', 'Fear')])
        before = self.file().read_bytes()

        check = self.run_script('--check')
        self.assertEqual((check.returncode, check.stdout.splitlines()[-1]), (1, 'check: 1 problems'), check.stderr)
        self.assertEqual(self.file().read_bytes(), before)

        nightly = self.run_script()
        self.assertEqual(nightly.returncode, 0, nightly.stderr)
        self.assertEqual(sum(line.startswith('::warning::') for line in nightly.stdout.splitlines()), 1, nightly.stdout)
        after = self.file().read_bytes()
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.file().read_bytes(), after)

    def test_the_script_lets_reairings_and_confirmed_pairs_share_a_video(self):
        a, b = 'https://example.libsyn.com/a', 'https://example.libsyn.com/b'
        self.confirm({a: ('ccccccccccc', 'Three Kinds'), b: ('ccccccccccc', 'Three Kinds')})
        self.store([
            episode('3 Kinds', 'ccccccccccc', 'Three Kinds', a), episode('The Three Kinds (Repeat)', 'ccccccccccc', 'Three Kinds', b),
            episode('Fascism', 'ddddddddddd', 'Fascism', 'https://example.libsyn.com/c'),
            episode('Fascism [REPEAT]', 'ddddddddddd', 'Fascism', 'https://example.libsyn.com/d')])
        check = self.run_script('--check')
        self.assertEqual((check.returncode, check.stdout.splitlines()[-1]), (0, 'check: 0 problems'), check.stderr)


if __name__ == '__main__':
    unittest.main()
