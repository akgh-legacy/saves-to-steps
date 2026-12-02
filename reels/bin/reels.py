#!/usr/bin/env python3
"""Saved Reel Reader: the mechanical half of the saved-reels skills.

Claude does the browsing and the thinking; this script does the downloading,
transcribing, frame grabbing and bookkeeping.

  reels.py add                  stdin: JSON rows from the collector -> library
  reels.py known PLATFORM       native ids already in the library (for the collector)
  reels.py pending [--limit N]  items to process next (new saves first, then backlog)
  reels.py prepare ID [--images URL ...]
                                download, transcribe, grab frames; prints what to read
  reels.py save-summary ID      stdin: summary JSON -> library, cleans up media
  reels.py fail ID REASON       record a failure (skipped after 3)
  reels.py sync                 send new/changed items to the Google Sheet
  reels.py digest               write this week's digest (file + sheet tab)
  reels.py notify [--error MSG] push the digest headline (or a problem) to ntfy
  reels.py status               counts, for a quick look
  reels.py script [--copy]      print the Apps Script with this install's secret filled in
                                (--copy puts it on the clipboard instead: pbcopy / clip / xclip)
  reels.py collections          which saved lists and collections to read, and the summary mode of each

Run with the project venv: .venv/bin/python reels/bin/reels.py ... (on Windows use .venv/Scripts/python)
"""
import argparse
import contextlib
import platform
try:
    import fcntl  # Mac/Linux
except ImportError:
    fcntl = None
    import msvcrt  # Windows
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REELS = ROOT / 'reels'
LIB = REELS / 'library.json'
CONFIG = REELS / 'config.json'
MEDIA = REELS / 'media'
DIGESTS = REELS / 'digests'
IS_WINDOWS = os.name == 'nt'
IS_APPLE_SILICON = sys.platform == 'darwin' and platform.machine() == 'arm64'
VENV_BIN = ROOT / '.venv' / ('Scripts' if IS_WINDOWS else 'bin')
FFMPEG_DIR = Path(shutil.which('ffmpeg') or Path.home() / '.local' / 'bin' / 'ffmpeg').parent
EXE = '.exe' if IS_WINDOWS else ''

DEFAULT_CONFIG = {
    'ntfy_server': 'https://ntfy.sh',
    'ntfy_topic': '',
    'sheet_url': '',          # Apps Script web app URL
    'sheet_secret': '',       # filled in on first use
    'sheet_link': '',         # docs.google.com link, learned from the first sync
    'backlog_per_run': 50,    # older saves processed per weekly run, after new ones
    'whisper_model': 'mlx-community/whisper-base-mlx',  # Apple chip; other computers use whisper_model_cpu
    'whisper_model_cpu': 'base',  # faster-whisper model on Windows / Intel Mac / Linux
    'max_video_minutes': 30,
    'about_me': '',
    'youtube_lists': ['WL'],  # never 'LL' (Liked videos): the user only wants saved items
    'unsave_after_processing': True,  # remove items from the platform's saved list once summarized and in the sheet
    'unsave_per_platform': 40,  # per run, to stay well clear of platform rate limits  # WL = Watch later; add 'LL' for Liked videos, or playlist ids
    # Which platforms to collect from at all.
    'platforms': ['tiktok', 'instagram', 'facebook', 'youtube'],
    # Named saved collections, each with an optional summary mode. Example:
    #   [{"platform": "instagram", "name": "Food", "mode": "recipe"},
    #    {"platform": "instagram", "name": "Marketing", "mode": "content_breakdown"},
    #    {"platform": "facebook", "name": "Business tips", "mode": "todos"}]
    # "url" is optional: the collection's page, if finding it by name doesn't work.
    'collections': [],
    # false: read the whole saved list (as before) and use the modes above for listed collections.
    # true: read ONLY the listed collections; everything else is ignored.
    'only_listed_collections': False,
    'default_mode': 'todos',  # mode for anything not in a listed collection
}

# How to summarize. 'todos' is the original summary (key points, to-dos, content ideas).
MODES = {
    'todos': 'Key points, to-dos and content ideas (the standard summary).',
    'content_breakdown': 'Break down the hook, format, editing style and why it works, as reference for the user\'s own content.',
    'recipe': 'Write out the full recipe: every ingredient with amounts, then the method step by step.',
}

STATUSES = {'new': 'New', 'useful': 'To use', 'done': 'Done', 'skip': 'Not useful'}
SUMMARY_FIELDS = ['tldr', 'category', 'key_points', 'action_items', 'content_ideas', 'suggested_tags', 'usefulness', 'based_on']
BUCKETS = {'act': 'Act on', 'share': 'Share', 'funny': 'Funny', 'for_me': 'For me', 'skip': 'Skip'}
TASK_TYPES = {'research': 'Research', 'draft': 'Draft content', 'build': 'Build or set up', 'plan': 'Plan'}


# ------------------------------------------------------------------ storage

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def config():
    cfg = {**DEFAULT_CONFIG, **load_json(CONFIG, {})}
    if os.environ.get('REELS_SHEET_URL'):  # testing against dev/gsmock.mjs
        cfg['sheet_url'] = os.environ['REELS_SHEET_URL']
    if not cfg['sheet_secret']:
        cfg['sheet_secret'] = secrets.token_hex(18)
        save_json(CONFIG, {**load_json(CONFIG, {}), 'sheet_secret': cfg['sheet_secret']})
    return cfg


def library():
    return load_json(LIB, {'items': {}})


def out(obj):
    print(json.dumps(obj, indent=1, ensure_ascii=False))


def media_dir(item_id):
    return MEDIA / re.sub(r'[^\w.-]', '_', item_id)


# -------------------------------------------------------------- collections

