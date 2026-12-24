#!/usr/bin/env python3
"""
Gives each episode its YouTube video, when it is sure which one that is.

An episode gets a video when both titles are equal once spelling is evened out (title_key). A
similarity score cannot decide this: "Capitalism's Crimes" is closer to "Capitalism's Craziness"
than some episodes are to their own video. Stored videos are judged by the same rule on every
run, and one that fails it is taken away: no video is better than another episode's. A stored clip
is kept until the same rule is sure of a full video, or for good if confirmed_videos.json names it.

confirmed_videos.json holds the pairs a person has checked, for titles that are worded
differently. To add one, use the episode's libsyn_link as the key:

    "https://...libsyn.com/...": {"video": "<id>", "video_title": "<on YouTube>", "episode": "<title>"}

"video" is what counts; the two titles are there so that a reader can judge the pair. An empty
"video" means that the episode has none, for one that shares its title with another programme.
A mistake in the file never stops the run: it is reported, and what it concerns stays as it is.
A link that matches no episode is reported too: it is mistyped, its episode has left the podcast
feed, or its show has no episodes.json.

An episodes.json of the wrong shape is reported and its show left as it is; the scraper writes the
file anew when it gets the show's feed.

    python3 youtube_matcher_fast.py            match, and warn about doubtful videos
    python3 youtube_matcher_fast.py --check    only report them; exit 1 when there are any
"""

import json
import csv
import sys
import subprocess
from pathlib import Path
import re
from datetime import datetime, timedelta

SHOWS = [
    'economic-update',
    'capitalism-hits-home',
    'global-capitalism',
    'the-dialectic-at-work',
    'ask-prof-wolff',
]

YOUTUBE_PLAYLISTS = {
    'economic-update': 'https://www.youtube.com/playlist?list=PLPJpiw1WYdTMLIyASxEheOVjl1vKkajYj',
    'capitalism-hits-home': 'https://www.youtube.com/playlist?list=PLPJpiw1WYdTNYvke-gNRdml1Z2lwz0iEH',
    'global-capitalism': 'https://www.youtube.com/playlist?list=PLPJpiw1WYdTO6IoZ3VaDrQt-RJZsbG6nB',
    'the-dialectic-at-work': 'https://www.youtube.com/playlist?list=PLPJpiw1WYdTNjEmBz7JTKH9Dnfi3sWvfr',
    'ask-prof-wolff': 'https://www.youtube.com/playlist?list=PLPJpiw1WYdTPtnI9V-LaYVR97rmcCcFCQ',
}

CONFIRMED_FILE = 'confirmed_videos.json'
VIDEO_ID = re.compile(r'[A-Za-z0-9_-]{11}')
TEXT_FIELDS = ('libsyn_link', 'title', 'youtube_id', 'youtube_name')

SHOW_NAME = re.compile(
    r'^\s*(economic (update|udpate)|capitalism hits home|global capitalism( with richard d wolff)?'
    r'|(the )?dialectic at work|ask prof wolff( live)?)\s*:[\s:]*')
# Marks that do not make it another programme: a clip, a re-airing, a season number, a date.
# is_clip reads the clip mark too: a new way to write it goes into both.
MARK = re.compile(r'[\[(](clip|repeat|full episode|s\d+ ?e\d+|\d{4} ?\d\d ?\d\d)[\])]')

def quoted(text):
    """Feed and YouTube text for the Action's log: one line, and nothing GitHub reads as a command"""
    return json.dumps(str(text)).replace('##[', '## [')

def can_be_written(value):
    """Whether UTF-8 can write this value from a JSON file; half of a surrogate pair ("\\ud800") it cannot"""
    try:
        json.dumps(value, ensure_ascii=False).encode('utf-8')
        return True
    except UnicodeEncodeError:
        return False

def load_cache():
    """Load cached YouTube matches"""
    if Path(CACHE_FILE).exists():
        try:
            with open(CACHE_FILE, 'r') as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_cache(cache):
    """Save YouTube match cache"""
    with open(CACHE_FILE, 'w') as f:
        json.dump(cache, f)

def fetch_playlist_videos(playlist_url):
    """Fetch all videos from YouTube playlist"""
    try:
        import yt_dlp
    except ImportError:
        print("Installing yt-dlp...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "yt-dlp", "-q"])
        import yt_dlp
    
    videos = []
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'extract_flat': 'in_playlist',
        'socket_timeout': 10,
    }
    
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(playlist_url, download=False)
            if 'entries' in info:
                for entry in info['entries']:
                    if entry and VIDEO_ID.fullmatch(entry.get('id') or '') and can_be_written(entry.get('title')):
                        videos.append({'title': entry.get('title') or '', 'video_id': entry['id']})
    except Exception as e:
        print(f"⚠️  Error fetching playlist: {quoted(e)}")
    
    return videos

