"""Sample content for a fresh database, so every screen has something to show.

The people are Krish, his project manager Claude Krish, and four role-based subagents. None of them
is one of the agents already running on Krish's own board. The conversations, tickets and usage
here are placeholders. Delete data/echo.sqlite3 to start again, or replace them when the real
agents are connected.
"""
import random
import sqlite3
from datetime import datetime, timedelta, timezone

from app.core.util import now

MODELS = [
    ("claude-fable-5-2", "Claude Fable 5.2", "Anthropic"),
    ("claude-opus-5-5", "Claude Opus 5.5", "Anthropic"),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5", "Anthropic"),
    ("claude-haiku-5-5", "Claude Haiku 5.5", "Anthropic"),
]

# id, name, kind, role, title, summary, color, model
PEOPLE = [
    ("krish", "Krish", "human", "owner", "Owner",
     "Sets direction, decides what needs a decision and accepts finished work.", "#0E3A36", None),
    ("claude-krish", "Claude Krish", "agent", "manager", "Project manager",
     "Turns what Krish asks for into tickets, hands them to the team, tracks them and brings back decisions and blockers.",
     "#7A4CC2", "claude-opus-5-5"),
    ("developer", "Developer", "agent", "subagent", "Plans the change",
     "Reads the task, chooses the approach and writes the technical plan the Implementer follows.",
     "#3E6FB0", "claude-sonnet-5-5"),
    ("implementer", "Implementer", "agent", "subagent", "Builds it",
     "Makes the change in the restricted workspace, runs the checks and attaches the evidence.",
     "#B85A1B", "claude-sonnet-5-5"),
    ("qa", "QA Reviewer", "agent", "subagent", "Checks the work",
     "Reviews every deliverable against its acceptance criteria. Never reviews its own work.",
     "#187A76", "claude-sonnet-5-5"),
    ("documenter", "Documenter", "agent", "subagent", "Keeps the record",
     "Writes down what was decided and done: task records, runbooks and the change log.",
     "#B03A78", "claude-haiku-5-5"),
]

AGENTS = [p[0] for p in PEOPLE if p[2] == "agent"]


def dm_id(a: str, b: str) -> str:
    return "dm:" + "+".join(sorted([a, b]))


