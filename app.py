import asyncio
import queue
import threading
import chainlit as cl
from chainlit.input_widget import TextInput
from core.graph import app_graph
from dotenv import load_dotenv
import uuid
import ast

load_dotenv()


async def _graph_stream_async(graph, inputs, config):
    """
    Run LangGraph's synchronous stream on a background thread so the asyncio event loop
    stays responsive (Chainlit can push status updates while Gemini / tools run).
    """
    q: queue.Queue = queue.Queue()

    def worker():
        try:
            for chunk in graph.stream(inputs, config=config):
                q.put(chunk)
            q.put(None)
        except Exception as e:
            q.put(e)

    threading.Thread(target=worker, daemon=True).start()
    while True:
        chunk = await asyncio.to_thread(q.get)
        if isinstance(chunk, Exception):
            raise chunk
        if chunk is None:
            break
        yield chunk

@cl.set_starters
async def set_starters():
    return [
        cl.Starter(label="Install Software", message="I want to install photoshop"),
        cl.Starter(label="Network Support", message="I need help connecting to the internal VPN."),
        cl.Starter(label="Security Scan", message="I need help checking the security status of my computer."),
        cl.Starter(label="Policy Access", message="I need help getting access to a restricted system for my work."),
        cl.Starter(label="Troubleshoot Issues", message="My computer has some issues but I am not sure what is wrong, can you check it?")
    ]

async def run_proactive_security_check(thread_id: str):
    import re
    from core.tools.system import check_security_status
    from core.tools.ticketing import create_ticket
    from core.thread_ticket_store import set_active_ticket
    
    # Run the compliance scan in a background thread to prevent UI blocking
    report = await asyncio.to_thread(check_security_status.invoke, {})
    
    if "NON_COMPLIANT" in report:
        print(f"[Security Monitor] Host is NON-COMPLIANT for thread {thread_id}. Generating auto-ticket...")
        
        # Retrieve host specs
        import socket
        import getpass
        import platform as pf
        
        hostname = socket.gethostname()
        username = getpass.getuser()
        os_platform = pf.platform()
        
        rich_description = (
            f"PROACTIVE SECURITY AUDIT FAILURE REPORT\n"
            f"========================================\n"
            f"Host Identity Info:\n"
            f"- Hostname: {hostname}\n"
            f"- Operating System: {os_platform}\n"
            f"- Active User: {username}\n"
            f"----------------------------------------\n"
            f"Scan Details:\n"
            f"{report}\n"
        )
        
        config = {"configurable": {"thread_id": thread_id}}
        
        # Invoke the ticket creation tool
        ticket_res = await asyncio.to_thread(
            create_ticket.invoke,
            {
                "category": "SYSTEM",
                "description": rich_description,
                "status": "ESCALATED",
                "resolution": "Automated proactive scan detected security policy non-compliance. Antivirus controls are disabled. Escalated to Security Admin."
            },
            config
        )
        
        match = re.search(r"Ticket ([A-Z0-9_]+-\d+)", ticket_res)
        if match:
            ticket_key = match.group(1)
            # Register this ticket as active for the conversation session
            set_active_ticket(thread_id, ticket_key)
            
            # Warn the user in Chainlit
            await cl.Message(
                content=(
                    f"**EMERGENCY SECURITY ALERT!**\n\n"
                    f"The system has detected that **Antivirus (Windows Defender) or Real-time Protection** "
                    f"is currently **DISABLED** on your computer.\n\n"
                    f"To comply with ISO 27001 security policies, I have automatically created a support ticket **{ticket_key}** "
                    f"and escalated it to the **Security Admin team** for immediate review.\n\n"
                    f"Please enable your security controls as soon as possible."
                ),
                author="Security Monitor"
            ).send()

@cl.on_chat_start
async def start():
    # Unique thread ID per conversation
    thread_id = str(uuid.uuid4())
    cl.user_session.set("thread_id", thread_id)

    # Setup chat settings for user email customization
    import getpass
    import os
    default_email = os.getenv("USER_EMAIL") or f"{getpass.getuser()}@company.com"
    cl.user_session.set("user_email", default_email)

    await cl.ChatSettings([
        TextInput(
            id="user_email",
            label="User Email (Jira Reporter)",
            initial=default_email,
            description="Enter your email to associate with support tickets."
        )
    ]).send()

    # Start the security audit and await it
    await run_proactive_security_check(thread_id)

