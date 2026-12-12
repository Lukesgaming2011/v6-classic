import os
import sys
import re
import glob
import shutil
import urllib.request
import urllib.parse
import json
import subprocess
import tempfile
import yt_dlp

def log_print(msg):
    verbose = getattr(sys.modules.get('__main__'), 'VERBOSE', False)
    if verbose:
        print(msg)


name = "rip_media"
description = "Downloads videos or extracts audio/music from YouTube links, Spotify song/playlist links, or general search queries. IMPORTANT: You must decide whether the user wants audio (mp3) or video (mp4) from the context of their query; there is no default format parameter. You can pass natural language search queries directly (e.g. 'newest Zelda trailer') without using web_search first."
arguments = """  query_or_url: The search query, YouTube video URL, or Spotify song/playlist URL to download.
  format: The output format. Use 'mp3' for audio/music or 'mp4' for video files. (Required)
  output_dir: Optional path to the directory where the file should be saved. If not specified, defaults to the user's default downloads directory.
  force_download: Optional. Set to 'true' to download and overwrite even if the song already exists.
  skip_existing: Optional. Set to 'true' to automatically skip songs that already exist locally when downloading a playlist."""

def sanitize_filename(name):
    return re.sub(r'[\\/*?:"<>|]', "", name).strip()

