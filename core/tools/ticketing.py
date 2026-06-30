import os
from datetime import datetime, timezone
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from langchain_core.runnables import RunnableConfig
from jira import JIRA
from jira.exceptions import JIRAError
from typing import Optional, Iterable

_jira_client: Optional[JIRA] = None
_issue_type_by_project: dict[str, str] = {}
_cached_resolutions: Optional[list] = None


def format_jira_journal_comment(phase: str, body: str) -> str:
    """Standard ITSM audit comment header for Jira."""
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    b = (body or "").strip()
    return f"[ITSM Agent | {ts}]\nPhase: {phase}\n-----\n{b}"


def _require_env(name: str) -> str:
    val = os.getenv(name)
    if not val or not str(val).strip():
        raise RuntimeError(f"Missing required environment variable: {name}")
    return str(val).strip()


def _get_jira_client() -> JIRA:
    global _jira_client
    if _jira_client is not None:
        return _jira_client

    try:
        email = _require_env("JIRA_EMAIL")
        token = _require_env("JIRA_API_TOKEN")
        server = _require_env("JIRA_SERVER")
        _jira_client = JIRA(basic_auth=(email, token), server=server, timeout=10)
        return _jira_client
    except Exception as e:
        _jira_client = None
        raise RuntimeError(f"Jira client initialization failed: {str(e)}")


def _get_jira_project_key() -> str:
    return _require_env("JIRA_PROJECT_KEY")


def _normalize_name(s: str) -> str:
    return "".join(ch.lower() for ch in (s or "") if ch.isalnum())


def _resolve_issue_type_name(jira: JIRA, project_key: str) -> str:
    """
    Best-effort resolve Jira issue type name to create issues.
    Prefers 'Service Request' (per requirements), falls back to first available.
    """
    cached = _issue_type_by_project.get(project_key)
    if cached:
        return cached
    preferred = ["Service Request", "Service request", "Service Request with Approvals"]
    try:
        meta = jira.createmeta(projectKeys=project_key, expand="projects.issuetypes")
        projects = meta.get("projects") or []
        if not projects:
            resolved = preferred[0]
            _issue_type_by_project[project_key] = resolved
            return resolved
        issue_types = (projects[0].get("issuetypes") or [])
        if not issue_types:
            resolved = preferred[0]
            _issue_type_by_project[project_key] = resolved
            return resolved

        by_norm = {_normalize_name(it.get("name", "")): it.get("name", "") for it in issue_types}
        for p in preferred:
            key = _normalize_name(p)
            if key in by_norm and by_norm[key]:
                resolved = by_norm[key]
                _issue_type_by_project[project_key] = resolved
                return resolved
        # fallback: first available issue type
        first = issue_types[0].get("name")
        resolved = first or preferred[0]
        _issue_type_by_project[project_key] = resolved
        return resolved
    except Exception:
        # If metadata isn't accessible, attempt preferred by name
        resolved = preferred[0]
        _issue_type_by_project[project_key] = resolved
        return resolved


def _ensure_label(issue, label: str):
    try:
        existing = list(getattr(issue.fields, "labels", []) or [])
        if label not in existing:
            existing.append(label)
            issue.update(fields={"labels": existing})
    except Exception:
        # Labels are best-effort; do not fail ticketing on label update.
        pass


def _try_transition(jira: JIRA, issue, target_names: list[str]) -> bool:
    try:
        transitions = jira.transitions(issue)
        wanted = {_normalize_name(n) for n in target_names}
        
        # 1. Try direct transition
        for t in transitions:
            tname = t.get("name") or ""
            if _normalize_name(tname) in wanted:
                jira.transition_issue(issue, t.get("id"))
                return True
                
        # 2. If direct transition is not available, check if we can transition back to "Open" first
        reopen_transition_names = ["Back to open", "Reopen", "Reopened", "Open", "To Do"]
        reopen_wanted = {_normalize_name(n) for n in reopen_transition_names}
        
        reopen_t = None
        for t in transitions:
            tname = t.get("name") or ""
            if _normalize_name(tname) in reopen_wanted:
                reopen_t = t
                break
                
        if reopen_t:
            jira.transition_issue(issue, reopen_t.get("id"))
            # Fetch new transitions
            new_transitions = jira.transitions(issue)
            for t in new_transitions:
                tname = t.get("name") or ""
                if _normalize_name(tname) in wanted:
                    jira.transition_issue(issue, t.get("id"))
                    return True
                    
        return False
    except Exception:
        return False


