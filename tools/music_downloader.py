import os
import re
import sys
import shutil
import tempfile
import unicodedata
import urllib.request
import urllib.parse
import json


name = "music_downloader"
description = "Downloads a list of songs from a local text file containing song titles (one per line). Use this ONLY when the user provides a file path to a text file containing song names. Do NOT use this for online URLs (Spotify, YouTube, etc.); use the 'rip_media' tool for URLs instead."
arguments = """  file_path: The path to the text file containing song titles (one per line).
  output_dir: The directory where songs should be saved. Defaults to the Music folder in your home directory."""

def resolve_ffmpeg_path():
    import shutil
    path = shutil.which("ffmpeg")
    if path:
        return path
    winget_ffmpeg = os.path.expanduser(r"~\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1-full_build\bin\ffmpeg.EXE")
    if os.path.exists(winget_ffmpeg):
        return winget_ffmpeg
    return "ffmpeg"

FFMPEG_PATH = resolve_ffmpeg_path()
DEFAULT_OUTPUT_DIR = os.path.join(os.path.expanduser("~"), "Music")
DEFAULT_FILE_PATH = os.path.join(DEFAULT_OUTPUT_DIR, "Songs to download.txt")

def sanitize(name):
    if not name:
        return "Unknown"
    # Remove invalid Windows path characters
    sanitized = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return sanitized if sanitized else "Unknown"

def normalize(s):
    if not s:
        return ""
    s = unicodedata.normalize('NFKD', s).encode('ASCII', 'ignore').decode('utf-8')
    return re.sub(r'[^a-z0-9\s]', '', s.lower()).strip()

def search_itunes(query):
    """
    Search for a song on the iTunes Search API.
    Returns a dict with title, artist, album, and artwork_url if found.
    """
    try:
        clean_q = query.strip()
        # Step 1: Search as-is (e.g. '7 Years' or 'A Horse with No Name')
        search_url = f"https://itunes.apple.com/search?term={urllib.parse.quote(clean_q)}&entity=song&limit=1"
        req = urllib.request.Request(search_url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode('utf-8'))
            if data.get("resultCount", 0) > 0:
                result = data["results"][0]
                artwork_url = result.get("artworkUrl100", "")
                if artwork_url:
                    artwork_url = artwork_url.replace("100x100bb.jpg", "600x600bb.jpg")
                return {
                    "title": result.get("trackName"),
                    "artist": result.get("artistName"),
                    "album": result.get("collectionName"),
                    "artwork_url": artwork_url,
                    "source": "itunes"
                }
        
        # Step 2: Fallback - if no results and starts with number, try stripping the number
        if re.match(r'^\d+\s+', clean_q):
            stripped_q = re.sub(r'^\d+\s+', '', clean_q).strip()
            search_url = f"https://itunes.apple.com/search?term={urllib.parse.quote(stripped_q)}&entity=song&limit=1"
            req = urllib.request.Request(search_url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=5) as response:
                data = json.loads(response.read().decode('utf-8'))
                if data.get("resultCount", 0) > 0:
                    result = data["results"][0]
                    artwork_url = result.get("artworkUrl100", "")
                    if artwork_url:
                        artwork_url = artwork_url.replace("100x100bb.jpg", "600x600bb.jpg")
                    return {
                        "title": result.get("trackName"),
                        "artist": result.get("artistName"),
                        "album": result.get("collectionName"),
                        "artwork_url": artwork_url,
                        "source": "itunes"
                    }
    except Exception as e:
        print(f"  iTunes API error for '{query}': {e}")
    return None

def parse_views(views_str):
    if not views_str:
        return 0
    views_str = str(views_str).strip().lower()
    match = re.search(r'([\d\.]+)\s*([km]?)', views_str)
    if not match:
        return 0
    val = float(match.group(1))
    mult = match.group(2)
    if mult == 'k':
        return int(val * 1000)
    elif mult == 'm':
        return int(val * 1000000)
    return int(val)

def calculate_score(result, query):
    r_type = result.get("resultType")
    if r_type not in ("song", "video"):
        return -1000
        
    title = result.get("title", "")
    norm_title = normalize(title)
    norm_query = normalize(query)
    
    # Text match score
    text_score = 0
    if norm_title == norm_query:
        text_score = 100
    else:
        # Strip parentheses/brackets
        clean_t = re.sub(r'\s*[\(\[][^\)\]]*[\)\]]', '', title)
        norm_clean_t = normalize(clean_t)
        if norm_clean_t == norm_query:
            text_score = 90
        elif norm_query in norm_title or norm_title in norm_query:
            text_score = 50
        elif norm_clean_t in norm_query or norm_query in norm_clean_t:
            text_score = 40
            
    # Artist match score
    artist_score = 0
    artists = [a.get("name") for a in result.get("artists", []) if a.get("name")]
    for artist in artists:
        norm_artist = normalize(artist)
        if norm_artist and (norm_artist in norm_query or norm_query in norm_artist):
            artist_score = 50
            break
            
    # Popularity score
    views = parse_views(result.get("views"))
    popularity_score = 0
    if views > 10000000:
        popularity_score = 30
    elif views > 1000000:
        popularity_score = 20
    elif views > 100000:
        popularity_score = 10
    elif views > 10000:
        popularity_score = 5
        
    type_bonus = 5 if r_type == "song" else 0
    
    return text_score + artist_score + popularity_score + type_bonus

