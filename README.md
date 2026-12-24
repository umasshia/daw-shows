# daw-shows

The episodes of Democracy at Work's five podcasts as JSON, updated every night. The website ([daw-site](https://github.com/umasshia/daw-site)) downloads the files from the `main` branch each time it is built.

## Shows

| Folder in `shows/` | Podcast |
|---|---|
| `economic-update` | Economic Update |
| `capitalism-hits-home` | Capitalism Hits Home |
| `global-capitalism` | Global Capitalism |
| `the-dialectic-at-work` | The Dialectic at Work |
| `ask-prof-wolff` | Ask Prof Wolff |

The website finds a show by its folder name and uses the same name in the show's address, so do not rename a folder.

## Files

| File | What it is |
|---|---|
| `scraper_multi.py` | Downloads the five podcast feeds and writes each show's episodes |
| `youtube_matcher_fast.py` | Gives each episode its YouTube video, when it is sure which one that is |
| `confirmed_videos.json` | Episodes and videos that a person has paired, for titles that are worded differently |
| `.github/workflows/update-episodes.yml` | The nightly job |
| `test_scraper_multi.py`, `test_youtube_matcher_fast.py` | The tests |

In `shows/<show>/data/`:

| File | What it is |
|---|---|
| `episodes.json` | The show's episodes, the file the website reads |
| `metadata.txt` | The number of episodes and the time of the last update |

Left over from an earlier version, and used by nothing here: `youtube_matcher_multi.py`, `fetch_all_playlists.py`, and in `shows/economic-update/data/` the files `youtube_matches.json` and `unmatched_videos.json`.

## What happens every night

The nightly job starts at 05:10 UTC, which is 00:10 in New York in winter and 01:10 in summer. It can also be started by hand: Actions, "Update Episodes Daily", "Run workflow".

1. `scraper_multi.py` downloads the feeds and writes the episode files. When a feed cannot be downloaded, that show keeps the episodes it had.
2. `youtube_matcher_fast.py` looks for the videos that are missing. It warns about mistakes in `confirmed_videos.json` and about videos that look wrong.
3. The job commits what changed to `main`.
4. A second job asks Cloudflare to rebuild the website and its preview. It does this even when the update failed. The two addresses it calls are the repository secrets `CF_HOOK_PUBLIC` and `CF_HOOK_PREVIEW`.

Both scripts carry on after a failed download, so a green run does not prove that every show was updated. The log does: it has one "Saved to shows/" line per show from the scraper, and no "Could not fetch playlist videos" line from the matcher.

Do not push to `main` while the job runs. Its own push can fail then, and the new episodes wait for the next run.

## Episode fields

Every value is text.

| Field | What it holds |
|---|---|
| `title` | Title in the podcast feed |
| `author` | Author in the feed, or empty |
| `episode` | Episode number, from the feed or from a mark like S2E24 in the title; `?` when neither has it |
| `season` | Season number, found the same way; `?` when unknown |
| `episode_type` | The feed's own word, such as `full` or `bonus` |
| `description` | The whole description as plain text, with a blank line between paragraphs |
| `pub_date` | Publication date as the feed writes it |
| `duration` | Length as the feed writes it |
| `libsyn_link` | The episode's page on Libsyn; the scripts recognise an episode by it |
| `image_url` | Always empty |
| `youtube_url` | Address of the video, empty when there is no sure one |
| `youtube_id` | The video's id on YouTube, or empty |
| `youtube_name` | The video's title on YouTube, or empty |
| `scraped_date` | When the scraper first saw the episode |

An episode that is taken out of the podcast feed also leaves `episodes.json` at the next update.

## Correcting something

- A wrong or missing video: add the episode to `confirmed_videos.json`. The text at the top of `youtube_matcher_fast.py` shows the form and explains how videos are matched. Running the matcher with `--check` finds mistakes in the file, but changes nothing. The episode gets its video the next time the matcher runs without `--check`, which happens at night once the change is on `main`. Until then `--check` can still report the old video.
- A title, description, date or anything else that comes from the feed: correct it in Libsyn. A change made here is overwritten the next time the feed is downloaded.

## Running it

It needs Python 3 and yt-dlp, which only the matcher uses. The nightly job runs on Python 3.10.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install yt-dlp
python3 scraper_multi.py                  # all five shows
python3 scraper_multi.py ask-prof-wolff   # one show
python3 youtube_matcher_fast.py           # find videos
python3 youtube_matcher_fast.py --check   # only report problems
python3 -m unittest                       # the tests
```

The scraper, and the matcher without `--check`, change the files in `shows/`. `git restore shows` puts them back. The tests use temporary folders and need neither the network nor yt-dlp.

## License

This project is for personal use and podcast metadata aggregation purposes.