def norm_name(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip().lower()


def collection_entries(cfg):
    entries = []
    for e in cfg.get('collections') or []:
        if isinstance(e, str):
            e = {'name': e}
        if isinstance(e, dict) and (e.get('name') or e.get('url')):
            entries.append(e)
    return entries


def collection_entry(item, cfg):
    """The configured collection this item belongs to (matched by platform and collection name), or None."""
    name = norm_name(item.get('list'))
    if not name:
        return None
    for e in collection_entries(cfg):
        if e.get('platform') and e['platform'] != item.get('platform'):
            continue
        if norm_name(e.get('name')) == name:
            return e
    return None


def item_mode(item, cfg):
    e = collection_entry(item, cfg)
    mode = (e or {}).get('mode') or cfg.get('default_mode') or 'todos'
    return mode if mode in MODES else 'todos'


def wanted(item, cfg):
    """False for items the user chose to ignore (platform turned off, or not in a listed collection)."""
    if item.get('platform') in ('tiktok', 'instagram', 'facebook', 'youtube') and item['platform'] not in (cfg.get('platforms') or []):
        return False
    if cfg.get('only_listed_collections'):
        return collection_entry(item, cfg) is not None
    return True


# ---------------------------------------------------------------------- add

TYPE_LETTERS = {'tiktok': {'v': 'video', 'p': 'photo'}, 'instagram': {'p': 'post', 'r': 'reel'},
                'facebook': {'r': 'reel', 'v': 'video'}, 'youtube': {'v': 'video', 's': 'short'}}


def url_for(platform, native, kind, author):
    if platform == 'instagram':
        return f'https://www.instagram.com/p/{native}/'
    if platform == 'youtube':
        return f'https://www.youtube.com/shorts/{native}' if kind == 'short' else f'https://www.youtube.com/watch?v={native}'
    if platform == 'tiktok':
        return f"https://www.tiktok.com/@{author or '_'}/{kind}/{native}"
    if platform == 'facebook':
        if native.startswith('share-'):
            return ''  # share links need the full URL from the page
        return f'https://www.facebook.com/reel/{native}' if kind == 'reel' else f'https://www.facebook.com/watch/?v={native}'
    return ''


def expand(row, platform, list_name):
    if isinstance(row, dict):
        return {'list': list_name, **row, 'platform': row.get('platform') or platform}
    native, letter, author, rank = (list(row) + ['', '', 0])[:4]
    kind = TYPE_LETTERS.get(platform, {}).get(letter, letter)
    if author.startswith('Saved to '):  # Facebook shows the collection instead of the creator
        list_name, author = author[len('Saved to '):], ''
    return {'platform': platform, 'id': native, 'type': kind, 'author': author, 'rank': rank,
            'url': url_for(platform, str(native), kind, author), 'list': list_name}


def cmd_add(args):
    raw = json.load(sys.stdin)
    if isinstance(raw, str):
        raw = json.loads(raw)
    collection = (getattr(args, 'collection', None) or '').strip()
    rows = [expand(r, args.platform, collection or args.list or '') for r in raw]
    if collection:  # read from a collection's own page: that page is the truth, whatever the card says
        rows = [{**r, 'list': collection} for r in rows]
    lib = library()
    items = lib['items']
    new = known = 0
    stamp = now()
    # The first time a platform is collected, everything found is old backlog, not "new this week".
    st = load_json(REELS / 'state.json', {})
    seen_platforms = set(st.get('collectedPlatforms', []))
    for r in rows:
        platform, native = r.get('platform'), str(r.get('id') or '')
        if not platform or not native or not r.get('url'):
            continue
        key = f'{platform}:{native}'
        cur = items.get(key)
        if cur:
            known += 1
            if not collection:  # lastSeen tracks the top of the whole saved list (see `known --recent`)
                cur['lastSeen'] = stamp
            # Still in the saved list, so an earlier unsave didn't stick: let the unsave step try again.
            if cur.get('unsavedAt') and not cur.get('notSaved'):
                cur.pop('unsavedAt', None)
                cur.setdefault('unsaveFailures', []).append({'at': stamp, 'reason': 'still in saved list after unsave'})
            if collection:
                cur['list'] = collection
            else:
                cur['rank'] = r.get('rank', cur.get('rank', 0))  # rank = place in the whole saved list
            for f in ('author', 'caption'):
                if r.get(f) and len(r[f]) > len(cur.get(f) or ''):
                    cur[f] = r[f]
            continue
        new += 1
        items[key] = {
            'id': key, 'platform': platform, 'native': native, 'url': r['url'], 'type': r.get('type', ''),
            'author': r.get('author', ''), 'caption': r.get('caption', ''), 'list': r.get('list', ''),
            'rank': r.get('rank', 0), 'firstSeen': stamp, 'lastSeen': stamp, 'status': 'new',
            'tags': [], 'notes': '', 'media': None, 'transcript': None, 'summary': None, 'failures': [],
            'backlog': bool(getattr(args, 'backlog', False)) or platform not in seen_platforms,
        }
    save_json(LIB, lib)
    st['collectedPlatforms'] = sorted(seen_platforms | {r.get('platform') for r in rows if r.get('platform')})
    save_json(REELS / 'state.json', st)
    out({'new': new, 'already_known': known, 'library_total': len(items)})


def cmd_known(args):
    items = [i for i in library()['items'].values() if i['platform'] == args.platform and not i.get('unsavedAt') and not i.get('notSaved')]
    if getattr(args, 'collection', None):
        items = [i for i in items if norm_name(i.get('list')) == norm_name(args.collection)]
        items.sort(key=lambda i: i.get('firstSeen', ''), reverse=True)
        items = items[:args.recent] if args.recent else items
    elif args.recent:
        # The top of the saved list as last seen: enough for the collector to know where new saves end.
        items.sort(key=lambda i: (i.get('lastSeen', ''), -i.get('rank', 0)), reverse=True)
        items = items[:args.recent]
    print(json.dumps([i['native'] for i in items]))


# ------------------------------------------------------------------ pending

def pending_items(limit_backlog, cfg=None):
    cfg = cfg or config()
    items = [i for i in library()['items'].values() if not i.get('summary') and not i.get('notSaved') and len(i.get('failures') or []) < 3 and wanted(i, cfg)]
    fresh = [i for i in items if not i.get('backlog')]
    backlog = [i for i in items if i.get('backlog')]
    fresh.sort(key=lambda i: (i['firstSeen'], i['platform'], i.get('rank', 0)))
    # Backlog: newest saves first on each platform, interleaving platforms.
    backlog.sort(key=lambda i: (i.get('rank', 0), i['firstSeen']))
    return fresh, backlog[:limit_backlog]


def categories():
    counts = {}
    for i in library()['items'].values():
        if i.get('summary'):
            c = i['summary'].get('category') or 'Other'
            counts[c] = counts.get(c, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: -kv[1]))


