"""The fixed vocabulary: platform roles, organizational levels, task states, and what needs approval.

Two separate things, so changing one never changes the other:
- The platform role (User, Moderator, Super User, Administrator) decides what an account may do in this program.
- The level (Owner, C-Suite, VP, ...) only describes where someone sits in the organization.

Both lists are created now. What each role and level may do has not been described yet: the dictionaries
CAPABILITIES (roles) and LEVEL_ABILITIES (levels) are where those descriptions go, and the Help screen shows
"Not described yet" for any entry that is empty.
"""

# --- platform roles: what a signed-in account may do ----------------------------------------------------
ROLE_LABEL = {"user": "User", "moderator": "Moderator", "super_user": "Super User", "admin": "Administrator"}
CAPABILITY_LABEL = {
    "approvals": "Approve or decline requests from Claude Krish.",
    "organization": "Edit profiles and pictures, and add agents to the organization.",
    "intelligence": "Choose which model Claude Krish runs on, and the list of models.",
    "memory": "Add to and forget what Claude Krish keeps in memory.",
    "account": "Manage this account, its password and its sessions.",
    "promote": "Promote people within the organization.",
    "autopilot": "Turn Autopilot on or off.",
    "assistants": "Link, change and revoke linked external assistants such as AiNanban.",
    "support": "Work the support queue, approve replies, and decide feature requests.",
    "meetings": "Remove people from a meeting, end it for everyone, and finalize its notes.",
}
CAPABILITIES = {
    "admin": tuple(CAPABILITY_LABEL),
    "super_user": ("promote",),         # the rest is not described yet
    "moderator": (),          # not described yet
    "user": (),               # not described yet
}


def can(role: str, capability: str) -> bool:
    return capability in CAPABILITIES.get(role, ())


# --- the organization: where someone sits ---------------------------------------------------------------
RANKS = ("Owner", "C-Suite", "VP", "Director", "Senior Manager", "Manager", "Agent", "Analyst")      # highest first
LEVEL_ABILITIES: dict[str, tuple[str, ...]] = {}        # not described yet: level name -> sentences about what that level may do
EMPLOYEE_TYPES = {"human": "Human", "agent": "AI Agent"}
PRESENCE = {"active": "Active", "away": "Away", "offline": "Offline"}

# --- agents: what every agent added on the platform starts with ------------------------------------------
# These are things the platform itself provides to every agent, whether or not a model is connected yet.
# The team widens them afterwards, on the agent's profile, as it fine-tunes the agent for its job.
BASE_ABILITIES = (
    "Read and write in the conversations it is part of, and join calls it is invited to.",
    "Be given tasks, and take them from Requested to In Review.",
    "Keep memory, private or shared.",
    "Show its thinking in the room it is working in.",
    "Ask Krish for approval before any sensitive action.",
)
# Only models from these providers can be chosen for an agent. Local models stored on the NAS server, reachable
# over the tailnet, will be added here when they are ready.
SELECTABLE_PROVIDERS = ("Anthropic",)

# --- sensitive actions: an agent must get Krish's approval before doing any of these ---------------------
SENSITIVE_ACTIONS = {
    "spend_money": "Spend money",
    "send_external_message": "Send a message outside Echo",
    "share_private_information": "Share private information",
    "delete_data": "Delete data",
    "change_access": "Change who has access or permissions",
    "change_model": "Change which model an agent runs on",
}

# --- tasks ----------------------------------------------------------------------------------------------
TASK_STATUSES = ("requested", "active", "blocked", "in_review", "completed", "cancelled")
TASK_LABEL = {"requested": "Requested", "active": "Active", "blocked": "Blocked", "in_review": "In Review",
              "completed": "Completed", "cancelled": "Cancelled"}
PRIORITIES = ("low", "normal", "high", "critical")
PRIORITY_LABEL = {"low": "Low", "normal": "Normal", "high": "High", "critical": "Critical"}

# --- thinking: the kinds of line an agent's trace can hold, as people read them ---------------------------
THINKING_LABEL = {"received": "Received", "step": "Working", "waiting": "Waiting", "answered": "Answered", "call": "Call"}