def title_key(title):
    """The title with spelling evened out; two titles agree when their keys are equal"""
    title = re.sub(r"[.'\u2019]", '', title.lower())
    title = MARK.sub('', SHOW_NAME.sub('', title))
    title = title.replace('&', ' and ').replace('w/', 'with ')
    title = re.sub(r'\b(vs|v)\b', 'versus', title)
    title = re.sub(r'\bco-(ops?)\b', r'co\1', title)
    return ' '.join(re.sub(r'[^\w\s]', ' ', title).split())

def titles_agree(a, b):
    return title_key(a) != '' and title_key(a) == title_key(b)

def is_clip(title):
    return re.search(r'[\[(]clip[\])]', title.lower()) is not None

def load_confirmed():
    """The pairs a person has checked, and a line for each mistake in the file.

    {libsyn_link: (video id or '', title)}, with None for an entry that makes no sense. A title of
    None is one that cannot be stored: the episode stays as it is, but the video is still confirmed,
    so that no other episode gets it. The whole answer is None when the file cannot be read: taking
    it for an empty list would strip the episodes that depend on it of their videos.
    """
    try:
        with open(CONFIRMED_FILE, 'r', encoding='utf-8') as f:
            entries = dict(json.load(f).items())
    except (OSError, ValueError, AttributeError) as e:
        return None, [f"{CONFIRMED_FILE} cannot be read, so no video was changed: {quoted(e)}"]
    pairs, mistakes = {}, []
    for link, entry in entries.items():
        video_id = entry.get('video') if isinstance(entry, dict) else None
        if isinstance(video_id, str) and (video_id == '' or VIDEO_ID.fullmatch(video_id)):
            title = str(entry.get('video_title') or '')
            if can_be_written(title):
                pairs[link] = (video_id, title if video_id else '')
            else:
                pairs[link] = (video_id, None)
                mistakes.append(f"{CONFIRMED_FILE}: \"video_title\" cannot be written as UTF-8 for {quoted(link)}")
        else:
            pairs[link] = None
            mistakes.append(f"{CONFIRMED_FILE}: \"video\" is not a video id for {quoted(link)}")
    return pairs, mistakes

def set_video(ep, video_id, title):
    """Store a video, or none when the id is empty. Returns whether anything changed."""
    new = {
        'youtube_url': f'https://www.youtube.com/watch?v={video_id}' if video_id else '',
        'youtube_id': video_id,
        'youtube_name': title,
    }
    changed = any(ep.get(key) != value for key, value in new.items())
    ep.update(new)
    return changed

def correct_stored(episodes, confirmed):
    """Put confirmed videos in place and take away the ones that are not sure. Returns how many changed."""
    changed = 0
    for ep in episodes:
        link = ep.get('libsyn_link')
        if link in confirmed:
            if confirmed[link] and confirmed[link][1] is not None:
                changed += set_video(ep, *confirmed[link])
        elif ep.get('youtube_id') and not titles_agree(ep.get('title', ''), ep.get('youtube_name', '')):
            print(f"  took {quoted(ep.get('youtube_name', ''))} away from {quoted(ep.get('title', ''))}")
            changed += set_video(ep, '', '')
    return changed

def sure_match(title, videos):
    """The one video with this title. A clip counts only when there is no full video; two full ones are not sure."""
    found = {v['video_id']: v for v in videos if titles_agree(title, v['title'])}
    full = [v for v in found.values() if not is_clip(v['title'])]
    candidates = full or list(found.values())
    return candidates[0] if len(candidates) == 1 else None

def find_problems(episodes, confirmed):
    """Video ids on episodes with different titles, unless a person confirmed each of them"""
    users = {}
    for ep in episodes:
        if ep.get('youtube_id'):
            users.setdefault(ep['youtube_id'], []).append(ep)
    return {
        video_id: eps for video_id, eps in users.items()
        if len({title_key(ep.get('title', '')) for ep in eps}) > 1
        and not all((confirmed.get(ep.get('libsyn_link')) or [''])[0] == video_id for ep in eps)
    }

def read_episodes(json_file):
    """The episodes in the file and None, or None and why they cannot be used"""
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            episodes = json.load(f)
    except ValueError as e:
        return None, quoted(e)
    if not isinstance(episodes, list):
        return None, 'expected a list of episodes'
    for number, ep in enumerate(episodes, 1):
        if not isinstance(ep, dict):
            return None, f'entry {number} of {len(episodes)} is not an object'
        for field in TEXT_FIELDS:
            if not isinstance(ep.get(field, ''), str):
                return None, f'the {field} of entry {number} of {len(episodes)} is not text'
        # Every field, also one that is not used here: save_episodes writes the whole entry.
        for field, value in ep.items():
            try:
                json.dumps({field: value}, ensure_ascii=False).encode('utf-8')
            except UnicodeEncodeError:
                return None, f'the {quoted(field)} of entry {number} of {len(episodes)} cannot be written as UTF-8'
    return episodes, None

