"""Files that arrive with a support email. They come from strangers, so nothing about them is believed and none of it is run, rendered or served as the sender described it.

What happens to one, in order:
1. Limits first: at most MAX_BYTES, at most MAX_PER_TICKET on a ticket. Over either, it is refused and not stored.
2. Its name is only text. The sender's name is kept for display and never used as a path or a stored name: `safe_name` strips any folder part (both slash styles), control and
   direction-override characters, a leading dot, Windows reserved names, trailing dots and spaces, and shortens it. The file on disk is named by a random identifier (the `id`),
   in a folder outside everything the web server serves, readable by this account only.
3. Its type is found from its own bytes, never from its name or what the sender declared. Only a short list is accepted (images, PDF, plain text and CSV/JSON/logs, and ZIP archives of
   those). Programs, scripts, web pages, SVG (it can carry script), Office files and everything unrecognized are refused. If the declared type and the real type disagree, the real
   one decides and the mismatch is recorded.
4. A ZIP archive is read, never unpacked to disk, and the real amount of data it expands to is counted as it is read: more than MAX_EXPANDED bytes, more entries than MAX_ENTRIES, a
   ratio above MAX_RATIO, a path with ../ or an absolute path, a symbolic link, an encrypted entry, or another archive inside, and it is refused.
5. It is stored in quarantine and checked by the scanner (a hook, see `set_scanner`). Only a file the scanner passed is `clean`, and only a clean file can be downloaded. The built-in
   scanner checks structure and the standard EICAR test string; it is NOT an antivirus engine and `clean` does not mean "free of malware". A real engine is plugged in with set_scanner.
6. Download needs an account that works support and may see the ticket's product. The answer is always `application/octet-stream` with `Content-Disposition: attachment`,
   `X-Content-Type-Options: nosniff` and a sandboxing Content-Security-Policy, so a browser saves it and never opens it as a page.
7. It is kept for ATTACHMENT_DAYS (90) and then the file is deleted (the worker does this); a person can delete one sooner. The record stays, without the file, so it is clear that
   one existed and what happened to it.
"""
import hashlib
import os
import re
import secrets
import sqlite3
import stat
import unicodedata
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from app.core import config
from app.core.errors import Forbidden, Invalid, NotFound
from app.core.util import now
from app.services import activity_service, org_service

MAX_BYTES = 10 * 1024 * 1024
MAX_PER_TICKET = 10
MAX_ENTRIES = 100
MAX_EXPANDED = 50 * 1024 * 1024
MAX_RATIO = 100
ATTACHMENT_DAYS = 90
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
ACCEPTED = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp", "application/pdf": "pdf", "text/plain": "txt", "text/csv": "csv",
            "application/json": "json", "application/zip": "zip"}

Scanner = Callable[[Path], tuple[str, str]]          # path -> ("clean" | "infected" | "error", detail)


def root() -> Path:
    return config.DB_PATH.parent / "attachments"


def safe_name(name: str) -> str:
    """A name that is safe to show and to put in a download header. Only ever text: it is never used as a path."""
    name = unicodedata.normalize("NFC", str(name or ""))
    name = re.split(r"[\\/]", name)[-1]                                                       # a folder part, in either style, is dropped
    name = "".join(c for c in name if unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn") and c not in "<>:\"|?*")      # controls, direction overrides, shell and drive characters
    name = name.strip(" .")
    name = re.sub(r"\s+", " ", name)
    stem, dot, ext = name.rpartition(".")
    if (stem or name).lower() in RESERVED or (dot and stem.lower() in RESERVED):
        name = "_" + name
    name = name.lstrip(".") or "attachment"
    if len(name) > 100:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:90] + dot + ext[:8]) if dot and len(ext) <= 8 else name[:100]
    return name


def detect(data: bytes) -> str:
    """The type of a file from its own bytes, or "" for anything that is not on the accepted list (including every program, script, web page and SVG)."""
    head = data[:16]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return "application/zip"
    if not data:
        return ""
    try:
        text = data[:65536].decode("utf-8")
    except UnicodeDecodeError:
        return ""
    if "\x00" in text or re.match(r"\s*(#!|<\s*(!doctype|html|svg|script|\?xml)|MZ)", text, re.I):
        return ""                                                                                # a script, a web page, SVG or XML, or binary dressed as text
    stripped = text.lstrip()
    if stripped[:1] in "{[" and stripped.rstrip()[-1:] in "}]":
        return "application/json"
    return "text/csv" if text.count(",") > text.count(" ") and "\n" in text else "text/plain"


