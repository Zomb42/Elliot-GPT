"""Read names for phone numbers / emails from the Mac Contacts database (local, read-only copy)."""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path

from common.config import normalize_handle, normalize_name

ADDRESSBOOK_DIR = Path.home() / "Library" / "Application Support" / "AddressBook"


def _copy_db(db: Path, dest_dir: Path) -> Path:
    """Copy a SQLite database plus its -wal/-shm side files so we never touch the original."""
    dest = dest_dir / db.name
    shutil.copy2(db, dest)
    for suffix in ("-wal", "-shm"):
        side = db.with_name(db.name + suffix)
        if side.exists():
            shutil.copy2(side, dest.with_name(dest.name + suffix))
    return dest


def load_contacts(addressbook_dir: Path = ADDRESSBOOK_DIR) -> dict[str, str]:
    """Return {normalized handle: "First Last"} for every phone number and email in Contacts.

    Returns {} if Contacts can't be read (e.g. no Full Disk Access).
    """
    handles: dict[str, str] = {}
    dbs = list(addressbook_dir.glob("AddressBook-v22.abcddb")) + \
        list(addressbook_dir.glob("Sources/*/AddressBook-v22.abcddb"))
    for db in dbs:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                con = sqlite3.connect(_copy_db(db, Path(tmp)))
                names = {
                    pk: " ".join(p for p in (first, last) if p) or (nick or org or "")
                    for pk, first, last, nick, org in con.execute(
                        "SELECT Z_PK, ZFIRSTNAME, ZLASTNAME, ZNICKNAME, ZORGANIZATION FROM ZABCDRECORD")
                }
                rows = list(con.execute("SELECT ZOWNER, ZFULLNUMBER FROM ZABCDPHONENUMBER"))
                rows += list(con.execute("SELECT ZOWNER, ZADDRESS FROM ZABCDEMAILADDRESS"))
                con.close()
        except (sqlite3.Error, OSError, PermissionError):
            continue
        for owner, value in rows:
            name = names.get(owner, "")
            key = normalize_handle(value)
            if name and key:
                handles.setdefault(key, name)
    return handles


def handles_for_names(contacts: dict[str, str], wanted_names: list[str]) -> set[str]:
    """All normalized handles whose contact name matches one of `wanted_names`."""
    wanted = {normalize_name(n) for n in wanted_names}
    return {h for h, name in contacts.items() if normalize_name(name) in wanted}