def report_problems(prefix):
    """Print one line per mistake in the confirmed list, per show whose episodes cannot be read and
    per doubtful video. Returns how many there are."""
    confirmed, mistakes = load_confirmed()
    for mistake in mistakes:
        print(f"{prefix}{mistake}")
    count = len(mistakes)
    if confirmed is None:
        return count
    links = set()
    all_read = True
    for show in SHOWS:
        json_file = Path(f'shows/{show}/data/episodes.json')
        if not json_file.exists():
            continue
        episodes, mistake = read_episodes(json_file)
        if mistake:
            print(f"{prefix}{show}: the episode data cannot be read, so its videos were not changed: {mistake}")
            count += 1
            all_read = False
            continue
        links.update(ep.get('libsyn_link') for ep in episodes)
        problems = find_problems(episodes, confirmed)
        for video_id, eps in problems.items():
            titles = ', '.join(quoted(ep.get('title', '')) for ep in eps)
            print(f"{prefix}{show}: video {quoted(video_id)} is on different episodes: {titles}")
        count += len(problems)
    if not all_read:
        return count  # a confirmed link may belong to an episode that could not be read
    for link in confirmed:
        if link not in links:
            print(f"{prefix}{CONFIRMED_FILE}: {quoted(link)} matches no episode")
            count += 1
    return count

def save_episodes(json_file, episodes):
    """Save in the form scraper_multi.py uses, so that a night without news leaves no difference in Git"""
    # Opening the file empties it, so the text is encoded first: when that fails, the old file stays.
    data = json.dumps(episodes, indent=2, ensure_ascii=False).encode('utf-8')
    Path(json_file).write_bytes(data)

def process_show(show_name):
    """Process one show - match episodes from official playlist"""
    print(f"\nProcessing {show_name}...")

    json_file = Path(f'shows/{show_name}/data/episodes.json')
    if not json_file.exists():
        print("❌ File not found")
        return

    # report_problems prints the mistakes, after all shows; without a confirmed list, only that one.
    episodes, mistake = read_episodes(json_file)
    if mistake:
        print("❌ The episode data cannot be read, nothing changed")
        return
    confirmed, _ = load_confirmed()
    if confirmed is None:
        print("❌ The confirmed list cannot be read, nothing changed")
        return

    # Before the download, so that a wrong video goes even when YouTube does not answer.
    corrected = correct_stored(episodes, confirmed)
    if corrected:
        save_episodes(json_file, episodes)
        print(f"  Corrected {corrected} stored videos")

    missing = [ep for ep in episodes if not ep.get('youtube_id') and ep.get('libsyn_link') not in confirmed]
    clips = [ep for ep in episodes if ep.get('youtube_id') and is_clip(ep.get('youtube_name', ''))
             and ep.get('libsyn_link') not in confirmed]
    if not missing and not clips:
        print("✓ No episode needs a video")
        return

    print(f"  {len(missing)} episodes without a video, {len(clips)} with a clip, fetching playlist...")
    videos = fetch_playlist_videos(YOUTUBE_PLAYLISTS[show_name])
    if not videos:
        print("❌ Could not fetch playlist videos")
        return
    print(f"  Fetched {len(videos)} videos from playlist")

    taken = {pair[0] for pair in confirmed.values() if pair}
    free = [v for v in videos if v['video_id'] not in taken]
    matched = 0
    for ep in missing:
        match = sure_match(ep.get('title', ''), free)
        if match:
            matched += set_video(ep, match['video_id'], match['title'])
    print(f"  ✓ Matched {matched}/{len(missing)}")
    exchanged = 0
    for ep in clips:
        match = sure_match(ep.get('title', ''), free)
        # Without a full video, sure_match answers with a clip.
        if match and not is_clip(match['title']):
            print(f"  Exchanged clip {quoted(ep['youtube_id'])} for {quoted(match['video_id'])}")
            exchanged += set_video(ep, match['video_id'], match['title'])
    if matched or exchanged:
        save_episodes(json_file, episodes)

if __name__ == '__main__':
    if '--check' in sys.argv[1:]:
        problems = report_problems('')
        print(f"check: {problems} problems")
        sys.exit(1 if problems else 0)

    print("=" * 50)
    print("Fast YouTube Matcher")
    print("=" * 50)
    
    for show in SHOWS:
        process_show(show)
    report_problems('::warning::')

    print("\n" + "=" * 50)
    print("✓ Complete!")
    print("=" * 50)
