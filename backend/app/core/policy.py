"""The fixed vocabulary: ranks, employee types, task states, what needs approval, and what each account role may do.

Account role and organizational rank are two separate things. The role (here, only "admin") decides what an
account may do in this program. The rank (Owner, Manager, ...) only describes where someone sits in the
organization. Changing one never changes the other.
"""

# --- account roles: what a signed-in account may do -----------------------------------------------------
ROLE_LABEL = {"admin": "Administrator"}
CAPABILITIES = {"admin": ("approvals", "organization", "intelligence", "memory", "account")}


def can(role: str, capability: str) -> bool:
    return capability in CAPABILITIES.get(role, ())


# --- the organization: where someone sits ---------------------------------------------------------------
RANKS = ("Owner", "Executive", "Director", "Manager", "Lead", "Specialist", "Associate")      # highest first
EMPLOYEE_TYPES = {"human": "Human", "agent": "AI Agent"}
PRESENCE = {"active": "Active", "away": "Away", "offline": "Offline"}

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