def norm_text(t):
    return re.sub(r'[^a-z0-9]+', ' ', (t or '').lower()).strip()


def find_duplicate(item, lib):
    # Same video saved twice (often an ad posted under different captions): identical transcript.
    mine = norm_text((item.get('transcript') or {}).get('text'))
    if len(mine) < 80:
        return None
    for other in lib['items'].values():
        if other['id'] != item['id'] and norm_text((other.get('transcript') or {}).get('text')) == mine:
            return other['id']
    return None


def cmd_pending(args):
    cfg = config()
    fresh, backlog = pending_items(args.limit if args.limit is not None else cfg['backlog_per_run'], cfg)
    unsummarized = [i for i in library()['items'].values() if not i.get('summary')]
    total = sum(1 for i in unsummarized if wanted(i, cfg))

    def row(i):
        r = {'id': i['id'], 'url': i['url'], 'type': i['type']}
        mode = item_mode(i, cfg)
        if mode != 'todos':  # only shown when it differs from the standard summary
            r['mode'] = mode
        return r
    res = {
        'categories_in_use': categories(),
        'new_this_week': [row(i) for i in fresh],
        'backlog_batch': [row(i) for i in backlog],
        'unsummarized_total': total,
    }
    ignored = len(unsummarized) - total
    if ignored:
        res['ignored_by_settings'] = ignored  # not in a chosen platform or collection; left alone
    out(res)


def cmd_mark_collect(args):
    st = load_json(REELS / 'state.json', {})
    st['lastCollectStart'] = now()
    save_json(REELS / 'state.json', st)
    out({'ok': True, 'lastCollectStart': st['lastCollectStart']})


# ------------------------------------------------------------------ prepare

def run(cmd, timeout=900):
    env = {**os.environ, 'PATH': os.pathsep.join([str(VENV_BIN), str(FFMPEG_DIR), os.environ.get('PATH', '')])}
    # utf-8 explicitly: Windows would otherwise decode yt-dlp's output as cp1252 and fail on emoji.
    return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, env=env)


def ytdlp_info(url):
    r = run([str(VENV_BIN / ('yt-dlp' + EXE)), '--no-warnings', '--dump-single-json', '--no-playlist', url], timeout=180)
    if r.returncode != 0:
        raise RuntimeError((r.stderr.strip().splitlines() or ['yt-dlp failed'])[-1])
    return json.loads(r.stdout)


def download_video(url, dest, max_minutes):
    # Smallest file that still has picture and sound; frames only need ~480p.
    fmt = 'best[height<=540][acodec!=none]/bv*[height<=540]+ba/best/bestaudio'
    r = run([str(VENV_BIN / ('yt-dlp' + EXE)), '--no-warnings', '--no-playlist', '-f', fmt, '--merge-output-format', 'mp4',
             # Two filters = either may pass: short enough, or no duration listed (common on Instagram).
             '--match-filter', f'duration<={max_minutes * 60}', '--match-filter', '!duration', '-o', str(dest / 'media.%(ext)s'), url], timeout=900)
    files = [p for p in dest.glob('media.*') if p.suffix not in ('.part', '.ytdl')]
    if r.returncode != 0 or not files:
        msg = (r.stderr.strip().splitlines() or ['download failed'])[-1]
        if 'does not pass filter' in (r.stdout + r.stderr):
            msg = f'longer than {max_minutes} minutes, skipped'
        raise RuntimeError(msg)
    return files[0]


def has_video_stream(path):
    r = run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width', '-of', 'csv=p=0', str(path)])
    return bool(r.stdout.strip())


def has_audio_stream(path):
    r = run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', str(path)])
    return bool(r.stdout.strip())


def grab_frames(video, dest, duration, count=5):
    frames = []
    duration = duration or 30
    for n in range(count):
        t = duration * (n + 0.5) / count
        f = dest / f'frame{n + 1}.jpg'
        run(['ffmpeg', '-y', '-loglevel', 'error', '-ss', f'{t:.2f}', '-i', str(video), '-frames:v', '1',
             '-vf', 'scale=540:-2', '-q:v', '4', str(f)])
        if f.exists() and f.stat().st_size > 2000:
            frames.append(str(f))
    return frames


def transcribe_cpu(wav, model):
    """Windows / Intel Mac / Linux: faster-whisper, returning the same shape as mlx_whisper."""
    from faster_whisper import WhisperModel  # imported late: slow to load
    try:
        import ctranslate2
        cuda = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        cuda = False
    wm = WhisperModel(model, device='cuda' if cuda else 'cpu', compute_type='float16' if cuda else 'int8')
    import wave, numpy as np  # read the 16 kHz mono wav ourselves: avoids PyAV version clashes
    with wave.open(str(wav)) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
    segs, info = wm.transcribe(audio, condition_on_previous_text=False)
    segs = [{'start': x.start, 'end': x.end, 'text': x.text} for x in segs]
    return {'text': ''.join(x['text'] for x in segs), 'segments': segs, 'language': info.language}


