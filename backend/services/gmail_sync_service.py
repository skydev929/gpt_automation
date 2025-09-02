# CCC1/backend/services/gmail_sync_service.py
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional

from email.utils import parseaddr, parsedate_to_datetime
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import and_

from backend.config import settings
from backend.models.gmail_account import GmailAccount
from backend.models.communicate import Communicate
from backend.services.agent_service import reply_messages

logger = logging.getLogger(__name__)

def _parse_addr(value: str) -> str:
    name, addr = parseaddr(value or "")
    return (addr or "").strip()

def _parse_date_header(date_header: Optional[str]) -> Optional[datetime]:
    try:
        dt = parsedate_to_datetime(date_header)
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None

def _dt_from_internal_ms(ms: Optional[str]) -> Optional[datetime]:
    try:
        ts = int(ms) / 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except Exception:
        return None

async def _get_gmail_service_for_account(db: AsyncSession, account_email: str):

    # account_id is now expected to be the email address
    result = await db.execute(select(GmailAccount).where(GmailAccount.email == account_email))
    account = result.scalar()
    if not account or not account.is_active or not account.is_connected:
        return None, None

    creds = Credentials(
        token=account.access_token,
        refresh_token=account.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.GOOGLE_CLIENT_ID,
        client_secret=settings.GOOGLE_CLIENT_SECRET,
        scopes=[
            "openid",
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
            "https://www.googleapis.com/auth/userinfo.email",
        ],
    )
    try:
        if (not creds.valid or creds.expired or creds.token is None) and creds.refresh_token:
            creds.refresh(GoogleRequest())
            logger.info(f"Refreshing credentials for account: {creds.refresh_token}")
            # Persist the new access token and refresh token (if changed)
            account.access_token = creds.token
            if creds.refresh_token and creds.refresh_token != account.refresh_token:
                account.refresh_token = creds.refresh_token
            try:
                await db.commit()
            except Exception as db_e:
                logger.error(f"Failed to update Gmail account tokens: {db_e}")
    except Exception as e:
        logger.error(f"Token refresh failed for {getattr(account, 'email', '?')}: {e}")
        # Mark account as disconnected if token refresh fails
        account.is_connected = False
        try:
            await db.commit()
        except Exception as db_e:
            logger.error(f"Failed to mark Gmail account as disconnected: {db_e}")
        return None, None

    try:
        service = build("gmail", "v1", credentials=creds)
        return service, account
    except Exception as e:
        logger.error(f"Gmail service build failed: {e}")
        return None, None

def _get_header(headers: List[Dict], name: str) -> str:
    for h in headers or []:
        if h.get("name") == name:
            return h.get("value", "")
    return ""

async def _message_exists(db: AsyncSession, sender: str, receiver: str, message: str, created_at: datetime) -> bool:
    result = await db.execute(
        select(Communicate.id).where(
            and_(
                Communicate.sender == sender,
                Communicate.receiver == receiver,
                Communicate.message == message,
                Communicate.created_at == created_at,
            )
        )
    )
    return result.scalar() is not None

async def _insert_communicate(
    db: AsyncSession,
    sender: str,
    receiver: str,
    message: str,
    created_at: datetime,
    thread_id: str,
    message_id: Optional[str] = None
) -> Optional[int]:
    try:
        row = Communicate(
            sender=sender,
            receiver=receiver,
            message=message,
            thread_id=thread_id,
            message_id=message_id,  # Store the Gmail Message-ID
        )
        row.created_at = created_at
        logger.info(f"Inserting communicate: {sender} -> {receiver} message:{message} at {created_at} thread_id:{thread_id}")
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row.id
    except Exception as e:
        logger.error(f"Insert failed communicate {sender}->{receiver}: {e}")
        await db.rollback()
        return None

def _gmail_query_since(since_dt: datetime) -> str:
    unix_seconds = int(since_dt.replace(tzinfo=timezone.utc).timestamp())
    return f"after:{unix_seconds}"

