import os
import time
import hashlib
import tempfile
import threading
from queue import Queue
from pathlib import Path

from helpers.model_context import runtime_config
from helpers.task_runtime import CURRENT, TaskCancelled, follow_background_job

class TransferJob:
    def __init__(self, job_id, source, destination, action="move"):
        self.job_id = job_id
        self.source = os.path.abspath(source)
        self.destination = destination
        self.action = action.lower().strip()  # 'move' or 'copy'
        self.status = "queued"  # queued, transferring, verifying, completed, failed, cancelled
        self.total_bytes = 0
        self.transferred_bytes = 0
        self.current_file = ""
        self.files_completed = 0
        self.files_total = 0
        self.speed_mbps = 0.0
        self.error_message = ""
        self.start_time = None
        self.end_time = None
        self.cancel_requested = False
        self.task = CURRENT.get()

class NetworkTransferManager:
    def __init__(self):
        self.jobs = {}
        self.lock = threading.Lock()
        self.queue = Queue()
        self.job_counter = 0
        self.worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker_thread.start()

    def _get_next_job_id(self):
        with self.lock:
            self.job_counter += 1
            return f"job_{self.job_counter}"

    def resolve_destination(self, dest):
        destination = (dest or '').strip()
        if not destination or destination.lower() == 'media':
            config = runtime_config(Path(__file__).resolve().parents[1])
            destination = str(config.get('paths', {}).get('network_dir') or '').strip()
        if destination.lower() in ('z', 'z:'):
            destination = 'Z:\\'
        return os.path.expanduser(destination)

    def submit_transfer(self, source, destination="", action="move"):
        source_path = os.path.abspath(os.path.expanduser(source))
        if not os.path.exists(source_path):
            return None, f"Error: Source path '{source_path}' does not exist."

        dest_path = self.resolve_destination(destination)
        if not dest_path:
            return None, "Error: Specify a destination or configure paths.network_dir in config.json."
        
        job_id = self._get_next_job_id()
        job = TransferJob(job_id, source_path, dest_path, action=action)
        
        # Calculate total files and bytes
        if os.path.isfile(source_path):
            job.files_total = 1
            job.total_bytes = os.path.getsize(source_path)
        elif os.path.isdir(source_path):
            total_b = 0
            count = 0
            for root, _, files in os.walk(source_path):
                for f in files:
                    fp = os.path.join(root, f)
                    total_b += os.path.getsize(fp)
                    count += 1
            job.files_total = count
            job.total_bytes = total_b

        with self.lock:
            self.jobs[job_id] = job

        self.queue.put(job_id)
        follow_background_job("Network transfer", lambda: job.status,
                              lambda: self.cancel(job_id), ("queued", "transferring", "verifying"))
        return job_id, f"Queued background transfer '{os.path.basename(source_path)}' -> '{dest_path}' ({job.files_total} files, {job.total_bytes / (1024*1024):.1f} MB)."

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return False
            if job.status in ("queued", "transferring", "verifying"):
                job.cancel_requested = True
            return True

    def cancel_all(self):
        with self.lock:
            for job in self.jobs.values():
                if job.status in ("queued", "transferring", "verifying"):
                    job.cancel_requested = True

    def _worker_loop(self):
        while True:
            job_id = self.queue.get()
            try:
                with self.lock:
                    job = self.jobs[job_id]
                self._process_job(job)
            finally:
                self.queue.task_done()

    @staticmethod
    def _checkpoint(job):
        if job.cancel_requested or (job.task and job.task.cancelled.is_set()):
            raise TaskCancelled("Transfer cancelled.")

    def _calculate_checksum(self, file_path, job):
        hasher = hashlib.md5()
        with open(file_path, "rb") as source:
            while True:
                self._checkpoint(job)
                chunk = source.read(1024 * 1024)
                if not chunk:
                    return hasher.digest()
                hasher.update(chunk)

    def _transfer_single_file(self, src_file, dest_dir, job):
        self._checkpoint(job)
        filename = os.path.basename(src_file)
        final_target = os.path.join(dest_dir, filename)
        if os.path.exists(final_target) and os.path.samefile(src_file, final_target):
            raise ValueError("Source and destination refer to the same file.")
        os.makedirs(dest_dir, exist_ok=True)
        job.current_file = filename
        job.status = "transferring"
        source_hash = hashlib.md5()
        last_time = time.monotonic()
        last_bytes = job.transferred_bytes
        temp_target = None

        try:
            with open(src_file, "rb") as source, tempfile.NamedTemporaryFile(
                    dir=dest_dir, prefix=".v6-transfer-", suffix=".part", delete=False) as partial:
                temp_target = partial.name
                original = os.fstat(source.fileno())
                while True:
                    self._checkpoint(job)
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    partial.write(chunk)
                    source_hash.update(chunk)
                    with self.lock:
                        job.transferred_bytes += len(chunk)
                        now = time.monotonic()
                        if now - last_time >= 0.5:
                            job.speed_mbps = (job.transferred_bytes - last_bytes) / ((now - last_time) * 1024**2)
                            last_time, last_bytes = now, job.transferred_bytes

            job.status = "verifying"
            if (os.path.getsize(temp_target) != original.st_size
                    or self._calculate_checksum(temp_target, job) != source_hash.digest()):
                raise OSError(f"Verification failed for '{filename}'. Source file preserved.")

            with self.lock:
                current = os.stat(src_file)
                if (not os.path.samestat(original, current)
                        or (original.st_size, original.st_mtime_ns) != (current.st_size, current.st_mtime_ns)):
                    raise OSError(f"Source '{filename}' changed during the transfer.")
                self._checkpoint(job)
                os.replace(temp_target, final_target)
                if job.action == "move":
                    os.remove(src_file)
                job.files_completed += 1
        finally:
            if temp_target and os.path.exists(temp_target):
                os.remove(temp_target)

    def _process_job(self, job):
        job.start_time = time.time()
        try:
            self._checkpoint(job)
            if os.path.isfile(job.source):
                dest_dir = job.destination
                if os.path.splitext(job.destination)[1] and not os.path.isdir(dest_dir):
                    dest_dir = os.path.dirname(os.path.abspath(dest_dir))
                self._transfer_single_file(job.source, dest_dir, job)

            elif os.path.isdir(job.source):
                target_base = os.path.realpath(os.path.join(job.destination, os.path.basename(job.source)))
                source = os.path.realpath(job.source)
                if os.path.normcase(target_base + os.sep).startswith(os.path.normcase(source.rstrip(os.sep) + os.sep)):
                    raise ValueError("The destination is within the source folder.")
                visited = []
                for root, _, files in os.walk(job.source):
                    self._checkpoint(job)
                    visited.append(root)
                    dest_dir = os.path.join(target_base, os.path.relpath(root, job.source))
                    for name in files:
                        self._transfer_single_file(os.path.join(root, name), dest_dir, job)
                if job.action == "move":
                    for folder in reversed(visited):
                        self._checkpoint(job)
                        try:
                            os.rmdir(folder)
                        except OSError:
                            pass
            else:
                raise FileNotFoundError(job.source)
            job.status = "completed"
        except TaskCancelled as exc:
            job.status = "cancelled"
            job.error_message = str(exc)
        except Exception as exc:
            job.status = "failed"
            job.error_message = str(exc)
        finally:
            job.end_time = time.time()

    def get_active_jobs(self):
        with self.lock:
            return [j for j in self.jobs.values() if j.status in ("queued", "transferring", "verifying")]

    def get_all_jobs(self):
        with self.lock:
            return list(self.jobs.values())

    def get_progress_status_line(self):
        active = self.get_active_jobs()
        if not active:
            return ""

        job = active[0]
        pct = 0
        if job.total_bytes > 0:
            pct = int((job.transferred_bytes / job.total_bytes) * 100)
            pct = min(100, max(0, pct))

        # Progress bar formatting (10 blocks)
        filled = int(pct / 10)
        bar = "█" * filled + "░" * (10 - filled)

        file_name = job.current_file or os.path.basename(job.source)
        if len(file_name) > 20:
            file_name = file_name[:17] + "..."

        speed_str = f"{job.speed_mbps:.1f} MB/s" if job.status == "transferring" else job.status.capitalize()
        dest_name = os.path.basename(job.destination.rstrip("\\/")) or job.destination

        return f"\033[93m[Network Transfer: {bar} {pct}% | {speed_str} | {file_name} → {dest_name} | {job.files_completed+1}/{job.files_total}]\033[0m"

# Global singleton transfer manager
transfer_manager = NetworkTransferManager()