def search_ytmusic_fallback(yt, query):
    """
    Fallback search on YouTube Music using scoring.
    """
    try:
        results = yt.search(query)
    except Exception as e:
        print(f"  YTMusic search error for '{query}': {e}")
        return None

    # Filter and score all search results
    scored_results = []
    for r in results:
        score = calculate_score(r, query)
        if score > -500:
            scored_results.append((score, r))
            
    if not scored_results:
        return None
        
    # Sort by score descending and select the best match
    scored_results.sort(key=lambda x: x[0], reverse=True)
    best_match = scored_results[0][1]
    
    video_id = best_match.get("videoId")
    title = best_match.get("title", query)
    artists = [a.get("name") for a in best_match.get("artists", []) if a.get("name")]
    artist = " & ".join(artists) if artists else "Unknown Artist"
    
    album = best_match.get("album")
    album_name = album.get("name") if album else None
    
    # Try to resolve album name
    if not album_name or album_name.lower() in ("single", "unknown", "unknown album"):
        album_name = "Single"
        try:
            # Search f"{title} {artist}" in songs category to get album name
            song_searches = yt.search(f"{title} {artist}", filter="songs")
            if song_searches:
                for s in song_searches[:3]:
                    # Verify artist name matches closely to avoid covers
                    s_artists = [a.get("name") for a in s.get("artists", []) if a.get("name")]
                    if any(normalize(a) in normalize(artist) or normalize(artist) in normalize(a) for a in s_artists):
                        s_album = s.get("album")
                        if s_album and s_album.get("name"):
                            album_name = s_album.get("name")
                            break
        except Exception:
            pass
            
    return {
        "videoId": video_id,
        "title": title,
        "artist": artist,
        "album": album_name,
        "artwork_url": best_match.get("thumbnails", [{}])[-1].get("url", ""),
        "source": "ytmusic"
    }

def download_artwork(url, dest_path):
    if not url:
        return False
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=10) as response:
            img_data = response.read()
        with open(dest_path, 'wb') as f:
            f.write(img_data)
        return True
    except Exception as e:
        print(f"  [Warning] Failed to download artwork: {e}")
        return False