def seed(con: sqlite3.Connection) -> None:
    t0 = now()
    con.executemany("INSERT INTO models(id,label,provider) VALUES(?,?,?)", MODELS)
    con.executemany("INSERT INTO people(id,name,kind,role,title,summary,color,model_id) VALUES(?,?,?,?,?,?,?,?)", PEOPLE)

    def channel(cid, kind, name, purpose, members, created=-600):
        con.execute("INSERT INTO channels(id,kind,name,purpose,created_at) VALUES(?,?,?,?,?)", (cid, kind, name, purpose, now(created)))
        con.executemany("INSERT INTO channel_members(channel_id,person_id,joined_at) VALUES(?,?,?)",
                        [(cid, m, now(created)) for m in members])

    def say(cid, sender, minutes_ago, text):
        con.execute("INSERT INTO messages(channel_id,sender_id,text,at) VALUES(?,?,?,?)", (cid, sender, text, now(-minutes_ago)))

    # Board Room: Krish and his manager
    channel("board", "board", "The Board Room", "Where direction is set.", ["krish", "claude-krish"])
    say("board", "claude-krish", 190, "Good morning, Krish. I'm Claude Krish, your project manager. Tell me what you need in plain words and I'll turn it into tickets for the team.")
    say("board", "krish", 175, "Let's begin with one small task the team can take from request to reviewed result.")
    say("board", "claude-krish", 170, "Understood. I opened “First supervised task” and split it into five steps (EEA-002 to EEA-006). The Documenter is writing the task contract and the Developer is planning the change. The QA Reviewer checks the result against the acceptance criteria.")
    say("board", "claude-krish", 60, "One thing needs you. The workspace has to be isolated before anything runs in it, and I need your choice between a container and a virtual machine. It is on the table on the right (EEA-007).")

    # Direct chats between Krish and each subagent
    for a in AGENTS:
        if a != "claude-krish":
            channel(dm_id("krish", a), "dm", "", "", ["krish", a])
    say(dm_id("krish", "developer"), "krish", 120, "Which files will the first task touch?")
    say(dm_id("krish", "developer"), "developer", 110, "I'm listing them in EEA-003 and will post the list here when it is ready.")
    say(dm_id("krish", "documenter"), "krish", 90, "Please keep the task contract to one page.")
    say(dm_id("krish", "documenter"), "documenter", 85, "Will do. It covers the goal, inputs, boundaries and acceptance criteria.")

    # Agents talking to each other
    channel(dm_id("developer", "qa"), "dm", "", "", ["developer", "qa"])
    say(dm_id("developer", "qa"), "developer", 100, "EEA-002 lists three acceptance criteria. Is the third one something you can test?")
    say(dm_id("developer", "qa"), "qa", 95, "Not as written. “Works well” needs a number. I'll suggest wording on the ticket.")

    # A group chat
    channel("grp:first0001", "group", "First supervised task", "Everyone working on EEA-001.",
            ["krish", "claude-krish", "developer", "implementer", "qa", "documenter"], created=-170)
    say("grp:first0001", "claude-krish", 170, "This group is for the first supervised task. Post blockers here and I'll bring the ones that need Krish to the Board Room.")
    say("grp:first0001", "documenter", 80, "The task contract draft is in review (EEA-002).")
    say("grp:first0001", "qa", 70, "I'll review it once the Developer's file list is in.")

    # Tickets. The order below fixes the numbers: EEA-001, EEA-002, ...
    def ticket(title, status, owner, reviewer=None, parent=None, priority="normal", description="", blocker="", ask="", ask_kind="", age=240):
        cur = con.execute(
            "INSERT INTO tickets(title,description,status,priority,owner_id,reviewer_id,parent_id,blocker,ask,ask_kind,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (title, description, status, priority, owner, reviewer, parent, blocker, ask, ask_kind, now(-age), now(-age // 4)))
        tid = cur.lastrowid
        con.execute("INSERT INTO ticket_events(ticket_id,at,actor_id,kind,text) VALUES(?,?,?,?,?)",
                    (tid, now(-age), "claude-krish", "created", "Created the ticket."))
        return tid

    t1 = ticket("First supervised task", "working", "claude-krish", priority="high",
                description="Take one small, well-defined task from request to reviewed result. Done means a deliverable plus acceptance evidence, not just a completion message.")
    t2 = ticket("Write the task contract", "review", "documenter", "qa", t1,
                description="Goal, inputs, boundaries and acceptance criteria, on one page.", age=200)
    t3 = ticket("Plan the change and list the files it touches", "working", "developer", "qa", t1, "high",
                "The technical plan the Implementer follows.", age=200)
    t4 = ticket("Set up the restricted workspace", "blocked", "implementer", "qa", t1, "high",
                "A disposable workspace with limited file access and no production credentials.",
                blocker="Waiting for Krish to choose how the workspace is isolated (EEA-007).", age=200)
    t5 = ticket("Run the checks and attach the evidence", "todo", "implementer", "qa", t1, description="Every check result is attached to the ticket.", age=200)
    t6 = ticket("Review the result against the acceptance criteria", "todo", "qa", "claude-krish", t1, age=200)
    t7 = ticket("Choose how the workspace is isolated", "waiting", "claude-krish", None, None, "high",
                "The Implementer cannot start until the workspace exists.",
                ask="Container or virtual machine? A container is quicker to set up. A virtual machine isolates more strongly.",
                ask_kind="decide", age=70)
    t8 = ticket("Record the systems inventory", "todo", "documenter", "qa", None, "normal",
                "Devices, operating systems, GPUs, storage, services and owners, with the evidence for each.", age=150)
    t9 = ticket("Agree which model each agent runs", "done", "claude-krish", None, None, "normal", age=300)
    t10 = ticket("Write the project scope page", "waiting", "documenter", "qa", None, "normal",
                 "MVP scope, exclusions, responsibilities and success criteria.",
                 ask="It passed QA review and needs your OK to close.", ask_kind="accept", age=260)

    def event(tid, minutes_ago, actor, kind, text):
        con.execute("INSERT INTO ticket_events(ticket_id,at,actor_id,kind,text) VALUES(?,?,?,?,?)", (tid, now(-minutes_ago), actor, kind, text))

    event(t2, 90, "documenter", "status", "Status: Working → In Review")
    event(t2, 88, "qa", "comment", "The third criterion needs a number so it can be tested.")
    event(t3, 150, "developer", "status", "Status: To Do → Working")
    event(t4, 65, "implementer", "status", "Status: Working → Blocked")
    event(t9, 280, "claude-krish", "status", "Status: Working → Done")
    event(t10, 100, "qa", "comment", "Reviewed against the criteria. No findings.")
    event(t10, 99, "documenter", "status", "Status: In Review → Waiting for Krish")

    # Placeholder usage, 8 weeks of runs, marked as sample
    rng = random.Random(7)
    models = {p[0]: p[7] for p in PEOPLE if p[7]}
    busy = {"claude-krish": 5, "developer": 4, "implementer": 4, "qa": 3, "documenter": 2}
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = []
    for back in range(56):
        day = today - timedelta(days=back)
        if day.weekday() >= 5:                      # quieter at weekends
            continue
        ramp = 1.0 - back / 90                      # activity grows toward today
        for agent, base in busy.items():
            for _ in range(max(0, round(rng.uniform(0, base) * ramp))):
                at = (day + timedelta(minutes=rng.randint(8 * 60, 18 * 60))).strftime("%Y-%m-%dT%H:%M:%SZ")
                rows.append((agent, models[agent], at, rng.randint(2500, 40000), rng.randint(300, 6000), None, 1))
    con.executemany("INSERT INTO usage_runs(agent_id,model_id,at,input_tokens,output_tokens,ticket_id,sample) VALUES(?,?,?,?,?,?,?)", rows)
    con.execute("INSERT INTO meta(key,value) VALUES('seeded_at',?)", (t0,))
