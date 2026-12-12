import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from helpers.checkpoint_download import download, download_resumable

DATA=bytes(range(256))*16


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        start,end=map(int,self.headers['Range'][6:].split('-'))
        body=DATA[start:end+1]
        self.send_response(206)
        self.send_header('Content-Range',f'bytes {start}-{end}/{len(DATA)}')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers();self.wfile.write(body)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url=f'http://127.0.0.1:{self.server.server_port}/weights'
        self.path=Path(self.folder.name)/'model.safetensors'
        self.sha=hashlib.sha256(DATA).hexdigest()

    def test_verified_assembly_and_resume(self):
        progress=[]
        download(self.url,self.path,len(DATA),self.sha,workers=2,chunk_size=1024,progress=lambda done,total:progress.append(done))
        self.assertEqual(self.path.read_bytes(),DATA)
        self.assertEqual(progress[-1],len(DATA))
        # A finished checkpoint is reusable even with no network server.
        download('http://127.0.0.1:1',self.path,len(DATA),self.sha,chunk_size=1024)

    def test_corruption_never_installs_final_model(self):
        with self.assertRaises(ValueError):
            download(self.url,self.path,len(DATA),'0'*64,workers=2,chunk_size=1024)
        self.assertFalse(self.path.exists())

    def test_existing_wrong_checkpoint_is_not_overwritten(self):
        self.path.write_bytes(b'keep')
        with self.assertRaises(ValueError): download(self.url,self.path,len(DATA),self.sha)
        self.assertEqual(self.path.read_bytes(),b'keep')

    def test_single_staging_file_resumes_and_is_verified(self):
        staging=self.path.with_name(self.path.name+'.partial')
        staging.write_bytes(DATA[:1000])
        progress=[]
        download_resumable(self.url,self.path,len(DATA),self.sha,progress.append)
        self.assertEqual(progress,[1000,len(DATA)])
        self.assertEqual(self.path.read_bytes(),DATA)
        self.assertFalse(staging.exists())

    def test_bad_resumed_checksum_keeps_the_checkpoint_uninstalled(self):
        staging=self.path.with_name(self.path.name+'.partial')
        staging.write_bytes(b'wrong prefix')
        with self.assertRaisesRegex(ValueError,'checksum'):
            download_resumable(self.url,self.path,len(DATA),self.sha)
        self.assertFalse(self.path.exists())


if __name__=='__main__': unittest.main()
