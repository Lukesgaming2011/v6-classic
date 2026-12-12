"""Prepare explicitly requested public articles for the chat model."""
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from helpers.learning_web import PageText, public_get


def article_url(prompt):
    normalized = re.sub(r'\\([:./])', r'\1', prompt)
    if not re.search(r'\b(?:summari[sz]e|summerize|summary|rate|review|talk|speech|presentation|read|explain|fact.check)\b', normalized, re.I):
        return None
    match = re.search(r'https?://[^\s<>"\']+', normalized, re.I)
    return match[0].rstrip('.,;!?)') if match else None


def requested_source(prompt):
    normalized = re.sub(r'\\([:./])', r'\1', prompt)
    if not re.search(r'\b(?:talk|speech|presentation|essay|report|research|sources?|information|info)\b', normalized, re.I):
        return None
    match = re.search(
        r'\b(?:from|using|based on|according to|sourced from|use|sources?:)\s+'
        r'(?:only\s+)?(?:www\.)?([a-z0-9][a-z0-9.-]*\.[a-z]{2,})\b(?![\w./@-])',
        normalized, re.I)
    if not match:
        return None
    topic = ' '.join((normalized[:match.start()] + ' ' + normalized[match.end():]).split())
    topic = re.sub(r'^.*?\b(?:talk|speech|presentation)\s+(?:about|on)\s+', '', topic, flags=re.I)
    topic = re.sub(r'\s+with\s+all\s+(?:info|information)\b.*$', '', topic, flags=re.I)
    return match[1].lower(), topic[:400]


def source_followup(prompt):
    return bool(re.search(
        r'\b(?:(?:add|include|give|show|list|provide|link|cite)\b.{0,45}\b(?:sources?|citations?|references?)\b'
        r'|(?:sources?|citations?|references?)\s*[?.!]*\s*$)',
        prompt, re.I))


def article_followup(prompt):
    return bool(re.fullmatch(
        r'\s*(?:(?:can|could|would) you\s+|please\s+)*(?:summari[sz]e|rate|review)\s+'
        r'(?:it|that|(?:the|this|that) (?:article|video|page))'
        r'(?:\s+(?:again|more briefly|in \d+ sentences|out of 10))?[?!.]*\s*',prompt,re.I))


def source_links(article):
    pages = article if isinstance(article, list) else [article]
    links = {}
    for page in pages:
        url = page['url']
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname:
            continue
        url = url.replace('(', '%28').replace(')', '%29')
        links[url] = parsed.hostname
    if not links:
        return ''
    return '\n\n**Sources consulted**\n\n' + '\n'.join(
        f'- [Source {number} · {host}]({url})'
        for number, (url, host) in enumerate(links.items(), 1))


def read_site_sources(host, topic):
    from tools.web_search import execute

    def matches(url):
        parsed = urlsplit(url)
        name = parsed.hostname or ''
        return parsed.scheme == 'https' and (name == host or name.endswith('.' + host))

    def read(url):
        try:
            article = read_article(url)
            if matches(article['url']):
                article['truncated'] |= len(article['text']) > 5000
                article['text'] = article['text'][:5000]
                return article
        except (OSError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=3) as pool:
        for scope in (host, f'www.{host}'):
            results = execute({'query': f'site:{scope} {topic}'})
            candidates = dict.fromkeys(
                url.rstrip('.,;!?)') for url in re.findall(r'https://[^\s<>"\']+', results)
                if matches(url))
            articles = [article for article in pool.map(read, list(candidates)[:3]) if article]
            if articles:
                return articles
    return []


def current_lookup(prompt):
    return bool(re.match(r"\s*(?:what|which|who|when|how|is|are|find|tell me)\b",prompt,re.I)
                and re.search(r"\b(?:latest|newest|current|currently|right now|today)\b",prompt,re.I)
                and not re.search(r"\b(?:weather|time is it|current time|playing|nas|my|our|on this computer|in this chat)\b",prompt,re.I))


def read_current_sources(prompt):
    from tools.web_search import execute
    results=execute({'query':prompt})
    urls=list(dict.fromkeys(url.rstrip('.,;!?)') for url in re.findall(r'https://[^\s<>"\']+',results)))
    def read(url):
        try:
            article=read_article(url)
            article['truncated'] |= len(article['text'])>5000
            article['text']=article['text'][:5000]
            return article
        except (ValueError,OSError):
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        return [article for article in pool.map(read,urls[:3]) if article]


def read_article(url):
    from helpers.media_video_source import youtube_id
    video_id = youtube_id(url)
    if video_id:
        return read_youtube_captions(video_id)
    final, body, mime = public_get(url)
    if 'html' in mime:
        region = re.search(r'<article\b[^>]*>(.*?)</article\s*>', body, re.I | re.S)
        if not region:
            region = re.search(r'<main\b[^>]*>(.*?)</main\s*>', body, re.I | re.S)
        parser = PageText(final)
        parser.feed(region[1] if region else body)
        body = '\n'.join(parser.text)
    if len(body.strip()) < 150:
        raise ValueError('The public page did not provide enough readable text.')
    return dict(url=final, host=urlsplit(final).hostname, text=body[:16000], truncated=len(body)>16000)


def read_youtube_captions(video_id):
    import json
    from yt_dlp import YoutubeDL

    url = 'https://www.youtube.com/watch?v=' + video_id
    with YoutubeDL({'quiet': True, 'no_warnings': True, 'skip_download': True,
                    'noplaylist': True, 'socket_timeout': 6, 'retries': 0}) as downloader:
        info = downloader.extract_info(url, download=False)
    for tracks in (info.get('subtitles') or {}, info.get('automatic_captions') or {}):
        languages = sorted((key for key in tracks if key.lower() == 'en' or key.lower().startswith('en-')),
                           key=lambda key: (key not in ('en', 'en-orig'), key != 'en', key))
        for language in languages:
            for track in tracks[language]:
                if track.get('ext') != 'json3' or not track.get('url'):
                    continue
                try:
                    _, body, _ = public_get(track['url'])
                    events = json.loads(body).get('events', [])
                except (OSError, ValueError):
                    continue
                lines = []
                for event in events:
                    line = ' '.join(''.join(segment.get('utf8', '') for segment in event.get('segs', [])).split())
                    if line and (not lines or line != lines[-1]):
                        lines.append(line)
                text = '\n'.join(lines)
                if text:
                    return dict(url=url, host='www.youtube.com', title=info.get('title'),
                                text=text[:16000], truncated=len(text)>16000, captions=True)
    raise ValueError('No readable English captions were available.')
