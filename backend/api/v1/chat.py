from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from backend.db import get_db
from backend.api.v1.auth import get_current_user
from backend.models.user import User
from backend.models.chat import Chat
from backend.models.media import Media
from sqlalchemy import func, distinct
from sqlalchemy.future import select
from typing import List, Optional
import json
import logging
from backend.config import settings
from pydantic import BaseModel
from backend.services.agent_service import process_chat_message

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

class ChatRequest(BaseModel):
    message: str

@router.get("/history")
async def get_chat_history(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=100)
):
    result = await db.execute(
        select(Chat)
        .where(Chat.user_id == current_user.id)
        .order_by(Chat.created_at.asc())  # Order by date ascending
        .limit(limit)
    )
    chats = result.scalars().all()
    return [
        {
            "id": chat.id,
            "message": chat.message,
            "response": chat.response,
            "media_ids": json.loads(getattr(chat, 'media_ids', '') or '[]'),
            "created_at": getattr(chat, "created_at", None)
        }
        for chat in chats
    ]

@router.post("")
async def chat(
    req: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    return await process_chat_message(db, current_user, req.message)


# Gmail-related endpoints
@router.get("/gmail/users")
async def get_users_with_chat_history(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get all users who have chat history (for admin Gmail interface)"""
    # Only allow admin access
    logger.info(f"User {current_user.email} is accessing Gmail users list")
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    # Get all users who have chats
    result = await db.execute(
        select(User.id, User.email, func.count(Chat.id).label('chat_count'), func.max(Chat.created_at).label('last_chat'))
        .join(Chat, User.id == Chat.user_id)
        .group_by(User.id, User.email)
        .order_by(func.max(Chat.created_at).desc())
    )
    
    users = result.all()
    return [
        {
            "id": user.id,
            "email": user.email,
            "chat_count": user.chat_count,
            "last_chat": user.last_chat
        }
        for user in users
    ]


@router.get("/gmail/history/{user_id}")
async def get_user_chat_history(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=100)
):
    """Get chat history for a specific user (admin only)"""
    # Only allow admin access
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    # Verify target user exists
    user_result = await db.execute(select(User).where(User.id == user_id))
    target_user = user_result.scalars().first()
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Get chat history for the specific user
    result = await db.execute(
        select(Chat)
        .where(Chat.user_id == user_id)
        .order_by(Chat.created_at.asc())
        .limit(limit)
    )
    chats = result.scalars().all()
    
    return {
        "user": {
            "id": target_user.id,
            "email": target_user.email
        },
        "chats": [
            {
                "id": chat.id,
                "message": chat.message,
                "response": chat.response,
                "media_ids": json.loads(getattr(chat, 'media_ids', '') or '[]'),
                "created_at": getattr(chat, "created_at", None)
            }
            for chat in chats
        ]
    }

@router.post("/gmail/send/{user_id}")
async def send_message_to_user(
    user_id: int,
    req: ChatRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Send a message as if it's from a specific user (admin only)"""
    # Only allow admin access
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    # Verify target user exists
    user_result = await db.execute(select(User).where(User.id == user_id))
    target_user = user_result.scalars().first()
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Process the message as if it came from the target user
    return await process_chat_message(db, target_user, req.message)