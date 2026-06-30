import os
from datetime import datetime, timezone
from langchain_core.tools import tool


@tool
def send_approval_email(manager_email: str, employee_name: str, access_resource: str, jira_ticket_id: str) -> str:
    """
    Simulate sending an approval request email to a Manager for restricted folder/system access.
    """
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    email_dir = os.path.join(base_dir, "scratch", "sent_emails")
    os.makedirs(email_dir, exist_ok=True)
    
    subject = f"APPROVAL REQUEST: Access to '{access_resource}' for {employee_name} ({jira_ticket_id})"
    body = (
        f"To: {manager_email}\n"
        f"From: itsm-agent@company.local\n"
        f"Subject: {subject}\n"
        f"Date: {datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S GMT')}\n"
        f"--------------------------------------------------\n\n"
        f"Dear Manager,\n\n"
        f"Employee {employee_name} has requested access to the restricted resource/folder: '{access_resource}'.\n"
        f"A Jira ticket has been logged for this request: {jira_ticket_id}.\n\n"
        f"Please reply to this email with 'APPROVED' or 'DENIED' to process the request.\n\n"
        f"Best regards,\n"
        f"ITSM Automated Agent\n"
    )
    
    email_filename = f"approval_{jira_ticket_id.replace('-', '_')}.eml"
    dest_path = os.path.join(email_dir, email_filename)
    try:
        with open(dest_path, "w", encoding="utf-8") as f:
            f.write(body)
        return f"SUCCESS: Simulated approval email sent to manager ({manager_email}). Draft saved to: scratch/sent_emails/{email_filename}."
    except Exception as e:
        return f"ERROR: Failed to send simulated email: {str(e)}"