def inspect_zip(path: Path) -> str:
    """"" if the archive is acceptable, otherwise why not. Nothing is written to disk: each entry is read through a counter."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ENTRIES:
                return f"it holds {len(infos)} files (the limit is {MAX_ENTRIES})"
            total = 0
            if any(i.filename == "[Content_Types].xml" or i.filename.startswith(("word/", "xl/", "ppt/")) for i in infos):
                return "it is an Office document (they can carry macros), which is not accepted"
            for i in infos:
                n = i.filename
                if n.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", n) or ".." in re.split(r"[\\/]", n) or "\x00" in n:
                    return f"“{safe_name(n)}” has a path that leaves the folder it would be unpacked into"
                if i.flag_bits & 0x1:
                    return "it holds an encrypted file, which cannot be checked"
                if (i.external_attr >> 16) & 0o170000 == stat.S_IFLNK:
                    return f"“{safe_name(n)}” is a symbolic link"
                if re.search(r"\.(zip|jar|rar|7z|gz|tgz|tar|bz2|xz|exe|dll|bat|cmd|com|scr|msi|js|vbs|ps1|sh|app|dmg|svg|html?)$", n, re.I):
                    return f"“{safe_name(n)}” is an archive or a kind of file that is not accepted"
                if i.is_dir():
                    continue
                read, head = 0, b""
                with z.open(i) as f:
                    while chunk := f.read(65536):
                        head = head or chunk[:8]
                        read += len(chunk)
                        total += len(chunk)
                        if total > MAX_EXPANDED:
                            return f"it expands to more than {MAX_EXPANDED // 1024 // 1024} MB"
                if i.compress_size and read / max(i.compress_size, 1) > MAX_RATIO:
                    return f"“{safe_name(n)}” expands {read // max(i.compress_size, 1)} times, which is past the limit of {MAX_RATIO}"
                if head[:2] == b"MZ" or head[:4] == b"\x7fELF" or head[:4] in (b"PK\x03\x04", b"\xcf\xfa\xed\xfe") or head[:2] == b"#!":
                    return f"“{safe_name(n)}” is a program or an archive inside the archive"
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, OSError, EOFError, NotImplementedError) as err:
        return f"it is not a readable archive ({type(err).__name__})"
    return ""


def _builtin_scan(path: Path) -> tuple[str, str]:
    """Structure checks and the EICAR test string. Not an antivirus engine."""
    data = path.read_bytes()
    if EICAR in data[:1024]:
        return "infected", "the standard EICAR test signature"
    return "clean", "passed Echo's own checks (type, structure, limits); no antivirus engine was used"


_scanner: Scanner = _builtin_scan
_scanner_name = "builtin-structure-1"


def set_scanner(fn: Scanner | None, name: str = "custom") -> None:
    """Plug in a real engine (for example a ClamAV client). None goes back to the built-in checks."""
    global _scanner, _scanner_name
    _scanner, _scanner_name = (fn or _builtin_scan), (name if fn else "builtin-structure-1")


def _view(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["downloadable"] = d["state"] == "clean"
    return d


TEXTUAL = {"text/plain", "text/csv", "application/json"}


def _consistent(declared: str, detected: str) -> bool:
    """Does what the sender said the file was agree with what it is? Loosely for text (a CSV is often sent as text/plain) and for the several names ZIP goes by."""
    said = (declared or "").split(";")[0].strip().lower()
    if said in ("", "application/octet-stream", detected):
        return True
    if detected in TEXTUAL:
        return said in TEXTUAL or said.startswith("text/")
    return detected == "application/zip" and said in ("application/x-zip-compressed", "application/x-zip")


def receive(con: sqlite3.Connection, ticket_id: int, filename: str, declared_type: str, data: bytes, by: str = "system") -> dict:
    """Take one attachment off an email. Always returns a record (a refused file is recorded as rejected, with the reason), so nothing disappears without a trace."""
    t = con.execute("SELECT id, product_id FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if t is None:
        raise NotFound("There is no such ticket.")
    aid = secrets.token_hex(16)
    shown = safe_name(filename)
    sha = hashlib.sha256(data).hexdigest()
    reason, state, detected = "", "quarantined", ""
    existing = con.execute("SELECT COUNT(*) FROM attachments WHERE ticket_id=? AND state IN ('quarantined','clean')", (ticket_id,)).fetchone()[0]
    if len(data) > MAX_BYTES:
        state, reason = "rejected", f"larger than the {MAX_BYTES // 1024 // 1024} MB limit ({len(data)} bytes)"
    elif existing >= MAX_PER_TICKET:
        state, reason = "rejected", f"this ticket already has {MAX_PER_TICKET} attachments"
    else:
        detected = detect(data)
        if not detected:
            state, reason = "rejected", "its content is not one of the accepted kinds (images, PDF, plain text, CSV, JSON, ZIP of those)"
        elif not _consistent(declared_type, detected):
            reason = f"declared as {declared_type} but the content is {detected}; the content decides"
    path = None
    if state == "quarantined":
        folder = root() / "quarantine"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / aid
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if detected == "application/zip":
            why = inspect_zip(path)
            if why:
                path.unlink(missing_ok=True)
                state, reason = "rejected", why[:300]
                path = None
    scanner, scanned = "", None
    if state == "quarantined":
        try:
            verdict, detail = _scanner(path)
        except Exception as err:                                                                  # a scanner that fails leaves the file in quarantine, with the real error
            verdict, detail = "error", f"{type(err).__name__}: {err}"
        scanner, scanned = _scanner_name, now()
        if verdict == "clean":
            final = root() / aid[:2]
            final.mkdir(parents=True, exist_ok=True)
            os.replace(path, final / aid)
            state, reason = "clean", (reason + "; " if reason else "") + detail
        elif verdict == "infected":
            path.unlink(missing_ok=True)
            state, reason = "rejected", f"the scanner found: {detail}"
        else:
            reason = f"the scanner could not check it: {detail}"                                 # stays quarantined and cannot be downloaded
    con.execute("""INSERT INTO attachments(id,ticket_id,product_id,original_name,safe_name,declared_type,detected_type,size_bytes,sha256,state,reason,scanner,created_by,created_at,scanned_at,expires_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (aid, ticket_id, t["product_id"], str(filename)[:300], shown, str(declared_type)[:100], detected, len(data), sha, state, reason, scanner, by, now(), scanned,
                 (datetime.now(timezone.utc) + timedelta(days=ATTACHMENT_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    activity_service.record(con, by, "attachment_received", "ticket", ticket_id, f"An attachment “{shown}” ({len(data)} bytes) was {'kept' if state == 'clean' else state}" + (f": {reason}" if reason and state != "clean" else "") + ".")
    return get(con, aid)


def get(con: sqlite3.Connection, aid: str) -> dict:
    row = con.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if row is None:
        raise NotFound("There is no such attachment.")
    return _view(row)


def for_ticket(con: sqlite3.Connection, ticket_id: int, viewer: str) -> list[dict]:
    _may_see(con, ticket_id, viewer)
    return [_view(r) for r in con.execute("SELECT * FROM attachments WHERE ticket_id=? ORDER BY created_at", (ticket_id,))]


def _may_see(con: sqlite3.Connection, ticket_id: int, viewer: str) -> sqlite3.Row:
    from app.services import product_service
    t = con.execute("SELECT id, product_id FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if t is None:
        raise NotFound("There is no such ticket.")
    if t["product_id"] and not product_service.can_access(con, viewer, t["product_id"]):
        raise Forbidden("You do not have access to that product, so you cannot see its attachments.")
    return t


def open_for_download(con: sqlite3.Connection, ticket_id: int, aid: str, viewer: str) -> tuple[Path, dict]:
    """The file and its record, for someone who may see this ticket's product, and only if it is clean and still there."""
    _may_see(con, ticket_id, viewer)
    a = get(con, aid)
    if a["ticket_id"] != ticket_id:
        raise NotFound("There is no such attachment on that ticket.")                              # an id from another ticket is not a path to it
    if a["state"] != "clean":
        raise Forbidden(f"This attachment is {a['state']}, so it cannot be downloaded." + (f" {a['reason']}" if a["reason"] else ""))
    path = root() / aid[:2] / aid
    if not path.is_file():
        raise NotFound("The file is no longer stored.")
    activity_service.record(con, viewer, "attachment_downloaded", "ticket", ticket_id, f"{org_service.get_person(con, viewer)['name']} downloaded the attachment “{a['safe_name']}”.")
    return path, a


def delete(con: sqlite3.Connection, ticket_id: int, aid: str, by: str, why: str = "deleted by a person") -> dict:
    _may_see(con, ticket_id, by)
    a = get(con, aid)
    if a["ticket_id"] != ticket_id:
        raise NotFound("There is no such attachment on that ticket.")
    _remove(con, aid, why)
    activity_service.record(con, by, "attachment_deleted", "ticket", ticket_id, f"{org_service.get_person(con, by)['name']} deleted the attachment “{a['safe_name']}”.")
    return get(con, aid)


def _remove(con: sqlite3.Connection, aid: str, why: str) -> None:
    for p in (root() / aid[:2] / aid, root() / "quarantine" / aid):
        p.unlink(missing_ok=True)
    con.execute("UPDATE attachments SET state='deleted', deleted_at=?, reason=?, original_name='' WHERE id=? AND state<>'deleted'", (now(), why, aid))


def purge_expired(con: sqlite3.Connection) -> int:
    """Delete the files whose retention has passed. The record stays, without the file and without the sender's file name."""
    rows = con.execute("SELECT id FROM attachments WHERE state<>'deleted' AND expires_at<?", (now(),)).fetchall()
    for r in rows:
        _remove(con, r["id"], f"deleted after {ATTACHMENT_DAYS} days")
    return len(rows)