def _try_set_resolution_field(jira: JIRA, issue, resolution_text: str) -> bool:
    """
    Best-effort: set Jira's built-in 'resolution' field if possible.
    Note: Jira typically expects a resolution *name* (enum), not free text.
    We only set it when the provided text matches an existing resolution name.
    """
    global _cached_resolutions
    try:
        text = (resolution_text or "").strip()
        if not text:
            return False

        if _cached_resolutions is None:
            _cached_resolutions = list(jira.resolutions())
        resolutions = _cached_resolutions
        by_norm = {_normalize_name(getattr(r, "name", "")): getattr(r, "name", "") for r in resolutions}
        match = by_norm.get(_normalize_name(text))
        if not match:
            return False

        issue.update(fields={"resolution": {"name": match}})
        return True
    except Exception:
        return False


def _pick_resolution_name_for_status(jira: JIRA, status: str) -> Optional[str]:
    """
    Jira's Resolution is an enum (name). This picks a best-effort resolution name
    based on a ticket lifecycle status like RESOLVED / DENIED.
    """
    status_norm = _normalize_name(status)
    if status_norm not in {_normalize_name("RESOLVED"), _normalize_name("DENIED")}:
        return None

    # Preferred names vary by Jira instance; try common options.
    preferred: list[str]
    if status_norm == _normalize_name("RESOLVED"):
        preferred = ["Done", "Fixed", "Resolved", "Completed"]
    else:
        preferred = ["Won't Do", "Wont Do", "Declined", "Rejected", "Cancelled", "Canceled", "Duplicate"]

    global _cached_resolutions
    try:
        if _cached_resolutions is None:
            _cached_resolutions = list(jira.resolutions())
        resolutions = _cached_resolutions
        by_norm = {_normalize_name(getattr(r, "name", "")): getattr(r, "name", "") for r in resolutions}
        for p in preferred:
            hit = by_norm.get(_normalize_name(p))
            if hit:
                return hit
        return None
    except Exception:
        return None

def _find_jira_user_by_email(jira: JIRA, email: str) -> Optional[str]:
    if not email:
        return None
    try:
        users = jira.search_users(query=email)
        if users:
            return users[0].accountId
    except Exception:
        pass
    return None


class CreateTicketInput(BaseModel):
    category: str = Field(description="Must be exactly: 'SOFTWARE', 'NETWORK', 'SYSTEM', or 'ACCESS'")
    description: str = Field(description="A short summary of the user's issue")
    status: str = Field(description="Must be exactly: 'OPEN', 'PENDING USER', 'RESOLVED', 'DENIED', or 'ESCALATED'")
    resolution: str = Field(description="Concrete actions taken (must not be empty)", min_length=5)