def transcribe(media, dest, model):
    wav = dest / 'audio.wav'
    r = run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(media), '-vn', '-ac', '1', '-ar', '16000', str(wav)])
    if r.returncode != 0 or not wav.exists():
        return {'text': '', 'note': "Couldn't read the audio."}
    os.environ.setdefault('HF_HUB_DISABLE_PROGRESS_BARS', '1')
    if IS_APPLE_SILICON:
        import mlx_whisper  # imported late: slow to load
        res = mlx_whisper.transcribe(str(wav), path_or_hf_repo=model, condition_on_previous_text=False)
    else:
        res = transcribe_cpu(wav, config().get('whisper_model_cpu', 'base'))
    wav.unlink(missing_ok=True)
    text = (res.get('text') or '').strip()
    secs = max((s.get('end', 0) for s in res.get('segments') or []), default=0)
    words = len(text.split())
    note = ''
    uniq = len(set(w.lower().strip('.,!?') for w in text.split()))
    if words >= 6 and uniq / words < 0.4:
        # Whisper loops one phrase when it hears music it can't transcribe.
        note = 'Repeated phrase: probably music Whisper could not transcribe. Ignore the transcript.'
    elif words < 4:
        note = 'No clear speech (probably music only).'
    elif secs > 8 and words / secs < 1:
        note = 'Mostly music or little speech; the transcript may be song lyrics or noise.'
    return {'text': text, 'language': res.get('language', ''), 'note': note, 'source': 'whisper'}


def download_images(urls, dest):
    paths = []
    for n, u in enumerate(urls[:12]):
        f = dest / f'slide{n + 1:02d}.jpg'
        try:
            req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            tmp = dest / f'slide{n + 1:02d}.src'
            tmp.write_bytes(raw)
            run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(tmp), '-vf', "scale='min(1080,iw)':-2", '-q:v', '4', str(f)])
            tmp.unlink(missing_ok=True)
            if f.exists():
                paths.append(str(f))
        except Exception as e:  # noqa: BLE001 - one bad slide shouldn't stop the rest
            print(f'slide {n + 1}: {e}', file=sys.stderr)
    return paths


def cmd_prepare(args):
    cfg = config()
    lib = library()
    item = lib['items'].get(args.id)
    if not item:
        sys.exit(f'Unknown item {args.id}')
    dest = media_dir(args.id)
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    result = {'id': args.id, 'url': item['url'], 'platform': item['platform']}

    info = {}
    if not (args.images or args.images_json or args.video_url):
        try:
            info = ytdlp_info(item['url'])
        except RuntimeError as e:
            result['info_error'] = str(e)
    if info.get('_type') == 'playlist' and info.get('entries'):
        info = {**info, **info['entries'][0]}

    if args.caption:
        info.setdefault('description', args.caption)
    if args.author:
        info.setdefault('uploader', args.author)
    caption = info.get('description') or info.get('title') or item.get('caption') or ''
    author = info.get('uploader') or info.get('channel') or info.get('creator') or item.get('author') or ''
    duration = info.get('duration') or 0
    images = []
    transcript = None

    if args.images_json:
        args.images = json.load(sys.stdin)
    if args.images:
        images = download_images(args.images, dest)
        kind = 'slides'
    elif args.video_url or (info and not result.get('info_error')):
        try:
            if args.video_url:
                # A direct video file URL read in the signed-in browser (Instagram rate-limits yt-dlp).
                media = dest / 'video.mp4'
                req = urllib.request.Request(args.video_url, headers={'User-Agent': 'Mozilla/5.0'})
                try:
                    with urllib.request.urlopen(req, timeout=120) as r:
                        media.write_bytes(r.read())
                except Exception as e:  # noqa: BLE001
                    raise RuntimeError(f'video download failed: {e}')
            else:
                media = download_video(item['url'], dest, cfg['max_video_minutes'])
            if has_audio_stream(media):
                transcript = transcribe(media, dest, cfg['whisper_model'])
            else:
                transcript = {'text': '', 'note': 'This post has no audio.', 'source': 'none'}
            if not duration:
                probe = run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(media)])
                try:
                    duration = round(float(probe.stdout.strip()), 1)
                except ValueError:
                    duration = 0
            images = grab_frames(media, dest, duration) if has_video_stream(media) else []
            media.unlink(missing_ok=True)
            kind = 'video'
        except RuntimeError as e:
            result['download_error'] = str(e)
            kind = 'unknown'
    else:
        kind = 'unknown'

    if kind == 'unknown' and not images:
        # Image posts and carousels: the skill reads the image URLs in the browser and calls again with --images.
        result['needs_images'] = True

    item.update({
        'caption': caption.strip()[:5000] or item.get('caption', ''),
        'author': author or item.get('author', ''),
        'title': (info.get('title') or '')[:300],
        'media': {'kind': kind, 'duration': duration, 'images': len(images), 'preparedAt': now()},
    })
    if transcript is not None:
        item['transcript'] = {**transcript, 'createdAt': now()}
    # prepare runs for a long time (download + Whisper), so re-read the library and change only this item.
    with library_lock():
        lib = library()
        lib['items'][args.id] = {**lib['items'].get(args.id, {}), **item}
        save_json(LIB, lib)

    dup = find_duplicate(item, lib)
    if dup:
        result['duplicate_of'] = dup
    t = item.get('transcript') or {}
    result.update({
        'creator': item['author'],
        'caption': item['caption'][:3000],
        'duration_seconds': duration,
        'transcript': (t.get('text') or '')[:40000],
        'transcript_note': t.get('note', ''),
        'images_to_view': images,
        'image_kind': 'carousel slides in order' if kind == 'slides' else 'still frames from the video in order',
    })
    mode = item_mode(item, cfg)
    if mode != 'todos':
        result.update({'mode': mode, 'collection': item.get('list', ''), 'mode_how': MODES[mode]})
    out(result)


# ------------------------------------------------------------- save summary

