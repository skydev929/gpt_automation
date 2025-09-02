import json
import logging
from datetime import datetime
from typing import Dict, Optional
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from backend.config import settings
from sqlalchemy.ext.asyncio import AsyncSession
from backend.models.gmail_account import GmailAccount
from sqlalchemy.future import select

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class GmailOAuthService:
    
    @staticmethod
    def get_oauth_flow(redirect_uri: str):
        """Create OAuth2 flow for Gmail access"""
        flow = Flow.from_client_config(
            {
                "web": {
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            },
            scopes=[
                "openid",
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.send",
                "https://www.googleapis.com/auth/gmail.modify",
                "https://www.googleapis.com/auth/userinfo.email",
            ],
            redirect_uri=redirect_uri
        )
        return flow
    
    @staticmethod
    def get_authorization_url(redirect_uri: str, admin_id: int) -> str:
        """Get Google OAuth authorization URL"""
        flow = GmailOAuthService.get_oauth_flow(redirect_uri)
        auth_url, _ = flow.authorization_url(
            access_type='offline',
            include_granted_scopes='true',
            prompt='consent',
            state=f"admin:{admin_id}"
        )
        logger.info(f"Generated Gmail OAuth URL for admin {admin_id}: {auth_url}")
        return auth_url
    
    @staticmethod
    async def exchange_code_for_tokens(code: str, redirect_uri: str) -> Optional[Dict]:
        """Exchange authorization code for access tokens"""
        try:
            flow = GmailOAuthService.get_oauth_flow(redirect_uri)
            flow.fetch_token(code=code)
            
            credentials = flow.credentials
            
            # Get user info from Google
            service = build('oauth2', 'v2', credentials=credentials)
            user_info = service.userinfo().get().execute()
            
            return {
                'access_token': credentials.token,
                'refresh_token': credentials.refresh_token,
                'expires_at': credentials.expiry,
                'email': user_info.get('email'),
                'name': user_info.get('name', '')
            }
        except Exception as e:
            logger.error(f"Error exchanging code for tokens: {e}")
            return None
    
    @staticmethod
    async def save_gmail_account(db: AsyncSession, admin_id: int, tokens: Dict, display_name: str = None):
        """Save Gmail account for admin"""
        try:
            # Check if account already exists
            result = await db.execute(
                select(GmailAccount).where(GmailAccount.email == tokens['email'])
            )
            existing_account = result.scalar()
            
            if existing_account:
                # Update existing account
                existing_account.admin_id = admin_id
                existing_account.access_token = tokens['access_token']
                existing_account.refresh_token = tokens['refresh_token']
                existing_account.token_expires_at = tokens['expires_at']
                existing_account.is_connected = True
                if display_name:
                    existing_account.display_name = display_name
                account = existing_account
            else:
                # Create new account
                account = GmailAccount(
                    admin_id=admin_id,
                    email=tokens['email'],
                    display_name=display_name or tokens.get('name', tokens['email']),
                    access_token=tokens['access_token'],
                    refresh_token=tokens['refresh_token'],
                    token_expires_at=tokens['expires_at'],
                    is_connected=True
                )
                db.add(account)
            
            await db.commit()
            await db.refresh(account)
            
            logger.info(f"Saved Gmail account {tokens['email']} for admin {admin_id}")
            return account
            
        except Exception as e:
            logger.error(f"Error saving Gmail account: {e}")
            await db.rollback()
            return None