async def sync_account_since(
    db: AsyncSession,
    account_email: int,
    since_hours: int = 1,
    max_results: int = 50,
) -> Dict:
    service, account = await _get_gmail_service_for_account(db, account_email)
    if not service:
        return {"synced": 0, "skipped": 0, "error": "No service or inactive account"}

    since_dt = datetime.now(timezone.utc) - timedelta(hours=since_hours)
    query = _gmail_query_since(since_dt)
    # Remove label filter to poll all messages (Inbox, Sent, Spam, etc.)

    synced = 0
    skipped = 0
    remaining = max_results
    page_token = None

    # Collect non-duplicated messages in a list
    collected_messages = []
    try:
        while remaining > 0:
            resp = (
                service.users()
                .messages()
                .list(
                    userId="me",
                    q=query,  # Only time filter, no label filter
                    maxResults=min(remaining, 100),
                    pageToken=page_token
                )
                .execute()
            )
            msgs = resp.get("messages", [])
            if not msgs:
                break

            for m in msgs:
                if remaining <= 0:
                    break
                remaining -= 1
                try:
                    full = (
                        service.users()
                        .messages()
                        .get(userId="me", id=m["id"], format="full")
                        .execute()
                    )
                    logger.info(f"Processing message full {m.get('id')}: {full}")

                    # Normalize all headers to lowercase for consistent lookup
                    headers_list = full.get("payload", {}).get("headers", [])
                    headers_dict = {h["name"].lower(): h["value"] for h in headers_list}

                    label_ids = set(full.get("labelIds", []) or [])

                    # Safe lookups (case-insensitive)
                    from_h = headers_dict.get("from")
                    to_h = headers_dict.get("to") or headers_dict.get("delivered-to")  # fallback for spam/forward
                    subject = headers_dict.get("subject")
                    date_h = headers_dict.get("date")

                    from_email = _parse_addr(from_h)
                    to_email = _parse_addr(to_h)
                    snippet = full.get("snippet", "") or subject or "(no content)"
                    message_id = headers_dict.get("message-id") or headers_dict.get("Message-Id")  # Use the Gmail Message-ID header

                    # Log all message IDs and their labels for debugging
                    logger.info(f"Message {m.get('id')} labelIds: {label_ids}")

                    is_sent = "SENT" in label_ids
                    is_inbox = "INBOX" in label_ids
                    is_spam = "SPAM" in label_ids
                    # You can add more label checks if needed

                    # Determine sender/receiver for all message types
                    if is_sent:
                        sender = account.email
                        receiver = to_email or "(unknown)"
                    else:
                        sender = from_email or "(unknown)"
                        receiver = account.email

                    created_at = (
                        _parse_date_header(date_h)
                        or _dt_from_internal_ms(full.get("internalDate"))
                        or datetime.now(timezone.utc)
                    )

                    thread_id = full.get("threadId") or "(unknown)"

                    # Check for duplicates in DB
                    if await _message_exists(db, sender, receiver, snippet, created_at):
                        skipped += 1
                        continue

                    # Insert into DB with thread_id
                    if await _insert_communicate(db, sender, receiver, snippet, created_at, thread_id, message_id):
                        synced += 1
                        collected_messages.append({
                            "sender": sender,
                            "receiver": receiver,
                            "message": snippet,
                            "created_at": created_at,
                            "thread_id": thread_id,
                            
                        })

                except Exception as e:
                    logger.warning(f"Process message {m.get('id')} failed: {e}")
                    continue


            page_token = resp.get("nextPageToken")
            if not page_token:
                break

    except Exception as e:
        logger.error(f"Sync failed {getattr(account, 'email', '?')}: {e}")
        return {"synced": synced, "skipped": skipped, "error": str(e), "messages": []}

    print(f"collected {len(collected_messages)} messages for account {account.email} (synced: {synced}, skipped: {skipped})")
    # Group messages by contact (other user)
    logger.info(f"collected data: {collected_messages}")
    print (f"collected data: {collected_messages}")
    grouped_history = {}
    for msg in collected_messages:
        # Determine contact (other user)
        if msg["sender"] == account.email:
            contact = msg["receiver"]
            send_type = "me"
        else:
            contact = msg["sender"]
            send_type = "user"
        if contact not in grouped_history:
            grouped_history[contact] = []
        grouped_history[contact].append({
            "text": msg["message"],
            "send": send_type,
            "thread_id": msg["thread_id"],
            "time": msg["created_at"],
        })

    # Format as requested
    history = [
        {"user": contact, "message": msgs}
        for contact, msgs in grouped_history.items()
    ]

    data={
        "account_email": account.email if account else None,
        "history": history,
        "synced": synced,
        "skipped": skipped,
        "error": None,
    }
    logger.info(f"stData{data}")
    print (f"stData{data}")
    if len(history)>0:
        print(f"stData1{data}")
        await reply_messages(db, data)
    return 


async def sync_all_accounts(
    db: AsyncSession,
    since_hours: int = 1,
    max_results_per_account: int = 50,
) -> Dict:
    q = select(GmailAccount).where(
        GmailAccount.is_active == True,
        GmailAccount.is_connected == True,
    )
    result = await db.execute(q)
    accounts = result.scalars().all()

    total_synced = 0
    total_skipped = 0
    errors = []

    for acc in accounts:
        res = await sync_account_since(db, acc.id, since_hours=since_hours, max_results=max_results_per_account)
        total_synced += res.get("synced", 0)
        total_skipped += res.get("skipped", 0)
        if res.get("error"):
            errors.append({"email": acc.email, "error": res["error"]})

    return {"accounts": len(accounts), "synced": total_synced, "skipped": total_skipped, "errors": errors}