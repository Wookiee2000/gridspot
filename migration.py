"""
migration.py — one-off move from Ham Logger (the plugin's old name) to GridSpot.

Pure Python (sqlite3 from the standard library, no QGIS imports), so it can be
tested without QGIS.  Nothing here ever moves, changes or deletes the old data:

* Settings: if no ``gridspot/...`` key exists yet, every ``ham_logger/...`` key
  is copied to the same name under ``gridspot/``.  The old keys stay.
* QSO log: if ``gridspot_qsos.gpkg`` does not exist and ``ham_logger_qsos.gpkg``
  does, the old file is COPIED with SQLite's online backup API.  The backup
  reads a consistent snapshot that includes anything still in the old file's
  ``-wal`` journal, so the copy is complete even if Ham Logger was not closed
  cleanly; the old file is opened read-only and no ``-wal``/``-shm`` files are
  created next to it.  The copy is written to a
  ``.part`` file, checked with ``PRAGMA quick_check``, switched to the normal
  rollback journal (so it starts without ``-wal``/``-shm`` files) and only then
  renamed to ``gridspot_qsos.gpkg``.
"""
import os
import sqlite3
from urllib.request import pathname2url

OLD_PREFIX = "ham_logger"
NEW_PREFIX = "gridspot"
OLD_GPKG = "ham_logger_qsos.gpkg"
NEW_GPKG = "gridspot_qsos.gpkg"


def migrate_settings(settings):
    """Copy ``ham_logger/*`` keys to ``gridspot/*`` unless GridSpot already has
    settings.  *settings*: a QSettings/QgsSettings-like object (allKeys, value,
    setValue).  Returns the number of keys copied (0 = nothing done)."""
    keys = [str(k) for k in settings.allKeys()]
    if any(k.startswith(NEW_PREFIX + "/") for k in keys):
        return 0
    old = [k for k in keys if k.startswith(OLD_PREFIX + "/")]
    for k in old:
        settings.setValue(NEW_PREFIX + k[len(OLD_PREFIX):], settings.value(k))
    return len(old)


def _connect_read_only(path):
    """Read-only connection.  With no ``-wal`` file there is nothing beyond
    the main file to read, so ``immutable=1`` is used: SQLite then creates no
    ``-wal``/``-shm`` files next to the old log.  With a ``-wal`` file (Ham
    Logger still open, or not closed cleanly) a plain read-only connection
    reads the journal too."""
    uri = "file:" + pathname2url(os.path.abspath(path)) + "?mode=ro"
    if not os.path.exists(path + "-wal"):
        uri += "&immutable=1"
    return sqlite3.connect(uri, uri=True)


def migrate_gpkg(folder):
    """Copy the old QSO log in *folder* to the new name if only the old one
    exists.  Returns the new file's path when a copy was made, else None.
    Raises OSError / sqlite3.Error if the copy fails (the old file is left as
    it was and no half-written new file is left behind)."""
    old = os.path.join(folder, OLD_GPKG)
    new = os.path.join(folder, NEW_GPKG)
    if os.path.exists(new) or not os.path.isfile(old):
        return None
    part = new + ".part"
    for leftover in (part, part + "-journal"):
        if os.path.exists(leftover):
            os.remove(leftover)
    src = _connect_read_only(old)
    try:
        dst = sqlite3.connect(part)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            ok = dst.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            dst.close()
    except Exception:
        if os.path.exists(part):
            os.remove(part)
        raise
    finally:
        src.close()
    if ok != "ok":
        os.remove(part)
        raise sqlite3.DatabaseError(f"copy of {OLD_GPKG} failed its check: {ok}")
    os.replace(part, new)
    return new