def cmd_save_summary(args):
    s = json.load(sys.stdin)
    missing = [f for f in SUMMARY_FIELDS if f not in s]
    if missing:
        sys.exit('Summary is missing: ' + ', '.join(missing))
    for f in ('key_points', 'action_items', 'content_ideas', 'suggested_tags'):
        if not isinstance(s[f], list):
            sys.exit(f'{f} must be a list')
    if s['usefulness'] not in ('high', 'medium', 'low', 'unknown'):
        sys.exit('usefulness must be high, medium, low or unknown')
    bucket = s.get('bucket') or ('act' if s['usefulness'] in ('high', 'medium') else 'for_me')
    if bucket not in BUCKETS:
        sys.exit('bucket must be one of: ' + ', '.join(BUCKETS))
    lib = library()
    item = lib['items'].get(args.id)
    if not item:
        sys.exit(f'Unknown item {args.id}')
    tasks = []
    for t in (s.get('agent_tasks') or [])[:2]:
        if not isinstance(t, dict) or t.get('type') not in TASK_TYPES or not t.get('title'):
            sys.exit('Each agent_tasks entry needs type (research, draft, build or plan), title, brief and done.')
        tasks.append({k: str(t.get(k, '')).strip() for k in ('type', 'title', 'brief', 'done')})
    if s['usefulness'] not in ('high', 'medium') or bucket != 'act':
        tasks = []  # rule: only high/medium reels get agent tasks
    mode = s.get('mode') or 'todos'
    if mode not in MODES:
        sys.exit('mode must be one of: ' + ', '.join(MODES))
    item['summary'] = {f: s[f] for f in SUMMARY_FIELDS} | {'agent_tasks': tasks, 'createdAt': now(), 'model': s.get('model', 'claude'),
                                                         'bucket': bucket, 'share_note': str(s.get('share_note') or '').strip()}
    if mode != 'todos':
        item['summary']['mode'] = mode
    item['tags'] = sorted({*(item.get('tags') or []), *(t.strip().lower().lstrip('#') for t in s['suggested_tags'] if t.strip())})
    save_json(LIB, lib)
    shutil.rmtree(media_dir(args.id), ignore_errors=True)
    out({'ok': True, 'id': args.id})


def cmd_set_bucket(args):
    if args.bucket not in BUCKETS:
        sys.exit('bucket must be one of: ' + ', '.join(BUCKETS))
    lib = library()
    item = lib['items'].get(args.id)
    if not item or not item.get('summary'):
        sys.exit(f'{args.id} is unknown or not summarized yet')
    item['summary']['bucket'] = args.bucket
    if args.note is not None:
        item['summary']['share_note'] = args.note.strip()
    save_json(LIB, lib)
    out({'ok': True, 'id': args.id, 'bucket': args.bucket})


def cmd_duplicate(args):
    lib = library()
    item, other = lib['items'].get(args.id), lib['items'].get(args.of)
    if not item or not other:
        sys.exit('Unknown item')
    if not other.get('summary'):
        sys.exit(f'{args.of} has no summary yet: summarize this one normally instead.')
    item['summary'] = {**other['summary'], 'createdAt': now(), 'based_on': f"Same video as {args.of}; summary copied."}
    item['duplicateOf'] = args.of
    item['tags'] = sorted({*(item.get('tags') or []), *(other.get('tags') or [])})
    save_json(LIB, lib)
    shutil.rmtree(media_dir(args.id), ignore_errors=True)
    out({'ok': True, 'id': args.id, 'duplicate_of': args.of})


# -------------------------------------------------------------- agent tasks

def cmd_tasks_approved(args):
    res = post_sheet(config(), {'action': 'getTasks'})
    out({'tasks': res.get('tasks', [])})


def cmd_task_update(args):
    task = {'id': args.task_id, 'status': args.status}
    if args.summary is not None:
        task['summary'] = args.summary
    if args.doc is not None:
        task['doc'] = args.doc
    res = post_sheet(config(), {'action': 'updateTask', 'task': task})
    out({'ok': True, 'updated': res.get('updated', 0)})


# ------------------------------------------------------------------- unsave

def cmd_unsave_queue(args):
    # Only items that are summarized AND already in the sheet as they are now: nothing is lost by unsaving.
    lib = library()
    q = [i for i in lib['items'].values()
         if i.get('summary') and not i.get('unsavedAt') and not i.get('notSaved')
         and i.get('syncHash') == item_hash(i) and len(i.get('unsaveFailures') or []) < 3
         and (not args.platform or i['platform'] == args.platform)]
    q.sort(key=lambda i: (i['platform'], i['summary'].get('createdAt', '')))
    limit = args.limit if args.limit is not None else config()['unsave_per_platform']
    by = {}
    for i in q:
        by.setdefault(i['platform'], [])
        if len(by[i['platform']]) < limit:
            by[i['platform']].append({'id': i['id'], 'url': i['url'], 'type': i.get('type', '')})
    out({'per_platform_limit': limit, 'queue': by, 'waiting_total': len(q)})


def cmd_unsaved(args):
    lib = library()
    item = lib['items'].get(args.id)
    if not item:
        sys.exit(f'Unknown item {args.id}')
    if args.result == 'ok':
        item['unsavedAt'] = now()
    elif args.result == 'not-saved':
        item['notSaved'] = True  # it wasn't in the saved list (already removed by hand, or never saved)
        item['unsavedAt'] = now()
    else:
        item.setdefault('unsaveFailures', []).append({'at': now(), 'reason': (args.reason or '')[:300]})
    save_json(LIB, lib)
    out({'ok': True, 'id': args.id, 'result': args.result})


def cmd_remove(args):
    lib = library()
    gone = [i for i in args.ids if lib['items'].pop(i, None)]
    save_json(LIB, lib)
    out({'removed': gone})


def cmd_fail(args):
    lib = library()
    item = lib['items'].get(args.id)
    if not item:
        sys.exit(f'Unknown item {args.id}')
    item.setdefault('failures', []).append({'at': now(), 'reason': args.reason[:300]})
    save_json(LIB, lib)
    shutil.rmtree(media_dir(args.id), ignore_errors=True)
    out({'ok': True, 'failures': len(item['failures'])})


# --------------------------------------------------------------------- sync

