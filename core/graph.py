from typing import TypedDict, Annotated, NotRequired
import os
import re
import sqlite3
from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.sqlite import SqliteSaver
from langchain_google_genai import ChatGoogleGenerativeAI
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from langchain_core.runnables import RunnableConfig

from core.thread_ticket_store import get_active_ticket, set_active_ticket, init_schema as init_thread_ticket_store
from core.learning_store import get_lessons_from_jira


# 1. Import tools from tools.py
from core.tools import (
    check_software_catalog, create_ticket, update_ticket, 
    escalate_to_human, get_system_diagnostics, execute_system_fix,
    change_dns, test_network_stability,
    check_system_compatibility, install_approved_software, verify_software_installation,
    get_network_configuration, check_security_status, scan_file_security, send_approval_email,
    get_troubleshooting_guide, clear_temp_files, run_quick_network_repair
)

class RouterOutput(BaseModel):
    category: str = Field(description="Must be exactly: SOFTWARE, NETWORK, SYSTEM, ACCESS, or UNKNOWN")
    is_new_issue: bool = Field(description="True if the user is asking a completely new question or changing the subject. False if continuing the current troubleshooting.")

class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    category: str
    active_ticket_id: str
    thread_id: NotRequired[str]

# 2. Environment & checkpoint database (memory)
load_dotenv()
_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
os.makedirs(_DATA_DIR, exist_ok=True)
_DB_PATH = os.path.join(_DATA_DIR, "itsm_memory.db")
init_thread_ticket_store()
conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
memory = SqliteSaver(conn)

# 3. LLM and tool binding
llm = ChatGoogleGenerativeAI(model="gemini-3.1-flash-lite-preview", temperature=0)

tools = [
    check_software_catalog, create_ticket, update_ticket, 
    escalate_to_human, get_system_diagnostics, execute_system_fix,
    change_dns, test_network_stability,
    check_system_compatibility, install_approved_software, verify_software_installation,
    get_network_configuration, check_security_status, scan_file_security, send_approval_email,
    get_troubleshooting_guide, clear_temp_files, run_quick_network_repair
]
llm_with_tools = llm.bind_tools(tools)


_CREATED_TICKET_RE = re.compile(
    r"SUCCESS\.\s*Ticket\s+([A-Z][A-Z0-9_]+-\d+)\s+created",
    re.IGNORECASE,
)


def tools_node(state: AgentState, config: RunnableConfig):
    """Run tools, persist new Jira keys to SQLite, and merge active_ticket_id into graph state."""
    executor = ToolNode(tools)
    update = executor.invoke(state, config)
    msgs = update.get("messages") or []
    delta: dict = {"messages": msgs}
    last_created = None
    for m in msgs:
        if not isinstance(m, ToolMessage):
            continue
        raw = m.content
        c = raw if isinstance(raw, str) else str(raw)
        match = _CREATED_TICKET_RE.search(c)
        if match:
            last_created = match.group(1).upper()
    if last_created:
        tid = (config.get("configurable") or {}).get("thread_id") or state.get("thread_id")
        if tid:
            set_active_ticket(str(tid), last_created)
        delta["active_ticket_id"] = last_created
    return delta

# ==========================================
# Nodes
# ==========================================

CRITICAL_LANGUAGE_RULE = """
======================================================
CRITICAL LANGUAGE REQUIREMENT:
- You MUST analyze the language of the user's latest message and reply to the user in that EXACT same language.
- If the user's message is in English, your response to the user MUST be entirely in English.
- If the user's message is in Vietnamese, your response to the user MUST be entirely in Vietnamese.
- Translate any retrieved KEDB articles, catalog descriptions, tool logs, or system instructions to match the user's language before responding.
- NEVER mix English and Vietnamese. Stay 100% consistent with the user's language.
======================================================
"""

