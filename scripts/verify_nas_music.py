"""Read-only integration check against the configured NAS; prints no library metadata."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from helpers.nas_music import NasMusic
from mutagen import File
library=NasMusic();library.scan()
print('NAS files indexed:',len(library.rows),flush=True)
for path,_,_ in library.rows[:100]:
    try:
        tags=File(path,easy=True)
        if tags and tags.get('title') and tags.get('artist'):
            result=library.lookup(tags['title'][0],tags['artist'][0])
            assert result['state']=='found',result['state']
            print('Existing tagged song lookup: found',flush=True)
            break
    except (ValueError,OSError):continue
else:print('No tagged fixture available among first 100 files',flush=True)
