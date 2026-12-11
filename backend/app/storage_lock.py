"""Cross-process exclusive lock for the supported single-backend layout."""
from pathlib import Path
from sqlalchemy.engine.url import make_url
from app.config import get_settings


def sqlite_path() -> Path:
    url = make_url(get_settings().database_url)
    if url.get_backend_name() != 'sqlite' or not url.database or url.database == ':memory:':
        raise RuntimeError('Offline backup supports file-backed SQLite only')
    return Path(url.database).resolve()


class StorageLock:
    def __init__(self): self.handle = None

    def __enter__(self):
        path = sqlite_path().parent / '.rag-storage.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = path.open('a+b')
        if self.handle.tell() == 0:
            self.handle.write(b'0')
            self.handle.flush()
        self.handle.seek(0)
        try:
            if __import__('os').name == 'nt':
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            self.handle = None
            raise RuntimeError('Storage is in use; stop the backend before backup or restore') from None
        return self

    def __exit__(self, *_):
        if self.handle:
            self.handle.seek(0)
            if __import__('os').name == 'nt':
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()
            self.handle = None
