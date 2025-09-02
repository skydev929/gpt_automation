from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from backend.db import get_db
from backend.api.v1.auth import get_current_user
from backend.models.user import User
from backend.models.communicate import Communicate
from backend.models.gmail_account import GmailAccount
from sqlalchemy.future import select
from sqlalchemy import func, or_, and_
from typing import List, Optional
import json
import logging
from pydantic import BaseModel
# Add Gmail OAuth imports
from backend.services.gmail_oauth_service import GmailOAuthService
from backend.services.gmail_send_service import send_gmail_message  # You need to implement this

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/communicate", tags=["communicate"])

class CommunicateRequest(BaseModel):
    sender: str
    receiver: str
    message: str
    thread_id: str
    media_ids: Optional[List[int]] = []

class NewMessageRequest(BaseModel):
    receiver: str
    message: str
    thread_id: Optional[str] = None
    media_ids: Optional[List[int]] = []

# Replace the hardcoded receivers with real Gmail accounts
@router.get("/receivers")
async def get_receivers(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get Gmail accounts that have completed OAuth (admin only for now)"""
    if current_user.role != "admin":
        # For non-admin users, return empty list or their own accounts
        return []
    
    try:
        # Get all active Gmail accounts
        result = await db.execute(
            select(GmailAccount).where(
                GmailAccount.is_active == True,
                GmailAccount.is_connected == True
            ).order_by(GmailAccount.created_at.desc())
        )
        accounts = result.scalars().all()
        
        return [
            {
                "email": account.email,
                "name": account.display_name or account.email
            }
            for account in accounts
        ]
        
    except Exception as e:
        logger.error(f"Error fetching Gmail receivers: {e}")
        # Fallback to empty list if there's an error
        return []

# Add Gmail OAuth endpoints
@router.get("/gmail/auth-url")
async def get_gmail_auth_url(
    request: Request,
    current_user: User = Depends(get_current_user)
):
    """Get Gmail OAuth authorization URL (admin only)"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required to create Gmail auth URL.")
    try:
        # Construct the redirect URI based on the current request
        base_url = str(request.base_url).rstrip('/')
        redirect_uri = f"{base_url}/api/v1/communicate/gmail/callback"
        # Generate the OAuth URL (state can include admin id for tracking)
        state = f"{current_user.id}"
        logger.info(f"Redirect URI: {state}")
        auth_url = GmailOAuthService.get_authorization_url(redirect_uri, state)
        return {"auth_url": auth_url}
    except Exception as e:
        logger.error(f"Failed to generate Gmail OAuth URL: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate Gmail OAuth URL: {e}")

@router.get("/gmail/callback")
async def gmail_oauth_callback(
    code: str = Query(...),
    state: str = Query(...),
    request: Request = None,
    db: AsyncSession = Depends(get_db)
):
    """Handle Gmail OAuth callback and save account"""
    try:
        # Extract admin ID from state
        logger.info(f"Received state: {state},{request.base_url}")
        admin_id = int(state.split(":")[1])
        
        base_url = str(request.base_url).rstrip('/')
        redirect_uri = f"{base_url}/api/v1/communicate/gmail/callback"
        logger.info(f"Redirect URI: {redirect_uri}")
        # Exchange code for tokens
        tokens = await GmailOAuthService.exchange_code_for_tokens(code, redirect_uri)
        
        if not tokens:
            raise HTTPException(status_code=400, detail="Failed to exchange code for tokens")
        
        # Save Gmail account
        account = await GmailOAuthService.save_gmail_account(db, admin_id, tokens)
        
        if account:
            success_html = f"""
            <html>
            <head><title>Gmail Account Added</title></head>
            <body style="font-family: Arial, sans-serif; text-align: center; padding: 50px;">
                <div style="max-width: 500px; margin: 0 auto; padding: 20px; border: 1px solid #ddd; border-radius: 8px;">
                    <h2 style="color: #4CAF50;">✅ Gmail Account Added Successfully!</h2>
                    <p><strong>Email:</strong> {tokens['email']}</p>
                    <p><strong>Display Name:</strong> {account.display_name}</p>
                    <p>This Gmail account is now available in your interface.</p>
                    <button onclick="window.close()" style="padding: 10px 20px; background: #4CAF50; color: white; border: none; border-radius: 4px; cursor: pointer;">
                        Close Window
                    </button>
                    <script>
                        setTimeout(() => window.close(), 3000);
                    </script>
                </div>
            </body>
            </html>
            """
            return HTMLResponse(content=success_html)
        else:
            raise HTTPException(status_code=500, detail="Failed to save Gmail account")
            
    except Exception as e:
        logger.error(f"Gmail callback error: {e}")
        error_html = f"""
        <html>
        <body style="font-family: Arial, sans-serif; text-align: center; padding: 50px;">
            <h2 style="color: #f44336;">❌ Failed to Add Gmail Account</h2>
            <p>Error: {str(e)}</p>
            <button onclick="window.close()">Close Window</button>
        </body>
        </html>
        """
        return HTMLResponse(content=error_html, status_code=500)

