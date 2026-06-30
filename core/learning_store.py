import os
from datetime import datetime, timezone
from pydantic import BaseModel, Field
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from core.tools.ticketing import (
    _get_jira_client,
    _get_jira_project_key,
    _try_transition,
    _normalize_name,
    _resolve_issue_type_name,
    _pick_resolution_name_for_status,
    _try_set_resolution_field
)


class CSILearningOutput(BaseModel):
    user_issue: str = Field(description="Summarize the user's primary request or technical issue in 1-2 sentences.")
    resolution_steps: str = Field(description="Summarize step-by-step what actions, diagnostics, and tools were executed.")
    lessons_learned: str = Field(description="State the key takeaway, successful configs, mistakes avoided, or rules discovered for future tickets.")


def save_lesson_to_jira(category: str, user_issue: str, resolution_steps: str, lessons_learned: str) -> str:
    """
    Creates a KEDB (Known Error Database) article as a resolved Jira issue.
    """
    try:
        jira = _get_jira_client()
        project_key = _get_jira_project_key()
        issue_type_name = _resolve_issue_type_name(jira, project_key)

        summary = f"[KEDB] {user_issue}"
        if len(summary) > 200:
            summary = summary[:197] + "..."

        labels = [
            "kedb_article",
            f"kedb_{category.strip().lower()}",
            "itsm_agent",
        ]

        full_description = "\n".join(
            [
                f"Category: {category}",
                "",
                "User Issue / Goal:",
                user_issue.strip(),
                "",
                "Resolution Steps:",
                resolution_steps.strip(),
                "",
                "Lessons Learned (CSI):",
                lessons_learned.strip(),
            ]
        ).strip()

        issue = jira.create_issue(
            fields={
                "project": {"key": project_key},
                "issuetype": {"name": issue_type_name},
                "summary": summary,
                "description": full_description,
                "labels": labels,
            }
        )

        # Transition ticket to Done/Resolved
        picked = _pick_resolution_name_for_status(jira, "RESOLVED")
        if picked:
            _try_set_resolution_field(jira, issue, picked)
        _try_transition(jira, issue, ["Finish", "Resolve", "Resolved", "Done", "Close", "Closed"])

        return f"SUCCESS: Saved lesson as KEDB Article {issue.key}"
    except Exception as e:
        return f"ERROR saving KEDB: {str(e)}"


def get_lessons_from_jira(category: str, user_query: str, limit: int = 2) -> str:
    """
    Queries Jira JQL for past KEDB articles matching the user query keywords.
    """
    try:
        jira = _get_jira_client()
        project_key = _get_jira_project_key()
        
        # Simple extraction of keywords (words longer than 3 characters)
        words = [w.strip() for w in user_query.split() if len(w.strip()) > 3]
        keywords = " OR ".join([f'text ~ "{w}"' for w in words]) if words else ""
        
        jql = f'project = "{project_key}" AND labels = "kedb_article" AND labels = "kedb_{category.strip().lower()}"'
        if keywords:
            jql += f" AND ({keywords})"
            
        print(f"\n[CSI] Searching JSM Knowledge Base with JQL: {jql}")
        issues = jira.search_issues(jql, maxResults=limit)
        print(f"[CSI] Found {len(issues)} matching KEDB articles: {[issue.key for issue in issues]}")
        if not issues:
            return "No past KEDB articles found for this topic."
            
        lessons = []
        for issue in issues:
            desc = getattr(issue.fields, "description", "")
            lessons.append(f"--- [Past Case: {issue.key} - {issue.fields.summary}] ---\n{desc.strip()}\n")
        return "\n".join(lessons)
    except Exception as e:
        return f"Note: Failed to query KEDB from Jira ({str(e)})."


def learn_from_session(thread_id: str, category: str, messages: list) -> str:
    """
    Analyzes conversation history using Gemini and saves the extracted lesson to Jira KEDB.
    """
    if not messages:
        return "ERROR: Empty message history."

    # Convert conversation list to readable text block
    history_text = []
    for msg in messages:
        # Check standard LangChain message type or tuple (role, content)
        if isinstance(msg, tuple) and len(msg) >= 2:
            role = "User" if msg[0] == "user" else "Assistant"
            content = msg[1]
        else:
            role = "User" if isinstance(msg, HumanMessage) else "Assistant"
            content = msg.content if hasattr(msg, "content") else str(msg)
            if hasattr(msg, "tool_calls") and msg.tool_calls:
                content += f" [Tool calls: {msg.tool_calls}]"
        history_text.append(f"{role}: {content}")
        
    chat_log = "\n".join(history_text)

    system_prompt = """You are an ITIL Continual Service Improvement (CSI) Analyst.
    Analyze the following technical support chat history.
    1. Summarize the user's technical problem or goal.
    2. Document the steps and tools used to troubleshoot and resolve it.
    3. Formulate key 'Lessons Learned' so future agents can resolve similar issues faster (e.g. whitelist statuses, silent install flags, os errors, DNS addresses).
    """

    user_prompt = f"""[CHAT HISTORY]
    {chat_log}
    """

    try:
        # Avoid circular imports, initialize LLM here
        llm_analyzer = ChatGoogleGenerativeAI(model="gemini-3.1-flash-lite-preview", temperature=0)
        structured_llm = llm_analyzer.with_structured_output(CSILearningOutput)
        result = structured_llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)])
        
        # Save to Jira
        res = save_lesson_to_jira(category, result.user_issue, result.resolution_steps, result.lessons_learned)
        return f"CSI Analysis finished. {res}"
    except Exception as e:
        return f"CSI Analysis failed: {str(e)}"
