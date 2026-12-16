"""Local-only SQLite voice profiles. No remotely accessible voice assets endpoint."""
import sqlite3
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
from .config import settings


def data_paths():
    root = settings().data_dir
    voices = root / 'voices'
    voices.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root / 'echoforge.sqlite3', voices


def connect():
    db, _ = data_paths()
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute('''CREATE TABLE IF NOT EXISTS voices (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, reference_text TEXT NOT NULL,
        filename TEXT NOT NULL, consent_attested INTEGER NOT NULL,
        created_at TEXT NOT NULL)''')
    conn.commit()
    return conn


def add_voice(name: str, reference_text: str, wav: bytes):
    db, folder = data_paths()
    voice_id = str(uuid4())
    filename = voice_id + '.wav'
    p = folder / filename
    p.write_bytes(wav)
    try:
        p.chmod(0o600)
    except OSError:
        pass  # Windows may not support POSIX permissions.
    with connect() as conn:
        conn.execute('INSERT INTO voices VALUES (?, ?, ?, ?, ?, ?)', (
            voice_id, name, reference_text, filename, 1,
            datetime.now(timezone.utc).isoformat()))
    return voice_id


def list_voices():
    with connect() as conn:
        rows = conn.execute('SELECT id, name, created_at FROM voices ORDER BY created_at DESC').fetchall()
    return [dict(row) for row in rows]


def get_voice(voice_id: str):
    with connect() as conn:
        row = conn.execute('SELECT * FROM voices WHERE id=?', (voice_id,)).fetchone()
    return dict(row) if row else None


def voice_path(voice_id: str):
    item = get_voice(voice_id)
    if not item:
        raise KeyError('Voice not found')
    _, folder = data_paths()
    return folder / item['filename'], item['reference_text']


def delete_voice(voice_id: str):
    item = get_voice(voice_id)
    if not item:
        return False
    with connect() as conn:
        conn.execute('DELETE FROM voices WHERE id=?', (voice_id,))
    _, folder = data_paths()
    (folder / item['filename']).unlink(missing_ok=True)
    return True