@tool("create_ticket", args_schema=CreateTicketInput)
def create_ticket(category: str, description: str, status: str, resolution: str, config: RunnableConfig) -> str:
    """Create a new IT support ticket as a Jira issue and return the Jira issue key."""
    try:
        jira = _get_jira_client()
        project_key = _get_jira_project_key()
        issue_type_name = _resolve_issue_type_name(jira, project_key)

        thread_id = config.get("configurable", {}).get("thread_id", "unknown")
        user_email = config.get("configurable", {}).get("user_email") or os.getenv("USER_EMAIL")

        summary = (description or "").strip().split("\n")[0].strip() or "IT Support Request"
        if len(summary) > 200:
            summary = summary[:197] + "..."

        labels = [
            f"category_{(category or '').strip().lower()}",
            f"status_{(status or '').strip().lower().replace(' ', '_')}",
            "itsm_agent",
        ]

        full_description = "\n".join(
            [
                f"Thread: {thread_id}",
                f"Category: {category}",
                f"Initial status: {status}",
                "",
                "User request:",
                (description or "").strip(),
                "",
                "Resolution / action taken:",
                (resolution or "").strip(),
            ]
        ).strip()

        # Find reporter by email
        reporter_id = _find_jira_user_by_email(jira, user_email)

        # Get Agent's own identity for assignee
        agent_id = None
        try:
            myself = jira.myself()
            agent_id = myself.get("accountId")
        except Exception:
            pass

        fields_dict = {
            "project": {"key": project_key},
            "issuetype": {"name": issue_type_name},
            "summary": summary,
            "description": full_description,
            "labels": labels,
        }

        if reporter_id:
            fields_dict["reporter"] = {"id": reporter_id}

        status_norm = _normalize_name(status)
        issue = jira.create_issue(fields=fields_dict)

        # Explicitly assign to Agent after creation (JSM might ignore assignee field on issue creation)
        if agent_id and status_norm not in {_normalize_name("ESCALATED")}:
            try:
                jira.assign_issue(issue, agent_id)
            except Exception:
                pass

        try:
            jira.add_comment(
                issue,
                format_jira_journal_comment(f"CREATE ({status})", resolution),
            )
        except Exception:
            pass

        # Best-effort: transition according to final status if workflow supports it.
        if status_norm in {_normalize_name("OPEN")}:
            _try_transition(jira, issue, ["Open", "To Do", "Backlog", "Reopen", "Reopened", "In Progress"])
        elif status_norm in {_normalize_name("PENDING USER")}:
            _try_transition(jira, issue, ["Waiting for customer", "Pending", "On Hold", "In Progress"])
        elif status_norm in {_normalize_name("RESOLVED")}:
            # Best-effort: set Jira resolution field if workflow/field config allows.
            picked = _pick_resolution_name_for_status(jira, "RESOLVED")
            if picked:
                _try_set_resolution_field(jira, issue, picked)
            _try_transition(jira, issue, ["Done", "Resolved", "Close", "Closed"])
        elif status_norm in {_normalize_name("DENIED")}:
            picked = _pick_resolution_name_for_status(jira, "DENIED")
            if picked:
                _try_set_resolution_field(jira, issue, picked)
            _try_transition(jira, issue, ["Denied", "Rejected", "Cancelled", "Canceled"])
        elif status_norm in {_normalize_name("ESCALATED")}:
            _try_transition(jira, issue, ["Escalate", "Escalated", "Waiting for support", "In Progress"])

        return f"SUCCESS. Ticket {issue.key} created in Jira (Status: {status})."
    except (RuntimeError, JIRAError) as e:
        return f"JIRA_ERROR: {str(e)}"
    except Exception as e:
        return f"JIRA_ERROR: {str(e)}"


class UpdateTicketInput(BaseModel):
    ticket_id: str = Field(description="The exact Jira issue key provided earlier (e.g., ITSM-123)")
    new_status: str = Field(description="Must be exactly: 'OPEN', 'PENDING USER', 'RESOLVED', 'DENIED', or 'ESCALATED'")
    append_resolution: str = Field(description="Concrete new actions taken to add to the ticket (must not be empty)", min_length=5)