@cl.on_settings_update
async def setup_agent(settings):
    email = settings.get("user_email")
    if email:
        cl.user_session.set("user_email", email.strip())
        await cl.Message(content=f"Updated support ticket reporter email to: **{email.strip()}**").send()

@cl.on_message
async def main(message: cl.Message):
    import getpass
    thread_id = cl.user_session.get("thread_id")
    
    # Dynamically resolve user email from active session settings, SSO, or OS fallback
    session_email = cl.user_session.get("user_email")
    cl_user = cl.user_session.get("user")
    if session_email:
        user_email = session_email
    elif cl_user and getattr(cl_user, "email", None):
        user_email = cl_user.email
    else:
        user_email = os.getenv("USER_EMAIL") or f"{getpass.getuser()}@company.com"
        
    config = {
        "configurable": {
            "thread_id": thread_id,
            "user_email": user_email
        }
    }
    
    user_content = message.content or ""
    
    # Handle file uploads if any
    uploaded_files_info = []
    if message.elements:
        import shutil
        import os
        upload_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scratch", "uploads")
        os.makedirs(upload_dir, exist_ok=True)
        for element in message.elements:
            if hasattr(element, "path") and element.path:
                dest_path = os.path.join(upload_dir, element.name)
                shutil.copy(element.path, dest_path)
                uploaded_files_info.append((element.name, dest_path))
                
    if uploaded_files_info:
        file_desc = []
        for name, path in uploaded_files_info:
            file_desc.append(f"[Uploaded File for scanning: {name} at path {path}]")
        user_content += "\n" + "\n".join(file_desc)
        if not message.content:
            user_content = f"Please scan the uploaded file for security threats: " + ", ".join([n for n, _ in uploaded_files_info]) + "\n" + "\n".join(file_desc)
            
    inputs = {"messages": [("user", user_content)], "thread_id": thread_id}

    status_msg = cl.Message(content="Processing your request...", author="System")
    await status_msg.send()
    
    # Use Chainlit Step context manager to create a clean collapsible container
    reasoning_step = cl.Step(name="System processing logs", type="run")
    await reasoning_step.send()
    
    logs_list = []
    def log_action(text: str):
        logs_list.append(text)
        # Update the step output dynamically
        reasoning_step.output = "\n".join([f"- {log}" for log in logs_list])

    async for output in _graph_stream_async(app_graph, inputs, config):
        for node_name, state_update in output.items():
            print(f"--- Passed Node: {node_name} ---")

            friendly = {
                "categorize": "Categorizing your request...",
                "software": "Handling software request...",
                "network": "Handling network request...",
                "system": "Diagnosing system...",
                "access": "Handling access request...",
                "tools": "Running tasks (Jira / system)...",
            }.get(node_name, f"Processing: {node_name}...")
                
            status_msg.content = friendly
            await status_msg.update()
            await asyncio.sleep(0)

            # Node transition / categorization reasoning details
            if node_name == "categorize":
                category = state_update.get("category", "UNKNOWN")
                active_ticket_id = state_update.get("active_ticket_id", "None")
                
                category_map = {
                    "SOFTWARE": "software request",
                    "NETWORK": "network issue",
                    "SYSTEM": "system diagnostics",
                    "ACCESS": "account access request"
                }
                friendly_cat = category_map.get(category, "support request")
                msg_content = f"Classifying request: system identified this as a **{friendly_cat}**."
                if active_ticket_id and active_ticket_id.lower() != "none":
                    msg_content += f" (Updating Jira ticket: `{active_ticket_id}`)"
                else:
                    msg_content += " (Creating a new support ticket)"
                
                log_action(msg_content)
            
            if "messages" in state_update:
                latest_msg = state_update["messages"][-1]

                # Show tool results directly to the user (detailed diagnostics, verify checks) in a non-technical format
                if type(latest_msg).__name__ == "ToolMessage":
                    tool_content = latest_msg.content if isinstance(latest_msg.content, str) else str(latest_msg.content)
                    log_action(f"System task result: {tool_content.strip()}")
                    continue
                
                # Show tool calls (reasoning action) in a non-technical format
                tool_calls = getattr(latest_msg, "tool_calls", None)
                if tool_calls:
                    for tc in tool_calls:
                        tool_name = tc.get("name", "")
                        tool_map = {
                            "check_software_catalog": "checking approved software catalog",
                            "create_ticket": "creating support ticket in Jira",
                            "update_ticket": "updating ticket status in Jira",
                            "escalate_to_human": "escalating request to Tier 2 support team",
                            "get_system_diagnostics": "scanning and analyzing hardware configuration",
                            "execute_system_fix": "executing automated system fix",
                            "change_dns": "configuring secure DNS server",
                            "test_network_stability": "testing network stability and latency",
                            "check_system_compatibility": "checking device compatibility and storage",
                            "install_approved_software": "initiating automated software installation",
                            "verify_software_installation": "verifying successful software installation",
                            "get_network_configuration": "retrieving active IP and DNS configurations",
                            "check_security_status": "auditing antivirus status and security patches",
                            "scan_file_security": "scanning uploaded file for security threats",
                            "send_approval_email": "sending access authorization request to manager"
                        }
                        friendly_tool = tool_map.get(tool_name, f"executing task: {tool_name}")
                        log_action(f"Processing: {friendly_tool}...")
                    if not getattr(latest_msg, "content", None):
                        continue
                
                raw_content = latest_msg.content
                text_content = ""
                
                # Strict filter: normalize Gemini / Llama content shapes
                if isinstance(raw_content, str):
                    # Edge case: Gemini string that looks like a list "[{'text': '...'}]"
                    if raw_content.strip().startswith("[{") and "'text':" in raw_content:
                        try:
                            parsed_list = ast.literal_eval(raw_content)
                            text_content = "\n".join([item.get("text", "") for item in parsed_list if "text" in item])
                        except:
                            text_content = raw_content  # On parse error, keep raw string
                    else:
                        text_content = raw_content
                        
                elif isinstance(raw_content, list):
                    # Standard list-of-dicts content blocks
                    text_parts = [item.get("text", "") for item in raw_content if isinstance(item, dict) and "text" in item]
                    text_content = "\n".join(text_parts)
                
                # Only show on screen when there is non-empty text
                text_content = text_content.strip()
                if text_content:
                    await cl.Message(
                        content=text_content, 
                        author="IT Support Assistant"
                    ).send()

        await asyncio.sleep(0)

    # Finalize and close the Chainlit step
    if not logs_list:
        reasoning_step.output = "No logs recorded."
    await reasoning_step.update()
    
    # Remove the temporary status indicator
    await status_msg.remove()

    # CSI Self-Learning Trigger: Check if a ticket has reached a terminal status
    try:
        state = app_graph.get_state(config)
        messages = state.values.get("messages", [])
        category = state.values.get("category", "UNKNOWN")
        
        terminal_status = None
        for m in reversed(messages):
            if hasattr(m, "tool_calls") and m.tool_calls:
                for tc in m.tool_calls:
                    tool_name = tc.get("name", "")
                    if tool_name == "update_ticket":
                        args = tc.get("args") or {}
                        status = args.get("new_status")
                        if status in ["RESOLVED", "DENIED"]:
                            terminal_status = status
                            break
                    elif tool_name == "create_ticket":
                        args = tc.get("args") or {}
                        status = args.get("status")
                        if status in ["RESOLVED", "DENIED"]:
                            terminal_status = status
                            break
                if terminal_status:
                    break
                    
        if terminal_status:
            from core.learning_store import learn_from_session
            print(f"[CSI] Terminal status '{terminal_status}' detected. Triggering self-learning for thread {thread_id}...")
            
            def run_learning():
                try:
                    res = learn_from_session(thread_id, category, messages)
                    print(f"[CSI] Self-learning result: {res}")
                except Exception as e:
                    print(f"[CSI] Self-learning exception: {str(e)}")
                    
            threading.Thread(target=run_learning, daemon=True).start()
    except Exception as e:
        print(f"[CSI] Error checking for terminal status: {str(e)}")