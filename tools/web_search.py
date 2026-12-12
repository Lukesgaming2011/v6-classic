import urllib.request
import urllib.parse
import re

name = "web_search"
description = "Searches the web for up-to-date information, news, code docs, or real-world events."
arguments = """  query: The search query."""


def samsung_release_sources():
    from helpers.learning_web import PageText, public_get
    from urllib.parse import urlparse

    catalog_url='https://www.samsung.com/us/smartphones/'
    final,html,_=public_get(catalog_url)
    catalog=PageText(final);catalog.feed(html)
    models={}
    for link in catalog.links:
        parsed=urlparse(link['url'])
        match=re.fullmatch(r'/us/smartphones/galaxy-s(\d+)-ultra/',parsed.path)
        if parsed.hostname=='www.samsung.com' and match:models[int(match[1])]=link['url']
    if not models:return ''
    generation=max(models)
    result=f'Samsung lists Galaxy S{generation} Ultra as its latest numbered S Ultra on the current US phone catalog.\nURL: {models[generation]}\nCatalog: {final}'
    search_url = f'https://news.samsung.com/us/search/?searchTerm=Galaxy+S{generation}+unveils'
    final, html, _ = public_get(search_url)
    page = PageText(final)
    page.feed(html)
    results = []
    seen = set()
    for link in page.links:
        url, title = link['url'], link['title']
        if url in seen or urlparse(url).hostname != 'news.samsung.com':
            continue
        if not re.search(fr'\bGalaxy\s+S{generation}\b',title,re.I):
            continue
        if not re.search(r'\b(?:launch(?:es|ed)?|unveils?|announces?|delivering|available)\b',title,re.I):
            continue
        seen.add(url)
        try:
            index = page.text.index(title)
        except ValueError:
            index = -1
        nearby = ' '.join(page.text[index+1:index+5]) if index>=0 else ''
        date = re.search(r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, \d{4}\b',nearby)
        results.append(f'Title: {title}\nURL: {url}\nNewsroom date: {date[0] if date else "see linked article"}')
    return '\n---\n'.join([result,*results[:3]])


def execute(args):
    from helpers.answer_guidance import normalize_lookup
    query = next((value.strip() for field in ('query','search_query','q','query_or_url','text','term','search','input')
                  if isinstance(value:=args.get(field),str) and value.strip()),'')
    if not query:
        return "Error: 'query' argument is required for web_search."
    query = normalize_lookup(query)[:1000]
    if re.search(r'\b(?:latest|newest|current)\b',query,re.I):
        lookups={}
        if re.search(r'\biphones?\b',query,re.I):lookups['Apple']=apple_release_sources
        if re.search(r'\bsamsung\b',query,re.I) and re.search(r'\b(?:iphones?|phones?|smartphones?|flagships?|galaxy)\b',query,re.I):
            lookups['Samsung']=samsung_release_sources
        if lookups:
            from concurrent.futures import ThreadPoolExecutor
            def verified(entry):
                brand,lookup=entry
                try:return lookup() or f'{brand}: no current official model verified.'
                except (OSError,ValueError):return f'{brand}: no current official model verified.'
            with ThreadPoolExecutor(max_workers=len(lookups)) as pool:
                return '\n---\n'.join(pool.map(verified,lookups.items()))

    # Try duckduckgo_search library if installed
    try:
        from ddgs import DDGS
        results = []
        with DDGS(timeout=6) as ddgs:
            ddg_gen = ddgs.text(query, max_results=5)
            for r in ddg_gen:
                title = r.get("title", "")
                url = r.get("href", "")
                snippet = r.get("body", "")
                results.append(f"Title: {title}\nURL: {url}\nSnippet: {snippet}\n")
        if results:
            return "\n---\n".join(results)
    except Exception:
        pass

    # Fallback to direct DuckDuckGo HTML parsing
    try:
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
        req = urllib.request.Request(
            url,
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        )
        with urllib.request.urlopen(req, timeout=8) as response:
            html = response.read().decode('utf-8', errors='replace')

        results = []
        # Parse result blocks from DDG html
        matches = re.findall(r'<a class="result__url"[^>]*href="([^"]+)"[^>]*>[\s\S]*?<a class="result__snippet[^"]*"[^>]*>([\s\S]*?)</a>', html)
        for target_url, snippet_raw in matches[:5]:
            snippet = re.sub(r'<[^>]+>', '', snippet_raw).strip()
            results.append(f"URL: {target_url.strip()}\nSnippet: {snippet}\n")

        if results:
            return "\n---\n".join(results)
    except Exception:
        pass

    # Secondary fallback to Yahoo search parsing
    try:
        url = f"https://search.yahoo.com/search?p={urllib.parse.quote(query)}"
        req = urllib.request.Request(
            url,
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        )
        with urllib.request.urlopen(req, timeout=8) as response:
            html = response.read().decode('utf-8', errors='replace')

        results = []
        for match in re.finditer(r'<div class="compTitle[^"]*">', html):
            start_pos = match.start()
            region = html[start_pos:start_pos+3000]

            link_match = re.search(r'<a[^>]*href="([^"]+)"', region)
            if not link_match:
                continue
            redirect_url = link_match.group(1)

            ru_match = re.search(r'/RU=([^/]+)', redirect_url)
            target_url = urllib.parse.unquote(ru_match.group(1)) if ru_match else redirect_url

            title_match = re.search(r'<h3[^>]*>([\s\S]*?)</h3>', region)
            title = re.sub(r'<[^>]+>', '', title_match.group(1)).strip() if title_match else "Result"

            desc_match = re.search(r'<div class="compText\s+(?:aAbs|aDesc)[^"]*">([\s\S]*?)</div>', region)
            snippet = re.sub(r'<[^>]+>', '', desc_match.group(1)).strip() if desc_match else ""

            results.append(f"Title: {title}\nURL: {target_url}\nSnippet: {snippet}\n")

        if results:
            return "\n---\n".join(results[:5])
    except Exception:
        pass

    # The workspace also has a bounded public search client with a Bing RSS fallback.
    import asyncio
    import json
    from helpers.learning_web import search
    try:
        return json.dumps(asyncio.run(search(query)),ensure_ascii=False)
    except (ValueError,OSError):
        return "Error: No live search provider returned usable results. The current answer is unverified."


def apple_release_sources():
    """Find current Pro models from Apple's store and link matching announcements."""
    import concurrent.futures
    from datetime import date
    import http.client
    from helpers.learning_web import PageText,public_get

    def read(url):
        try:
            final,html,_=public_get(url)
            if urllib.parse.urlsplit(final).hostname not in ('www.apple.com','apple.com'):
                return None
            page=PageText(final)
            page.feed(html)
            return page
        except (ValueError,OSError,http.client.HTTPException):
            return None

    month=date.today().year*12+date.today().month-1
    archives=[f'https://www.apple.com/newsroom/archive/{index//12}/{index%12+1:02}/?page={page}'
              for index in range(month,month-3,-1) for page in (1,2)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        lineup,*news_pages=pool.map(read,('https://www.apple.com/iphone/',*archives))
    if not lineup:return ''
    models={}
    for link in lineup.links:
        path=urllib.parse.urlsplit(link['url'])
        match=re.fullmatch(r'/iphone-(\d+)-pro/?',path.path)
        if path.hostname=='www.apple.com' and match:
            models[int(match[1])]=link['url']
    if not models:return ''
    generation=max(models)
    result=[f'Apple currently links iPhone {generation} Pro from its live iPhone lineup.\nURL: {lineup.base}\nProduct page: {models[generation]}']
    seen=set()
    matches=[]
    for news in filter(None,news_pages):
        for link in news.links:
            url=urllib.parse.urlsplit(link['url'])
            if url.hostname!='www.apple.com' or not re.match(r'/newsroom/\d{4}/\d{2}/',url.path):continue
            if link['url'] in seen:continue
            title=' '.join(link['title'].split())
            if not re.match(r'^PRESS RELEASE Apple (?:debuts|introduces|announces|unveils|launches) (?:the |new )?iPhone\b',title,re.I):continue
            seen.add(link['url'])
            matches.append((link['url'],title))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for (_,title),article in zip(matches[:4],pool.map(read,[url for url,_ in matches[:4]])):
            if article:
                excerpts=list(dict.fromkeys(line for line in article.text if re.search(
                    r'\b(?:availability beginning|available beginning|available starting|pre-orders? begin|available on)\b',line,re.I)))
                if excerpts:
                    result.append(f'Title: {title}\nURL: {article.base}\nAvailability excerpt: '+ ' '.join(excerpts)[:900])
    if len(result)==1:result.append('The release date was not verified by this lookup.')
    return '\n---\n'.join(result)