def sheet_item(i):
    s = i.get('summary')
    return {
        'id': i['id'], 'platform': i['platform'], 'type': i.get('type', ''), 'url': i['url'],
        'author': i.get('author', ''), 'caption': i.get('caption', ''), 'collection': i.get('list', ''),
        'status': STATUSES.get(i.get('status', 'new'), 'New'),
        'tags': ([BUCKETS[s['bucket']].lower()] if s and s.get('bucket') in BUCKETS else []) + list(i.get('tags', [])), 'notes': i.get('notes', ''),
        'capturedAt': iso_ms(i.get('firstSeen')), 'transcript': (i.get('transcript') or {}).get('text', ''),
        'summary': None if not s else {
            'tldr': s['tldr'], 'category': s['category'], 'usefulness': s['usefulness'], 'key_points': s['key_points'],
            'action_items': s['action_items'], 'content_ideas': s['content_ideas'], 'createdAt': iso_ms(s.get('createdAt')),
            'agent_tasks': [{'id': f"{i['id']}#{n + 1}", 'type': TASK_TYPES.get(t['type'], t['type']), 'title': t['title'],
                             'brief': t.get('brief', ''), 'done': t.get('done', '')} for n, t in enumerate(s.get('agent_tasks') or [])],
        },
    }


def iso_ms(iso):
    if not iso:
        return None
    return int(dt.datetime.fromisoformat(iso).timestamp() * 1000)


def post_sheet(cfg, payload):
    if not cfg['sheet_url']:
        raise RuntimeError('No Google Sheet connected yet (sheet_url is empty in reels/config.json).')
    body = json.dumps({'secret': cfg['sheet_secret'], **payload}).encode()
    req = urllib.request.Request(cfg['sheet_url'], data=body, headers={'Content-Type': 'text/plain;charset=utf-8'})
    with urllib.request.urlopen(req, timeout=180) as r:
        text = r.read().decode()
    try:
        res = json.loads(text)
    except json.JSONDecodeError:
        raise RuntimeError('The sheet did not answer with JSON. Check the Apps Script deployment allows "Anyone".')
    if not res.get('ok'):
        raise RuntimeError('Google Sheet: ' + str(res.get('error')))
    if res.get('url') and res['url'] != cfg.get('sheet_link') and not os.environ.get('REELS_SHEET_URL'):
        save_json(CONFIG, {**load_json(CONFIG, {}), 'sheet_link': res['url']})
    return res


def item_hash(i):
    return hashlib.sha1(json.dumps(sheet_item(i), sort_keys=True).encode()).hexdigest()[:16]


def cmd_sync(args):
    cfg = config()
    lib = library()
    todo = [i for i in lib['items'].values() if i.get('syncHash') != item_hash(i)]
    sent = 0
    for n in range(0, len(todo), 25):
        chunk = todo[n:n + 25]
        post_sheet(cfg, {'items': [sheet_item(i) for i in chunk]})
        for i in chunk:
            i['syncHash'] = item_hash(i)
        sent += len(chunk)
        save_json(LIB, lib)
    out({'sent': sent, 'sheet': load_json(CONFIG, {}).get('sheet_link', '')})


# ------------------------------------------------------------------- digest

def week_items(days=7):
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).isoformat()
    return [i for i in library()['items'].values() if i.get('summary') and not i.get('duplicateOf') and not i.get('notSaved') and i['summary'].get('createdAt', '') >= since]


def cmd_digest(args):
    cfg = config()
    items = week_items()
    lib_items = list(library()['items'].values())
    new_saves = [i for i in lib_items if not i.get('backlog') and i.get('firstSeen', '') >= (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).isoformat()]
    remaining = sum(1 for i in lib_items if not i.get('summary'))
    rank = {'high': 0, 'medium': 1, 'low': 2, 'unknown': 3}
    groups = {}
    for i in items:
        groups.setdefault(i['summary']['category'] or 'Other', []).append(i)
    top = sorted((i for i in items if i['summary']['usefulness'] == 'high' and i['summary'].get('bucket', 'act') == 'act'), key=lambda i: i['firstSeen'], reverse=True)
    readings = [i for i in items if (i['summary'].get('category') or '').lower() in ('astrology', 'horoscope', 'horoscopes', 'tarot')]
    to_share = [i for i in items if i['summary'].get('bucket') in ('share', 'funny') and i not in readings]

    today = dt.date.today().isoformat()
    lines = [f'# Saved reels digest, week ending {today}', '',
             f'{len(new_saves)} new saves this week, {len(items)} summarized, {remaining} still in the backlog.', '']
    if top:
        lines += ['## Worth acting on', '']
        for i in top[:6]:
            s = i['summary']
            act = s['action_items'][0] if s['action_items'] else ''
            lines.append(f"- **{i.get('author') or i['platform']}** ({s['category']}): {s['tldr']}" + (f' Next step: {act}' if act else '') + f" [link]({i['url']})")
        lines.append('')
    if readings:
        lines += ['## Your horoscopes and readings', '']
        for i in readings:
            s = i['summary']
            lines.append(f"- **{i.get('author') or i['platform']}**: {s['tldr']} [link]({i['url']})")
            lines += [f'  - {k}' for k in s['key_points'][:6]]
        lines.append('')
    if to_share:
        lines += ['## To share', '']
        for i in to_share:
            s = i['summary']
            note = f" Send to: {s['share_note']}" if s.get('share_note') else ''
            lines.append(f"- **{BUCKETS[s['bucket']]}**, {i.get('author') or i['platform']}: {s['tldr']}{note} [link]({i['url']})")
        lines.append('')
    for cat, its in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        lines += [f'## {cat} ({len(its)})', '']
        for i in sorted(its, key=lambda i: rank.get(i['summary']['usefulness'], 9)):
            lines.append(f"- {i.get('author') or i['platform']}: {i['summary']['tldr']} [link]({i['url']})")
        lines.append('')
    ideas = [(i, c) for i in items for c in i['summary'].get('content_ideas', [])]
    if ideas:
        lines += ['## Content ideas', ''] + [f'- {c}' for _, c in ideas[:8]] + ['']
    md = '\n'.join(lines)

    DIGESTS.mkdir(parents=True, exist_ok=True)
    path = DIGESTS / f'{today}.md'
    path.write_text(md, encoding='utf-8')
    headline = f"{len(items)} summarized this week" + (f", {len(top)} worth acting on" if top else '') + (f", {len(to_share)} to share" if to_share else '') + (f", {len(readings)} readings" if readings else '')
    picks = ', '.join((i.get('author') or i['platform']) + ' – ' + i['summary']['category'] for i in top[:3])
    st = load_json(REELS / 'state.json', {})
    st['lastDigest'] = {'date': today, 'headline': headline, 'picks': picks, 'path': str(path), 'remaining': remaining}
    save_json(REELS / 'state.json', st)

    sheet = 'not connected'
    if cfg['sheet_url'] and not args.no_sheet:
        post_sheet(cfg, {'digest': {'date': today, 'headline': headline, 'markdown': md}})
        sheet = 'written to the Weekly digest tab'
    out({'file': str(path), 'headline': headline, 'picks': picks, 'sheet': sheet})


