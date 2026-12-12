"""Resumable bounded HTTP ranges with whole-checkpoint SHA-256 verification."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import hashlib
from pathlib import Path
import shutil
import time
import urllib.request


def file_sha(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(4*1024*1024),b''): value.update(block)
    return value.hexdigest()


def download_resumable(url, destination, size, sha256, progress=None):
    """Append verified-size ranges to one staging file before verifying the full digest."""
    destination=Path(destination)
    if destination.is_file() and destination.stat().st_size==size:
        return
    destination.parent.mkdir(parents=True,exist_ok=True)
    staging=destination.with_name(destination.name+'.partial')
    with staging.open('a+b') as output:
        offset=output.tell()
        if offset>size:
            output.truncate(0)
            offset=0
        if progress:progress(offset)
        while offset<size:
            end=min(size-1,offset+16*1024*1024-1)
            length=end-offset+1
            request_url=url+('&' if '?' in url else '?')+f'v6range={offset}-{end}'
            request=urllib.request.Request(request_url,headers={'Range':f'bytes={offset}-{end}'})
            for attempt in range(3):
                try:
                    with urllib.request.urlopen(request,timeout=30) as response:
                        if response.status!=206 or response.headers.get('Content-Range')!=f'bytes {offset}-{end}/{size}':
                            raise OSError('Server returned the wrong byte range')
                        remaining=length
                        while remaining:
                            block=response.read(min(1024*1024,remaining))
                            if not block:raise OSError('Incomplete download range')
                            output.write(block)
                            remaining-=len(block)
                        if response.read(1):raise OSError('Download range exceeded its expected size')
                    output.flush()
                    break
                except OSError:
                    output.flush()
                    output.truncate(offset)
                    if attempt==2:raise
                    time.sleep(attempt+1)
            offset+=length
            if progress:progress(offset)
    if file_sha(staging)!=sha256:
        staging.unlink(missing_ok=True)
        raise ValueError(f'Download checksum did not match for {destination.name}.')
    staging.replace(destination)


def download(url,destination,size,sha256,workers=4,chunk_size=16*1024*1024,progress=None):
    destination=Path(destination).resolve()
    if size<=0 or len(sha256)!=64 or not 1<=workers<=8 or not 1<=chunk_size<=64*1024*1024:
        raise ValueError('Invalid checkpoint download limits')
    if destination.exists():
        if destination.stat().st_size==size and file_sha(destination)==sha256: return
        raise ValueError('Existing checkpoint does not match the pinned digest')
    destination.parent.mkdir(parents=True,exist_ok=True)
    parts=destination.parent/(destination.name+'.parts');parts.mkdir(exist_ok=True)
    count=(size+chunk_size-1)//chunk_size
    def fetch(index):
        start=index*chunk_size;end=min(size,start+chunk_size)-1;length=end-start+1
        path=parts/f'{index:06d}.part'
        if path.exists() and path.stat().st_size==length: return length
        temporary=path.with_suffix('.partial')
        # Distinct query avoids intermediaries serving a cached DIFFERENT range.
        request_url=url+('&' if '?' in url else '?')+'v6range='+str(start)
        for attempt in range(3):
            try:
                req=urllib.request.Request(request_url,headers={'Range':f'bytes={start}-{end}'})
                with urllib.request.urlopen(req,timeout=30) as response:
                    if response.status!=206 or response.headers.get('Content-Range')!=f'bytes {start}-{end}/{size}':
                        raise ValueError('Server did not return the requested checkpoint byte range')
                    written=0
                    with temporary.open('wb') as stream:
                        while written<length:
                            block=response.read(min(1024*1024,length-written))
                            if not block: raise OSError('Interrupted checkpoint range')
                            stream.write(block);written+=len(block)
                        if response.read(1): raise ValueError('Checkpoint range exceeds declared length')
                temporary.replace(path);return length
            except (OSError,ValueError):
                if attempt==2: raise
                time.sleep(attempt+1)
    completed=0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures=[pool.submit(fetch,index) for index in range(count)]
        try:
            for future in as_completed(futures):
                completed+=future.result()
                if progress: progress(completed,size)
        except Exception:
            for future in futures: future.cancel()
            raise
    # Assemble into a staging file; the final model name appears ONLY after hash validation.
    staging=destination.with_suffix(destination.suffix+'.assembling')
    with staging.open('wb') as output:
        for index in range(count):
            with (parts/f'{index:06d}.part').open('rb') as stream: shutil.copyfileobj(stream,output,1024*1024)
    if staging.stat().st_size!=size or file_sha(staging)!=sha256:
        raise ValueError('Checkpoint SHA-256 verification failed; final checkpoint not installed')
    staging.replace(destination)
    # Keep successfully downloaded ranges for resumption/audit; no recursive removal.