def resolve_spotify_link(url):
    match = re.search(r'spotify\.com/track/([a-zA-Z0-9]+)|spotify:track:([a-zA-Z0-9]+)', url)
    if not match:
        return url
    track_id = match.group(1) or match.group(2)
    embed_url = f"https://open.spotify.com/embed/track/{track_id}"
    try:
        req = urllib.request.Request(embed_url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
        with urllib.request.urlopen(req, timeout=10) as response:
            html = response.read().decode('utf-8', errors='replace')
        
        scripts = re.findall(r'<script[^>]*>(.*?)</script>', html, re.DOTALL)
        for s in scripts:
            s = s.strip()
            if s.startswith('{"props":') or '"pageProps"' in s:
                data = json.loads(s)
                entity = data.get("props", {}).get("pageProps", {}).get("state", {}).get("data", {}).get("entity", {})
                if entity and entity.get("type") == "track":
                    name = entity.get("name")
                    artists = ", ".join([a.get("name", "") for a in entity.get("artists", [])])
                    return f"{name} - {artists} audio" if artists else f"{name} audio"
    except Exception as e:
        log_print(f"[Warning] Failed to resolve Spotify track link: {e}")
    
    # Fallback to Title Tag method
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
        with urllib.request.urlopen(req, timeout=5) as response:
            html = response.read().decode('utf-8', errors='replace')
        title_match = re.search(r'<title>(.*?)</title>', html, re.IGNORECASE)
        if title_match:
            raw_title = title_match.group(1)
            clean_query = raw_title.replace(" | Spotify", "")
            clean_query = re.sub(r'\s+-\s+song(?: and lyrics)? by\s+', ' ', clean_query)
            return clean_query + " audio"
    except Exception as e:
        log_print(f"[Warning] Fallback Spotify link resolution failed: {e}")
        
    return url

def resolve_spotify_playlist(url):
    match = re.search(r'spotify\.com/playlist/([a-zA-Z0-9]+)|spotify:playlist:([a-zA-Z0-9]+)', url)
    if not match:
        return None
    playlist_id = match.group(1) or match.group(2)
    embed_url = f"https://open.spotify.com/embed/playlist/{playlist_id}"
    try:
        req = urllib.request.Request(embed_url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
        with urllib.request.urlopen(req, timeout=10) as response:
            html = response.read().decode('utf-8', errors='replace')
        
        # Locate the JSON block containing playlist tracks
        scripts = re.findall(r'<script[^>]*>(.*?)</script>', html, re.DOTALL)
        for s in scripts:
            s = s.strip()
            if s.startswith('{"props":') or '"pageProps"' in s:
                data = json.loads(s)
                entity = data.get("props", {}).get("pageProps", {}).get("state", {}).get("data", {}).get("entity", {})
                if entity and entity.get("type") == "playlist":
                    playlist_name = entity.get("name", "Unknown Playlist")
                    track_list = entity.get("trackList", [])
                    tracks = []
                    for item in track_list:
                        title = item.get("title")
                        artist = item.get("subtitle", "")
                        if title:
                            tracks.append({
                                "title": title,
                                "artist": artist,
                                "query": f"{title} - {artist} audio" if artist else f"{title} audio"
                            })
                    return playlist_name, tracks
    except Exception as e:
        log_print(f"[Warning] Failed to resolve Spotify playlist: {e}")
    return None

def check_song_exists_locally(title, artist, dest_dir, expected_ext):
    if not os.path.exists(dest_dir):
        return None
    # Clean titles for loose matching
    clean_title = re.sub(r'[^a-zA-Z0-9]', '', title.lower())
    if not clean_title:
        return None
        
    # Get major artist words
    artist_words = []
    if artist:
        words = re.findall(r'[a-zA-Z0-9]+', artist.lower())
        ignore_artist_words = {'of', 'the', 'and', 'with', 'feat', 'ft', 'vs', 'prod', 'by', 'co'}
        artist_words = [w for w in words if w not in ignore_artist_words and len(w) > 1]
        # If all words were filtered or short, keep them all
        if not artist_words and words:
            artist_words = words
            
    for fname in os.listdir(dest_dir):
        if fname.lower().endswith(f".{expected_ext}"):
            name_part = os.path.splitext(fname)[0].lower()
            clean_fname = re.sub(r'[^a-zA-Z0-9]', '', name_part)
            
            # Check if title matches
            if clean_title in clean_fname:
                # If artist was provided, check for artist overlap
                if artist_words:
                    # Match if clean_artist is in clean_fname OR at least one major artist word is in clean_fname
                    clean_artist = "".join(artist_words)
                    if clean_artist in clean_fname or any(w in clean_fname for w in artist_words):
                        return os.path.join(dest_dir, fname)
                else:
                    # If no artist provided, matching title is sufficient
                    return os.path.join(dest_dir, fname)
    return None

def download_single_track(query_or_url, format_choice, output_dir, ffmpeg_path, force_download=False):
    # Resolve Spotify link to search query
    resolved_query = None
    if "spotify.com" in query_or_url or "spotify:track:" in query_or_url:
        resolved_query = resolve_spotify_link(query_or_url)
        if resolved_query != query_or_url:
            # Clean and split the query (e.g. "Song - Artist audio")
            # to check if the track exists locally before doing anything else
            dest_dir = output_dir
            if not dest_dir:
                user_profile = os.environ.get("USERPROFILE", os.path.expanduser("~"))
                dest_dir = os.path.join(user_profile, "Videos" if format_choice == "mp4" else "Music")
            
            expected_ext = 'mp4' if format_choice == "mp4" else 'mp3'
            parts = resolved_query.replace(" audio", "").split(" - ")
            if len(parts) >= 2:
                title = parts[0]
                artist = parts[1]
                local_path = check_song_exists_locally(title, artist, dest_dir, expected_ext)
                if local_path and not force_download:
                    return f"EXISTS: The track '{title}' by '{artist}' already exists in your library at: {local_path}. Ask the user: 'Hey, you already got this song in that library! Do you still want me to download it?'"
            query_or_url = resolved_query

    # If it is a query and not a URL, prepare ytsearch target
    if query_or_url.startswith("http://") or query_or_url.startswith("https://"):
        search_target = query_or_url
    else:
        search_target = f"ytsearch1:{query_or_url}"

    # For general queries, we can check file existence using extract_info with download=False
    if not force_download:
        try:
            ydl_opts_info = {
                'quiet': True,
                'no_warnings': True,
                'ffmpeg_location': ffmpeg_path,
                'extractor_args': {
                    'youtube': {
                        'player_client': ['android', 'web']
                    }
                }
            }
            with yt_dlp.YoutubeDL(ydl_opts_info) as ydl:
                info = ydl.extract_info(search_target, download=False)
                if 'entries' in info:
                    info = info['entries'][0]
                raw_title = info.get('title', 'Unknown Title')
                safe_name = sanitize_filename(raw_title)
                expected_ext = 'mp4' if format_choice == "mp4" else 'mp3'
                
                dest_dir = output_dir
                if not dest_dir:
                    user_profile = os.environ.get("USERPROFILE", os.path.expanduser("~"))
                    dest_dir = os.path.join(user_profile, "Videos" if format_choice == "mp4" else "Music")
                
                final_dest_path = os.path.join(dest_dir, f"{safe_name}.{expected_ext}")
                if os.path.exists(final_dest_path):
                    return f"EXISTS: The file '{safe_name}.{expected_ext}' already exists in your library at: {final_dest_path}. Ask the user: 'Hey, you already got this song in that library! Do you still want me to download it?'"
        except Exception as e:
            log_print(f"[Warning] Failed to pre-check track info: {e}")

    # Setup temp directory for the download process
    temp_dir = tempfile.mkdtemp(prefix="ripper_")
    os.makedirs(temp_dir, exist_ok=True)

    is_video = (format_choice == "mp4")
    ydl_opts = {
        'outtmpl': os.path.join(temp_dir, '%(title)s.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'windowsfilenames': True,
        'ffmpeg_location': ffmpeg_path,
        'extractor_args': {
            'youtube': {
                'player_client': ['android', 'web']
            }
        }
    }

    if is_video:
        ydl_opts['format'] = 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best'
        ydl_opts['postprocessors'] = [
            {'key': 'FFmpegMetadata'},
            {'key': 'EmbedThumbnail'}
        ]
        expected_ext = 'mp4'
    else:
        ydl_opts['format'] = 'bestaudio/best'
        ydl_opts['writethumbnail'] = False
        ydl_opts['postprocessors'] = [
            {'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'},
            {'key': 'FFmpegMetadata'}
        ]
        expected_ext = 'mp3'

    try:
        log_print(f"Downloading from: {search_target} ...")
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(search_target, download=True)
            if 'entries' in info:
                # In case of playlist or search results, take first entry
                info = info['entries'][0]
            orig_filepath = ydl.prepare_filename(info)

        base_name = os.path.splitext(orig_filepath)[0]
        final_file_path = os.path.abspath(f"{base_name}.{expected_ext}")

        # Predict and verify physical file placement
        if not os.path.exists(final_file_path):
            possible_matches = glob.glob(f"{glob.escape(base_name)}.{expected_ext}")
            if possible_matches:
                final_file_path = os.path.abspath(possible_matches[0])
            else:
                files = glob.glob(os.path.join(temp_dir, f"*.{expected_ext}"))
                if files:
                    files.sort(key=os.path.getmtime, reverse=True)
                    final_file_path = os.path.abspath(files[0])
                else:
                    return f"Error: Could not locate the downloaded file at {final_file_path}"

        raw_title = info.get('title', 'Unknown Title')
        safe_name = sanitize_filename(raw_title)

        # Cover Art Injection for Audio
        if not is_video:
            try:
                search_q = urllib.parse.quote(raw_title)
                url = f"https://itunes.apple.com/search?term={search_q}&entity=song&limit=1"
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                resp = urllib.request.urlopen(req, timeout=5).read()
                data = json.loads(resp)
                if data['resultCount'] > 0:
                    high_res_art = data['results'][0]['artworkUrl100'].replace('100x100bb.jpg', '600x600bb.jpg')
                    art_path = os.path.join(temp_dir, f"{safe_name}_cover.jpg")
                    
                    req = urllib.request.Request(high_res_art, headers={'User-Agent': 'Mozilla/5.0'})
                    art_data = urllib.request.urlopen(req, timeout=5).read()
                    with open(art_path, 'wb') as f:
                        f.write(art_data)
                        
                    # Embed via FFmpeg
                    temp_file = final_file_path + ".tmp." + expected_ext
                    if os.path.exists(final_file_path):
                        os.rename(final_file_path, temp_file)
                        cmd = [
                            ffmpeg_path, '-y', '-i', temp_file, '-i', art_path,
                            '-map', '0:0', '-map', '1:0', '-c', 'copy',
                            '-id3v2_version', '3',
                            '-metadata:s:v', 'title="Album cover"',
                            '-metadata:s:v', 'comment="Cover (front)"',
                            final_file_path
                        ]
                        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        if os.path.exists(final_file_path):
                            os.remove(temp_file)
                        else:
                            os.rename(temp_file, final_file_path)
            except Exception as e:
                log_print(f"[Warning] Cover Art Injection failed: {e}")

        # Embed Lyrics for Audio
        if not is_video and os.path.exists(final_file_path):
            try:
                l_title = raw_title
                clean_t = re.sub(r'\s*[\(\[][^\)\]]*(official|video|audio|lyrics|hd|4k|remaster|explicit|clean)[^\)\]]*[\)\]]', '', l_title, flags=re.IGNORECASE).strip()
                l_artist = ""
                if " - " in clean_t:
                    parts = clean_t.split(" - ", 1)
                    l_artist = parts[0].strip()
                    clean_t = parts[1].strip()
                
                params = {"track_name": clean_t}
                if l_artist:
                    params["artist_name"] = l_artist
                
                req_url = "https://lrclib.net/api/get?" + urllib.parse.urlencode(params)
                l_req = urllib.request.Request(req_url, headers={'User-Agent': 'GemmaV6/1.0'})
                with urllib.request.urlopen(l_req, timeout=4) as l_resp:
                    l_data = json.loads(l_resp.read().decode('utf-8'))
                    lyrics = l_data.get("plainLyrics")
                    if lyrics:
                        from mutagen.id3 import ID3, USLT
                        try:
                            audio = ID3(final_file_path)
                        except Exception:
                            audio = ID3()
                        audio.delall("USLT")
                        audio.add(USLT(encoding=3, lang='eng', desc='', text=lyrics))
                        audio.save(final_file_path)
                        log_print(f"[Info] Embedded {len(lyrics)} chars of lyrics into ID3 metadata.")
            except Exception as e:
                log_print(f"[Warning] Lyrics embedding skipped: {e}")

        # Destination placement
        dest_dir = output_dir
        if not dest_dir:
            # Fallback default location (Music or Videos directory on user's system)
            user_profile = os.environ.get("USERPROFILE", os.path.expanduser("~"))
            if is_video:
                dest_dir = os.path.join(user_profile, "Videos")
            else:
                dest_dir = os.path.join(user_profile, "Music")

        os.makedirs(dest_dir, exist_ok=True)
        final_dest_path = os.path.join(dest_dir, f"{safe_name}.{expected_ext}")

        # Move file to final location
        shutil.move(final_file_path, final_dest_path)

        # Cleanup temp directory
        try:
            shutil.rmtree(temp_dir)
        except Exception:
            pass

        return f"Success: Media downloaded and saved to: {os.path.abspath(final_dest_path)}"

    except Exception as e:
        # Try to clean up temp files
        try:
            shutil.rmtree(temp_dir)
        except Exception:
            pass
        return f"Error downloading media: {e}"

def execute(args):
    query_or_url = args.get("query_or_url")
    format_choice = args.get("format")
    output_dir = args.get("output_dir")
    force_download = str(args.get("force_download", "")).strip().lower() == "true"
    skip_existing = str(args.get("skip_existing", "")).strip().lower() == "true"

    if not query_or_url:
        return "Error: 'query_or_url' argument is required."
    if not format_choice:
        return "Error: 'format' argument is required. Use 'mp3' or 'mp4'."

    format_choice = format_choice.strip().lower()
    if format_choice not in ("mp3", "mp4"):
        return f"Error: Unsupported format '{format_choice}'. Must be 'mp3' or 'mp4'."

    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        # Fallback check Gyan FFmpeg path that we detected on user's system
        winget_ffmpeg = os.path.expanduser(r"~\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1-full_build\bin\ffmpeg.EXE")
        if os.path.exists(winget_ffmpeg):
            ffmpeg_path = winget_ffmpeg
        else:
            return "Error: FFmpeg was not found on the system PATH. Make sure it is installed."

    # Check if this is a Spotify playlist link
    if ("spotify.com" in query_or_url and "/playlist/" in query_or_url) or "spotify:playlist:" in query_or_url:
        playlist_info = resolve_spotify_playlist(query_or_url)
        if not playlist_info:
            return f"Error: Failed to resolve Spotify playlist URL: {query_or_url}"

        playlist_name, tracks = playlist_info
        if not tracks:
            return f"Error: No tracks found in Spotify playlist '{playlist_name}'."

        # Setup destination directory
        dest_dir = output_dir
        if not dest_dir:
            user_profile = os.environ.get("USERPROFILE", os.path.expanduser("~"))
            if format_choice == "mp4":
                dest_dir = os.path.join(user_profile, "Videos")
            else:
                dest_dir = os.path.join(user_profile, "Music")

        safe_playlist_name = sanitize_filename(playlist_name)
        playlist_dest_dir = os.path.join(dest_dir, safe_playlist_name)
        
        # Check for existing files and filter out duplicates
        tracks_to_download = []
        skipped_count = 0
        expected_ext = 'mp4' if format_choice == "mp4" else 'mp3'
        
        for track in tracks:
            if not force_download and check_song_exists_locally(track["title"], track["artist"], playlist_dest_dir, expected_ext):
                skipped_count += 1
            else:
                tracks_to_download.append(track)
                
        if skipped_count > 0:
            log_print(f"Skipping {skipped_count} tracks that already exist in your library.")
            
        if not tracks_to_download:
            return f"Success: All songs in Spotify playlist '{playlist_name}' already exist locally in: {os.path.abspath(playlist_dest_dir)}"

        log_print(f"Found playlist: {playlist_name} with {len(tracks_to_download)} tracks to download. Starting downloads...")

        os.makedirs(playlist_dest_dir, exist_ok=True)
        success_count = 0
        failed_tracks = []

        for i, track in enumerate(tracks_to_download):
            track_title = track["title"]
            track_artist = track["artist"]
            track_query = track["query"]
            log_print(f"[{i+1}/{len(tracks_to_download)}] Downloading: '{track_title}' by '{track_artist}'...")
            
            result = download_single_track(track_query, format_choice, playlist_dest_dir, ffmpeg_path, force_download=True)
            if result.startswith("Success:"):
                success_count += 1
            else:
                log_print(f"Failed to download '{track_title}': {result}")
                failed_tracks.append(f"'{track_title}' by '{track_artist}' ({result})")

        status_msg = f"Success: Spotify playlist '{playlist_name}' processed. Downloaded {success_count}/{len(tracks_to_download)} tracks to: {os.path.abspath(playlist_dest_dir)}"
        if failed_tracks:
            status_msg += "\nFailed tracks:\n" + "\n".join(failed_tracks)
        return status_msg

    # Download single media
    return download_single_track(query_or_url, format_choice, output_dir, ffmpeg_path, force_download=force_download)