# ------------------------------------------------------------------- notify

def cmd_notify(args):
    cfg = config()
    if not cfg['ntfy_topic']:
        sys.exit('No ntfy_topic in reels/config.json')
    st = load_json(REELS / 'state.json', {})
    link = load_json(CONFIG, {}).get('sheet_link', '')
    if args.error:
        title, msg, tags, prio = 'Saved reels: needs you', args.error, 'warning', '4'
    elif args.message:
        title, msg, tags, prio = args.title or 'Saved reels', args.message, 'white_check_mark', '3'
    else:
        d = st.get('lastDigest') or {}
        title = 'Saved reels: ' + (d.get('headline') or 'weekly run finished')
        msg = (f"Top picks: {d['picks']}. " if d.get('picks') else '') + f"{d.get('remaining', '?')} left in the backlog. Full digest in your sheet and Monday's brief."
        tags, prio = 'clapper', '3'
    headers = {'Title': title.encode('utf-8'), 'Tags': tags, 'Priority': prio}
    if link:
        headers['Click'] = link
    req = urllib.request.Request(f"{cfg['ntfy_server'].rstrip('/')}/{cfg['ntfy_topic']}", data=msg.encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        out({'sent': r.status == 200, 'title': title})


# ------------------------------------------------------------------- status

def cmd_status(args):
    items = list(library()['items'].values())
    by = {}
    for i in items:
        p = by.setdefault(i['platform'], {'total': 0, 'summarized': 0, 'failed': 0})
        p['total'] += 1
        p['summarized'] += bool(i.get('summary'))
        p['failed'] += len(i.get('failures') or []) >= 3
    cfg = config()
    out({'platforms': by, 'sheet_connected': bool(cfg['sheet_url']), 'ntfy': bool(cfg['ntfy_topic']),
         'last': load_json(REELS / 'state.json', {})})


def copy_to_clipboard(text):
    """True if the text is now on the clipboard. Mac: pbcopy, Windows: clip, Linux: wl-copy / xclip / xsel."""
    if sys.platform == 'darwin':
        cmds = [(['pbcopy'], text.encode('utf-8'))]
    elif IS_WINDOWS:
        cmds = [(['clip'], text.encode('utf-16'))]  # clip reads UTF-16 (with BOM) correctly; plain bytes get mangled
    else:
        cmds = [(['wl-copy'], text.encode()), (['xclip', '-selection', 'clipboard'], text.encode()),
                (['xsel', '--clipboard', '--input'], text.encode())]
    for cmd, data in cmds:
        if not shutil.which(cmd[0]):
            continue
        try:
            if subprocess.run(cmd, input=data, capture_output=True, timeout=30).returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False


def cmd_script(args):
    cfg = config()
    src = (ROOT / 'sheets' / 'apps-script.gs').read_text(encoding='utf-8')
    code = src.replace("'__SECRET__'", f"'{cfg['sheet_secret']}'")
    if not args.copy:
        print(code)
        return
    if copy_to_clipboard(code):
        out({'copied': True, 'note': 'The Apps Script is on the clipboard. Paste it into Extensions -> Apps Script.'})
        return
    # No clipboard tool: write a file the user can open and copy from. It holds the secret, so delete it afterwards.
    path = REELS / 'apps-script-to-paste.txt'
    path.write_text(code, encoding='utf-8')
    out({'copied': False, 'file': str(path),
         'note': 'No clipboard tool found. Open this file, copy everything, paste it into Apps Script, then delete the file.'})


def cmd_collections(args):
    """The reading plan: which saved pages to open on each platform, and how each collection is summarized."""
    cfg = config()
    entries = collection_entries(cfg)
    only = bool(cfg.get('only_listed_collections'))
    plan = {}
    for p in cfg.get('platforms') or []:
        mine = [e for e in entries if not e.get('platform') or e.get('platform') == p]
        cols = [{'name': e.get('name', ''), 'url': e.get('url', ''),
                 'mode': e.get('mode') if e.get('mode') in MODES else cfg.get('default_mode', 'todos')} for e in mine]
        if only and not cols:
            continue  # nothing chosen on this platform: skip it
        plan[p] = {'whole_saved_list': not only, 'collections': cols}
    out({'only_listed_collections': only, 'default_mode': cfg.get('default_mode', 'todos'),
         'platforms': plan, 'modes': MODES,
         'skipped_platforms': [p for p in ('tiktok', 'instagram', 'facebook', 'youtube') if p not in plan]})


def win_volume():
    """Windows master volume via pycaw (pip install pycaw)."""
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    dev = AudioUtilities.GetSpeakers()
    return cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))


