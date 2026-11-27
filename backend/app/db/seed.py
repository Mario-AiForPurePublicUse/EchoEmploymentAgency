"""What a new database starts with.

Always: Krish (the owner and the only human), Claude Krish (the AI project manager, reporting to Krish), the
models, Krish's account (with no password yet) and their private Board Room. Nobody else is added.

With sample content (the default; set ECHO_SAMPLE=0 to skip it): a short conversation, a few tasks, one
approval waiting, and two memories, so every screen has something to show. These are placeholders.
"""
import json
import sqlite3

from app.core.util import board_id, now
from app.services import activity_service, approval_service, memory_service, usage_service

MODELS = [
    ("claude-fable-5-2", "Claude Fable 5.2", "Anthropic"),
    ("claude-opus-5-5", "Claude Opus 5.5", "Anthropic"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5", "Anthropic"),
    ("claude-haiku-5-5", "Claude Haiku 5.5", "Anthropic"),
]

KRISH = dict(
    id="krish", name="Krish", kind="human", job_title="Project Owner", rank="Owner", status="active", reports_to=None, color="#0E3A36",
    summary="Owns the project and the organization, and is its only human member.",
    responsibilities=[
        "Sets the direction and the priorities.",
        "Approves sensitive actions before they happen.",
        "Reviews and accepts finished work.",
        "Chooses how Claude Krish works.",
    ],
    permissions=[
        "Administrator account: manages sign-in, settings, the organization and Claude Krish's memory.",
        "Decides every approval request.",
        "Reads and writes in the private Board Room.",
    ],
)
CLAUDE_KRISH = dict(
    id="claude-krish", name="Claude Krish", kind="agent", job_title="Project Manager", rank="Manager", status="offline", reports_to="krish",
    color="#7A4CC2", model_id="claude-opus-5-5",
    summary="The AI project manager. Reports directly to Krish.",
    responsibilities=[
        "Turns Krish's requests into structured tasks.",
        "Tracks every task from request to review to completion.",
        "Reports progress, blockers and decisions to Krish.",
        "Keeps a private memory of what Krish asks and decides.",
        "Asks Krish first before any sensitive action.",
    ],
    permissions=[
        "Create and update tasks.",
        "Write in the private Board Room.",
        "Keep notes in its own memory.",
        "Must ask Krish first to: spend money, send a message outside Echo, share private information, delete data, change who has access, or change a model.",
    ],
)


def _person(con: sqlite3.Connection, p: dict) -> None:
    con.execute("INSERT INTO people(id,name,kind,job_title,rank,status,reports_to,responsibilities,permissions,summary,color,model_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (p["id"], p["name"], p["kind"], p["job_title"], p["rank"], p["status"], p["reports_to"], json.dumps(p["responsibilities"]),
                 json.dumps(p["permissions"]), p["summary"], p["color"], p.get("model_id")))


def seed(con: sqlite3.Connection, sample: bool = True) -> None:
    con.executemany("INSERT INTO models(id,label,provider) VALUES(?,?,?)", MODELS)
    _person(con, KRISH)
    _person(con, CLAUDE_KRISH)
    con.execute("INSERT INTO users(login,person_id,role) VALUES('krish','krish','admin')")
    room = board_id("krish")
    con.execute("INSERT INTO channels(id,kind,visibility,name,created_at) VALUES(?,?,?,?,?)", (room, "board", "private", "The Board Room", now(-600)))
    con.executemany("INSERT INTO channel_members(channel_id,person_id,joined_at) VALUES(?,?,?)", [(room, "krish", now(-600)), (room, "claude-krish", now(-600))])
    if sample:
        _sample(con, room)


def _sample(con: sqlite3.Connection, room: str) -> None:
    con.execute("INSERT INTO meta(key,value) VALUES('sample','1')")
    # A week of made-up usage so the Usage screen has something to show. Real rows come from the intelligence layer.
    for days_ago, runs in ((6, 3), (5, 5), (4, 2), (3, 6), (2, 4), (1, 7), (0, 3)):
        for n in range(runs):
            usage_service.record(con, "claude-krish", "claude-opus-5-5", ("message", "task", "call")[n % 3], 1200 + 340 * n + 90 * days_ago, 380 + 120 * n, at=now(-days_ago * 24 * 60 - 20 - 30 * n))

    def say(sender: str, minutes_ago: int, text: str) -> None:
        con.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES(?,?,?,?)", (room, sender, text, now(-minutes_ago)))

    say("claude-krish", 190, "Good morning, Krish. I'm Claude Krish, your project manager. Tell me what you need in plain words and I'll turn it into tasks.")
    say("krish", 175, "Let's start with a plan for the project.")
    say("claude-krish", 170, "Understood. I opened a task for the plan (TSK-0001) and one to break it into tasks (TSK-0002).")
    say("claude-krish", 60, "One thing is blocked: I need to know where project files should be kept (TSK-0004). It is on your Home screen.")

    def task(title, status, owner, reviewer=None, parent=None, priority="normal", description="", blocker="", age=240) -> int:
        cur = con.execute("INSERT INTO tasks(title,description,status,priority,owner_id,reviewer_id,parent_id,blocker,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (title, description, status, priority, owner, reviewer, parent, blocker, "krish", now(-age), now(-age // 4)))
        activity_service.record(con, "krish", "task_created", "task", cur.lastrowid, f"Krish requested “{title}”.", at=now(-age))
        return cur.lastrowid

    t1 = task("Draft the first project plan", "requested", "claude-krish", priority="high", description="One page: goals, the main steps and what done looks like.", age=175)
    t2 = task("Break the plan into tasks", "active", "claude-krish", "krish", age=170)
    task("List the first three milestones", "active", "claude-krish", "krish", parent=t2, age=100)
    t4 = task("Choose where project files are kept", "blocked", "claude-krish", "krish", priority="high",
              blocker="Waiting for Krish to say where project files should live.", age=90)
    t5 = task("Summarise the project scope", "in_review", "claude-krish", "krish", age=150)
    t6 = task("Agree how Krish and Claude Krish work together", "completed", "claude-krish", "krish", age=300)

    for tid, minutes, text in ((t2, 160, "Claude Krish moved it from Requested to Active."), (t4, 80, "Claude Krish moved it from Active to Blocked."),
                               (t5, 60, "Claude Krish moved it from Active to In Review."), (t6, 200, "Claude Krish moved it from In Review to Completed.")):
        activity_service.record(con, "claude-krish", "task_status", "task", tid, text, at=now(-minutes))
    activity_service.record_decision(con, "krish", "task_review", "task", t6, "completed", "Reviewed and accepted.", at=now(-199))

    approval_service.request(con, "send_external_message", "Send the project plan to a client",
                             "A draft email to the client, with the plan attached. It has not been sent.", "claude-krish", t1, at=now(-45))
    memory_service.add(con, "claude-krish", "private", "preference", "Krish likes short, plain answers with the result first.", "krish", at=now(-180))
    memory_service.add(con, "claude-krish", "private", "decision", "Ask Krish before sending anything outside Echo.", "krish", at=now(-179))
