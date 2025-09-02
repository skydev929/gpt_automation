import logging
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from backend.models.gmail_account import GmailAccount
from sqlalchemy.future import select
from backend.config import settings

logger = logging.getLogger(__name__)

async def send_gmail_message(sender_email, receiver_email, message_text, thread_id, db=None):
    """
    Send an email using the Gmail API for the given sender.
    Requires the sender to have a connected Gmail account in the DB.
    """
    if db is None:
        logger.error("Database session required for Gmail send.")
        return {"success": False, "error": "No DB session"}


    # Use the shared Gmail service getter from gmail_sync_service
    from backend.services.gmail_sync_service import _get_gmail_service_for_account
    service, account = await _get_gmail_service_for_account(db, sender_email)
    if not service or not account:
        logger.error(f"No connected Gmail account or failed to get Gmail service for sender: {sender_email}")
        return {"success": False, "error": "No connected Gmail account or failed to get Gmail service"}

    # Create email message
    import base64
    import uuid
    from email.mime.text import MIMEText
    from email.utils import formatdate, make_msgid
    import logging

    mime_msg = MIMEText(message_text, _charset="utf-8")
    mime_msg["To"] = receiver_email

    # If replying in a thread, set In-Reply-To and References headers
    previous_message_id = None
    if thread_id:
        # Try to get the last message in this thread for In-Reply-To
        from backend.models.communicate import Communicate
        result = await db.execute(
            select(Communicate).where(
                Communicate.thread_id == thread_id,
                Communicate.sender == receiver_email,
                Communicate.receiver == sender_email,
                Communicate.message_id.isnot(None)
            ).order_by(Communicate.created_at.desc())
        )
        last_msg = result.scalars().first()
        if last_msg and last_msg.message_id:
            previous_message_id = last_msg.message_id
            mime_msg["In-Reply-To"] = previous_message_id
            mime_msg["References"] = previous_message_id
    logger.info(f"mime_msg: {mime_msg.as_string()}")
    raw = base64.urlsafe_b64encode(mime_msg.as_bytes()).decode()
    body = {"raw": raw}
    if thread_id:
        body["threadId"] = thread_id
    logger.info(f"body_:{body}")
    try:
        sent = service.users().messages().send(userId="me", body=body).execute()
        logger.info(f"Gmail message sent: {sent.get('id')}")
        # Save the sent message_id in Communicate if needed
        # You can update DB here if you want to store the sent message_id
        return {"success": True, "id": sent.get("id")}
    except Exception as e:
        logger.error(f"Failed to send Gmail message: {e}")
        return {"success": False, "error": str(e)}