@tool("update_ticket", args_schema=UpdateTicketInput)
def update_ticket(ticket_id: str, new_status: str, append_resolution: str) -> str:
    """Append an update to an existing Jira issue and best-effort transition its status."""
    try:
        jira = _get_jira_client()
        issue = jira.issue(ticket_id)

        comment = (append_resolution or "").strip()
        if comment:
            jira.add_comment(
                issue,
                format_jira_journal_comment(f"UPDATE ({new_status})", comment),
            )

        _ensure_label(issue, f"status_{(new_status or '').strip().lower().replace(' ', '_')}")

        # Best-effort transition mapping (project workflows vary).
        status_key = _normalize_name(new_status)
        transition_targets: list[str]
        if status_key == _normalize_name("OPEN"):
            transition_targets = ["Open", "To Do", "Backlog", "Reopen", "Reopened"]
        elif status_key == _normalize_name("PENDING USER"):
            transition_targets = ["Waiting for customer", "Pending", "On Hold", "In Progress"]
        elif status_key == _normalize_name("RESOLVED"):
            # Many JSM workflows use a transition button like "Finish" to reach RESOLVED.
            transition_targets = ["Finish", "Resolve", "Resolved", "Done", "Close", "Closed"]
        elif status_key == _normalize_name("DENIED"):
            # JSM default workflows often use CANCELED as the terminal state for denied requests.
            # Fall back to Finish/Resolve/Resolved if Cancel is not directly available from PENDING.
            transition_targets = ["Cancel", "Canceled", "Cancelled", "Declined", "Rejected", "Finish", "Resolve", "Resolved", "Done", "Closed"]
        elif status_key == _normalize_name("ESCALATED"):
            transition_targets = ["Escalate", "Escalated", "Waiting for support", "In Progress"]
        else:
            transition_targets = []

        transitioned = _try_transition(jira, issue, transition_targets) if transition_targets else False

        # Best-effort: set Jira Resolution name for terminal states (if workflow doesn't).
        if status_key in {_normalize_name("RESOLVED"), _normalize_name("DENIED")}:
            picked = _pick_resolution_name_for_status(jira, new_status)
            if picked:
                _try_set_resolution_field(jira, issue, picked)

        # Force assign to Agent if it got cleared by transition post-functions (e.g. on RESOLVED)
        if status_key in {_normalize_name("RESOLVED"), _normalize_name("OPEN"), _normalize_name("PENDING USER")}:
            try:
                myself = jira.myself()
                jira.assign_issue(issue, myself.get("accountId"))
            except Exception:
                pass

        suffix = " (transitioned)" if transitioned else " (commented; no matching transition found)"
        return f"SUCCESS. Ticket {ticket_id} has been updated in Jira.{suffix}"
    except (RuntimeError, JIRAError) as e:
        return f"JIRA_ERROR updating ticket: {str(e)}"
    except Exception as e:
        return f"JIRA_ERROR updating ticket: {str(e)}"


@tool
def escalate_to_human(ticket_id: str, reason: str) -> str:
    """Use this tool when a request exceeds automation authority (e.g., unapproved software, admin rights needed).
    This moves the ticket to 'AWAITING APPROVAL' status."""
    try:
        jira = _get_jira_client()
        issue = jira.issue(ticket_id)

        jira.add_comment(
            issue,
            format_jira_journal_comment("ESCALATE", reason),
        )
        _ensure_label(issue, "escalated")
        _ensure_label(issue, "awaiting_approval")

        # Assign to Tier 2 support technician
        tier2_email = os.getenv("TIER2_ASSIGNEE_EMAIL") or os.getenv("JIRA_EMAIL")
        assignee_id = _find_jira_user_by_email(jira, tier2_email)
        if assignee_id:
            try:
                jira.assign_issue(issue, assignee_id)
            except Exception:
                pass

        _try_transition(jira, issue, ["Escalate", "Escalated", "Waiting for support", "Awaiting Approval", "On Hold"])
        return f"SUCCESS. Ticket {ticket_id} has been escalated in Jira due to: {reason}"
    except (RuntimeError, JIRAError) as e:
        return f"JIRA_ERROR escalating: {str(e)}"
    except Exception as e:
        return f"JIRA_ERROR escalating: {str(e)}"