@router.get("/gmail/accounts")
async def get_gmail_accounts(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get all Gmail accounts for admin management"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        result = await db.execute(
            select(GmailAccount).where(GmailAccount.admin_id == current_user.id).order_by(GmailAccount.created_at.desc())
        )
        accounts = result.scalars().all()
        
        return [
            {
                "id": account.id,
                "email": account.email,
                "display_name": account.display_name,
                "is_active": account.is_active,
                "is_connected": account.is_connected,
                "created_at": account.created_at
            }
            for account in accounts
        ]
        
    except Exception as e:
        logger.error(f"Error getting Gmail accounts: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/gmail/accounts/{account_id}")
async def delete_gmail_account(
    account_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Delete a Gmail account"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    try:
        # Verify account belongs to admin
        result = await db.execute(
            select(GmailAccount).where(
                GmailAccount.id == account_id,
                GmailAccount.admin_id == current_user.id
            )
        )
        account = result.scalar()
        
        if not account:
            raise HTTPException(status_code=404, detail="Gmail account not found")
        
        # Delete account
        await db.delete(account)
        await db.commit()
        
        return {"message": f"Gmail account {account.email} deleted successfully"}
        
    except Exception as e:
        logger.error(f"Error deleting Gmail account: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# Get history users for a specific receiver
@router.get("/history-users/{receiver}")
async def get_history_users(
    receiver: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get all users who have communicated with the specified receiver, including unread count."""
    from sqlalchemy import func, or_, and_, case
    from backend.models.communicate import Communicate

    # Get all unique contacts
    result = await db.execute(
        select(
            Communicate.sender.label('contact'),
            func.max(Communicate.created_at).label('last_message'),
            func.count(Communicate.id).label('message_count'),
            func.sum(case((Communicate.read == False, 1), else_=0)).label('unread_count')
        )
        .where(
            or_(
                Communicate.receiver == receiver,
                Communicate.sender == receiver
            )
        )
        .group_by(Communicate.sender)
        .having(Communicate.sender != receiver)
    )
    users = result.all()
    return [
        {
            "contact": user.contact,
            "last_message": user.last_message,
            "message_count": user.message_count,
            "unread_count": user.unread_count or 0
        }
        for user in users
    ]
@router.post("/conversation/{receiver}/{contact}/mark-read")
async def mark_conversation_read(
    receiver: str,
    contact: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Mark all messages as read in a conversation for the receiver."""
    from sqlalchemy import or_, and_
    from backend.models.communicate import Communicate
    result = await db.execute(
        select(Communicate)
        .where(
            and_(
                Communicate.receiver == receiver,
                Communicate.sender == contact,
                Communicate.read == False
            )
        )
    )
    messages = result.scalars().all()
    for msg in messages:
        msg.read = True
        db.add(msg)
    await db.commit()
    return {"marked_read": len(messages)}

@router.get("/conversation/{receiver}/{contact}")
async def get_conversation(
    receiver: str,
    contact: str,
    thread_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get conversation between receiver and contact, optionally filtered by thread_id"""
    query = select(Communicate).where(
        or_(
            and_(Communicate.sender == receiver, Communicate.receiver == contact),
            and_(Communicate.sender == contact, Communicate.receiver == receiver)
        )
    )
    if thread_id:
        query = query.where(Communicate.thread_id == thread_id)
    query = query.order_by(Communicate.created_at.asc())
    result = await db.execute(query)
    messages = result.scalars().all()
    return {
        "receiver": receiver,
        "contact": contact,
        "messages": [
            {
                "id": message.id,
                "sender": message.sender,
                "receiver": message.receiver,
                "message": message.message,
                "thread_id": message.thread_id,
                "media_ids": json.loads(message.media_ids) if message.media_ids else [],
                "created_at": message.created_at
            }
            for message in messages
        ]
    }

@router.post("/send")
async def send_message(
    req: CommunicateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Send a message between contacts and via Gmail"""
    logger.info(f"Sending message from {req.sender} to {req.receiver}:message:{req.message}")
    # Save to DB
    message = Communicate(
        sender=req.sender,
        receiver=req.receiver,
        message=req.message,
        thread_id=req.thread_id,
        media_ids=json.dumps(req.media_ids)
    )
    # db.add(message)
    # await db.commit()
    # await db.refresh(message)
    
    # Actually send the message (implement send_gmail_message)
    send_result = await send_gmail_message(req.sender, req.receiver, req.message, req.thread_id, db)
    
    return {
        # "id": message.id,
        "sender": message.sender,
        "receiver": message.receiver,
        "message": message.message,
        "media_ids": json.loads(message.media_ids) if message.media_ids else [],
        # "created_at": message.created_at,
        "send_status": send_result  # Add status/result from sending
    }

@router.post("/new-message")
async def send_new_message(
    req: NewMessageRequest,
    sender: str = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Send a new message to anyone (not a reply, no thread_id)"""
    # Actually send the message via Gmail
    logger.info(f"Sending new message from {sender} to {req.receiver}:message:{req.message}")
    send_result = await send_gmail_message(sender, req.receiver, req.message, "", db)
    # Optionally, save to DB (uncomment if you want to store it)
    # message = Communicate(
    #     sender=sender,
    #     receiver=req.receiver,
    #     message=req.message,
    #     thread_id="",
    #     media_ids=json.dumps(req.media_ids)
    # )
    # db.add(message)
    # await db.commit()
    # await db.refresh(message)
    return {
        # "id": message.id if message else None,
        "sender": sender,
        "receiver": req.receiver,
        "message": req.message,
        "media_ids": req.media_ids or [],
        # "created_at": message.created_at if message else None,
        "send_status": send_result
    }