def vocabulary() -> dict:
    """What the screens need to draw pickers and the Help screen."""
    return {
        "ranks": list(RANKS), "presence": PRESENCE, "sensitive_actions": SENSITIVE_ACTIONS,
        "levels": [{"name": n, "number": i + 1, "abilities": list(LEVEL_ABILITIES.get(n, ()))} for i, n in enumerate(RANKS)],
        "roles": [{"id": r, "label": ROLE_LABEL[r], "can": [CAPABILITY_LABEL[c] for c in CAPABILITIES[r]]} for r in ROLE_LABEL],
        "capabilities": CAPABILITY_LABEL, "thinking": THINKING_LABEL, "base_abilities": list(BASE_ABILITIES),
        "ticket_categories": TICKET_CATEGORIES, "ticket_status": TICKET_STATUS, "feature_label": FEATURE_LABEL,
        "assistant_scopes": ASSISTANT_SCOPES, "approval_classes": APPROVAL_CLASSES,
        "voice_providers": VOICE_PROVIDERS, "voice_tones": VOICE_TONES, "voice_styles": VOICE_STYLES, "voice_default": VOICE_DEFAULT, "meeting_item_kinds": MEETING_ITEM_KINDS, "activity_states": ACTIVITY_STATES,
    }


# --- linked external assistants: AiNanban, limited to customer support and feedback ---------------------
PROTOCOL_VERSION = "1.0"
ASSISTANT_SCOPES = {                                           # what one access token may do. The administrator grants and revokes them.
    "health:read": "Check the connection.",
    "support:read": "See its own support tickets and the answers to them.",
    "support:write": "Create support tickets and reply to them.",
    "features:write": "Submit feature requests. Following one needs support:read.",
    "activity:read": "Read the activity records of the support work done for it.",
}

# Approvals have three classes. Who decides each is a human, and nothing an assistant sends can change that.
APPROVAL_CLASSES = {
    "operational": "Approval from Echo's administrator",
    "feature_development": "Human approval to start developing a feature",
    "production_release": "A separate human approval to release to production",
}
DEVELOPMENT_ACTIONS = {"start_feature_development": "Start developing an approved feature", "release_to_production": "Release a feature to production"}
APPROVAL_ACTIONS = {**SENSITIVE_ACTIONS, **DEVELOPMENT_ACTIONS}


def approval_class(action: str) -> str:
    return {"start_feature_development": "feature_development", "release_to_production": "production_release"}.get(action, "operational")


# --- support tickets and the feature lifecycle -----------------------------------------------------------
TICKET_CATEGORIES = {"bug": "Bug", "question": "Question", "feedback": "Feedback", "feature_request": "Feature Request"}
TICKET_STATUS = {"open": "Open", "in_progress": "In Progress", "waiting_on_customer": "Waiting on Customer", "resolved": "Resolved", "closed": "Closed"}
FEATURE_STAGES = ("submitted", "under_analysis", "awaiting_human_approval", "approved", "rejected", "development", "testing", "awaiting_release_approval", "released")
FEATURE_LABEL = {"submitted": "Submitted", "under_analysis": "Under Analysis", "awaiting_human_approval": "Awaiting Human Approval", "approved": "Approved", "rejected": "Rejected",
                 "development": "Development", "testing": "Testing", "awaiting_release_approval": "Awaiting Release Approval", "released": "Released"}
FEATURE_PUBLIC = {"submitted": "We have your request.", "under_analysis": "We are looking at your request.", "awaiting_human_approval": "Your request is waiting for a decision.",
                  "approved": "Your request was approved.", "rejected": "Your request was not taken forward.", "development": "Your request is being built.",
                  "testing": "Your request is being tested.", "awaiting_release_approval": "Your request is ready and waiting to be released.", "released": "Your request has been released."}
FEATURE_NEXT = {"submitted": ("under_analysis",), "under_analysis": ("awaiting_human_approval",), "awaiting_human_approval": ("approved", "rejected"), "approved": ("development",),
                "development": ("testing",), "testing": ("awaiting_release_approval", "development"), "awaiting_release_approval": ("released", "testing")}

# --- the audit records kept for each assistant ---------------------------------------------------------------
AUDIT_KINDS = ("action_performed", "support_communication", "approval_requested", "approval_decided", "error", "result_completed", "follow_up", "connection", "permission_exercised")


# --- voice: how an employee sounds, independent of the model that thinks for them ----------------------------
VOICE_PROVIDERS = {"browser": "This browser's built-in voices (free, runs on the device)", "none": "No voice"}
VOICE_TONES = {"neutral": "Neutral", "warm": "Warm", "formal": "Formal", "energetic": "Energetic"}
VOICE_STYLES = {"concise": "Concise", "friendly": "Friendly", "detailed": "Detailed", "formal": "Formal"}
VOICE_DEFAULT = {"provider": "browser", "voice": "", "language": "en-US", "speed": 1.0, "tone": "neutral", "style": "concise"}
MEETING_ITEM_KINDS = {"decision": "Decision", "action": "Action item", "question": "Open question", "task": "Proposed task"}
ACTIVITY_STATES = {"listening": "Listening", "preparing": "Preparing a response", "speaking": "Speaking", "working": "Working on a request", "waiting": "Waiting",
                   "muted": "Muted", "disconnected": "Disconnected"}
MAX_MEETING_PEOPLE = 10