def download_and_tag(yt, query, output_dir):
    print(f"\nProcessing: '{query}'")
    
    # 1. Try iTunes Search API
    metadata = search_itunes(query)
    is_fallback = False
    
    if not metadata:
        # Fallback to scored YTMusic search
        metadata = search_ytmusic_fallback(yt, query)
        is_fallback = True
        
    if not metadata:
        print(f"  [Error] No match found on search databases for '{query}'")
        return False
    
    title = metadata["title"]
    artist = metadata["artist"]
    album = metadata["album"]
    artwork_url = metadata.get("artwork_url")
    
    print(f"  Found ({metadata['source']}): '{title}' by '{artist}' (Album: '{album}')")
    
    # Create final directory: output_dir\Album\ if album is known, otherwise directly in output_dir
    def clean_album_folder(alb):
        if not alb:
            return "Unknown"
        # Remove common parenthetical additions like (Deluxe), [Remastered], (Special Edition), etc.
        cleaned = re.sub(
            r'\s*[\(\[][^\)\]]*(deluxe|remaster|anniversary|special|expanded|edition|explicit|clean|international|version|bonus|track|ep|lp)[^\)\]]*[\)\]]',
            '',
            alb,
            flags=re.IGNORECASE
        )
        cleaned = cleaned.strip().rstrip('-').strip()
        return cleaned if cleaned else alb

    safe_album = sanitize(album)
    safe_title = sanitize(title)
    
    # Merge different releases (Deluxe, Remaster, etc.) of the same album into the same folder
    cleaned_album = sanitize(clean_album_folder(album))
    
    # Treat singles as folders named after the song title itself
    if cleaned_album.lower() in ("single", "unknown", "unknown album", "unknownartist", "unknown_album") or safe_album.lower().endswith(" - single"):
        dest_dir = os.path.join(output_dir, safe_title)
    else:
        dest_dir = os.path.join(output_dir, cleaned_album)
        
    os.makedirs(dest_dir, exist_ok=True)
    final_path = os.path.join(dest_dir, f"{safe_title}.mp3")
    
    if os.path.exists(final_path):
        print(f"  [Info] Already exists: '{final_path}'")
        return True

    # Setup temp directory
    temp_dir = tempfile.mkdtemp(prefix="ytdl_")
    art_path = os.path.join(temp_dir, "cover.jpg")
    
    # Download artwork
    has_art = False
    if artwork_url:
        print(f"  Downloading cover art...")
        has_art = download_artwork(artwork_url, art_path)
        
    # Setup download target
    if is_fallback and metadata.get("videoId"):
        download_target = f"https://www.youtube.com/watch?v={metadata['videoId']}"
    else:
        download_target = f"ytsearch1:{title} {artist} audio"
    
    ydl_opts = {
        'format': 'bestaudio/best',
        'outtmpl': os.path.join(temp_dir, 'audio.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'windowsfilenames': True,
        'ffmpeg_location': FFMPEG_PATH,
        'writethumbnail': True,
        'nocheckcertificate': True,
        'geo_bypass': True,
        'extractor_args': {
            'youtube': {
                'player_client': ['android', 'web']
            }
        },
        'postprocessors': [
            {
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            },
            {
                'key': 'FFmpegThumbnailsConvertor',
                'format': 'jpg',
            }
        ]
    }
    
    try:
        import yt_dlp
        print(f"  Downloading audio...")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([download_target])
            
        # Locate downloaded MP3 in temp folder
        temp_mp3 = os.path.join(temp_dir, "audio.mp3")
        if not os.path.exists(temp_mp3):
            for f in os.listdir(temp_dir):
                if f.endswith(".mp3"):
                    temp_mp3 = os.path.join(temp_dir, f)
                    break
                    
        if not os.path.exists(temp_mp3):
            print(f"  [Error] Failed to locate downloaded MP3 file.")
            return False
            
        # Write ID3 tags
        print(f"  Tagging metadata (Title: {title}, Artist: {artist}, Album: {album})...")
        try:
            from mutagen.easyid3 import EasyID3
            from mutagen.mp3 import MP3
            from mutagen.id3 import ID3, APIC
            try:
                audio = EasyID3(temp_mp3)
            except Exception:
                audio = MP3(temp_mp3)
                audio.add_tags()
                audio = EasyID3(temp_mp3)
            audio['title'] = title
            audio['artist'] = artist
            audio['album'] = album
            audio.save(v2_version=3)
            
            # Embed artwork (prefer iTunes cover, fallback to YouTube video thumbnail)
            target_art = None
            if has_art and os.path.exists(art_path):
                target_art = art_path
            else:
                # Check for YouTube video thumbnail generated by yt-dlp
                fallback_art = os.path.join(temp_dir, "audio.jpg")
                if os.path.exists(fallback_art):
                    target_art = fallback_art
                    
            if target_art:
                print(f"  Embedding cover art...")
                audio = ID3(temp_mp3)
                with open(target_art, 'rb') as img:
                    audio.add(APIC(
                        encoding=3,
                        mime='image/jpeg',
                        type=3,
                        desc='Cover',
                        data=img.read()
                    ))
                audio.save(v2_version=3)
            else:
                print("  [Warning] No cover art found to embed.")
        except Exception as e:
            print(f"  [Warning] Mutagen tagging failed: {e}")
            
        # Move file to final location
        shutil.move(temp_mp3, final_path)
        print(f"  [Success] Saved to: '{final_path}'")
        return True
        
    except Exception as e:
        print(f"  [Error] Download/Process failed: {e}")
        return False
    finally:
        # Cleanup temp directory
        try:
            shutil.rmtree(temp_dir)
        except Exception:
            pass

def run_batch_download(file_path=None, output_dir=None):
    if not file_path:
        file_path = DEFAULT_FILE_PATH
    if not output_dir:
        output_dir = DEFAULT_OUTPUT_DIR
        
    if not os.path.exists(file_path):
        print(f"Error: Song list file '{file_path}' does not exist.")
        return
        
    print(f"Reading songs from: {file_path}")
    print(f"Saving directly to Album folders at: {output_dir}")
    
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
        
    songs = []
    for line in lines:
        cleaned = line.strip()
        if cleaned:
            songs.append(cleaned)
            
    print(f"Found {len(songs)} songs to process.")
    
    if not songs:
        print("No songs found in file.")
        return
        
    yt = YTMusic()
    success_count = 0
    fail_count = 0
    
    for i, song in enumerate(songs, 1):
        print(f"\n--- Song {i}/{len(songs)} ---")
        try:
            success = download_and_tag(yt, song, output_dir)
            if success:
                success_count += 1
            else:
                fail_count += 1
        except Exception as e:
            print(f"  Unexpected error: {e}")
            fail_count += 1
            
    print(f"\nBatch download finished!")
    print(f"Successfully processed: {success_count}")
    print(f"Failed: {fail_count}")

def execute(args):
    file_path = args.get("file_path", DEFAULT_FILE_PATH)
    output_dir = args.get("output_dir", DEFAULT_OUTPUT_DIR)
    run_batch_download(file_path, output_dir)
    return "Batch download completed. Check terminal output for details."