def cmd_quiet(args):
    # Reel pages in the built-in browser autoplay with sound before any page script can mute them.
    # 'on' mutes the computer's output for the browser steps and remembers the old setting; 'off' puts it back.
    state = REELS / '.quiet_state.json'
    def is_muted():
        if sys.platform == 'darwin':
            return subprocess.run(['osascript', '-e', 'output muted of (get volume settings)'],
                                  capture_output=True, text=True).stdout.strip() == 'true'
        return bool(win_volume().GetMute()) if IS_WINDOWS else False
    def set_muted(on):
        if sys.platform == 'darwin':
            subprocess.run(['osascript', '-e', f"set volume {'with' if on else 'without'} output muted"], capture_output=True)
        elif IS_WINDOWS:
            win_volume().SetMute(1 if on else 0, None)
    if not (sys.platform == 'darwin' or IS_WINDOWS):
        print('quiet: not supported on this system; mute the computer by hand if reels play sound'); return
    if args.state == 'on':
        if not state.exists():
            state.write_text(json.dumps({'was_muted': is_muted(),
                                         'since': dt.datetime.now().isoformat(timespec='seconds')}))
        set_muted(True)
        print('Sound muted for the browser steps. Run `reels.py quiet off` when they finish.')
    else:
        if not state.exists():
            print('quiet was not on; nothing to restore'); return
        was = json.loads(state.read_text()).get('was_muted')
        if not was:
            set_muted(False)
        state.unlink()
        print('Sound restored' + (' (it was already muted before)' if was else '') + '.')


@contextlib.contextmanager
def library_lock():
    # Several agents run this helper at once. Without a lock, two read-modify-write
    # cycles on library.json overwrite each other and summaries get lost.
    REELS.mkdir(parents=True, exist_ok=True)
    with open(REELS / '.library.lock', 'w') as fh:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
        else:
            while True:
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1); break
                except OSError:
                    pass  # LK_LOCK gives up after ~10 s; keep waiting
        try:
            yield
        finally:
            if fcntl:
                fcntl.flock(fh, fcntl.LOCK_UN)
            else:
                fh.seek(0); msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def main():
    if IS_WINDOWS:
        # Windows consoles and pipes default to cp1252: captions with emoji would crash or turn to mojibake.
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            with contextlib.suppress(AttributeError, ValueError):
                stream.reconfigure(encoding='utf-8')
    ap =argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('set-bucket'); p.add_argument('id'); p.add_argument('bucket'); p.add_argument('--note'); p.set_defaults(fn=cmd_set_bucket)
    p = sub.add_parser('add'); p.add_argument('--platform'); p.add_argument('--list'); p.add_argument('--collection', help="rows were read on this collection's own page: file them (new and known) under it"); p.add_argument('--backlog', action='store_true', help='mark new rows as old backlog (older saves found deeper in a list)'); p.set_defaults(fn=cmd_add)
    p = sub.add_parser('known'); p.add_argument('platform'); p.add_argument('--recent', type=int); p.add_argument('--collection', help='only ids already filed under this collection'); p.set_defaults(fn=cmd_known)
    p = sub.add_parser('pending'); p.add_argument('--limit', type=int); p.set_defaults(fn=cmd_pending)
    sub.add_parser('mark-collect').set_defaults(fn=cmd_mark_collect)
    p = sub.add_parser('prepare'); p.add_argument('id'); p.add_argument('--images', nargs='+'); p.add_argument('--images-json', action='store_true', help='read a JSON list of image URLs from stdin'); p.add_argument('--caption'); p.add_argument('--author'); p.add_argument('--video-url', help='direct video file URL read in the browser, when yt-dlp is blocked'); p.set_defaults(fn=cmd_prepare)
    p = sub.add_parser('save-summary'); p.add_argument('id'); p.set_defaults(fn=cmd_save_summary)
    p = sub.add_parser('duplicate'); p.add_argument('id'); p.add_argument('of'); p.set_defaults(fn=cmd_duplicate)
    sub.add_parser('tasks-approved').set_defaults(fn=cmd_tasks_approved)
    p = sub.add_parser('task-update'); p.add_argument('task_id'); p.add_argument('status'); p.add_argument('--summary'); p.add_argument('--doc'); p.set_defaults(fn=cmd_task_update)
    p = sub.add_parser('unsave-queue'); p.add_argument('--platform'); p.add_argument('--limit', type=int); p.set_defaults(fn=cmd_unsave_queue)
    p = sub.add_parser('unsaved'); p.add_argument('id'); p.add_argument('result', choices=['ok', 'not-saved', 'failed']); p.add_argument('reason', nargs='?'); p.set_defaults(fn=cmd_unsaved)
    p = sub.add_parser('remove'); p.add_argument('ids', nargs='+'); p.set_defaults(fn=cmd_remove)
    p = sub.add_parser('fail'); p.add_argument('id'); p.add_argument('reason'); p.set_defaults(fn=cmd_fail)
    sub.add_parser('sync').set_defaults(fn=cmd_sync)
    p = sub.add_parser('digest'); p.add_argument('--no-sheet', action='store_true'); p.set_defaults(fn=cmd_digest)
    p = sub.add_parser('notify'); p.add_argument('--error'); p.add_argument('--message'); p.add_argument('--title'); p.set_defaults(fn=cmd_notify)
    sub.add_parser('status').set_defaults(fn=cmd_status)
    p = sub.add_parser('script'); p.add_argument('--copy', action='store_true', help='put it on the clipboard (any OS) instead of printing it'); p.set_defaults(fn=cmd_script)
    sub.add_parser('collections').set_defaults(fn=cmd_collections)
    p = sub.add_parser('quiet', help='mute the computer during browser steps (on), restore it after (off)'); p.add_argument('state', choices=['on', 'off']); p.set_defaults(fn=cmd_quiet)
    args = ap.parse_args()
    if args.fn in (cmd_prepare, cmd_quiet):
        args.fn(args)  # locks only around its own save
    else:
        with library_lock():
            args.fn(args)


if __name__ == '__main__':
    main()
