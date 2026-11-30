"""The background worker: it keeps running when no browser is open.

Every cycle it removes expired meeting transcripts, reads new mail from the support mailbox into tickets, and sends the replies a person has
approved. These are separate steps: a mailbox failure never stops a transcript being removed or a reply being sent.

All of its state lives in the database, so a restart picks up exactly where it stopped: the mailbox cursor, the outbox and the tickets are
not held in memory. A failure never stops the loop and is never swallowed: it is written down with its stage and cause and shown on the
Support screen. A reply that failed because the provider was too busy, or because the mailbox was not connected yet, is retried on the next cycle.
One that may already have gone out (a timeout) or that will not pass by itself (a wrong mailbox, refused credentials) waits for a person.
One email that cannot be read is skipped and written down, so a single bad message cannot hold up the rest of the mailbox.

It starts with the server (ECHO_WORKER=0 turns it off, ECHO_WORKER_SECONDS sets the interval). On Windows or a Mac, run the server as a
startup task to have it run without anyone signed in; see docs/integrations/support-mailbox.md.
"""
import threading

from app.connectors import mail
from app.core import config, meta
from app.core.util import now
from app.db.session import connect
from app import ops
from app.services import ack_service, activity_service, attachment_service, job_service, meeting_service, notification_service, resource_service, ticket_service


def _read_mail(con, connector, result: dict, problems: list) -> None:
    cursor = int(meta.get(con, "mail.cursor", "0") or 0)
    messages, newest = connector.fetch(cursor)
    skipped = []
    for m in messages:
        con.execute("SAVEPOINT message")
        try:
            _, what = ticket_service.ingest_email(con, m)
            con.execute("RELEASE message")
            key = {"created": "created", "replied": "replied", "duplicate": "duplicates"}.get(what)
            if key:
                result[key] += 1
        except Exception as err:                     # one unreadable email: undo it, say why, and carry on with the others
            con.execute("ROLLBACK TO message")
            con.execute("RELEASE message")
            why = f"{type(err).__name__}: {err}"
            activity_service.record(con, "system", "email_unreadable", "mailbox", str(m.get("message_id", ""))[:80], f"An email could not be read and was skipped ({str(m.get('subject', ''))[:60]}). {why}")
            skipped.append(f"{str(m.get('message_id', '?'))[:60]} ({why})")
    meta.put(con, "mail.cursor", str(newest))
    if skipped:
        problems.append(f"{len(skipped)} email{'s' if len(skipped) != 1 else ''} could not be read and {'were' if len(skipped) != 1 else 'was'} skipped: {'; '.join(skipped)}")


def _backup(con) -> None:
    if ops.backup_due(con):
        con.commit()                                        # the copy reads the file, so what this cycle wrote must already be in it
        ops.backup()
        meta.put(con, "backup.last", now())


def run_once(connector=None) -> dict:
    """One cycle. Returns what happened, and records it for the Support screen."""
    result = {"at": now(), "mailbox": "", "created": 0, "replied": 0, "duplicates": 0, "sent": 0, "purged": 0, "error": ""}
    problems: list[str] = []
    with connect() as con:
        try:
            result["purged"] = meeting_service.purge_expired(con)
        except Exception as err:
            problems.append(f"[retention] {type(err).__name__}: {err}")
        connector = connector or mail.get_connector()
        state = connector.status()
        result["mailbox"] = "connected" if state["connected"] else "not connected"
        if state["connected"]:
            try:
                _read_mail(con, connector, result, problems)
            except mail.MailError as err:
                problems.append(str(err))
        try:
            ticket_service.recover_stuck(con)
            result["sent"] = ticket_service.send_approved(con, connector if state["connected"] else None, email=state["connected"])
        except Exception as err:
            problems.append(f"[sending] {type(err).__name__}: {err}")
        for label, step in (("acknowledgments", lambda: (ack_service.recover_stuck(con), ack_service.send_prepared(con, connector if state["connected"] else None))),
                            ("jobs", lambda: (job_service.reap(con), resource_service.sweep_stale(con), job_service.reconcile_money(con))),
                            ("deadlines", lambda: notification_service.sweep_deadlines(con)),
                            ("attachments", lambda: attachment_service.purge_expired(con)),
                            ("backup", lambda: _backup(con)),
                            ("alerts", lambda: ops.alert(con, ops.health(con, state)))):
            try:                                            # each step on its own: one failing never stops the others
                step()
            except Exception as err:
                problems.append(f"[{label}] {type(err).__name__}: {err}")
        result["error"] = "; ".join(problems)
        meta.put(con, "worker.last_run", result["at"])
        meta.put(con, "worker.last_error", result["error"])
    return result


class Worker(threading.Thread):
    def __init__(self):
        super().__init__(name="echo-worker", daemon=True)
        self._stop_now = threading.Event()

    def run(self) -> None:
        while not self._stop_now.is_set():
            try:
                run_once()
            except Exception as err:                       # one bad cycle must not end the worker; it is recorded and the next one tries again
                with connect() as con:
                    meta.put(con, "worker.last_error", f"[worker] {type(err).__name__}: {err}")
            self._stop_now.wait(config.worker_seconds())

    def stop(self) -> None:
        self._stop_now.set()