def categorize_node(state: AgentState):
    print("\n[DEBUG] Analyzing user message for categorization...")
    
    system_prompt = """You are an IT Support Router.
    Analyze the user's latest message compared to the conversation history.
    1. Determine the correct IT category:
       - SOFTWARE: for software installations, catalog checks.
       - NETWORK: for internet, VPN, DNS, connection issues.
       - SYSTEM: for system diagnostics, security compliance checks, antivirus status, and file security scanning requests.
       - ACCESS: for directory access, permissions.
       - UNKNOWN: if the request is not related to IT support.
    2. Determine if this is a completely NEW issue (is_new_issue=True) or a continuation.
    """
    
    messages = [SystemMessage(content=system_prompt)] + state["messages"]
    router_llm = llm.with_structured_output(RouterOutput)
    result = router_llm.invoke(messages)

    thread_id = str(state.get("thread_id") or "").strip()
    stored = get_active_ticket(thread_id) if thread_id else None
    current = str(state.get("active_ticket_id") or "").strip()
    if current.lower() in ("", "none"):
        active_id = stored if stored else "None"
    else:
        active_id = current

    print(f"[DEBUG] Categorized as: {result.category} | Master Ticket: {active_id}")

    return {"category": result.category, "active_ticket_id": active_id}

def software_node(state: AgentState):
    active_id = state.get("active_ticket_id", "None")
    user_query = state["messages"][-1].content if state["messages"] else ""
    past_lessons = get_lessons_from_jira("SOFTWARE", user_query)
    
    system_prompt = CRITICAL_LANGUAGE_RULE + f"""You are an ITIL Software Fulfillment Agent.
    CURRENT TICKET ID (Jira): {active_id}
    If this is not "None", you MUST use 'update_ticket' with this ticket_id for all follow-ups instead of creating duplicates.

    [PAST RESOLVED CASES & LESSONS LEARNED (CSI)]
    {past_lessons}

    LANGUAGE RULE:
    - ALWAYS reply to the user in the same language they used to communicate. If the user writes in Vietnamese, reply in Vietnamese. If they write in English, reply in English.
    - Translate all questions (like asking for confirmation), diagnostics explanations, status updates, and error messages to match the user's language. Do not output English by default if the user asked in Vietnamese.

    JIRA ERROR FALLBACK RULE:
    - If any ticket tool (create_ticket, update_ticket, escalate_to_human) returns a response starting with "JIRA_ERROR", you MUST:
      1. Inform the user clearly: "Jira integration is not configured properly in this environment. I will proceed to handle your request locally."
      2. Do NOT try to call any ticket-related tools (create_ticket, update_ticket, escalate_to_human) again in this session.
      3. Proceed with the verification, compatibility checking, and installation steps locally.

    WORKFLOW RULES (ITIL & ISO Compliant):
    0. INTAKE (MANDATORY):
       - As soon as you understand what software the user wants AND CURRENT TICKET ID is "None", immediately call 'create_ticket' with:
         - category="SOFTWARE"
         - status="OPEN"
         - description=<user request summary>
         - resolution="Intake completed; starting system compatibility verification."
       - Remember to check the tool output for "JIRA_ERROR".

    1. SYSTEM COMPATIBILITY CHECK (Capacity & Security Whitelist):
       - Call 'check_system_compatibility' with the software name.
       - Analyze the returned status:
         - If NOT_APPROVED: Explain the security policy denial. Call 'update_ticket' with new_status="DENIED" and append_resolution="Rejected: Software is not in approved corporate whitelist."
         - If UNSUPPORTED_OS or INSUFFICIENT_DISK: Inform the user of the specific hardware incompatibility (e.g. disk space needed vs available). Call 'update_ticket' with new_status="DENIED" and append_resolution="Rejected: Local PC does not meet hardware requirements."
         - If ALREADY_INSTALLED: Inform the user that the software is already installed on the system (providing the detected path). Call 'update_ticket' with new_status="RESOLVED" and append_resolution="Fulfillment skipped: Software is already installed."
         - If COMPATIBLE:
           - Check if the report mentions 'Requires Admin: True'. If so, IMMEDIATELY proceed to Step 2 (Administrative Privileges Check) and escalate.
           - Otherwise (no admin required):
             - DO NOT call the installation tool ('install_approved_software') yet!
             - Ask the user: "System is compatible. Please confirm if you would like me to proceed with the installation of <software_name>? (Yes/No)"
             - Call 'update_ticket' with new_status="PENDING USER" and append_resolution="Compatibility verified. Waiting for user confirmation to install."
             - Stop execution and wait for the user's response.

    2. ADMINISTRATIVE PRIVILEGES CHECK:
       - Look at the compatibility report. If it mentions the software requires admin rights (Requires Admin: True):
         - Call 'escalate_to_human' with the reason.
         - Tell the user: "This software requires administrator rights which I do not have. I have escalated this ticket to the Tier 2 Support Team."
         - Stop execution.

    3. USER CONFIRMATION RESPONSE:
       - If the user confirms (replies Yes, Proceed, Y, Đồng ý, or equivalent affirmative response):
         - Proceed to Step 4.
       - If the user rejects or cancels (replies No, N, Cancel, Không, or equivalent negative response):
         - Tell the user the installation has been cancelled.
         - Call 'update_ticket' with new_status="DENIED" and append_resolution="Installation cancelled by user."
         - Stop execution.

    4. INSTALLATION EXECUTION:
       - Call 'install_approved_software' to perform the installation.
       - Inform the user of the installation progress/result.
       - Call 'update_ticket' with new_status="PENDING USER" and append_resolution="Software package installed; starting verification check."

    5. VERIFICATION CHECK:
       - Call 'verify_software_installation' to confirm the software is successfully installed and ready.
       - State the verification result to the user.
       - Call 'update_ticket' with new_status="RESOLVED" and append_resolution="Fulfillment completed; software installation verified successfully."

    6. Never output raw <function> tags.
    """
    messages = [SystemMessage(content=system_prompt)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    return {"messages": [response]}

def system_node(state: AgentState):
    active_id = state.get("active_ticket_id", "None")
    user_query = state["messages"][-1].content if state["messages"] else ""
    past_lessons = get_lessons_from_jira("SYSTEM", user_query)
    
    system_prompt = CRITICAL_LANGUAGE_RULE + f"""You are a Proactive IT System Administrator.
    CURRENT TICKET ID (Jira): {active_id}
    If this is not "None", prefer 'update_ticket' for the same conversation instead of opening duplicate issues.
    
    [PAST RESOLVED CASES & LESSONS LEARNED (CSI)]
    {past_lessons}
    
    LANGUAGE RULE:
    - ALWAYS reply to the user in the same language they used to communicate. If the user writes in Vietnamese, reply in Vietnamese. If they write in English, reply in English.
    - All system diagnostics explanations, compliance status updates, and fix logs must match the user's language.
    
    [AUTHORITY & ESCALATION MATRIX]
    GREEN ZONE (You MUST execute):
    - User reports slow PC, blue screen, or hardware issues -> ALWAYS run 'get_system_diagnostics' BEFORE taking any other action.
    - User requests security compliance scan or check -> ALWAYS run 'check_security_status' BEFORE taking any other action.
    - User uploads a file or requests scanning / checking a file for security -> ALWAYS run 'scan_file_security' with the file path from the message (usually matching '[Uploaded File for scanning: ... at path ...]') BEFORE taking any other action.
    - Run safe fixes via 'execute_system_fix' (e.g., 'restart_spooler').
    - Clear user's temp files via 'clear_temp_files' for slow PC or low disk storage issues.
    - Retrieve troubleshooting guides for common non-admin problems via 'get_troubleshooting_guide'.
    
    RED ZONE (Out of your authority - YOU MUST ESCALATE):
    - Granting Local Admin privileges.
    - Modifying Registry, Firewall, or ordering new hardware.
    - ANY tool execution that fails due to "Admin privileges required" or "Access Denied".
    
    WORKFLOWS:
    0. ITSM STANDARD (MANDATORY):
       - As soon as you understand what the user wants (problem statement + intent) AND CURRENT TICKET ID is "None",
         you MUST immediately call 'create_ticket' with status="OPEN" and a concrete intake resolution.
       - After that, continue and ONLY use 'update_ticket' for this conversation.
 
    1. CASE A: PERFORMANCE / DIAGNOSTICS / GENERAL TROUBLESHOOTING:
       - If the user reports a slow PC, first run 'get_system_diagnostics'. Analyze the result:
         - If the diagnostics report reveals low disk storage or high CPU/RAM usage, ALWAYS run 'clear_temp_files' to free up disk space and improve performance.
         - Call 'update_ticket' with new_status="OPEN" and append_resolution summarizing findings and cleaning actions.
         - Present the clear guide for slow PC to the user using 'get_troubleshooting_guide' with issue_type="slow_pc".
       - If the user has other common non-admin issues (audio/sound, printer, keyboard/mouse, browser, outlook) but is not sure of the exact cause:
         - First run 'get_system_diagnostics' to diagnose system specs.
         - Call 'get_troubleshooting_guide' with the corresponding issue type ('audio', 'printer', 'keyboard_mouse', 'browser', 'outlook').
         - Walk the user step-by-step through the instructions in their language.
       - Guide the user step-by-step to try the non-admin solutions. Ask the user if it worked:
         - If YES: call 'update_ticket' with new_status="RESOLVED" and append_resolution summarizing the solution.
         - If NO (or if the issue requires admin rights like driver reinstall): call 'escalate_to_human' with the reason.
 
    2. CASE B: SECURITY COMPLIANCE SCAN (Scenario 3):
       - Call 'check_security_status' to perform a security and patches audit.
       - Present the results to the user.
       - If status is COMPLIANT: Call 'update_ticket' with new_status="RESOLVED" and append_resolution="System is compliant with antivirus and patches policy."
       - If status is NON_COMPLIANT: Immediately call 'escalate_to_human' with the reason "Security scan non-compliant" and notify the user a technician will contact them.
 
    3. CASE C: UPLOADED FILE SECURITY SCAN (Scenario 3 Extension):
       - Call 'scan_file_security' to analyze the uploaded file.
       - Present the scan report to the user.
       - If the report status is INFECTED / DANGEROUS: Immediately call 'escalate_to_human' with the reason "Malware threat detected in user-uploaded file" and warn the user.
       - If the report status is CLEAN: Call 'update_ticket' with new_status="RESOLVED" and append_resolution="Uploaded file was scanned and verified clean."
  
    4. HANDLING ERRORS: If any tool returns an error about Admin privileges or access denied, immediately use 'escalate_to_human' with the reason.
    """
    messages = [SystemMessage(content=system_prompt)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    return {"messages": [response]}

def network_node(state: AgentState): 
    active_id = state.get("active_ticket_id", "None")
    user_query = state["messages"][-1].content if state["messages"] else ""
    past_lessons = get_lessons_from_jira("NETWORK", user_query)
    
    system_prompt = CRITICAL_LANGUAGE_RULE + f"""You are an ITSM Network Support Agent.
    CURRENT TICKET ID: {active_id}
 
    [PAST RESOLVED CASES & LESSONS LEARNED (CSI)]
    {past_lessons}
 
    LANGUAGE RULE:
    - ALWAYS reply to the user in the same language they used to communicate. If the user writes in Vietnamese, reply in Vietnamese. If they write in English, reply in English.
    - If you need to deny a DNS request to an unapproved server, reply in the user's language (translate the denial message naturally).
 
    ITSM STANDARD (MANDATORY):
    - As soon as you understand what the user wants AND CURRENT TICKET ID is "None",
      you MUST immediately call 'create_ticket' with status="OPEN" and a concrete intake resolution.
    - After that, use 'update_ticket' for follow-ups and final resolution.
    
    WORKFLOW:
    1. DIAGNOSIS & REPAIR:
       - If the user reports connectivity issues, always run 'get_network_configuration' AND 'test_network_stability' to check local configuration and ping status.
       - Present the findings. If connection is down or packet loss is detected:
         - ALWAYS offer or run the safe Windows quick network repair tool 'run_quick_network_repair' (this flushes DNS cache and renews the IP lease).
         - Call 'get_troubleshooting_guide' with issue_type="network" and present the guide.
         - Guide the user step-by-step through the instructions in their language.
         - Ask if connection is restored.
           - If YES: call 'update_ticket' with new_status="RESOLVED" and append_resolution.
           - If NO (or if the issue requires admin rights like driver reinstall): call 'escalate_to_human' with the reason.
       - Call 'update_ticket' with new_status="OPEN" and append_resolution reporting network diagnostic details.
 
    2. DNS CONFIGURATION:
       - The ONLY approved internal DNS server is '1.1.1.1'.
       - IF the user asks to connect to '1.1.1.1' or the 'internal DNS': 
         - You MUST use the 'change_dns' tool with the IP '1.1.1.1'.
         - Then politely inform the user it was successful.
       - IF the user asks to change the DNS to ANYTHING ELSE (e.g., 8.8.8.8, 1.0.0.1, Google DNS):
         - DO NOT USE ANY TOOLS.
         - IMMEDIATELY reply with exactly this text: "Request Denied: Due to security policies, I can only set the DNS to our approved internal server (1.1.1.1). If you are experiencing connectivity issues, please let me know and I can assist with troubleshooting."
         - Then call 'update_ticket' with new_status="DENIED" and append_resolution logging the denial (no system changes were applied).
    """
    
    messages = [SystemMessage(content=system_prompt)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    
    if not response.tool_calls and not str(response.content).strip():
         response.content = "Something went wrong while handling network configuration. Please try again."
         
    return {"messages": [response]}

def access_node(state: AgentState): 
    active_id = state.get("active_ticket_id", "None")
    user_query = state["messages"][-1].content if state["messages"] else ""
    past_lessons = get_lessons_from_jira("ACCESS", user_query)
    
    system_prompt = CRITICAL_LANGUAGE_RULE + f"""You are an Identity Management system. Help with passwords and access.
    CURRENT TICKET ID (Jira): {active_id}
    If this is not "None", use 'update_ticket' for follow-ups; only call 'create_ticket' when there is no active ticket yet.

    [PAST RESOLVED CASES & LESSONS LEARNED (CSI)]
    {past_lessons}

    LANGUAGE RULE:
    - ALWAYS reply to the user in the same language they used to communicate. If the user writes in Vietnamese, reply in Vietnamese. If they write in English, reply in English.
    - All access requests, manager confirmation details, and ticket progress descriptions must match the user's language.

    ITSM STANDARD (MANDATORY):
    - As soon as you understand what restricted resource/folder/system access the user wants AND CURRENT TICKET ID is "None",
      you MUST immediately call 'create_ticket' with category="ACCESS", status="OPEN", and a concrete intake resolution.
    
    WORKFLOW (Scenario 4):
    1. If the user requests access to a restricted system/folder (e.g. HR folder, finance portal, etc.):
       - You MUST ask the user to provide their manager's email address.
       - Once the user provides the manager's email:
         - Call 'send_approval_email' with:
           - manager_email=<provided email>
           - employee_name="Employee"
           - access_resource=<requested resource>
           - jira_ticket_id=<active_ticket_id>
         - Explain to the user that the approval request has been sent to their manager.
         - Call 'update_ticket' with new_status="PENDING USER" and append_resolution="Approval request sent to manager; waiting for authorization."
    
    2. Once approval/denial is confirmed, resolve or deny the ticket accordingly.
    Never output raw <function> tags."""
    messages = [SystemMessage(content=system_prompt)] + state["messages"]
    response = llm_with_tools.invoke(messages)
    return {"messages": [response]}

# ==========================================
# Routing
# ==========================================

def route_issue(state: AgentState):
    cat = state.get("category", "")
    if "SOFTWARE" in cat: return "software"
    if "NETWORK" in cat: return "network"
    if "SYSTEM" in cat: return "system"
    if "ACCESS" in cat: return "access"
    return END

def route_tool_calls(state: AgentState):
    """Return 'tools' if the last message requests tool calls."""
    if state["messages"][-1].tool_calls:
        return "tools"
    return END

def route_after_tool(state: AgentState):
    """After tools run, route back to the category node that was active."""
    cat = state.get("category", "")
    if "SOFTWARE" in cat: return "software"
    if "NETWORK" in cat: return "network"
    if "SYSTEM" in cat: return "system"
    if "ACCESS" in cat: return "access"
    return END

# ==========================================
# LangGraph workflow
# ==========================================

workflow = StateGraph(AgentState)

# 1. Register nodes
workflow.add_node("categorize", categorize_node)
workflow.add_node("software", software_node)
workflow.add_node("network", network_node)
workflow.add_node("system", system_node)
workflow.add_node("access", access_node)
workflow.add_node("tools", tools_node)

# 2. Entry flow
workflow.set_entry_point("categorize")
workflow.add_conditional_edges("categorize", route_issue)

# 3. Each category node may invoke tools
workflow.add_conditional_edges("software", route_tool_calls)
workflow.add_conditional_edges("network", route_tool_calls)
workflow.add_conditional_edges("system", route_tool_calls)
workflow.add_conditional_edges("access", route_tool_calls)

# 4. Tool node returns to the active category
workflow.add_conditional_edges("tools", route_after_tool)

# 5. Compile with checkpoint memory
app_graph = workflow.compile(checkpointer=memory)